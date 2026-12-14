# Посібник користувача control_model

Модель описує вузли, їхні порти, зв’язки та домени. Застосунок подає значення й викликає такти.

## 1. Запустіть першу модель

З кореня репозиторію встановіть Python-пакет.

```bash
python3 -m pip install -e .
```

```python
from control_model import Gain, PID, load_pipeline

types = {"PID": PID, "Gain": Gain}
model = load_pipeline("config/examples/pid_gain/controller.json", resolve_type=types.get)
session = model.start()

assert session.step({"error": 1.0}, dt=0.5) == {"command": 2.5}
assert session.read_signal("PidGainController.pid.out") == 1.25
```

`resolve_type` визначає набір операторів, доступних моделі з JSON. `model.walk()` дає вузли з повними шляхами. `start()` створює окрему сесію з копією поточного стану моделі. Так само запускається вкладений `Pipeline` або окремий вузол. Наприклад, `model.children["gain"].start().step({"in": 1.25})` повертає `{"out": 2.5}`.

`step()` виконує один такт і повертає наявні виходи моделі за іменами. Для одного домену можна опустити `domain`, для кількох виберіть його явно. `dt` береться з виклику або з конфігурації та обмежується межами домену. Вхід, пропущений під час такту, бере останнє доступне значення, якщо воно вже надійшло.

## 2. Запустіть дві частини з різною частотою

```text
fast    controller.out
               │
              FIFO
               │
slow    drive.command ─┬─► motor.in
                       └─► monitor.in
```

FIFO видає один зразок за такт `slow`. Обидва вузли отримують видане значення. Сигнал має ім’я в схемі, а зразок — це його конкретне значення, наприклад `2.0`.

```json
{
  "from": "controller.out",
  "to": "drive.command",
  "cdc": {"type": "fifo", "domain": "slow", "capacity": 2}
}
```

| Канал | Що отримає домен, який читає |
| --- | --- |
| `zoh` | Останній записаний зразок |
| `fifo` | Найстаріший зразок у черзі. При переповненні витісняється найстаріший. Порожня черга повертає останній прочитаний або початковий зразок |
| `unit_delay` | Зразок стає видимим на початку наступного такту домену `from` |
| `pulse` | Записаний зразок один раз, далі початкове значення |

Вузол `UnitDelay` має власний вхід і вихід. Він видає значення попереднього такту свого домену і запам’ятовує нове, наприклад для зворотного зв’язку.

### Повна модель та окремий домен

У [повному прикладі](developer-guide.ua.md#приклад-controller-fifo-drive) змінна `model` містить `fast` і `slow`. Два варіанти дають однакові виходи першого такту `slow`.

```python
full = model.start()
for sample in (1.0, 2.0, 3.0):
    full.step({"command": sample}, domain="fast")
assert full.step(domain="slow") == {"motor": 4.0, "monitor": 2.0, "previous": 0.0}
```

```python
from control_model import slice_domain

slow = slice_domain(model, "slow").start()
for sample in (1.0, 2.0, 3.0):
    slow.write_input("command", sample)
assert slow.step(domain="slow") == {"motor": 4.0, "monitor": 2.0, "previous": 0.0}
```

У повній моделі `fast` записує в чергу. У приймальному зрізі це робить застосунок через `write_input()`, наприклад після приймання кадру. Зріз зберігає `drive.command` і початковий `link_id`. Для `cdc.domain: null` політику виконує зовнішній адаптер і подає готовий зразок.

## 3. Подивіться результат і відновіть такт

```python
checkpoint = slow.snapshot()
slow.step(domain="slow")

print(slow.inspect("Demo.drive.motor.out"))
print(slow.inspect("Demo:link:1"))
print(slow.tick_report("Demo:link:1"))
slow.restore(checkpoint)
```

- `inspect()` повертає копію вибраного сигналу, стану вузла або каналу. `describe()` показує схему та вміст CDC, включно з FIFO.
- `snapshot()` зберігає стан запуску. `restore()` відновлює знімок, а `rewind(1)` повертає стан попереднього успішного такту.
- `start(history_limit=32, trace_nodes=False)` обмежує знімки та вимикає успішні події окремих вузлів. `pause()` зупиняє такти, `resume()` поновлює їх.
- `serialize_model()` записує опис моделі з початковим станом. Для відновлення конкретного запуску використовуйте його знімок.

Якщо такт завершується помилкою, стан вузлів, каналів і сигналів відновлюється до початку цього такту. `tick_report()` показує останню спробу й запитані підтверджені значення.

### Змініть коефіцієнти між тактами

Для сесії моделі `ThermalSil` передайте повні шляхи параметрів PID одним пакетом.

```python
session.apply_config({
    "ThermalSil.controller.loop.pid.kp": 0.4,
    "ThermalSil.controller.loop.pid.ki": 0.0,
})
```

Сесія перевіряє пакет цілком перед записом. Нові значення діють із наступного такту й залишають накопичений інтеграл. `snapshot()["parameters"]` містить поточні значення. `restore()` відновлює їх зі знімка, а `rewind()` повертає значення на вибраному успішному такті. Знімки попереднього формату без `parameters` зберігають поточні налаштування сесії.

## 4. Виконайте модель в C

```python
from control_model import export_node_schema

session.export_c("build/pid_gain", "control")
export_node_schema(session.pipeline, "build/pid_gain.csn")
```

- Для статичної моделі зберіть створений `control_pipeline.c` разом із `cs_execution.c`, `cs_operators.c` та `cs_cdc.c` зі скопійованого `c_runtime/`.
- Для завантаження таблиці на пристрої підключіть `cs_node_schema.h`, додайте `cs_node_schema.c` і виділіть `CsSchemaStorage`. `.csn` v5 описує `f32` та `TemperatureSample`.
- Застосунок вибирає домен і час виклику. Для буферизованого входу він передає зразки між тактами через згенеровану `control_write_input()` або `cs_execution_session_set_input()`.
- Статична модель зі згенерованим символом `control` має `control_apply_config()` і `control_get_config()`. Пакет `CsConfigUpdate` використовує індекси `CONTROL_CONFIG_*` із заголовка. Викликайте оновлення між тактами.

Збережіть приклад як `build/pid_gain/main.c`.

```c
#include "control_pipeline.h"

int main(void) {
    const CsPortValue input = {.slot = CONTROL_IN_ERROR, .value = cs_f32(1.0f)};
    CsPortValue output = {.slot = CONTROL_OUT_COMMAND};
    if (!control_init() ||
        !control_step_io(CONTROL_DOMAIN_DEFAULT, 0.5f, true, &input, 1, &output, 1)) return 1;
    return output.value.type == CS_VALUE_F32 && output.value.as.f32 == 2.5f ? 0 : 1;
}
```

```bash
cd build/pid_gain
cc -std=c11 -ffp-contract=off main.c control_pipeline.c \
  c_runtime/cs_execution.c c_runtime/cs_cdc.c c_runtime/cs_operators.c -lm -o example
./example
```

[Типи C, формат .csn і робочі приклади](model-serialization.ua.md#завантаження-в-c).
