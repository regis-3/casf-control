"""Application-defined structured ports moving one sample through a ZOH."""

from pathlib import Path

from control_model import Relay, StructType, encode_sample, load_pipeline

TEMPERATURE_SAMPLE = StructType("TemperatureSample", {"temperature": "f32", "valid": "bool"})


class TemperatureRelay(Relay):
    input_types = output_types = {"sample": TEMPERATURE_SAMPLE}


def main() -> None:
    path = Path(__file__).resolve().parents[1] / "config/examples/temperature_sample/sampling.json"
    model = load_pipeline(path, resolve_type={"Relay": TemperatureRelay}.get)
    session = model.start()
    sample = {"temperature": 25.5, "valid": True}
    session.step({"raw": sample}, domain="plant_50hz")
    assert session.step(domain="sensor_25hz") == {"measured": sample}
    print(encode_sample(TEMPERATURE_SAMPLE, sample).hex(" "))


if __name__ == "__main__":
    main()
