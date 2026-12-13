import tempfile
import unittest
from pathlib import Path

from control_model.simulation import EventMediator, FlightRecorder, LiveTelemetry, SimulationRunner
from examples.thermal_sil import build_pipeline


class SimulationCoreTests(unittest.TestCase):
    def test_generic_scheduler_telemetry_and_recorder_use_current_pipeline_state(self) -> None:
        pipe = build_pipeline()
        bus = EventMediator()
        runner = SimulationRunner(bus)
        telemetry = LiveTelemetry(pipe, bus, {"chamber": "out.temperature"}, udp_addr=None)
        recorder = FlightRecorder(pipe, ["out.temperature"])
        plant_step = telemetry.wrap_step("plant_50hz")
        events = []

        def on_setpoint(event):
            events.append(event.data["setpoint"])
            pipe.step(index="command_irq", inputs=event.data)

        bus.subscribe("setpoint", on_setpoint)
        runner.add_event(0.0, "setpoint", {"setpoint": 26.0})

        def tick(t, dt):
            plant_step(dt=dt, inputs={"ambient": 20.0})
            frame = telemetry.sample_and_stream(t)
            self.assertEqual(frame["chamber"], pipe.probe("out.temperature"))
            recorder.record(t, "plant_50hz")

        runner.add_periodic(50.0, tick)
        runner.run(0.04)
        self.assertEqual(events, [26.0])
        self.assertEqual(len(telemetry.samples), 3)
        self.assertEqual(len(recorder.history), 3)
        self.assertAlmostEqual(runner.now, 0.04)

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "samples.csv"
            telemetry.export_csv(output)
            self.assertEqual(len(output.read_text(encoding="utf-8").splitlines()), 4)


if __name__ == "__main__":
    unittest.main()
