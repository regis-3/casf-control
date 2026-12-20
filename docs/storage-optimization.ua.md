# Рівні оптимізації execution storage

Оптимізація має йти від плану виконання до фізичного storage. Не можна
зменшувати `CsValue`, не визначивши, які значення повинні одночасно жити,
які потрібні для trace, і що саме є rollback state.

## Рівні

CASF уже може побудувати offline `ExecutionStorageSchema` з політикою
`lifetime_reuse`. Цей аналіз не змінює production executor: він визначає
`first_use`/`last_use`, pin-ить state і CDC, зберігає outputs до кінця tick-а
та розподіляє решту значень по typed pools. Результат потрібен для порівняння
зі `stable_slots`; фактичне ввімкнення reuse потребує окремого runtime/trace
контракту.

| Рівень | Що зменшує | Стан | Ризик |
|---|---|---|---|
| Execution plan | зайві вузли, CDC і state boundaries | аналізувати першим | зміна порядку/поведінки |
| Slot liveness | кількість фізичних slot-ів | наступний кандидат | потрібна стабільна lifetime-модель |
| Scalar storage | розмір одного scalar slot-а | вже працює для gyro | тільки scalar-only artifact |
| Typed pools | padding для `bool` та різних типів | окремий наступний крок | mapping slot → typed index |
| State/transaction storage | дублювання committed/pending | після вимірювання | складніший rollback |
| Metadata/OID | flash/RAM таблиць опису | оптимізувати окремо | втрата діагностичності |

Для повної gyro-схеми поточні 376 логічних slot-ів мають приблизну пікову
liveness:

```text
logical slots:  328 f32 + 46 bool + 2 i32
peak live:       78 f32 + 12 bool + 2 i32
```

Це оцінка для одного домену. Незважаючи на потенційний виграш, перше
production execution table не використовує lifetime-based reuse: кожен логічний
signal отримує стабільний slot і залишається доступним після committed tick.
Це спрощує перевірку, trace та відтворення поведінки.

Liveness reuse залишається майбутнім opt-in backend-ом для artifact-ів, які
явно дозволяють transient signals і мають окремий trace contract.

## Контракт observability

`read_signal()` не може мовчки повертати значення іншого сигналу після
фізичного slot reuse. Тому для кожного artifact потрібні два класи сигналів:

- `resident` — inputs, outputs, state boundaries і сигнали активного
  observability configuration; вони доступні після committed tick;
- `transient` — проміжні значення, які живуть тільки до останнього споживача
  в execution table.

Якщо configuration запитує transient signal, executor має зберегти його у trace
snapshot під час tick-а. Це окреме місце зберігання, а не причина залишати весь
execution graph у двох повних pools.

До появи такого artifact-level profile mapping slot reuse не можна вмикати
для публічного `read_signal()` API.

## Чому не зберігати всі структури як bytes

`CsStruct.bytes` уже є byte-представленням для transport/schema boundary, але
це не найкраще внутрішнє представлення функціонального вузла:

- арифметичний вузол все одно мусить декодувати поля перед обчисленням;
- потрібні offsets, field types, alignment і endian policy;
- перевірка типів переміщується з compile/load boundary у кожен tick;
- trace і rollback отримують непрозорий blob замість typed value;
- для scalar-only gyro byte/struct layer не дає виграшу.

Тому правила такі:

1. Opaque transport payload може зберігатися як bytes.
2. Structured signal на API/CDC boundary може залишатися `CsValue` з
   `CsStruct`.
3. Поля, які беруть участь у математиці, краще розгорнути у typed scalar
   slots або згенерувати спеціальний typed struct backend.
4. Не можна пакувати структуру в bytes лише заради RAM, якщо після цього кожен
   оператор робитиме decode/encode.

Поточний `CsScalarStorage` є проміжним варіантом: він прибирає overhead
універсального `CsValue` для scalar-only artifact, але не змінює зовнішній
API вузлів, trace або structured storage.
