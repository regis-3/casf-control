/* Built-in scalar node layouts and type descriptors.
 * Each concrete stateful node owns its parameters and committed state.
 * The table executor calls its methods through the shared CsNodeType.
 */

#ifndef CS_OPERATORS_H
#define CS_OPERATORS_H

#include "cs_nodes.h"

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

typedef struct {
    CsNode node;
    float k;
} CsGain;

typedef struct {
    CsNode node;
    float limit;
} CsClamp;

typedef struct {
    CsNode node;
    float gain;
    struct { float val; } state;
    float pending;
} CsIntegrator;

typedef struct {
    CsNode node;
    struct { float prev; } state;
    float pending;
} CsUnitDelay;

/* A zero dt holds state. On invalid input or arithmetic, returns NaN and holds state.
 * The caller supplies initialized parameters and state. */
float cs_pid_step(float error, float dt, const CsPidParams *params, CsPidState *state);

float cs_gain_step(const CsGain *gain, float input);

extern const CsNodeType CsPidType;
extern const CsNodeType CsGainType;
extern const CsNodeType CsSubtractorType;
extern const CsNodeType CsClampType;
extern const CsNodeType CsAdderType;
extern const CsNodeType CsIntegratorType;
extern const CsNodeType CsUnitDelayType;
extern const CsNodeType CsTemperatureRelayType;

#endif /* CS_OPERATORS_H */
