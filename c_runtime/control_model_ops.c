#include "control_model_ops.h"

#include <math.h>

static float clamp_symmetric_f32(float value, float limit) {
    if (!isfinite(value)) return 0.0f;
    return fmaxf(-limit, fminf(limit, value));
}

static void const_source(float dt, float *p, const uint32_t *in, const uint32_t *out,
                         const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)in; (void)state; (void)next;
    p[out[0]] = p[cfg[0]];
}

static void integrator(float dt, float *p, const uint32_t *in, const uint32_t *out,
                       const uint32_t *cfg, const uint32_t *state, float *next) {
    next[0] = p[state[0]] + p[in[0]] * p[cfg[0]] * dt;
    p[out[0]] = next[0];
}

static void kinematics_cos(float dt, float *p, const uint32_t *in, const uint32_t *out,
                           const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)state; (void)next;
    const float c = cosf(p[in[1]]);
    const float divisor = isfinite(c) ? fmaxf(p[cfg[0]], fabsf(c)) : p[cfg[0]];
    p[out[0]] = p[in[0]] / divisor;
}

static void pid_basic(float dt, float *p, const uint32_t *in, const uint32_t *out,
                      const uint32_t *cfg, const uint32_t *state, float *next) {
    const float limit = p[cfg[2]];
    const float error = p[in[0]];
    next[0] = clamp_symmetric_f32(p[state[0]] + error * p[cfg[1]] * dt, limit);
    p[out[0]] = p[cfg[0]] * error + next[0];
}

static void pid_advanced(float dt, float *p, const uint32_t *in, const uint32_t *out,
                         const uint32_t *cfg, const uint32_t *state, float *next) {
    /* cfg: kp, ki, i_limit, kd, d_tau; state: integ, prev_err, d_filt */
    const float kp = p[cfg[0]];
    const float ki = p[cfg[1]];
    const float i_limit = p[cfg[2]];
    const float kd = p[cfg[3]];
    const float d_tau = p[cfg[4]];
    const float error = p[in[0]];
    const float integ = clamp_symmetric_f32(p[state[0]] + error * ki * dt, i_limit);
    float d_filt = 0.0f;
    if (dt > 0.0f) {
        const float raw_d = (error - p[state[1]]) / dt;
        const float alpha = dt / (d_tau + dt);
        d_filt = p[state[2]] + alpha * (raw_d - p[state[2]]);
    }
    next[0] = integ;
    next[1] = error;
    next[2] = d_filt;
    p[out[0]] = kp * error + integ + kd * d_filt;
}

static void subtractor(float dt, float *p, const uint32_t *in, const uint32_t *out,
                       const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)cfg; (void)state; (void)next;
    p[out[0]] = p[in[0]] - p[in[1]];
}

static void clamp(float dt, float *p, const uint32_t *in, const uint32_t *out,
                  const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)state; (void)next;
    p[out[0]] = clamp_symmetric_f32(p[in[0]], p[cfg[0]]);
}

static void motor_inertia_1d(float dt, float *p, const uint32_t *in, const uint32_t *out,
                             const uint32_t *cfg, const uint32_t *state, float *next) {
    const float torque = p[in[0]] * p[cfg[2]];
    const float alpha = (torque - p[cfg[1]] * p[state[0]]) / p[cfg[0]];
    next[0] = p[state[0]] + alpha * dt;
    next[1] = p[state[1]] + next[0] * dt;
    p[out[0]] = next[0];
    p[out[1]] = next[1];
}

static void gain(float dt, float *p, const uint32_t *in, const uint32_t *out,
                 const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)state; (void)next;
    p[out[0]] = p[in[0]] * p[cfg[0]];
}

static void mux2(float dt, float *p, const uint32_t *in, const uint32_t *out,
                 const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)cfg; (void)state; (void)next;
    const float selector = p[in[0]];
    /* Python round(selector) == 1 only for this open interval (ties to even). */
    p[out[0]] = (selector > 0.5f && selector < 1.5f) ? p[in[2]] : p[in[1]];
}

static void zoh(float dt, float *p, const uint32_t *in, const uint32_t *out,
                const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)cfg; (void)state; (void)next;
    p[out[0]] = p[in[0]];
}

static void adder(float dt, float *p, const uint32_t *in, const uint32_t *out,
                  const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)cfg; (void)state; (void)next;
    p[out[0]] = p[in[0]] + p[in[1]];
}

static void multiplier(float dt, float *p, const uint32_t *in, const uint32_t *out,
                       const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)cfg; (void)state; (void)next;
    p[out[0]] = p[in[0]] * p[in[1]];
}

static void divider(float dt, float *p, const uint32_t *in, const uint32_t *out,
                    const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)state; (void)next;
    const float eps = p[cfg[0]];
    float den = p[in[1]];
    if (!isfinite(den)) {
        p[out[0]] = 0.0f;
        return;
    }
    if (fabsf(den) < eps) {
        den = (den < 0.0f) ? -eps : eps;
    }
    p[out[0]] = p[in[0]] / den;
}

static void lpf(float dt, float *p, const uint32_t *in, const uint32_t *out,
                const uint32_t *cfg, const uint32_t *state, float *next) {
    const float tau = p[cfg[0]];
    const float alpha = (tau <= 0.0f) ? 1.0f : ((dt > 0.0f) ? (dt / (tau + dt)) : 0.0f);
    next[0] = p[state[0]] + alpha * (p[in[0]] - p[state[0]]);
    p[out[0]] = next[0];
}

static void derivative_op(float dt, float *p, const uint32_t *in, const uint32_t *out,
                          const uint32_t *cfg, const uint32_t *state, float *next) {
    const float x = p[in[0]];
    const float tau = p[cfg[0]];
    float d_filt = 0.0f;
    if (dt > 0.0f) {
        const float raw_d = (x - p[state[0]]) / dt;
        const float alpha = dt / (tau + dt);
        d_filt = p[state[1]] + alpha * (raw_d - p[state[1]]);
    }
    next[0] = x;
    next[1] = d_filt;
    p[out[0]] = d_filt;
}

static void rate_limiter(float dt, float *p, const uint32_t *in, const uint32_t *out,
                         const uint32_t *cfg, const uint32_t *state, float *next) {
    const float max_delta = p[cfg[0]] * fmaxf(0.0f, dt);
    const float delta = clamp_symmetric_f32(p[in[0]] - p[state[0]], max_delta);
    next[0] = p[state[0]] + delta;
    p[out[0]] = next[0];
}

static void deadband(float dt, float *p, const uint32_t *in, const uint32_t *out,
                     const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)state; (void)next;
    const float x = p[in[0]];
    const float w = p[cfg[0]];
    if (fabsf(x) <= w) {
        p[out[0]] = 0.0f;
    } else {
        p[out[0]] = (x > 0.0f) ? (x - w) : (x + w);
    }
}

static void saturate_asym(float dt, float *p, const uint32_t *in, const uint32_t *out,
                          const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)state; (void)next;
    const float lo = p[cfg[0]];
    const float hi = p[cfg[1]];
    const float x = p[in[0]];
    if (!isfinite(x)) {
        p[out[0]] = fmaxf(lo, fminf(hi, 0.0f));
        return;
    }
    p[out[0]] = fmaxf(lo, fminf(hi, x));
}

const ControlModelOpSpec control_model_ops[CONTROL_MODEL_OP_COUNT] = {
    [CONTROL_MODEL_OP_CONST_SOURCE] = {0, 1, 1, 0, const_source},
    [CONTROL_MODEL_OP_INTEGRATOR] = {1, 1, 1, 1, integrator},
    [CONTROL_MODEL_OP_KINEMATICS_COS] = {2, 1, 1, 0, kinematics_cos},
    [CONTROL_MODEL_OP_PID_ADVANCED] = {1, 1, 5, 3, pid_advanced},
    [CONTROL_MODEL_OP_PID_BASIC] = {1, 1, 3, 1, pid_basic},
    [CONTROL_MODEL_OP_SUBTRACTOR] = {2, 1, 0, 0, subtractor},
    [CONTROL_MODEL_OP_CLAMP] = {1, 1, 1, 0, clamp},
    [CONTROL_MODEL_OP_MOTOR_INERTIA_1D] = {1, 2, 3, 2, motor_inertia_1d},
    [CONTROL_MODEL_OP_GAIN] = {1, 1, 1, 0, gain},
    [CONTROL_MODEL_OP_MUX2] = {3, 1, 0, 0, mux2},
    [CONTROL_MODEL_OP_ZOH] = {1, 1, 0, 0, zoh},
    [CONTROL_MODEL_OP_UNIT_DELAY] = {1, 1, 0, 1, 0},
    [CONTROL_MODEL_OP_ADDER] = {2, 1, 0, 0, adder},
    [CONTROL_MODEL_OP_MULTIPLIER] = {2, 1, 0, 0, multiplier},
    [CONTROL_MODEL_OP_DIVIDER] = {2, 1, 1, 0, divider},
    [CONTROL_MODEL_OP_LPF] = {1, 1, 1, 1, lpf},
    [CONTROL_MODEL_OP_DERIVATIVE] = {1, 1, 1, 2, derivative_op},
    [CONTROL_MODEL_OP_RATE_LIMITER] = {1, 1, 1, 1, rate_limiter},
    [CONTROL_MODEL_OP_DEADBAND] = {1, 1, 1, 0, deadband},
    [CONTROL_MODEL_OP_SATURATE_ASYM] = {1, 1, 2, 0, saturate_asym}
};
