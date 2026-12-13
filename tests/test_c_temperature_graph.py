import subprocess
import tempfile
import unittest
from pathlib import Path

from control_model import (ExecutionSession, Node, StructType, TableExecutor,
                           encode_temperature_sample, export_node_schema, load_pipeline)


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "config/examples/temperature_sample/sampling.json"
SAMPLE = StructType("TemperatureSample", {"temperature": "f32", "valid": "bool"})


class Relay(Node):
    type_name = "Relay"
    input_ports = output_ports = ("sample",)
    input_types = output_types = {"sample": SAMPLE}

    def step(self, sample, *, dt):
        return sample


class TemperatureGraphTests(unittest.TestCase):
    def test_python_schema_and_samples_execute_in_static_c_zoh(self):
        lookup = {"Relay": Relay}.get
        full = load_pipeline(SCHEMA, resolve_type=lookup)
        receiver = load_pipeline(SCHEMA, resolve_type=lookup, target_unit="receiver")
        runner = TableExecutor(ExecutionSession(full))
        start = runner.step({}, 0.04, domain="sensor_25hz")["measured"]
        older = {"temperature": 24.0, "valid": True}
        newer = {"temperature": 25.5, "valid": False}
        runner.step({"raw": older}, 0.02, domain="plant_50hz")
        runner.step({"raw": newer}, 0.02, domain="plant_50hz")
        latest = runner.step({}, 0.04, domain="sensor_25hz")["measured"]

        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            full_schema = export_node_schema(full, work / "full.csn")
            receiver_schema = export_node_schema(receiver, work / "receiver.csn")
            (work / "sample.h").write_text(
                self._sample_array("older", encode_temperature_sample(older))
                + self._sample_array("newer", encode_temperature_sample(newer))
                + self._sample_array("expected_start", encode_temperature_sample(start))
                + self._sample_array("expected_latest", encode_temperature_sample(latest)),
                encoding="utf-8",
            )
            source = work / "check.c"
            source.write_text(_C_SOURCE, encoding="utf-8")
            runtime = ROOT / "src/control_model/compiler/runtime"
            output = work / "check"
            subprocess.run(
                ["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-pedantic", "-I", runtime,
                 source, runtime / "cs_temperature_graph.c", runtime / "cs_node_graph.c",
                 runtime / "cs_node.c", "-lm", "-o", output],
                check=True,
            )
            subprocess.run([output, full_schema, receiver_schema], check=True)

    @staticmethod
    def _sample_array(name, data):
        return f"static const uint8_t {name}[] = {{{', '.join(map(str, data))}}};\n"


_C_SOURCE = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "cs_temperature_graph.h"
#include "sample.h"

#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))

static bool relay(const void *context, const CsTemperatureSample *input,
                  float dt, CsTemperatureSample *output) {
    (void)context;
    (void)dt;
    *output = *input;
    return true;
}

static size_t read_schema(const char *path, uint8_t *data, size_t capacity) {
    FILE *file = fopen(path, "rb");
    assert(file);
    const size_t length = fread(data, 1, capacity, file);
    assert(feof(file) && !ferror(file));
    fclose(file);
    return length;
}

static void check_sample(const CsTemperatureGraph *graph, const uint8_t expected_wire[]) {
    CsTemperatureSample sample, expected;
    assert(cs_temperature_sample_decode(expected_wire, CS_TEMPERATURE_SAMPLE_WIRE_SIZE, &expected));
    assert(cs_temperature_graph_output(graph, "measured", &sample));
    assert(sample.temperature == expected.temperature && sample.valid == expected.valid);
}

int main(int argc, char **argv) {
    assert(argc == 3);
    static uint8_t full[2048], receiver[2048];
    static CsTemperatureSample slots[4], pending[4];
    static CsTemperatureCall calls[2];
    static CsTemperatureChannel channels[1];
    static const CsTemperatureTarget targets[] = {
        {.type = "Relay", .step = relay},
        {.type = "Relay", .step = relay},
    };
    static CsTemperatureGraph graph = {
        .signals = slots, .pending = pending, .signal_capacity = ARRAY_SIZE(slots),
        .calls = calls, .call_capacity = ARRAY_SIZE(calls),
        .channels = channels, .channel_capacity = ARRAY_SIZE(channels),
    };
    const size_t full_size = read_schema(argv[1], full, sizeof full);
    assert(cs_temperature_graph_load(&graph, full, full_size, targets, ARRAY_SIZE(targets)));
    assert(cs_temperature_graph_step(&graph, 1, 0.04f));
    check_sample(&graph, expected_start);
    CsTemperatureSample sample;
    assert(cs_temperature_sample_decode(older, sizeof older, &sample));
    assert(cs_temperature_graph_set_input(&graph, "raw", sample));
    assert(cs_temperature_graph_step(&graph, 0, 0.02f));
    assert(cs_temperature_sample_decode(newer, sizeof newer, &sample));
    assert(cs_temperature_graph_set_input(&graph, "raw", sample));
    assert(cs_temperature_graph_step(&graph, 0, 0.02f));
    assert(cs_temperature_graph_step(&graph, 1, 0.04f));
    check_sample(&graph, expected_latest);

    const size_t receiver_size = read_schema(argv[2], receiver, sizeof receiver);
    assert(cs_temperature_graph_load(&graph, receiver, receiver_size, targets, 1));
    assert(!cs_temperature_graph_step(&graph, 0, 0.02f));
    assert(cs_temperature_graph_step(&graph, 1, 0.04f));
    check_sample(&graph, expected_start);
    assert(cs_temperature_graph_receive(&graph, "sample", older, sizeof older));
    assert(cs_temperature_graph_step(&graph, 1, 0.04f));
    check_sample(&graph, older);
    assert(cs_temperature_graph_receive(&graph, "sample", newer, sizeof newer));
    assert(!cs_temperature_graph_receive(&graph, "sample", older, sizeof older - 1));
    uint8_t invalid[CS_TEMPERATURE_SAMPLE_WIRE_SIZE];
    memcpy(invalid, older, sizeof invalid);
    invalid[4] = 2;
    assert(!cs_temperature_graph_receive(&graph, "sample", invalid, sizeof invalid));
    const uint8_t nan[] = {0, 0, 0xc0, 0x7f, 1};
    assert(!cs_temperature_graph_receive(&graph, "sample", nan, sizeof nan));
    assert(!cs_temperature_graph_load(&graph, receiver, receiver_size - 1, targets, 1));
    assert(cs_temperature_graph_step(&graph, 1, 0.04f));
    check_sample(&graph, expected_latest);
    return 0;
}
'''
