#ifndef CS_PIPELINE_H
#define CS_PIPELINE_H

#include "cs_cdc.h"
#include "cs_ops.h"

#define CS_C_ARTIFACT_VERSION 5u

typedef struct {
    uint32_t index;
    float value;
} CsConfigUpdate;

/* Physical pool slot and sample. step_io handles one complete owner tick. */
typedef struct {
    uint32_t slot;
    float value;
} CsPortValue;

typedef struct {
    uint32_t op;
    uint32_t in_offset, in_count;
    uint32_t out_offset, out_count;
    uint32_t cfg_offset, cfg_count;
    uint32_t state_offset, state_count;
    uint32_t next_offset;
} CsOpRow;

typedef struct {
    uint32_t row_offset;
    uint32_t row_count;
    float default_dt;
    float min_dt;
    float max_dt;
    uint32_t has_default_dt;
} CsDomainDesc;

typedef struct {
    const CsOpRow *rows;
    uint32_t row_count;
    const uint32_t *slots;
    uint32_t slot_count;
    const uint32_t *domain_rows;
    const CsDomainDesc *domains;
    uint32_t domain_count;
    const float *init_pool;
    const uint32_t *config_slots;
    uint32_t config_count;
    const uint32_t *top_outputs;
    uint32_t top_output_count;
    const uint32_t *input_slots;
    uint32_t input_count;
    const uint32_t *output_slots;
    uint32_t output_count;
    uint32_t pool_size;
    uint32_t next_state_count;
} CsPipelinePlan;

typedef struct {
    const CsPipelinePlan *plan;
    float *pool;
    float *next_state;
    CsCdcRuntime cdc;
    bool enabled;
} CsPipeline;

bool cs_pipeline_validate(const CsPipeline *pipeline);
bool cs_pipeline_init(CsPipeline *pipeline);
void cs_pipeline_reset(CsPipeline *pipeline);
bool cs_pipeline_step(CsPipeline *pipeline, uint32_t domain, float dt, bool has_dt);
bool cs_pipeline_set_enabled(CsPipeline *pipeline, bool enabled);
bool cs_pipeline_step_io(CsPipeline *pipeline, uint32_t domain,
                                    float dt, bool has_dt,
                                    const CsPortValue *inputs, uint32_t input_count,
                                    CsPortValue *outputs, uint32_t output_count);
bool cs_pipeline_set_input(CsPipeline *pipeline, uint32_t slot, float value);
bool cs_pipeline_get_output(const CsPipeline *pipeline, uint32_t slot, float *value);
bool cs_pipeline_apply_config(CsPipeline *pipeline,
                                         const CsConfigUpdate *updates, uint32_t count);
bool cs_pipeline_get_config(const CsPipeline *pipeline,
                                       uint32_t index, float *value);

#endif
