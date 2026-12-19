import unittest

from casf_control import ControlRequest, ControlResponse, ObjectReference


class ControlProtocolTests(unittest.TestCase):
    def test_request_is_transport_neutral(self):
        request = ControlRequest(
            request_id="request-1",
            correlation_id="session-1",
            target=ObjectReference("device.agent"),
            command="start_schema",
            payload={"artifact": "schema-1", "domain": "control"},
        )
        self.assertEqual(request.to_dict()["plane"], "control")
        self.assertEqual(request.to_dict()["target"], "device.agent")
        self.assertEqual(request.to_dict()["payload"]["artifact"], "schema-1")

    def test_rejected_response_requires_error(self):
        with self.assertRaises(ValueError):
            ControlResponse("request-1", "rejected")
        response = ControlResponse("request-1", "rejected", error="capability missing")
        self.assertEqual(response.to_dict()["status"], "rejected")

    def test_commands_remain_extensible_strings(self):
        request = ControlRequest("request-1", ObjectReference("device"), "future_command")
        self.assertEqual(request.command, "future_command")


if __name__ == "__main__":
    unittest.main()
