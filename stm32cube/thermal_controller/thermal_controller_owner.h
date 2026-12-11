#ifndef THERMAL_CONTROLLER_OWNER_H
#define THERMAL_CONTROLLER_OWNER_H

#include "control_model_owner.h"
#include "thermal_controller_board.h"

/* One complete sample is copied into the queue by its sole producer. */
typedef struct {
    float target;
    float measured;
} ThermalControllerSample;

typedef struct {
    ControlModelOwner channel;
    ThermalControllerSample scratch;
} ThermalControllerOwner;

/* Call from the owner task before enabling the producer IRQ. Never reinitialize
   while the producer can run. Usable queue capacity is storage_slots - 1. */
bool thermal_controller_owner_init(ThermalControllerOwner *owner,
                                   const ThermalControllerBoardIo *io,
                                   ThermalControllerSample *storage,
                                   size_t storage_slots);

/* Exactly one producer, usually an ISR. RT_FULL means this sample was not queued.
   Both values must describe the same sampling instant. */
rt_status_t thermal_controller_owner_push_isr(ThermalControllerOwner *owner,
                                              float target, float measured);

/* Call only from the model's owner task. Never call from an IRQ. */
bool thermal_controller_owner_poll(ThermalControllerOwner *owner,
                                   uint32_t budget, uint32_t *processed);

/* Model configuration and reset also belong to the owner task. */
bool thermal_controller_owner_apply_pid(ThermalControllerOwner *owner,
                                        float kp, float ki, float i_limit);
bool thermal_controller_owner_reset(ThermalControllerOwner *owner);

#endif
