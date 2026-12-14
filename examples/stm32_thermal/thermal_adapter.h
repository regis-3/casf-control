#ifndef THERMAL_ADAPTER_H
#define THERMAL_ADAPTER_H

#include <stdbool.h>
#include <stdint.h>
#include <stdatomic.h>

enum { THERMAL_QUEUE_SLOTS = 4 };

typedef struct {
    float target;
    float measurement;
    uint32_t received_ms;
} ThermalInput;

typedef bool (*ThermalSetDuty)(void *context, float duty);

typedef struct {
    ThermalInput samples[THERMAL_QUEUE_SLOTS];
    atomic_uint write_index;
    atomic_uint read_index;
    ThermalSetDuty set_duty;
    void *context;
} ThermalAdapter;

typedef enum {
    THERMAL_OK,
    THERMAL_NO_SAMPLE,
    THERMAL_STALE_SAMPLE,
    THERMAL_CONTROLLER_FAULT,
    THERMAL_OUTPUT_FAULT
} ThermalResult;

/* Use one adapter per generated model. Initialize it before enabling the input interrupt. */
bool thermal_adapter_init(ThermalAdapter *adapter, ThermalSetDuty set_duty, void *context);

/* A single interrupt or input task submits complete pairs. A full queue rejects the new pair. */
bool thermal_adapter_submit(ThermalAdapter *adapter, ThermalInput input);

/* Call poll and apply_pid from the task that owns the generated model. */
ThermalResult thermal_adapter_poll(ThermalAdapter *adapter, uint32_t now_ms, uint32_t max_age_ms);
bool thermal_adapter_apply_pid(float kp, float ki);

#endif
