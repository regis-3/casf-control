# Модель виконання CASF

Цей документ фіксує межі між функціональною схемою, execution plan,
execution table і runtime storage. Оптимізація пам'яті не повинна змінювати
функціональну модель або публічні порти.

## Загальний потік

За замовчуванням execution artifact використовує стабільний логічний слот для
кожного сигналу. Це дозволяє inspection, replay та producer event taps без
відновлення значення після кожного кроку. Політика `stable_slots` є базовою;
`reused_slots` — окрема оптимізація пам'яті, яку можна вмикати лише явно після
оцінки вартості додаткового планування, tap-ів і трасування.

Observation configuration не перемикає storage policy: вона визначає, які вже
доступні outputs передавати, з якою частотою та через який bounded buffer.
Вимкнення
метрики не змінює control execution, а reuse слотів не стає прихованим
побічним ефектом підписки.

```text
JSON/YAML functional schema
        │
        ▼
resolved CsNode graph
        │  розгортання складених схем, перевірка типів і портів
        ▼
ExecutionPlan
        │  залежності, домени, CDC, delay/state boundaries
        ▼
ExecutionTable
        │  плоскі rows + input slot references + output slots
        ▼
ExecutionStorageSchema
        │  типи slot-ів, pools, state/config/trace storage
        ▼
Runtime session
        ├─ committed state
        └─ pending state
```

## 1. Functional schema

Функціональна схема є джерелом поведінки. Вона містить:

- порти моделі та їхні типи;
- складені вузли й посилання на library schemas;
- базові математичні/фізичні операції;
- параметри, початкові значення, домени та одиниці;
- межі CDC і зовнішні порти.

Схема не повинна містити адрес пам'яті, індекси slot-ів або C-структури.

## 2. Resolved graph

Loader розгортає складені вузли до `CsNode` graph. На цьому рівні потрібно
перевірити:

- чи існує тип вузла;
- чи всі входи під'єднані;
- чи сумісні типи портів;
- чи немає прямого cross-domain зв'язку без CDC;
- чи немає циклу без `UnitDelay` або іншої state boundary.

Цей graph зберігає імена та OID-шляхи для діагностики, але ще не є таблицею
виконання.

## 3. Execution plan

`ExecutionPlan` — backend-neutral опис виконання. Він містить:

- `calls`: вузли та їхні named inputs/outputs;
- `dependencies`: model inputs, CDC reads, previous outputs і same-tick outputs;
- `domains` та timing policy;
- `delay_nodes` і state boundaries;
- CDC routes;
- exposed inputs/outputs.

ExecutionStorageSchema описує lifetime і mapping сигналів, але не містить
platform memory addresses. На першому етапі вона повторює стабільні logical
slot-індекси execution table; lifetime reuse використовує ці lifetime як
вхідні дані для окремого offline allocator-а.
Python runtime може виконувати його напряму для SIL.

## 4. Execution table

`ExecutionTable` — скомпільований плоский plan для embedded backend. Він
містить:

- стабільний список signal names;
- `slot_types`;
- `signal_slots` — name → slot;
- `instructions` з `input_offset`, `input_count` і `output`;
- domain row ranges;
- CDC instruction rows;
- node/config/state metadata.

Execution table не повинна знати, чи slot фізично є `CsValue`, scalar cell,
окремим typed pool або memory-mapped region.

## 5. Storage plan

Storage plan є окремим backend-рішенням. Мінімально він повинен описувати:

- логічний slot;
- його `CsValueType`;
- фізичний storage class та індекс;
- committed і pending storage;
- межі trace/CDC serialization.

Для scalar-only artifact можливі такі storage backends:

1. `CsValueStorage` — поточний універсальний варіант, підтримує структури.
2. `CsScalarStorage` — компактні scalar cells для `f32`, `bool`, `i32`.
3. Typed pools — окремі масиви `f32`, `bool`, `i32` з mapping slot → index.
4. Спеціалізований arena — тільки після target measurements і фіксації
   lifetime/rollback policy.

Storage backend має конвертувати значення в `CsValue` тільки на boundary
оператора або зовнішнього API. Це дозволяє не тримати `CsValue` для кожного
внутрішнього slot-а.

## 6. Runtime transaction

Один tick має таку послідовність:

```text
validate external inputs
        │
copy committed → pending
        │
apply inputs / CDC reads / delay reads
        │
execute node rows
        │
validate outputs and CDC writes
        ├─ failure: discard pending
        └─ success: publish pending → committed
```

`pending` потрібен не через конкретний тип `CsValue`, а через гарантію
atomicity tick-а. Для scalar storage це означає два однакові storage plans,
а не обов'язково два масиви `CsValue`.

## Межі відповідальності

- CASF schema layer: опис і валідація функціональної поведінки.
- CASF planner: залежності, домени, CDC та execution order.
- CASF backend: execution table і storage abstraction.
- Artifact generator: конкретне розміщення slot-ів і capacities.
- Device runtime: platform memory, transport, tracing і hardware I/O.

Перший typed-storage prototype може підтримувати лише scalar-only artifacts.
Якщо схема містить `CS_VALUE_STRUCT`, вона повинна залишатися на
`CsValueStorage` або явно вимагати іншого backend-а.
