# ctrlmodel Complete Guide

## 1. How Python Generates the Table and C Executes It
* **Python compilation (`SchemaCompiler` -> `Pipeline`):** Flattens hierarchical JSON nodes (`NodeFlattener`), inserts `ZOH` / `UnitDelay` CDC barriers on receiver domains (`_link_and_partition`), and sorts each domain topologically (`_toposort`).
* **Table export (`CTableExporter.export`):** Writes `g_ctrl_exec_table_data.h` and `g_ctrl_exec_table_data.c` defining `const cm_table_t g_ctrl_exec_table`, slot index macros, domain IDs, initial `pool` values, and config mask flags.
* **C execution (`cm_vm_attach` + `cm_vm_step_domain`):** The C runtime receives a `const cm_table_t *` pointer and a caller-owned `float pool[]` buffer, then steps individual domains or the entire table deterministically.

## 2. Where the C Operation Dictionary Lives
The central C operation dictionary lives in **`../../c_runtime`** (with IDs declared in **`../../c_runtime`**):
* `s_op_dict[CM_OP_TABLE_CAPACITY]` is an array of function pointers (`cm_op_fn`) indexed by `op_id`.
* During `CTableExporter._render_source()`, each compiled row gets `cm_registry_resolve(op_id)` so the table binds to the function registered in the dictionary.

## 3. How to Register Additional Operations in C
1. **Define an `op_id` constant** in `../../c_runtime` (for example `CM_OP_LPF = 11u` or any ID `< CM_OP_TABLE_CAPACITY`).
2. **Write a C function matching `cm_op_fn`:**
```c
static void op_my_custom(
    float dt, float *pool,
    const uint16_t *ins, uint8_t in_count,
    const uint16_t *outs, uint8_t out_count,
    const uint16_t *cfgs, uint8_t cfg_count,
    const uint16_t *states, uint8_t state_count
) {
    (void)dt; (void)states; (void)state_count;
    if (in_count >= 1u && out_count >= 1u && cfg_count >= 1u) {
        pool[outs[0]] = pool[ins[0]] * pool[cfgs[0]];
    }
}
```
3. **Register it in the dictionary:**
   * Either add `[CM_OP_MY_CUSTOM] = op_my_custom,` directly inside `s_op_dict[]` in `../../c_runtime`, **or**
   * Call `cm_registry_register(CM_OP_MY_CUSTOM, op_my_custom);` at startup (before `cm_vm_step_domain()`), as shown in `../../c_runtime`.
4. **Map the Python op name in `CTableExporter`:** Pass `op_id_map={"_my_op": "CM_OP_MY_CUSTOM"}` (or add it to `DEFAULT_OP_MAP` in `src/ctrlmodel/c_exporter.py`) so exported tables emit `CM_OP_MY_CUSTOM`.
