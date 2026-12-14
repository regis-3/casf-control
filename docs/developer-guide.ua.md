# Посібник розробника casf_control

[English version](developer-guide.md) · [Архітектура](architecture.ua.md) · [Посібник користувача](user-guide.ua.md) · [Інтерактивний приклад PID → Gain](execution-table-visual.ua.html) · [Формати моделі та C](model-serialization.ua.md)

**`TickDag` визначає, які сигнали мають бути готові перед викликом вузла. `ExecutionTable` задає конкретні дії, номери слотів і порядок виконання для вибраного домену.**

| Крок | Що з’являється | Де в коді |
| --- | --- | --- |
| Прочитати й зібрати | `Pipeline` з ієрархією, типами портів і зв’язками | [Декодер](../src/casf_control/serialization/schema_format.py), [збірка](../src/casf_control/graph/builder.py) |
| Розв’язати посилання | `ResolvedPipeline` з повними шляхами, фактичними сигналами, доменами й маршрутами CDC | [Resolver](../src/casf_control/graph/resolver.py) |
| Визначити залежності такту | `TickDag` з порядком викликів і категоріями входів | [Планування](../src/casf_control/graph/planning.py) |
| Призначити слоти й записати дії | `ExecutionTable` з плоским списком інструкцій та їхніми індексами для кожного домену | [Моделі плану](../src/casf_control/models/execution.py) |
| Запустити такти | `ExecutionSession` з поточними сигналами, чергами, знімками й подіями | [Виконання](../src/casf_control/runtime/execution.py) |

## Приклад controller FIFO drive

Відкрийте [приклад FIFO](../examples/fifo_domains.py) і виконайте наведені фрагменти в одному Python-процесі з кореня репозиторію. `motor` множить команду на два, `monitor` повторює команду, а `held_motor` видає попередній вихід `motor`.

```python
from casf_control import build_tick_dag, compile_pipeline, resolve_pipeline, slice_domain
from examples.fifo_domains import build_model

model = build_model()
```

## Від файла схеми до дерева

[Завантажувач](../src/casf_control/serialization/loader.py) знаходить і читає схеми JSON та YAML. Спільний [декодер](../src/casf_control/serialization/schema_format.py) перевіряє поля й розгортає списки портів, а [builder](../src/casf_control/graph/builder.py) створює дерево `Pipeline`. Тип композита може посилатися на схему в будь-якому з двох вхідних форматів. Листові типи визначає функція `resolve_type` застосунку. `params` вузла задає аргументи оператора, а `state_init` — початкові значення стану. Для перевизначення всередині композита використовують шлях на кшталт `loop.pid.kp`.

Порт композита — іменована точка підключення. Прямі з’єднання крізь нього можуть посилатися на той самий сигнал. Оператор отримує зразки в порядку оголошених портів. Власник `Pipeline` задає ієрархію, типи та зв’язки. Після прив’язки до сесії дерево запускається через плоску таблицю.

## Що видно в ResolvedPipeline

У дереві зберігається `Demo.drive` з портом `command` і дочірніми вузлами. Розв’язання простежує зв’язок через цей порт до `motor.in` і `monitor.in`. Обидва входи посилаються на сигнал `cdc:Demo:link:1`.

```python
resolved = resolve_pipeline(model)
assert resolved.resolution_error is None
print([call.path for call in resolved.calls_by_domain["slow"]])
# ['Demo.drive.motor', 'Demo.drive.monitor', 'Demo.drive.held_motor']
```

`Demo:link:1` — ідентифікатор зв’язку. `Demo:link:1:cdc` ідентифікує канал у діагностиці. `cdc:Demo:link:1` — ім’я сигналу, який FIFO видає в поточному такті. Значення на кшталт `2.0` з’являються під час запуску.

## Що обчислює TickDag

```python
dag = build_tick_dag(resolved)
for path, deps in dag.dependencies.items():
    print(path, deps)
```

| Вузол | Поле в `dag.dependencies[path]` | Чому |
| --- | --- | --- |
| `Demo.controller` | `model_inputs = ("in.command",)` | Застосунок подає команду |
| `Demo.drive.motor` | `cdc_reads = ("cdc:Demo:link:1",)` | FIFO видає зразок перед викликом вузла |
| `Demo.drive.monitor` | `cdc_reads = ("cdc:Demo:link:1",)` | Вхід посилається на той самий зразок |
| `Demo.drive.held_motor` | `same_tick_outputs = ("Demo.drive.motor.out",)` | Для збереження нового зразка потрібен поточний результат `motor` |

`same_tick_outputs` називає виходи інших вузлів, від яких залежить цей виклик. `previous_outputs` заповнюється для вузла, що читає попередній вихід `UnitDelay`. Наприклад, якби `monitor.in` читав `held_motor.out`, цей сигнал був би в `previous_outputs` для `monitor`.

`build_tick_dag()` відкладає виклик, доки не готові його залежності поточного такту. Якщо жоден із решти вузлів не може виконатися, планування повідомляє про прямий цикл. CDC і попередні виходи затримок доступні на початку такту. Це дозволяє зворотний зв’язок через стан. Для вузлів із готовими входами використовується стабільний порядок обходу моделі.

`dag.calls` містить `controller`, `motor`, `monitor`, `held_motor`. Для `held_motor` цей порядок визначає момент збереження нового зразка. Видача попереднього зразка стає окремим рядком таблиці.

## Що додає ExecutionTable

```python
table = compile_pipeline(dag)
print(table.signal_slots)
for domain, schedule in table.domain_steps.items():
    for index in schedule.rows:
        row = table.instructions[index]
        print(domain, index, row.kind)
```

| Слот | Сигнал |
| --- | --- |
| 0 | `in.command` |
| 1 | `Demo.controller.out` |
| 2 | `cdc:Demo:link:1` |
| 3 | `Demo.drive.motor.out` |
| 4 | `Demo.drive.monitor.out` |
| 5 | `Demo.drive.held_motor.out` |

| Домен | Рядок | Дія | Слоти або стан |
| --- | ---: | --- | --- |
| `fast` | 0 | `node` — `controller` | Читає 0, пише 1 |
| `fast` | 1 | `cdc_write` — FIFO | Читає 1, записує зразок у чергу |
| `slow` | 2 | `cdc_read` — FIFO | Читає чергу один раз, пише 2 |
| `slow` | 3 | `delay_read` — `held_motor` | Видає попередній стан у 5 |
| `slow` | 4 | `node` — `motor` | Читає 2, пише 3 |
| `slow` | 5 | `node` — `monitor` | Читає 2, пише 4 |
| `slow` | 6 | `delay_store` — `held_motor` | Читає 3, зберігає зразок для наступного такту. У 5 лишається попередній вихід |

`domain_steps["slow"].rows` дорівнює `(2, 3, 4, 5, 6)`. Індекс рядка адресує дію, а індекс слота адресує значення. `motor` і `monitor` використовують той самий слот 2.

У зрізі `slice_domain(model, "slow")` лишаються п’ять рядків `slow`. Слоти нумеруються заново, а `Demo:link:1` зберігається. Зразки надходять у FIFO через `write_input()` між викликами `step()`.

## Що відбувається під час такту

```python
session = slice_domain(model, "slow").start()
for sample in (1.0, 2.0, 3.0):
    session.write_input("command", sample)

assert session.inspect("Demo:link:1")["state"]["buffer"] == [2.0, 3.0]
assert session.step(domain="slow") == {"motor": 4.0, "monitor": 2.0, "previous": 0.0}
assert session.step(domain="slow") == {"motor": 6.0, "monitor": 3.0, "previous": 4.0}
```

Виконавець перевіряє домен, `dt` і вхідні зразки, потім виконує рядки цього домену. Для зв’язку з CDC-політикою `unit_delay` окремий рядок `cdc_advance` на початку такту домену `from` робить доступним попередній запис. Підтвердження такту відбувається після всього списку. Якщо один рядок падає, відкат відновлює позицію читання FIFO, стан вузлів і попередні сигнали.

Порядок рядків і прив’язки описує таблиця. Поточні значення, черги та історія належать сесії, а стан оператора — його екземпляру. Python-інструкції посилаються на живі екземпляри вузлів. `model.start()` створює їхні незалежні копії для нового запуску.

## Домен, межа й стан застосунку

- `domain` задає групу виклику й може успадковуватися від композита. `labels` додають метадані. Публічний `slice_unit()` використовує `unit` для поточних сценаріїв розгортання, формує порти та повертає контракти `boundary_cdc`. Адаптер застосунку передає зразки між частинами.
- `resolve_pipeline()` збирає оголошення доменів з усього дерева. Якщо оголошення є, іменовані домени вузлів мають бути в цьому переліку. Однакові оголошення можна повторювати, а при конфлікті діагностика показує обидва місця. Поле `mode`, якщо його задано, приймає `periodic` або `event`. Без оголошень імена доменів беруться з вузлів. Вузол без явного, успадкованого чи єдиного кореневого домену входить у безіменну групу (`None` у Python). Ця група має власні рядки, а `step()` вибирає її за замовчуванням.
- `slice_domain()` зберігає потрібну ієрархію, спільну чергу для кількох споживачів і її `link_id`. На вході з `boundary: "model"` значення `cdc.domain: null` означає, що готовий зразок подає зовнішня прив’язка. Пропущене поле зберігає стандартну поведінку.
- `TableExecutor.step()` починає з підтвердженого знімка, готує робочий масив слотів, виконує рядки, перевіряє виходи й публікує результат та події. Стан оператора живе у вузлі. Робочий стан каналів, значення сигналів та історія живуть у сесії. Якщо рядок падає, відновлюється знімок перед спробою. Це зберігає пакети параметрів і вхідні зразки, подані до цієї спроби.
- `ExecutionSession.apply_config()` перевіряє повні шляхи та всі значення перед записом. Сесію, виклики доменів, транспорт, таймери та зовнішній стан координує застосунок. Якщо перемотується весь сценарій, окремо зберігайте його час і позицію в потоці подій.

## Додайте оператор у Python

Наслідуйте `Node`, оголосіть імена портів і реалізуйте `step()`. За замовчуванням порти мають тип `f32`. Для кількох виходів поверніть кортеж у порядку `output_ports`. Вузол зі станом реалізує парні `snapshot()` і `restore()` так, щоб відновити стан після частково виконаного такту.

```python
from casf_control import Node

class Absolute(Node):
    type_name = "Absolute"
    input_ports = ("in",)
    output_ports = ("out",)

    def step(self, value: float, *, dt: float) -> float:
        return abs(value)

assert Absolute("magnitude").start().step({"in": -3.0}) == {"out": 3.0}
```

Для завантаження з JSON або YAML додайте цей клас до `resolve_type`. Імена у `parameter_names` описують аргументи конструктора, які закладаються в конфігурацію. `runtime_parameter_names` оголошує доступні для оновлення поля `f32`, а `nonnegative_parameters` — додаткові обмеження. Для експорту оператора в C потрібні його C-реалізація й відповідність у [генераторі](../src/casf_control/compiler/c_exporter.py).

## Як це відображається в C

| Python | C | Відповідальність |
| --- | --- | --- |
| `runtime/nodes.py` | [`cs_nodes.h`](../c_runtime/cs_nodes.h) | Контракт вузла й операцій |
| `operators/` (`arithmetic.py`, `math_functions.py`, `logic.py`, `control.py`) | [`cs_operators.h/.c`](../c_runtime/cs_operators.h) | Вбудовані оператори, згруповані за призначенням, та їхній стан |
| `runtime/execution.py` | [`cs_execution.h/.c`](../c_runtime/cs_execution.h) | Вибір рядків домену, виконання і підтвердження такту |
| `runtime/cdc.py` | [`cs_cdc.h/.c`](../c_runtime/cs_cdc.h) | Політики й пам’ять каналів |
| `compiler/node_schema.py` | [`cs_node_schema.h/.c`](../c_runtime/cs_node_schema.h) | Python записує типізовані прив’язки, C завантажує їх у пам’ять застосунку |

Публічний заголовок виконання — `cs_runtime.h`. У [cs_operators.h](../c_runtime/cs_operators.h) оголошено структури вузлів і спільні дескриптори через `extern`. Визначення `CsNodeType` зібрані в кінці [cs_operators.c](../c_runtime/cs_operators.c), після приватних функцій. Екземпляр `CsNode` посилається на спільний дескриптор. Ім’я типу, розмір екземпляра та ініціалізацію для `.csn` задає `CsNodeSchema`. Визначення вбудованих схем зібрані в кінці [cs_node_schema.c](../c_runtime/cs_node_schema.c).

Статичний C отримує `CsTickRow` і прив’язки слотів під час генерації. Завантажувач `.csn` v7 відтворює порядок із прив’язок вузлів і каналів та містить метадані параметрів; також він читає v6. Сесія використовує робочі буфери, а фактичний запис у спільну пам’ять FIFO підтверджує після перевірки виходів. [Формат і приклади](model-serialization.ua.md#завантаження-в-c).

## Перевірка змін

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -v
cc -std=c11 -Wall -Wextra -Werror -pedantic -fsyntax-only c_runtime/*.c
```

Для перевірки зв’язків і типів дивіться `resolve_pipeline(model).resolution_error` та `expanded_graph(model)`. Якщо проблема в порядку операцій, перевірте `dag.dependencies`, далі `table.domain_steps[domain].rows` і `table.signal_slots`. Під час виконання `tick_report()` у Python або відповідна функція `*_last_fault()` у статичному C показують дані останньої спроби.

[Хостові тести](../tests/) перевіряють порядок рядків, спільний FIFO, відкат, 516 тактів ThermalSil і відповідність між Python, згенерованим C та завантаженою таблицею. Робота транспорту й час такту на платі перевіряються окремо. [Відкриті роботи](TODO.ua.md).
