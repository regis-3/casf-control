# Рішення щодо expression IR

## Поточний стан

`Expression` є вузлом із обмеженою математичною формулою. На host формула
перевіряється через AST і компілюється в bounded IR. Для static/full-C artifact
цей IR уже експортується як статичні `CsExpressionInstruction[]`.

Генерація довільного C-коду з рядка expression не використовується.

## Цільовий мінімальний IR

Expression IR має описувати тільки scalar f32-формули:

- константи;
- input/field references;
- параметри;
- `+`, `-`, `*`, `/`, `%`, обмежений `pow`;
- unary `+`, `-`, `!`;
- порівняння;
- bounded math functions із поточного allowlist;
- умовний результат без циклів і рекурсії.

IR виконується стеком фіксованого максимального розміру. Розмір програми,
кількість операндів і глибина стека перевіряються на host під час компіляції
схеми. На STM32 не використовується heap або загальний bytecode VM.

## Два шляхи виконання

```text
одна expression-модель
        ├─ generated C для static/full-C artifact
        └─ bounded IR interpreter для runtime-table artifact
```

Обидва шляхи повинні мати однакову валідацію, порядок обчислень і numeric
semantics. Expression не отримує власний execution engine і не замінює
execution table.

## Поза межами цього блоку

- довільний Python/Lua/MicroPython код;
- цикли, recursion і dynamic allocation;
- side effects та команди;
- state machine semantics;
- composite gyro/IMU logic;
- native code loading.

Host compiler, bounded evaluator, C lowering і generated-C integration уже
реалізовані та покриті тестами. Runtime-table шлях також реалізований через
`.csn` v9: loader розміщує IR у caller-owned bounded storage і підключає
`CsExpressionNode` до того самого executor.

## Поточний прогрес

Вже реалізовано:

- host compiler і bounded evaluator;
- серіалізований IR з перевіркою opcode, input references і jump bounds;
- lowering у `CS_EXPR_*` C instructions;
- portable C evaluator з фіксованим stack;
- arithmetic, comparisons, conditional forward jumps і allowlisted math calls;
- cross-runtime тести host IR проти C evaluator.

C evaluator використовується як expression node і в generated-C execution table,
і в runtime-table `.csn` v9. Обидва шляхи мають однаковий bounded IR та
перевірку 4-input expression end-to-end.

## Закрите обмеження execution table

Початковий `CsInstruction` мав вбудоване поле:

```c
uint32_t inputs[3];
uint32_t input_count;
```

Це обмежувало один вузол трьома входами. Обмеження закрито переходом на
спільну таблицю `instruction_inputs[]` з `input_offset + input_count`.
Generated C і C runtime вже використовують цей ABI; старі внутрішні ABI не
підтримуються.

Попередній розмірний вимір для Cortex-M4 ABI:

```text
поточний CsInstruction з inputs[3]       28 байт
варіант з input_offset + input_count     20 байт
```

Нова схема додає shared `uint32_t input_slots[]`. Для вузла з одним входом
це дає приблизно 24 байти замість 28; для вузла з трьома входами — ті самі
32 байти сумарно на один вузол, але з можливістю підтримати 4+ входи. Це
підтверджує, що offset/count є реалістичним наступним ABI-кроком, але його
потрібно робити окремою міграцією з версією artifact.
