#include "cs_ops.h"

#include <math.h>

static float clamp_symmetric_f32(float value, float limit) {
    if (!isfinite(value)) return 0.0f;
    return fmaxf(-limit, fminf(limit, value));
}

static void const_source(const CsOpContext *ctx) {
    const float value = cs_op_parameter(ctx, CS_CONST_SOURCE_CFG_VAL);
    cs_op_set_output(ctx, CS_CONST_SOURCE_OUT_OUT, value);
}

static void integrator(const CsOpContext *ctx) {
    const float previous = cs_op_state(ctx, CS_INTEGRATOR_STATE_VAL);
    const float input = cs_op_input(ctx, CS_INTEGRATOR_IN_IN);
    const float gain = cs_op_parameter(ctx, CS_INTEGRATOR_CFG_GAIN);
    const float value = previous + input * gain * ctx->dt;
    ctx->next_state[CS_INTEGRATOR_STATE_VAL] = value;
    cs_op_set_output(ctx, CS_INTEGRATOR_OUT_OUT, value);
}

static void kinematics_cos(const CsOpContext *ctx) {
    const float c = cosf(cs_op_input(ctx, CS_KINEMATICS_COS_IN_THETA));
    const float min_cos = cs_op_parameter(ctx, CS_KINEMATICS_COS_CFG_MIN_COS);
    const float divisor = isfinite(c) ? fmaxf(min_cos, fabsf(c)) : min_cos;
    const float input = cs_op_input(ctx, CS_KINEMATICS_COS_IN_IN);
    cs_op_set_output(ctx, CS_KINEMATICS_COS_OUT_OUT, input / divisor);
}

static void pid_basic(const CsOpContext *ctx) {
    const float limit = cs_op_parameter(ctx, CS_PID_BASIC_CFG_I_LIMIT);
    const float error = cs_op_input(ctx, CS_PID_BASIC_IN_IN);
    const float kp = cs_op_parameter(ctx, CS_PID_BASIC_CFG_KP);
    const float ki = cs_op_parameter(ctx, CS_PID_BASIC_CFG_KI);
    const float previous = cs_op_state(ctx, CS_PID_BASIC_STATE_INTEG);
    const float integral = clamp_symmetric_f32(previous + error * ki * ctx->dt, limit);
    ctx->next_state[CS_PID_BASIC_STATE_INTEG] = integral;
    cs_op_set_output(ctx, CS_PID_BASIC_OUT_OUT, kp * error + integral);
}

static void pid_advanced(const CsOpContext *ctx) {
    const float kp = cs_op_parameter(ctx, CS_PID_ADVANCED_CFG_KP);
    const float ki = cs_op_parameter(ctx, CS_PID_ADVANCED_CFG_KI);
    const float i_limit = cs_op_parameter(ctx, CS_PID_ADVANCED_CFG_I_LIMIT);
    const float kd = cs_op_parameter(ctx, CS_PID_ADVANCED_CFG_KD);
    const float d_tau = cs_op_parameter(ctx, CS_PID_ADVANCED_CFG_D_TAU);
    const float error = cs_op_input(ctx, CS_PID_ADVANCED_IN_IN);
    const float previous = cs_op_state(ctx, CS_PID_ADVANCED_STATE_INTEG);
    const float integ = clamp_symmetric_f32(previous + error * ki * ctx->dt, i_limit);
    float d_filt = 0.0f;
    if (ctx->dt > 0.0f) {
        const float raw_d = (error - cs_op_state(ctx, CS_PID_ADVANCED_STATE_PREV_ERR)) / ctx->dt;
        const float alpha = ctx->dt / (d_tau + ctx->dt);
        const float old_d = cs_op_state(ctx, CS_PID_ADVANCED_STATE_D_FILT);
        d_filt = old_d + alpha * (raw_d - old_d);
    }
    ctx->next_state[CS_PID_ADVANCED_STATE_INTEG] = integ;
    ctx->next_state[CS_PID_ADVANCED_STATE_PREV_ERR] = error;
    ctx->next_state[CS_PID_ADVANCED_STATE_D_FILT] = d_filt;
    cs_op_set_output(ctx, CS_PID_ADVANCED_OUT_OUT, kp * error + integ + kd * d_filt);
}

static void subtractor(const CsOpContext *ctx) {
    const float left = cs_op_input(ctx, CS_SUBTRACTOR_IN_IN1);
    const float right = cs_op_input(ctx, CS_SUBTRACTOR_IN_IN2);
    cs_op_set_output(ctx, CS_SUBTRACTOR_OUT_OUT, left - right);
}

static void clamp(const CsOpContext *ctx) {
    const float input = cs_op_input(ctx, CS_CLAMP_IN_IN);
    const float limit = cs_op_parameter(ctx, CS_CLAMP_CFG_LIMIT);
    cs_op_set_output(ctx, CS_CLAMP_OUT_OUT, clamp_symmetric_f32(input, limit));
}

static void motor_inertia_1d(const CsOpContext *ctx) {
    const float input = cs_op_input(ctx, CS_MOTOR_INERTIA_1D_IN_TORQUE);
    const float scale = cs_op_parameter(ctx, CS_MOTOR_INERTIA_1D_CFG_TORQUE_SCALE);
    const float damping = cs_op_parameter(ctx, CS_MOTOR_INERTIA_1D_CFG_B);
    const float inertia = cs_op_parameter(ctx, CS_MOTOR_INERTIA_1D_CFG_J);
    const float old_omega = cs_op_state(ctx, CS_MOTOR_INERTIA_1D_STATE_OMEGA);
    const float old_angle = cs_op_state(ctx, CS_MOTOR_INERTIA_1D_STATE_ANGLE);
    const float alpha = (input * scale - damping * old_omega) / inertia;
    const float omega = old_omega + alpha * ctx->dt;
    const float angle = old_angle + omega * ctx->dt;
    ctx->next_state[CS_MOTOR_INERTIA_1D_STATE_OMEGA] = omega;
    ctx->next_state[CS_MOTOR_INERTIA_1D_STATE_ANGLE] = angle;
    cs_op_set_output(ctx, CS_MOTOR_INERTIA_1D_OUT_OMEGA, omega);
    cs_op_set_output(ctx, CS_MOTOR_INERTIA_1D_OUT_ANGLE, angle);
}

static void gain(const CsOpContext *ctx) {
    const float input = cs_op_input(ctx, CS_GAIN_IN_IN);
    const float gain = cs_op_parameter(ctx, CS_GAIN_CFG_K);
    cs_op_set_output(ctx, CS_GAIN_OUT_OUT, input * gain);
}

static void mux2(const CsOpContext *ctx) {
    const float selector = cs_op_input(ctx, CS_MUX2_IN_SEL);
    /* Python round(selector) == 1 only for this open interval (ties to even). */
    const float output = (selector > 0.5f && selector < 1.5f)
        ? cs_op_input(ctx, CS_MUX2_IN_IN1) : cs_op_input(ctx, CS_MUX2_IN_IN0);
    cs_op_set_output(ctx, CS_MUX2_OUT_OUT, output);
}

static void zoh(const CsOpContext *ctx) {
    cs_op_set_output(ctx, CS_ZOH_OUT_OUT, cs_op_input(ctx, CS_ZOH_IN_IN));
}

static void adder(const CsOpContext *ctx) {
    const float left = cs_op_input(ctx, CS_ADDER_IN_IN1);
    const float right = cs_op_input(ctx, CS_ADDER_IN_IN2);
    cs_op_set_output(ctx, CS_ADDER_OUT_OUT, left + right);
}

static void multiplier(const CsOpContext *ctx) {
    const float left = cs_op_input(ctx, CS_MULTIPLIER_IN_IN1);
    const float right = cs_op_input(ctx, CS_MULTIPLIER_IN_IN2);
    cs_op_set_output(ctx, CS_MULTIPLIER_OUT_OUT, left * right);
}

static void divider(const CsOpContext *ctx) {
    const float eps = cs_op_parameter(ctx, CS_DIVIDER_CFG_MIN_ABS_DEN);
    float den = cs_op_input(ctx, CS_DIVIDER_IN_DEN);
    if (!isfinite(den)) {
        cs_op_set_output(ctx, CS_DIVIDER_OUT_OUT, 0.0f);
        return;
    }
    if (fabsf(den) < eps) {
        den = (den < 0.0f) ? -eps : eps;
    }
    cs_op_set_output(ctx, CS_DIVIDER_OUT_OUT, cs_op_input(ctx, CS_DIVIDER_IN_NUM) / den);
}

static void lpf(const CsOpContext *ctx) {
    const float tau = cs_op_parameter(ctx, CS_LPF_CFG_TAU);
    const float alpha = (tau <= 0.0f) ? 1.0f : ((ctx->dt > 0.0f) ? (ctx->dt / (tau + ctx->dt)) : 0.0f);
    const float previous = cs_op_state(ctx, CS_LPF_STATE_Y);
    const float input = cs_op_input(ctx, CS_LPF_IN_IN);
    const float value = previous + alpha * (input - previous);
    ctx->next_state[CS_LPF_STATE_Y] = value;
    cs_op_set_output(ctx, CS_LPF_OUT_OUT, value);
}

static void derivative_op(const CsOpContext *ctx) {
    const float x = cs_op_input(ctx, CS_DERIVATIVE_IN_IN);
    const float tau = cs_op_parameter(ctx, CS_DERIVATIVE_CFG_TAU);
    float d_filt = 0.0f;
    if (ctx->dt > 0.0f) {
        const float raw_d = (x - cs_op_state(ctx, CS_DERIVATIVE_STATE_PREV)) / ctx->dt;
        const float alpha = ctx->dt / (tau + ctx->dt);
        const float old_d = cs_op_state(ctx, CS_DERIVATIVE_STATE_D_FILT);
        d_filt = old_d + alpha * (raw_d - old_d);
    }
    ctx->next_state[CS_DERIVATIVE_STATE_PREV] = x;
    ctx->next_state[CS_DERIVATIVE_STATE_D_FILT] = d_filt;
    cs_op_set_output(ctx, CS_DERIVATIVE_OUT_OUT, d_filt);
}

static void rate_limiter(const CsOpContext *ctx) {
    const float rate = cs_op_parameter(ctx, CS_RATE_LIMITER_CFG_MAX_RATE);
    const float max_delta = rate * fmaxf(0.0f, ctx->dt);
    const float input = cs_op_input(ctx, CS_RATE_LIMITER_IN_IN);
    const float previous = cs_op_state(ctx, CS_RATE_LIMITER_STATE_PREV);
    const float delta = clamp_symmetric_f32(input - previous, max_delta);
    const float value = previous + delta;
    ctx->next_state[CS_RATE_LIMITER_STATE_PREV] = value;
    cs_op_set_output(ctx, CS_RATE_LIMITER_OUT_OUT, value);
}

static void deadband(const CsOpContext *ctx) {
    const float x = cs_op_input(ctx, CS_DEADBAND_IN_IN);
    const float w = cs_op_parameter(ctx, CS_DEADBAND_CFG_WIDTH);
    if (fabsf(x) <= w) {
        cs_op_set_output(ctx, CS_DEADBAND_OUT_OUT, 0.0f);
    } else {
        cs_op_set_output(ctx, CS_DEADBAND_OUT_OUT, (x > 0.0f) ? (x - w) : (x + w));
    }
}

static void saturate_asym(const CsOpContext *ctx) {
    const float lo = cs_op_parameter(ctx, CS_SATURATE_ASYM_CFG_MIN_VAL);
    const float hi = cs_op_parameter(ctx, CS_SATURATE_ASYM_CFG_MAX_VAL);
    const float x = cs_op_input(ctx, CS_SATURATE_ASYM_IN_IN);
    if (!isfinite(x)) {
        cs_op_set_output(ctx, CS_SATURATE_ASYM_OUT_OUT, fmaxf(lo, fminf(hi, 0.0f)));
        return;
    }
    cs_op_set_output(ctx, CS_SATURATE_ASYM_OUT_OUT, fmaxf(lo, fminf(hi, x)));
}

#include "cs_operator_catalog.inc"
