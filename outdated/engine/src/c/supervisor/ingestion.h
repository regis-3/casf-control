#ifndef C_ENGINE_SUPERVISOR_INGESTION_H
#define C_ENGINE_SUPERVISOR_INGESTION_H

#include "hardware/schemas/core.h"
#include "hardware/port/pal.h"

typedef enum {
    NODE_STATE_DISCOVERED = 0,
    NODE_STATE_VALIDATED,
    NODE_STATE_ACTIVE,
    NODE_STATE_FAULT
} node_lifecycle_state_t;

typedef struct {
    node_lifecycle_state_t node_states[MAX_DEVICES_PER_BOARD];
} dynamic_ingestion_manager_t;

void ingestion_init(dynamic_ingestion_manager_t* manager);
bool ingestion_mount_manifest(dynamic_ingestion_manager_t* manager, pal_instance_t* pal, const board_manifest_t* manifest);

#endif /* C_ENGINE_SUPERVISOR_INGESTION_H */