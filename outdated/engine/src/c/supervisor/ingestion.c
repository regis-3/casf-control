#include "supervisor/ingestion.h"
#include <string.h>

void ingestion_init(dynamic_ingestion_manager_t* manager) {
    if (!manager) return;
    memset(manager, 0, sizeof(dynamic_ingestion_manager_t));
}

bool ingestion_mount_manifest(
    dynamic_ingestion_manager_t* manager,
    pal_instance_t* pal,
    const board_manifest_t* manifest
) {
    if (!manager || !pal || !manifest) return false;
    if (manifest->magic != MANIFEST_MAGIC_HEADER) return false;

    for (uint8_t i = 0; i < manifest->device_count && i < MAX_DEVICES_PER_BOARD; i++) {
        pal_register_device_port(pal, i, &manifest->devices[i].port);
        manager->node_states[i] = NODE_STATE_ACTIVE;
    }

    return true;
}