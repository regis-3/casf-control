#include "thermal_controller_board.h"

#include <math.h>

#include "thermal_controller_pipeline.h"

static ThermalControllerBoardIo board_io;
static bool ready;

static bool stop_on_error(void) {
    ready = false;
    if (board_io.write_heater != 0) (void)board_io.write_heater(board_io.context, 0.0f);
    return false;
}

static bool board_init(const ThermalControllerBoardIo *io, bool require_readers) {
    ready = false;
    if (io == 0 || io->write_heater == 0 ||
        (require_readers && (io->read_target == 0 || io->read_temperature == 0))) {
        return stop_on_error();
    }
    board_io = *io;
    if (!thermal_controller_init() || !board_io.write_heater(board_io.context, 0.0f)) {
        return stop_on_error();
    }
    ready = true;
    return true;
}

bool thermal_controller_board_init(const ThermalControllerBoardIo *io) {
    return board_init(io, true);
}

bool thermal_controller_board_init_queued(const ThermalControllerBoardIo *io) {
    return board_init(io, false);
}

bool thermal_controller_board_tick(void) {
    if (!ready) return false;
    if (board_io.read_target == 0 || board_io.read_temperature == 0) return stop_on_error();
    float target;
    float measured;
    if (!board_io.read_target(board_io.context, &target) ||
        !board_io.read_temperature(board_io.context, &measured)) return stop_on_error();
    return thermal_controller_board_tick_sample(target, measured);
}

bool thermal_controller_board_tick_sample(float target, float measured) {
    if (!ready || !isfinite(target) || !isfinite(measured)) return stop_on_error();

    const ControlModelPortValue inputs[] = {
        {THERMAL_CONTROLLER_IN_CONTROL_10HZ_TARGET, target},
        {THERMAL_CONTROLLER_IN_CONTROL_10HZ_MEASUREMENT, measured},
    };
    ControlModelPortValue output = {THERMAL_CONTROLLER_OUT_CONTROL_10HZ_HEATER, 0.0f};
    if (!thermal_controller_step_io(THERMAL_CONTROLLER_DOMAIN_CONTROL_10HZ, 0.0f, false,
                                    inputs, 2u, &output, 1u) ||
        !isfinite(output.value) || !board_io.write_heater(board_io.context, output.value)) {
        return stop_on_error();
    }
    return true;
}

bool thermal_controller_board_reset(void) {
    if (!ready) return false;
    thermal_controller_reset();
    if (!board_io.write_heater(board_io.context, 0.0f)) return stop_on_error();
    return true;
}

bool thermal_controller_board_apply_pid(float kp, float ki, float i_limit) {
    if (!ready) return false;
    const ControlModelConfigUpdate updates[] = {
        {THERMAL_CONTROLLER_CONFIG_CONTROLLER_LOOP_PID_KP, kp},
        {THERMAL_CONTROLLER_CONFIG_CONTROLLER_LOOP_PID_KI, ki},
        {THERMAL_CONTROLLER_CONFIG_CONTROLLER_LOOP_PID_I_LIMIT, i_limit},
    };
    return thermal_controller_apply_config(updates, 3u);
}
