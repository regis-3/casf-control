"""Bounded host-side IR for validated scalar expressions.

The IR is intentionally small.  It is a preparation step for generated C and
for a future bounded target interpreter; it does not execute arbitrary code.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from operator import add, eq, ge, gt, le, lt, mul, ne, sub, truediv
from typing import Any

from ..numeric import as_f32, f32
from .expression import (_CONSTANTS, _FUNCTIONS, _Variables, _validate)


MAX_EXPRESSION_INSTRUCTIONS = 128
MAX_EXPRESSION_STACK = 32

_BINARY_NAMES = {
    ast.Add: "ADD", ast.Sub: "SUB", ast.Mult: "MUL", ast.Div: "DIV",
    ast.Pow: "POW", ast.Mod: "MOD",
}
_BINARY_OPS = {
    "ADD": add, "SUB": sub, "MUL": mul, "DIV": truediv,
    "POW": pow, "MOD": lambda left, right: left % right,
}
_COMPARE_NAMES = {
    ast.Eq: "EQ", ast.NotEq: "NE", ast.Lt: "LT", ast.LtE: "LE",
    ast.Gt: "GT", ast.GtE: "GE",
}
_COMPARE_OPS = {
    "EQ": eq, "NE": ne, "LT": lt, "LE": le, "GT": gt, "GE": ge,
}
_C_FUNCTIONS = {
    "abs": 0, "min": 1, "max": 2, "sqrt": 3, "exp": 4, "log": 5,
    "log10": 6, "sin": 7, "cos": 8, "tan": 9, "asin": 10, "acos": 11,
    "atan": 12, "atan2": 13, "sinh": 14, "cosh": 15, "tanh": 16,
    "asinh": 17, "acosh": 18, "atanh": 19, "floor": 20, "ceil": 21,
    "fmod": 22,
}


@dataclass(frozen=True)
class ExpressionInstruction:
    op: str
    arg: Any = None


@dataclass(frozen=True)
class ExpressionProgram:
    inputs: tuple[str, ...]
    instructions: tuple[ExpressionInstruction, ...]
    max_stack: int

    def to_dict(self) -> dict[str, Any]:
        instructions = []
        for instruction in self.instructions:
            argument = instruction.arg
            if instruction.op == "CALL":
                argument = list(argument)
            instructions.append({"op": instruction.op, "arg": argument})
        return {"inputs": list(self.inputs), "instructions": instructions,
                "max_stack": self.max_stack}

    def to_c_instructions(self) -> list[dict[str, Any]]:
        """Lower this program to the portable C instruction initializer shape."""
        binary = {"ADD": "CS_EXPR_ADD", "SUB": "CS_EXPR_SUB", "MUL": "CS_EXPR_MUL",
                  "DIV": "CS_EXPR_DIV", "POW": "CS_EXPR_POW", "MOD": "CS_EXPR_MOD"}
        compare = {"EQ": "CS_EXPR_CMP_EQ", "NE": "CS_EXPR_CMP_NE", "LT": "CS_EXPR_CMP_LT",
                   "LE": "CS_EXPR_CMP_LE", "GT": "CS_EXPR_CMP_GT", "GE": "CS_EXPR_CMP_GE"}
        unary = {"NEG": "CS_EXPR_NEG", "POS": "CS_EXPR_POS", "NOT": "CS_EXPR_NOT"}
        result: list[dict[str, Any]] = []
        for instruction in self.instructions:
            op, argument = instruction.op, instruction.arg
            if op == "CONST":
                result.append({"opcode": "CS_EXPR_PUSH_F32", "argument": 0, "constant": argument})
            elif op == "LOAD":
                result.append({"opcode": "CS_EXPR_LOAD_F32", "argument": self.inputs.index(argument), "constant": 0.0})
            elif op in binary:
                result.append({"opcode": binary[op], "argument": 0, "constant": 0.0})
            elif op in unary:
                result.append({"opcode": unary[op], "argument": 0, "constant": 0.0})
            elif op == "COMPARE":
                result.append({"opcode": compare[argument], "argument": 0, "constant": 0.0})
            elif op == "BOOL_AND":
                result.append({"opcode": "CS_EXPR_BOOL_AND", "argument": 0, "constant": 0.0})
            elif op == "BOOL_OR":
                result.append({"opcode": "CS_EXPR_BOOL_OR", "argument": 0, "constant": 0.0})
            elif op == "JUMP_IF_FALSE":
                result.append({"opcode": "CS_EXPR_JUMP_IF_FALSE", "argument": argument, "constant": 0.0})
            elif op == "JUMP":
                result.append({"opcode": "CS_EXPR_JUMP", "argument": argument, "constant": 0.0})
            elif op == "CALL":
                name, count = argument
                if name not in _C_FUNCTIONS or not 1 <= count <= 255:
                    raise ValueError(f"Unsupported C expression function {name!r}")
                result.append({"opcode": "CS_EXPR_CALL",
                               "argument": (_C_FUNCTIONS[name] << 8) | count,
                               "constant": 0.0})
            else:
                raise ValueError(f"Unsupported C expression opcode {op!r}")
        result.append({"opcode": "CS_EXPR_END", "argument": 0, "constant": 0.0})
        return result

    @classmethod
    def from_dict(cls, document: dict[str, Any]) -> "ExpressionProgram":
        if not isinstance(document, dict):
            raise ValueError("Expression IR must be an object")
        inputs = document.get("inputs")
        raw_instructions = document.get("instructions")
        max_stack = document.get("max_stack")
        if (not isinstance(inputs, list) or not all(isinstance(item, str) for item in inputs) or
                len(set(inputs)) != len(inputs) or not isinstance(raw_instructions, list) or
                not isinstance(max_stack, int) or max_stack < 1 or max_stack > MAX_EXPRESSION_STACK or
                len(raw_instructions) > MAX_EXPRESSION_INSTRUCTIONS):
            raise ValueError("Invalid expression IR limits or inputs")
        instructions = []
        for index, raw in enumerate(raw_instructions):
            if not isinstance(raw, dict) or not isinstance(raw.get("op"), str):
                raise ValueError("Invalid expression IR instruction")
            op, argument = raw["op"], raw.get("arg")
            if op not in {"CONST", "LOAD", "DUP", "POP", "JUMP_IF_FALSE", "JUMP",
                          "CALL", "NEG", "POS", "NOT", "BOOL_AND", "BOOL_OR", "COMPARE",
                          *tuple(_BINARY_OPS)}:
                raise ValueError(f"Unknown expression opcode {op!r}")
            if op in {"LOAD"} and argument not in inputs:
                raise ValueError("Expression IR references an unknown input")
            if op in {"JUMP", "JUMP_IF_FALSE"} and (
                    not isinstance(argument, int) or not index < argument <= len(raw_instructions)):
                raise ValueError("Expression IR jump is outside the program")
            if op == "COMPARE" and argument not in _COMPARE_OPS:
                raise ValueError("Expression IR has an unknown comparison")
            if op == "CALL" and (
                    not isinstance(argument, list) or len(argument) != 2 or
                    argument[0] not in _FUNCTIONS or not isinstance(argument[1], int) or
                    argument[1] < 1):
                raise ValueError("Expression IR has an invalid function call")
            if op == "CALL":
                argument = tuple(argument)
            instructions.append(ExpressionInstruction(op, argument))
        return cls(tuple(inputs), tuple(instructions), max_stack)

    def evaluate(self, values: dict[str, float]) -> float | bool:
        stack: list[float | bool] = []
        pc = 0
        while pc < len(self.instructions):
            instruction = self.instructions[pc]
            op, arg = instruction.op, instruction.arg
            if op == "CONST":
                stack.append(arg)
            elif op == "LOAD":
                stack.append(values[arg])
            elif op == "DUP":
                stack.append(stack[-1])
            elif op == "POP":
                stack.pop()
            elif op == "JUMP_IF_FALSE":
                condition = stack.pop()
                if not condition:
                    pc = arg
                    continue
            elif op == "JUMP":
                pc = arg
                continue
            elif op == "CALL":
                name, count = arg
                args = stack[-count:]
                del stack[-count:]
                stack.append(f32(_FUNCTIONS[name][0](*args)))
            elif op == "NEG":
                stack.append(f32(-stack.pop()))
            elif op == "POS":
                stack.append(f32(+stack.pop()))
            elif op == "NOT":
                stack.append(not stack.pop())
            elif op == "BOOL_AND":
                right, left = stack.pop(), stack.pop()
                stack.append(bool(left and right))
            elif op == "BOOL_OR":
                right, left = stack.pop(), stack.pop()
                stack.append(bool(left or right))
            elif op == "COMPARE":
                right, left = stack.pop(), stack.pop()
                stack.append(_COMPARE_OPS[arg](left, right))
            elif op in _BINARY_OPS:
                right, left = stack.pop(), stack.pop()
                stack.append(f32(_BINARY_OPS[op](left, right)))
            else:
                raise ValueError(f"Unknown expression opcode {op!r}")
            pc += 1
        if len(stack) != 1:
            raise ValueError("Expression IR did not produce one result")
        result = stack[0]
        return result if isinstance(result, bool) else as_f32(result, "expression result")


class _Compiler:
    def __init__(self) -> None:
        self.instructions: list[ExpressionInstruction] = []
        self.depth = 0
        self.max_stack = 0

    def emit(self, op: str, arg: Any = None) -> int:
        if len(self.instructions) >= MAX_EXPRESSION_INSTRUCTIONS:
            raise ValueError(f"Expression exceeds {MAX_EXPRESSION_INSTRUCTIONS} instructions")
        self.instructions.append(ExpressionInstruction(op, arg))
        return len(self.instructions) - 1

    def push(self, op: str, arg: Any = None) -> None:
        self.emit(op, arg)
        self.depth += 1
        self.max_stack = max(self.max_stack, self.depth)

    def pop(self, count: int = 1) -> None:
        self.depth -= count
        if self.depth < 0:
            raise ValueError("Invalid expression stack")

    def binary(self, operation: ast.operator) -> None:
        self.pop(2)
        self.push(_BINARY_NAMES[type(operation)])

    def compile(self, node: ast.AST) -> None:
        if isinstance(node, ast.Expression):
            self.compile(node.body)
        elif isinstance(node, ast.Constant):
            self.push("CONST", f32(float(node.value)))
        elif isinstance(node, ast.Name):
            if node.id in _CONSTANTS:
                self.push("CONST", f32(_CONSTANTS[node.id]))
            else:
                self.push("LOAD", node.id)
        elif isinstance(node, ast.BinOp):
            self.compile(node.left)
            self.compile(node.right)
            self.binary(node.op)
        elif isinstance(node, ast.UnaryOp):
            self.compile(node.operand)
            self.emit({ast.UAdd: "POS", ast.USub: "NEG", ast.Not: "NOT"}[type(node.op)])
        elif isinstance(node, ast.BoolOp):
            self.compile(node.values[0])
            for value in node.values[1:]:
                self.compile(value)
                self.pop(2)
                self.push("BOOL_AND" if isinstance(node.op, ast.And) else "BOOL_OR")
        elif isinstance(node, ast.Compare):
            if len(node.ops) != 1:
                raise ValueError("Expression IR does not support chained comparisons yet")
            self.compile(node.left)
            self.compile(node.comparators[0])
            self.pop(2)
            self.push("COMPARE", _COMPARE_NAMES[type(node.ops[0])])
        elif isinstance(node, ast.IfExp):
            self.compile(node.test)
            self.pop()
            jump_false = self.emit("JUMP_IF_FALSE", None)
            baseline = self.depth
            self.compile(node.body)
            jump_end = self.emit("JUMP", None)
            body_depth = self.depth
            self.depth = baseline
            self.instructions[jump_false] = ExpressionInstruction("JUMP_IF_FALSE", len(self.instructions))
            self.compile(node.orelse)
            if self.depth != body_depth:
                raise ValueError("Expression branches have different stack shapes")
            self.instructions[jump_end] = ExpressionInstruction("JUMP", len(self.instructions))
        elif isinstance(node, ast.Call):
            for argument in node.args:
                self.compile(argument)
            self.pop(len(node.args))
            self.push("CALL", (node.func.id, len(node.args)))
        else:
            raise ValueError(f"Unsupported expression syntax: {type(node).__name__}")


def compile_expression(expression: str) -> ExpressionProgram:
    """Validate and compile one bounded scalar expression to host IR."""
    if not isinstance(expression, str) or not expression.strip():
        raise ValueError("Expression must be a nonempty string")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Invalid mathematical expression") from exc
    _validate(tree)
    variables = _Variables()
    variables.visit(tree)
    compiler = _Compiler()
    compiler.compile(tree)
    if compiler.depth != 1:
        raise ValueError("Expression must produce one result")
    if compiler.max_stack > MAX_EXPRESSION_STACK:
        raise ValueError(f"Expression exceeds stack limit {MAX_EXPRESSION_STACK}")
    return ExpressionProgram(tuple(variables.names), tuple(compiler.instructions), compiler.max_stack)
