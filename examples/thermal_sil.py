"""Reconfigure a multirate thermal loop and rewind across a parameter update."""

from math import isclose
from pathlib import Path

from control_model import Clamp, Gain, Integrator, PID, Subtractor, UnitDelay, load_pipeline


def main() -> None:
    schema = Path(__file__).resolve().parents[1] / "config/examples/thermal/thermal_sil.yaml"
    types = {node.type_name: node for node in (Clamp, Gain, Integrator, PID, Subtractor, UnitDelay)}
    session = load_pipeline(schema, resolve_type=types.get).start(history_limit=4)
    session.step({"setpoint": 23.0}, domain="command_irq")
    session.step(domain="sensor_25hz")
    before = session.step(domain="control_10hz")["heater"]
    session.step({"ambient": 20.0}, domain="plant_50hz")
    checkpoint = session.snapshot()

    pid = "ThermalSil.controller.loop.pid"
    session.apply_config({f"{pid}.kp": 0.4, f"{pid}.ki": 0.0})
    after = session.step(domain="control_10hz")["heater"]
    integral = session.inspect(pid)["state"]["integral"]
    session.rewind(1)
    assert session.snapshot() == checkpoint
    replay = session.step(domain="control_10hz")["heater"]

    assert isclose(before, 0.912, abs_tol=1e-6)
    assert isclose(after, 0.412, abs_tol=1e-6)
    assert isclose(integral, 0.012, abs_tol=1e-6)
    assert isclose(replay, 0.924, abs_tol=1e-6)
    print(f"heater before={before:.3f}, after={after:.3f}, replay={replay:.3f}")


if __name__ == "__main__":
    main()
