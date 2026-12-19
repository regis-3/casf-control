# Поточне рішення щодо `CsValue`

## Рішення

На поточному етапі `CsValue` залишається основним runtime-значенням CASF.
Новий `CsValueStorage`, arena, value pool з offset-ами та окремі storage policy
не вводяться.

Потік виконання залишається простим:

```text
boundary decode → CsValue → оператор → CsValue → boundary encode
```

Між вузлами execution table значення не кодуються в байти.

## Поточна форма

```c
CsValue {
    CsValueType type;
    union {
        CsSingleValue scalar;
        CsStruct structure;
    } as;
}
```

Scalar-значення використовують `as.scalar`, структуровані значення —
`as.structure.bytes`.

Структуроване payload кодується послідовно без C-padding. Типи полів зараз
описуються в `CsValueType` packed-форматом: по три біти на scalar-тип поля,
максимум 10 полів і 24 байти payload.

## Причина

Прямий масив `CsValue` для полів структури виявився занадто великим:

```text
CsValue                         32 байти на поточному ABI
10 × CsValue                    328 байт
byte payload на 10 полів        до 24 байт
```

Byte-only runtime також поки не вводиться, оскільки це змусило б декодувати й
кодувати значення між вузлами execution table.

## Майбутня оптимізація

Оптимізація пам'яті є окремим контрольованим блоком. Перед її реалізацією
потрібно виміряти реальний `sizeof` на цільовому STM32 і порівняти:

- поточний `CsValue` pool;
- typed slot storage;
- спільний byte storage з codec;
- вплив на час виконання та atomic committed/pending tick.

До такого вимірювання поточний `CsValue` не переписувати.
