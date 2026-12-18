import json
import unittest

from casf_control.operators.expression_ir import (
    MAX_EXPRESSION_INSTRUCTIONS,
    compile_expression,
)


class ExpressionIrTests(unittest.TestCase):
    def test_compiles_and_evaluates_bounded_math(self):
        program = compile_expression("gain * sin(phase) + offset")

        self.assertEqual(program.inputs, ("gain", "phase", "offset"))
        self.assertLessEqual(len(program.instructions), MAX_EXPRESSION_INSTRUCTIONS)
        self.assertEqual(program.evaluate({"gain": 2.0, "phase": 1.57079632679, "offset": 1.0}), 3.0)
        encoded = json.dumps([{"op": item.op, "arg": item.arg} for item in program.instructions])
        self.assertIn('"MUL"', encoded)
        self.assertIn('"CALL"', encoded)
        c_instructions = program.to_c_instructions()
        self.assertEqual(c_instructions[0]["opcode"], "CS_EXPR_LOAD_F32")
        self.assertEqual(c_instructions[-1]["opcode"], "CS_EXPR_END")
        self.assertEqual(c_instructions[-2]["opcode"], "CS_EXPR_ADD")

    def test_compiles_conditional_result(self):
        program = compile_expression("limit if error > 0.0 else -limit")
        restored = type(program).from_dict(program.to_dict())

        self.assertEqual(restored.evaluate({"error": 2.0, "limit": 4.0}), 4.0)
        self.assertEqual(restored.evaluate({"error": -2.0, "limit": 4.0}), -4.0)

    def test_rejects_chained_comparisons_until_control_flow_is_explicit(self):
        with self.assertRaisesRegex(ValueError, "chained comparisons"):
            compile_expression("0.0 < value < 1.0")

    def test_rejects_expression_larger_than_instruction_budget(self):
        expression = " + ".join(["x"] * (MAX_EXPRESSION_INSTRUCTIONS + 1))
        with self.assertRaisesRegex(ValueError, "instructions"):
            compile_expression(expression)


if __name__ == "__main__":
    unittest.main()
