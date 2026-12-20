/* Shared C node and node type contracts.
 * A node holds its place in the model and points to a type descriptor. Stateful
 * types prepare the next value in step and publish it in commit.
 */

#ifndef CS_NODES_H
#define CS_NODES_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "cs_value.h"

/* Maximum number of values presented to one node during a step. */
#define CS_MAX_NODE_INPUTS 16u

typedef struct CsNode CsNode;

/* Optional caller-owned state serialization. A stateless node leaves all
 * callbacks NULL. Stateful nodes must expose all three callbacks together;
 * callbacks must not allocate or retain the supplied buffer. */
typedef uint32_t (*CsNodeStateSize)(const CsNode *node);
typedef bool (*CsNodeStateSave)(const CsNode *node, void *buffer, uint32_t size);
typedef bool (*CsNodeStateLoad)(CsNode *node, const void *buffer, uint32_t size);

typedef struct {
    CsValueType sample_type; /* EMPTY permits any shared input/output type. */
    uint32_t input_count;
    CsValue (*step)(CsNode *node, const CsValue *inputs, float dt);
    void (*commit)(CsNode *node);
    CsValue (*previous_output)(const CsNode *node); /* Publishes a delay before evaluation. */
    const CsValueType *input_types; /* Optional per-input contracts. */
    CsValueType output_type; /* Optional output contract, independent of sample_type. */
    CsNodeStateSize state_size;
    CsNodeStateSave state_save;
    CsNodeStateLoad state_load;
} CsNodeType;

struct CsNode {
    const CsNodeType *type;
};

#endif
