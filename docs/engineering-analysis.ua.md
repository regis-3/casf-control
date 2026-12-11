# `casf-control` (`control_model`): Документація розробника та інженерний аудит

> Документ описує внутрішню архітектуру, потік даних, інженерні ризики, готовність до реального застосування та оцінку складності (over-engineering) активної кодової бази (`src/control_model/`, `c_runtime/`, `stm32cube/`, `config/`, `tests/`). Пов’язані документи: [специфікація](specification.ua.md), [мануал](manual/ua/manual.ua.md), [аудит міграції](migration-audit.ua.md), [план доробок (TODO)](TODO.ua.md).

---

## Частина I. Документація для розробника: що відбувається в коді

### 1. Головна ідея системи

`control_model` — це легковагий компілятор і детермінований виконавець **багаточастотних (multi-rate) графів керування** з експортом у статичний C11 без динамічної пам’яті (`malloc`).

Ключова архітектурна ідея:
1. **Декларативний опис у JSON**: модель задається як ієрархічне дерево вузлів (`Node` / `BlockSchema`), спрямованих зв’язків (`Link`), часових/подієвих доменів (`Domain`) та міждоменних каналів (`CdcChannel`).
2. **Компіляція графа (`SchemaCompiler`)**: компілятор розгортає вкладені бібліотечні блоки (flattening), успадковує домени, юніти та параметри, згортає прямі комбінаційні проводи до індексів єдиного плоского масиву `pool[]` і топологічно сортує оператори всередині кожного домену.
3. **Розділення незмінного плану і змінного стану**: результатом компіляції є незмінний `CompiledPlan`. Над ним працюють:
   - **Python `Pipeline` + `ExecutionState`** — для SIL-симуляції, тестування, CLI-сценаріїв і налагодження;
   - **C-експортер (`c_exporter.py`)** — генерує виключно статичні таблиці даних (`*_pipeline.h/.c`), а математика операторів і логіка CDC живуть один раз у спільному `c_runtime/`.

```mermaid
flowchart TD
    A[JSON схеми] --> B[Валідація формату і параметрів]
    B --> C[NodeFlattener: розгортання ієрархії]
    C --> D[Домени, зріз target_unit і CDC]
    D --> E[Toposort по доменах]
    E --> F[CompiledPlan: незмінний план]
    F --> G[Python Pipeline і ExecutionState]
    F --> H[C-експортер: статичні таблиці]
    H --> I[Спільний c_runtime]
    G --> J[Симуляція, CLI і тести паритету]
    I --> J
```

---

### 2. Карта модулів та відповідальностей

| Модуль / Каталог | Ключові класи та функції | Відповідальність |
| :--- | :--- | :--- |
| [`src/control_model/model/format.py`](../src/control_model/model/format.py) | `load_json_document`, `validate_schema_document` | Парсинг JSON із забороною дублікатів ключів і `NaN`/`Infinity`; структурна перевірка полів схеми. |
| [`src/control_model/model/parameters.py`](../src/control_model/model/parameters.py) | `finite_f32`, `validate_operator_config` | Перевірка скінченності та діапазону IEEE-754 `float32`; валідація фізичних меж (`J > 0`, `b >= 0`, `0 < min_cos <= 1`, `i_limit >= 0`, `limit >= 0`). |
| [`src/control_model/model/schema.py`](../src/control_model/model/schema.py) | `Domain`, `Link`, `Node`, `BlockSchema` | Чисті дата-класи опису моделі без логіки виконання. |
| [`src/control_model/compiler/ir.py`](../src/control_model/compiler/ir.py) | `Instruction` | Проміжний запис плаского оператора до топологічного сортування. |
| [`src/control_model/compiler/schema.py`](../src/control_model/compiler/schema.py) | `SymbolTable`, `NodeFlattener`, `SchemaCompiler` | Завантаження директорій JSON, розгортання композитних вузлів, поширення параметрів, виділення слотів у `pool[]`, розріз за `target_unit`, компактифікація слотів, топосорт, побудова `CompiledPlan`. |
| [`src/control_model/compiler/c_exporter.py`](../src/control_model/compiler/c_exporter.py) | `export_pipeline_c`, `OP_INFO` | Генерація `{symbol}_pipeline.h` і `{symbol}_pipeline.c` (контракт версії 2) з макросами розмірів, доменів, портів і конфігурації. |
| [`src/control_model/execution/operators.py`](../src/control_model/execution/operators.py) | `OPS`, `OpSpec`, `register_op` | Реєстр 12 вбудованих операторів (`ConstSource`, `Integrator`, `KinematicsCos`, `PID_Basic`, `PID_Advanced`, `Subtractor`, `Clamp`, `MotorInertia1D`, `Gain`, `Mux2`, `ZOH`, `UnitDelay`). |
| [`src/control_model/execution/cdc.py`](../src/control_model/execution/cdc.py) | `ZohChannel`, `UnitDelayChannel`, `FifoChannel`, `PulseChannel` | Python-реалізація 4 режимів Cross-Domain Crossing з підтримкою `snapshot()` / `restore()`. |
| [`src/control_model/execution/flat_executor.py`](../src/control_model/execution/flat_executor.py) | `execute_flat_domain` | Спільний цикл одного такту домену над плоским `pool[]` для `Pipeline` і `TableRunner`. |
| [`src/control_model/execution/pipeline.py`](../src/control_model/execution/pipeline.py) | `CompiledPlan`, `ExecutionState`, `Pipeline` | Іммутабельний план, змінний стан, `step()`, `reset()`, `snapshot()`/`restore()`, `apply_config()`, `cdc_static_layout()`. |
| [`src/control_model/execution/plan.py`](../src/control_model/execution/plan.py) | `SlicedModel`, `ResolvedLeaf`, `ResolvedWire` | Спрощена проміжна модель, що використовується в тестах для `DirectRunner` і `TableRunner`. |
| [`src/control_model/execution/runners.py`](../src/control_model/execution/runners.py) | `DirectRunner`, `TableRunner` | Еталонні/тестові раннери для перевірки семантики такту проти `Pipeline`. |
| [`src/control_model/simulation/`](../src/control_model/simulation/scenario.py) | `EventMediator`, `SimulationRunner`, `FlightRecorder`, `LiveTelemetry`, `parse_scenario` | Дискретно-подієвий планувальник, шина подій, запис і перемотка знімків, телеметрія (WCET + UDP + CSV), парсер і виконавець JSON-сценаріїв. |
| [`src/control_model/cli.py`](../src/control_model/cli.py) | `main` | Команди `validate`, `inspect`, `run`, `replay` (з SHA-256 контролем файлів), `export-c`. |
| [`c_runtime/`](../c_runtime/control_model_pipeline.c) | `control_model_pipeline_*`, `control_model_cdc_*`, `control_model_ops` | Статичне ядро на C11: валідація таблиць, виконання такту домену, CDC, атомарне оновлення конфігурації. |
| [`stm32cube/thermal_controller/`](../stm32cube/thermal_controller/thermal_controller_board.c) | `thermal_controller_board_*` | Тонка HAL-незалежна обгортка над одним згенерованим планом контролера через колбеки `ThermalControllerBoardIo`. |

---

### 3. Конвеєр компіляції (`SchemaCompiler.compile`)

1. **Завантаження та структурна валідація**: у `SchemaCompiler.__init__` читаються всі `*.json` із переданих директорій, кожен файл перевіряється через `validate_schema_document` (заборона зайвих полів, точок у іменах, некоректних `delay`/`cdc`).
2. **Розгортання ієрархії (`NodeFlattener.visit`)**:
   - Для кожного вузла обчислюється ефективний `domain` і `unit` (успадковуються від батька, якщо не задані локально).
   - Параметри спускаються вниз за правилом префікса `child_id.subpath`: у `ThermalSil` верхнє перевизначення `"loop.pid.kp": 0.9` спускається у `ThermalController` як `"pid.kp": 0.9`, а далі у `ClampedPI` як `"kp": 0.9` на листку `PID_Basic`.
   - Атомарні листки (`not child.nodes and child.type in OPS`) виділяють у `SymbolTable` послідовні індекси в `pool[]`: `in` порти, `out` порти, `cfg` слоти, `state` слоти.
3. **Розділення зв’язків (`_link_and_partition`)**:
   - Перевіряється єдиний драйвер на кожен вхід (`Multiple drivers` → `GraphCompilationError`).
   - Поширюються `domain` та `unit` на граничні порти композитних блоків (fixpoint-ітерація).
   - Якщо `target_unit` задано — зв’язки, що перетинають межу юніта, стають `cut_in_ports` / `cut_out_ports`.
   - Якщо зв’язок має явний `cdc` або з’єднує слоти **різних доменів**, створюється `CdcLink`; інакше створюється `direct_wires[dst_slot] = src_slot`.
   - Усі прямі зв’язки всередині домену згортаються через `_trace_wire()` до одного кінцевого індексу `pool[]`, тому під час виконання копіювання сигналів по дротах відсутнє.
4. **Топологічне сортування (`_toposort`)**:
   - Усередині кожного домену будується граф залежностей між операторами.
   - `UnitDelay` **виключений із ребер залежності** (`if inst.op_type != "UnitDelay"`), оскільки він читає старий стан і розриває алгебраїчну петлю.
   - Будь-який цикл без `UnitDelay` або CDC відхиляється з `GraphCompilationError("Algebraic loop detected...")`.
5. **Компактифікація (`_compact_slots`)**:
   - При зрізі `target_unit` невикористані слоти інших юнітів вирізаються, а решта індексів перенумеровується з `0` (`ThermalSil`: 53 слоти → `controller_mcu`: 10 слотів, `sil_environment`: 19 слотів).

---

### 4. Семантика одного такту домену

І в Python (`execute_flat_domain`), і в C (`control_model_pipeline_step`) один виклик домену `D` після запису входів виконується строго у 6 фаз:

```mermaid
sequenceDiagram
    participant App as Caller or Board
    participant CDC as CDC Channels
    participant Pool as Flat pool
    participant Ops as Domain Operators
    participant Next as Next state buffer

    App->>Pool: 1. Запис зовнішніх входів у in_ports
    App->>CDC: 2. begin_domain - commit UnitDelay і read
    Pool->>Pool: 3. UnitDelay видає старий стан у out
    loop Усі оператори крім UnitDelay за топосортом
        Pool->>Ops: 4. Виконання step_fn і запис out та next_state
    end
    Pool->>Next: 5. UnitDelay захоплює вхід у next_state
    Next->>Pool: 6. Фіксація усіх next_state у pool
    Pool->>CDC: 7. end_domain - запис виходів у CDC виробника
```

**Ключові властивості такту:**
- **Комбінаційна прозорість**: ланцюг `Subtractor -> PID -> Clamp` в одному домені відпрацьовує за **один такт** незалежно від порядку опису вузлів у JSON.
- **Детермінізм зворотного зв’язку**: `UnitDelay` гарантовано видає значення `x[n-1]` на початку такту й фіксує `x[n]` наприкінці. Інші блоки зі станом (`Integrator`, `PID_*`, `MotorInertia1D`) видають оновлений стан у вихід (Mealy-поведінка), а коміт `state` у `pool[]` відбувається централізовано наприкінці такту.
- **Режими CDC між доменами**:
  - `ZOH` (`0`): споживач читає останнє записане виробником значення (`init` до першого запису).
  - `UnitDelay` (`1`): подвійний буфер (`current`, `next`); записане значення стає видимим лише після **наступного** `begin_domain` **виробника**.
  - `FIFO` (`2`): кільцевий буфер фіксованої ємності; при переповненні витісняє найстаріший елемент (drop-oldest); при порожній черзі повертає останнє прочитане (`last`).
  - `Pulse` (`3`): одноразовий latch — після читання миттєво скидається в `init`.

---

## Частина II. Інженерне враження

Загальне враження позитивне: **це дисципліновано спроєктована та добре протестована інженерна база** з правильним розумінням дискретних систем керування.

Сильні сторони:
1. **Чітка семантика часу й такту**: коректне розривання алгебраїчних циклів через `UnitDelay`, явне розділення `begin_domain` / `end_domain` у CDC, детермінований порядок фаз.
2. **Вдала стратегія C-генерації**: замість кодогенерації формул експортер генерує **лише статичні таблиці індексів (`const` для Flash) і буфери RAM**, а самі оператори та рушій написані один раз у `c_runtime/`. Це спрощує аудит, тримає код компактним і виключає `malloc`.
3. **Сильна тестова дисципліна**: набір із 50 тестів щоразу компілює згенерований C-код через `cc -std=c11 -O2 -Wall -Wextra -Werror` та звіряє траєкторії Python ↔ C (включно з 301-кроковим SIL-сценарієм термокамери, контрактами версії 2, симуляцією відмов I/O у `thermal_controller_board.c` та узгодженням `Mux2` з Python `round()`).
4. **Контрольована еволюція**: як видно з [аудиту міграції](migration-audit.ua.md), проєкт уже позбувся частини старого легасі (`slicer.py`, `Boundary`, `GimbalSupervisor` у ядрі) і відділив `CompiledPlan` від `ExecutionState`.

Водночас є суттєві інженерні обмеження, які відділяють поточний код від серйозного продакшну на мікроконтролері.

---

## Частина III. Глибокий інженерний аналіз і критичні моменти

### 1. Критичні моменти в C-рантаймі (Embedded / RTOS)

#### A. Відсутність захисту від `NaN` / `Inf` у `control_model_pipeline_step()` і небезпека `fminf`/`fmaxf`
У [`c_runtime/control_model_ops.c`](../c_runtime/control_model_ops.c#L28) та [`src/control_model/execution/operators.py`](../src/control_model/execution/operators.py#L147):
```c
next[0] = fmaxf(-limit, fminf(limit, p[state[0]] + error * p[cfg[1]] * dt));
```
- За IEEE 754-2008 (`fminf(x, NaN) == x`), якщо АЦП або сенсор подасть `NaN` на вхід `PID_Basic`, `PID_Advanced` або `Clamp`, вираз `fminf(limit, NaN)` поверне `+limit` — **зламаний датчик із `NaN` дасть +100% тяги/нагріву** замість безпечної зупинки.
- У `Integrator` і `MotorInertia1D` разовий `NaN` на вході назавжди псує внутрішній `state` у `pool[]` до виклику `reset()`.
- У [`control_model_pipeline_step()`](../c_runtime/control_model_pipeline.c#L111) немає перевірки на `NULL`, на `NaN` у `dt` (якщо `dt = NaN`, `fminf(max_dt, NaN)` мовчки підставить `max_dt`) та `isfinite` на входах/виходах. Зараз цей захист перекладено повністю на код плати (приклад — [`thermal_controller_board.c`](../stm32cube/thermal_controller/thermal_controller_board.c#L35)).

#### B. Відсутність потокобезпечності та ISR-ізоляції при багаточастотному виконанні на STM32
У [`c_runtime/control_model_cdc.c`](../c_runtime/control_model_cdc.c#L74-L117):
- `ControlModelCdcState` для `FIFO` змінює спільні поля `head` і `count` як у `begin_domain` (споживач), так і в `end_domain` (виробник).
- Усі домени ділять **один спільний масив `pool[]`** без буферизації або критичних секцій.
- Якщо швидкий домен крутиться у Timer ISR (наприклад, 10 кГц), а повільний — у RTOS-задачі (100 Гц), витіснення призведе до гонок і пошкодження `count`/`head` або сигналів, або ж змусить блокувати переривання на весь час кроку повільного домену (що руйнує jitter/WCET швидкого контуру).
- Для реальної мульти-IRQ архітектури потрібні окремі `head`/`tail` (SPSC lock-free) або ізольовані буфери з короткими критичними секціями лише на етапі обміну CDC.

#### C. Сирий доступ через `pool_data()`
`{symbol}_pool_data()` повертає відкритий `float *` на весь `pool[]`, де в одному масиві лежать входи, виходи, стани і конфігураційні слоти. Помилка в індексі на стороні прошивки тихо зіпсує стан інтеграторів або коефіцієнти в обхід `apply_config()`.

#### D. Використання `double` на MCU у `ControlModelConfigUpdate`
У [`control_model_pipeline.h`](../c_runtime/control_model_pipeline.h#L11) і [`control_model_pipeline.c`](../c_runtime/control_model_pipeline.c#L153-L195) параметри передаються і перевіряються як `double` заради побітового паритету валідації з Python (`finite_f32` до округлення). На STM32 без апаратного 64-бітного FPU (Cortex-M0/M3/M4F) це підтягує програмну емуляцію `double` (`__aeabi_d*`), збільшуючи розмір Flash і час виконання.

---

### 2. Дефекти та крайові випадки у Python-компіляторі та симуляції

#### A. Помилки при зрізі `target_unit`
У [`src/control_model/compiler/schema.py`](../src/control_model/compiler/schema.py#L420-L443):
1. **Втрата входів при fan-out у `cut_in_ports`**: ключ словника — `src_ep`, а значення — `(domain, s_dst)`. Якщо один зовнішній сигнал заходить у два різні входи всередині `target_unit`, другий запис перезапише перший; перший вхідний слот не потрапить у `in_ports` і залишиться `0.0`.
2. **Недетерміноване `slot_unit` для спільного `in.*`**: якщо верхньорівневий вхід `in.x` розгалужується у `unit_a` та `unit_b`, `slot_unit[in.x]` забере юніт першого лінку за порядком опису.
3. **Скидання міжюнітного CDC**: при перетині межі `target_unit` оператор `continue` виконується до створення `CdcLink`, тому CDC на розрізі безслідно зникає.

#### B. Інші тихі дефекти компілятора й експортера
1. **Відсутній захист від рекурсії композитних схем**: циклічне посилання `A -> B -> A` в [`NodeFlattener._visit_composite`](../src/control_model/compiler/schema.py#L170-L189) призводить до неперехопленого `RecursionError` замість `GraphCompilationError`.
2. **Ігнорування `base.params` і `base.state_init` у `_visit_composite`**: при складанні `merged = Node(...)` копіюються порти, діти та лінки базової схеми, але не її верхньорівневі `params` і `state_init`.
3. **Атомарний тип із дочірніми вузлами**: умова `if not child.nodes and child.type in OPS` в `visit()` при випадковому додаванні `nodes` до блоку типу `Gain` піде в `_visit_composite` і впаде з оманливою помилкою `Unknown node type 'Gain'`.
4. **Прямий pass-through `in.x -> out.y` без операторів**: у такому домені `slot_dom` залишається порожнім, тому порти не потраплять у `idx.in_ports` / `idx.out_ports`.
5. **Потенційна колізія макросу домену**: у [`c_exporter.py`](../src/control_model/compiler/c_exporter.py#L117-L141) якщо назвати домен `"count"`, згенерується дублікат `#define {SYMBOL}_DOMAIN_COUNT`.
6. **Невідповідність `enabled = false` та `reset()`**: у C при `enabled = false` обнуляються лише `top_outputs` (без `cut_out_ports`), а `reset()` ні в Python, ні в C не скидає `enabled` у `true`.

#### C. Проблеми в `execution/` та `simulation/`
1. **Три інтерфейси виконання в Python**: `DirectRunner`, `TableRunner`, `Pipeline` мають несумісні API (`step_domain`/`get_signal` проти `step`/`probe`). При цьому `DirectRunner` усередині все одно будує тимчасовий список `pool = [0.0] * ...` на кожен виклик оператора через `_adapt_pool_to_direct` ([`operators.py`](../src/control_model/execution/operators.py#L36-L91)), а `execute_flat_domain` тягне параметр `direct_wires`, який для `Pipeline` завжди порожній.
2. **Float-дрейф часу в `SimulationRunner`**: [`scheduler.py`](../src/control_model/simulation/scheduler.py#L37) накопичує `t + dt` у `float`, що на довгих прогонах зміщує порядок одночасних подій. Через це приклад [`thermal_sil.py`](../src/examples/thermal_sil.py#L38) його не використовує, а працює по цілочисельних тіках.
3. **`LiveTelemetry`**: у [`telemetry.py`](../src/control_model/simulation/telemetry.py#L38-L49) тримає невикористаний аргумент `bus: EventMediator` і відкриває UDP-сокет за замовчуванням без методу `close()`.
4. **Дублікат PID і обмежений набір операторів**: `PID_Basic` і `PID_Advanced` мають однакову реалізацію (PI з обмеженням інтегратора, без D-ланки й anti-windup back-calculation). У бібліотеці всього 12 операторів — немає навіть `Adder`, `Multiply`, `Divide`, `LPF`/`Biquad`, `Derivative`, `RateLimiter`, `Deadband`, `LUT1D`, а додавання нового оператора потребує правок у 5 файлах (`operators.py`, `parameters.py`, `c_exporter.py`, `control_model_ops.h/.c`, `control_model_pipeline.c`).

---

### 3. Наскільки це можна використовувати в реальному проєкті?

| Сценарій використання | Готовність | Оцінка та умови |
| :--- | :---: | :--- |
| **SIL-симуляція, верифікація алгоритмів та CLI-регресії** | **8 / 10** | Повністю робоче рішення для перевірки багаточастотної логіки, затримок, `dt`-обмежень та паритету Python ↔ C (`run` / `replay` із SHA-256). |
| **Простий одночастотний контролер на STM32 (10–100 Гц PI)** | **6 / 10** | Патерн [`thermal_controller_board.c`](../stm32cube/thermal_controller/thermal_controller_board.c) придатний за умови зовнішньої перевірки `isfinite()` на всіх входах/виходах, переведення `ControlModelConfigUpdate` на `float` та виміру WCET/`.map` на реальній платі. |
| **Бойовий багаточастотний embedded-проєкт (FOC, дрон, гімбал із кількома ISR/RTOS)** | **3 / 10** | Блокери: відсутність lock-free / ISR-безпечного CDC, спільний неізольований `pool[]`, відсутність `NaN`-захисту в ядрі, лише `f32` типи та бідний набір з 12 операторів без фільтрів і базової арифметики. |
| **Динамічне завантаження топології графа без перепрошивки** | **1 / 10** | Підтримується лише оновлення скалярних коефіцієнтів через `apply_config()`; бінарного формату плану та завантажувача в C немає. |

**Мінімальний чекліст доопрацювання до продакшну на MCU:**
1. Додати `NaN`/`Inf`-guard у `control_model_pipeline_step()` з переходом у fail-safe (або явно заборонити `fminf`/`fmaxf` при нескінченних входах).
2. Переробити CDC під SPSC lock-free індекси (`head`/`tail`) або додати hook-макроси критичних секцій (`CM_ENTER_CRITICAL`/`CM_EXIT_CRITICAL`) і рознести буфери обміну.
3. Замінити `double` у `ControlModelConfigUpdate` на `float`.
4. Розширити базові оператори (`Add`, `Mul`, `Div`, `LPF`/`Biquad`, `Derivative`, `RateLimiter`, `LUT`, повноцінний `PID` з D-ланкою) та автоматизувати синхронізацію таблиць між Python і C.
5. Виправити баги `target_unit` (fan-out у `cut_in_ports`) та захист від циклів у `NodeFlattener`.

---

### 4. Чи не є це оверінжинірингом?

**Відповідь залежить від масштабу задачі: архітектурне ядро виправдане для платформи, але надмірне для одиничних контролерів.**

#### Де оверінжинірингу НЕМАЄ (зрілі рішення):
- **Плоский `CompiledPlan` + експорт лише статичних таблиць у C**: це оптимальний баланс для embedded — нульова динамічна пам’ять, прозорий Flash/RAM бюджет, один аудійований C-рантайм замість крихкої генерації виразів.
- **Явні домени та типізовані CDC (`ZOH`, `UnitDelay`, `FIFO`, `Pulse`)**: необхідна основа для детермінованої багаточастотної поведінки.
- **Автоматичні Python ↔ C паритет-тести та `replay` із хешами**: висока цінність для регресійного контролю алгоритмів.

#### Де Є оверінжиніринг:
1. **Три несумісні раннери (`DirectRunner`, `TableRunner`, `Pipeline`) та `SlicedModel`**: залишки попередньої архітектури, які ускладнюють підтримку без реальної вигоди (`DirectRunner` вже не є справді безпуловим).
2. **Диспропорція між інфраструктурою та математикою**: навколо 12 примітивних операторів (два з яких дублюються) побудовано ієрархічний компілятор, 3 раннери, дискретний планувальник, шину подій, time-travel `FlightRecorder`, UDP-телеметрію і CLI з SHA-256 маніфестами. Для простого термоконтролера або 1–2 фіксованих ПІД-контурів це **важкий оверінжиніринг** (аналог на чистому C пишеться в десятки рядків).
3. **Візуально-графова абстракція над базовою арифметикою**: описувати `a + b` через `Gain(-1) -> Subtractor` у JSON доцільно лише тоді, коли графи конфігурують інженери керування без C-програмування, і таких моделей у проєкті багато.
4. **Академічний податок на MCU**: `double` в API конфігурації MCU заради паритету граничних перевірок Python, мертве поле `execution_table` у схемі JSON, невикористаний `EventMediator` у `LiveTelemetry`.

---

### Підсумок

`control_model` — сильний фундамент для **багатомодельної платформи SIL + генерації C-таблиць**. Якщо проєкт розвиватиметься як універсальне середовище для багатьох контурів керування, варто прибрати legacy-раннери (`DirectRunner`/`TableRunner`/`SlicedModel`), посилити безпеку C-ядра (`NaN`-guard, ISR-безпечний CDC, `float` у конфігах) і розширити бібліотеку операторів. Якщо ж задача обмежується 1–2 статичними контролерами під STM32 — простіше й надійніше реалізувати їх безпосередньо в C, залишивши Python лише для моделювання.
