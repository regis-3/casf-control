# `control_model` — Domain, Project Overview, Requirements, Risks & Execution Trade-offs

The current execution rules, CDC timing examples, and snapshot format are documented in the [Ukrainian manual](manual/ua/manual.ua.md).

## 1. Domain & Problem Space

`control_model` operates in the domain of **deterministic real-time control systems, signal processing pipelines, and embedded firmware execution** (multi-rate control loops, sensor/inertial pipelines, actuation blocks, and simulation/testing environments).

Unlike general-purpose task DAGs or visual "Blueprint" scripting graphs, control systems are characterized by:

* **Closed loops & feedback paths** (where state and time delays—not acyclicity—break algebraic loops);

* **Multi-rate / mixed domains** (periodic fast/slow loops and event-driven transitions);

* **Explicit time semantics** (`dt`, clamping, state initialization, reset, snapshot/restore);

* **Hardware deployment constraints** (predictable memory layout, static/flat arrays, minimal runtime overhead on microcontrollers such as STM32).

## 2. Project Overview

`control_model` is a lightweight, environment-agnostic functional control-system core library. It separates **what the system computes** (hierarchical nodes, inherited/overridden parameters, states, domains, Cross-Domain Crossing channels, and explicit system boundaries) from **how and where it runs** (direct Python execution, flat-pool table execution, external runtime/supervision, or C code export for embedded targets).

The component's goal is a **working tool for creating, validating, simulating, and exporting models**, not integration of one historical application. STM32 is one possible target environment. `outdated/` is a source of ideas, schemas, and test cases; migrating it wholesale is not a requirement.

`CASF` names the broader project. This component and its API are named `control_model`; the [manual](manual/ua/manual.ua.md) maps its model, compiler, execution, and simulation directories.

## 3. Requirements

### One-domain-tick semantics

Within a domain step, links without CDC are combinational: nodes run in dependency order, so a producer's output reaches its consumer in the **same tick**. Schema declaration order must not introduce a delay. A closed combinational loop is a model error.

A next-tick delay must be explicit through a `UnitDelay` node or channel. Its rule is `out[n] = state[n]` and `state[n+1] = in[n]`: old state is visible at the start of a tick and new state is captured after combinational evaluation. This permits feedback through `UnitDelay` without an algebraic loop. Cross-domain links additionally need defined producer write, consumer read, and channel overflow rules.

Other stateful operators compute outputs and next state from current inputs and old state; all next-state writes are committed at the end of the domain tick.

### Functional Requirements

1. **Hierarchical Modeling & Parameter Propagation:** Support nested nodes, parameter inheritance down the hierarchy, and local parameter overrides without mutating parent definitions unexpectedly.

2. **Explicit Domains (`Domain`):** Support periodic and event domains with configurable `dt` and clamping (`min_dt`, `max_dt`).

3. **Explicit CDC Channels (`CdcChannel`):** Provide explicit `ZOH`, `UnitDelay`, `FIFO`, and `Pulse` channels for cross-domain data transfer and delay semantics.

4. **System Boundary Slicing (`SchemaCompiler.compile(target_unit=...)`):** Extract a hierarchical sub-graph by `unit` (e.g., a controller without plant dynamics) and expose clear external boundary inputs and outputs.

5. **Deterministic Execution & State Control:** Support `reset()`, deterministic step execution per domain, and state `snapshot()` / `restore()` where supported by the runner.

6. **Extensible Operators (`OPS`):** Allow registering control operators with explicit input/output port lists, config defaults, and state defaults.

### Non-Functional Requirements

1. **Core / Runtime Decoupling:** Keep core math, CDC, slicing, and runners free of simulator loops, event buses, `ARM`/`DISARM`/`FAILSAFE` supervisors, telemetry, or OS calls.

2. **Determinism & Bounded Resources:** Avoid unbounded dynamic growth during steady-state stepping; keep memory layout and execution order predictable.

3. **Embedded Portability (STM32 / C):** Structure flat pool slots, indices, and operator steps so they can map cleanly to static C arrays and `float` types without dynamic heap allocation in control loops.

4. **Testability:** Every CDC mode, delay rule, boundary slice, and runner must be unit-testable in isolation.

## 4. Critical Hotspots

* **CDC Read / Write / Commit Ordering:** In mixed-rate or multi-domain steps, the exact order of `write()`, `read()`, and `commit()` determines whether a consumer sees current, latched (`ZOH`), 1-tick delayed (`UnitDelay`), queued (`FIFO`), or one-shot (`Pulse`) data.

* **Feedback Loops & Execution Order:** Control loops naturally contain cycles through states or delays. Mistaking a valid state-delayed loop for an invalid cycle—or running nodes in an inconsistent order within a domain—changes dynamic phase and stability.

* **Boundary Cut Semantics (`target_unit`):** When compiling part of a system (e.g., removing plant nodes), links crossing the cut become external boundary signals. Missing or misclassifying a cut wire breaks closed-loop or open-loop test harnesses.

* **Slot & Index Alignment (`TableRunner` / `Pipeline`):** In flat-pool execution, any mismatch between port/param/state slot indices and operator implementations causes silent wrong-signal reads or corrupted state snapshots.

* **Core vs. Runtime Leakage:** Placing safety supervisors, timers, I/O drivers, or simulation schedulers inside core nodes couples the math model to a single environment and makes STM32 reuse harder.

## 5. Risks & Limitations

### Risks

1. **Over-engineering / Abstraction Creep:** Adding extra layers, factories, or meta-frameworks before locking down tests and core invariants can slow down development and obscure data flow.

2. **Stale or Race-Prone Cross-Domain Data:** Incorrect CDC choice or calling `commit()` at the wrong point in a multi-domain tick can introduce hidden 1-sample lag or stale reads.

3. **Drift Between Python Model and C Target:** If operator math, `dt` clamping, saturation/clamping, or CDC semantics differ between Python runners and generated C code, HIL/firmware behavior will diverge from simulation.

4. **FIFO Overflow or Dropped Pulses:** Unbounded or mismatched rates on `FIFO` / `Pulse` channels can drop events or hold stale values if consumer/producer cadence is not designed carefully.

### Limitations

1. **Not a General-Purpose Workflow / Task DAG Engine:** Heavy async task orchestration, dynamic dependency graphs, or arbitrary data-science pipelines fit standard DAG tools better than a deterministic control core.

2. **Not a Visual Low-Code / Blueprint Editor:** There is no visual canvas editor; models are defined structurally in code/data, which favors engineering clarity and version control over drag-and-drop authoring.

3. **Not a Full RTOS or Hardware HAL:** `control_model` does not replace FreeRTOS/Zephyr/bare-metal schedulers, interrupts, or STM32 HAL/LL peripheral drivers.

4. **Requires Explicit Discipline on Loops & Domains:** Users must explicitly model delays/states and domain boundaries rather than relying on automatic flow guessing.

## 6. Execution Options: Pros & Cons

### Option A: Direct Execution (`DirectRunner`)

* **Pros:** Simple and transparent for reading and debugging; convenient for fast unit tests and verifying node logic.

* **Cons:** More dictionary/object accesses per step; less direct mapping to flat static microcontroller arrays.

### Option B: Flat-Pool Table Execution (`TableRunner` / `Pipeline`)

* **Pros:** Single flat slot array (`pool[]`), deterministic row order, convenient `snapshot()` / `restore()`, easier preparation for C export and STM32.

* **Cons:** Requires careful slot indexing; debugging index tables is less intuitive than direct object traversal.

### Option C: External Runtime / Supervisor Over Core (`simulation/`)

* **Pros:** Cleanly separates safety states (`ARM`/`DISARM`/`FAILSAFE`), events, telemetry recording, and simulation scenarios from core math.

* **Cons:** Requires an additional integration layer between the runtime and core for each specific project or simulator.

### Option D: C Code Export / Generation for Target Hardware (STM32)

* **Pros:** Minimal runtime overhead, static memory footprint, predictable real-time execution on microcontrollers.

* **Cons:** Additional generation/verification step and strict need to keep operator math and types aligned between Python and C.
