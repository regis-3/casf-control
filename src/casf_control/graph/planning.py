"""Order resolved calls and bind them to execution slots."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import replace

from ..models.execution import (
    CdcInstruction, DomainTiming, ExecutionTable, Instruction, TickDag, TickDependencies, _DomainStep,
)
from ..models.resolved_pipeline import ResolvedPipeline, _Call, _Route
from ..runtime.nodes import Pipeline
from ..operators import UnitDelay
from .resolver import resolve_pipeline


def build_tick_dag(root: Pipeline | ResolvedPipeline) -> TickDag:
    """Separate same-tick dependencies from values supplied across time.

    Only ``UnitDelay`` outputs and CDC reads are previous/buffered values;
    other stateful nodes still depend on their current inputs. Calls are then
    topologically ordered inside each domain, with delay stores placed after
    their current inputs are available.
    """
    resolved = resolve_pipeline(root) if isinstance(root, Pipeline) else root
    if resolved.resolution_error is not None:
        raise ValueError(resolved.resolution_error)
    root = resolved.root
    calls = resolved.calls
    delay_nodes = {call.path: call.node for call in calls if isinstance(call.node, UnitDelay)}
    tick_dependencies = _tick_dependencies(calls, resolved.producer_domains, resolved.routes, delay_nodes)
    calls = _order_calls(calls, tick_dependencies, delay_nodes)
    domains = tuple(dict.fromkeys((
        *(name for name in root.domains if name in resolved.calls_by_domain),
        *(call.domain for call in calls),
    )))
    timing = {
        name: DomainTiming.from_config(resolved.domain_configs.get(name, {}), name)
        for name in dict.fromkeys((*root.domains, *(domains or (None,))))
    }
    return TickDag(resolved, calls, tick_dependencies, delay_nodes, domains, timing)


def compile_pipeline(root: Pipeline | ResolvedPipeline | TickDag) -> ExecutionTable:
    """Lower named dependencies into slot indices and ordered domain rows.

    Slot numbering follows first appearance in the resolved input/call/route
    sequence, giving Python and C one stable mapping. Rows are grouped by
    domain and include channel and delay actions as well as node calls.
    """
    dag = root if isinstance(root, TickDag) else build_tick_dag(root)
    resolved = dag.resolved_pipeline
    calls = dag.calls
    routes = resolved.routes
    names = tuple(dict.fromkeys((
        *(f"in.{port}" for port in resolved.root.input_ports),
        *(name for call in calls for name in (*call.inputs, *call.outputs)),
        *(route.source for route in routes),
        *resolved.outputs.values(),
    )))
    signal_slots = {name: slot for slot, name in enumerate(names)}
    instructions, domain_steps = _bind_domain_steps(dag, signal_slots)
    return ExecutionTable(
        dag=dag,
        names=names,
        signal_slots=signal_slots,
        instructions=instructions,
        domain_steps=domain_steps,
    )


def _tick_dependencies(
    calls: tuple[_Call, ...],
    producer_domains: Mapping[str, str | None],
    routes: list[_Route],
    delay_nodes: Mapping[str, UnitDelay],
) -> dict[str, TickDependencies]:
    """Classify every input by when the executor can make it available."""
    channel_outputs = {route.destination for route in routes}
    delay_outputs = {signal for call in calls if call.path in delay_nodes for signal in call.outputs}
    dependencies = {}
    for call in calls:
        model_inputs = []
        cdc_reads = []
        previous_outputs = []
        same_tick_outputs = []
        for signal in dict.fromkeys(call.inputs):
            if signal in producer_domains and producer_domains[signal] != call.domain:
                raise ValueError(f"Direct cross-domain link {signal} to {call.path} needs CDC")
            if signal in channel_outputs:
                cdc_reads.append(signal)
            elif signal in delay_outputs:
                previous_outputs.append(signal)
            elif signal in producer_domains:
                same_tick_outputs.append(signal)
            else:
                model_inputs.append(signal)
        dependencies[call.path] = TickDependencies(
            model_inputs=tuple(model_inputs),
            cdc_reads=tuple(cdc_reads),
            previous_outputs=tuple(previous_outputs),
            same_tick_outputs=tuple(same_tick_outputs),
        )
    return dependencies


def _order_calls(calls: tuple[_Call, ...], dependencies: Mapping[str, TickDependencies],
                 delay_nodes: Mapping[str, UnitDelay]) -> tuple[_Call, ...]:
    """Visit calls in tree order, deferring each until its current-tick producers are ready."""
    delays = [call for call in calls if call.path in delay_nodes]
    remaining = [call for call in calls if call.path not in delay_nodes]
    computed: set[str] = set()
    ordered: list[_Call] = []
    while remaining:
        waiting = []
        for call in remaining:
            if any(signal not in computed for signal in dependencies[call.path].same_tick_outputs):
                waiting.append(call)
                continue
            ordered.append(call)
            computed.update(call.outputs)
        if len(waiting) == len(remaining):
            paths = ", ".join(call.path for call in remaining)
            raise ValueError(f"Cyclic direct links among {paths}; feedback needs UnitDelay or CDC")
        remaining = waiting

    # The old outputs are already available. These instructions update the next samples.
    return (*ordered, *delays)


def _bind_domain_steps(dag: TickDag, signal_slots: Mapping[str, int]) -> tuple[
    tuple[Instruction | CdcInstruction, ...], dict[str | None, _DomainStep],
]:
    """Emit rows in the tick protocol's required phase order.

    For each domain: advance producer-side unit delays, read incoming CDC,
    expose UnitDelay's old output, run calls and delay stores, then write CDC
    outputs. The executor can run this flat sequence without resolving names.
    """
    advances: dict[str | None, list[CdcInstruction]] = defaultdict(list)
    reads: dict[str | None, list[CdcInstruction]] = defaultdict(list)
    writes: dict[str | None, list[CdcInstruction]] = defaultdict(list)
    for route in dag.resolved_pipeline.routes:
        reads[route.consumer].append(CdcInstruction("cdc_read", route, signal_slots[route.destination]))
        if route.input_port is None:
            slot = signal_slots[route.source]
            if route.config.type == "unit_delay":
                advances[route.producer].append(CdcInstruction("cdc_advance", route, slot))
            writes[route.producer].append(CdcInstruction("cdc_write", route, slot))

    delay_reads: dict[str | None, list[Instruction]] = defaultdict(list)
    calls: dict[str | None, list[Instruction]] = defaultdict(list)
    for call in dag.calls:
        instruction = Instruction(call.path, call.node,
                                  tuple(signal_slots[name] for name in call.inputs),
                                  tuple(signal_slots[name] for name in call.outputs), call.domain)
        if call.path in dag.delay_nodes:
            delay_reads[call.domain].append(replace(instruction, inputs=(), kind="delay_read"))
            instruction = replace(instruction, kind="delay_store")
        calls[call.domain].append(instruction)

    table: list[Instruction | CdcInstruction] = []
    schedules = {}
    for domain in dag.domains or (None,):
        start = len(table)
        table.extend((*advances[domain], *reads[domain], *delay_reads[domain], *calls[domain], *writes[domain]))
        schedules[domain] = _DomainStep(tuple(range(start, len(table))))
    return tuple(table), schedules
