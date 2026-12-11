# casf-control

[English](README.md) · [Український мануал](docs/manual/ua/manual.ua.md) · [English manual](docs/manual/eng/manual.md)

`CASF` — назва ширшого проєкту. Цей репозиторій розвиває `control_model` як **інструмент роботи з функціональними моделями керування**: описати схему, перевірити її, виконати й дослідити в Python, порівняти результат із C та експортувати статичне C-представлення. STM32 — один із можливих споживачів експорту. Математичні операції у C є статичними; генератор записує лише таблиці й пам’ять конкретної моделі.

```mermaid
flowchart LR
    A[JSON-схема] --> B[Валідація та компіляція]
    B --> P[Незмінний план]
    P --> S[Python-виконання і симуляція]
    P --> G[Експорт C-таблиць]
    G --> C[Спільний C-виконавець]
    S --> T[Тести та порівняння траєкторій]
    C --> T
    C -. за потреби .-> H[Застосунок або плата]
```

## Структура

| Шлях | Відповідальність |
| --- | --- |
| `src/control_model/model/` | Чисті визначення вузлів, зв’язків, доменів і параметрів |
| `src/control_model/compiler/` | Розріз межі, перевірка й розгортання схеми, генерація C-таблиць |
| `src/control_model/compiler/templates/` | Шаблони заголовка та C-оболонки згенерованого плану |
| `src/control_model/cli.py` | Команди перевірки, перегляду, запуску сценарію та експорту C |
| `src/control_model/execution/` | Незмінний `CompiledPlan`, змінний `ExecutionState`, Python-оператори, CDC і виконавці |
| `c_runtime/` | Спільні C-оператори, CDC і виконавець статичного плану |
| `src/control_model/simulation/` | Загальний планувальник, події, запис стану й телеметрія |
| `tests/` | Перевірка семантики й відповідності Python/C |
| `config/library/` | Повторно використовувані схеми контролерів, об’єктів і датчиків |
| `config/examples/thermal/` | Повна SIL-модель термокамери й окрема схема контролера для прошивки |
| `config/examples/energy/` | Нова незалежна модель лічильника енергії для перевірки формату й мануалу |
| `config/scenarios/` | Явні JSON-послідовності викликів доменів для CLI |
| `stm32cube/thermal_controller/` | Приклад вводу/виводу плати та окремий адаптер з одним власником моделі й чергою з IRQ |
| `outdated/` | Історичні ідеї, схеми й кейси для вибіркового використання |

[Український мануал](docs/manual/ua/manual.ua.md) пояснює такти, CDC, знімки стану, генерацію C та підключення до STM32Cube. [Специфікація](docs/specification.ua.md) містить вимоги й обмеження.

[Аудит `outdated/`](docs/migration-audit.ua.md) показує, які історичні ідеї й кейси вже перевірені; повне перенесення старого проєкту не є ціллю цього інструмента.

Перевірка з кореня репозиторію:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Основні команди CLI (після `python3 -m pip install -e .` доступна також команда `control-model`):

```bash
PYTHONPATH=src python3 -m control_model validate ThermalSil --schemas config/library config/examples/thermal
PYTHONPATH=src python3 -m control_model inspect ThermalSil --schemas config/library config/examples/thermal
PYTHONPATH=src python3 -m control_model run ThermalSil --schemas config/library config/examples/thermal --scenario config/scenarios/thermal_quick.json
PYTHONPATH=src python3 -m control_model run ThermalSil --schemas config/library config/examples/thermal --scenario config/scenarios/thermal_quick.json --format table
PYTHONPATH=src python3 -m control_model export-c ThermalControllerFirmware --schemas config/library config/examples/thermal --out build/thermal_controller --symbol thermal_controller
```

Перевірка очікувань, табличний звіт і збереження запуску описані в [частині мануалу про CLI](docs/manual/ua/manual-cli.ua.md). Мануал тепер має окремі частини для моделі, виконання, інтеграції та CLI.

Нову модель можна перевірити за [форматом схеми](docs/manual/ua/manual-model.ua.md) та [сценарію](docs/manual/ua/manual-cli.ua.md): `PYTHONPATH=src python3 -m control_model run EnergyMeter --schemas config/examples/energy --scenario config/scenarios/energy_meter_quick.json --format table`.

Приклад термокамери й експорт таблиці C:

```bash
PYTHONPATH=src python3 src/examples/demo.py
PYTHONPATH=src python3 src/examples/demo.py --export-c /tmp/thermal-generated
```

Історичні конфігурації гімбала зберігаються окремо в локальному `config/local/gimbal/`, який ігнорується Git.
