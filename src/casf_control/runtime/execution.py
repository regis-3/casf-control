"""Run one domain from a bound instruction table and record its results.

A tick stages inputs, reads incoming channels, exposes previous delay outputs,
and runs the domain's instructions. Success publishes signals and CDC writes.
Failure restores the pre-tick snapshot. Events retain node paths and signal names.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

from .cdc import create_channel
from ..models.execution import CdcInstruction, Instruction
from ..models.resolved_pipeline import _Route
from ..models.ports import SignalValue, validate_value
from .nodes import Pipeline
from ..numeric import finite_f32
from ..operators import UnitDelay
from ..graph.planning import compile_pipeline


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
    """Own the mutable state for one independent run of a pipeline.

    The session compiles once, then keeps channel buffers, committed signals,
    runtime parameters, events, and rewind checkpoints. Node objects keep
    their own operator state. A failed tick restores both ownership domains
    from one pre-tick checkpoint.
    """

    def __init__(self, pipeline: Pipeline, *, history_limit: int | None = None,
                 trace_nodes: bool = True) -> None:
        if pipeline.parent is not None or pipeline._session_bound or pipeline._frozen:
            raise ValueError("Pipeline already has an execution session")
        if history_limit is not None and (type(history_limit) is not int or history_limit < 1):
            raise ValueError("history_limit must be a positive checkpoint count")
        self.table = compile_pipeline(pipeline)
        self.pipeline = pipeline
        self._node_paths = tuple(node.path for node in pipeline.walk())
        self._parameter_fields = {
            f"{call.path}.{name}": (call.node, name)
            for call in self.table.calls
            for name in call.node.runtime_parameter_names
        }
        self.channels = {
            route.id: create_channel(route.config, self.table.signal_types[route.destination],
                                     f"CDC {route.id}")
            for route in self.table.routes
        }
        self._input_routes: dict[str, list[_Route]] = {}
        for route in self.table.routes:
            port = route.input_port
            if port is not None:
                self._input_routes.setdefault(port, []).append(route)
        self.signals: dict[str, SignalValue] = {}
        self.tick = 0
        self.elapsed_s = 0.0
        # Attempt IDs belong to the event history, outside simulation checkpoints.
        self._attempt_id = 0
        self.outputs: dict[str, SignalValue] = {}
        self.events: list[dict[str, Any]] = []
        self.observer_errors: list[Exception] = []
        self._subscribers: list[Callable[[dict[str, Any]], None]] = []
        self._history_limit = history_limit
        self._trace_nodes = trace_nodes
        self.paused = False
        self._executor = TableExecutor(self)
        pipeline._session_bound = True
        pipeline.freeze()
        self._history = [self.snapshot()]

    def describe(self) -> dict[str, Any]:
        """Describe the graph and attach the current buffers to its channel blocks."""
        from ..graph.export import expanded_graph

        graph = expanded_graph(self.table.resolved_pipeline)
        states = {route.channel_id: self.channels[route.id].snapshot() for route in self.table.routes}
        for channel in graph["channels"]:
            if channel["id"] in states:
                channel["state"] = states[channel["id"]]
        return graph

    def export_c(self, directory: str | Path, symbol: str = "cs_model") -> tuple[Path, Path]:
        """Export the table with the model's initial state and configured parameters."""
        from ..compiler.c_exporter import export_c

        return export_c(self.table, directory, symbol)

    def export_manifest(self, path: str | Path) -> Path:
        """Write versioned metadata matching this session's compiled model."""
        from ..compiler.node_schema import export_manifest

        return export_manifest(self.pipeline, path)

    def write_input(self, port: str, value: SignalValue) -> None:
        """Deliver one sample between ticks from the task that drives the session."""
        if port not in self.pipeline.input_types:
            raise ValueError(f"Unknown input port {port!r}")
        sample = validate_value(value, self.pipeline.input_types[port], f"input {port}")
        routes = self._input_routes.get(port, ())
        for route in routes:
            self.channels[route.id].write(sample)
        self.signals[f"in.{port}"] = sample
        for route in routes:
            self._emit({"tick": self.tick, **_channel_event("cdc_write", route, sample)})

    def apply_config(self, updates: Mapping[str, object]) -> int:
        """Update declared f32 parameters by full path between ticks.

        Validate the entire batch before writing. The update leaves node state,
        signals and the tick counter as they were.
        """
        parameters = self._validate_parameters(updates)
        previous = {path: getattr(*self._parameter_fields[path]) for path in parameters}
        try:
            self._write_parameters(parameters)
        except Exception:
            self._write_parameters(previous)
            raise
        return len(parameters)

    def _validate_parameters(self, updates: Mapping[str, object]) -> dict[str, float]:
        if not isinstance(updates, Mapping):
            raise ValueError("Configuration must map parameter paths to numbers")
        parameters = {}
        for path, value in updates.items():
            if path not in self._parameter_fields:
                raise ValueError(f"Unknown f32 parameter {path!r}")
            node, name = self._parameter_fields[path]
            number = finite_f32(value, path)
            if name in node.nonnegative_parameters and number < 0.0:
                raise ValueError(f"{path} must be nonnegative")
            parameters[path] = number
        return parameters

    def _write_parameters(self, parameters: Mapping[str, float]) -> None:
        for path, value in parameters.items():
            node, name = self._parameter_fields[path]
            setattr(node, name, value)

    def step(self, inputs: Mapping[str, SignalValue] | None = None, dt: float | None = None, *,
             domain: str | None = None) -> dict[str, SignalValue]:
        """Run one domain tick and return the available outputs by port name.

        Omitted inputs retain their last supplied values. Omit dt to use the
        configured timing. A failed tick restores state and raises its error.
        Omit domain to run the unnamed domain or the only available domain.
        Deliver buffered inputs between ticks via write_input().
        """
        if self.paused:
            raise RuntimeError("Execution session is paused")
        return self._executor.step({} if inputs is None else inputs, dt, domain=domain)

    def pause(self) -> None:
        """Pause ticks while allowing the application to queue incoming samples."""
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    def read_signal(self, name: str) -> SignalValue:
        """Read a committed signal or a named field, for example thermal.sensor.sample.valid."""
        if name in self.signals:
            return deepcopy(self.signals[name])
        signal, _, field = name.rpartition(".")
        sample = self.signals.get(signal)
        if isinstance(sample, dict) and field in sample:
            return sample[field]
        raise KeyError(name)

    def inspect(self, path: str) -> dict[str, Any]:
        """Copy one named signal, node state, or CDC buffer at the current tick."""
        node = self.table.resolved_pipeline.nodes.get(path)
        if node is not None:
            return {"kind": "node", "path": path, "tick": self.tick, "state": deepcopy(node.snapshot())}
        for route in self.table.routes:
            if path in (route.id, route.link_id, route.channel_id):
                state = self.channels[route.id].snapshot()
                return {"kind": "cdc", "link_id": route.link_id, "channel_id": route.channel_id,
                        "tick": self.tick, "state": deepcopy(state)}
        return {"kind": "signal", "path": path, "tick": self.tick, "value": self.read_signal(path)}

    def tick_report(self, *paths: str) -> dict[str, Any]:
        """Describe the last tick attempt and optionally inspect current committed values."""
        report = next((event for event in reversed(self.events)
                       if event["kind"] in ("tick_committed", "tick_failed")), None)
        events = [] if report is None else [event for event in self.events
                                           if event.get("attempt_id") == report["attempt_id"]]
        return {"tick": self.tick, "attempt": deepcopy(report), "events": deepcopy(events),
                "signals_and_state": [self.inspect(path) for path in paths]}

    def subscribe(self, callback: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        """Register an event observer and return a function that removes it."""
        self._subscribers.append(callback)

        def unsubscribe() -> None:
            self._subscribers.remove(callback)

        return unsubscribe

    def publish_event(self, event_name: str, payload: Any = None) -> None:
        """Publish one declared functional event without changing model state."""
        if not isinstance(event_name, str) or event_name not in self.pipeline.events:
            raise ValueError(f"Event {event_name!r} is not declared by the Pipeline")
        self._emit({
            "kind": "functional_event",
            "event_name": event_name,
            "tick": self.tick,
            "sequence": self.tick,
            "timestamp": self.elapsed_s,
            "payload": deepcopy(payload),
        })

    def _emit(self, event: dict[str, Any]) -> None:
        self.events.append(deepcopy(event))
        for callback in tuple(self._subscribers):
            try:
                callback(deepcopy(event))
            except Exception as exc:
                self.observer_errors.append(exc)

    def snapshot(self) -> dict[str, Any]:
        """Copy the tick, parameters, node state, channel buffers, and named values."""
        return deepcopy({
            "model": self.pipeline.id, "tick": self.tick,
            "elapsed_s": self.elapsed_s,
            "node_paths": list(self._node_paths),
            "parameters": {path: getattr(node, name) for path, (node, name) in self._parameter_fields.items()},
            "nodes": self.pipeline.snapshot(), "channels": {key: channel.snapshot()
                                                            for key, channel in self.channels.items()},
            "signals": self.signals, "outputs": self.outputs,
        })

    def _apply_snapshot(self, snapshot: Mapping[str, Any]) -> None:
        """Restore a known checkpoint without inspecting the current node state."""
        self._write_parameters(snapshot["parameters"])
        self.pipeline.restore(deepcopy(snapshot["nodes"]))
        for name, channel in self.channels.items():
            channel.restore(snapshot["channels"][name])
        self.tick = snapshot["tick"]
        self.elapsed_s = float(snapshot.get("elapsed_s", 0.0))
        self.signals = deepcopy(snapshot["signals"])
        self.outputs = deepcopy(snapshot["outputs"])

    def _load(self, snapshot: Mapping[str, Any]) -> None:
        if snapshot.get("model") != self.pipeline.id:
            raise ValueError("Snapshot belongs to a different pipeline")
        if snapshot["channels"].keys() != self.channels.keys():
            raise ValueError("Snapshot channels do not match model")
        if snapshot["signals"].keys() - self.table.signal_slots.keys():
            raise ValueError("Snapshot signals do not match model")
        if snapshot["outputs"].keys() - self.pipeline.output_types.keys():
            raise ValueError("Snapshot outputs do not match model")
        if type(snapshot["tick"]) is not int or snapshot["tick"] < 0:
            raise ValueError("Snapshot tick must be a nonnegative integer")

        signals = {name: validate_value(sample, self.table.signal_types[name], f"signal {name}")
                   for name, sample in snapshot["signals"].items()}
        outputs = {port: validate_value(sample, self.pipeline.output_types[port], f"output {port}")
                   for port, sample in snapshot["outputs"].items()}
        previous = self.snapshot()
        parameters = previous["parameters"]
        if "parameters" in snapshot:
            parameters = self._validate_parameters(snapshot["parameters"])
            if parameters.keys() != self._parameter_fields.keys():
                raise ValueError("Snapshot parameters do not match model")
        try:
            self._apply_snapshot({**snapshot, "parameters": parameters, "signals": signals, "outputs": outputs})
            for call in self.table.calls:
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


def _channel_event(kind: str, route: _Route, sample: SignalValue | None) -> dict[str, Any]:
    return {
        "kind": kind,
        "channel_id": route.channel_id,
        "link": route.id,
        "link_id": route.link_id,
        "source": route.source_endpoint,
        "destination": route.destination_endpoint,
        "value": sample,
    }


class TableExecutor:
    """Execute precompiled rows without resolving graph names on each tick.

    A tick works in a temporary slot array. CDC and delay rows establish values
    before node calls; only a fully validated result replaces the session's
    committed signals. The pre-tick snapshot is the rollback boundary.
    """

    def __init__(self, session: ExecutionSession) -> None:
        self.session = session
        self.signal_names = session.table.names

    def _select_domain(self, domain: str | None) -> str | None:
        domains = self.session.table.domains
        if domain is None:
            if None in domains:
                return None
            if len(domains) > 1:
                raise ValueError("Specify an execution domain")
            return domains[0] if domains else None
        if domain not in domains:
            raise ValueError(f"Unknown execution domain {domain!r}")
        return domain

    def _run_instruction(self, instruction: Instruction, values: list[SignalValue | None], dt: float,
                         attempts: list[dict[str, Any]]) -> None:
        path, node = instruction.path, instruction.node
        input_slots, output_slots = instruction.inputs, instruction.outputs
        event = {
            "node": path,
            "input_signals": tuple(self.signal_names[slot] for slot in input_slots),
            "output_signals": tuple(self.signal_names[slot] for slot in output_slots),
            "state_before": deepcopy(node.snapshot()),
        }
        arguments: tuple[SignalValue, ...] = ()
        produced: Any = None
        fault_signal = None
        try:
            inputs = []
            for port, slot in zip(node.input_ports, input_slots):
                fault_signal = self.signal_names[slot]
                inputs.append(validate_value(values[slot], node.input_types[port],
                                             f"{path} input {port} ({fault_signal})"))
            arguments = tuple(inputs)
            fault_signal = self.signal_names[output_slots[0]] if len(output_slots) == 1 else None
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
            outputs = []
            for port, slot, sample in zip(node.output_ports, output_slots, raw_outputs):
                fault_signal = self.signal_names[slot]
                outputs.append(validate_value(sample, node.output_types[port], f"{path} output {port}"))
            result = tuple(outputs)
            state = deepcopy(node.snapshot())
            _check_state(state, f"{path} state", node.state_float_type)
        except Exception as exc:
            try:
                attempted_state = deepcopy(node.snapshot())
            except Exception:
                attempted_state = None
            attempts.append({**event, "inputs": arguments, "outputs": produced,
                             "state_attempted": attempted_state, "signal": fault_signal, "error": str(exc)})
            raise
        for slot, sample in zip(output_slots, result):
            values[slot] = sample
        attempts.append({**event, "inputs": arguments, "outputs": result, "state_after": state})

    def step(self, inputs: Mapping[str, SignalValue], dt: float | None = None, *,
             domain: str | None = None) -> dict[str, SignalValue]:
        """Run one scheduled row list as an all-or-rollback transaction."""
        session = self.session
        session._attempt_id += 1
        tick = session.tick + 1
        event_context = {"tick": tick, "sequence": tick, "attempt_id": session._attempt_id}
        table = session.table
        # Keep a complete checkpoint: nodes and channels mutate while rows run.
        before = session.snapshot()
        attempts: list[dict[str, Any]] = []
        channel_events: list[dict[str, Any]] = []
        slots = table.signal_slots
        values: list[SignalValue | None] = [None] * len(slots)
        available: set[int] = set()
        for name, sample in session.signals.items():
            slot = slots[name]
            values[slot] = sample
            available.add(slot)

        try:
            # Inputs and prior committed signals seed the temporary slot space.
            domain = self._select_domain(domain)
            schedule = table.domain_steps[domain]
            if inputs.keys() - session.pipeline.input_types.keys():
                raise ValueError("Inputs do not match pipeline ports")
            dt = table.timing[domain].resolve(dt)
            timestamp = session.elapsed_s + dt
            event_context.update({"timestamp": timestamp, "dt": dt})
            for port, sample in inputs.items():
                if port in session._input_routes:
                    raise ValueError(f"Buffered input {port!r} requires write_input()")
                slot = slots[f"in.{port}"]
                values[slot] = validate_value(sample, session.pipeline.input_types[port], f"input {port}")
                available.add(slot)

            # The row order encodes CDC/delay phases around ordinary node calls.
            for row in schedule.rows:
                instruction = table.instructions[row]
                if isinstance(instruction, CdcInstruction):
                    route, slot = instruction.route, instruction.slot
                    channel = session.channels[route.id]
                    if instruction.kind == "cdc_advance":
                        channel.commit()
                    elif instruction.kind == "cdc_read":
                        sample = channel.read()
                        values[slot] = sample
                        available.add(slot)
                        channel_events.append(_channel_event("cdc_read", route, sample))
                    else:
                        pending_sample = values[slot]
                        channel.write(cast(SignalValue, pending_sample))
                        channel_events.append(_channel_event("cdc_write", route, pending_sample))
                    continue
                if instruction.kind == "delay_read":
                    (slot,) = instruction.outputs
                    node = cast(UnitDelay, instruction.node)
                    values[slot] = finite_f32(node.previous, f"{instruction.path} previous sample")
                    available.add(slot)
                    continue
                self._run_instruction(instruction, values, dt, attempts)
                available.update(instruction.outputs)
            signals = {self.signal_names[slot]: cast(SignalValue, values[slot]) for slot in available}
            outputs = {port: signals[name] for port, name in table.outputs.items() if name in signals}
            # Publish only after every row and output has passed validation.
            session.tick = tick
            session.elapsed_s = timestamp
            session.signals, session.outputs = signals, outputs
            checkpoint = session.snapshot()
        except Exception as exc:
            # Restore node state, parameters, channels, values, and tick together.
            session._apply_snapshot(before)
            failed: dict[str, Any] = next((attempt for attempt in reversed(attempts) if "error" in attempt), {})
            session._emit({**event_context, "kind": "tick_failed", "domain": domain,
                           "attempts": attempts, "node": failed.get("node"), "signal": failed.get("signal"),
                           "error": str(exc)})
            raise

        session._history.append(checkpoint)
        if session._history_limit is not None:
            del session._history[:-session._history_limit]
        if session._trace_nodes:
            for event in attempts:
                session._emit({**event_context, "kind": "node_step", **event})
        for event in channel_events:
            session._emit({**event_context, **event})
        session._emit({**event_context, "kind": "tick_committed", "domain": domain, "outputs": outputs})
        return {port: sample.copy() if isinstance(sample, dict) else sample for port, sample in outputs.items()}
