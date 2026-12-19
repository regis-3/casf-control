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
            metadata={"unit": "deg", "reducer": "last"},
        )
        encoded = event.to_dict()
        self.assertEqual(encoded["plane"], "observation")
        self.assertEqual(encoded["source"], "application.pipeline.pid.output")
        self.assertEqual(encoded["metadata"]["unit"], "deg")

    def test_observation_kinds_are_extensible_strings(self):
        event = ObservationEvent("event-1", ObjectReference("node"), "custom", value={"x": 1})
        self.assertEqual(event.kind, "custom")

    def test_rejects_invalid_sequence(self):
        with self.assertRaises(ValueError):
            ObservationEvent("event-1", ObjectReference("node"), "trace", sequence=-1)


if __name__ == "__main__":
    unittest.main()
