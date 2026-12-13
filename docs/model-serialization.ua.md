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

Це фрагмент схеми. `ZOH` тримає весь зразок в одному каналі. У snapshot сигнал теж зберігається цілим, а `executor.read_signal("thermal.sensor.sample.valid")` повертає окреме поле за повним шляхом. Переносна схема `.csn` версії 3 підтримує `TemperatureSample` через ZOH.

`ExecutionSession.snapshot()` зберігає поточні стани вузлів, каналів і сигналів окремо. `serialize_model()` після такту інтегратора так само містить початковий стан. Python-виконавець виконує один явно вибраний домен за такт і відновлює CDC-черги разом із вузлами. Перенесення живого запуску між процесами потребує окремого версійованого пакета snapshot із перевіркою хешу моделі.

У JSON вузол має `id`, `type`, параметри й початковий стан. Під час експорту C Jinja створює статичні екземпляри вузлів. У рядку `CsInstruction` є вказівник на вузол, шлях вузла та номери слотів його входів і виходу. Виконавець бере метод із `CsNodeType`. C-артефакт версії 9 потрібно збирати з відповідним `runtime/`. Для повного багатодоменного ThermalSil `.csn` v4 завантажує той самий табличний план у надану прошивкою пам’ять. [Мануал розробника](developer-guide.ua.md).

## Дерево PID і Gain у C

`export_node_schema(model, "build/pid_gain.csn")` записує лише байти конфігурації. Схему можна вбудувати як масив байтів або прийняти через SPI. Формат підтримує ланцюжки PID і Gain з одним входом та виходом `f32`, зокрема у вкладених `Pipeline`. [Повний Python-приклад](../README.ua.md#ядро).

Приклад коду прошивки для `config/examples/pid_gain/controller.json`.

```c
#include "cs_nodes.h"

#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))

static CsNode controller;
static CsGain gain;
static CsPid pid;
static CsNode *children[2];

bool load_controller(const uint8_t *data, size_t length) {
    const CsNodeTarget targets[] = {
        {.node = &controller, .type = &cs_pipeline_node_type, .size = sizeof controller,
         .children = children, .child_capacity = ARRAY_SIZE(children)},
        {.node = &gain.node, .type = &cs_gain_type, .size = sizeof gain},
        {.node = &pid.node, .type = &cs_pid_type, .size = sizeof pid},
    };
    return cs_node_load(data, length, targets, ARRAY_SIZE(targets)) != NULL;
}

bool step_controller(float error, float dt, float *command) {
    return cs_node_step(&controller, error, dt, command);
}
```

Зберіть `cs_node.c`, `cs_node_load.c`, `cs_nodes.c` і `cs_pid.c` із `../runtime`. Масив `targets` іде в порядку обходу схеми від кореня. У прикладі `gain` записаний перед `pid`, а порядок виконання `pid → gain` закодовано у зв’язках. Завантаження виконуйте між тактами. Активне дерево посилається в буфер схеми за іменами й зв’язками, тому наступний пакет SPI приймайте в окремий буфер, доки нова схема не пройде перевірку.

Формат `.csn` версії 1 починається з `43 53 4E 01` у шістнадцятковому записі. Кожен запис вузла містить чотири UTF-8 рядки з кінцевим NUL (`id`, `type`, `input`, `output`), блок параметрів, блок початкового стану та однобайтову кількість дітей. Кожен блок значень починається з довжини в байтах (`u16` little-endian) і містить пари `ім’я з NUL` та `IEEE 754 binary32` little-endian. Для `Pipeline` далі йдуть байти зв’язків і записи дітей у тому ж форматі. Байти зв’язків задають ціль для кожного джерела за індексом дитини. Індекс, рівний кількості дітей, позначає зовнішній вхід як джерело та зовнішній вихід як ціль. У прикладі два дочірні вузли `gain`, `pid`, тож масив зв’язків — `[2, 0, 1]`.

## Зріз ThermalSil для controller_mcu

`target_unit` залишає оператори вибраного пристрою та підключає сигнали з інших пристроїв до зовнішніх портів. Зріз розгортає залишені оператори в один `Pipeline`, а `boundary_cdc` зберігає оригінальні шляхи кінців зв’язку, його локальний порт, обидва домени, тип зразка та конфігурацію каналу. Ці ж записи доступні в `expanded_graph(model)` і серіалізуються в JSON.

```python
from control_model import (
    Clamp, Gain, Integrator, PID, Subtractor, UnitDelay,
    export_node_schema, load_pipeline,
)

types = {cls.type_name: cls for cls in (Clamp, Gain, Integrator, PID, Subtractor, UnitDelay)}
controller = load_pipeline(
    "config/examples/thermal/thermal_sil.json",
    resolve_type=types.get,
    target_unit="controller_mcu",
)
export_node_schema(controller, "build/thermal_controller.csn")
```

| Порт MCU | Напрям | Домен виробника → домен споживача | CDC |
| --- | --- | --- | --- |
| `target` | Вхід | `command_irq` → `control_10hz` | ZOH, початкове `22.0` |
| `measurement` | Вхід | `sensor_25hz` → `control_10hz` | ZOH, початкове `22.0` |
| `heater` | Вихід | `control_10hz` → `plant_50hz` | Unit delay, початкове `0.0` |

Завантажувач `cs_node_graph_load()` читає `.csn` версії 2 з буфера SPI. Вузли, масив дітей і робочу пам’ять викликів надає прошивка.

```c
#include "cs_node_graph.h"
#include "cs_nodes.h"

#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))

static CsNode root;
static CsNode error_node;
static CsPid pid;
static CsClamp limit;
static CsNode *children[3];
static CsGraphCall calls[3];
static CsNodeGraph graph;

bool load_thermal_controller(const uint8_t *data, size_t length) {
    const CsNodeTarget targets[] = {
        {.node = &root, .type = &cs_pipeline_node_type, .size = sizeof root,
         .children = children, .child_capacity = ARRAY_SIZE(children)},
        {.node = &error_node, .type = &cs_subtractor_type, .size = sizeof error_node},
        {.node = &pid.node, .type = &cs_pid_type, .size = sizeof pid},
        {.node = &limit.node, .type = &cs_clamp_type, .size = sizeof limit},
    };
    return cs_node_graph_load(&graph, data, length, targets, ARRAY_SIZE(targets),
                              calls, ARRAY_SIZE(calls));
}

bool step_thermal_controller(uint16_t control_domain, float target, float measurement,
                             float *heater) {
    const float inputs[] = {target, measurement};
    return cs_node_graph_step(&graph, control_domain, 0.0f, false,
                              inputs, ARRAY_SIZE(inputs), heater, 1);
}
```

`cs_graph_read_domain()` читає назву, режим і межі `dt`. У цій схемі `control_10hz` має індекс `1` і типове `dt = 0.1` с. `cs_node_graph_port()` дає імена портів за індексом. Через `cs_graph_read_boundary()` адаптер отримує індекси порту й обох доменів, режим, початковий зразок та місткість FIFO. Два вхідні ZOH дають останнє прийняте значення на кожному такті контролера. Для `heater` адаптер робить попередню команду видимою на початку наступного такту **виробника** і зберігає результат поточного успішного такту як наступне значення. Розклад тактів і передачу зразків забезпечує застосунок.

Версія 2 містить заголовок `43 53 4E 02`, ідентифікатори моделі й пристрою, чотири числа `u16` (кількість доменів, входів, виходів і викликів), блоки доменів, boundary CDC та портів, а далі впорядковані записи викликів. Записи посилаються на домени й сигнали за індексами. Числа зберігаються в little-endian, а імена — у UTF-8 з кінцевим NUL. Підтримуються `Subtractor`, `PID`, `Clamp` і `Gain` з портами `f32`. Внутрішні CDC в Python-зрізі зберігаються; експорт таких зрізів у `.csn` лишається окремою роботою.

## TemperatureSample через SPI

Приклад `config/examples/temperature_sample/sampling.json` з’єднує `plant` на 50 Гц і `sensor` на 25 Гц. Обидва порти мають тип `TemperatureSample`. Повна схема містить внутрішній ZOH. У зрізі `receiver` цей канал стає вхідним ZOH порту `sample`.

```python
from control_model import Node, StructType, encode_temperature_sample, export_node_schema, load_pipeline

sample_type = StructType("TemperatureSample", {"temperature": "f32", "valid": "bool"})

class Relay(Node):
    type_name = "Relay"
    input_ports = output_ports = ("sample",)
    input_types = output_types = {"sample": sample_type}

    def step(self, sample, *, dt):
        return sample

receiver = load_pipeline(
    "config/examples/temperature_sample/sampling.json",
    resolve_type={"Relay": Relay}.get,
    target_unit="receiver",
)
export_node_schema(receiver, "build/temperature_receiver.csn")

# Окремий робочий SPI-пакет після завантаження схеми.
frame = encode_temperature_sample({"temperature": 24.5, "valid": True})
```

Через SPI передаються два види даних. Файл `.csn` задає граф, опис полів, домени та початковий зразок ZOH `{temperature: 22.0, valid: false}`. Кожен наступний пакет зразка для порту `sample` містить 5 байтів: 4 байти `temperature` у little-endian IEEE 754 binary32 та один байт `valid` зі значенням 0 або 1. Застосунок передає завантажувачу довжину схеми та визначає межі пакетів SPI.

```c
#include "cs_temperature_graph.h"

#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))

static CsTemperatureSample signals[2], pending[2];
static CsTemperatureCall calls[1];
static CsTemperatureChannel channels[1];
static CsTemperatureGraph receiver = {
    .signals = signals, .pending = pending, .signal_capacity = ARRAY_SIZE(signals),
    .calls = calls, .call_capacity = ARRAY_SIZE(calls),
    .channels = channels, .channel_capacity = ARRAY_SIZE(channels),
};

static bool relay(const void *context, const CsTemperatureSample *input,
                  float dt, CsTemperatureSample *output) {
    (void)context;
    (void)dt;
    *output = *input;
    return true;
}

bool install_receiver(const uint8_t *schema, size_t length) {
    const CsTemperatureTarget targets[] = {{.type = "Relay", .step = relay}};
    return cs_temperature_graph_load(&receiver, schema, length, targets, ARRAY_SIZE(targets));
}

bool on_spi_sample(const uint8_t *frame, size_t length) {
    return cs_temperature_graph_receive(&receiver, "sample", frame, length);
}

bool sensor_tick(CsTemperatureSample *measured) {
    return cs_temperature_graph_step(&receiver, 1, 0.04f) &&
           cs_temperature_graph_output(&receiver, "measured", measured);
}
```

У цій схемі `sensor_25hz` має індекс 1. `on_spi_sample()` викликається власником моделі після отримання повного кадру. Декодер перевіряє довжину, скінченність температури й значення прапорця, потім одним присвоєнням оновлює `channels[0].held`. Наступний такт датчика копіює обидва поля в один логічний слот. Якщо новий кадр не пройшов перевірку, ZOH тримає попередню пару. Буфер робочого SPI-кадру можна повторно використовувати після виклику, а байти активної схеми мають лишатися доступними й незмінними до наступного успішного завантаження.

Зберіть `cs_temperature_graph.c`, `cs_node_graph.c` і `cs_node.c`. Формат із заголовком `43 53 4E 03` охоплює графи з портами `TemperatureSample`, одноаргументними C-обробниками та ZOH. Скалярні графи продовжують використовувати формати 1 і 2.
