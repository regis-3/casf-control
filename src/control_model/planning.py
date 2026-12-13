"""Order resolved calls and bind them to execution slots."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping

from .graph import build_pipeline_signal_graph
from .models.execution import DomainTiming, ExecutionTable, Instruction, TickDag, TickDependencies, _DomainStep
from .models.graph import PipelineSignalGraph, _Call, _Route
from .nodes import Pipeline
from .operators import UnitDelay


def build_tick_dag(root: Pipeline | PipelineSignalGraph) -> TickDag:
    """Classify input dependencies and order each domain's current-tick calls."""
    graph = build_pipeline_signal_graph(root) if isinstance(root, Pipeline) else root
    if graph.resolution_error is not None:
        raise ValueError(graph.resolution_error)
    root = graph.root
    calls = graph.calls
    routes = graph.routes
    producer_domains = {signal: call.domain for call in calls for signal in call.outputs}
    delay_nodes = {call.path: call.node for call in calls if isinstance(call.node, UnitDelay)}
    tick_dependencies = _tick_dependencies(calls, producer_domains, routes, delay_nodes)
    calls = _order_calls(calls, tick_dependencies, delay_nodes)
    active_domains = dict.fromkeys(call.domain for call in calls)
    domains = tuple(name for name in dict.fromkeys((*root.domains, *active_domains))
                    if name in active_domains)
    timing = {
        name: DomainTiming.from_config(graph.domain_configs.get(name, {}), name)
        for name in dict.fromkeys((*root.domains, *(domains or (None,))))
    }
    return TickDag(graph, calls, tick_dependencies, delay_nodes, domains, timing)


def compile_pipeline(root: Pipeline | PipelineSignalGraph | TickDag) -> ExecutionTable:
    """Bind a tick DAG to numbered signal slots and domain schedules."""
    dag = root if isinstance(root, TickDag) else build_tick_dag(root)
    graph = dag.graph
    calls = dag.calls
    routes = graph.routes
    names = tuple(dict.fromkeys((
        *(f"in.{port}" for port in graph.root.input_ports),
        *(name for call in calls for name in (*call.inputs, *call.outputs)),
        *(route.source for route in routes),
        *graph.outputs.values(),
    )))
    signal_slots = {name: slot for slot, name in enumerate(names)}
    instructions = tuple(
        Instruction(call.path, call.node,
                    tuple(signal_slots[name] for name in call.inputs),
                    tuple(signal_slots[name] for name in call.outputs), call.domain)
        for call in calls
    )
    return ExecutionTable(
        dag=dag,
        names=names,
        signal_slots=signal_slots,
        instructions=instructions,
        domain_steps=_bind_domain_steps(dag.domains, instructions, routes, signal_slots, dag.delay_nodes),
    )


# Keep the original constructor spelling for callers migrating to compile_pipeline.
ExecutionPlan = compile_pipeline


def _tick_dependencies(
    calls: tuple[_Call, ...],
    producer_domains: Mapping[str, str | None],
    routes: list[_Route],
    delay_nodes: Mapping[str, UnitDelay],
) -> dict[str, TickDependencies]:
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


def _bind_domain_steps(domains: tuple[str | None, ...], instructions: tuple[Instruction, ...],
                       routes: list[_Route], signal_slots: Mapping[str, int],
                       delay_nodes: Mapping[str, UnitDelay]) -> dict[str | None, _DomainStep]:
    incoming: dict[str | None, list[tuple[_Route, int]]] = defaultdict(list)
    outgoing: dict[str | None, list[tuple[_Route, int]]] = defaultdict(list)
    rows_by_domain: dict[str | None, list[int]] = defaultdict(list)
    previous_outputs: dict[str | None, list[tuple[UnitDelay, int, str]]] = defaultdict(list)

    for row, instruction in enumerate(instructions):
        domain = instruction.domain
        rows_by_domain[domain].append(row)
        delay = delay_nodes.get(instruction.path)
        if delay is not None:
            (slot,) = instruction.outputs
            previous_outputs[domain].append((delay, slot, instruction.path))

    for route in routes:
        incoming[route.consumer].append((route, signal_slots[route.destination]))
        outgoing[route.producer].append((route, signal_slots[route.source]))

    return {
        domain: _DomainStep(
            incoming=tuple(incoming[domain]),
            previous_outputs=tuple(previous_outputs[domain]),
            rows=tuple(rows_by_domain[domain]),
            outgoing=tuple(outgoing[domain]),
        )
        for domain in domains or (None,)
    }
