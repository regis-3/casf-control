#include "ctrlmodel.h"
#include "cm_ops_registry.h"
#include "g_ctrl_exec_table_data.h"
#include <stdio.h>

/* Example custom operation registered dynamically into the C dictionary */
static void op_scale_plus_bias(
    float dt, float *pool,
    const uint16_t *ins, uint8_t in_count,
    const uint16_t *outs, uint8_t out_count,
    const uint16_t *cfgs, uint8_t cfg_count,
    const uint16_t *states, uint8_t state_count
) {
    (void)dt; (void)states; (void)state_count;
    if (in_count >= 1u && out_count >= 1u && cfg_count >= 2u) {
        pool[outs[0]] = pool[ins[0]] * pool[cfgs[0]] + pool[cfgs[1]];
    }
}

int main(void) {
    /* 1. Register optional custom op in the C dictionary and bind table rows */
    cm_registry_register(12u, op_scale_plus_bias);
    g_ctrl_exec_table_bind_ops();

    /* 2. Allocate contiguous pool memory and attach Python-generated execution table */
    static float pool_buf[CTRL_POOL_SIZE];
    cm_vm_t vm;

    if (!cm_vm_attach(&vm, &g_ctrl_exec_table, pool_buf, sizeof(pool_buf) / sizeof(pool_buf[0]))) {
        fprintf(stderr, "Failed to attach execution table\n");
        return 1;
    }

    /* 3. Feed inputs and execute domains generated from Python */
    vm.pool[CTRL_SLOT_IN_JOY_YAW] = 1.0f;
    cm_vm_step_domain(&vm, CTRL_DOM_CAN_IRQ, 0.02f);

    vm.pool[CTRL_SLOT_CTRL_IN_GYRO_Z] = 0.05f;
    vm.pool[CTRL_SLOT_CTRL_IN_GYRO_Y] = 0.0f;
    vm.pool[CTRL_SLOT_CTRL_IN_ENC_PITCH] = 0.0f;
    cm_vm_step_domain(&vm, CTRL_DOM_FAST_1KHZ, 0.001f);

    printf("C runner executed table '%s' successfully!\n", "g_ctrl_exec_table");
    printf("cmd_yaw   = %.4f\n", vm.pool[CTRL_SLOT_CTRL_OUT_CMD_YAW]);
    printf("cmd_pitch = %.4f\n", vm.pool[CTRL_SLOT_CTRL_OUT_CMD_PITCH]);
    return 0;
}
