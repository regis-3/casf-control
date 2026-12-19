import unittest

from casf_control import (
    Adder, Constant, ExecutionSession, Gain, Integrator, Multiplexer, Node, Pipeline,
    UnitDelay, build_tick_dag, compile_pipeline, expanded_graph,
    deserialize_model, resolve_pipeline, serialize_model, slice_domain, slice_unit,
    build_execution_storage_schema, build_lifetime_storage_schema,
)


def controller() -> Pipeline:
    pipeline = Pipeline("controller", inputs=("error",), outputs=("command",))
    pipeline.add(Gain("p", k=1.5), inputs={"in": "in.error"})
    pipeline.add(Integrator("i", gain=0.5), inputs={"in": "in.error"})
    pipeline.add(Adder("sum"), inputs={"in1": "p.out", "in2": "i.out"})
    pipeline.expose("command", "sum.out")
    return pipeline


class OopExecutionTests(unittest.TestCase):
    def test_storage_schema_reports_lifetime_without_changing_slots(self):
        table = controller().start().table
        storage = build_execution_storage_schema(table)

        self.assertEqual(storage.policy, "stable_slots")
        self.assertEqual(storage.signals["controller.p.out"].physical_slot,
                         table.signal_slots["controller.p.out"])
        self.assertEqual(storage.signals["controller.p.out"].role, "temporary")
        self.assertGreaterEqual(storage.signals["controller.p.out"].last_use,
                                storage.signals["controller.p.out"].first_use)

    def test_lifetime_storage_schema_is_an_offline_alternative(self):
        model = Pipeline("reuse", inputs=(), outputs=("out",))
        model.add(Constant("first", value=1.0))
        model.add(Constant("second", value=2.0))
        model.expose("out", "second.out")
        table = model.start().table

        stable = build_execution_storage_schema(table)
        reused = build_lifetime_storage_schema(table)

        self.assertEqual(stable.signals["reuse.first.out"].physical_slot,
                         table.signal_slots["reuse.first.out"])
        self.assertEqual(reused.policy, "lifetime_reuse")
        self.assertLess(sum(reused.pool_counts.values()), sum(stable.pool_counts.values()))

    def test_resolver_rejects_an_unknown_domain_before_start(self):
        model = controller()
        model.domains = {"fast": {}}
        model.children["i"].domain = "fats"
        message = r"Unknown domain 'fats' for controller\.i\. Declared domains: 'fast'"

        self.assertRegex(resolve_pipeline(model).resolution_error or "", message)
        with self.assertRaisesRegex(ValueError, message):
            model.start()

    def test_resolver_keeps_node_domains_when_none_are_declared(self):
        model = controller()
        model.domain = "manual"

        resolved = resolve_pipeline(model)
        self.assertIsNone(resolved.resolution_error)
        self.assertEqual(tuple(resolved.calls_by_domain), ("manual",))
        session = model.start()
        self.assertEqual(session.step({"error": 2.0}, dt=0.5, domain="manual"), {"command": 3.5})

    def test_unnamed_domain_runs_separately_from_named_domains(self):
        model = Pipeline("mixed", ("x",), ("total", "fast_y", "slow_y"))
        model.domains = {"fast": {}, "slow": {}}
        model.add(Integrator("accumulate"), inputs={"in": "in.x"})
        fast = model.add(Gain("fast_gain", k=2.0), inputs={"in": "in.x"})
        slow = model.add(Gain("slow_gain", k=3.0), inputs={"in": "in.x"})
        fast.domain, slow.domain = "fast", "slow"
        model.expose("total", "accumulate.out")
        model.expose("fast_y", "fast_gain.out")
        model.expose("slow_y", "slow_gain.out")

        resolved = resolve_pipeline(model)
        self.assertIsNone(resolved.resolution_error)
        self.assertEqual([call.path for call in resolved.calls_by_domain[None]], ["mixed.accumulate"])

        session = model.start()
        self.assertEqual(session.step({"x": 8.0}, dt=0.125), {"total": 1.0})
        self.assertEqual(session.step({"x": 4.0}, domain="fast"), {"total": 1.0, "fast_y": 8.0})
        self.assertEqual(session.step(domain="slow"), {"total": 1.0, "fast_y": 8.0, "slow_y": 12.0})
        self.assertEqual(session.step(dt=0.25), {"total": 2.0, "fast_y": 8.0, "slow_y": 12.0})

    def test_resolver_accepts_matching_domains_and_reports_conflicting_paths(self):
        model = Pipeline("root", ("error",), ("command",))
        model.domains = {"fast": {"dt": 0.125}}
        nested = controller()
        nested.domain = "fast"
        nested.domains = {"fast": {"dt": 0.125}}
        model.add(nested, inputs={"error": "in.error"})
        model.expose("command", "controller.command")

        resolved = resolve_pipeline(model)
        self.assertIsNone(resolved.resolution_error)
        self.assertEqual(resolved.domain_configs, {"fast": {"dt": 0.125}})

        nested.domains["fast"]["dt"] = 0.25
        message = resolve_pipeline(model).resolution_error or ""
        self.assertIn("Conflicting definitions for domain 'fast'", message)
        self.assertIn("root.domains['fast'] = {'dt': 0.125}", message)
        self.assertIn("root.controller.domains['fast'] = {'dt': 0.25}", message)

        model.domains = {"slow": {}}
        resolved = resolve_pipeline(model)
        self.assertIsNone(resolved.resolution_error)
        self.assertEqual(tuple(resolved.calls_by_domain), ("fast",))

    def test_resolver_rejects_an_unknown_mode_even_on_an_unused_domain(self):
        model = controller()
        model.domain = "fast"
        model.domains = {"fast": {"mode": "periodic"}, "spare": {"mode": "perodic"}}

        message = resolve_pipeline(model).resolution_error or ""
        self.assertIn("Unknown mode 'perodic' at controller.domains['spare']", message)

        model.domains["spare"]["mode"] = "event"
        self.assertIsNone(resolve_pipeline(model).resolution_error)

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

        resolved = resolve_pipeline(root)
        dag = build_tick_dag(resolved)
        table = compile_pipeline(dag)
        self.assertIs(table.dag, dag)
        self.assertEqual([table.instructions[i].kind for i in table.domain_steps["fast"].rows],
                         ["node", "cdc_write"])
        self.assertEqual([table.instructions[i].kind for i in table.domain_steps["slow"].rows],
                         ["cdc_read", "delay_read", "node", "delay_store"])
        self.assertEqual([(call.path, call.domain, call.unit) for call in dag.calls], [
            ("root.consumer.mux", "slow", "mcu"),
            ("root.producer", "fast", "host"),
            ("root.consumer.delay", "slow", "mcu"),
        ])
        route, = resolved.routes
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
        session.step({"x": 4.0}, domain="fast")
        self.assertEqual(session.step({"select": False}, domain="slow")["y"], 4.0)
        session.step({"x": 8.0}, domain="fast")
        checkpoint = session.snapshot()
        self.assertEqual(session.step({"select": True}, domain="slow")["y"], 4.0)
        session.rewind(1)
        self.assertEqual(session.snapshot(), checkpoint)
        self.assertEqual(session.step({"select": False}, domain="slow")["y"], 8.0)

    def test_domain_group_shares_one_fifo_at_a_composite_input(self):
        root = Pipeline("root", ("command",), ("motor", "monitor"))
        root.domains = {"fast": {}, "slow": {}}
        controller = root.add(Gain("controller"), inputs={"in": "in.command"})
        controller.domain = "fast"
        drive = Pipeline("drive", ("command",), ("motor", "monitor"))
        drive.domain = "slow"
        drive.add(Gain("motor", k=2.0), inputs={"in": "in.command"})
        drive.add(Gain("monitor"), inputs={"in": "in.command"})
        drive.expose("motor", "motor.out")
        drive.expose("monitor", "monitor.out")
        root.add(drive)
        root.connect("controller.out", "drive.command",
                     cdc={"type": "fifo", "domain": "slow", "capacity": 2, "init": 0.0})
        root.expose("motor", "drive.motor")
        root.expose("monitor", "drive.monitor")

        resolved = resolve_pipeline(root)
        self.assertIsNone(resolved.resolution_error)
        slow = resolved.calls_by_domain["slow"]
        self.assertEqual([call.path for call in slow], ["root.drive.motor", "root.drive.monitor"])
        route, = resolved.routes
        self.assertEqual(route.destination_endpoint, "root.drive.command")
        self.assertEqual([call.inputs for call in slow], [(route.destination,), (route.destination,)])

        diagnostic = expanded_graph(resolved)
        domains = {domain["name"]: domain for domain in diagnostic["domains"]}
        self.assertEqual(domains["slow"]["incoming_channels"], [route.channel_id])
        self.assertEqual(domains["fast"]["outgoing_channels"], [route.channel_id])
        self.assertEqual([channel["id"] for channel in diagnostic["channels"]], [route.channel_id])

        table = compile_pipeline(resolved)
        slot = table.signal_slots[route.destination]
        table_read, motor, monitor = (table.instructions[i] for i in table.domain_steps["slow"].rows)
        self.assertEqual((table_read.kind, table_read.route, table_read.slot), ("cdc_read", route, slot))
        self.assertEqual((motor.inputs, monitor.inputs), ((slot,), (slot,)))

        slow_model = slice_domain(resolved, "slow")
        self.assertEqual(slow_model.input_types, {"command": "f32"})
        self.assertEqual(tuple(slow_model.children), ("drive",))
        self.assertEqual(slow_model.children["drive"].input_ports, ("command",))
        link, = (link for link in slow_model.links if link.link_id == route.link_id)
        self.assertEqual((link.source, link.destination), ("in.command", "drive.command"))
        self.assertEqual((link.link_id, link.boundary, link.cdc), (route.link_id, "model", route.config))

        restored = deserialize_model(serialize_model(slow_model), resolve_type={"Gain": Gain}.get)
        session = ExecutionSession(restored)
        sliced_route, = session.table.routes
        self.assertEqual((sliced_route.link_id, sliced_route.channel_id), (route.link_id, route.channel_id))
        self.assertEqual(len(session.channels), 1)
        for sample in (1.0, 2.0, 3.0):
            session.write_input("command", sample)
        self.assertEqual(session.step(domain="slow"), {"motor": 4.0, "monitor": 2.0})
        self.assertEqual(session.step(domain="slow"), {"motor": 6.0, "monitor": 3.0})
        reads = [event for event in session.events if event["kind"] == "cdc_read"]
        self.assertEqual([(event["link_id"], event["value"]) for event in reads],
                         [(route.link_id, 2.0), (route.link_id, 3.0)])
        detail = session.inspect(route.channel_id)
        detail["state"]["buffer"].append(99.0)
        self.assertEqual(session.describe()["channels"][0]["state"]["buffer"], [])
        report = session.tick_report(route.channel_id, "root.drive.motor.out")
        self.assertEqual(report["attempt"]["domain"], "slow")
        self.assertEqual([item["kind"] for item in report["signals_and_state"]], ["cdc", "signal"])

    def test_start_creates_independent_full_subtree_and_leaf_sessions(self):
        root = Pipeline("root", ("command",), ("value",))
        root.domains = {"slow": {"dt": 0.5}}
        drive = Pipeline("drive", ("command",), ("value",))
        motor = drive.add(Integrator("motor"), inputs={"in": "in.command"})
        drive.expose("value", "motor.out")
        root.add(drive, inputs={"command": "in.command"})
        root.expose("value", "drive.value")

        full, subtree, leaf = root.start(), drive.start(), motor.start(history_limit=2, trace_nodes=False)
        full.write_input("command", 2.0)
        self.assertEqual(full.step(), {"value": 1.0})
        self.assertEqual(subtree.step({"command": 4.0}), {"value": 2.0})
        self.assertEqual(leaf.step({"in": 8.0}), {"out": 4.0})
        self.assertEqual(leaf.step(), {"out": 8.0})
        self.assertEqual(motor.value, 0.0)
        self.assertEqual(full.inspect("root.drive.motor")["state"], 1.0)
        self.assertEqual(subtree.inspect("drive.motor")["state"], 2.0)
        self.assertFalse(any(event["kind"] == "node_step" for event in leaf.events))
        with self.assertRaises(ValueError):
            leaf.rewind(2)
        leaf.rewind(1)
        self.assertEqual(leaf.snapshot()["outputs"], {"out": 4.0})
        leaf.subscribe(lambda event: leaf.pause() if event["kind"] == "tick_committed" else None)
        self.assertEqual(leaf.step(), {"out": 8.0})
        with self.assertRaisesRegex(RuntimeError, "paused"):
            leaf.step()
        leaf.resume()
        self.assertEqual(leaf.step(), {"out": 12.0})

    def test_tick_dag_rejects_direct_cycle_after_port_resolution(self):
        root = Pipeline("root", (), ())
        root.add(Gain("a"), inputs={"in": "b.out"})
        root.add(Gain("b"), inputs={"in": "a.out"})

        resolved = resolve_pipeline(root)
        self.assertIsNone(resolved.resolution_error)
        with self.assertRaisesRegex(ValueError, "Cyclic direct links among root.a, root.b"):
            build_tick_dag(resolved)

    def test_table_uses_model_nodes_and_retains_named_diagnostics_on_rewind(self):
        pipeline = controller()
        session = ExecutionSession(pipeline)
        received = []
        session.subscribe(received.append)

        self.assertAlmostEqual(session.step({"error": 2.0}, 0.1)["command"], 3.1, places=6)
        checkpoint = session.snapshot()
        self.assertAlmostEqual(session.step({"error": 2.0}, 0.1)["command"], 3.2, places=6)
        instruction = session.table.instructions[1]
        self.assertIs(instruction.node, pipeline.children["i"])
        self.assertEqual(session.table.names[instruction.outputs[0]], "controller.i.out")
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

    def test_publish_event_requires_artifact_catalog_and_notifies_subscribers(self):
        model = Pipeline("events", inputs=(), outputs=())
        model.events = ("sample.ready",)
        session = model.start()
        received = []
        session.subscribe(received.append)
        session.publish_event("sample.ready", {"source": "source1"})
        self.assertEqual(received[0]["kind"], "functional_event")
        self.assertEqual(received[0]["event_name"], "sample.ready")
        self.assertEqual(received[0]["payload"], {"source": "source1"})
        with self.assertRaisesRegex(ValueError, "not declared"):
            session.publish_event("unknown.event")

    def test_failure_rolls_back_all_nodes_and_reports_attempt(self):
        pipeline = controller()
        session = ExecutionSession(pipeline)
        session.step({"error": 2.0}, 0.1)
        before = session.snapshot()
        with self.assertRaisesRegex(ValueError, "finite f32"):
            session.step({"error": 2e38}, 1.0)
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
        checkpoint = session.snapshot()

        with self.assertRaisesRegex(RuntimeError, "step failed"):
            session.step({}, 0.1)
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
        self.assertAlmostEqual(session.step({"x": 1.0}, 0.5)["y"], 1.0)
        self.assertAlmostEqual(session.step({"x": 1.0}, 0.5)["y"], 2.0)
        self.assertAlmostEqual(inner.children["i"].value, 2.0)
        self.assertEqual(session.events[-2]["node"], "root.inner.i")
        snapshot = session.snapshot()
        self.assertEqual(snapshot["node_paths"], ["root", "root.inner", "root.inner.i"])
        self.assertEqual(snapshot["nodes"]["inner"]["i"], 2.0)
        self.assertEqual(snapshot["signals"]["root.inner.i.out"], 2.0)


if __name__ == "__main__":
    unittest.main()
