#include "cs_node_type_registry.h"

#include <string.h>

void cs_node_type_registry_init(CsNodeTypeRegistry *registry,
                                CsNodeTypeRegistryEntry *entries,
                                size_t capacity) {
    if (!registry) return;
    registry->entries = entries;
    registry->capacity = capacity;
    registry->count = 0;
    if (entries) memset(entries, 0, capacity * sizeof(*entries));
}

bool cs_node_type_registry_add(CsNodeTypeRegistry *registry, const char *name,
                               const CsNodeSchema *schema, void *storage,
                               size_t storage_size, size_t stride) {
    if (!registry || !registry->entries || !name || !schema || !schema->name ||
        schema->size < sizeof(CsNode) || !storage || !storage_size ||
        stride < schema->size || storage_size / stride == 0 ||
        registry->count >= registry->capacity)
        return false;
    for (size_t i = 0; i < registry->count; ++i)
        if (strcmp(registry->entries[i].name, name) == 0) return false;
    registry->entries[registry->count++] = (CsNodeTypeRegistryEntry){
        .name = name, .schema = schema, .storage = storage,
        .storage_size = storage_size, .stride = stride,
        .capacity = storage_size / stride, .used = 0,
    };
    return true;
}

void cs_node_type_registry_reset(CsNodeTypeRegistry *registry) {
    if (!registry) return;
    for (size_t i = 0; i < registry->count; ++i) registry->entries[i].used = 0;
}

bool cs_node_type_registry_resolve(const char *node_name, size_t index,
                                  CsNodeTarget *target, void *context) {
    (void)index;
    CsNodeTypeRegistry *registry = context;
    if (!registry || !node_name || !target) return false;
    for (size_t i = 0; i < registry->count; ++i) {
        CsNodeTypeRegistryEntry *entry = &registry->entries[i];
        if (strcmp(entry->name, node_name) != 0 || entry->used >= entry->capacity)
            continue;
        target->node = (CsNode *)(entry->storage + entry->used * entry->stride);
        target->schema = entry->schema;
        target->size = entry->stride;
        entry->used++;
        return true;
    }
    return false;
}
