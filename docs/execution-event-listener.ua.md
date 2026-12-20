# Execution event listener

`CsExecutionEventListener` є realtime callback boundary між execution table та
observation/event sink. Назва навмисно generic: `node_step` є лише першим
реалізованим видом події. Подальші події можуть описувати CDC, committed/failed
tick, functional event або diagnostic fault.

## Контракт

Listener отримує typed `CsExecutionEvent` і виконується на тому самому шляху,
де працює execution table. Для `CS_EXECUTION_EVENT_NODE_STEP` callback
викликається одразу після валідації output node-а та до наступної інструкції.
Тому значення вже скопійоване в event до можливого reuse physical slot-а.

Listener не має права:

- алокувати пам'ять;
- чекати transport, file, socket або mutex;
- змінювати `CsExecutionSession`, node state чи control values;
- запускати інший execution tick.

Його задача — зробити bounded copy у заздалегідь підготовлений sink або
підняти локальний counter. Реальний transport, serialization та blocking
drain виконуються після control tick.

## Transaction semantics

Listener бачить успішні node outputs поточної спроби до завершення всього tick-а.
Якщо наступний node або commit завершиться помилкою, спостерігач може вже мати
подію попереднього node-а. `tick_failed`/`tick_committed` у наступному шарі
визначає результат транзакції; споживачі replay повинні корелювати події за
`tick` і transaction status.

Це свідоме розділення: tap не затримує execution і не зберігає необмежену
історію. Якщо потрібні лише committed observations, collector відкидає
події невдалого tick-а після отримання його status.

## Межа шарів

```text
execution table
    -> CsExecutionEventListener
    -> bounded observation collector/sink
    -> neutral Event protocol
    -> control-agent / transport / client
```

`CsExecutionEventListener` не є transport API, не є reducer і не є частиною
functional control equation.
