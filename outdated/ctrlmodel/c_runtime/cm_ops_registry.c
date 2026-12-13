#include "cm_ops_registry.h"
#include <math.h>
#include <stddef.h>

static float clampf(float v, float lo, float hi) {
    return (v < lo) ? lo : ((v > hi) ? hi : v);
}

static void op_const(
    float dt, float *pool,
    const uint16_t *ins, uint8_t in_count,
    const uint16_t *outs, uint8_t out_count,
    const uint16_t *cfgs, uint8_t cfg_count,
    const uint16_t *states, uint8_t state_count
) {
    (void)dt; (void)ins; (void)in_count; (void)out_count; (void)states; (void)state_count;
    if (out_count >= 1u && cfg_count >= 1u) {
        pool[outs[0]] = pool[cfgs[0]];
    }
}

static void op_integrator(
    float dt, float *pool,
    const uint16_t *ins, uint8_t in_count,
    const uint16_t *outs, uint8_t out_count,
    const uint16_t *cfgs, uint8_t cfg_count,
    const uint16_t *states, uint8_t state_count
) {
    if (in_count >= 1u && out_count >= 1u && cfg_count >= 1u && state_count >= 1u) {
        pool[states[0]] += pool[ins[0]] * pool[cfgs[0]] * dt;
        pool[outs[0]] = pool[states[0]];
    }
}

static void op_kinematics_cos(
    float dt, float *pool,
    const uint16_t *ins, uint8_t in_count,
    const uint16_t *outs, uint8_t out_count,
    const uint16_t *cfgs, uint8_t cfg_count,
    const uint16_t *states, uint8_t state_count
) {
    (void)dt; (void)states; (void)state_count;
    if (in_count >= 2u && out_count >= 1u && cfg_count >= 1u) {
        float c = fabsf(cosf(pool[ins[1]]));
        if (c < pool[cfgs[0]]) {
            c = pool[cfgs[0]];
        }
        pool[outs[0]] = pool[ins[0]] / c;
    }
}

static void op_pid(
    float dt, float *pool,
    const uint16_t *ins, uint8_t in_count,
    const uint16_t *outs, uint8_t out_count,
    const uint16_t *cfgs, uint8_t cfg_count,
    const uint16_t *states, uint8_t state_count
) {
    if (in_count >= 1u && out_count >= 1u && cfg_count >= 3u && state_count >= 1u) {
        const float kp = pool[cfgs[0]];
        const float ki = pool[cfgs[1]];
        const float i_lim = pool[cfgs[2]];
        const float err = pool[ins[0]];

        const float integ = clampf(pool[states[0]] + err * ki * dt, -i_lim, i_lim);
        pool[states[0]] = integ;
        pool[outs[0]] = kp * err + integ;
    }
}

static void op_subtractor(
    float dt, float *pool,
    const uint16_t *ins, uint8_t in_count,
    const uint16_t *outs, uint8_t out_count,
    const uint16_t *cfgs, uint8_t cfg_count,
    const uint16_t *states, uint8_t state_count
) {
    (void)dt; (void)cfgs; (void)cfg_count; (void)states; (void)state_count;
    if (in_count >= 2u && out_count >= 1u) {
        pool[outs[0]] = pool[ins[0]] - pool[ins[1]];
    }
}

static void op_clamp(
    float dt, float *pool,
    const uint16_t *ins, uint8_t in_count,
    const uint16_t *outs, uint8_t out_count,
    const uint16_t *cfgs, uint8_t cfg_count,
    const uint16_t *states, uint8_t state_count
) {
    (void)dt; (void)states; (void)state_count;
    if (in_count >= 1u && out_count >= 1u && cfg_count >= 1u) {
        const float lim = pool[cfgs[0]];
        pool[outs[0]] = clampf(pool[ins[0]], -lim, lim);
    }
}

static void op_motor_1d(
    float dt, float *pool,
    const uint16_t *ins, uint8_t in_count,
    const uint16_t *outs, uint8_t out_count,
    const uint16_t *cfgs, uint8_t cfg_count,
    const uint16_t *states, uint8_t state_count
) {
    if (in_count >= 1u && out_count >= 2u && cfg_count >= 3u && state_count >= 2u) {
        const float J = pool[cfgs[0]];
        const float b = pool[cfgs[1]];
        const float scale = pool[cfgs[2]];
        const float tau = pool[ins[0]] * scale;
        const float alpha = (tau - b * pool[states[0]]) / J;

        pool[states[0]] += alpha * dt;
        pool[states[1]] += pool[states[0]] * dt;
        pool[outs[0]] = pool[states[0]];
        pool[outs[1]] = pool[states[1]];
    }
}

static void op_gain(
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

static void op_mux2(
    float dt, float *pool,
    const uint16_t *ins, uint8_t in_count,
    const uint16_t *outs, uint8_t out_count,
    const uint16_t *cfgs, uint8_t cfg_count,
    const uint16_t *states, uint8_t state_count
) {
    (void)dt; (void)cfgs; (void)cfg_count; (void)states; (void)state_count;
    if (in_count >= 3u && out_count >= 1u) {
        const int sel = (int)lroundf(pool[ins[0]]);
        pool[outs[0]] = (sel == 1) ? pool[ins[2]] : pool[ins[1]];
    }
}

static void op_zoh(
    float dt, float *pool,
    const uint16_t *ins, uint8_t in_count,
    const uint16_t *outs, uint8_t out_count,
    const uint16_t *cfgs, uint8_t cfg_count,
    const uint16_t *states, uint8_t state_count
) {
    (void)dt; (void)cfgs; (void)cfg_count; (void)states; (void)state_count;
    if (in_count >= 1u && out_count >= 1u) {
        pool[outs[0]] = pool[ins[0]];
    }
}

static void op_unit_delay(
    float dt, float *pool,
    const uint16_t *ins, uint8_t in_count,
    const uint16_t *outs, uint8_t out_count,
    const uint16_t *cfgs, uint8_t cfg_count,
    const uint16_t *states, uint8_t state_count
) {
    (void)dt; (void)cfgs; (void)cfg_count;
    if (in_count >= 1u && out_count >= 1u && state_count >= 1u) {
        pool[outs[0]] = pool[states[0]];
        pool[states[0]] = pool[ins[0]];
    }
}

/* Example custom operation: First-Order Low-Pass Filter (LPF) */
static void op_lpf_example(
    float dt, float *pool,
    const uint16_t *ins, uint8_t in_count,
    const uint16_t *outs, uint8_t out_count,
    const uint16_t *cfgs, uint8_t cfg_count,
    const uint16_t *states, uint8_t state_count
) {
    (void)dt;
    if (in_count >= 1u && out_count >= 1u && cfg_count >= 1u && state_count >= 1u) {
        const float alpha = clampf(pool[cfgs[0]], 0.0f, 1.0f);
        const float y = alpha * pool[ins[0]] + (1.0f - alpha) * pool[states[0]];
        pool[states[0]] = y;
        pool[outs[0]] = y;
    }
}

/* Central C Operation Dictionary (index = op_id) */
static cm_op_fn s_op_dict[CM_OP_TABLE_CAPACITY] = {
    [CM_OP_CONST]          = op_const,
    [CM_OP_INTEGRATOR]     = op_integrator,
    [CM_OP_KINEMATICS_COS] = op_kinematics_cos,
    [CM_OP_PID]            = op_pid,
    [CM_OP_SUBTRACTOR]     = op_subtractor,
    [CM_OP_CLAMP]          = op_clamp,
    [CM_OP_MOTOR_1D]       = op_motor_1d,
    [CM_OP_GAIN]           = op_gain,
    [CM_OP_MUX2]           = op_mux2,
    [CM_OP_ZOH]            = op_zoh,
    [CM_OP_UNIT_DELAY]     = op_unit_delay,
    [CM_OP_LPF]            = op_lpf_example,
};

bool cm_registry_register(uint16_t op_id, cm_op_fn fn) {
    if (op_id >= CM_OP_TABLE_CAPACITY || !fn) return false;
    s_op_dict[op_id] = fn;
    return true;
}

cm_op_fn cm_registry_resolve(uint16_t op_id) {
    if (op_id >= CM_OP_TABLE_CAPACITY) return NULL;
    return s_op_dict[op_id];
}
