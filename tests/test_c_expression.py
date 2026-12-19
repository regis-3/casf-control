import subprocess
import tempfile
import unittest
from pathlib import Path

from casf_control import Expression, Pipeline, export_node_schema
from casf_control.operators.expression_ir import compile_expression


ROOT = Path(__file__).resolve().parents[1]


class CExpressionTests(unittest.TestCase):
    def test_runtime_capabilities_report_csn_and_expression_limits(self):
        source = r'''
#include <assert.h>
#include "cs_runtime.h"

int main(void) {
    CsRuntimeCapabilities capabilities;
    cs_execution_runtime_capabilities(&capabilities);
    assert(capabilities.csn_version == 9u);
    assert(capabilities.c_artifact_version == 15u);
    assert(capabilities.max_node_inputs >= 4u);
    assert(capabilities.max_expression_instructions >= 8u);
    assert(capabilities.max_expression_stack >= 2u);
    assert(capabilities.supports_runtime_table && capabilities.supports_expression);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            test_c = folder / "capabilities_test.c"
            executable = folder / "capabilities_test"
            test_c.write_text(source, encoding="utf-8")
            runtime = ROOT / "c_runtime"
            subprocess.run([
                "cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                "-I", runtime, test_c, *sorted(runtime.glob("*.c")), "-lm", "-o", executable,
            ], check=True, capture_output=True, text=True)
            subprocess.run([executable], check=True)

    def test_runtime_schema_loads_expression_program(self):
        model = Pipeline("RuntimeExpression", inputs=("a", "b", "c", "d"), outputs=("result",))
        expression = Expression("sum", "a + b + c + d")
        model.add(expression, inputs={name: f"in.{name}" for name in expression.input_ports})
        model.expose("result", "sum.out")
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            schema = export_node_schema(model, work / "expression.csn")
            source = work / "check.c"
            source.write_text(r'''
#include <assert.h>
#include <stdio.h>
#include "cs_runtime.h"
#include "cs_node_schema.h"

int main(int argc, char **argv) {
    assert(argc == 2);
    static uint8_t data[4096];
    FILE *file = fopen(argv[1], "rb");
    assert(file);
    size_t length = fread(data, 1, sizeof data, file);
    assert(feof(file) && !ferror(file));
    fclose(file);
    static CsExpressionNode expression;
    static CsSchemaSession session;
    static CsInstruction instructions[1];
    static uint32_t instruction_inputs[CS_MAX_NODE_INPUTS];
    static CsExpressionInstruction expression_instructions[CS_EXPRESSION_MAX_INSTRUCTIONS];
    static CsExpressionProgram expression_programs[1];
    static CsNodeType expression_types[1];
    static uint32_t rows[1], inputs[4], outputs[1];
    static CsDomainDesc domains[1];
    static const char *names[5];
    static CsValueType types[5];
    static CsValue pool[5], pending[5];
    const CsNodeTarget target = {
        .node = &expression.node, .schema = &CsExpressionSchema, .size = sizeof expression,
    };
    const CsSchemaStorage storage = {
        .instructions = instructions, .domain_rows = rows, .instruction_capacity = 1,
        .instruction_inputs = instruction_inputs,
        .instruction_input_capacity = CS_MAX_NODE_INPUTS,
        .expression_instructions = expression_instructions,
        .expression_instruction_capacity = CS_EXPRESSION_MAX_INSTRUCTIONS,
        .expression_programs = expression_programs, .expression_program_capacity = 1,
        .expression_types = expression_types, .expression_type_capacity = 1,
        .domains = domains, .domain_capacity = 1, .signal_names = names, .slot_types = types,
        .pool = pool, .pending_pool = pending, .slot_capacity = 5,
        .input_slots = inputs, .input_capacity = 4, .output_slots = outputs, .output_capacity = 1,
    };
    assert(cs_schema_session_load(&session, data, length, &target, 1, &storage));
    for (uint32_t slot = 0; slot < 4; ++slot)
        assert(cs_execution_session_set_input(&session.execution, slot, cs_f32((float)slot + 1.0f)));
    CsPortValue output = {.slot = outputs[0]};
    assert(cs_execution_session_step(&session.execution, 0, 0.0f, true, NULL, 0, &output, 1));
    assert(output.value.type == CS_VALUE_F32 && output.value.as.scalar.f32 == 10.0f);
    return 0;
}
''', encoding="utf-8")
            executable = work / "check"
            runtime = ROOT / "c_runtime"
            subprocess.run([
                "cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                "-I", runtime, source, *sorted(runtime.glob("*.c")), "-lm", "-o", executable,
            ], check=True, capture_output=True, text=True)
            subprocess.run([executable, schema], check=True)

    def test_generated_c_expression_uses_shared_inputs(self):
        model = Pipeline("FourInput", inputs=("a", "b", "c", "d"), outputs=("result",))
        expression = Expression("sum", "a + b + c + d")
        model.add(expression, inputs={name: f"in.{name}" for name in expression.input_ports})
        model.expose("result", "sum.out")
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            _, generated = model.start().export_c(work, "four_input")
            source = work / "check.c"
            source.write_text(r'''
#include <assert.h>
#include "four_input_pipeline.h"

int main(void) {
    assert(four_input_init());
    assert(four_input_write_input(FOUR_INPUT_IN_A, cs_f32(1.0f)));
    assert(four_input_write_input(FOUR_INPUT_IN_B, cs_f32(2.0f)));
    assert(four_input_write_input(FOUR_INPUT_IN_C, cs_f32(3.0f)));
    assert(four_input_write_input(FOUR_INPUT_IN_D, cs_f32(4.0f)));
    CsPortValue output = {.slot = FOUR_INPUT_OUT_RESULT};
    assert(four_input_step_io(0u, 0.0f, true, NULL, 0u, &output, 1u));
    assert(output.value.type == CS_VALUE_F32 && output.value.as.scalar.f32 == 10.0f);
    return 0;
}
''', encoding="utf-8")
            executable = work / "check"
            runtime = ROOT / "c_runtime"
            subprocess.run([
                "cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                "-I", work, "-I", runtime, source, generated,
                *sorted(runtime.glob("*.c")), "-lm", "-o", executable,
            ], check=True, capture_output=True, text=True)
            subprocess.run([executable], check=True)

    def test_host_ir_lowering_matches_c_execution(self):
        program = compile_expression("(gain * sin(phase) + offset) if enabled > 0.0 else 0.0")
        input_values = {"gain": 2.0, "phase": 1.57079632679, "offset": 1.0, "enabled": 1.0}
        instructions = []
        for item in program.to_c_instructions():
            opcode = item["opcode"]
            argument = item["argument"]
            constant = item["constant"]
            literal = f"{constant!r}f"
            instructions.append(f"{{{opcode}, 0, {argument}u, {literal}}}")
        source = f'''
#include <assert.h>
#include "cs_expression.h"

int main(void) {{
    const CsExpressionInstruction instructions[] = {{
        {', '.join(instructions)}
    }};
    const CsExpressionProgram program = {{instructions, {len(instructions)}u, {program.max_stack}u}};
    const float inputs[] = {{{', '.join(f'{input_values[name]!r}f' for name in program.inputs)}}};
    CsValue result;
    assert(cs_expression_eval(&program, inputs, 4u, &result));
    assert(result.type == CS_VALUE_F32 && result.as.scalar.f32 == 3.0f);
    return 0;
}}
'''
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            test_c = folder / "lowered_expression_test.c"
            executable = folder / "lowered_expression_test"
            test_c.write_text(source, encoding="utf-8")
            subprocess.run([
                "cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                "-I", str(ROOT / "c_runtime"), str(test_c),
                str(ROOT / "c_runtime/cs_expression.c"),
                str(ROOT / "c_runtime/cs_value.c"), "-lm", "-o", str(executable),
            ], check=True, capture_output=True, text=True)
            subprocess.run([str(executable)], check=True)

    def test_bounded_c_expression_execution(self):
        source = r'''
#include <assert.h>
#include "cs_expression.h"

int main(void) {
    const CsExpressionInstruction arithmetic[] = {
        {CS_EXPR_PUSH_F32, 0, 0, 2.0f},
        {CS_EXPR_LOAD_F32, 0, 0, 0.0f},
        {CS_EXPR_MUL, 0, 0, 0.0f},
        {CS_EXPR_END, 0, 0, 0.0f},
    };
    const CsExpressionProgram arithmetic_program = {arithmetic, 4u, 2u};
    const float input[] = {3.0f};
    CsValue result;
    assert(cs_expression_eval(&arithmetic_program, input, 1u, &result));
    assert(result.type == CS_VALUE_F32 && result.as.scalar.f32 == 6.0f);

    const CsValueType expression_inputs[] = {CS_VALUE_F32};
    const CsNodeType expression_type = {
        .sample_type = CS_VALUE_F32, .input_count = 1u,
        .step = cs_expression_node_step, .input_types = expression_inputs,
        .output_type = CS_VALUE_F32,
    };
    CsExpressionNode expression_node = {
        .node = {.type = &expression_type}, .program = &arithmetic_program,
    };
    const CsValue node_input[] = {cs_f32(3.0f)};
    result = expression_type.step((CsNode *)&expression_node, node_input, 0.01f);
    assert(result.type == CS_VALUE_F32 && result.as.scalar.f32 == 6.0f);

    const CsExpressionInstruction four_inputs[] = {
        {CS_EXPR_LOAD_F32, 0, 0, 0.0f},
        {CS_EXPR_LOAD_F32, 0, 1, 0.0f},
        {CS_EXPR_ADD, 0, 0, 0.0f},
        {CS_EXPR_LOAD_F32, 0, 2, 0.0f},
        {CS_EXPR_ADD, 0, 0, 0.0f},
        {CS_EXPR_LOAD_F32, 0, 3, 0.0f},
        {CS_EXPR_ADD, 0, 0, 0.0f},
        {CS_EXPR_END, 0, 0, 0.0f},
    };
    const CsExpressionProgram four_input_program = {four_inputs, 8u, 2u};
    const CsValueType four_input_types[] = {CS_VALUE_F32, CS_VALUE_F32, CS_VALUE_F32, CS_VALUE_F32};
    const CsNodeType four_input_type = {
        .sample_type = CS_VALUE_F32, .input_count = 4u,
        .step = cs_expression_node_step, .input_types = four_input_types,
        .output_type = CS_VALUE_F32,
    };
    CsExpressionNode four_input_node = {
        .node = {.type = &four_input_type}, .program = &four_input_program,
    };
    const CsValue four_input_values[] = {cs_f32(1.0f), cs_f32(2.0f), cs_f32(3.0f), cs_f32(4.0f)};
    result = four_input_type.step((CsNode *)&four_input_node, four_input_values, 0.01f);
    assert(result.type == CS_VALUE_F32 && result.as.scalar.f32 == 10.0f);

    const CsExpressionInstruction function_call[] = {
        {CS_EXPR_PUSH_F32, 0, 0, 9.0f},
        {CS_EXPR_CALL, 0, CS_EXPR_CALL_ARGUMENT(CS_EXPR_FN_SQRT, 1u), 0.0f},
        {CS_EXPR_END, 0, 0, 0.0f},
    };
    const CsExpressionProgram function_program = {function_call, 3u, 1u};
    assert(cs_expression_eval(&function_program, NULL, 0u, &result));
    assert(result.type == CS_VALUE_F32 && result.as.scalar.f32 == 3.0f);

    const CsExpressionInstruction power_mod[] = {
        {CS_EXPR_PUSH_F32, 0, 0, 3.0f},
        {CS_EXPR_LOAD_F32, 0, 0, 0.0f},
        {CS_EXPR_POW, 0, 0, 0.0f},
        {CS_EXPR_PUSH_F32, 0, 0, 2.0f},
        {CS_EXPR_MOD, 0, 0, 0.0f},
        {CS_EXPR_END, 0, 0, 0.0f},
    };
    const CsExpressionProgram power_mod_program = {power_mod, 6u, 2u};
    const float exponent[] = {2.0f};
    assert(cs_expression_eval(&power_mod_program, exponent, 1u, &result));
    assert(result.type == CS_VALUE_F32 && result.as.scalar.f32 == 1.0f);

    const CsExpressionInstruction conditional[] = {
        {CS_EXPR_LOAD_F32, 0, 0, 0.0f},
        {CS_EXPR_PUSH_F32, 0, 0, 0.0f},
        {CS_EXPR_CMP_GT, 0, 0, 0.0f},
        {CS_EXPR_JUMP_IF_FALSE, 0, 6u, 0.0f},
        {CS_EXPR_PUSH_F32, 0, 0, 4.0f},
        {CS_EXPR_JUMP, 0, 7u, 0.0f},
        {CS_EXPR_PUSH_F32, 0, 0, -4.0f},
        {CS_EXPR_END, 0, 0, 0.0f},
    };
    const CsExpressionProgram conditional_program = {conditional, 8u, 2u};
    assert(cs_expression_eval(&conditional_program, input, 1u, &result));
    assert(result.as.scalar.f32 == 4.0f);
    const float negative[] = {-3.0f};
    assert(cs_expression_eval(&conditional_program, negative, 1u, &result));
    assert(result.as.scalar.f32 == -4.0f);

    const CsExpressionInstruction invalid[] = {{CS_EXPR_JUMP, 0, 0u, 0.0f}};
    const CsExpressionProgram invalid_program = {invalid, 1u, 1u};
    assert(!cs_expression_eval(&invalid_program, NULL, 0u, &result));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            test_c = folder / "expression_test.c"
            executable = folder / "expression_test"
            test_c.write_text(source, encoding="utf-8")
            compiled = subprocess.run([
                "cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                "-I", str(ROOT / "c_runtime"), str(test_c),
                str(ROOT / "c_runtime/cs_expression.c"),
                str(ROOT / "c_runtime/cs_value.c"), "-lm", "-o", str(executable),
            ], capture_output=True, text=True)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    unittest.main()
