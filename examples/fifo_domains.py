"""Share one FIFO sample between two consumers and run the slow domain separately."""

from control_model import Gain, Pipeline, UnitDelay, slice_domain


def build_model() -> Pipeline:
    model = Pipeline("Demo", ("command",), ("motor", "monitor", "previous"))
    model.domains = {"fast": {"dt": 0.01}, "slow": {"dt": 0.04}}

    controller = Gain("controller")
    controller.domain = "fast"
    model.add(controller, inputs={"in": "in.command"})

    drive = Pipeline("drive", ("command",), ("motor", "monitor", "previous"))
    drive.domain = "slow"
    drive.add(Gain("motor", k=2.0), inputs={"in": "in.command"})
    drive.add(Gain("monitor"), inputs={"in": "in.command"})
    drive.add(UnitDelay("held_motor", initial=0.0), inputs={"in": "motor.out"})
    drive.expose("motor", "motor.out")
    drive.expose("monitor", "monitor.out")
    drive.expose("previous", "held_motor.out")
    model.add(drive)

    model.connect("controller.out", "drive.command",
                  cdc={"type": "fifo", "capacity": 2, "domain": "slow"})
    for port in drive.output_ports:
        model.expose(port, f"drive.{port}")
    return model


def main() -> None:
    model = build_model()
    full = model.start()
    slow = slice_domain(model, "slow").start()
    for sample in (1.0, 2.0, 3.0):
        full.step({"command": sample}, domain="fast")
        slow.write_input("command", sample)

    assert slow.inspect("Demo:link:1")["state"]["buffer"] == [2.0, 3.0]
    for expected in ({"motor": 4.0, "monitor": 2.0, "previous": 0.0},
                     {"motor": 6.0, "monitor": 3.0, "previous": 4.0}):
        outputs = slow.step(domain="slow")
        assert outputs == full.step(domain="slow") == expected
        print(outputs)


if __name__ == "__main__":
    main()
