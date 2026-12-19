#include <stdio.h>

#include "control_pipeline.h"

int main(void) {
    const CsPortValue input = {.slot = CONTROL_IN_ERROR, .value = cs_f32(1.0f)};
    CsPortValue output = {.slot = CONTROL_OUT_COMMAND};
    if (!control_init() ||
        !control_step_io(CONTROL_DOMAIN_DEFAULT, 0.5f, true, &input, 1u, &output, 1u) ||
        output.value.type != CS_VALUE_F32) {
        return 1;
    }
    printf("command=%.1f\n", (double)output.value.as.scalar.f32);
    return output.value.as.scalar.f32 == 2.5f ? 0 : 1;
}
