"""Run one domain from a bound instruction table and record its results.

A tick stages inputs, reads incoming channels, exposes previous delay outputs,
and runs the domain's instructions. Success publishes signals and CDC writes.
Failure restores the pre-tick snapshot. Events retain node paths and signal names.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

from .cdc import create_channel
from .models.ports import Signal, validate_value
from .nodes import Pipeline
from .numeric import finite_f32 as _finite
from .operators import UnitDelay
from .planning import ExecutionPlan, Instruction, _Route


def _check_state(value: Any, label: str, float_type: str) -> None:
    if isinstance(value, float):
        validate_value(value, float_type, label)
    elif isinstance(value, Mapping):
        for key, child in value.items():
            _check_state(child, f"{label}.{key}", float_type)
    elif isinstance(value, (tuple, list)):
        for index, child in enumerate(value):
            _check_state(child, f"{label}[{index}]", float_type)


class ExecutionSession:
    """Owns channels, signal history, checkpoints, and observers; nodes own their state."""

    def __init__(self, pipeline: Pipeline) -> None:
        if pipeline.parent is not None or pipeline._session_bound or pipeline._frozen:
            raise ValueError("Pipeline already has an execution session")
        self.plan = ExecutionPlan(pipeline)
        self.pipeline = pipeline
        self._node_paths = tuple(node.path for node in pipeline.walk())
        self.channels = {
            route.id: create_channel(route.config, self.plan.signal_types[route.destination],
                                     f"CDC {route.id}")
            for route in self.plan.routes
        }
        self.signals: dict[str, Signal] = {}
        self.tick = 0
        self.outputs: dict[str, Signal] = {}
        self.events: list[dict[str, Any]] = []
        self.observer_errors: list[Exception] = []
        self._subscribers: list[Callable[[dict[str, Any]], None]] = []
        pipeline._session_bound = True
        pipeline.freeze()
        self._history = [self.snapshot()]

    def export_c(self, directory: str | Path, symbol: str = "cs_model") -> tuple[Path, Path]:
        """Export this plan with the model's initial state and configured parameters."""
        from .compiler.c_exporter import export_c

        return export_c(self.plan, directory, symbol)

    def subscribe(self, callback: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        """Register an event observer and return a function that removes it."""
        self._subscribers.append(callback)

        def unsubscribe() -> None:
            self._subscribers.remove(callback)

        return unsubscribe

    def _emit(self, event: dict[str, Any]) -> None:
        self.events.append(deepcopy(event))
        for callback in tuple(self._subscribers):
            try:
                callback(deepcopy(event))
            except Exception as exc:
                self.observer_errors.append(exc)

    def snapshot(self) -> dict[str, Any]:
        """Copy the current tick, node state, channel buffers, and named values."""
        return deepcopy({
            "model": self.pipeline.id, "tick": self.tick,
            "node_paths": list(self._node_paths),
            "nodes": self.pipeline.snapshot(), "channels": {key: channel.snapshot()
                                                            for key, channel in self.channels.items()},
            "signals": self.signals, "outputs": self.outputs,
        })

    def _apply_snapshot(self, snapshot: Mapping[str, Any]) -> None:
        """Restore a known checkpoint without inspecting the current node state."""
        self.pipeline.restore(deepcopy(snapshot["nodes"]))
        for name, channel in self.channels.items():
            channel.restore(snapshot["channels"][name])
        self.tick = snapshot["tick"]
        self.signals = deepcopy(snapshot["signals"])
        self.outputs = deepcopy(snapshot["outputs"])

    def _load(self, snapshot: Mapping[str, Any]) -> None:
        if snapshot.get("model") != self.pipeline.id:
            raise ValueError("Snapshot belongs to a different pipeline")
        if snapshot["channels"].keys() != self.channels.keys():
            raise ValueError("Snapshot channels do not match model")
        if snapshot["signals"].keys() - self.plan.signal_slots.keys():
            raise ValueError("Snapshot signals do not match model")
        if snapshot["outputs"].keys() - self.pipeline.output_types.keys():
            raise ValueError("Snapshot outputs do not match model")
        if type(snapshot["tick"]) is not int or snapshot["tick"] < 0:
            raise ValueError("Snapshot tick must be a nonnegative integer")

        signals = {name: validate_value(value, self.plan.signal_types[name], f"signal {name}")
                   for name, value in snapshot["signals"].items()}
        outputs = {port: validate_value(value, self.pipeline.output_types[port], f"output {port}")
                   for port, value in snapshot["outputs"].items()}
        previous = self.snapshot()
        try:
            self._apply_snapshot({**snapshot, "signals": signals, "outputs": outputs})
            for call in self.plan.calls:
                _check_state(call.node.snapshot(), f"{call.path} state", call.node.state_float_type)
        except Exception:
            self._apply_snapshot(previous)
            raise

    def restore(self, snapshot: Mapping[str, Any]) -> None:
        """Restore a saved snapshot and start a new rewind history from it."""
        self._load(snapshot)
        self._history = [self.snapshot()]
        self._emit({"kind": "restored", "tick": self.tick})

    def rewind(self, steps: int) -> None:
        """Go back by successful ticks and discard the later checkpoints."""
        if isinstance(steps, bool) or not isinstance(steps, int) or not 0 <= steps < len(self._history):
            raise ValueError("Not enough saved ticks")
        if steps:
            self._load(self._history[-steps - 1])
            del self._history[-steps:]
        self._emit({"kind": "rewound", "tick": self.tick, "steps": steps})


def _channel_event(kind: str, route: _Route, value: Signal | None) -> dict[str, Any]:
    return {
        "kind": kind,
        "link": route.id,
        "source": route.source_endpoint,
        "destination": route.destination_endpoint,
        "value": value,
    }


class TableExecutor:
    """Use a session's slot bindings to run only the selected domain."""

    def __init__(self, session: ExecutionSession) -> None:
        self.session = session
        plan = session.plan
        slots = plan.signal_slots
        self.slots = slots.copy()
        self.signal_names = plan.names
        self.instructions = plan.instructions
        self.output_keys = {port: slots[name] for port, name in plan.outputs.items()}

        self._instructions_by_domain: dict[str | None, list[Instruction]] = defaultdict(list)
        self._incoming: dict[str | None, list[tuple[_Route, int]]] = defaultdict(list)
        self._outgoing: dict[str | None, list[tuple[_Route, int]]] = defaultdict(list)
        for instruction in self.instructions:
            self._instructions_by_domain[instruction.domain].append(instruction)
        for route in plan.routes:
            self._incoming[route.consumer].append((route, slots[route.destination]))
            self._outgoing[route.producer].append((route, slots[route.source]))

    def read_signal(self, name: str) -> Signal:
        """Read a committed signal or a named field, for example thermal.sensor.sample.valid."""
        signals = self.session.signals
        if name in signals:
            return deepcopy(signals[name])
        signal, _, field = name.rpartition(".")
        value = signals.get(signal)
        if isinstance(value, dict) and field in value:
            return value[field]
        raise KeyError(name)

    def _select_domain(self, domain: str | None) -> str | None:
        domains = self.session.plan.domains
        if domain is None:
            if len(domains) > 1:
                raise ValueError("Specify an execution domain")
            return domains[0] if domains else None
        if domain not in domains:
            raise ValueError(f"Unknown execution domain {domain!r}")
        return domain

    def _run_instruction(self, instruction: Instruction, values: list[Signal | None], dt: float,
                         attempts: list[dict[str, Any]]) -> None:
        path, node = instruction.path, instruction.node
        input_slots, output_slots = instruction.inputs, instruction.outputs
        event = {
            "node": path,
            "input_signals": tuple(self.signal_names[slot] for slot in input_slots),
            "output_signals": tuple(self.signal_names[slot] for slot in output_slots),
            "state_before": deepcopy(node.snapshot()),
        }
        arguments: tuple[Signal, ...] = ()
        produced: Any = None
        try:
            arguments = tuple(
                validate_value(values[slot], node.input_types[port],
                               f"{path} input {port} ({self.signal_names[slot]})")
                for port, slot in zip(node.input_ports, input_slots)
            )
            produced = node.step(*arguments, dt=dt)
            raw_outputs: tuple[object, ...]
            if not output_slots:
                raw_outputs = ()
            elif len(output_slots) == 1:
                raw_outputs = (produced,)
            else:
                raw_outputs = tuple(produced)
            if len(raw_outputs) != len(output_slots):
                raise ValueError(f"{path}: incorrect number of outputs")
            result = tuple(
                validate_value(value, node.output_types[port], f"{path} output {port}")
                for port, value in zip(node.output_ports, raw_outputs)
            )
            state = deepcopy(node.snapshot())
            _check_state(state, f"{path} state", node.state_float_type)
        except Exception as exc:
            try:
                attempted_state = deepcopy(node.snapshot())
            except Exception:
                attempted_state = None
            attempts.append({**event, "inputs": arguments, "outputs": produced,
                             "state_attempted": attempted_state, "error": str(exc)})
            raise
        for slot, value in zip(output_slots, result):
            values[slot] = value
        attempts.append({**event, "inputs": arguments, "outputs": result, "state_after": state})

    def step(self, inputs: Mapping[str, Signal], dt: float | None = None, *,
             domain: str | None = None) -> dict[str, Signal]:
        """Run one domain tick and return the available outputs by port name.

        Omitted inputs retain their last committed values. Omit dt to use the
        configured timing. A failed tick restores state and raises its error.
        """
        session = self.session
        before = session.snapshot()
        attempts: list[dict[str, Any]] = []
        channel_events: list[dict[str, Any]] = []
        slots = session.plan.signal_slots
        values: list[Signal | None] = [None] * len(slots)
        available: set[int] = set()
        for name, value in session.signals.items():
            slot = slots[name]
            values[slot] = value
            available.add(slot)

        try:
            domain = self._select_domain(domain)
            if inputs.keys() - session.pipeline.input_types.keys():
                raise ValueError("Inputs do not match pipeline ports")
            dt = session.plan.timing[domain].resolve(dt)
            for port, value in inputs.items():
                slot = slots[f"in.{port}"]
                values[slot] = validate_value(value, session.pipeline.input_types[port], f"input {port}")
                available.add(slot)

            outgoing = self._outgoing.get(domain, ())
            for route, _ in outgoing:
                session.channels[route.id].commit()
            for route, slot in self._incoming.get(domain, ()):
                value = session.channels[route.id].read()
                values[slot] = value
                available.add(slot)
                channel_events.append(_channel_event("cdc_read", route, value))

            instructions = self._instructions_by_domain.get(domain, ())
            # Feedback reads the old delay output before the delay stores its new input.
            for instruction in instructions:
                node = instruction.node
                if isinstance(node, UnitDelay):
                    (slot,) = instruction.outputs
                    values[slot] = _finite(node.previous, f"{instruction.path} previous sample")
            for instruction in instructions:
                self._run_instruction(instruction, values, dt, attempts)
                available.update(instruction.outputs)

            for route, slot in outgoing:
                sample = values[slot]
                session.channels[route.id].write(cast(Signal, sample))
                channel_events.append(_channel_event("cdc_write", route, sample))
            signals = {self.signal_names[slot]: cast(Signal, values[slot]) for slot in available}
            outputs = {port: signals[name] for port, name in session.plan.outputs.items() if name in signals}
            session.tick += 1
            session.signals, session.outputs = signals, outputs
            checkpoint = session.snapshot()
        except Exception as exc:
            session._apply_snapshot(before)
            session._emit({"kind": "tick_failed", "tick": session.tick + 1, "domain": domain,
                           "attempts": attempts, "error": str(exc)})
            raise

        session._history.append(checkpoint)
        for event in attempts:
            session._emit({"kind": "node_step", "tick": session.tick, **event})
        for event in channel_events:
            session._emit({"tick": session.tick, **event})
        session._emit({"kind": "tick_committed", "tick": session.tick, "domain": domain, "outputs": outputs})
        return {port: value.copy() if isinstance(value, dict) else value for port, value in outputs.items()}
