/* Compute one scalar PID update.
 * Integrate error, apply the integral limit, and filter the derivative when
 * enabled. Publish the next state only after checking the result.
 */

#include "cs_pid.h"

#include <math.h>

float cs_pid_step(float error, float dt, const CsPidParams *params, CsPidState *state) {
    if (!isfinite(error) || !isfinite(dt) || dt < 0.0f ||
        !isfinite(params->kp) || !isfinite(params->ki) || !isfinite(params->kd) ||
        !isfinite(params->i_limit) || params->i_limit < 0.0f ||
        !isfinite(params->d_tau) || params->d_tau < 0.0f ||
        !isfinite(state->integral) || !isfinite(state->previous_error) ||
        !isfinite(state->derivative)) {
        return NAN;
    }

    CsPidState next = *state;
    if (dt > 0.0f) {
        const float integral = state->integral + error * params->ki * dt;
        if (!isfinite(integral)) return NAN;
        next.integral = fmaxf(-params->i_limit, fminf(params->i_limit, integral));
        next.previous_error = error;
        next.derivative = 0.0f;
        if (params->kd != 0.0f) {
            const float filter_time = params->d_tau + dt;
            if (!isfinite(filter_time)) return NAN;
            const float slope = (error - state->previous_error) / dt;
            const float alpha = dt / filter_time;
            next.derivative = state->derivative + alpha * (slope - state->derivative);
        }
    }

    const float output = params->kp * error + next.integral + params->kd * next.derivative;
    if (!isfinite(next.derivative) || !isfinite(output)) return NAN;
    *state = next;
    return output;
}
