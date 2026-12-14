/* Tabular execution API shared by generated C and .csn.
 * The plan describes domain order and slot bindings. The session owns the
 * mutable buffers, tick count, and last fault. Use one owner per session.
 */

#ifndef CS_EXECUTION_H
#define CS_EXECUTION_H

#include "cs_cdc.h"
#include "cs_nodes.h"

#define CS_C_ARTIFACT_VERSION 14u

typedef struct {
    uint32_t index;
    float value;
} CsConfigUpdate;

/* An input or output sample addressed by its signal slot. */
typedef struct {
    uint32_t slot;
    CsValue value;
} CsPortValue;

typedef struct {
    CsNode *node;
    const char *path;
    uint32_t inputs[3];
    uint32_t input_count;
    uint32_t output;
} CsInstruction;

typedef enum {
    CS_TICK_ROW_CDC_ADVANCE,
    CS_TICK_ROW_CDC_READ,
    CS_TICK_ROW_DELAY_READ,
    CS_TICK_ROW_NODE,
    CS_TICK_ROW_DELAY_STORE,
    CS_TICK_ROW_CDC_WRITE
} CsTickRowKind;

typedef struct {
    CsTickRowKind kind;
    uint32_t index; /* Channel descriptor or bound node instruction. */
} CsTickRow;

typedef struct {
    float *value;
    float initial;
    bool nonnegative;
    const char *name;
} CsFloatField;

typedef struct {
    const char *name;
    uint32_t row_offset;
    uint32_t row_count;
    float default_dt;
    float min_dt;
    float max_dt;
    uint32_t has_default_dt;
    bool boundary_only;
    /* .csn omits this table. Its rows are derived from the bindings. */
    const CsTickRow *tick_rows;
    uint32_t tick_row_count;
} CsDomainDesc;

typedef struct {
    const CsInstruction *rows;
    uint32_t row_count;
    const uint32_t *domain_rows;
    const CsDomainDesc *domains;
    uint32_t domain_count;
    const CsFloatField *config;
    uint32_t config_count;
    const CsFloatField *node_initial_state;
    uint32_t node_state_count;
    const uint32_t *input_slots;
    uint32_t input_count;
    const uint32_t *output_slots;
    uint32_t output_count;
    const char *const *signal_names;
    const CsValueType *slot_types;
    uint32_t pool_size;
} CsExecutionPlan;

typedef enum {
    CS_TICK_OK,
    CS_TICK_INVALID_DOMAIN,
    CS_TICK_INVALID_IO,
    CS_TICK_INVALID_DT,
    CS_TICK_INVALID_INPUT,
    CS_TICK_INVALID_OUTPUT
} CsTickStatus;

typedef struct {
    CsTickStatus status;
    const char *domain;
    const char *node;
    const char *signal;
} CsTickFault;

typedef struct {
    const CsExecutionPlan *plan;
    CsValue *pool;
    CsValue *pending_pool;
    CsCdcRuntime cdc;
    CsCdcState *pending_channels;
    bool enabled;
    uint32_t tick;
    CsTickFault fault;
} CsExecutionSession;

bool cs_execution_session_validate(const CsExecutionSession *session);
bool cs_execution_session_init(CsExecutionSession *session);
void cs_execution_session_reset(CsExecutionSession *session);
bool cs_execution_session_set_enabled(CsExecutionSession *session, bool enabled);
/* Run one domain. Pass has_dt=false to use configured timing.
 * On failure, the previous committed state and the caller's outputs are preserved.
 */
bool cs_execution_session_step(CsExecutionSession *session, uint32_t domain, float dt, bool has_dt,
                               const CsPortValue *inputs, uint32_t input_count,
                               CsPortValue *outputs, uint32_t output_count);
/* Read a committed sample by its fully qualified signal name. */
bool cs_execution_session_read_signal(const CsExecutionSession *session, const char *name, float *value);
bool cs_execution_session_read_value(const CsExecutionSession *session, const char *name, CsValue *value);
bool cs_execution_session_read_channel(const CsExecutionSession *session, const char *link_id, CsCdcState *state);
bool cs_execution_session_set_input(CsExecutionSession *session, uint32_t slot, CsValue value);
bool cs_execution_session_get_output(const CsExecutionSession *session, uint32_t slot, CsValue *value);
bool cs_execution_session_apply_config(CsExecutionSession *session, const CsConfigUpdate *updates, uint32_t count);
bool cs_execution_session_get_config(const CsExecutionSession *session, uint32_t index, float *value);
/* Enumerate immutable plan metadata in slot/config-index order. Returned names
 * borrow the static plan or .csn payload and remain valid for that lifetime. */
uint32_t cs_execution_session_signal_count(const CsExecutionSession *session);
bool cs_execution_session_signal_info(const CsExecutionSession *session, uint32_t index,
                                     const char **name, CsValueType *type);
uint32_t cs_execution_session_config_count(const CsExecutionSession *session);
bool cs_execution_session_config_info(const CsExecutionSession *session, uint32_t index,
                                     const char **name, float *value, bool *nonnegative);

#endif
