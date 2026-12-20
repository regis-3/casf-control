import unittest

from casf_control import (Gain, ObservationBuffer, ObservationCollector, ObservationConfig,
                          Pipeline, load_observation_config)


class ObservationConfigTests(unittest.TestCase):
    def test_buffer_enforces_event_and_byte_budgets(self):
        buffer = ObservationBuffer(max_events=1)
        self.assertTrue(buffer.append({"value": 1}))
        self.assertFalse(buffer.append({"value": 2}))
        self.assertEqual(buffer.records, [{"value": 1}])
        self.assertEqual(buffer.dropped, 1)

        sized = ObservationBuffer(max_buffer_bytes=10)
        self.assertFalse(sized.append({"value": 123456789}))
        self.assertEqual(sized.dropped, 1)

    def test_buffer_stop_and_fault_overflow_policies(self):
        stopped = ObservationBuffer(max_events=1)
        self.assertTrue(stopped.append({"value": 1}))
        self.assertFalse(stopped.append({"value": 2}, overflow="stop_trace"))
        self.assertTrue(stopped.stopped)
        fault = ObservationBuffer(max_events=1)
        self.assertTrue(fault.append({"value": 1}))
        with self.assertRaisesRegex(RuntimeError, "budget"):
            fault.append({"value": 3}, overflow="fault")

    def test_buffer_drain_can_be_bounded_for_external_sink(self):
        buffer = ObservationBuffer(max_events=3)
        for value in (1, 2, 3):
            self.assertTrue(buffer.append({"value": value}))
        self.assertEqual(buffer.drain(max_records=2), [{"value": 1}, {"value": 2}])
        self.assertEqual(buffer.records, [{"value": 3}])
        self.assertGreater(buffer.bytes_used, 0)
        self.assertEqual(buffer.drain(), [{"value": 3}])
        self.assertEqual(buffer.bytes_used, 0)

    def test_collector_drain_exposes_bounded_sink_batch(self):
        collector = ObservationCollector(load_observation_config({
            "id": "sink", "subscriptions": [{"id": "x", "selectors": "x"}],
        }))
        for value in (1.0, 2.0):
            collector({"kind": "node_step", "output_signals": ("x",), "outputs": (value,)})
        self.assertEqual([record["value"] for record in collector.drain(max_records=1)], [1.0])
        self.assertEqual([record["value"] for record in collector.drain()], [2.0])

    def test_collector_exposes_buffer_counters(self):
        collector = ObservationCollector(load_observation_config({
            "id": "status", "subscriptions": [{"id": "x", "selectors": "x"}],
        }))
        collector({"kind": "node_step", "output_signals": ("x",), "outputs": (1.0,)})
        collector({"kind": "node_step", "output_signals": ("x",), "outputs": (2.0,)})
        self.assertEqual(collector.accepted_count, 2)
        self.assertEqual(collector.pending_count, 2)
        collector.drain(max_records=1)
        self.assertEqual(collector.pending_count, 1)

    def test_collector_can_drain_neutral_observation_events(self):
        collector = ObservationCollector(load_observation_config({
            "id": "protocol", "subscriptions": [{"id": "x", "selectors": "x"}],
        }))
        collector({"kind": "node_step", "tick": 3, "sequence": 3, "timestamp": 0.25,
                   "output_signals": ("x",), "outputs": (1.5,)})
        event, = collector.drain_events(source_prefix="control")
        self.assertEqual(event.source.path, "control.x")
        self.assertEqual(event.type, "signal.sample")
        self.assertEqual(event.payload, 1.5)
        self.assertEqual(event.sequence, 3)
        self.assertEqual(event.metadata["subscription"], "x")

    def test_collector_preserves_functional_event_in_neutral_protocol(self):
        pipeline = Pipeline("events", inputs=(), outputs=())
        pipeline.events = ("sample.ready",)
        collector = ObservationCollector(load_observation_config({
            "id": "protocol", "subscriptions": [{"id": "ready", "selectors": "event:sample.*", "kind": "event"}],
        }), pipeline=pipeline)
        collector({"kind": "functional_event", "event_name": "sample.ready",
                   "timestamp": 1.25, "sequence": 4, "payload": {"count": 1}})
        event, = collector.drain_events(source_prefix="control")
        self.assertEqual(event.source.path, "control")
        self.assertEqual(event.type, "functional.event")
        self.assertEqual(event.payload, {"name": "sample.ready", "value": {"count": 1}})

    def test_metric_subscription_emits_metric_event(self):
        collector = ObservationCollector(load_observation_config({
            "id": "metrics",
            "subscriptions": [{"id": "tick_time", "selectors": "x", "kind": "metric"}],
        }))
        collector({"kind": "node_step", "output_signals": ("x",), "outputs": (1.5,)})
        event, = collector.drain_events()
        self.assertEqual(event.type, "metric.sample")

    def test_protocol_drain_keeps_unread_records_bounded(self):
        collector = ObservationCollector(load_observation_config({
            "id": "protocol", "subscriptions": [{"id": "x", "selectors": "x"}],
        }))
        for value in (1.0, 2.0):
            collector({"kind": "node_step", "output_signals": ("x",), "outputs": (value,)})
        first, = collector.drain_events(max_records=1)
        self.assertEqual(first.payload, 1.0)
        second, = collector.drain_events()
        self.assertEqual(second.payload, 2.0)

    def test_collector_observes_existing_node_step_events(self):
        config = load_observation_config({
            "id": "debug",
            "limits": {"max_events": 2},
            "subscriptions": [{"id": "terms", "selectors": "gyro.yaw.*"}],
        })
        collector = ObservationCollector(config)
        collector({"kind": "tick_committed", "tick": 1})
        collector({
            "kind": "node_step", "tick": 2, "sequence": 2, "timestamp": 0.2, "dt": 0.1,
            "attempt_id": 1,
            "output_signals": ("gyro.yaw.error", "gyro.pitch.error"),
            "outputs": (1.5, 2.5),
        })
        collector({
            "kind": "node_step", "tick": 3, "attempt_id": 2,
            "output_signals": ("gyro.yaw.error",), "outputs": (2.0,),
        })
        collector({
            "kind": "node_step", "tick": 4, "attempt_id": 3,
            "output_signals": ("gyro.yaw.error",), "outputs": (3.0,),
        })
        self.assertEqual([record["signal"] for record in collector.records],
                         ["gyro.yaw.error", "gyro.yaw.error"])
        self.assertEqual(collector.records[0]["value"], 1.5)
        self.assertEqual(collector.records[0]["timestamp"], 0.2)
        self.assertEqual(collector.records[0]["sequence"], 2)
        self.assertEqual(collector.dropped, 1)

    def test_collector_can_select_node_state_with_timing_metadata(self):
        collector = ObservationCollector(load_observation_config({
            "id": "state", "subscriptions": [{"id": "integral", "selectors": "gyro.term.state.integral"}],
        }))
        collector({
            "kind": "node_step", "node": "gyro.term", "tick": 4, "sequence": 4,
            "timestamp": 0.04, "dt": 0.01, "attempt_id": 2,
            "output_signals": ("gyro.term.out",), "outputs": (3.0,),
            "state_after": {"integral": 0.12},
        })
        self.assertEqual(collector.records[0]["signal"], "gyro.term.state.integral")
        self.assertEqual(collector.records[0]["value"], 0.12)
        self.assertEqual(collector.records[0]["dt"], 0.01)

    def test_collector_can_select_signal_by_logical_oid(self):
        collector = ObservationCollector(load_observation_config({
            "id": "oid", "subscriptions": [{"id": "command", "selectors": "oid:1.3.*"}],
        }))
        collector({
            "kind": "node_step", "tick": 1, "output_signals": ("gyro.term.out", "gyro.other.out"),
            "outputs": (3.0, 4.0),
            "signal_oids": {"gyro.term.out": (1, 3, 7), "gyro.other.out": (1, 4, 2)},
        })
        self.assertEqual([record["value"] for record in collector.records], [3.0])
        self.assertEqual(collector.records[0]["signal"], "gyro.term.out")

    def test_invalid_logical_oid_selector_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "logical OID"):
            load_observation_config({
                "id": "oid", "subscriptions": [{"id": "bad", "selectors": "oid:1.term"}],
            })

    def test_threshold_trigger_gates_observation(self):
        collector = ObservationCollector(load_observation_config({
            "id": "trigger", "subscriptions": [{
                "id": "high", "selectors": "gyro.term.out",
                "trigger": {"kind": "threshold", "value": 2.0, "direction": "above"},
            }],
        }))
        for value in (1.0, 2.0, 3.0):
            collector({"kind": "node_step", "tick": value, "output_signals": ("gyro.term.out",),
                       "outputs": (value,)})
        self.assertEqual([record["value"] for record in collector.records], [2.0, 3.0])

    def test_event_trigger_requires_matching_event_name(self):
        collector = ObservationCollector(load_observation_config({
            "id": "trigger", "subscriptions": [{
                "id": "armed", "selectors": "gyro.term.out",
                "trigger": {"kind": "event", "name": "sample.ready"},
            }],
        }), declared_events={"sample.ready"})
        base = {"kind": "node_step", "tick": 1, "output_signals": ("gyro.term.out",), "outputs": (4.0,)}
        collector(base)
        collector({**base, "event": "sample.ready"})
        self.assertEqual(collector.records, [])
        collector({**base, "event_name": "sample.ready"})
        self.assertEqual([record["value"] for record in collector.records], [4.0])

    def test_event_trigger_requires_pipeline_event_catalog(self):
        config = load_observation_config({
            "id": "trigger", "subscriptions": [{
                "id": "armed", "selectors": "x",
                "trigger": {"kind": "event", "name": "sample.ready"},
            }],
        })
        with self.assertRaisesRegex(ValueError, "declared_events"):
            ObservationCollector(config)
        with self.assertRaisesRegex(ValueError, "undeclared events"):
            ObservationCollector(config, declared_events={"other.event"})

    def test_event_trigger_binds_to_functional_pipeline_catalog(self):
        pipeline = Pipeline("gyro", inputs=("x",), outputs=("y",))
        pipeline.events = ("sample.ready",)
        config = load_observation_config({
            "id": "trigger", "subscriptions": [{
                "id": "armed", "selectors": "x",
                "trigger": {"kind": "event", "name": "sample.ready"},
            }],
        })
        collector = ObservationCollector(config, pipeline=pipeline)
        collector({"kind": "node_step", "event_name": "sample.ready",
                   "output_signals": ("x",), "outputs": (1.0,)})
        self.assertEqual(collector.records[0]["value"], 1.0)

    def test_event_selector_materializes_published_functional_event(self):
        pipeline = Pipeline("events", inputs=(), outputs=())
        pipeline.events = ("sample.ready",)
        config = load_observation_config({
            "id": "events", "subscriptions": [{"id": "ready", "selectors": "event:sample.*", "kind": "event"}],
        })
        collector = ObservationCollector(config, pipeline=pipeline)
        session = pipeline.start()
        session.subscribe(collector)
        session.publish_event("sample.ready", {"count": 1})
        self.assertEqual(collector.records[0]["event_name"], "sample.ready")
        self.assertEqual(collector.records[0]["value"], {"count": 1})

    def test_signal_selector_does_not_capture_functional_event(self):
        pipeline = Pipeline("events", inputs=(), outputs=())
        pipeline.events = ("sample.ready",)
        config = load_observation_config({
            "id": "events", "subscriptions": [{"id": "signals", "selectors": "*"}],
        })
        collector = ObservationCollector(config, pipeline=pipeline)
        session = pipeline.start()
        session.subscribe(collector)
        session.publish_event("sample.ready", {"count": 1})
        self.assertEqual(collector.records, [])

    def test_event_selector_requires_pipeline_event_catalog(self):
        config = load_observation_config({
            "id": "events", "subscriptions": [{"id": "ready", "selectors": "event:sample.*"}],
        })
        with self.assertRaisesRegex(ValueError, "declared_events"):
            ObservationCollector(config)

    def test_event_selector_must_match_pipeline_event_catalog(self):
        pipeline = Pipeline("events", inputs=(), outputs=())
        pipeline.events = ("sample.ready",)
        config = load_observation_config({
            "id": "events", "subscriptions": [{"id": "missing", "selectors": "event:missing.*"}],
        })
        with self.assertRaisesRegex(ValueError, "no declared events"):
            ObservationCollector(config, pipeline=pipeline)

    def test_observation_configuration_binds_to_named_pipeline(self):
        pipeline = Pipeline("events", inputs=(), outputs=())
        config = load_observation_config({
            "id": "events", "pipeline": "other", "subscriptions": [],
        })
        with self.assertRaisesRegex(ValueError, "targets pipeline"):
            ObservationCollector(config, pipeline=pipeline)

    def test_empty_event_selector_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "empty functional event selector"):
            load_observation_config({
                "id": "events", "subscriptions": [{"id": "empty", "selectors": "event:"}],
            })

    def test_invalid_trigger_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "trigger.kind"):
            load_observation_config({
            "id": "trigger", "subscriptions": [{
                    "id": "bad", "selectors": "x", "trigger": {"kind": "timer"},
                }],
            })

    def test_collector_can_subscribe_to_execution_session(self):
        model = Pipeline("gyro", inputs=("error",), outputs=("command",))
        model.add(Gain("term", k=2.0), inputs={"in": "in.error"})
        model.expose("command", "term.out")
        session = model.start()
        collector = ObservationCollector(load_observation_config({
            "id": "live", "subscriptions": [{"id": "command", "selectors": "gyro.term.out"}],
        }))
        session.subscribe(collector)

        session.step({"error": 3.0}, dt=0.001)

        self.assertEqual(collector.records[0]["signal"], "gyro.term.out")
        self.assertEqual(collector.records[0]["value"], 6.0)

    def test_rate_hz_limits_raw_observations_by_event_timestamp(self):
        collector = ObservationCollector(load_observation_config({
            "id": "sampling", "subscriptions": [{"id": "slow", "selectors": "x", "rate_hz": 10}],
        }))
        for timestamp, value in ((0.0, 1.0), (0.05, 2.0), (0.11, 3.0)):
            collector({"kind": "node_step", "timestamp": timestamp,
                       "output_signals": ("x",), "outputs": (value,)})
        self.assertEqual([record["value"] for record in collector.records], [1.0, 3.0])

    def test_rate_hz_requires_monotonic_event_timestamp(self):
        collector = ObservationCollector(load_observation_config({
            "id": "sampling", "subscriptions": [{"id": "slow", "selectors": "x", "rate_hz": 10}],
        }))
        with self.assertRaisesRegex(ValueError, "timestamp is required"):
            collector({"kind": "node_step", "output_signals": ("x",), "outputs": (1.0,)})
        collector({"kind": "node_step", "timestamp": 1.0,
                   "output_signals": ("x",), "outputs": (1.0,)})
        with self.assertRaisesRegex(ValueError, "moved backwards"):
            collector({"kind": "node_step", "timestamp": 0.5,
                       "output_signals": ("x",), "outputs": (2.0,)})

    def test_burst_events_stops_subscription_after_bounded_emissions(self):
        collector = ObservationCollector(load_observation_config({
            "id": "trace", "subscriptions": [{"id": "bounded", "selectors": "x", "max_records_per_subscription": 2}],
        }))
        for value in (1.0, 2.0, 3.0):
            collector({"kind": "node_step", "output_signals": ("x",), "outputs": (value,)})
        self.assertEqual([record["value"] for record in collector.records], [1.0, 2.0])

    def test_global_max_event_rate_limits_all_subscriptions(self):
        collector = ObservationCollector(load_observation_config({
            "id": "sampling", "limits": {"max_event_rate": 10},
            "subscriptions": [{"id": "x", "selectors": "x"}, {"id": "y", "selectors": "y"}],
        }))
        for timestamp, value in ((0.0, 1.0), (0.05, 2.0), (0.11, 3.0)):
            collector({"kind": "node_step", "timestamp": timestamp,
                       "output_signals": ("x", "y"), "outputs": (value, value)})
        self.assertEqual([(record["signal"], record["value"]) for record in collector.records],
                         [("x", 1.0), ("x", 3.0)])

    def test_configuration_validates_subscriptions_and_limits(self):
        config = load_observation_config({
            "id": "gyro_debug",
            "pipeline": "GyroControlPipelinePair",
            "mode": "trace",
            "limits": {"max_buffer_bytes": 4096, "max_events": 128, "max_event_rate": 1000},
            "subscriptions": [{
                "id": "yaw_terms",
                "selectors": ["gyro.yaw.error", "gyro.yaw.p_term"],
                "kind": "metric",
                "rate_hz": 100,
                "destination": "ring_buffer",
            }],
        })
        self.assertIsInstance(config, ObservationConfig)
        self.assertEqual(config.max_buffer_bytes, 4096)
        self.assertEqual(config.pipeline, "GyroControlPipelinePair")

    def test_duplicate_subscription_id_is_rejected(self):
        with self.assertRaises(ValueError):
            load_observation_config({
                "id": "debug",
                "subscriptions": [
                    {"id": "same", "selectors": "a"},
                    {"id": "same", "selectors": "b"},
                ],
            })

    def test_legacy_rules_key_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "use subscriptions"):
            load_observation_config({"id": "debug", "rules": []})

    def test_legacy_select_key_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "use selectors"):
            load_observation_config({
                "id": "debug",
                "subscriptions": [{"id": "old", "select": "gyro.*"}],
            })

    def test_legacy_artifact_key_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "use pipeline"):
            load_observation_config({"id": "debug", "artifact": "gyro"})

    def test_removed_aggregation_fields_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "aggregation"):
            load_observation_config({
                "id": "debug", "subscriptions": [{"id": "old", "selectors": "x", "aggregation": "mean"}],
            })


if __name__ == "__main__":
    unittest.main()
