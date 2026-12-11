#include "${symbol}_pipeline.h"

static float ${symbol}_pool[$pool_capacity];
static float ${symbol}_next[$next_capacity];
static ControlModelCdcState ${symbol}_cdc_states[$cdc_capacity];
static float ${symbol}_fifo[$fifo_capacity];

$arrays

static const ControlModelPipelinePlan ${symbol}_plan = {
    ${symbol}_rows, ${row_count}u, ${symbol}_slots, ${slot_count}u,
    ${symbol}_domain_rows, ${symbol}_domains, ${domain_count}u,
    ${symbol}_initial, ${symbol}_config_slots, ${config_count}u,
    ${symbol}_top_outputs, ${top_output_count}u,
    ${symbol}_input_slots, ${input_count}u,
    ${symbol}_output_slots, ${output_count}u,
    ${pool_size}u, ${next_state_count}u
};
static ControlModelPipeline ${symbol}_runtime = {
    &${symbol}_plan, ${symbol}_pool, ${symbol}_next,
    {${symbol}_cdc_desc, ${symbol}_cdc_states, ${cdc_count}u,
     ${symbol}_fifo, ${fifo_size}u, ${symbol}_pool, ${pool_size}u, ${domain_count}u},
    false
};

bool ${symbol}_init(void) { return control_model_pipeline_init(&${symbol}_runtime); }
void ${symbol}_reset(void) { control_model_pipeline_reset(&${symbol}_runtime); }
bool ${symbol}_step(uint32_t domain, float dt, bool has_dt) {
    return control_model_pipeline_step(&${symbol}_runtime, domain, dt, has_dt);
}
bool ${symbol}_set_enabled(bool enabled) {
    return control_model_pipeline_set_enabled(&${symbol}_runtime, enabled);
}
bool ${symbol}_step_io(uint32_t domain, float dt, bool has_dt,
                       const ControlModelPortValue *inputs, uint32_t input_count,
                       ControlModelPortValue *outputs, uint32_t output_count) {
    return control_model_pipeline_step_io(&${symbol}_runtime, domain, dt, has_dt,
                                          inputs, input_count, outputs, output_count);
}
bool ${symbol}_set_input(uint32_t slot, float value) {
    return control_model_pipeline_set_input(&${symbol}_runtime, slot, value);
}
bool ${symbol}_get_output(uint32_t slot, float *value) {
    return control_model_pipeline_get_output(&${symbol}_runtime, slot, value);
}
bool ${symbol}_apply_config(const ControlModelConfigUpdate *updates, uint32_t count) {
    return control_model_pipeline_apply_config(&${symbol}_runtime, updates, count);
}
bool ${symbol}_get_config(uint32_t index, float *value) {
    return control_model_pipeline_get_config(&${symbol}_runtime, index, value);
}
ControlModelPipeline *${symbol}_instance(void) { return &${symbol}_runtime; }
float *${symbol}_pool_data(void) { return ${symbol}_pool; }
