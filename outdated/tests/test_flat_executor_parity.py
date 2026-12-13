import json
import tempfile
import unittest
from pathlib import Path

from control_model.compiler.schema import SchemaCompiler
from control_model.execution import DirectRunner, TableRunner
from control_model.execution.plan import ResolvedLeaf, ResolvedWire, SlicedModel
from control_model.model.schema import Domain
from test_generated_pipeline_c import compile_generated


def reference_model() -> SlicedModel:
    return SlicedModel(
        "FlatParity",
        {"fast": Domain("fast", dt=0.01), "slow": Domain("slow", dt=0.02)},
        [
            ResolvedLeaf("receiver", "Gain", "slow", {"k": 0.5}, {}, {}),
            ResolvedLeaf("delay", "UnitDelay", "slow", {}, {"prev": 3.0}, {}),
            ResolvedLeaf("source", "Gain", "fast", {"k": 2.0}, {}, {}),
        ],
        [
            ResolvedWire("source.out.out", "delay.in.in", {"type": "zoh", "init": -1.0}),
            ResolvedWire("delay.out.out", "receiver.in.in", None),
        ],
        ["source.in.in"], ["receiver.out.out"],
    )


SCHEMA = {
    "id": "FlatParity",
    "domains": {"fast": {"dt": 0.01}, "slow": {"dt": 0.02}},
    "in": {"x": "f32"}, "out": {"y": "f32"},
    "nodes": [
        {"id": "receiver", "type": "Gain", "domain": "slow", "params": {"k": 0.5}},
        {"id": "delay", "type": "UnitDelay", "domain": "slow", "state_init": {"prev": 3.0}},
        {"id": "source", "type": "Gain", "domain": "fast", "params": {"k": 2.0}},
    ],
    "links": [
        {"from": "in.x", "to": "source.in"},
        {"from": "source.out", "to": "delay.in", "cdc": {"type": "zoh", "init": -1.0}},
        {"from": "delay.out", "to": "receiver.in"},
        {"from": "receiver.out", "to": "out.y"},
    ],
}


class FlatExecutorParityTests(unittest.TestCase):
    def test_direct_table_pipeline_and_c_follow_same_domain_sequence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "model.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
            direct = DirectRunner(reference_model())
            table = TableRunner(reference_model())
            pipeline = SchemaCompiler(directory).compile("FlatParity")
            c_step, _, c_pool, _ = compile_generated(pipeline, directory, "flat_parity")
            domains = pipeline.cdc_static_layout()["domains"]
            source_slot = pipeline.indices["fast"].in_ports["x"]
            output_slot = pipeline.resolve_slot("out.y")

            sequence = [("slow", None), ("fast", 1.0), ("slow", None),
                        ("fast", 2.0), ("fast", 3.0), ("slow", None),
                        ("slow", None), ("fast", -2.0), ("slow", None)]
            outputs = []
            for domain, value in sequence:
                if domain == "fast":
                    direct.step_domain(domain, inputs={"source.in.in": value})
                    table.step_domain(domain, inputs={"source.in.in": value})
                    pipeline.step(index=domain, inputs={"x": value})
                    c_pool[source_slot] = value
                else:
                    reference = direct.step_domain(domain)["receiver.out.out"]
                    tabular = table.step_domain(domain)["receiver.out.out"]
                    compiled = pipeline.step(index=domain)["y"]
                    outputs.append(reference)
                    self.assertEqual(reference, tabular)
                    self.assertEqual(reference, compiled)
                self.assertTrue(c_step(domains[domain], 0.0, False))
                if domain == "slow":
                    self.assertEqual(outputs[-1], c_pool[output_slot])
            self.assertEqual(outputs, [1.5, -0.5, 1.0, 3.0, 3.0])


if __name__ == "__main__":
    unittest.main()
