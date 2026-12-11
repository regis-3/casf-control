#ifndef CONTROL_MODEL_PIPELINE_H
#define CONTROL_MODEL_PIPELINE_H

#include "control_model_cdc.h"
#include "control_model_ops.h"

#define CONTROL_MODEL_C_ARTIFACT_VERSION 4u

typedef struct {
    uint32_t index;
    float value;
} ControlModelConfigUpdate;

/* Physical pool slot and sample. step_io handles one complete owner tick. */
typedef struct {
    uint32_t slot;
    float value;
} ControlModelPortValue;

typedef struct {
    uint32_t op;
    uint32_t in_offset, in_count;
    uint32_t out_offset, out_count;
    uint32_t cfg_offset, cfg_count;
    uint32_t state_offset, state_count;
    uint32_t next_offset;
} ControlModelOpRow;

typedef struct {
    uint32_t row_offset;
    uint32_t row_count;
    float default_dt;
    float min_dt;
    float max_dt;
    uint32_t has_default_dt;
} ControlModelDomainDesc;

typedef struct {
    const ControlModelOpRow *rows;
    uint32_t row_count;
    const uint32_t *slots;
    uint32_t slot_count;
    const uint32_t *domain_rows;
    const ControlModelDomainDesc *domains;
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
} ControlModelPipelinePlan;

typedef struct {
    const ControlModelPipelinePlan *plan;
    float *pool;
    float *next_state;
    ControlModelCdcRuntime cdc;
    bool enabled;
} ControlModelPipeline;

bool control_model_pipeline_validate(const ControlModelPipeline *pipeline);
bool control_model_pipeline_init(ControlModelPipeline *pipeline);
void control_model_pipeline_reset(ControlModelPipeline *pipeline);
bool control_model_pipeline_step(ControlModelPipeline *pipeline, uint32_t domain, float dt, bool has_dt);
bool control_model_pipeline_set_enabled(ControlModelPipeline *pipeline, bool enabled);
bool control_model_pipeline_step_io(ControlModelPipeline *pipeline, uint32_t domain,
                                    float dt, bool has_dt,
                                    const ControlModelPortValue *inputs, uint32_t input_count,
                                    ControlModelPortValue *outputs, uint32_t output_count);
bool control_model_pipeline_set_input(ControlModelPipeline *pipeline, uint32_t slot, float value);
bool control_model_pipeline_get_output(const ControlModelPipeline *pipeline, uint32_t slot, float *value);
bool control_model_pipeline_apply_config(ControlModelPipeline *pipeline,
                                         const ControlModelConfigUpdate *updates, uint32_t count);
bool control_model_pipeline_get_config(const ControlModelPipeline *pipeline,
                                       uint32_t index, float *value);

#endif
