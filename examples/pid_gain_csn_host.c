#include <stdio.h>

#include "cs_node_schema.h"
#include "cs_runtime.h"

int main(int argc, char **argv) {
    if (argc != 2) {
        fputs("usage: pid_gain_csn FILE.csn\n", stderr);
        return 1;
    }
    FILE *file = fopen(argv[1], "rb");
    if (!file) {
        perror(argv[1]);
        return 1;
    }
    static uint8_t payload[512];
    const size_t length = fread(payload, 1, sizeof payload, file);
    const bool complete = fgetc(file) == EOF && !ferror(file);
    fclose(file);
    if (!complete) {
        fputs("cannot read a complete schema into the demo buffer\n", stderr);
        return 1;
    }

    static CsPid pid;
    static CsGain gain;
    const CsNodeTarget targets[] = {
        {.node = &pid.node, .schema = &CsPidSchema, .size = sizeof pid},
        {.node = &gain.node, .schema = &CsGainSchema, .size = sizeof gain},
    };
    static CsSchemaSession session;
    static CsInstruction instructions[2];
static uint32_t instruction_inputs[2 * CS_MAX_NODE_INPUTS];
    static uint32_t rows[2], inputs[1], outputs[1];
    static CsDomainDesc domains[1];
    static const char *names[3];
    static CsValueType types[3];
    static CsValue pool[3], pending[3];
    static CsFloatField config[2];
    static const char *config_names[2];
    const CsSchemaStorage storage = {
        .instructions = instructions, .domain_rows = rows, .instruction_capacity = 2,
        .instruction_inputs = instruction_inputs,
        .instruction_input_capacity = sizeof instruction_inputs / sizeof instruction_inputs[0],
        .domains = domains, .domain_capacity = 1,
        .signal_names = names, .slot_types = types, .pool = pool, .pending_pool = pending, .slot_capacity = 3,
        .input_slots = inputs, .input_capacity = 1, .output_slots = outputs, .output_capacity = 1,
        .config = config, .config_names = config_names, .config_capacity = 2,
    };
    uint32_t in, out, domain;
    if (!cs_schema_session_load(&session, payload, length, targets, 2u, &storage) ||
        !cs_schema_session_domain(&session, "default", &domain) ||
        !cs_schema_session_port(&session, false, "error", &in) ||
        !cs_schema_session_port(&session, true, "command", &out)) {
        fputs("schema does not match the PID → Gain demo\n", stderr);
        return 1;
    }

    const CsPortValue input = {.slot = in, .value = cs_f32(1.0f)};
    CsPortValue output = {.slot = out};
    if (!cs_execution_session_step(&session.execution, domain, 0.5f, true, &input, 1u, &output, 1u) ||
        output.value.type != CS_VALUE_F32) {
        fputs("domain tick failed\n", stderr);
        return 1;
    }
    printf("command=%.1f\n", (double)output.value.as.scalar.f32);
    return output.value.as.scalar.f32 == 2.5f ? 0 : 1;
}
