# casf-control

Створюйте типізовані моделі керування, запускайте їх у Python і генеруйте таблиці виконання для C. Бібліотека підтримує окремі оператори, багаточастотні схеми та хостову симуляцію вбудованих контролерів.

[English](README.md) · [Посібник користувача](docs/user-guide.ua.md) · [Посібник розробника](docs/developer-guide.ua.md) · [Покажчик документації](docs/README.md)

## Запустіть модель

З кореня репозиторію встановіть пакет командою `python3 -m pip install -e .`.

```python
from control_model import Gain

session = Gain("scale", k=2.0).start()
assert session.step({"in": 3.0}) == {"out": 6.0}
```

Той самий API сесії запускає модель із JSON або YAML. Ця JSON-модель виконує крок PID і масштабує його вихід.

```python
from control_model import Gain, PID, load_pipeline

types = {"PID": PID, "Gain": Gain}
model = load_pipeline("config/examples/pid_gain/controller.json", resolve_type=types.get)
session = model.start()
assert session.step({"error": 1.0}, dt=0.5) == {"command": 2.5}
session.export_c("build/pid_gain", "control")
```

## Приклади від простого до складного

| Команда з кореня репозиторію | Що показує |
| --- | --- |
| `python3 examples/gain.py` | Запуск і такт одного оператора |
| `python3 examples/pid_gain.py` | Завантаження JSON, знімок і повтор такту |
| `python3 examples/fifo_domains.py` | Спільний зразок FIFO для двох споживачів і запуск зрізу домену |
| `python3 examples/thermal_sil.py` | YAML-модель із коментарями, зміна PID між тактами й відкат |
| `python3 examples/export_c.py` | Генерація статичної таблиці й `.csn` для двох [демо C](docs/model-serialization.ua.md#статичний-c) |

Бібліотека розв’язує зв’язки `Pipeline`, впорядковує залежності кожного домену й формує рядки інструкцій та слоти сигналів. Хостові тести зіставляють Python, згенерований C та C із завантаженою бінарною схемою. [Шлях однієї команди через таблицю](docs/developer-guide.ua.md#приклад-controller-fifo-drive).

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -v
```

[Поточний TODO](docs/TODO.ua.md)
