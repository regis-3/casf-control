/* Built-in operator descriptors. Include after the callbacks in cs_operators.c. */

#ifndef CS_OPERATOR_TYPES_H
#define CS_OPERATOR_TYPES_H

const CsNodeType CsPidType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = pid_prepare,
    .commit = pid_commit,
};

const CsNodeType CsGainType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = gain_node_step,
};

const CsNodeType CsSubtractorType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 2,
    .step = subtractor_step,
};

const CsNodeType CsClampType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = clamp_step,
};

const CsNodeType CsAdderType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 2,
    .step = adder_step,
};

const CsNodeType CsIntegratorType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = integrator_step,
    .commit = integrator_commit,
};

const CsNodeType CsUnitDelayType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = unit_delay_step,
    .commit = unit_delay_commit,
    .previous_output = unit_delay_previous,
};

const CsNodeType CsTemperatureRelayType = {
    .sample_type = CS_VALUE_TEMPERATURE,
    .input_count = 1,
    .step = temperature_relay,
};

#endif
