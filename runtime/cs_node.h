/* Shared C node and node type contracts.
 * A node holds its place in the model and points to a type descriptor. Stateful
 * types prepare the next value in step and publish it in commit.
 */

#ifndef CS_NODE_H
#define CS_NODE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct {
    const void *items;
    size_t count;
} CsArray;

typedef struct CsNode CsNode;
typedef CsNode CsPipeline;

typedef struct {
    CsArray params;        /* Encoded named f32 values. */
    CsArray initial_state;
} CsNodeConfig;

typedef struct {
    const char *name;
    const char *input;
    const char *output;
    /* init validates with node == NULL, or initializes an object of this type. */
    size_t size;
    bool (*init)(CsNode *node, const CsNodeConfig *config);
    float (*step)(CsNode *node, float input, float dt);
    void (*commit)(CsNode *node);
    float (*step_binary)(CsNode *node, float left, float right, float dt);
    float (*previous_output)(const CsNode *node); /* Publishes a delay before evaluation. */
} CsNodeType;

struct CsNode {
    const char *id;
    const CsNodeType *type;
    CsNode *parent;
    CsArray children; /* CsNode * entries, in model order. */
    CsArray links;    /* Destination index per source. The boundary index is children.count. */
    const char *input;
    const char *output;
};

typedef struct {
    CsNode *node;
    const CsNodeType *type;
    size_t size;
    CsNode **children;
    size_t child_capacity;
} CsNodeTarget;

extern const CsNodeType cs_pipeline_node_type;

/* Execute a unary f32 chain (nested pipelines are supported).
 * Publish output and commit node state only on success. Uses no heap. */
bool cs_node_step(CsNode *node, float input, float dt, float *output);

/* Targets are distinct objects and child arrays in schema preorder, starting with the root.
 * Load while the executor is idle. Keep data immutable until the next successful load.
 * An invalid schema returns NULL and leaves the targets unchanged. */
CsNode *cs_node_load(const uint8_t *data, size_t length,
                    const CsNodeTarget *targets, size_t target_count);

#endif
