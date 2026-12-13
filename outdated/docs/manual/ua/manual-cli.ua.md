# Командний інтерфейс

[Зміст мануалу](manual.ua.md) · [English](../eng/manual-cli.md)

## 18. CLI: від схеми до результату

З кореня репозиторію CLI працює без встановлення: `PYTHONPATH=src python3 -m control_model`. Необов’язково виконайте `python3 -m pip install -e .`, щоб отримати окрему команду `control-model` з тими самими аргументами. Команди нижче використовують цей короткий варіант. `--schemas` приймає каталоги з JSON-схемами рекурсивно; `../../../outdated/config` — каталог сценаріїв, його не слід передавати як каталог схем.

```mermaid
flowchart LR
    Schema[JSON-схеми] --> V[validate та inspect]
    Schema --> R[run]
    Scenario[Сценарій: такти, config, expect] --> R
    R --> T[JSON Lines або табличний звіт]
    R --> M[Маніфест запуску]
    M --> P[replay: перевірка SHA-256 і повтор]
    Schema --> C[export-c: C-таблиці]
```

```bash
control-model validate ThermalSil --schemas config/library config/examples/thermal
control-model inspect ThermalControllerFirmware --schemas config/library config/examples/thermal
control-model export-c ThermalControllerFirmware --schemas config/library config/examples/thermal --out build/thermal_controller --symbol thermal_controller
```

Кожна команда компілює схему самостійно. `validate` повертає JSON-підсумок доменів, операторів, слотів, станів і CDC. `inspect` показує порядок операторів, порти, слоти, початкові параметри та CDC. `export-c` записує `{symbol}_pipeline.c/.h`; код операторів залишається в `../../../outdated/c_runtime`. Параметр змінюють через `--set controller.loop.pid.kp=1.25`; `--unit` підтримує тестовий розріз.

### Сценарій та очікування

`run` виконує `steps` у порядку масиву. Готовий приклад — [thermal_quick.json](../../../config/scenarios/thermal_quick.json). Скорочений фрагмент:

```json
{
  "version": 1,
  "schema": "ThermalSil",
  "observe": ["out.heater", "out.temperature"],
  "steps": [
    {"time": 0.0, "domain": "command_irq", "inputs": {"setpoint": 26.0},
     "expect": {"out.target": 26.0}},
    {"time": 0.0, "domain": "control_10hz",
     "expect": {"out.heater": {"value": 1.0, "abs_tol": 0.001}}}
  ]
}
```

`expect` — необов’язкова карта шляху сигналу до очікуваного значення **після такту**. Число означає точне порівняння. Об’єкт `{"value": ..., "abs_tol": ..., "rel_tol": ...}` задає допуски за правилом Python `math.isclose`; відсутні допуски дорівнюють нулю. Значення мають бути скінченними, допуски — невід’ємними. `observe` лише записує сигнали; `expect` перевіряє їх та додає `actual`, `expected`, допуски і `pass` до JSON Lines.

`time` — мітка з перевіркою незменшення часу, **не планувальник**. `dt` задається окремо в кроці або береться зі схеми; результат показує фактично застосований `dt`. Кожен потрібний виклик домену вказують явно. Повний багаточастотний SIL із планувальником є в `../../../outdated/examples`.

### Траєкторія та звіт

```bash
mkdir -p build
control-model run ThermalSil --schemas config/library config/examples/thermal --scenario config/scenarios/thermal_quick.json --format table
control-model run ThermalSil --schemas config/library config/examples/thermal --scenario config/scenarios/thermal_quick.json --output build/trajectory.jsonl --report build/trajectory.txt
```

Типовий stdout — **JSON Lines**, один запис на такт: номер, домен, ефективний `dt`, входи, виходи, `observe`, необов’язкові `time` та `checks`. `--format table` показує колонки `step`, `time`, `domain`, `dt`, `signals`, `check` і підсумок перевірок. `--report` зберігає таблицю незалежно від формату stdout; помилки містять очікуване й фактичне значення. `--output` зберігає вибраний формат. Каталоги для файлів мають існувати.

Коди виходу: `0` — успіх, `1` — невдала перевірка після повного виконання сценарію, `2` — помилка схеми, сценарію або файлів. При коді `1` повна траєкторія доступна, а деталі помилок також ідуть у stderr. Некоректні шляхи очікувань та допуски відхиляються до запису результату.

### Збереження параметрів і відтворення

```bash
control-model run ThermalSil --schemas config/library config/examples/thermal --scenario config/scenarios/thermal_quick.json --set controller.loop.pid.kp=1.25 --output build/trajectory.jsonl --report build/trajectory.txt --save-run build/run.json
control-model replay build/run.json --format table
```

`--save-run` записує маніфест версії 1: схему, каталоги схем, `unit`, заміни початкових параметрів, сценарій, формат виводу та SHA-256 усіх JSON-файлів схем і сценарію. Шляхи абсолютні, тому відтворення розраховане на те саме файлове середовище. `replay` перевіряє хеші **до** компіляції та запуску; змінені входи дають код `2`. Його `--format`, `--output`, `--report` змінюють лише представлення результату. Результати й маніфест не можна записувати поверх схеми, сценарію або маніфесту відтворення.

### Контракт сценарію версії 1

Сценарій — **окремий** JSON-файл з обов’язковими `"version": 1` і непорожнім масивом `steps`. `schema` необов’язкове, але якщо задане, має збігатися з ID компільованої схеми. `observe` — необов’язковий масив шляхів сигналів. Крок такту має обов’язковий `domain` і може мати `inputs` (карта портів домену на скінченні числа), `dt`, `time` та `expect`. Окремий крок переналаштування має непорожній `config`, необов’язкові `time` й `expect`, але не має `domain`, `inputs` чи `dt`. Час має не спадати; він лише мітка. `expect` задає числа або об’єкти `{value, abs_tol, rel_tol}`; допуски невід’ємні. Додаткові поля, повторені ключі JSON та невідомі шляхи відхиляються. Поточна версія результату — JSON Lines з полями, описаними вище; файл маніфесту має власні `kind: control_model_run` та `version: 1`.

Помилка CLI в stderr показує файл, `step[N]` і проблемне поле або порт. Для близьких назв домену й вхідного порту CLI пропонує правильну назву; `inspect` показує доступні сигнали й порти. Коди виходу залишаються `0`, `1`, `2` як описано вище.

### Переналаштування між тактами в SIL

Окремий крок `{"config": {"шлях.параметра": число}}` змінює поточні параметри **після попереднього і до наступного** такту. Порядок визначає масив `steps`, а `time` лише підписує подію. Крок може перевірити параметр через `expect`; він не викликає жодного домену, не змінює стан інтеграторів і не має `dt`. У JSON Lines він має `action: "config"`, `config`, `observed`, необов’язкові `time` та `checks`; у табличному звіті показано `config` замість назви домену й `-` замість `dt`. Номер `step` рахує **всі** події, включно з переналаштуванням.

```json
{"time": 0.1, "config": {"controller.loop.pid.kp": 0.4,
                          "controller.loop.pid.ki": 0.0},
 "expect": {"controller.loop.pid.kp": 0.4}}
```

CLI перевіряє всі `config`-кроки перед початком виконання через ті самі правила, що й `Pipeline.apply_config()`: існування шляху, скінченність, діапазон C `float` і межі операторів. Помилка дає код `2` із файлом і `step[N]` та не створює часткової траєкторії. `--set` задає **початкове** значення під час компіляції, тоді як `config` міняє його **під час сценарію**. `--save-run` і `replay` зберігають та перевіряють сценарій за SHA-256 разом із цими подіями.

Повний [приклад переналаштування](../../../config/scenarios/thermal_reconfigure.json) працює з `ThermalSil`: перший такт контролера дає `heater ≈ 0.912`, окремий `config`-крок змінює `kp` і `ki`, наступний такт дає `heater ≈ 0.412`.

```bash
PYTHONPATH=src python3 -m control_model run ThermalSil --schemas config/library config/examples/thermal --scenario config/scenarios/thermal_reconfigure.json --format table
```

Це сценарій **хостового SIL-тесту**, а не завантажувач конфігурації для STM32. Завантажувач означав би окремий код на платі, що читає дані з flash, мережі чи іншого джерела та викликає C API. Такого механізму тут немає.

### Перевірити нову модель без редагування коду

Від кореня репозиторію з формою запуску без встановлення:

```bash
PYTHONPATH=src python3 -m control_model validate EnergyMeter --schemas config/examples/energy
PYTHONPATH=src python3 -m control_model inspect EnergyMeter --schemas config/examples/energy
PYTHONPATH=src python3 -m control_model run EnergyMeter --schemas config/examples/energy --scenario config/scenarios/energy_meter_quick.json --format table
mkdir -p build/energy
PYTHONPATH=src python3 -m control_model export-c EnergyMeter --schemas config/examples/energy --out build/energy --symbol energy_meter
```

Для [схеми](../../../config/examples/energy/energy_meter.json) очікується 2 оператори, 1 стан і домен `sample_10hz`; [сценарій](../../../config/scenarios/energy_meter_quick.json) має показати `Checks: 5/5 passed`. Якщо змінити назву порту на `powr_w`, CLI вкаже файл, крок і запропонує `power_w`. Для власної моделі скопіюйте структуру схеми й сценарію, змініть `id`, домени, вузли та зв’язки, потім виконайте ці чотири команди з новими шляхами.
