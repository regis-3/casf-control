# План міграції execution table v2

## Причина

Поточний `CsInstruction` має вбудований масив:

```c
uint32_t inputs[3];
```

Це обмежує один вузол трьома входами та не дозволяє expression-вузлам мати
довільну кількість input ports.

## Цільова форма

Зберегти спільну таблицю input slots у плані:

```c
typedef struct {
    const char *path;
    CsNode *node;
    uint32_t input_offset;
    uint32_t input_count;
    uint32_t output;
} CsInstruction;

typedef struct {
    const uint32_t *instruction_inputs;
    uint32_t instruction_input_count;
    /* existing plan fields */
} CsExecutionPlan;
```

Для інструкції `i` її input slots — це:

```text
plan->instruction_inputs[instruction.input_offset ... input_offset + input_count)
```

## Стан міграції

Виконано в commit `c3245f0`:

1. Додано versioned internal plan representation без зміни CSN wire format.
2. Executor validation/evaluate переведено на `input_offset + input_count`.
3. Оновлено generated C template і static plan storage.
4. Додано staging storage для instruction input table у CSN loader.
5. Додано перевірку expression node із чотирма входами.
6. Artifact version піднято з 14 до 15.

Підключення generated-C expression node виконано в commit `a0c015d` і покрито
end-to-end тестом із чотирма входами. Наступні зміни мають бути окремими
функціональними задачами, а не продовженням цієї ABI-міграції.

## Обмеження

- Не змішувати цю міграцію з `CsValue` storage optimization.
- Не додавати dynamic allocation.
- Не робити generated-C expression integration на старому `inputs[3]` ABI.
- Кожен етап — окремий rollbackable commit.

## Rollback point

До початку v2 міграції стабільна база — commit `3f9fe7d` у `casf-control`.
