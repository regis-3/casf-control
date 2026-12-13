/* Execute a unary node or a nested pipeline chain.
 * Follow the v1 chain links, prepare each leaf in order, and commit the tree
 * only after every leaf produces a finite result.
 */

#include "cs_node.h"

#include <math.h>

static bool pipeline_init(CsNode *node, const CsNodeConfig *config) {
    (void)node;
    return config->params.count == 0 && config->initial_state.count == 0;
}

const CsNodeType cs_pipeline_node_type = {
    .name = "Pipeline", .size = sizeof(CsNode), .init = pipeline_init,
};

static bool prepare(CsNode *node, float *signal, float dt, unsigned depth) {
    if (!node || !node->type || depth > 32u) return false;
    if (node->type->step) {
        if (node->children.count || node->links.count) return false;
        *signal = node->type->step(node, *signal, dt);
        return isfinite(*signal);
    }

    const size_t count = node->children.count;
    if (count > UINT8_MAX || node->links.count != count + 1 || !node->links.items ||
        (count && !node->children.items)) return false;

    const uint8_t *links = node->links.items;
    CsNode *const *children = node->children.items;
    size_t index = count;
    for (size_t step = 0; step <= count; ++step) {
        index = links[index];
        if (index == count) return step == count;
        if (index > count || !children[index] || children[index]->parent != node ||
            !prepare(children[index], signal, dt, depth + 1u)) return false;
    }
    return false;
}

static void commit(CsNode *node) {
    if (node->type->commit) node->type->commit(node);
    CsNode *const *children = node->children.items;
    for (size_t i = 0; i < node->children.count; ++i) commit(children[i]);
}

bool cs_node_step(CsNode *node, float input, float dt, float *output) {
    if (!output || !isfinite(input) || !isfinite(dt) || dt < 0.0f ||
        !prepare(node, &input, dt, 0u)) return false;
    commit(node);
    *output = input;
    return true;
}
