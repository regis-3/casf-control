#include "thermal_adapter.h"
#include "thermal_controller_pipeline.h"

#include <assert.h>
#include <math.h>
#include <stdio.h>

typedef struct {
    float duty;
    bool fail_nonzero;
} HostPwm;

static bool set_duty(void *context, float duty) {
    HostPwm *pwm = context;
    if (pwm->fail_nonzero && duty != 0.0f) return false;
    pwm->duty = duty;
    return true;
}

int main(void) {
    ThermalAdapter adapter;
    HostPwm pwm = {0};
    assert(thermal_adapter_init(&adapter, set_duty, &pwm));

    assert(thermal_adapter_submit(&adapter, (ThermalInput){23.0f, 22.0f, 100}));
    assert(thermal_adapter_submit(&adapter, (ThermalInput){23.0f, 24.0f, 200}));
    assert(thermal_adapter_submit(&adapter, (ThermalInput){23.0f, 22.0f, 300}));
    assert(!thermal_adapter_submit(&adapter, (ThermalInput){23.0f, 22.0f, 400}));

    assert(thermal_adapter_poll(&adapter, 100, 50) == THERMAL_OK);
    assert(fabsf(pwm.duty - 0.912f) < 1e-6f);
    assert(thermal_adapter_poll(&adapter, 200, 50) == THERMAL_OK && pwm.duty == 0.0f);
    assert(thermal_adapter_apply_pid(0.4f, 0.0f));
    assert(!thermal_adapter_apply_pid(0.9f, NAN));
    assert(thermal_adapter_poll(&adapter, 300, 50) == THERMAL_OK);
    assert(fabsf(pwm.duty - 0.4f) < 1e-6f);
    assert(thermal_controller_tick() == 3);

    assert(thermal_adapter_poll(&adapter, 400, 50) == THERMAL_NO_SAMPLE && pwm.duty == 0.0f);
    assert(thermal_adapter_submit(&adapter, (ThermalInput){23.0f, 22.0f, 400}));
    assert(thermal_adapter_poll(&adapter, 500, 50) == THERMAL_STALE_SAMPLE && pwm.duty == 0.0f);
    assert(thermal_adapter_submit(&adapter, (ThermalInput){23.0f, NAN, 600}));
    assert(thermal_adapter_poll(&adapter, 600, 50) == THERMAL_CONTROLLER_FAULT && pwm.duty == 0.0f);
    assert(thermal_controller_last_fault().status == CS_TICK_INVALID_IO);
    assert(thermal_controller_tick() == 3);

    assert(thermal_adapter_submit(&adapter, (ThermalInput){23.0f, 22.0f, UINT32_MAX - 4u}));
    assert(thermal_adapter_poll(&adapter, 5, 50) == THERMAL_OK && pwm.duty > 0.0f);
    pwm.fail_nonzero = true;
    assert(thermal_adapter_submit(&adapter, (ThermalInput){23.0f, 22.0f, 100}));
    assert(thermal_adapter_poll(&adapter, 100, 50) == THERMAL_OUTPUT_FAULT && pwm.duty == 0.0f);
    assert(thermal_controller_tick() == 5);

    puts("ThermalController: FIFO, PID tuning, age checks and PWM mock passed");
    return 0;
}
