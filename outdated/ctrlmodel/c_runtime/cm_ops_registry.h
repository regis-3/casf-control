#ifndef CM_OPS_REGISTRY_H
#define CM_OPS_REGISTRY_H

#include "ctrlmodel.h"
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Central dictionary (lookup table) mapping op_id -> cm_op_fn */
enum {
    CM_OP_CONST = 0u,
    CM_OP_INTEGRATOR = 1u,
    CM_OP_KINEMATICS_COS = 2u,
    CM_OP_PID = 3u,
    CM_OP_SUBTRACTOR = 4u,
    CM_OP_CLAMP = 5u,
    CM_OP_MOTOR_1D = 6u,
    CM_OP_GAIN = 7u,
    CM_OP_MUX2 = 8u,
    CM_OP_ZOH = 9u,
    CM_OP_UNIT_DELAY = 10u,
    /* Custom operations start here (example): */
    CM_OP_LPF = 11u,
    CM_OP_MAX_BUILTIN
};

#ifndef CM_OP_TABLE_CAPACITY
#define CM_OP_TABLE_CAPACITY 64u
#endif

/* Register or override a custom operation function in the C dictionary at runtime/startup */
bool cm_registry_register(uint16_t op_id, cm_op_fn fn);

/* Resolve op_id -> function pointer from the dictionary */
cm_op_fn cm_registry_resolve(uint16_t op_id);

/* Compile-time constant expression helper for static C99 table initializers */
#define cm_registry_fn(op_id) (cm_registry_resolve((op_id)))

#ifdef __cplusplus
}
#endif

#endif /* CM_OPS_REGISTRY_H */
