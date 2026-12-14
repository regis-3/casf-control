import subprocess
import tempfile
import unittest
from pathlib import Path

from control_model import Gain, PID, Pipeline, export_node_schema, load_pipeline


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/examples/pid_gain/controller.json"


class CNodeTableTests(unittest.TestCase):
    def test_load_pid_gain_schema_into_static_nodes(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            model = load_pipeline(CONFIG, resolve_type={"PID": PID, "Gain": Gain}.get)
            schema = export_node_schema(model, work / "controller.csn")
            model.children["gain"].k = 3.0
            changed = export_node_schema(model, work / "changed.csn")
            harness = work / "check.c"
            harness.write_text(
                r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "cs_runtime.h"
#include "cs_node_schema.h"

#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))

static bool step(CsSchemaSession *session, float input, float dt, float *output) {
    uint32_t in, out;
    assert(cs_schema_session_port(session, false, "error", &in));
    assert(cs_schema_session_port(session, true, "command", &out));
    const CsPortValue inputs = {.slot = in, .value = cs_f32(input)};
    CsPortValue outputs = {.slot = out};
    if (!cs_execution_session_step(&session->execution, 0, dt, true, &inputs, 1, &outputs, 1)) return false;
    assert(outputs.value.type == CS_VALUE_F32);
    *output = outputs.value.as.f32;
    return true;
}

static void check_steps(CsSchemaSession *session) {
    const float inputs[] = {1.0f, 3.0f, 2.0f, -1.0f};
    const float dt[] = {0.5f, 0.5f, 0.0f, 0.5f};
    const float expected[] = {2.5f, 7.5f, 5.5f, -3.5f};
    for (size_t i = 0; i < ARRAY_SIZE(inputs); ++i) {
        float output = 99.0f;
        if (i == 3) {
            assert(!step(session, 2e38f, 2.0f, &output));
            assert(output == 99.0f);
        }
        assert(step(session, inputs[i], dt[i], &output) && output == expected[i]);
    }
}

static size_t read_schema(const char *path, uint8_t *data, size_t capacity) {
    FILE *file = fopen(path, "rb");
    assert(file);
    const size_t length = fread(data, 1, capacity, file);
    assert(feof(file) && !ferror(file));
    fclose(file);
    return length;
}

int main(int argc, char **argv) {
    assert(argc == 3);
    static uint8_t data[512];
    static uint8_t updated[512];
    static CsGain gain;
    static CsPid pid;
    static CsSchemaSession session;
    static CsInstruction instructions[2];
    static uint32_t rows[2], inputs[1], outputs[1];
    static CsDomainDesc domains[1];
    static const char *names[4];
    static CsValueType types[4];
    static CsValue pool[4], pending[4];
    const CsNodeTarget targets[] = {
        {.node = &pid.node, .schema = &CsPidSchema, .size = sizeof pid},
        {.node = &gain.node, .schema = &CsGainSchema, .size = sizeof gain},
    };
    const CsSchemaStorage storage = {
        .instructions = instructions, .domain_rows = rows, .instruction_capacity = 2,
        .domains = domains, .domain_capacity = 1, .signal_names = names, .slot_types = types,
        .pool = pool, .pending_pool = pending, .slot_capacity = 4,
        .input_slots = inputs, .input_capacity = 1, .output_slots = outputs, .output_capacity = 1,
    };
    const size_t length = read_schema(argv[1], data, sizeof data);
    assert(cs_schema_session_load(&session, data, length, targets, ARRAY_SIZE(targets), &storage));
    check_steps(&session);
    assert(!cs_schema_session_load(&session, data, length, targets, 1, &storage));
    data[3] = 4;
    assert(!cs_schema_session_load(&session, data, length, targets, ARRAY_SIZE(targets), &storage));
    data[3] = 5;

    const size_t updated_length = read_schema(argv[2], updated, sizeof updated);
    assert(cs_schema_session_load(&session, updated, updated_length, targets, ARRAY_SIZE(targets), &storage));
    float output = 0.0f;
    assert(step(&session, 1.0f, 0.5f, &output) && output == 3.75f);
    return 0;
}
''', encoding="utf-8",
            )
            runtime = ROOT / "c_runtime"
            core = sorted(runtime.glob("*.c"))
            executable = work / "check"
            compiled = subprocess.run([
                "cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                "-I", runtime, harness, *core, "-lm", "-o", executable,
            ], capture_output=True, text=True)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            run = subprocess.run([executable, schema, changed], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_load_latch_channel_from_schema_as_zoh(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            model = Pipeline("Latch", inputs=("x",), outputs=("y",))
            model.domains = {"fast": {}, "slow": {}}
            producer = Gain("producer")
            producer.domain = "fast"
            consumer = Gain("consumer")
            consumer.domain = "slow"
            model.add(producer, inputs={"in": "in.x"})
            model.add(consumer)
            model.connect("producer.out", "consumer.in", cdc={"type": "latch", "init": -5.0})
            model.expose("y", "consumer.out")
            schema = export_node_schema(model, work / "latch.csn")
            harness = work / "check_latch.c"
            harness.write_text(r'''
#include <assert.h>
#include <stdio.h>
#include "cs_runtime.h"
#include "cs_node_schema.h"

int main(int argc, char **argv) {
    assert(argc == 2);
    static uint8_t data[512];
    FILE *file = fopen(argv[1], "rb");
    assert(file);
    size_t length = fread(data, 1, sizeof data, file);
    assert(feof(file) && !ferror(file));
    fclose(file);
    static CsGain producer, consumer;
    static CsSchemaSession session;
    static CsInstruction instructions[2];
    static uint32_t rows[2], inputs[1], outputs[1];
    static CsDomainDesc domains[2];
    static const char *names[4];
    static CsValueType types[4];
    static CsValue pool[4], pending[4];
    static CsCdcDesc channels[1];
    static CsCdcState states[1], pending_states[1];
    const CsNodeTarget targets[] = {
        {.node = &producer.node, .schema = &CsGainSchema, .size = sizeof producer},
        {.node = &consumer.node, .schema = &CsGainSchema, .size = sizeof consumer},
    };
    const CsSchemaStorage storage = {
        .instructions = instructions, .domain_rows = rows, .instruction_capacity = 2,
        .domains = domains, .domain_capacity = 2, .signal_names = names, .slot_types = types,
        .pool = pool, .pending_pool = pending, .slot_capacity = 4,
        .input_slots = inputs, .input_capacity = 1, .output_slots = outputs, .output_capacity = 1,
        .channels = channels, .states = states, .pending_states = pending_states, .channel_capacity = 1,
    };
    assert(cs_schema_session_load(&session, data, length, targets, 2, &storage));
    uint32_t fast, slow, input, output;
    assert(cs_schema_session_domain(&session, "fast", &fast));
    assert(cs_schema_session_domain(&session, "slow", &slow));
    assert(cs_schema_session_port(&session, false, "x", &input));
    assert(cs_schema_session_port(&session, true, "y", &output));
    const CsPortValue sample = {.slot = input, .value = cs_f32(2.0f)};
    assert(cs_execution_session_step(&session.execution, fast, 0.0f, true, &sample, 1, NULL, 0));
    CsPortValue result = {.slot = output};
    assert(cs_execution_session_step(&session.execution, slow, 0.0f, true, NULL, 0, &result, 1));
    assert(result.value.type == CS_VALUE_F32 && result.value.as.f32 == 2.0f);
    return 0;
}
''', encoding="utf-8")
            runtime = ROOT / "c_runtime"
            compiled = subprocess.run([
                "cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                "-I", runtime, harness, *sorted(runtime.glob("*.c")), "-lm", "-o", work / "check_latch",
            ], capture_output=True, text=True)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            run = subprocess.run([work / "check_latch", schema], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == "__main__":
    unittest.main()
