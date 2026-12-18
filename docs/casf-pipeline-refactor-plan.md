# CASF pipeline refactor plan

This document is the handoff point for future sessions. It describes the
target architecture and the order of work. Product integration and
transport-specific application code are outside this document.

## Current decision

Keep one execution model and one executor. The executor may receive different
artifacts, but it must not have separate generic/scalar/CDC implementations.

For the current stable baseline, `CsValue` remains the runtime value type. The
previous partial `CsScalarValue` experiment was reverted because it changed the
node path while CDC, schema loading, and the rest of the executor still used
`CsValue`.

`CsValue` is a tagged union. Scalar values use `as.scalar`; structural values
use `as.structure.bytes[24]` as a packed payload. Removing the fixed payload
is not a small local optimization: it requires choosing the representation of
structures in the schema, slot table, CDC, executor, and generated C.

## Guiding principle: configuration for automation, not a new language

CASF is a declarative control configuration for automation. It describes what
must be connected, what mathematical/physical primitives are used, which
parameters and states exist, and how the system changes mode. It must not grow
into a general-purpose programming language that duplicates C, Python, or the
host orchestration layer.

Therefore the model should be intentionally bounded:

- graphs are finite and statically validated;
- expressions are bounded dataflow expressions, not arbitrary programs;
- state machines have explicit states and transitions;
- no user-defined loops, recursion, dynamic allocation, or hidden side effects;
- node implementations remain in the runtime or generated C;
- commands, telemetry, and parameter transactions remain explicit control-plane
  concepts;
- the compiler performs validation, lowering, sizing, and generation.

This boundary is what makes the system automatable: a host can generate,
validate, deploy, observe, replace, and roll back a control configuration
without embedding a second programming language into the firmware.

## Execution architecture: table, expressions, and bytecode

The current execution table is a deliberate compromise. It is more dynamic
than hand-written C, but more predictable and cheaper than a general bytecode
virtual machine:

- slots make signal dependencies explicit;
- rows make execution order explicit;
- node callbacks keep mathematical/physical implementations in C;
- CDC and state commit rules remain visible to the runtime;
- the target does not need a general call stack or heap.

There are three possible execution levels:

1. **Execution table** — best for fixed graph topology and predictable STM32
   execution.
2. **Expression bytecode** — a bounded stack machine for formulas that need to
   be changed by configuration without adding a C node for every formula.
3. **Full bytecode runtime** — a bounded VM for genuinely dynamic behavior,
   including dynamic composition or behavior selected after deployment.
4. **Native code artifact** — compiled target code loaded as a module. This is
   a separate deployment problem, requiring a target ABI, architecture and
   endianness checks, relocation policy, executable-memory policy, rollback,
   and a security model. It must not be treated as another CSN or bytecode
   encoding and is not part of the STM32 baseline.

The recommended architecture is hybrid: keep the execution table as the
canonical graph/CDC/state IR, use a stack-based bytecode only for expressions,
and add a full VM only when real requirements demonstrate that table plus
expressions are insufficient. A full VM must still have bounded instruction
count, bounded stack/scratch memory, explicit value types, and no unbounded
loops or heap allocation on STM32.

This preserves the useful direct-C path while leaving a migration path for
dynamic configurations. The same model can lower to a table, to expression
bytecode embedded in table nodes, or to a complete bytecode artifact. The
choice is an artifact/runtime capability, not a different model language.

`Expression` in this plan means only a scalar mathematical formula node. It is
not a scripting language and it is not a behavior-tree node. Behavior-tree,
Lua, MicroPython, or another general-purpose runtime may be added as a
separate behavior-execution backend for orchestration and recovery; none of
them replaces the bounded expression executor used inside a control pipeline.

## Ownership boundary: CASF framework vs product application

`casf-control` should contain reusable machinery:

- schema/model types and JSON/YAML serialization;
- graph validation, lowering, slot allocation, and execution-table generation;
- generic `CsValue`, ports, CDC, node ABI, registry, and artifact validation;
- mathematical and reusable physical primitives;
- expression IR/bytecode and, if justified, a bounded bytecode VM;
- generic state-machine execution primitives;
- artifact metadata, capabilities, limits, and compatibility checks.

The product application should contain application meaning:

- sensor interpretation, orientation conventions, calibration policy, and
  product semantics;
- concrete schemas and state-machine definitions for device modes;
- device-specific adapters and custom node implementations;
- platform transport, agent behavior, telemetry storage, and visualization;
- device profiles, deployment policy, and rollback policy.

The boundary is: CASF defines how a graph or bytecode artifact is represented
and executed; the product application defines what the graph means for its
device. A product feature should be added to `casf-control` only when it is
reusable without device or domain assumptions.

This plan covers the CASF-specific subprotocol and artifact metadata only. It
does not define the general control/observation protocol. That broader
protocol addresses arbitrary objects by OID and may carry CASF payloads as one
payload family alongside telemetry, diagnostics, files, commands, or other
object-specific data. CASF metadata must therefore remain nested under its
CASF payload and must not become a requirement for every protocol message.

The protocol for control links is another independent layer. Its concrete
message vocabulary and transport details are intentionally not defined here.
The only current boundary is that it is not a control model and does not
depend on graph nodes, domains, CDC, or expression execution. It may live in
the CASF repository initially as an isolated protocol module, and may later be
split into a standalone package if multiple applications need it.
`casf-runtime` may consume its generic interfaces, but the protocol must
remain usable without a particular runtime implementation.

Implement this protocol after the CASF artifact and application integration
boundaries are stable. Until then, keep transport experiments and protocol
decisions outside the model/compiler changes.

## Three supported artifact modes

### 1. Runtime execution table

The artifact contains an execution table and node specifications. The runtime
resolves each node type to an implementation:

- an existing legacy C implementation;
- a custom C function registered by the application;
- a built-in CASF node;
- an interface-only node is valid on the host, but the device must reject it
  unless an executable implementation is registered.

The artifact must describe node type, ports, port types, parameters, initial
state, domains, links, CDC, and execution order. The runtime owns storage and
the implementation of each node.

### 2. Static execution table

The compiler emits only the table and static storage needed by that table. It
does not need to transmit the table at runtime. This mode is for firmware that
has a fixed model and wants predictable memory and startup behavior.

The generated code may still expose the same control/telemetry API, but the
table, parameters, and node bindings are compiled into the image.

### 3. Full generated C implementation

The compiler emits concrete C structs, node functions, configuration values,
CDC links, and the execution table. This mode is for maximum compile-time
optimization and for targets where a generic runtime is too expensive.

The generated implementation must preserve the same logical model as modes 1
and 2. It must not become a separate semantic implementation.

The three modes therefore share one model and one validation contract; they
differ only in where node implementation and table storage are supplied.

## JSON/YAML model for structures

Structures are declared by name and fields, rather than by an opaque byte
array. Example:

```json
{
  "version": 1,
  "id": "ImuPipeline",
  "types": {
    "ImuSample": {
      "ax": "f32",
      "ay": "f32",
      "az": "f32",
      "gx": "f32",
      "gy": "f32",
      "gz": "f32"
    }
  },
  "in": {"sample": "ImuSample"},
  "out": {"yaw_rate": "f32"},
  "nodes": [
    {
      "id": "yaw_rate",
      "type": "Expression",
      "params": {"expression": "sample.gz"}
    }
  ],
  "links": [
    {"from": "in.sample", "to": "yaw_rate.sample"},
    {"from": "yaw_rate.out", "to": "out.yaw_rate"}
  ]
}
```

The loader validates field names and field types. A generated implementation
may flatten fields into scalar slots, while a generic implementation may keep
the packed `CsValue` representation. That choice belongs to the selected
artifact mode, not to the model author.

## Expressions

Expressions are part of the model, not arbitrary C source. The expression
compiler must lower them to a bounded intermediate form:

- constants;
- input and field references;
- parameters;
- arithmetic and comparison operations;
- selected mathematical functions;
- explicit conversion or clamp operations where needed.

The runtime representation should be a fixed instruction/operand table with a
bounded evaluation stack or scratch area. This stack is only temporary
expression-evaluation storage; it is not a state machine and does not describe
control modes. No dynamic allocation is allowed on STM32.

For full C generation, the same expression IR can be rendered as C. For the
runtime-table mode, the runtime interprets the IR. Both paths must use the
same validation rules and numeric semantics.

Expression work is not the same as adding composite domain nodes. Composite
device behavior belongs in application schemas or generated composition; CASF
gets only reusable mathematical and physical primitives.

## Semantic spaces

The model must distinguish the following spaces. They may use the same scalar
types, but they have different ownership and update rules.

### Signals

Signals flow between nodes and CDC links. They have a type, an optional unit,
a domain, and a producer/consumer relationship. A signal may be continuous per
tick or discrete, but that distinction must be explicit.

### Parameters

Parameters are configuration values owned by a node or pipeline. They may be
changed through the control API, but changing a parameter is not the same as
injecting a signal. Parameters need validation, revisioning, and a defined
application boundary: immediate, next tick, or reinitialization.

### Internal state

State belongs to a node or state machine and persists between ticks. It is not a
signal unless the model explicitly exposes a read-only state output. State must
have an initialization value and a commit/rollback rule.

### Execution context

The executor supplies context such as `dt`, tick number, timestamp, validity
flags, active domain, and execution mode. Context is not an ordinary signal by
default. A node declares which context values it uses, and a schema may expose
a context adapter when a value genuinely needs to participate in the graph.

`dt` is therefore normally a domain/execution-context value. It should become a
graph signal only through an explicit adapter such as `Context.dt`, with the
same validation and unit rules as any other signal.

### Commands and events

Commands and events are discrete control-plane inputs: enable, initialize,
select mode, activate artifact, reset, and similar actions. They should not be
encoded as magic numeric signal values. A command may trigger a state-machine
transition or a parameter transaction.

## State machines

Modes and lifecycle behavior need an explicit state-machine model instead of
being hidden in unrelated nodes. A state machine consists of named states, an
initial state, transitions triggered by commands/events or guarded conditions,
optional entry/exit actions, and a defined output policy for every state.

Example shape:

```json
{
  "state_machine": {
    "id": "ControlMode",
    "initial": "disabled",
    "states": ["disabled", "initializing", "active", "fault"],
    "transitions": [
      {"from": "disabled", "event": "initialize", "to": "initializing"},
      {"from": "initializing", "event": "ready", "to": "active"},
      {"from": "active", "event": "fault", "to": "fault"}
    ]
  }
}
```

The state machine is orchestration, not a replacement for mathematical nodes or
the expression evaluation stack. It may still be useful for describing modes,
lifecycle behavior, guarded transitions, and actions around a control graph.
Its implementation may be a generated table or a runtime implementation, but
transition semantics must remain identical in all three artifact modes.

## Value and structure strategy

The current stable implementation keeps `CsValue` everywhere. Before changing
it, measure the actual firmware footprint:

1. `sizeof(CsValue)`, pool sizes, CDC state sizes, FIFO sizes;
2. `.bss`, stack, and code size for the current firmware;
3. maximum signal and channel counts for the intended yaw/pitch artifacts;
4. peak execution time for the generic table.

Optimization options, in preferred order:

1. Host-side slot compaction and dead-signal elimination.
2. Static capacities generated from the selected artifact, instead of global
   worst-case capacities.
3. Separate signal metadata from value storage.
4. Avoid storing duplicate signal names and schema metadata on STM32.
5. Replace two full value pools with a transaction strategy that copies only
   mutable outputs/state, but only after proving rollback semantics.
6. Use a fixed arena only when its lifetime and upper bound are explicit; do
   not use general heap allocation in the control loop.
7. Revisit packed structures only after the above measurements. Possible
   representations are flattened scalar slots, generated concrete structs, or
   a packed wire-only representation. They must not be mixed partially.

“Dynamic signal deletion” means compile-time/host-side graph reduction, not
freeing slots during STM32 execution.

## Work sequence

1. Freeze the current `CsValue` baseline and document measurements. **Done:**
   the runtime decision and host/ARM size measurements are recorded in
   `docs/cs-value-runtime-decision.ua.md`; no storage/arena abstraction is
   introduced at this stage.
2. Add model tests for named structures and field references in JSON/YAML.
3. Define the expression IR and host validator.
4. Add runtime-table expression execution with bounded storage. **Done:**
   `.csn` v9 carries bounded expression IR and the loader binds it to a
   caller-owned `CsExpressionNode` storage.
5. Add static-table generation from the same resolved model. **Done for the
   current generated-C path, including expressions.**
6. Add full C generation and compare it against runtime-table outputs.
   **Expression path done:** generated-C and runtime-table expression paths are
   both covered by C execution tests; broader artifact parity remains open.
7. Add artifact metadata describing mode, capacities, value representation,
   and required node implementations. **Done for the host manifest:** modes,
   versions, required node types, expression limits, and graph capacities are
   emitted; the general object protocol remains outside this metadata.
8. Validate those requirements against a concrete runtime capability report.
   **Done:** C runtime exposes bounded limits/version flags and the host
   validator compares them with manifest requirements.
9. Only then evaluate a compact value representation on STM32.
10. Integrate the selected artifact mode into the product control service and
    selected transport.

Every step must have a small testable commit and a documented rollback point.

## Current repository state and rollback

The branch is `develop` in `casf-control`. The scalar experiment was reverted
with these commits:

- `83d8bb7` — revert scalar session integration;
- `2db2f2b` — revert scalar node helper;
- `11bfafc` — revert scalar storage;
- `11ac399` — revert scalar ABI.

The last stable feature baseline before that experiment is tagged as
`pre-cs-scalar-value-refactor` at `9aeac16`. The current tree is equivalent in
source behavior to that baseline plus the earlier registry/interface/runtime
features, with the experimental scalar changes removed.

## Handoff rules for the next agent

- Do not start by redesigning `CsValue` again.
- Do not create a second executor or a type-specific CDC implementation.
- Do not add composite product/domain nodes to `casf-control`.
- Before changing the wire format, add a compatibility test and a versioning
  decision.
- Before changing memory representation, record measurements and define the
  rollback commit.
- Keep host behavior, generic C behavior, static-table behavior, and generated
  C behavior numerically comparable.

## Local history consolidation

The current local history contains exploratory scalar commits followed by
explicit reverts. They are useful for rollback but too noisy for the final
branch. Before sharing the branch, consolidate the local commits relative to
`origin/develop` into a small number of semantic commits:

1. `feat: add CASF runtime node registry and interface schemas`;
2. `feat: add CASF builtin operators and functional schema support`;
3. `test: validate CASF artifacts and runtime integration`.

The final tree, not the exploratory commit sequence, is authoritative. Do the
history rewrite only after the tree and tests are stable, and never push the
rewritten branch automatically.
