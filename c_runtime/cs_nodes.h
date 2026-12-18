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

typedef struct {
    CsValueType sample_type; /* EMPTY permits any shared input/output type. */
    uint32_t input_count;
    CsValue (*step)(CsNode *node, const CsValue *inputs, float dt);
    void (*commit)(CsNode *node);
    CsValue (*previous_output)(const CsNode *node); /* Publishes a delay before evaluation. */
    const CsValueType *input_types; /* Optional per-input contracts. */
    CsValueType output_type; /* Optional output contract, independent of sample_type. */
} CsNodeType;

struct CsNode {
    const CsNodeType *type;
};

#endif
