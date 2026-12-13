import re


def parse_ioc_pins(ioc_path: str) -> dict:
    """Витягує конфігурацію пінів із файлу проєкту STM32CubeMX (.ioc)."""
    pins = {}
    with open(ioc_path, "r", encoding="utf-8") as f:
        for line in f:
            match = re.match(r"^P([A-K])(\d+)\.Signal=(.+)$", line.strip())
            if match:
                port_letter, pin_num, signal = match.groups()
                pin_id = f"P{port_letter}{pin_num}"
                pins[signal.lower()] = {
                    "dir": "OUT" if "SCK" in signal or "MOSI" in signal else "IN",
                    "pin": {
                        "port": f"GPIO{port_letter}",
                        "pin": int(pin_num),
                        "mode": "ALT_FUNC",
                    },
                }
    return pins
