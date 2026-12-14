"""Load a JSON model and replay a tick from a checkpoint."""

from pathlib import Path

from control_model import Gain, PID, Pipeline, load_pipeline


def load_model() -> Pipeline:
    schema = Path(__file__).resolve().parents[1] / "config/examples/pid_gain/controller.json"
    return load_pipeline(schema, resolve_type={"PID": PID, "Gain": Gain}.get)


def main() -> None:
    session = load_model().start(history_limit=3)
    first = session.step({"error": 1.0}, dt=0.5)
    checkpoint = session.snapshot()
    second = session.step({"error": 0.5}, dt=0.5)
    assert (first, second) == ({"command": 2.5}, {"command": 1.25})
    session.restore(checkpoint)
    assert session.step({"error": 0.5}, dt=0.5) == second
    print(f"first={first['command']:.2f}, replay={second['command']:.2f}")


if __name__ == "__main__":
    main()
