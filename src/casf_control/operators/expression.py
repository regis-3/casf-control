"""Safe, scalar expression nodes for model formulas."""

from __future__ import annotations

import ast
from math import (acos, acosh, asin, asinh, atan, atan2, atanh, ceil, cos, cosh,
                  e, exp, floor, fmod, isfinite, log, log10, pi, sin, sinh, sqrt,
                  tan, tanh)
from operator import add, eq, ge, gt, le, lt, mul, ne, neg, pos, sub, truediv
from typing import Any

from ..runtime.nodes import Node
from ..numeric import as_f32, f32


_BINARY = {ast.Add: add, ast.Sub: sub, ast.Mult: mul, ast.Div: truediv,
           ast.Pow: pow, ast.Mod: fmod}
_UNARY = {ast.UAdd: pos, ast.USub: neg, ast.Not: lambda value: not value}
_COMPARE = {ast.Eq: eq, ast.NotEq: ne, ast.Lt: lt, ast.LtE: le, ast.Gt: gt, ast.GtE: ge}
_FUNCTIONS = {
    "abs": (abs, 1, 1), "min": (min, 2, None), "max": (max, 2, None),
    "sqrt": (sqrt, 1, 1), "exp": (exp, 1, 1), "log": (log, 1, 2),
    "log10": (log10, 1, 1), "sin": (sin, 1, 1), "cos": (cos, 1, 1),
    "tan": (tan, 1, 1), "asin": (asin, 1, 1), "acos": (acos, 1, 1),
    "atan": (atan, 1, 1), "atan2": (atan2, 2, 2), "sinh": (sinh, 1, 1),
    "cosh": (cosh, 1, 1), "tanh": (tanh, 1, 1), "asinh": (asinh, 1, 1),
    "acosh": (acosh, 1, 1), "atanh": (atanh, 1, 1), "floor": (floor, 1, 1),
    "ceil": (ceil, 1, 1), "fmod": (fmod, 2, 2),
}
_CONSTANTS = {"pi": pi, "e": e}


class _Variables(ast.NodeVisitor):
    def __init__(self) -> None:
        self.names: list[str] = []

    def visit_Name(self, node: ast.Name) -> None:
        if node.id not in _CONSTANTS and node.id not in _FUNCTIONS and node.id not in self.names:
            self.names.append(node.id)

    def visit_Call(self, node: ast.Call) -> None:
        for argument in node.args:
            self.visit(argument)


def _validate(node: ast.AST) -> None:
    if isinstance(node, ast.Expression):
        _validate(node.body)
    elif isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError("Expression literals must be real numbers")
        if not isfinite(float(node.value)):
            raise ValueError("Expression literals must be finite")
    elif isinstance(node, ast.Name):
        if node.id not in _CONSTANTS and node.id not in _FUNCTIONS and not node.id.isidentifier():
            raise ValueError(f"Invalid expression name {node.id!r}")
    elif isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        _validate(node.left)
        _validate(node.right)
    elif isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        _validate(node.operand)
    elif isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
        for value in node.values:
            _validate(value)
    elif isinstance(node, ast.Compare) and all(type(op) in _COMPARE for op in node.ops):
        _validate(node.left)
        for comparator in node.comparators:
            _validate(comparator)
    elif isinstance(node, ast.IfExp):
        _validate(node.test)
        _validate(node.body)
        _validate(node.orelse)
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        spec = _FUNCTIONS.get(node.func.id)
        if spec is None or node.keywords:
            raise ValueError(f"Expression function {node.func.id!r} is not allowed")
        _, minimum, maximum = spec
        if len(node.args) < minimum or maximum is not None and len(node.args) > maximum:
            raise ValueError(f"Wrong number of arguments to {node.func.id}")
        for argument in node.args:
            _validate(argument)
    else:
        raise ValueError(f"Unsupported expression syntax: {type(node).__name__}")


def _evaluate(node: ast.AST, inputs: dict[str, float]) -> Any:
    if isinstance(node, ast.Expression):
        return _evaluate(node.body, inputs)
    if isinstance(node, ast.Constant):
        return f32(float(node.value))
    if isinstance(node, ast.Name):
        if node.id in _CONSTANTS:
            return f32(_CONSTANTS[node.id])
        return inputs[node.id]
    if isinstance(node, ast.BinOp):
        result = _BINARY[type(node.op)](_evaluate(node.left, inputs), _evaluate(node.right, inputs))
        return f32(result)
    if isinstance(node, ast.UnaryOp):
        result = _UNARY[type(node.op)](_evaluate(node.operand, inputs))
        return f32(result) if not isinstance(result, bool) else result
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            for value in node.values:
                result = _evaluate(value, inputs)
                if not result:
                    return False
            return True
        for value in node.values:
            result = _evaluate(value, inputs)
            if result:
                return True
        return False
    if isinstance(node, ast.Compare):
        left = _evaluate(node.left, inputs)
        for operation, comparator in zip(node.ops, node.comparators):
            right = _evaluate(comparator, inputs)
            if not _COMPARE[type(operation)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        branch = node.body if _evaluate(node.test, inputs) else node.orelse
        return _evaluate(branch, inputs)
    if isinstance(node, ast.Call):
        function = _FUNCTIONS[node.func.id][0]
        args = [_evaluate(argument, inputs) for argument in node.args]
        return f32(function(*args))
    raise ValueError(f"Unsupported expression syntax: {type(node).__name__}")


class Expression(Node):
    """Evaluate a validated scalar formula whose names become input ports."""

    type_name = "Expression"
    output_ports = ("out",)
    parameter_names = ("expression",)

    def __init__(self, id: str, expression: str) -> None:
        if not isinstance(expression, str) or not expression.strip():
            raise ValueError("Expression must be a nonempty string")
        try:
            tree = ast.parse(expression, mode="eval")
        except SyntaxError as exc:
            raise ValueError("Invalid mathematical expression") from exc
        _validate(tree)
        variables = _Variables()
        variables.visit(tree)
        self.expression = expression
        self._tree = tree
        self.input_ports = tuple(variables.names)
        self.output_ports = ("out",)
        self.input_types = dict.fromkeys(self.input_ports, "f32")
        self.output_types = {"out": "f32"}
        super().__init__(id)

    def step(self, *values: float, dt: float) -> float:  # type: ignore[override]
        inputs = {port: as_f32(value, f"{self.id}.{port}")
                  for port, value in zip(self.input_ports, values)}
        try:
            result = _evaluate(self._tree, inputs)
        except (OverflowError, ValueError, ZeroDivisionError) as exc:
            raise ValueError(f"Expression failed: {self.expression}") from exc
        return as_f32(result, f"{self.id}.out")
