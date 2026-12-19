# Конфігурації моделей

- `library/controllers` — повторно використовувані контури керування.
  - `ClampedPI` використовує `PID` із `kd = 0` та обмеженням стану інтегратора.
  - `ParallelPI` складається з `Gain + Integrator + Adder` і не має цього обмеження.
- `library/plants` — моделі об’єктів для SIL.
- `library/sensors` — моделі датчиків для SIL.
- `examples/thermal/thermal_sil.yaml` — повна модель термокамери для SIL. Коментарі в YAML пояснюють час такту та передачу команди через CDC.
- `examples/thermal/thermal_controller_firmware.json` — один контролер для C-прошивки, без моделі камери.
- `examples/pid_gain/controller.json` — ланцюжок PID → Gain.
- `examples/temperature_sample/sampling.json` — структурований зразок через ZOH.
- `examples/energy/energy_meter.json` — незалежний приклад додавання нової моделі за мануалом; схема версії 1.

`load_pipeline(path, resolve_type=types.get)` будує модель із JSON або YAML (`.yaml` та `.yml`). Складені вузли можуть посилатися на схеми в обох форматах. `save_model()` експортує розгорнуту модель у JSON. Для `EnergyMeter` застосунок передає `types = {"Integrator": Integrator, "Gain": Gain}`. `expanded_graph(model)` показує повну ієрархію та CDC-зв’язки для візуалізації. [Мануал розробника](../docs/developer-guide.ua.md) · [Приклади завантаження й експорту](../docs/model-serialization.ua.md).

У ThermalSil застосунок викликає `command_irq`, `control_10hz`, `sensor_25hz` і `plant_50hz`. Зв’язок `controller.heater → plant.heater` має ID `ThermalSil:link:3`. Його `unit_delay` робить команду доступною камері на початку наступного такту контролера. Вихід моделі `heater` показує команду контролера в поточному такті. [Демо ThermalSil](../examples/thermal_sil.py).
