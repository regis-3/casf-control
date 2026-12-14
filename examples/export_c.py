"""Export the PID → Gain example as static C and a loadable .csn schema."""

from argparse import ArgumentParser
from pathlib import Path

from pid_gain import load_model

from control_model import export_node_schema


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path, default=Path("build/pid_gain"))
    output = parser.parse_args().output

    model = load_model()
    header, source = model.start().export_c(output, "control")
    schema = export_node_schema(model, output / "control.csn")
    for path in (header, source, schema):
        print(path)


if __name__ == "__main__":
    main()
