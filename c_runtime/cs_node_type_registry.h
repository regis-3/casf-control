/* Resolve CSN node type names to application-owned static C instances. */

#ifndef CS_NODE_TYPE_REGISTRY_H
#define CS_NODE_TYPE_REGISTRY_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "cs_node_schema.h"

typedef struct {
    const char *name;
    const CsNodeSchema *schema;
    uint8_t *storage;
    size_t storage_size;
    size_t stride;
    size_t capacity;
    size_t used;
} CsNodeTypeRegistryEntry;

typedef struct {
    CsNodeTypeRegistryEntry *entries;
    size_t capacity;
    size_t count;
} CsNodeTypeRegistry;

void cs_node_type_registry_init(CsNodeTypeRegistry *registry,
                                CsNodeTypeRegistryEntry *entries,
                                size_t capacity);

/* Register one wire name and a statically allocated pool of node instances. */
bool cs_node_type_registry_add(CsNodeTypeRegistry *registry, const char *name,
                               const CsNodeSchema *schema, void *storage,
                               size_t storage_size, size_t stride);

/* Reset instance allocation before resolving another staged artifact. */
void cs_node_type_registry_reset(CsNodeTypeRegistry *registry);

/* Adapter for cs_schema_session_load_resolved(). */
bool cs_node_type_registry_resolve(const char *node_name, size_t index,
                                  CsNodeTarget *target, void *context);

#endif /* CS_NODE_TYPE_REGISTRY_H */
