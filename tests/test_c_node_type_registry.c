#include "cs_node_type_registry.h"

#include <assert.h>

static const CsNodeType test_type = {0};
static const CsNodeSchema test_schema = {
    .name = "TestOperator", .size = sizeof(CsNode), .type = &test_type,
};

int main(void) {
    CsNode nodes[2] = {{0}, {0}};
    CsNodeTypeRegistryEntry entries[1];
    CsNodeTypeRegistry registry;
    cs_node_type_registry_init(&registry, entries, 1);
    assert(cs_node_type_registry_add(&registry, "TestOperator", &test_schema,
                                     nodes, sizeof(nodes), sizeof(nodes[0])));
    CsNodeTarget first = {0};
    CsNodeTarget second = {0};
    CsNodeTarget exhausted = {0};
    assert(cs_node_type_registry_resolve("TestOperator", 0, &first, &registry));
    assert(cs_node_type_registry_resolve("TestOperator", 1, &second, &registry));
    assert(first.node == &nodes[0] && second.node == &nodes[1]);
    assert(!cs_node_type_registry_resolve("TestOperator", 2, &exhausted, &registry));
    cs_node_type_registry_reset(&registry);
    assert(cs_node_type_registry_resolve("TestOperator", 3, &first, &registry));
    assert(first.node == &nodes[0]);
    assert(!cs_node_type_registry_resolve("Unknown", 4, &exhausted, &registry));
    return 0;
}
