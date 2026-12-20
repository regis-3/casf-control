import unittest

from casf_control import Event, ObjectReference


class EventProtocolTests(unittest.TestCase):
    def test_event_has_a_small_common_envelope(self):
        event = Event(
            type="metric.sample",
            source=ObjectReference("pipeline.gyro.yaw.rate"),
            payload=1.25,
            timestamp=12.5,
            sequence=4,
            metadata={"unit": "rad/s"},
        )
        encoded = event.to_dict()
        self.assertEqual(encoded["plane"], "events")
        self.assertEqual(encoded["type"], "metric.sample")
        self.assertEqual(encoded["source"], "pipeline.gyro.yaw.rate")
        self.assertEqual(encoded["payload"], 1.25)

    def test_event_round_trips_through_envelope(self):
        event = Event("signal.sample", ObjectReference("pipeline.output"), 1.25,
                      timestamp=3.5, sequence=2, metadata={"dt": 0.01})
        decoded = Event.from_dict(event.to_dict())
        self.assertEqual(decoded, event)

    def test_source_must_be_an_object_reference(self):
        with self.assertRaisesRegex(ValueError, "ObjectReference"):
            Event("signal.sample", "pipeline.output", 1.25)

    def test_decoder_rejects_a_different_semantic_plane(self):
        with self.assertRaisesRegex(ValueError, "events plane"):
            Event.from_dict({
                "plane": "control", "type": "signal.sample",
                "source": "pipeline.output", "payload": 1.25,
            })

    def test_rejects_empty_type(self):
        with self.assertRaises(ValueError):
            Event("", ObjectReference("node"), None)

    def test_decoder_requires_payload_field(self):
        with self.assertRaisesRegex(ValueError, "payload is required"):
            Event.from_dict({
                "plane": "events", "type": "signal.sample",
                "source": "pipeline.output",
            })

    def test_rejects_non_finite_timestamp(self):
        with self.assertRaises(ValueError):
            Event("trace.sample", ObjectReference("node"), None, timestamp=float("nan"))

    def test_rejects_invalid_sequence(self):
        with self.assertRaises(ValueError):
            Event("trace.sample", ObjectReference("node"), None, sequence=-1)


if __name__ == "__main__":
    unittest.main()
