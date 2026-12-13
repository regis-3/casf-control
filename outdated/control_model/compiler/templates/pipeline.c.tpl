#include "${symbol}_pipeline.h"

static float ${symbol}_pool[$pool_capacity];
static float ${symbol}_next[$next_capacity];
static CsCdcState ${symbol}_cdc_states[$cdc_capacity];
static float ${symbol}_fifo[$fifo_capacity];

$arrays

static const CsPipelinePlan ${symbol}_plan = {
    ${symbol}_rows, ${row_count}u, ${symbol}_slots, ${slot_count}u,
    ${symbol}_domain_rows, ${symbol}_domains, ${domain_count}u,
    ${symbol}_initial, ${symbol}_config_slots, ${config_count}u,
    ${symbol}_top_outputs, ${top_output_count}u,
    ${symbol}_input_slots, ${input_count}u,
    ${symbol}_output_slots, ${output_count}u,
    ${pool_size}u, ${next_state_count}u
};
static CsPipeline ${symbol}_runtime = {
    &${symbol}_plan, ${symbol}_pool, ${symbol}_next,
    {${symbol}_cdc_desc, ${symbol}_cdc_states, ${cdc_count}u,
     ${symbol}_fifo, ${fifo_size}u, ${symbol}_pool, ${pool_size}u, ${domain_count}u},
    false
};

bool ${symbol}_init(void) { return cs_pipeline_init(&${symbol}_runtime); }
void ${symbol}_reset(void) { cs_pipeline_reset(&${symbol}_runtime); }
bool ${symbol}_step(uint32_t domain, float dt, bool has_dt) {
    return cs_pipeline_step(&${symbol}_runtime, domain, dt, has_dt);
}
bool ${symbol}_set_enabled(bool enabled) {
    return cs_pipeline_set_enabled(&${symbol}_runtime, enabled);
}
bool ${symbol}_step_io(uint32_t domain, float dt, bool has_dt,
                       const CsPortValue *inputs, uint32_t input_count,
                       CsPortValue *outputs, uint32_t output_count) {
    return cs_pipeline_step_io(&${symbol}_runtime, domain, dt, has_dt,
                                          inputs, input_count, outputs, output_count);
}
bool ${symbol}_set_input(uint32_t slot, float value) {
    return cs_pipeline_set_input(&${symbol}_runtime, slot, value);
}
bool ${symbol}_get_output(uint32_t slot, float *value) {
    return cs_pipeline_get_output(&${symbol}_runtime, slot, value);
}
bool ${symbol}_apply_config(const CsConfigUpdate *updates, uint32_t count) {
    return cs_pipeline_apply_config(&${symbol}_runtime, updates, count);
}
bool ${symbol}_get_config(uint32_t index, float *value) {
    return cs_pipeline_get_config(&${symbol}_runtime, index, value);
}
CsPipeline *${symbol}_instance(void) { return &${symbol}_runtime; }
float *${symbol}_pool_data(void) { return ${symbol}_pool; }
