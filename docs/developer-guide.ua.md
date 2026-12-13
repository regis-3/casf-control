# Мануал розробника CASF Control

[Карта перетворень і зберігання стану](execution-table-visual.ua.html#map) · [Покрокова анімація PID → Gain](execution-table-visual.ua.html#animation)

Почніть зі схеми PID → Gain. Потім запустіть повний ThermalSil і простежте, коли сигнал переходить між доменами. Наприкінці завантажте ту саму скалярну таблицю в C із байтів `.csn`.

## 1. Складіть модель

| Сутність | Python | C |
| --- | --- | --- |
| Опис вузла в конфігурації | `NodeSpec` | Запис у `.csn` |
| Екземпляр вузла | `Node`, наприклад `PID` | `CsNode` і структура конкретного вузла, наприклад `CsPid` |
| Тип вузла, його порти й методи | Клас `PID` | `CsNodeType`, наприклад `cs_pid_type` |
| Вузол, який володіє дітьми | `Pipeline` | `CsPipeline` для дерева v1 |
| Розклад і адреси сигналів | `ExecutionTable` | `CsExecutionPlan` |
| Один виклик вузла в розкладі | `Instruction` | `CsInstruction` |
| Один запуск моделі | `ExecutionSession` з `TableExecutor` | `CsExecutionSession` і `cs_execution_session_step()` |

У моделі `Pipeline` визначає дітей і зв’язки. Наприклад, `pid.out → gain.in` належить батьківському `Pipeline`. Конкретний `PID` зберігає інтеграл, попередню похибку та похідну. `ExecutionSession` тримає значення сигналів і робочий стан CDC. [Python-вузли](../src/control_model/nodes.py) · [C-опис вузла](../runtime/cs_node.h) · [C-тип PID](../runtime/cs_pid.h).

```mermaid
flowchart LR
    JSON["JSON і NodeSpec"] --> P["Pipeline"]
    P --> PID["pid / PID зі станом"]
    P --> G["gain / Gain"]
    I["in.error"] --> PID
    PID -- "pid.out → gain.in" --> G
    G --> O["out.command"]
```

Запустіть приклад із кореня репозиторію після `python -m pip install -e .`.

```python
from control_model import ExecutionSession, Gain, PID, TableExecutor, load_pipeline

types = {"PID": PID, "Gain": Gain}
model = load_pipeline("config/examples/pid_gain/controller.json", resolve_type=types.get)
session = ExecutionSession(model)
executor = TableExecutor(session)
session.subscribe(lambda event: print(event["node"]) if event["kind"] == "node_step" else None)

assert executor.step({"error": 1.0}, dt=0.5) == {"command": 2.5}
assert executor.read_signal("PidGainController.pid.out") == 1.25
assert model.children["pid"].state.integral == 0.25
session.rewind(1)
assert model.children["pid"].state.integral == 0.125
session.export_c("build/pid_gain", "control")
```

Застосунок передає `resolve_type`, тому саме він вибирає типи, доступні для JSON. Компонентний тип з бібліотеки розгортається у вкладений `Pipeline`. Щоб побачити повну схему після розгортання, викличте `expanded_graph(model)`. [Завантаження конфігурації](../src/control_model/loader.py) · [JSON-приклад](../config/examples/pid_gain/controller.json).

## 2. Простежте формування таблиці

`build_pipeline_signal_graph(pipeline)` розкриває вкладені порти до імен сигналів та визначає ефективні `domain` і `unit` для кожного оператора. `build_tick_dag(signal_graph)` відокремлює залежності поточного такту від читань CDC і попередніх виходів `UnitDelay` та визначає порядок обчислення. Зріз `slice_unit()` використовує цей порядок і будує межові порти до призначення слотів.

`compile_pipeline(dag)` призначає слоти. Вхід `gain.in` посилається на той самий слот, у який пише `pid.out`. Зв’язок із CDC отримує окремий слот споживача. Списки індексів інструкцій за доменами спільні для Python, генерації C та `.csn` v4. Для візуалізації запущеної моделі використовуйте `expanded_graph(session.table.graph)`. [Розв’язання портів](../src/control_model/graph.py) · [Формування таблиці](../src/control_model/planning.py).

| Порядок | Вузол | Слоти на вході | Слот на виході |
| --- | --- | --- | --- |
| 0 | `PidGainController.pid` | 0 (`in.error`) | 1 (`PidGainController.pid.out`) |
| 1 | `PidGainController.gain` | 1 (`PidGainController.pid.out`) | 2 (`PidGainController.gain.out`) |

### Одна інструкція — один виклик вузла

`TableExecutor` виконує інструкції з `ExecutionTable`. У повному ThermalSil рядок `[14] ← temperature_state.step([13], dt)` означає, що інтегратор читає `net_heat.out` зі слота 13 і пише нову температуру в слот 14. Формула та внутрішній стан належать інтегратору.

`.csn` v4 передає таблицю цих викликів, домени, CDC, параметри й початковий стан. Завантажувач прив’язує інструкції до наданих прошивкою екземплярів вузлів. Цього достатньо, щоб замінювати схему або налаштування без перекомпіляції вже доступних операцій. До окремого байткоду формул повертаємося, якщо з’явиться вимога передавати **нову формулу** через SPI без перепрошивки. [Запис формату v4](../src/control_model/compiler/node_schema.py) · [Завантаження таблиці](../runtime/cs_schema_session.c).

У C рядок таблиці містить `node`, `path`, вхідні слоти й вихідний слот. Спільний `CsNodeType` визначає, який метод викликати. У `cs_pid.h` лежать типізовані `CsPidParams`, `CsPidState`, `CsPid` і декларація `extern const CsNodeType cs_pid_type`. Дескриптор визначено один раз у `cs_nodes.c`. [План і таблиця в C](../runtime/cs_pipeline.h) · [Операції C](../runtime/cs_nodes.c).

```c
#include "control_pipeline.h"

bool run_example(void) {
    const CsPortValue input = {.slot = CONTROL_IN_ERROR, .value = 1.0f};
    CsPortValue output = {.slot = CONTROL_OUT_COMMAND};
    return control_init() &&
           control_step_io(CONTROL_DOMAIN_DEFAULT, 0.5f, true, &input, 1, &output, 1) &&
           output.value == 2.5f;
}
```

`control_pipeline.c` містить статичну пам’ять та ініціалізатори моделі. Компілюйте його разом із файлами `.c` зі скопійованого `runtime/`. Для названого читання використовуйте `control_read_signal("PidGainController.pid.out", &value)`. `control_last_fault()` повертає причину збою і, де доступно, домен, шлях вузла та ім’я сигналу. [Генератор C](../src/control_model/compiler/c_exporter.py).

## 3. Виконайте один такт домену

**Момент виклику задає середовище.** Кадр від датчика, переривання, зовнішня команда або таймер дає подію застосунку. Застосунок вирішує, чи лише зберегти зразок, чи виконати такт одразу, і вибирає домен та його входи. Домен у плані визначає набір інструкцій і CDC для одного виклику.

```mermaid
flowchart LR
    E["IRQ, таймер або готовий кадр"] --> A["Застосунок або адаптер"]
    A --> S["За потреби зберегти зразок"]
    A -->|"Домен, входи, dt"| T["Один виклик step"]
    T --> C["Читання CDC → вузли → фіксація"]
```

`dt` — крок часу, який отримують вузли. Python приймає `dt=None`, у C цьому відповідає `has_dt=false`. В обох випадках ядро бере значення з конфігурації або використовує нуль, потім застосовує `min_dt` і `max_dt`. Від’ємний або нескінченний `dt` та NaN відхиляються. Якщо вхід відсутній у новому кадрі, ядро бере його останнє значення з успішного такту. Якщо потрібний вузлу вхід іще жодного разу не надійшов, такт завершується помилкою. [Python-такт](../src/control_model/execution.py) · [C-такт](../runtime/cs_pipeline.c).

```mermaid
flowchart TD
    A["Вибрати домен і перевірити dt та входи"] --> B["Підготувати сигнали й прочитати CDC"]
    B --> C["Виставити попередні виходи UnitDelay"]
    C --> D["Викликати вузли в порядку таблиці"]
    D --> E{"Усі результати дійсні?"}
    E -- "Так" --> F["Опублікувати сигнали, стан вузлів і записи CDC"]
    E -- "Ні" --> G["Зберегти попередній стан і повідомити причину"]
```

Python відновлює стан із checkpoint при винятку. C готує сигнали й стан CDC у статичних робочих буферах, а PID, Integrator та UnitDelay тримають новий стан у `pending`. FIFO-буфер C змінюється на запис лише після всіх перевірок. Невдалий такт зберігає попередні входи, виходи, стан вузлів і позицію читання FIFO. У Python `session.snapshot()` повертає повний знімок, а `restore()` та `rewind()` дають повернутися до попередніх значень. У скалярному C доступні номер такту, остання помилка й названі сигнали. [Тест відкату FIFO](../tests/test_config_loading.py).

У Python події одного виклику `step()` мають спільний `attempt_id`. Номер `tick` може повторитися після помилки або відновлення, але номер спроби продовжує зростати в межах сесії. Події `restored` та `rewound` позначають відновлення стану й містять номер відновленого такту.

Для звірки скалярної математики Python округлює операції вбудованих вузлів до `f32`. У хостовому C-тесті використовується `-ffp-contract=off`. Якщо збираєте той самий код для плати, вимкніть fast-math та згортання множення й додавання у FMA, щоб зберегти той самий порядок округлення.

## 4. Подивіться на синхронізацію в ThermalSil

`dag.dependencies` та `table.tick_dependencies` показують, звідки кожна інструкція бере свої входи. Залежності з `same_tick_outputs` задають порядок обчислень усередині такту. Входи моделі, читання CDC і попередні виходи `UnitDelay` доступні до виконання інструкцій. Наприкінці такту інструкції `UnitDelay` зберігають зразок для наступного такту. [Побудова залежностей](../src/control_model/planning.py).

У `plant_50hz` інструкція `ambient_delta` читає попередню температуру з виходу `held_temperature`. Обчислена температура йде назад у `held_temperature` і зберігається для наступного такту plant.

```mermaid
flowchart LR
    Prev["Попередня температура"] --> Delta["ambient_delta"]
    Delta --> Loss["loss"]
    Heat["heat"] --> Net["net_heat"]
    Loss --> Net
    Net --> Temp["temperature_state"]
    Temp --> Next["held_temperature зберігає наступний зразок"]
    Next -. "Наступний такт plant" .-> Prev
```

Між доменами петля замикається через буфери CDC. Кожен домен читає доступний зразок на початку свого такту.

```mermaid
flowchart LR
    IRQ["command_irq / зовнішня подія"] -->|"ZOH: ціль"| Ctrl["control_10hz / 100 мс"]
    Ctrl -->|"CDC unit_delay: heater"| Plant["plant_50hz / 20 мс"]
    Plant -->|"ZOH: температура"| Sensor["sensor_25hz / 40 мс"]
    Sensor -->|"ZOH: вимір"| Ctrl
```

| Канал | Коли споживач побачить новий зразок |
| --- | --- |
| `zoh` або `latch` | Після успішного такту виробника. Кожне наступне читання повертає останній зразок. |
| CDC `unit_delay` | Після початку **наступного такту виробника**. Для heater його виробником є контролер 10 Гц. |
| `fifo` | Під час читання споживач забирає найстаріший зразок. При переповненні витісняється найстаріший. Якщо черга порожня, видається останнє прочитане. |
| `pulse` | Після одного читання канал повертається до початкового значення. |

Наприклад, heater, який контролер обчислив при `t=0`, стає видимим для plant після наступного такту контролера при `t=100 мс`. Якщо домени готові одночасно, застосунок визначає, хто йде першим. Тест використовує порядок `command_irq → control_10hz → sensor_25hz → plant_50hz`. Окремий вузол `UnitDelay` усередині sensor працює за тактами самого sensor. [Конфігурація ThermalSil](../config/examples/thermal/thermal_sil.json) · [Розклад у тесті](../tests/test_config_loading.py).

У Python канал `heater` має спільний ID `ThermalSil:link:3:cdc`. Це `id` каналу в `expanded_graph()` і `channel_id` у маршруті `ExecutionTable` та подіях `cdc_write` і `cdc_read`. Візуалізація за цим ID знаходить один канал і окремо оновлює записане та прочитане значення за полем `kind`.

На межі `target_unit` файл схеми зберігає напрямок, порти, обидва домени й конфігурацію CDC. Канал усередині моделі виконує ядро. Канал між пристроями виконує адаптер застосунку за `boundary_cdc`.

## 5. Завантажте модель у C зі SPI

```python
from control_model import (
    Adder, Clamp, Gain, Integrator, PID, Subtractor, UnitDelay,
    export_node_schema, load_pipeline,
)

types = {cls.type_name: cls for cls in (Adder, Clamp, Gain, Integrator, PID, Subtractor, UnitDelay)}
source = "config/examples/thermal/thermal_sil.json"
thermal = load_pipeline(source, resolve_type=types.get)
export_node_schema(thermal, "build/thermal.csn")  # v4

controller = load_pipeline(source, resolve_type=types.get, target_unit="controller_mcu")
export_node_schema(controller, "build/controller.csn", table=True)  # v4 для зрізу
```

| Формат | Що приймає C | API |
| --- | --- | --- |
| v1 | Вкладене дерево ланцюжків PID → Gain | `cs_node_load()` |
| v2 | Скалярний граф із доменами та граничними CDC | `cs_node_graph_load()` |
| v3 | `TemperatureSample` з обома полями в одному зразку через ZOH | `cs_temperature_graph_load()` |
| v4 | Скалярну таблицю, домени, внутрішні й граничні CDC, параметри та початковий стан | `cs_schema_session_load()` |

Для v4 прошивка оголошує вузли та масиви `CsSchemaStorage`. Масив `CsNodeTarget` іде за доменами, а всередині кожного домену — у порядку інструкцій. Навіть один і той самий тип вузла може мати кілька окремих екземплярів. Завантажувач звіряє типи й розміри, перевіряє схему та зв’язує таблицю зі статичною пам’яттю. Після завантаження викликайте `cs_execution_session_step(&schema.execution, ...)`, той самий такт, який викликає згенерована C-оболонка. `cs_schema_session_port()` повертає слот вибраного зовнішнього порту за ім’ям. Щоб повернути початкові стани завантаженої v4-моделі, завантажте схему повторно. [Завантажувач і структура пам’яті](../runtime/cs_schema_session.h) · [Повний C-приклад із ThermalSil](../tests/test_config_loading.py).

```mermaid
flowchart LR
    P["ExecutionTable у Python"] --> W[".csn v4"]
    W --> SPI["Буфер байтів після SPI"]
    SPI --> L["cs_schema_session_load"]
    RAM["Статичні вузли, слоти та CDC"] --> L
    L --> S["CsExecutionSession"]
    S --> T["Один такт за викликом застосунку"]
```

Активна сесія посилається на рядки в буфері схеми. Поки вона працює, тримайте цей буфер незмінним. Для заміни активної моделі прийміть і завантажте нову схему в окремі буфер, об’єкти й таблиці, а тоді перемкніть сесію між тактами. Для v3 робочий SPI-зразок має 5 байтів, чотири байти little-endian `f32` і один байт `bool`. Застосунок може прийняти обидва поля одним кадром і передати їх у статичний типізований ZOH. [Формати та структурований приклад](model-serialization.ua.md).

На STM32 один task або головний цикл має володіти сесією. IRQ або DMA callback передає завершений кадр через чергу застосунку. Власник читає чергу, запускає домен і публікує виходи. Перевірка пріоритетів IRQ, гарантій FreeRTOS і часу такту на платі залишається задачею інтеграції. [Поточний TODO](TODO.ua.md).

## 6. Відтворіть перевірки

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Тест ThermalSil звіряє однакові значення після 516 тактів чотирьох доменів у Python, згенерованому C та C після завантаження `.csn`. Окремі тести перевіряють відкат FIFO після переповнення арифметики, відмову на NaN/Inf, а також передачу структурованого зразка через ZOH. Ці перевірки виконуються на хості. [Тести ThermalSil і FIFO](../tests/test_config_loading.py) · [Тест TemperatureSample](../tests/test_c_temperature_graph.py).
