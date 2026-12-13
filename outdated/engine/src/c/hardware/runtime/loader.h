#ifndef HARDWARE_RUNTIME_LOADER_H
#define HARDWARE_RUNTIME_LOADER_H

#include "hardware/schemas/core.h"

typedef enum {
    LOADER_SOURCE_EMBEDDED = 0,
    LOADER_SOURCE_FILE,
    LOADER_SOURCE_SPI
} loader_source_t;

bool loader_load_manifest(loader_source_t source, const char* path, board_manifest_t* out_manifest);

#endif /* HARDWARE_RUNTIME_LOADER_H */