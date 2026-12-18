# Execution table і embedded VM: порівняння

## Поточна C execution table

Поточний `cs_execution` — це не довільна VM, а перевірений план виконання:

- `CsExecutionPlan` є immutable metadata та посиланнями на rows, domains,
  slots і CDC descriptors;
- `CsExecutionSession` містить mutable pool, pending pool, CDC state, tick і
  fault;
- схема валідовується до запуску control loop;
- порти й сигнали мають типи та перевіряються за slot-ами;
- tick має явні фази CDC advance/read, delay read, node run, delay store і
  CDC write;
- виконання транзакційне: при помилці committed state та caller outputs не
  змінюються;
- `.csn` може завантажити rows і bindings, але реалізації `CsNodeType` все ще
  реєструються у firmware.

Це хороший компроміс для STM32: схема змінюється динамічно, але код операцій
залишається перевіреним native C.

## Чим відрізняється embedded VM

Wasm3 і WAMR додають до схеми інший рівень:

```text
module bytecode
    ↓ validate / instantiate
VM instance + linear memory + stack
    ↓ bounded call
host functions
```

Їхні корисні принципи:

| Принцип | Поточний CASF | Що варто запозичити |
|---|---|---|
| Immutable module/plan | Є `CsExecutionPlan` | Залишити та додати artifact metadata |
| Mutable instance state | Є `CsExecutionSession` | Чітко відокремлювати session від plan |
| Type/bounds validation | Є для slots, rows і CDC | Розширити перевірку всіх artifact references |
| Transaction/trap fault | Є `CsTickFault` і rollback tick | Додати класифікацію fault і counters |
| Memory limit | Є fixed pools | Задати явний pool budget у manifest |
| Instruction/gas limit | Немає | Додати maximum rows/steps per tick |
| Host ABI | Не формалізований окремо | Ввести versioned host operation contract |
| Module signature/version | Є artifact version, transport checksum | Додати schema/ABI compatibility та signature пізніше |
| Arbitrary code sandbox | Немає, native callbacks trusted | Не додавати без окремої VM |

Wasm3 має gas metering і окремі memory/resource limits; його документація
описує зупинку виконання при перевищенні gas та обмеження лінійної пам'яті.
WAMR має bounds checks, instruction-count limit і configurable allocators.
Див. [Wasm3 resource limits](https://github.com/wasm3/wasm3/blob/main/docs/Cookbook.md),
[Wasm3 API limits](https://github.com/wasm3/wasm3/blob/main/source/wasm3.h),
[WAMR build limits](https://github.com/wasm-micro-runtime/wasm-micro-runtime/blob/main/doc/build_wamr.md)
та [WAMR security model](https://github.com/wasm-micro-runtime/wasm-micro-runtime/blob/main/gitbook/basics/introduction/security_feature.md).

## Що додаємо до execution table без повної VM

### 1. Bounded tick

Кожен domain отримує обмеження:

```text
max_rows
max_node_steps
max_cdc_operations
```

Це захищає від пошкодженої таблиці та допомагає вимірювати WCET. Це не
замінює hardware watchdog і не може зупинити нескінченний цикл усередині
native `CsNodeType.step`; такі операції повинні бути короткими й довіреними.

### 2. Чіткий module/host ABI

Artifact має описувати:

- artifact version;
- schema version;
- required node type IDs;
- signal/port types;
- domains і timing contract;
- pool/state budget;
- optional capabilities.

Firmware приймає artifact лише після перевірки всіх вимог.

### 3. Fault і resource telemetry

Execution session має повертати не лише `invalid input`, а також:

- artifact validation failure;
- unsupported node type;
- budget exceeded;
- invalid CDC reference;
- state/configuration failure;
- execution duration and maximum duration.

### 4. Окремий host boundary

Node implementation не отримує SPI, DMA або довільні адреси. Якщо пізніше
з'явиться Wasm runtime, йому надається такий самий вузький host API через
typed signals і дозволені host calls.

## Чого не робимо зараз

- не замінюємо execution table на повний stack VM;
- не завантажуємо native ARM code;
- не додаємо JIT на STM32;
- не робимо загальну ОС для plugin-ів;
- не використовуємо Wasm у першому gyro control loop без latency/RAM/WCET PoC;
- не змішуємо CASF CDC з transport SPI/UART/CAN.

## Рішення

Execution table залишається canonical IR для першого STM32 результату.
Найближче розширення — bounded execution, ABI/manifest validation і
diagnostic counters. Wasm3/WAMR перевіряються окремим експериментом як
можливий dynamic plugin runtime, а не як причина переписувати поточний C
executor.

