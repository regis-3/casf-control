#include "thermal_controller_owner.h"

#include <math.h>

static bool consume_sample(void *context, const void *item) {
    (void)context;
    const ThermalControllerSample *sample = item;
    return thermal_controller_board_tick_sample(sample->target, sample->measured);
}

bool thermal_controller_owner_init(ThermalControllerOwner *owner,
                                   const ThermalControllerBoardIo *io,
                                   ThermalControllerSample *storage,
                                   size_t storage_slots) {
    if (owner == 0 || io == 0 || storage == 0) return false;
    if (!control_model_owner_init(&owner->channel, storage, storage_slots,
                                  sizeof(*storage), &owner->scratch,
                                  consume_sample, owner)) return false;
    if (!thermal_controller_board_init_queued(io)) {
        control_model_owner_stop(&owner->channel);
        return false;
    }
    return true;
}

rt_status_t thermal_controller_owner_push_isr(ThermalControllerOwner *owner,
                                              float target, float measured) {
    if (owner == 0 || !control_model_owner_is_ready(&owner->channel) ||
        !isfinite(target) || !isfinite(measured)) return RT_INVALID;
    const ThermalControllerSample sample = {target, measured};
    return control_model_owner_push_isr(&owner->channel, &sample);
}

bool thermal_controller_owner_poll(ThermalControllerOwner *owner,
                                   uint32_t budget, uint32_t *processed) {
    return control_model_owner_poll(owner == 0 ? 0 : &owner->channel,
                                    budget, processed);
}

bool thermal_controller_owner_apply_pid(ThermalControllerOwner *owner,
                                        float kp, float ki, float i_limit) {
    return owner != 0 && control_model_owner_is_ready(&owner->channel) &&
           thermal_controller_board_apply_pid(kp, ki, i_limit);
}

bool thermal_controller_owner_reset(ThermalControllerOwner *owner) {
    if (owner == 0 || !control_model_owner_is_ready(&owner->channel)) return false;
    if (!thermal_controller_board_reset()) {
        control_model_owner_stop(&owner->channel);
        return false;
    }
    return true;
}
