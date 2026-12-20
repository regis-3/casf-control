# Observation event buffer

`ObservationEventBuffer` — це внутрішнє bounded caller-owned storage для event
records між
`CsExecutionEventListener` та зовнішнім transport/recorder. Він не є частиною
control equation і не виконує transport.

Назва buffer не є назвою wire envelope: назовні з нього виходить `Event`
із `type`, `source` і `payload`. ABI назву цього C primitive не змінюємо в
межах поточного контракту.

```text
execution
    -> CsExecutionEventListener
    -> ObservationEventBuffer
    -> drain/pop поза control tick
    -> neutral Event protocol
```

## Властивості

- storage передає application/runtime owner, тому buffer не робить `malloc`;
- `push` має фіксований bounded час і не чекає consumer;
- `pop` зберігає FIFO порядок прийнятих records;
- `capacity`, `accepted` і `dropped` є явними counters;
- transport, file, socket і serialization виконуються зовні.

## Overflow

Поточний C primitive підтримує явні політики:

- `DROP_NEWEST` — відкинути нову подію;
- `STOP` — зупинити buffer після переповнення;
- `FAULT` — повернути fault status власнику.

Це мінімальний execution primitive. Політики на рівні observation configuration
(наприклад, пріоритетне збереження fault/command records) мають бути
реалізовані вище, де є metadata subscription/priority, а не заховані в control tick.

`CsExecutionEventListener` може бачити подію невдалого tick-а до того, як
власник отримає `tick_failed`. Consumer, якому потрібні лише committed
records, фільтрує їх за transaction status перед записом або forwarding.
