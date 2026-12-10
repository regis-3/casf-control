#ifndef CONTROL_MODEL_OPS_H
#define CONTROL_MODEL_OPS_H

#include <stdint.h>

typedef enum {
    CONTROL_MODEL_OP_CONST_SOURCE = 0,
    CONTROL_MODEL_OP_INTEGRATOR = 1,
    CONTROL_MODEL_OP_KINEMATICS_COS = 2,
    CONTROL_MODEL_OP_PID_ADVANCED = 3,
    CONTROL_MODEL_OP_PID_BASIC = 4,
    CONTROL_MODEL_OP_SUBTRACTOR = 5,
    CONTROL_MODEL_OP_CLAMP = 6,
    CONTROL_MODEL_OP_MOTOR_INERTIA_1D = 7,
    CONTROL_MODEL_OP_GAIN = 8,
    CONTROL_MODEL_OP_MUX2 = 9,
    CONTROL_MODEL_OP_ZOH = 10,
    CONTROL_MODEL_OP_UNIT_DELAY = 11,
    CONTROL_MODEL_OP_COUNT = 12
} ControlModelOpId;

typedef void (*ControlModelOpStep)(float dt, float *pool, const uint32_t *in,
                           const uint32_t *out, const uint32_t *cfg,
                           const uint32_t *state, float *next_state);

typedef struct {
    uint32_t input_count;
    uint32_t output_count;
    uint32_t config_count;
    uint32_t state_count;
    ControlModelOpStep step;
} ControlModelOpSpec;

extern const ControlModelOpSpec control_model_ops[CONTROL_MODEL_OP_COUNT];

#endif
