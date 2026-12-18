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
    float kp;
    float ki;
    float i_limit;
} CsPiParams;

typedef struct {
    float integral;
} CsPiState;

typedef struct {
    CsNode node;
    CsPiParams params;
    CsPiState state;
    CsPiState pending;
} CsPi;

typedef struct {
    float kp;
    float kd;
} CsPdParams;

typedef struct {
    CsNode node;
    CsPdParams params;
} CsPd;

typedef struct {
    CsNode node;
    float value;
} CsConstant;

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
    float prev;
    float first;
} CsDerivativeState;

typedef struct {
    CsNode node;
    CsDerivativeState state;
    CsDerivativeState pending;
} CsDerivative;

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
extern const CsNodeType CsPiType;
extern const CsNodeType CsPdType;
extern const CsNodeType CsTruncateI32Type;
extern const CsNodeType CsGainType;
extern const CsNodeType CsConstantType;
extern const CsNodeType CsSubtractorType;
extern const CsNodeType CsClampType;
extern const CsNodeType CsAdderType;
extern const CsNodeType CsIntegratorType;
extern const CsNodeType CsDerivativeType;
extern const CsNodeType CsTimeScaleType;
extern const CsNodeType CsUnitDelayType;
extern const CsNodeType CsRelayType;
#define CS_DECLARE_MATH_TYPE(name) extern const CsNodeType Cs##name##Type
CS_DECLARE_MATH_TYPE(Multiply);
CS_DECLARE_MATH_TYPE(Divide);
CS_DECLARE_MATH_TYPE(Modulo);
CS_DECLARE_MATH_TYPE(Power);
CS_DECLARE_MATH_TYPE(Minimum);
CS_DECLARE_MATH_TYPE(Maximum);
CS_DECLARE_MATH_TYPE(Atan2);
CS_DECLARE_MATH_TYPE(Negate);
CS_DECLARE_MATH_TYPE(Absolute);
CS_DECLARE_MATH_TYPE(SquareRoot);
CS_DECLARE_MATH_TYPE(Exponential);
CS_DECLARE_MATH_TYPE(NaturalLog);
CS_DECLARE_MATH_TYPE(Log10);
CS_DECLARE_MATH_TYPE(Sine);
CS_DECLARE_MATH_TYPE(Cosine);
CS_DECLARE_MATH_TYPE(Tangent);
CS_DECLARE_MATH_TYPE(ArcSine);
CS_DECLARE_MATH_TYPE(ArcCosine);
CS_DECLARE_MATH_TYPE(ArcTangent);
CS_DECLARE_MATH_TYPE(HyperbolicSine);
CS_DECLARE_MATH_TYPE(HyperbolicCosine);
CS_DECLARE_MATH_TYPE(HyperbolicTangent);
CS_DECLARE_MATH_TYPE(InverseHyperbolicSine);
CS_DECLARE_MATH_TYPE(InverseHyperbolicCosine);
CS_DECLARE_MATH_TYPE(InverseHyperbolicTangent);
CS_DECLARE_MATH_TYPE(Floor);
CS_DECLARE_MATH_TYPE(Ceil);
CS_DECLARE_MATH_TYPE(Sign);
#undef CS_DECLARE_MATH_TYPE
extern const CsNodeType CsMultiplexerType;
extern const CsNodeType CsLessThanType;
extern const CsNodeType CsLessThanOrEqualType;
extern const CsNodeType CsEqualType;
extern const CsNodeType CsNotEqualType;
extern const CsNodeType CsGreaterThanType;
extern const CsNodeType CsGreaterThanOrEqualType;
extern const CsNodeType CsBooleanAndType;
extern const CsNodeType CsBooleanOrType;
extern const CsNodeType CsBooleanNotType;

#endif /* CS_OPERATORS_H */
