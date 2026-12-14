# Передача моделі в JSON

`serialize_model(pipeline)` створює документ `casf-model` версії `1` з розгорнутою ієрархією, початковими станами, параметрами, доменами, портами, зв’язками та CDC. Для завантаження застосунок передає функцію `resolve_type(name)`, яка повертає клас вузла або `None` для невідомого імені. Порядок портів визначає порядок аргументів операції.

```python
from control_model import (
    Clamp, Gain, Integrator, PID, Subtractor, UnitDelay,
    deserialize_model, load_pipeline, save_model, serialize_model,
)

types = {cls.type_name: cls for cls in (Clamp, Gain, Integrator, PID, Subtractor, UnitDelay)}
model = load_pipeline("config/examples/thermal/thermal_sil.json", resolve_type=types.get)
payload = serialize_model(model).encode("utf-8")
received = deserialize_model(payload, resolve_type=types.get)
save_model(model, "model.json")
received_from_file = load_pipeline("model.json", resolve_type=types.get)
```

Фрагмент документа з двома CDC-зв'язками:

```json
{
  "format": "casf-model",
  "version": 1,
  "model": {
    "id": "ThermalSil",
    "links": [
      {"from": "command.out", "to": "controller.target",
       "cdc": {"type": "zoh", "init": 22.0}},
      {"from": "controller.heater", "to": "plant.heater",
       "cdc": {"type": "unit_delay", "init": 0.0}}
    ]
  }
}
```

Це скорочений фрагмент: справжній `model` також містить порти, дочірні вузли, параметри та решту зв'язків. CDC є **властивістю зв'язку**; `expanded_graph()` окремо показує його як канал для візуалізації. Його робочий стан і черга не входять до документа моделі.

Python підтримує порти `f32`, `f64`, `i32`, `u32` і `bool`. На обох кінцях зв'язку тип має збігатися, а значення `cdc.init` має відповідати цьому типу. Якщо `init` пропущено, канал починає з нуля відповідного числового типу або `false` для `bool`.

### Групи портів

```json
{
  "from": "ctrl.[cmd_yaw, cmd_pitch]",
  "to": "plant.[cmd_yaw, cmd_pitch]",
  "cdc": {"type": "unit_delay", "init": 0.0}
}
```

Декодер з’єднує порти попарно за порядком у списках. Кількість портів з обох боків має збігатися. У цьому прикладі утворюються два зв’язки, кожен зі своєю затримкою `unit_delay`. `serialize_model()` записує їх окремими рядками в `links`.

### Структурований зразок у Python

Один порт може мати іменований тип із кількома скалярними полями. У JSON тип описується в `types` і вказується на портах за іменем. Вузол застосунку оголошує такий порт у `input_types` або `output_types` через `StructType("TemperatureSample", {"temperature": "f32", "valid": "bool"})`.

```json
{
  "types": {"TemperatureSample": {"temperature": "f32", "valid": "bool"}},
  "in": {"sample": "TemperatureSample"},
  "links": [
    {"from": "plant.sample", "to": "sensor.sample",
     "cdc": {"type": "zoh", "init": {"temperature": 22.0, "valid": false}}}
  ]
}
```

Це фрагмент схеми. `ZOH` тримає весь зразок в одному каналі. У snapshot сигнал теж зберігається цілим, а `session.read_signal("thermal.sensor.sample.valid")` повертає окреме поле за повним шляхом. Типізована схема `.csn` v5 підтримує `TemperatureSample` через ZOH.

`ExecutionSession.snapshot()` зберігає поточні стани вузлів, каналів і сигналів окремо. `serialize_model()` після такту інтегратора так само містить початковий стан. Python-виконавець виконує один явно вибраний домен за такт і відновлює CDC-черги разом із вузлами. Перенесення живого запуску між процесами потребує окремого версійованого пакета snapshot із перевіркою хешу моделі.

## Завантаження в C

`export_node_schema(model, "build/model.csn")` створює типізовану таблицю `.csn` v5. Для завантаження прошивка підключає `cs_node_schema.h`, виділяє `CsSchemaStorage` і передає масив `CsNodeTarget` до `cs_schema_session_load()`. Згенерований C і завантажена таблиця працюють через той самий `CsExecutionSession`.

| У прошивці | Скалярний PID → Gain | Структурований TemperatureSample |
| --- | --- | --- |
| Тип слота | `CS_VALUE_F32` | `CS_VALUE_TEMPERATURE` |
| Значення входу | `cs_f32(error)` | `cs_temperature(sample)` |
| Дескриптор виконання | `CsPidType`, `CsGainType` | `CsTemperatureRelayType` |
| Дескриптор завантаження | `CsPidSchema`, `CsGainSchema` | `CsTemperatureRelaySchema` |
| Перевірка | [Завантаження моделі й заміна параметрів](../tests/test_c_node_table.py) | [Структуровані порти, ZOH і SPI-зразки](../tests/test_c_temperature_graph.py) |

Номери портів і доменів можна отримати за допомогою `cs_schema_session_port()` і `cs_schema_session_domain()`. Для звичайних входів передавайте `CsPortValue` у `cs_execution_session_step()`. Для моделі з FIFO на зовнішньому вході подавайте окремі зразки через `cs_execution_session_set_input()` між тактами. Буфер схеми та пам’ять сесії мають існувати до завершення запуску. Для заміни чинної схеми використовуйте окрему пам’ять і окремі екземпляри вузлів. Щоб повернути початковий стан завантажених вузлів, завантажте їхню схему повторно.

Для `TemperatureSample` SPI-зразок складається з чотирьох байтів `f32` little-endian і одного байта `valid` зі значенням `0` або `1`. `encode_temperature_sample()` записує кадр у Python, а `cs_temperature_sample_decode()` перевіряє довжину, скінченність температури й ознаку валідності в C. У слотах і CDC обидва поля переходять разом.

### Структура .csn v5

Заголовок `CSN\x05` продовжують імена моделі й одиниці розгортання та шість лічильників `u16`: домени, входи, виходи, вузли, слоти, канали. Далі йдуть блоки доменів, граничних каналів, виходів, імен і типів слотів та внутрішніх каналів. Наприкінці записані вузли в порядку виконання за доменами. Імена закінчуються NUL, а довжини блоків і числові поля записані little-endian.

Слот має код типу `1` для `f32` або `2` для `TemperatureSample`. Запис CDC містить `link_id`, режим, слоти, домени, місткість і типізований початковий зразок. Для запису через зовнішній вхід поле домену `from` має значення `65535`. Валідація зв’язує ці записи зі статичною пам’яттю й перевіряє, що кінці зв’язку мають однаковий тип. [Кодер](../src/control_model/compiler/node_schema.py) · [Декодер](../c_runtime/cs_node_schema.c).
