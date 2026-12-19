import unittest

from casf_control import ObservationEvent, ObjectReference


class ObservationProtocolTests(unittest.TestCase):
    def test_event_contains_functional_source_and_timing(self):
        event = ObservationEvent(
            event_id="event-1",
            source=ObjectReference("application.pipeline.pid.output"),
            kind="metric",
            value=1.25,
            timestamp=12.5,
            sequence=4,
            metadata={"unit": "deg", "source": "test"},
            event_name="sample.ready",
        )
        encoded = event.to_dict()
        self.assertEqual(encoded["plane"], "observation")
        self.assertEqual(encoded["source"], "application.pipeline.pid.output")
        self.assertEqual(encoded["metadata"]["unit"], "deg")
        self.assertEqual(encoded["event_name"], "sample.ready")

    def test_event_name_is_optional_but_must_be_non_empty(self):
        with self.assertRaises(ValueError):
            ObservationEvent("event-1", ObjectReference("node"), "event", event_name="")

    def test_observation_kinds_are_extensible_strings(self):
        event = ObservationEvent("event-1", ObjectReference("node"), "custom", value={"x": 1})
        self.assertEqual(event.kind, "custom")

    def test_rejects_invalid_sequence(self):
        with self.assertRaises(ValueError):
            ObservationEvent("event-1", ObjectReference("node"), "trace", sequence=-1)


if __name__ == "__main__":
    unittest.main()
