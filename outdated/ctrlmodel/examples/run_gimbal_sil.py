from pathlib import Path
from ctrlmodel import SchemaCompiler
from ctrlmodel.sim import (
    EventMediator,
    FlightRecorder,
    GimbalSupervisor,
    LiveTelemetry,
    SimulationRunner,
)

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "configs"


def main() -> None:
    compiler = SchemaCompiler([CONFIG_DIR / "schemas", CONFIG_DIR / "sim"])
    pipe = compiler.compile("GimbalSilSim")

    bus = EventMediator()
    runner = SimulationRunner(bus)
    sup = GimbalSupervisor(pipe, bus, joy_timeout_sec=0.15)

    watch = {
        "cmd_yaw": "ctrl.out.cmd_yaw",
        "gyro_z": "out.gyro_z",
        "yaw_angle": "plant.yaw_axis.angle",
        "pid_integ": "ctrl.yaw.pid_v3.state.integ",
    }
    tel = LiveTelemetry(pipe=pipe, bus=bus, watch_signals=watch, udp_addr=None)
    recorder = FlightRecorder(pipe=pipe, probe_paths=list(watch.values()))

    step_can = tel.wrap_step("can_irq")
    step_fast = tel.wrap_step("fast_1khz")
    step_phys = tel.wrap_step("physics_10khz")

    bus.subscribe("sys.arm", lambda ev: tel.log_event(ev.timestamp, "STATE", "sys.arm", **ev.data))
    bus.subscribe("can.joy", lambda ev: (
        tel.log_event(ev.timestamp, "CAN", "can.joy", **ev.data),
        step_can(dt=ev.dt, inputs=ev.data),
    ))

    runner.add_periodic(1000.0, lambda t, dt: (sup.check_health(t), step_fast(dt=dt)))
    runner.add_periodic(10000.0, lambda t, dt: step_phys(dt=dt))
    runner.add_periodic(100.0, lambda t, _dt: (
        recorder.record(t, "fast_1khz"),
        tel.sample_and_stream(t, {"armed": 1.0 if sup.state == "ARMED" else 0.0}),
    ))

    runner.add_event(0.010, "sys.arm", {"armed": True})
    runner.add_event(0.050, "can.joy", {"joy_yaw": 1.0, "joy_pitch": 0.0}, dt=0.02)
    runner.add_event(0.100, "can.joy", {"joy_yaw": 1.0, "joy_pitch": 0.0}, dt=0.02)

    runner.run(0.30)
    tel.print_timing_report()

    snap = recorder.rewind_to(0.100)
    print(f"Rewound to t={snap.timestamp:.3f}s | gyro_z={pipe.probe('out.gyro_z'):.4f}")


if __name__ == "__main__":
    main()
