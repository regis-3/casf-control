import math
import unittest

from casf_control import (Gain, ObservationBuffer, ObservationCollector, ObservationConfig, ObservationReducer,
                          Pipeline, create_observation_reducer, load_observation_config)


class ObservationProfileTests(unittest.TestCase):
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

    def test_collector_reduces_existing_node_step_events(self):
        config = load_observation_config({
            "id": "debug",
            "limits": {"max_events": 2},
            "rules": [{"id": "terms", "selectors": "gyro.yaw.*", "aggregation": "last"}],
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
            "id": "state", "rules": [{"id": "integral", "selectors": "gyro.term.state.integral"}],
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

    def test_collector_can_subscribe_to_execution_session(self):
        model = Pipeline("gyro", inputs=("error",), outputs=("command",))
        model.add(Gain("term", k=2.0), inputs={"in": "in.error"})
        model.expose("command", "term.out")
        session = model.start()
        collector = ObservationCollector(load_observation_config({
            "id": "live", "rules": [{"id": "command", "selectors": "gyro.term.out"}],
        }))
        session.subscribe(collector)

        session.step({"error": 3.0}, dt=0.001)

        self.assertEqual(collector.records[0]["signal"], "gyro.term.out")
        self.assertEqual(collector.records[0]["value"], 6.0)

    def test_profile_validates_rules_and_limits(self):
        profile = load_observation_config({
            "id": "gyro_debug",
            "artifact": "GyroControlPipelinePair",
            "mode": "trace",
            "limits": {"max_buffer_bytes": 4096, "max_events": 128, "max_event_rate": 1000},
            "rules": [{
                "id": "yaw_terms",
                "selectors": ["gyro.yaw.error", "gyro.yaw.p_term"],
                "kind": "metric",
                "aggregation": "mean",
                "window": 10,
                "rate_hz": 100,
                "destination": "ring_buffer",
            }],
        })
        self.assertIsInstance(profile, ObservationConfig)
        self.assertEqual(profile.rules[0].window, 10)
        self.assertEqual(profile.max_buffer_bytes, 4096)

    def test_windowed_reducers_emit_only_at_window_boundary(self):
        reducer = ObservationReducer("mean", window=3)
        self.assertIsNone(reducer.update(1.0))
        self.assertIsNone(reducer.update(2.0))
        self.assertEqual(reducer.update(4.0), 7.0 / 3.0)

        reducer = ObservationReducer("rms", window=2)
        self.assertIsNone(reducer.update(3.0))
        self.assertEqual(reducer.update(4.0), math.sqrt(12.5))

    def test_counter_rate_and_on_change_reducers(self):
        counter = ObservationReducer("counter")
        self.assertEqual(counter.update(2), 2.0)
        self.assertEqual(counter.update(3), 5.0)

        rate = ObservationReducer("rate")
        self.assertIsNone(rate.update(10.0, timestamp=1.0))
        self.assertEqual(rate.update(14.0, timestamp=3.0), 2.0)

        profile = load_observation_config({
            "id": "debug",
            "rules": [{"id": "change", "selectors": "x", "aggregation": "on_change", "threshold": 0.5}],
        })
        change = create_observation_reducer(profile.rules[0])
        self.assertEqual(change.update(1.0), 1.0)
        self.assertIsNone(change.update(1.2))
        self.assertEqual(change.update(1.6), 1.6)

    def test_duplicate_rule_id_is_rejected(self):
        with self.assertRaises(ValueError):
            load_observation_config({
                "id": "debug",
                "rules": [
                    {"id": "same", "selectors": "a"},
                    {"id": "same", "selectors": "b"},
                ],
            })

    def test_unsupported_aggregation_is_rejected(self):
        with self.assertRaises(ValueError):
            load_observation_config({
                "id": "debug",
                "rules": [{"id": "r", "selectors": "a", "aggregation": "median"}],
            })


if __name__ == "__main__":
    unittest.main()
