"""Generate C operator IDs, sizes, and validation rules from the type catalog."""

from __future__ import annotations

import argparse
from pathlib import Path

from ..model.operator_types import OPERATOR_TYPES


def render() -> tuple[str, str]:
    operators = sorted(OPERATOR_TYPES.values(), key=lambda item: item.id)
    header = ["/* Generated from model/operator_types.json. Do not edit. */",
              "#ifndef CS_OPERATOR_CATALOG_H", "#define CS_OPERATOR_CATALOG_H", "",
              "typedef enum {"]
    for op in operators:
        header.append(f"    {op.c_enum} = {op.id},")
    header.extend((f"    CS_OP_COUNT = {len(operators)}", "} CsOpId;", "",
                   f"#define CS_MAX_CONFIG_COUNT {max(len(op.parameters) for op in operators)}u", ""))
    for op in operators:
        base = op.c_enum.replace("CS_OP_", "CS_")
        for label, fields in (("IN", op.inputs), ("OUT", op.outputs),
                              ("CFG", op.parameters), ("STATE", op.state)):
            for index, field in enumerate(fields):
                header.append(f"#define {base}_{label}_{field.name.upper()} {index}u")
    header.extend(("", "#endif", ""))

    body = ["/* Generated from model/operator_types.json. Do not edit. */"]
    rule_refs: dict[str, tuple[str, int]] = {}
    for op in operators:
        rules = []
        parameter_index = {field.name: index for index, field in enumerate(op.parameters)}
        for index, field in enumerate(op.parameters):
            for attr, kind in (("ge", "CS_RULE_GE"), ("gt", "CS_RULE_GT"),
                               ("le", "CS_RULE_LE"), ("lt", "CS_RULE_LT")):
                bound = getattr(field, attr)
                if bound is not None:
                    rules.append(f"{{{index}u, {kind}, 0u, {float(bound).hex()}f}}")
        for left, relation, right in op.relations:
            if relation != "le":
                raise ValueError(f"Unsupported C relation in {op.name}: {relation}")
            rules.append(f"{{{parameter_index[left]}u, CS_RULE_LE_FIELD, "
                         f"{parameter_index[right]}u, 0.0f}}")
        if rules:
            symbol = f"cs_rules_{op.id}"
            body.append(f"static const CsOpRule {symbol}[] = {{" + ", ".join(rules) + "};")
            rule_refs[op.name] = (symbol, len(rules))
    body.append("const CsOpSpec cs_ops[CS_OP_COUNT] = {")
    for op in operators:
        rules, count = rule_refs.get(op.name, ("0", 0))
        body.append(f"    [{op.c_enum}] = {{{len(op.inputs)}u, {len(op.outputs)}u, "
                    f"{len(op.parameters)}u, {len(op.state)}u, {op.c_step or '0'}, "
                    f"{rules}, {count}u, {'CS_OP_FLAG_DELAY' if op.execution == 'delay' else '0u'}}},")
    body.extend(("};", ""))
    return "\n".join(header), "\n".join(body)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[3]
    outputs = (root / "c_runtime/cs_operator_catalog.h", root / "c_runtime/cs_operator_catalog.inc")
    for path, expected in zip(outputs, render()):
        if args.check:
            if not path.is_file() or path.read_text() != expected:
                raise SystemExit(f"Generated operator catalog is stale: {path}")
        else:
            path.write_text(expected)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
