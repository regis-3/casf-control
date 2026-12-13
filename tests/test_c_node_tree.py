import subprocess
import tempfile
import unittest
from pathlib import Path

from control_model import Gain, PID, export_node_schema, load_pipeline


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/examples/pid_gain/controller.json"


class CNodeTreeTests(unittest.TestCase):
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
#include "cs_nodes.h"

#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))

static void check_tree(CsNode *root) {
    assert(root && !root->parent && root->children.count == 2);
    CsNode *const *children = root->children.items;
    /* Model order deliberately differs from execution order. */
    assert(children[0]->parent == root && strcmp(children[0]->id, "gain") == 0);
    assert(children[1]->parent == root && strcmp(children[1]->id, "pid") == 0);
    const uint8_t *links = root->links.items;
    assert(root->links.count == 3);
    assert(links[1] == 0); /* pid.out -> gain.in */

    const float inputs[] = {1.0f, 3.0f, 2.0f, -1.0f};
    const float dt[] = {0.5f, 0.5f, 0.0f, 0.5f};
    const float expected[] = {2.5f, 7.5f, 5.5f, -3.5f};
    for (size_t i = 0; i < ARRAY_SIZE(inputs); ++i) {
        float output = 99.0f;
        if (i == 3) {
            assert(!cs_node_step(root, 2e38f, 2.0f, &output));
            assert(output == 99.0f);
        }
        assert(cs_node_step(root, inputs[i], dt[i], &output));
        assert(output == expected[i]);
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
    static CsNode controller;
    static CsGain gain;
    static CsPid pid;
    static CsNode *children[2];
    const CsNodeTarget targets[] = {
        {.node = &controller, .type = &cs_pipeline_node_type, .size = sizeof controller,
         .children = children, .child_capacity = ARRAY_SIZE(children)},
        {.node = &gain.node, .type = &cs_gain_type, .size = sizeof gain},
        {.node = &pid.node, .type = &cs_pid_type, .size = sizeof pid},
    };
    const size_t length = read_schema(argv[1], data, sizeof data);
    CsNode *loaded = cs_node_load(data, length, targets, ARRAY_SIZE(targets));
    check_tree(loaded);
    assert(cs_node_load(data, length, targets, ARRAY_SIZE(targets) - 1) == NULL);

    /* A new runtime config can override the generated parameters. */
    const size_t updated_length = read_schema(argv[2], updated, sizeof updated);
    loaded = cs_node_load(updated, updated_length, targets, ARRAY_SIZE(targets));
    float output = 0.0f;
    assert(cs_node_step(loaded, 1.0f, 0.5f, &output) && output == 3.75f);
    return 0;
}
''', encoding="utf-8",
            )
            runtime = ROOT / "src/control_model/compiler/runtime"
            core = [runtime / name for name in ("cs_node.c", "cs_node_load.c", "cs_nodes.c", "cs_pid.c")]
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
