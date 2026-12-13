import unittest

from control_model import (
    Adder, ExecutionSession, Gain, Integrator, Multiplexer, Node, Pipeline,
    TableExecutor, UnitDelay, build_pipeline_signal_graph, build_tick_dag,
    compile_pipeline, slice_unit,
)


def controller() -> Pipeline:
    pipeline = Pipeline("controller", inputs=("error",), outputs=("command",))
    pipeline.add(Gain("p", k=1.5), inputs={"in": "in.error"})
    pipeline.add(Integrator("i", gain=0.5), inputs={"in": "in.error"})
    pipeline.add(Adder("sum"), inputs={"in1": "p.out", "in2": "i.out"})
    pipeline.expose("command", "sum.out")
    return pipeline


class OopExecutionTests(unittest.TestCase):
    def test_tick_dag_keeps_delay_cdc_and_unit_placement_explicit(self):
        root = Pipeline("root", {"x": "f32", "select": "bool"}, ("y",))
        root.domains = {"fast": {}, "slow": {}}
        consumer = Pipeline("consumer", {"sample": "f32", "select": "bool"}, ("y",))
        consumer.domain, consumer.unit = "slow", "mcu"
        consumer.add(Multiplexer("mux"), inputs={
            "in1": "in.sample", "in2": "delay.out", "select": "in.select",
        })
        consumer.add(UnitDelay("delay", initial=1.0), inputs={"in": "mux.out"})
        consumer.expose("y", "mux.out")
        root.add(consumer)
        root.add(producer := Gain("producer"), inputs={"in": "in.x"})
        producer.domain, producer.unit = "fast", "host"
        root.connect("producer.out", "consumer.sample", cdc={"type": "zoh"})
        root.connect("in.select", "consumer.select")
        root.expose("y", "consumer.y")

        graph = build_pipeline_signal_graph(root)
        dag = build_tick_dag(graph)
        table = compile_pipeline(dag)
        self.assertIs(table.dag, dag)
        self.assertEqual(table.domain_steps["fast"].rows, (1,))
        self.assertEqual(table.domain_steps["slow"].rows, (0, 2))
        self.assertEqual([(call.path, call.domain, call.unit) for call in dag.calls], [
            ("root.consumer.mux", "slow", "mcu"),
            ("root.producer", "fast", "host"),
            ("root.consumer.delay", "slow", "mcu"),
        ])
        route, = graph.routes
        mux = dag.dependencies["root.consumer.mux"]
        self.assertEqual(mux.model_inputs, ("in.select",))
        self.assertEqual(mux.cdc_reads, (route.destination,))
        self.assertEqual(mux.previous_outputs, ("root.consumer.delay.out",))
        self.assertEqual(mux.same_tick_outputs, ())
        self.assertEqual(dag.dependencies["root.consumer.delay"].same_tick_outputs,
                         ("root.consumer.mux.out",))
        incoming, = slice_unit(root, "mcu").boundary_cdc
        outgoing, = slice_unit(root, "host").boundary_cdc
        self.assertEqual((incoming.direction, outgoing.direction), ("input", "output"))
        self.assertEqual((incoming.source, incoming.destination),
                         (outgoing.source, outgoing.destination))

        session = ExecutionSession(root)
        executor = TableExecutor(session)
        executor.step({"x": 4.0}, domain="fast")
        self.assertEqual(executor.step({"select": False}, domain="slow")["y"], 4.0)
        executor.step({"x": 8.0}, domain="fast")
        checkpoint = session.snapshot()
        self.assertEqual(executor.step({"select": True}, domain="slow")["y"], 4.0)
        session.rewind(1)
        self.assertEqual(session.snapshot(), checkpoint)
        self.assertEqual(executor.step({"select": False}, domain="slow")["y"], 8.0)

    def test_tick_dag_rejects_direct_cycle_after_port_resolution(self):
        root = Pipeline("root", (), ())
        root.add(Gain("a"), inputs={"in": "b.out"})
        root.add(Gain("b"), inputs={"in": "a.out"})

        graph = build_pipeline_signal_graph(root)
        self.assertIsNone(graph.resolution_error)
        with self.assertRaisesRegex(ValueError, "Cyclic direct links among root.a, root.b"):
            build_tick_dag(graph)

    def test_table_uses_model_nodes_and_retains_named_diagnostics_on_rewind(self):
        pipeline = controller()
        session = ExecutionSession(pipeline)
        table = TableExecutor(session)
        received = []
        session.subscribe(received.append)

        self.assertAlmostEqual(table.step({"error": 2.0}, 0.1)["command"], 3.1, places=6)
        checkpoint = session.snapshot()
        self.assertAlmostEqual(table.step({"error": 2.0}, 0.1)["command"], 3.2, places=6)
        self.assertIs(table.instructions[1].node, pipeline.children["i"])
        self.assertEqual(table.signal_names[table.instructions[1].outputs[0]], "controller.i.out")
        self.assertAlmostEqual(pipeline.children["i"].value, 0.2)
        self.assertEqual(sum(event["kind"] == "node_step" for event in received), 6)
        self.assertEqual(received[1]["node"], "controller.i")
        self.assertEqual(received[1]["input_signals"], ("in.error",))
        self.assertEqual(received[1]["output_signals"], ("controller.i.out",))

        session.rewind(1)
        self.assertEqual(session.tick, 1)
        self.assertEqual(session.snapshot(), checkpoint)
        self.assertAlmostEqual(pipeline.children["i"].value, 0.1)
        session.restore(checkpoint)
        self.assertEqual(session.tick, 1)
        self.assertAlmostEqual(pipeline.children["i"].value, 0.1)

    def test_failure_rolls_back_all_nodes_and_reports_attempt(self):
        pipeline = controller()
        session = ExecutionSession(pipeline)
        table = TableExecutor(session)
        table.step({"error": 2.0}, 0.1)
        before = session.snapshot()
        with self.assertRaisesRegex(ValueError, "finite f32"):
            table.step({"error": 2e38}, 1.0)
        self.assertEqual(session.snapshot(), before)
        event = session.events[-1]
        self.assertEqual(event["kind"], "tick_failed")
        self.assertEqual(event["attempts"][-1]["node"], "controller.sum")
        self.assertEqual(event["attempts"][-1]["input_signals"], ("controller.p.out", "controller.i.out"))
        self.assertEqual(event["attempts"][-1]["output_signals"], ("controller.sum.out",))
        self.assertGreater(event["attempts"][-1]["outputs"], 3.4e38)

    def test_failed_node_with_unreadable_state_still_rolls_back(self):
        class BrokenNode(Node):
            def __init__(self):
                super().__init__("broken")
                self.failed = False

            def step(self, *, dt):
                self.failed = True
                raise RuntimeError("step failed")

            def snapshot(self):
                if self.failed:
                    raise RuntimeError("state unavailable")
                return self.failed

            def restore(self, checkpoint):
                self.failed = checkpoint

        model = Pipeline("model", inputs=(), outputs=())
        model.add(BrokenNode())
        session = ExecutionSession(model)
        table = TableExecutor(session)
        checkpoint = session.snapshot()

        with self.assertRaisesRegex(RuntimeError, "step failed"):
            table.step({}, 0.1)
        self.assertEqual(session.snapshot(), checkpoint)
        attempt, = session.events[-1]["attempts"]
        self.assertEqual(attempt["node"], "model.broken")
        self.assertIsNone(attempt["state_attempted"])

    def test_nested_pipeline_keeps_child_state_and_path(self):
        inner = Pipeline("inner", inputs=("x",), outputs=("y",))
        inner.add(Integrator("i", gain=2.0), inputs={"in": "in.x"})
        inner.expose("y", "i.out")
        root = Pipeline("root", inputs=("x",), outputs=("y",))
        root.add(inner, inputs={"x": "in.x"})
        root.expose("y", "inner.y")
        session = ExecutionSession(root)
        table = TableExecutor(session)
        self.assertAlmostEqual(table.step({"x": 1.0}, 0.5)["y"], 1.0)
        self.assertAlmostEqual(table.step({"x": 1.0}, 0.5)["y"], 2.0)
        self.assertAlmostEqual(inner.children["i"].value, 2.0)
        self.assertEqual(session.events[-2]["node"], "root.inner.i")
        snapshot = session.snapshot()
        self.assertEqual(snapshot["node_paths"], ["root", "root.inner", "root.inner.i"])
        self.assertEqual(snapshot["nodes"]["inner"]["i"], 2.0)
        self.assertEqual(snapshot["signals"]["root.inner.i.out"], 2.0)


if __name__ == "__main__":
    unittest.main()
