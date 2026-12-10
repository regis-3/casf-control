# casf-control

[English](README.md) · [Український мануал](docs/manual.ua.md) · [English manual](docs/manual.md)

`CASF` — назва ширшого проєкту. Цей репозиторій містить компонент `control_model`: опис функціональної моделі керування, компіляцію в детермінований план та виконання у Python або C на STM32. Математичні операції у C є статичними; генератор записує лише таблиці й пам’ять конкретної моделі.

## Структура

| Шлях | Відповідальність |
| --- | --- |
| `src/control_model/model/` | Чисті визначення вузлів, зв’язків, доменів і параметрів |
| `src/control_model/compiler/` | Розріз межі, перевірка й розгортання схеми, генерація C-таблиць |
| `src/control_model/execution/` | Незмінний `CompiledPlan`, змінний `ExecutionState`, Python-оператори, CDC і виконавці |
| `c_runtime/` | Спільні C-оператори, CDC і виконавець статичного плану |
| `src/control_model/simulation/` | Загальний планувальник, події, запис стану й телеметрія |
| `tests/` | Перевірка семантики й відповідності Python/C |
| `config/library/` | Повторно використовувані схеми контролерів, об’єктів і датчиків |
| `config/examples/thermal/` | Активний наскрізний SIL-приклад термокамери |
| `outdated/` | Історичний код для окремого аудиту перенесення |

[Український мануал](docs/manual.ua.md) пояснює такти, CDC, знімки стану, генерацію C та підключення до STM32Cube. [Специфікація](docs/specification.ua.md) містить вимоги й обмеження.

[Попередній аудит `outdated/`](docs/migration-audit.ua.md) показує, що вже перенесено, а що потребує окремого рішення або тесту.

Перевірка з кореня репозиторію:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Приклад термокамери й експорт таблиці C:

```bash
PYTHONPATH=src python3 src/examples/demo.py
PYTHONPATH=src python3 src/examples/demo.py --export-c /tmp/thermal-generated
```

Історичні конфігурації гімбала зберігаються окремо в локальному `config/local/gimbal/`, який ігнорується Git.
