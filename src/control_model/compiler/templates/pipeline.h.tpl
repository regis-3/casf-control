/* Generated model interface. Operator code is in control_model_ops.c. */
#ifndef $guard
#define $guard
#include "control_model_pipeline.h"

#define ${upper}_ARTIFACT_VERSION ${artifact_version}u
#if CONTROL_MODEL_C_ARTIFACT_VERSION != ${upper}_ARTIFACT_VERSION
#error "Generated model and control_model C runtime artifact versions differ"
#endif

$size_lines
#define ${upper}_RAM_OBJECT_BYTES ($ram_bytes)
#define ${upper}_FLASH_OBJECT_BYTES ($flash_bytes)

$macro_lines

bool ${symbol}_init(void);
void ${symbol}_reset(void);
bool ${symbol}_step(uint32_t domain, float dt, bool has_dt);
bool ${symbol}_set_enabled(bool enabled);
bool ${symbol}_step_io(uint32_t domain, float dt, bool has_dt,
                       const ControlModelPortValue *inputs, uint32_t input_count,
                       ControlModelPortValue *outputs, uint32_t output_count);
bool ${symbol}_set_input(uint32_t slot, float value);
bool ${symbol}_get_output(uint32_t slot, float *value);
bool ${symbol}_apply_config(const ControlModelConfigUpdate *updates, uint32_t count);
bool ${symbol}_get_config(uint32_t index, float *value);
ControlModelPipeline *${symbol}_instance(void);
float *${symbol}_pool_data(void);

#endif
