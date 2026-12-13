import unittest
import json
import tempfile
from pathlib import Path

from control_model.execution.plan import ResolvedLeaf, ResolvedWire, SlicedModel
from control_model.compiler.schema import SchemaCompiler
from control_model.model.schema import Domain
from control_model.execution.runners import DirectRunner, TableRunner


def gain(path: str, factor: float) -> ResolvedLeaf:
    return ResolvedLeaf(path, "Gain", "fast", {"k": factor}, {}, {})


class CombinationalRunnerTests(unittest.TestCase):
    def test_chain_uses_current_tick_even_when_leaves_are_reversed(self) -> None:
        model = SlicedModel(
            "chain",
            {"fast": Domain("fast", dt=0.01)},
            [gain("b", 3.0), gain("a", 2.0)],
            [ResolvedWire("a.out.out", "b.in.in", None)],
            ["a.in.in"],
            ["b.out.out"],
        )
        for runner_type in (DirectRunner, TableRunner):
            with self.subTest(runner=runner_type.__name__):
                runner = runner_type(model)
                self.assertEqual(runner.step_domain("fast", inputs={"a.in.in": 1.0})["b.out.out"], 6.0)
                self.assertEqual(runner.step_domain("fast", inputs={"a.in.in": 2.0})["b.out.out"], 12.0)

    def test_combinational_cycle_is_rejected(self) -> None:
        model = SlicedModel(
            "cycle", {"fast": Domain("fast")},
            [gain("a", 1.0), gain("b", 1.0)],
            [ResolvedWire("a.out.out", "b.in.in", None), ResolvedWire("b.out.out", "a.in.in", None)],
            [], [],
        )
        for runner_type in (DirectRunner, TableRunner):
            with self.subTest(runner=runner_type.__name__):
                with self.assertRaisesRegex(ValueError, "Combinational loop"):
                    runner_type(model)

    def test_unit_delay_feedback_is_exactly_one_tick(self) -> None:
        model = SlicedModel(
            "feedback", {"fast": Domain("fast", dt=0.01)},
            [gain("amp", 2.0), ResolvedLeaf("delay", "UnitDelay", "fast", {}, {"prev": 1.0}, {})],
            [ResolvedWire("delay.out.out", "amp.in.in", None),
             ResolvedWire("amp.out.out", "delay.in.in", None)],
            [], ["amp.out.out"],
        )
        for runner_type in (DirectRunner, TableRunner):
            with self.subTest(runner=runner_type.__name__):
                runner = runner_type(model)
                self.assertEqual([runner.step_domain("fast")["amp.out.out"] for _ in range(3)], [2.0, 4.0, 8.0])
                runner.reset()
                self.assertEqual(runner.step_domain("fast")["amp.out.out"], 2.0)

    def test_compiled_pipeline_unit_delay_feedback(self) -> None:
        schema = {
            "id": "Feedback", "domains": {"fast": {"dt": 0.01}}, "out": {"y": "f32"},
            "nodes": [
                {"id": "amp", "type": "Gain", "domain": "fast", "params": {"k": 2.0}},
                {"id": "delay", "type": "UnitDelay", "domain": "fast", "state_init": {"prev": 1.0}},
            ],
            "links": [
                {"from": "delay.out", "to": "amp.in"},
                {"from": "amp.out", "to": "delay.in"},
                {"from": "amp.out", "to": "out.y"},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "feedback.json").write_text(json.dumps(schema), encoding="utf-8")
            pipe = SchemaCompiler(directory).compile("Feedback")
            self.assertEqual([pipe.step(index="fast")["y"] for _ in range(3)], [2.0, 4.0, 8.0])
            pipe.reset()
            self.assertEqual(pipe.step(index="fast")["y"], 2.0)

    def test_unit_delay_channel_feedback_is_exactly_one_tick(self) -> None:
        model = SlicedModel(
            "channel_feedback", {"fast": Domain("fast", dt=0.01)},
            [gain("amp", 2.0)],
            [ResolvedWire("amp.out.out", "amp.in.in", {"type": "unit_delay", "init": 1.0})],
            [], ["amp.out.out"],
        )
        for runner_type in (DirectRunner, TableRunner):
            with self.subTest(runner=runner_type.__name__):
                runner = runner_type(model)
                self.assertEqual([runner.step_domain("fast")["amp.out.out"] for _ in range(3)], [2.0, 4.0, 8.0])

    def test_integrator_keeps_its_output_behavior_with_staged_state(self) -> None:
        model = SlicedModel(
            "integrator", {"fast": Domain("fast", dt=1.0, max_dt=1.0)},
            [ResolvedLeaf("sum", "Integrator", "fast", {"gain": 1.0}, {"val": 0.0}, {})],
            [], ["sum.in.in"], ["sum.out.out"],
        )
        for runner_type in (DirectRunner, TableRunner):
            with self.subTest(runner=runner_type.__name__):
                runner = runner_type(model)
                self.assertEqual(
                    [runner.step_domain("fast", inputs={"sum.in.in": 1.0})["sum.out.out"] for _ in range(3)],
                    [1.0, 2.0, 3.0],
                )

    def test_compiled_pipeline_unit_delay_channel_feedback(self) -> None:
        schema = {
            "id": "ChannelFeedback", "domains": {"fast": {"dt": 0.01}}, "out": {"y": "f32"},
            "nodes": [{"id": "amp", "type": "Gain", "domain": "fast", "params": {"k": 2.0}}],
            "links": [
                {"from": "amp.out", "to": "amp.in", "cdc": {"type": "unit_delay", "init": 1.0}},
                {"from": "amp.out", "to": "out.y"},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "feedback.json").write_text(json.dumps(schema), encoding="utf-8")
            pipe = SchemaCompiler(directory).compile("ChannelFeedback")
            self.assertEqual([pipe.step(index="fast")["y"] for _ in range(3)], [2.0, 4.0, 8.0])


if __name__ == "__main__":
    unittest.main()
