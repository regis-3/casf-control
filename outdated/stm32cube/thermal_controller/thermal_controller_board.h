#ifndef THERMAL_CONTROLLER_BOARD_H
#define THERMAL_CONTROLLER_BOARD_H

#include <stdbool.h>

typedef struct {
    void *context;
    bool (*read_target)(void *context, float *celsius);
    bool (*read_temperature)(void *context, float *celsius);
    bool (*write_heater)(void *context, float command);
} ThermalControllerBoardIo;

bool thermal_controller_board_init(const ThermalControllerBoardIo *io);
bool thermal_controller_board_init_queued(const ThermalControllerBoardIo *io);
bool thermal_controller_board_tick(void);
bool thermal_controller_board_tick_sample(float target, float measured);
bool thermal_controller_board_reset(void);
bool thermal_controller_board_apply_pid(float kp, float ki, float i_limit);

#endif
