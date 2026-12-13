#include "hardware/runtime/loader.h"
#include "pal.h"
#include <string.h>

extern const board_manifest_t g_embedded_manifest; // Статичний fallback конфіг

bool loader_load_manifest(loader_source_t source, const char* path, board_manifest_t* out_manifest) {
    if (!out_manifest) return false;

    if (source == LOADER_SOURCE_FILE && path != NULL) {
        uint32_t bytes_read = 0;
        if (pal_file_read(path, out_manifest, sizeof(board_manifest_t), &bytes_read)) {
            if (bytes_read == sizeof(board_manifest_t) && out_manifest->magic == MANIFEST_MAGIC_HEADER) {
                return true;
            }
        }
    }

    // Fallback до зашитого маніфесту
    memcpy(out_manifest, &g_embedded_manifest, sizeof(board_manifest_t));
    return true;
}