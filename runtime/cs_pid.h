/* Typed parameters and state for the scalar PID.
 * cs_pid_step can be called directly. The table executor uses cs_pid_type
 * to prepare and commit a CsPid node as part of a domain tick.
 */

#ifndef CS_PID_H
#define CS_PID_H

#include "cs_node.h"

typedef struct {
    float kp;
    float ki;
    float kd;
    float i_limit;
    float d_tau;
} CsPidParams;

typedef struct {
    float integral;
    float previous_error;
    float derivative;
} CsPidState;

typedef struct {
    CsNode node;
    CsPidParams params;
    CsPidState state;
    CsPidState pending; /* Published only after the whole tick succeeds. */
} CsPid;

extern const CsNodeType cs_pid_type;

/* A zero dt holds state. On invalid input or arithmetic, returns NaN and holds state.
 * The caller supplies initialized parameters and state. */
float cs_pid_step(float error, float dt, const CsPidParams *params, CsPidState *state);

#endif
