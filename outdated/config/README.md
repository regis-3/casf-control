# Конфігурації моделей

- `library/controllers` — повторно використовувані контури керування.
  - `ClampedPI` використовує атомарний `PID_Basic` з обмеженням стану інтегратора.
  - `ParallelPI` складається з `Gain + Integrator + Adder` і не має цього обмеження.
- `library/plants` — моделі об’єктів для SIL.
- `library/sensors` — моделі датчиків для SIL.
- `examples/thermal/thermal_sil.json` — повна модель термокамери для SIL.
- `examples/thermal/thermal_controller_firmware.json` — один контролер для C-прошивки, без моделі камери.
- `examples/energy/energy_meter.json` — незалежний приклад додавання нової моделі за мануалом; схема версії 1.
- `scenarios/thermal_quick.json` — коротка явна послідовність тактів для CLI `run` з очікуваними значеннями сигналів.
- `scenarios/thermal_reconfigure.json` — SIL-сценарій із окремою зміною `kp`/`ki` між тактами й перевіркою виходу.
- `scenarios/energy_meter_quick.json` — сценарій версії 1 для лічильника енергії з п’ятьма перевірками.
- `local/gimbal` — локальна копія історичних конфігурацій гімбала. Каталог ігнорується Git і не входить до активного прикладу.

`SchemaCompiler` читає JSON із явно переданих каталогів. Для термокамери передайте `library` і `examples/thermal/` або скористайтеся `../outdated/examples`.

Формат очікувань описано в [частині мануалу про CLI](../../docs/manual/ua/manual-cli.ua.md).
Формат схем описано в [частині про модель](../../docs/manual/ua/manual-model.ua.md).
