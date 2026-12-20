import subprocess
import tempfile
import unittest
from pathlib import Path

from casf_control import Gain, PID, Pipeline, export_node_schema, load_pipeline


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/examples/pid_gain/controller.json"


class CNodeTableTests(unittest.TestCase):
    def test_load_pid_gain_schema_into_static_nodes(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            model = load_pipeline(CONFIG, resolve_type={"PID": PID, "Gain": Gain}.get)
            model.oid = 1
            model.children["gain"].oid = 2
            model.children["pid"].oid = 3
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
    *output = outputs.value.as.scalar.f32;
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

static uint32_t observed_events;
static CsExecutionEvent last_event;

static void listen_execution_event(const CsExecutionEvent *event, void *context) {
    (void)context;
    assert(event->kind == CS_EXECUTION_EVENT_NODE_STEP);
    observed_events++;
    last_event = *event;
}

int main(int argc, char **argv) {
    assert(argc == 3);
    static uint8_t data[4096];
    static uint8_t updated[4096];
    static CsGain gain;
    static CsPid pid;
    static CsSchemaSession session;
    static CsInstruction instructions[2];
    static uint32_t instruction_inputs[2 * CS_MAX_NODE_INPUTS];
    static uint32_t rows[2], inputs[1], outputs[1];
    static CsDomainDesc domains[1];
    static const char *names[4];
    static CsValueType types[4];
    static CsValue pool[4], pending[4];
    static CsFloatField config[6];
    static const char *config_names[6];
    static CsNodeOid node_oids[2];
    static const char *node_type_names[2];
    const CsNodeTarget targets[] = {
        {.node = &pid.node, .schema = &CsPidSchema, .size = sizeof pid},
        {.node = &gain.node, .schema = &CsGainSchema, .size = sizeof gain},
    };
    const CsSchemaStorage storage = {
        .instructions = instructions, .domain_rows = rows, .instruction_capacity = 2,
        .instruction_inputs = instruction_inputs,
        .instruction_input_capacity = sizeof instruction_inputs / sizeof instruction_inputs[0],
        .domains = domains, .domain_capacity = 1, .signal_names = names, .slot_types = types,
        .pool = pool, .pending_pool = pending, .slot_capacity = 4,
        .input_slots = inputs, .input_capacity = 1, .output_slots = outputs, .output_capacity = 1,
        .config = config, .config_names = config_names, .config_capacity = 6,
        .node_oids = node_oids, .node_oid_capacity = 2,
        .node_type_names = node_type_names,
    };
    const size_t length = read_schema(argv[1], data, sizeof data);
    assert(cs_schema_session_load(&session, data, length, targets, ARRAY_SIZE(targets), &storage));
    for (size_t i = 0; i < 2; ++i) {
        if (strcmp(node_oids[i].path, "PidGainController.pid") == 0) {
            assert(node_oids[i].component_count == 2);
            assert(node_oids[i].components[0] == 1u && node_oids[i].components[1] == 3u);
        } else if (strcmp(node_oids[i].path, "PidGainController.gain") == 0) {
            assert(node_oids[i].component_count == 2);
            assert(node_oids[i].components[0] == 1u && node_oids[i].components[1] == 2u);
        } else {
            assert(!"unexpected node OID path");
        }
    }
    CsNodeOid pid_oid = {.component_count = 2u, .components = {1u, 3u}};
    CsNode *resolved_node = NULL;
    const char *resolved_path = NULL;
    assert(cs_execution_session_find_node(&session.execution, &pid_oid, &resolved_node, &resolved_path));
    assert(resolved_node == &pid.node);
    assert(resolved_path && strcmp(resolved_path, "PidGainController.pid") == 0);
    assert(cs_execution_session_node_count(&session.execution) == 2);
    for (uint32_t i = 0; i < 2; ++i) {
        CsExecutionNodeInfo node_info = {0};
        assert(cs_execution_session_node_info(&session.execution, i, &node_info));
        assert(node_info.path && node_info.type_name && node_info.oid.path);
        assert(node_info.domain == 0u);
        assert(node_info.instruction == i);
    }
    CsExecutionNodeInfo pid_info = {0};
    assert(cs_execution_session_node_info(&session.execution, 0, &pid_info));
    assert(strcmp(pid_info.type_name, "PID") == 0);
    assert(cs_execution_session_signal_count(&session.execution) == 3);
    const char *metadata_name = NULL;
    CsValueType metadata_type = CS_VALUE_EMPTY;
    assert(cs_execution_session_signal_info(&session.execution, 0, &metadata_name, &metadata_type));
    assert(metadata_name && metadata_type == CS_VALUE_F32);
    assert(cs_execution_session_config_count(&session.execution) == 6);
    const char *config_name = NULL;
    float config_value = 0.0f;
    bool nonnegative = false;
    assert(cs_execution_session_config_info(&session.execution, 5, &config_name, &config_value, &nonnegative));
    assert(config_name && strstr(config_name, "gain.k") && config_value == 2.0f && !nonnegative);
    session.execution.event_listener = listen_execution_event;
    check_steps(&session);
    assert(observed_events == 9u);
    assert(last_event.tick == 4u && last_event.domain == 0u && last_event.dt == 0.5f);
    const CsConfigUpdate update = {.index = 5, .value = 3.0f};
    assert(cs_execution_session_apply_config(&session.execution, &update, 1));
    assert(cs_execution_session_get_config(&session.execution, 5, &config_value) && config_value == 3.0f);
    data[3] = 6;
    assert(!cs_schema_session_load(&session, data, length, targets, ARRAY_SIZE(targets), &storage));
    data[3] = 7;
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

    def test_load_zoh_channel_from_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            model = Pipeline("Zoh", inputs=("x",), outputs=("y",))
            model.domains = {"fast": {}, "slow": {}}
            producer = Gain("producer")
            producer.domain = "fast"
            consumer = Gain("consumer")
            consumer.domain = "slow"
            model.add(producer, inputs={"in": "in.x"})
            model.add(consumer)
            model.connect("producer.out", "consumer.in", cdc={"type": "zoh", "init": -5.0})
            model.expose("y", "consumer.out")
            schema = export_node_schema(model, work / "zoh.csn")
            harness = work / "check_zoh.c"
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
    static uint32_t instruction_inputs[2 * CS_MAX_NODE_INPUTS];
    static uint32_t rows[2], inputs[1], outputs[1];
    static CsDomainDesc domains[2];
    static const char *names[4];
    static CsValueType types[4];
    static CsValue pool[4], pending[4];
    static CsCdcDesc channels[1];
    static CsCdcState states[1], pending_states[1];
    static CsFloatField config[2];
    static const char *config_names[2];
    const CsNodeTarget targets[] = {
        {.node = &producer.node, .schema = &CsGainSchema, .size = sizeof producer},
        {.node = &consumer.node, .schema = &CsGainSchema, .size = sizeof consumer},
    };
    const CsSchemaStorage storage = {
        .instructions = instructions, .domain_rows = rows, .instruction_capacity = 2,
        .instruction_inputs = instruction_inputs,
        .instruction_input_capacity = sizeof instruction_inputs / sizeof instruction_inputs[0],
        .domains = domains, .domain_capacity = 2, .signal_names = names, .slot_types = types,
        .pool = pool, .pending_pool = pending, .slot_capacity = 4,
        .input_slots = inputs, .input_capacity = 1, .output_slots = outputs, .output_capacity = 1,
        .channels = channels, .states = states, .pending_states = pending_states, .channel_capacity = 1,
        .config = config, .config_names = config_names, .config_capacity = 2,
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
    assert(result.value.type == CS_VALUE_F32 && result.value.as.scalar.f32 == 2.0f);
    return 0;
}
''', encoding="utf-8")
            runtime = ROOT / "c_runtime"
            compiled = subprocess.run([
                "cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                "-I", runtime, harness, *sorted(runtime.glob("*.c")), "-lm", "-o", work / "check_zoh",
            ], capture_output=True, text=True)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            run = subprocess.run([work / "check_zoh", schema], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == "__main__":
    unittest.main()
