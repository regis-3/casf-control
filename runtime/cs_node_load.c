/* Bind a .csn v1 tree to statically allocated nodes.
 * Validate the complete preorder stream and each pipeline's chain links before
 * initializing targets and assigning parent and child pointers.
 */

#include "cs_node_wire.h"

static bool valid_chain(const uint8_t *links, size_t children) {
    size_t index = children;
    for (size_t step = 0; step <= children; ++step) {
        index = links[index];
        if (index > children) return false;
        if (index == children) return step == children;
    }
    return false;
}

static bool load_node(CsArray *reader, const CsNodeTarget **next, size_t *remaining,
                      CsNode *parent, unsigned depth, bool apply) {
    if (*remaining == 0 || depth > 32u) return false;
    const CsNodeTarget *target = (*next)++;
    --*remaining;

    const char *id = cs_wire_name(reader);
    const char *type_name = cs_wire_name(reader);
    const char *input = cs_wire_name(reader);
    const char *output = cs_wire_name(reader);
    const CsNodeType *type = target->type;
    if (!id || strchr(id, '.') || !type_name || !input || !output ||
        strcmp(type_name, type->name) != 0 ||
        (parent && (strcmp(id, "in") == 0 || strcmp(id, "out") == 0))) return false;

    CsNodeConfig config;
    if (type->step_binary || !cs_wire_block(reader, &config.params) ||
        !cs_wire_block(reader, &config.initial_state)) return false;
    const uint8_t *count = cs_wire_take(reader, 1);
    if (!count) return false;
    const size_t children = *count;
    const size_t link_count = type->step ? 0 : children + 1;
    if (children > target->child_capacity || (children && !target->children) ||
        (type->step && (children || !type->input || !type->output ||
                        strcmp(type->input, input) != 0 || strcmp(type->output, output) != 0))) return false;

    const uint8_t *links = cs_wire_take(reader, link_count);
    if (!links || (link_count && !valid_chain(links, children))) return false;
    CsNode *node = target->node;
    if (!type->init(apply ? node : NULL, &config)) return false;
    if (apply) {
        *node = (CsNode){
            .id = id, .type = type, .parent = parent,
            .children = {.items = target->children, .count = children},
            .links = {.items = links, .count = link_count},
            .input = input, .output = output,
        };
    }

    for (size_t i = 0; i < children; ++i) {
        const CsNodeTarget *child = *next;
        if (!load_node(reader, next, remaining, node, depth + 1u, apply)) return false;
        if (apply) target->children[i] = child->node;
    }
    return true;
}

CsNode *cs_node_load(const uint8_t *data, size_t length,
                    const CsNodeTarget *targets, size_t target_count) {
    static const uint8_t header[] = {'C', 'S', 'N', 1};
    if (!data || length < sizeof header || memcmp(data, header, sizeof header) != 0 ||
        !targets || !target_count || !targets[0].type || targets[0].type->step) return NULL;

    for (size_t i = 0; i < target_count; ++i) {
        const CsNodeTarget *target = &targets[i];
        if (!target->node || !target->type || !target->type->name || !target->type->init ||
            target->type->size < sizeof(CsNode) || target->size < target->type->size) return NULL;
        for (size_t j = 0; j < i; ++j) {
            if (target->node == targets[j].node ||
                (target->children && target->children == targets[j].children)) return NULL;
        }
    }

    const CsArray body = {.items = data + sizeof header, .count = length - sizeof header};
    CsArray reader = body;
    const CsNodeTarget *next = targets;
    size_t remaining = target_count;
    if (!load_node(&reader, &next, &remaining, NULL, 0, false) || reader.count || remaining) return NULL;

    reader = body;
    next = targets;
    remaining = target_count;
    return load_node(&reader, &next, &remaining, NULL, 0, true) ? targets[0].node : NULL;
}
