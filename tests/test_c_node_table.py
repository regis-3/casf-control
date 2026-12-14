import subprocess
import tempfile
import unittest
from pathlib import Path

from control_model import Gain, PID, export_node_schema, load_pipeline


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
    static const char *names[3];
    static CsValueType types[3];
    static CsValue pool[3], pending[3];
    const CsNodeTarget targets[] = {
        {.node = &pid.node, .schema = &CsPidSchema, .size = sizeof pid},
        {.node = &gain.node, .schema = &CsGainSchema, .size = sizeof gain},
    };
    const CsSchemaStorage storage = {
        .instructions = instructions, .domain_rows = rows, .instruction_capacity = 2,
        .domains = domains, .domain_capacity = 1, .signal_names = names, .slot_types = types,
        .pool = pool, .pending_pool = pending, .slot_capacity = 3,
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


if __name__ == "__main__":
    unittest.main()
