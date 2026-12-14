"""Run one operator as an independent execution session."""

from control_model import Gain


def main() -> None:
    session = Gain("scale", k=2.0).start()
    result = session.step({"in": 3.0})
    assert result == {"out": 6.0}
    print(result)


if __name__ == "__main__":
    main()
