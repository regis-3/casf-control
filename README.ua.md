# casf-control

Створюйте типізовані функціонально-математичні моделі систем керування,
запускайте їх у Python і генеруйте таблиці виконання для C. Бібліотека
підтримує оператори керування, багаточастотні pipeline, задачі керування,
вузли зі станом і хостову симуляцію вбудованих контролерів.

Цей репозиторій є control-доменом CASF. Це не загальний CASF runtime, не
шар hardware/transport і не репозиторій інженерних plant-моделей на кшталт
електричних, механічних чи аеродинамічних моделей.

[English](README.md) · [Посібник користувача](docs/user-guide.ua.md) · [Посібник розробника](docs/developer-guide.ua.md) · [Покажчик документації](docs/README.md)

## Встановлення

Встановіть Python-пакет із кореня репозиторію. Для розробки використовуйте `-e .`.

```bash
python3 -m pip install .
```

## Запустіть модель

```python
from casf_control import Gain

session = Gain("scale", k=2.0).start()
assert session.step({"in": 3.0}) == {"out": 6.0}
```

Той самий API сесії запускає модель із JSON або YAML. Ця JSON-модель виконує крок PID і масштабує його вихід.

```python
from casf_control import Gain, PID, load_pipeline

types = {"PID": PID, "Gain": Gain}
model = load_pipeline("config/examples/pid_gain/controller.json", resolve_type=types.get)
session = model.start()
assert session.step({"error": 1.0}, dt=0.5) == {"command": 2.5}
session.export_c("build/pid_gain", "control")
```

```mermaid
flowchart LR
    input(["in.error = 1.0"]) --> pid["PID · dt = 0.5 s"]
    pid -->|"1.25"| gain["Gain · k = 2"]
    gain --> output(["out.command = 2.5"])
```

Зберіть C і встановіть заголовки та статичну бібліотеку в локальний каталог. Команда нижче збирає той самий приклад PID зі встановленою бібліотекою.

```bash
python3 examples/export_c.py
make install PREFIX="$PWD/build/install"
cc -std=c11 -I build/pid_gain -I build/install/include \
  examples/pid_gain_host.c build/pid_gain/control_pipeline.c \
  -L build/install/lib -lcasf_control -lm -o build/pid_gain/host
build/pid_gain/host
```

Команди збирання з вихідних файлів та опційний завантажувач описані в [інтеграції C](docs/model-serialization.ua.md#статичний-c).

## Приклади від простого до складного

| Команда з кореня репозиторію | Що показує |
| --- | --- |
| `python3 examples/gain.py` | Запуск і такт одного оператора |
| `python3 examples/pid_gain.py` | Завантаження JSON, знімок і повтор такту |
| `python3 examples/fifo_domains.py` | Спільний зразок FIFO для двох споживачів і запуск зрізу домену |
| `python3 examples/temperature_sample.py` | Передавання структурованого зразка застосунку через ZOH |
| `python3 examples/thermal_sil.py` | YAML-модель із коментарями, зміна PID між тактами й відкат |
| `python3 examples/export_c.py` | Генерація статичної таблиці й `.csn` для двох [демо C](docs/model-serialization.ua.md#статичний-c) |
| [Адаптер STM32](examples/stm32_thermal/README.ua.md) | Черга пар входів і такт контролера з імітацією PWM |

Бібліотека розв’язує зв’язки `Pipeline`, впорядковує залежності кожного домену й формує рядки інструкцій та слоти сигналів. Хостові тести зіставляють Python, згенерований C та C із завантаженою бінарною схемою. [Шлях однієї команди через таблицю](docs/developer-guide.ua.md#приклад-controller-fifo-drive).

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -v
```

[Поточний TODO](docs/TODO.ua.md)
