#include "thermal_adapter.h"
#include "thermal_controller_pipeline.h"

#include <math.h>

static unsigned next_index(unsigned index) {
    return (index + 1u) % THERMAL_QUEUE_SLOTS;
}

bool thermal_adapter_init(ThermalAdapter *adapter, ThermalSetDuty set_duty, void *context) {
    if (!adapter || !set_duty || !set_duty(context, 0.0f)) return false;
    atomic_init(&adapter->write_index, 0);
    atomic_init(&adapter->read_index, 0);
    adapter->set_duty = set_duty;
    adapter->context = context;
    return atomic_is_lock_free(&adapter->write_index) &&
           atomic_is_lock_free(&adapter->read_index) &&
           thermal_controller_init();
}

bool thermal_adapter_submit(ThermalAdapter *adapter, ThermalInput input) {
    const unsigned write = atomic_load_explicit(&adapter->write_index, memory_order_relaxed);
    const unsigned next = next_index(write);
    if (next == atomic_load_explicit(&adapter->read_index, memory_order_acquire)) return false;
    adapter->samples[write] = input;
    atomic_store_explicit(&adapter->write_index, next, memory_order_release);
    return true;
}

static bool receive(ThermalAdapter *adapter, ThermalInput *input) {
    const unsigned read = atomic_load_explicit(&adapter->read_index, memory_order_relaxed);
    if (read == atomic_load_explicit(&adapter->write_index, memory_order_acquire)) return false;
    *input = adapter->samples[read];
    atomic_store_explicit(&adapter->read_index, next_index(read), memory_order_release);
    return true;
}

static ThermalResult publish(ThermalAdapter *adapter, float duty, ThermalResult status) {
    if (adapter->set_duty(adapter->context, duty)) return status;
    if (duty != 0.0f) adapter->set_duty(adapter->context, 0.0f);
    return THERMAL_OUTPUT_FAULT;
}

ThermalResult thermal_adapter_poll(ThermalAdapter *adapter, uint32_t now_ms, uint32_t max_age_ms) {
    ThermalInput sample;
    if (!receive(adapter, &sample)) return publish(adapter, 0.0f, THERMAL_NO_SAMPLE);
    if ((uint32_t)(now_ms - sample.received_ms) > max_age_ms)
        return publish(adapter, 0.0f, THERMAL_STALE_SAMPLE);

    const CsPortValue inputs[] = {
        {.slot = THERMAL_CONTROLLER_IN_TARGET, .value = cs_f32(sample.target)},
        {.slot = THERMAL_CONTROLLER_IN_MEASUREMENT, .value = cs_f32(sample.measurement)},
    };
    CsPortValue output = {.slot = THERMAL_CONTROLLER_OUT_HEATER};
    if (!thermal_controller_step_io(THERMAL_CONTROLLER_DOMAIN_CONTROL_10HZ, 0.0f, false,
                                    inputs, 2, &output, 1))
        return publish(adapter, 0.0f, THERMAL_CONTROLLER_FAULT);

    const float duty = fmaxf(0.0f, fminf(output.value.as.scalar.f32, 1.0f));
    return publish(adapter, duty, THERMAL_OK);
}

bool thermal_adapter_apply_pid(float kp, float ki) {
    const CsConfigUpdate updates[] = {
        {.index = THERMAL_CONTROLLER_CONFIG_THERMALCONTROLLERFIRMWARE_CONTROLLER_LOOP_PID_KP, .value = kp},
        {.index = THERMAL_CONTROLLER_CONFIG_THERMALCONTROLLERFIRMWARE_CONTROLLER_LOOP_PID_KI, .value = ki},
    };
    return thermal_controller_apply_config(updates, 2);
}
