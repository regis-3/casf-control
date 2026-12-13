# casf-control

> `src/control_model` підтримує вузли зі станом, табличне Python-виконання, доменні такти та CDC (`zoh`, `unit_delay`, `fifo`, `pulse`). Тест `ThermalSil` звіряє Python, згенерований C і C після завантаження `.csn` в усіх чотирьох доменах.

[English](README.md) · [Мануал розробника з діаграмами](docs/developer-guide.ua.md) · [Специфікація](docs/specification.ua.md) · [Архітектура й рефакторинг](docs/architecture-refactoring.ua.md)

## Ядро

З кореня репозиторію виконайте `python3 -m pip install -e .`, щоб встановити пакет і залежності.

`Pipeline` є вузлом і володіє дочірніми вузлами та зв’язками. Кожен `Node` має `parent` і `children`. PID тримає свій стан у власному екземплярі. Застосунок вирішує, які типи можна створити з JSON.

```python
from control_model import ExecutionSession, Gain, PID, TableExecutor, export_node_schema, load_pipeline

types = {"PID": PID, "Gain": Gain}
model = load_pipeline("config/examples/pid_gain/controller.json", resolve_type=types.get)

for node in model.walk():
    print(node.path)

session = ExecutionSession(model)
executor = TableExecutor(session)
print(executor.step({"error": 1.0}, dt=0.5))
export_node_schema(model, "build/pid_gain.csn")
```

`executor.signal_names[slot]` показує ім’я сигналу за номером слота. У `session.snapshot()` значення зберігаються в `signals` під іменами, а `node_paths` містить повні шляхи вузлів. Події кроків вузлів містять `node`, `input_signals` і `output_signals` разом зі значеннями.

`export_node_schema()` записує байти схеми PID і Gain. Прошивка завантажує їх у заздалегідь оголошені C-вузли. Для повного `ThermalSil` можна завантажити `.csn` v4 або зібрати таблиці з `session.export_c()`. Обидва шляхи використовують один C-виконавець. [Формат схеми та приклад для C](docs/model-serialization.ua.md#дерево-pid-і-gain-у-c).

## Структура

| Шлях | Вміст |
| --- | --- |
| `src/control_model/models/` | Структури даних для схем, сигналів, збирання, станів операторів, таблиці виконання та експорту C |
| `loader.py`, `builder.py`, `export.py` | Пошук JSON, збірка дерева й експорт графа |
| `src/control_model/` | Планування, табличне виконання, CDC і зрізи моделей |
| `src/control_model/compiler/` | Генерація C, шаблони Jinja та бінарні схеми |
| `runtime/` | Переносний виконавець і завантажувач схем C |
| `config/` | Приклади моделей і бібліотека блоків |
| `tests/` | Перевірки виконання та звірка траєкторій Python і C |

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -v
```

[Поточний TODO](docs/TODO.ua.md) · [Документація попередньої реалізації](outdated/docs/)
