from pathlib import Path
from compiler import SchemaCompiler
from sim import EventMediator, GimbalSupervisor, SimulationRunner
from sim.telemetry import LiveTelemetry

CONFIG_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent / "configs" / "control"
compiler = SchemaCompiler([CONFIG_ROOT / "schemas", CONFIG_ROOT / "sim"])
pipe = compiler.compile("GimbalSilSim")

bus = EventMediator()
runner = SimulationRunner(bus)
sup = GimbalSupervisor(pipe, bus, joy_timeout_sec=0.15)

# 1. Вказуємо будь-які сигнали зі схеми (включно з внутрішніми станами інтеграторів!)
tel = LiveTelemetry(
    pipe=pipe,
    bus=bus,
    watch_signals={
        "cmd_yaw": "ctrl.out.cmd_yaw",
        "gyro_z": "out.gyro_z",
        "yaw_angle": "plant.yaw_axis.angle",
        "pid_integ": "ctrl.yaw.pid_v3.state.integ",
    },
    udp_addr=("127.0.0.1", 9870),
)

# 2. Обгортаємо виклики доменів для вимірювання WCET
step_can = tel.wrap_step("can_irq")
step_fast = tel.wrap_step("fast_1khz")
step_phys = tel.wrap_step("physics_10khz")

# 3. Логуємо всі важливі події на шині
bus.subscribe("sys.arm", lambda ev: tel.log_event(ev.timestamp, "STATE", "sys.arm", **ev.data))
bus.subscribe("can.joy", lambda ev: (
    tel.log_event(ev.timestamp, "CAN", "can.joy", **ev.data),
    step_can(dt=ev.dt, inputs=ev.data),
))

# 4. Плануємо цикли + живий стрімінг телеметрії на 100 Гц
runner.add_periodic(1000.0, lambda t, dt: (sup.check_health(t), step_fast(dt=dt)))
runner.add_periodic(10000.0, lambda t, dt: step_phys(dt=dt))
runner.add_periodic(100.0, lambda t, _dt: tel.sample_and_stream(t, {"sup_armed": 1.0 if sup.state == "ARMED" else 0.0}))

# Сценарій
runner.add_event(0.010, "sys.arm", {"armed": True})
runner.add_event(0.050, "can.joy", {"joy_yaw": 1.0, "joy_pitch": 0.0}, dt=0.02)
runner.add_event(0.100, "can.joy", {"joy_yaw": 1.0, "joy_pitch": 0.0}, dt=0.02)

runner.run(0.30)

# Після прогону:
tel.print_timing_report()
tel.export_csv("telemetry_run.csv")
for rec in tel.logs:
    print(f"[{rec.t:.3f}s] {rec.kind:<5} | {rec.name} -> {rec.payload}")