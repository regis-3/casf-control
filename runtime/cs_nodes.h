/* Built-in scalar node layouts and type descriptors.
 * Each concrete stateful node owns its parameters and committed state.
 * The table executor calls its methods through the shared CsNodeType.
 */

#ifndef CS_NODES_H
#define CS_NODES_H

#include "cs_node.h"
#include "cs_pid.h"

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

extern const CsNodeType cs_integrator_type;
extern const CsNodeType cs_unit_delay_type;
extern const CsNodeType cs_adder_type;
extern const CsNodeType cs_gain_type;
extern const CsNodeType cs_subtractor_type;
extern const CsNodeType cs_clamp_type;

float cs_gain_step(const CsGain *gain, float input);

#endif
