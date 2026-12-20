# Формати моделі та інтеграція C

[English version](model-serialization.md) · [Посібник користувача](user-guide.ua.md) · [Посібник розробника](developer-guide.ua.md)

## Опис JSON та YAML і знімки

`load_pipeline()` читає JSON і YAML (`.yaml` або `.yml`) через той самий декодер схеми. Модель і її складені типи можуть використовувати різні вхідні формати. Для кожної моделі достатньо одного джерела. У [ThermalSil](../config/examples/thermal/thermal_sil.yaml) це YAML із коментарями. Експорт зберігає дані схеми в JSON. Коментарі лишаються у вихідному YAML.

`serialize_model(pipeline)` створює документ `casf-model` версії `1` з розгорнутою ієрархією, початковими станами, параметрами, доменами, портами, зв’язками та CDC. Для завантаження застосунок передає функцію `resolve_type(name)`, яка повертає клас вузла або `None` для невідомого імені. Порядок портів визначає порядок аргументів операції.

```python
from casf_control import (
    Clamp, Gain, Integrator, PID, Subtractor, UnitDelay,
    deserialize_model, load_pipeline, save_model, serialize_model,
)

types = {cls.type_name: cls for cls in (Clamp, Gain, Integrator, PID, Subtractor, UnitDelay)}
model = load_pipeline("config/examples/thermal/thermal_sil.yaml", resolve_type=types.get)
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

Для читабельних схем групу зв’язків можна записати двома явними масивами
endpoint-ів. Елементи з’єднуються попарно за порядком:

```json
{
  "from": ["in.yaw", "in.pitch"],
  "to": ["controller.yaw", "controller.pitch"]
}
```

Це еквівалентно shorthand-формі нижче, але краще показує відповідність
сигналів:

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

Це фрагмент схеми. `ZOH` тримає весь зразок в одному каналі. У знімку сигнал теж зберігається цілим, а `read_signal()` читає окреме поле за повним шляхом. Якщо `cdc.init` пропущено, скалярні поля починаються з нуля або `false` відповідно до типу.

```python
from casf_control import Relay, StructType, load_pipeline

sample_type = StructType("TemperatureSample", {"temperature": "f32", "valid": "bool"})


class TemperatureRelay(Relay):
    input_types = output_types = {"sample": sample_type}


types = {"Relay": TemperatureRelay}
schema = "config/examples/temperature_sample/sampling.json"
session = load_pipeline(schema, resolve_type=types.get).start()
sample = {"temperature": 24.0, "valid": True}
session.step({"raw": sample}, domain="plant_50hz")
assert session.step(domain="sensor_25hz")["measured"] == sample
assert session.read_signal("TemperatureSampling.sensor.sample.valid") is True
```

`ExecutionSession.snapshot()` зберігає поточні параметри, стани вузлів, канали, сигнали й номер такту. `serialize_model()` записує розгорнутий опис і початковий стан, заданий для моделі. Під час відновлення конкретного запуску потрібен знімок сесії. Для обміну такими знімками між процесами потрібно узгодити версію пакета й ідентичність моделі.

## Статичний C

`session.export_c(output, symbol)` створює заголовок, джерело моделі й копію переносного рантайму. Збирайте модель разом із `cs_execution.c`, `cs_cdc.c`, `cs_operators.c` та `cs_value.c` або підключайте встановлену `libcasf_control.a`. Артефакт C версії 14 перевіряється з `CS_C_ARTIFACT_VERSION`; після зміни версії перегенеруйте модельний C-код. Згенерований заголовок містить ідентифікатори доменів, слоти портів, константи `*_TYPE_IN_*` та `*_TYPE_OUT_*`, індекси параметрів і функції сесії. [Хостова програма](../examples/pid_gain_host.c) · [Збирання з вихідних файлів](user-guide.ua.md#5-згенеруйте-й-запустіть-c) · [Встановлення рантайму](../README.ua.md#запустіть-модель).

Обидва формати C підтримують `f32`, `f64`, `i32`, `u32`, `bool` і плоскі структури до 10 скалярних полів і 24 упакованих байтів. Тип порту в C фіксує тип і позицію кожного поля. Імена полів і перевірка іменованих типів належать моделі Python. Арифметичні оператори й PID працюють із `f32`. `Relay` копіює зразок оголошеного типу без перетворення. Кожен слот і запис FIFO зберігає один `CsValue` за значенням.

## Завантаження в C

`export_node_schema(model, "build/model.csn")` створює типізовану таблицю `.csn` v7 з іменами та індексами параметрів. Прошивка резервує `CsFloatField` та масив вказівників на імена в `CsSchemaStorage.config`, `config_names` і `config_capacity`. Завантажувач зв’язує параметри зі статичними вузлами через `CsNodeSchema.parameter`; `cs_execution_session_apply_config()` тоді працює для завантаженої моделі так само, як для статичного C. Завантажувач приймає лише v7.

У [демо завантаження з файла](../examples/pid_gain_csn_host.c) є два цільові вузли в порядку PID → Gain, три слоти й один домен. З кореня репозиторію зберіть демо й передайте шлях до згенерованого файла.

```bash
python3 examples/export_c.py
cc -std=c11 -ffp-contract=off -I c_runtime examples/pid_gain_csn_host.c \
  c_runtime/cs_execution.c c_runtime/cs_cdc.c c_runtime/cs_operators.c \
  c_runtime/cs_node_schema.c c_runtime/cs_value.c -lm -o build/pid_gain/pid_gain_csn
./build/pid_gain/pid_gain_csn build/pid_gain/control.csn
```

Обидва демо C виводять `command=2.5`. Передавайте цільові вузли в порядку доменів і порядку виконання. Початкові параметри вузлів завантажувач бере з файла. Таблиця пакетного оновлення параметрів створюється для статичного експорту.

| У прошивці | Скалярний PID → Gain | Структурований TemperatureSample |
| --- | --- | --- |
| Тип слота | `CS_VALUE_F32` | `SAMPLING_TYPE_IN_RAW` |
| Значення входу | `cs_f32(error)` | `cs_value_decode(…)` |
| Дескриптор виконання | `CsPidType`, `CsGainType` | `CsRelayType` |
| Дескриптор завантаження | `CsPidSchema`, `CsGainSchema` | `CsRelaySchema` |
| Перевірка | [Завантаження моделі й заміна параметрів](../tests/test_c_node_table.py) | [Структуровані порти, ZOH і SPI-зразки](../tests/test_c_temperature_graph.py) |

Номери портів і доменів можна отримати за допомогою `cs_schema_session_port()` і `cs_schema_session_domain()`. Для перелічення сигналів використовуйте `cs_execution_session_signal_count()` та `cs_execution_session_signal_info()`; індекс відповідає слоту, а ім’я і тип повертаються з плану. `cs_execution_session_config_count()` та `cs_execution_session_config_info()` повертають шлях, поточне значення й ознаку невід’ємного параметра. Імена позичені з пам’яті схеми/плану й чинні протягом їхнього часу життя. Оновлюйте параметри між тактами через `cs_execution_session_apply_config()` із цими індексами.

`export_manifest(model, path)` записує JSON `casf-control-manifest` версії 1: fingerprint моделі, домени, типізовані порти й сигнали, producer/consumer домени сигналів, параметри та маршрути CDC. Його слід розгортати разом із відповідним C-артефактом або `.csn`. Fingerprint змінюється при зміні серіалізованої моделі; runtime має відхиляти команди, прив’язані до іншого fingerprint.

Для цього формату передачі використовуйте `encode_sample(dtype, sample)` у Python і `cs_value_decode(port_type, bytes, length, &sample)` у C. Приклад температури пакує чотири байти `f32` у little-endian і один байт `bool`. Декодер перевіряє точну довжину, скінченність дійсних значень і байт `bool` зі значенням `0` або `1`. Щоб прочитати поле структури за індексом, викликайте `cs_value_field(&sample, index, &field)`.

### Структура .csn v7

Заголовок `CSN\x07` продовжують імена моделі й одиниці розгортання та шість лічильників `u16`: домени, входи, виходи, вузли, слоти, канали. Далі йдуть блоки доменів, граничних каналів, виходів, імен/типів слотів і внутрішніх каналів. Блок параметрів починається з кількості записів `u16`; кожен запис містить повний шлях, індекс вузла `u16`, ім’я поля й прапорець обмеження. Наприкінці йдуть вузли в порядку виконання за доменами. Усі довжини блоків і числові поля little-endian. Завантажувач приймає тільки v7.

Код типу слота має формат `u32`. Коди скалярів мають значення `1` для `f32`, `2` для `f64`, `3` для `i32`, `4` для `u32` і `5` для `bool`. Код структури встановлює біт 31 і містить коди полів трьохбітними групами від молодшого біта. Запис CDC містить `link_id`, режим, слоти, домени, місткість і початковий зразок у вигляді коду типу та байтів значення. Для зовнішнього входу код домену джерела має значення `65535`. [Кодер](../src/casf_control/compiler/node_schema.py) · [Декодер](../c_runtime/cs_node_schema.c).
