/* Resolve the time step for a C domain tick.
 * Reject negative and non-finite durations, then clamp to the validated
 * domain limits.
 */

#ifndef CS_TIME_H
#define CS_TIME_H

#include <math.h>
#include <stdbool.h>

static inline bool cs_resolve_dt(float dt, float minimum, float maximum, float *resolved) {
    if (!isfinite(dt) || dt < 0.0f) return false;
    *resolved = fmaxf(minimum, fminf(maximum, dt));
    return true;
}

#endif
