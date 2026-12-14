import subprocess
import tempfile
import unittest
from pathlib import Path

from control_model import (ExecutionSession, TemperatureRelay,
                           encode_temperature_sample, export_node_schema, load_pipeline, slice_domain, slice_unit)


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "config/examples/temperature_sample/sampling.json"


class TemperatureGraphTests(unittest.TestCase):
    def test_python_schema_and_samples_execute_in_static_c_zoh(self):
        lookup = {"Relay": TemperatureRelay}.get
        full = load_pipeline(SCHEMA, resolve_type=lookup)
        receiver = slice_unit(full, "receiver")
        session = ExecutionSession(full)
        start = session.step({}, 0.04, domain="sensor_25hz")["measured"]
        older = {"temperature": 24.0, "valid": True}
        newer = {"temperature": 25.5, "valid": False}
        session.step({"raw": older}, 0.02, domain="plant_50hz")
        session.step({"raw": newer}, 0.02, domain="plant_50hz")
        latest = session.step({}, 0.04, domain="sensor_25hz")["measured"]

        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            full_schema = export_node_schema(full, work / "full.csn")
            receiver_schema = export_node_schema(receiver, work / "receiver.csn")
            buffered_model = slice_domain(full, "sensor_25hz")
            buffered_schema = export_node_schema(buffered_model, work / "buffered.csn")
            _, generated = session.export_c(work, "sampling")
            _, buffered = buffered_model.start().export_c(work, "sampling_receiver")
            (work / "sample.h").write_text(
                self._sample_array("older", encode_temperature_sample(older))
                + self._sample_array("newer", encode_temperature_sample(newer))
                + self._sample_array("expected_start", encode_temperature_sample(start))
                + self._sample_array("expected_latest", encode_temperature_sample(latest)),
                encoding="utf-8",
            )
            source = work / "check.c"
            source.write_text(_C_SOURCE, encoding="utf-8")
            runtime = ROOT / "c_runtime"
            output = work / "check"
            subprocess.run(
                ["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-pedantic", "-I", runtime,
                 source, generated, buffered, *sorted(runtime.glob("*.c")), "-lm", "-o", output],
                check=True,
            )
            subprocess.run([output, full_schema, receiver_schema, buffered_schema], check=True)

    @staticmethod
    def _sample_array(name, data):
        return f"static const uint8_t {name}[] = {{{', '.join(map(str, data))}}};\n"


_C_SOURCE = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "cs_runtime.h"
#include "cs_node_schema.h"
#include "sampling_pipeline.h"
#include "sampling_receiver_pipeline.h"
#include "sample.h"

#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))

static size_t read_schema(const char *path, uint8_t *data, size_t capacity) {
    FILE *file = fopen(path, "rb");
    assert(file);
    const size_t length = fread(data, 1, capacity, file);
    assert(feof(file) && !ferror(file));
    fclose(file);
    return length;
}

static void check_sample(const CsSchemaSession *session, const uint8_t expected_wire[]) {
    CsTemperatureSample expected;
    CsValue sample;
    uint32_t slot;
    assert(cs_temperature_sample_decode(expected_wire, CS_TEMPERATURE_SAMPLE_WIRE_SIZE, &expected));
    assert(cs_schema_session_port(session, true, "measured", &slot));
    assert(cs_execution_session_get_output(&session->execution, slot, &sample));
    assert(sample.type == CS_VALUE_TEMPERATURE);
    assert(sample.as.temperature.temperature == expected.temperature &&
           sample.as.temperature.valid == expected.valid);
}

static bool receive(CsSchemaSession *session, const char *name, const uint8_t *data, size_t length) {
    CsTemperatureSample sample;
    uint32_t slot;
    return cs_temperature_sample_decode(data, length, &sample) &&
           cs_schema_session_port(session, false, name, &slot) &&
           cs_execution_session_set_input(&session->execution, slot, cs_temperature(sample));
}

static bool step(CsSchemaSession *session, const char *name, float dt) {
    uint32_t domain;
    return cs_schema_session_domain(session, name, &domain) &&
           cs_execution_session_step(&session->execution, domain, dt, true, NULL, 0, NULL, 0);
}

static void check_generated(void) {
    assert(sampling_init());
    CsTemperatureSample sample;
    assert(cs_temperature_sample_decode(newer, sizeof newer, &sample));
    const CsPortValue input = {.slot = SAMPLING_IN_RAW, .value = cs_temperature(sample)};
    CsPortValue output = {.slot = SAMPLING_OUT_MEASURED};
    assert(sampling_step_io(SAMPLING_DOMAIN_PLANT_50HZ, 0.02f, true, &input, 1, NULL, 0));
    assert(sampling_step_io(SAMPLING_DOMAIN_SENSOR_25HZ, 0.04f, true, NULL, 0, &output, 1));
    assert(output.value.type == CS_VALUE_TEMPERATURE);
    assert(output.value.as.temperature.temperature == sample.temperature);
    assert(output.value.as.temperature.valid == sample.valid);

    assert(sampling_receiver_init());
    assert(sampling_receiver_write_input(SAMPLING_RECEIVER_IN_SAMPLE, cs_temperature(sample)));
    CsPortValue received = {.slot = SAMPLING_RECEIVER_OUT_MEASURED};
    assert(sampling_receiver_step_io(SAMPLING_RECEIVER_DOMAIN_SENSOR_25HZ, 0.04f, true,
                                    NULL, 0, &received, 1));
    assert(received.value.type == CS_VALUE_TEMPERATURE);
    assert(received.value.as.temperature.temperature == sample.temperature);
    assert(received.value.as.temperature.valid == sample.valid);
}

int main(int argc, char **argv) {
    assert(argc == 4);
    check_generated();
    static uint8_t full[2048], receiver[2048], buffered[2048];
    static CsNode nodes[2];
    static CsInstruction instructions[2];
    static uint32_t rows[2], inputs[1], outputs[1];
    static CsDomainDesc domains[2];
    static const char *names[4];
    static CsValueType types[4];
    static CsValue pool[4], pending[4];
    static CsCdcDesc channels[1];
    static CsCdcState states[1], pending_states[1];
    static CsSchemaSession session;
    const CsNodeTarget targets[] = {
        {.node = &nodes[0], .schema = &CsTemperatureRelaySchema, .size = sizeof(CsNode)},
        {.node = &nodes[1], .schema = &CsTemperatureRelaySchema, .size = sizeof(CsNode)},
    };
    const CsSchemaStorage storage = {
        .instructions = instructions, .domain_rows = rows, .instruction_capacity = ARRAY_SIZE(rows),
        .domains = domains, .domain_capacity = ARRAY_SIZE(domains),
        .signal_names = names, .slot_types = types, .pool = pool, .pending_pool = pending,
        .slot_capacity = ARRAY_SIZE(pool), .input_slots = inputs, .input_capacity = ARRAY_SIZE(inputs),
        .output_slots = outputs, .output_capacity = ARRAY_SIZE(outputs), .channels = channels,
        .states = states, .pending_states = pending_states, .channel_capacity = ARRAY_SIZE(channels),
    };
    const size_t full_size = read_schema(argv[1], full, sizeof full);
    assert(cs_schema_session_load(&session, full, full_size, targets, ARRAY_SIZE(targets), &storage));
    assert(step(&session, "sensor_25hz", 0.04f));
    check_sample(&session, expected_start);
    assert(receive(&session, "raw", older, sizeof older));
    assert(step(&session, "plant_50hz", 0.02f));
    assert(receive(&session, "raw", newer, sizeof newer));
    assert(step(&session, "plant_50hz", 0.02f));
    assert(step(&session, "sensor_25hz", 0.04f));
    check_sample(&session, expected_latest);

    CsCdcState state;
    assert(cs_execution_session_read_channel(&session.execution, "TemperatureSampling:link:1", &state));
    assert(state.current.type == CS_VALUE_TEMPERATURE && state.current.as.temperature.temperature == 25.5f);

    const size_t receiver_size = read_schema(argv[2], receiver, sizeof receiver);
    assert(cs_schema_session_load(&session, receiver, receiver_size, targets, 1, &storage));
    assert(!step(&session, "plant_50hz", 0.02f));
    CsArray boundaries = session.boundary_cdc;
    CsBoundary entry;
    assert(cs_schema_read_boundary(&boundaries, &entry) && !entry.outbound);
    assert(cs_execution_session_set_input(&session.execution, inputs[entry.port], entry.init));
    assert(step(&session, "sensor_25hz", 0.04f));
    check_sample(&session, expected_start);
    assert(receive(&session, "sample", older, sizeof older));
    assert(step(&session, "sensor_25hz", 0.04f));
    check_sample(&session, older);
    assert(receive(&session, "sample", newer, sizeof newer));
    assert(!receive(&session, "sample", older, sizeof older - 1));
    uint8_t invalid[CS_TEMPERATURE_SAMPLE_WIRE_SIZE];
    memcpy(invalid, older, sizeof invalid);
    invalid[4] = 2;
    assert(!receive(&session, "sample", invalid, sizeof invalid));
    const uint8_t nan[] = {0, 0, 0xc0, 0x7f, 1};
    assert(!receive(&session, "sample", nan, sizeof nan));
    assert(!cs_schema_session_load(&session, receiver, receiver_size - 1, targets, 1, &storage));
    assert(step(&session, "sensor_25hz", 0.04f));
    check_sample(&session, expected_latest);

    const size_t buffered_size = read_schema(argv[3], buffered, sizeof buffered);
    assert(cs_schema_session_load(&session, buffered, buffered_size, targets, 1, &storage));
    assert(receive(&session, "sample", older, sizeof older));
    assert(step(&session, "sensor_25hz", 0.04f));
    check_sample(&session, older);
    assert(cs_execution_session_read_channel(&session.execution, "TemperatureSampling:link:1", &state));
    assert(state.current.type == CS_VALUE_TEMPERATURE && state.current.as.temperature.valid);
    return 0;
}
'''
