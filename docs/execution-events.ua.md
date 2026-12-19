# Події виконання CASF

Signal є лише значенням. Для діагностики та replay потрібна подія виконання:
факт того, що конкретний node був виконаний у конкретному tick-у, з певними
входами, параметрами та результатом.

## Event envelope

Кожна подія має спільний заголовок:

```text
event_id       — монотонний ідентифікатор події у джерелі
tick_id        — ідентифікатор control tick-а
sequence       — порядок події всередині tick-а
timestamp      — monotonic timestamp або timestamp pair
dt             — фактичний dt домену
artifact_id    — ідентифікатор execution artifact
schema_version — версія функціональної схеми
source_oid     — OID пристрою/сервісу
node_oid       — OID виконаного вузла
event_kind     — node_step, cdc_read, cdc_write, command, fault, ...
status         — success/fault/skipped
```

Значення події є typed payload, а не довільний текстовий log.

Після reducer-ів observation records проходять через bounded buffer. Його
ліміти задаються `max_events` та `max_buffer_bytes`; це обмеження observation
потоку, а не execution storage і не кількість логічних signal slot-ів.
Overflow policy визначає, що робити при переповненні: відкинути низький
пріоритет, зупинити trace або підняти fault. Control tick не очікує звільнення
буфера і не блокується через telemetry.

## Node step event

Для `node_step` payload містить:

```text
inputs:  [{signal_oid, value}]
outputs: [{signal_oid, value}]
parameters_revision
```

Входи та виходи посилаються на стабільні signal OID з execution table. Значення
дублюються в події саме для replay; одного посилання на поточний slot
недостатньо, бо slot може змінитися після наступного node.

## Що відправляється

На STM32 подія створюється після успішного виконання node. Далі можливі два
режими:

1. `stream`: подія одразу передається control-agent/transport layer;
2. `buffered`: подія записується в bounded ring buffer і передається пізніше.

Control loop не повинен блокуватися через повільний transport. Тому envelope
має містити sequence number, а переповнення buffer повинно бути явною fault/
counter подією, а не мовчазною втратою даних.

Для гарантованого replay потрібні або достатній buffer/backpressure, або
явна політика `lossy diagnostics`. Командний і fault events не можна губити
за тією ж політикою, що й high-rate metrics.

## Рівні деталізації

- `off` — тільки command/fault summary;
- `tick` — tick start/end, inputs, outputs, faults;
- `node` — подія після кожного node step;
- `replay` — node events з inputs, outputs, timing і parameter revision.

Профіль задається ззовні та не змінює математичну поведінку pipeline.
Execution table зберігає стабільні logical signal/node OID; storage backend
може бути compact, але event payload формується до того, як значення буде
перезаписано наступним node.

## Висока частота

Повний node stream не є штатним telemetry режимом. Для pipeline з 340 node-ами
на частоті 1 kHz це близько 340 000 node events за секунду ще до payload.
Тому режими мають бути такими:

- `summary` — tick status, timing, commands і fault counters;
- `metrics` — allowlist сигналів із заданою частотою та decimation;
- `trace` — allowlist node/signal events, зазвичай burst або trigger-only;
- `replay` — повний event stream лише під час короткої діагностичної сесії.

Для штатного потоку використовуються binary frames і dictionary artifact-а:
імена/OID не повторюються в кожній події, а передаються як компактні індекси.
Timestamp може бути delta від попереднього tick-а.

Для довгого replay краще записувати зовнішні inputs, commands, timing,
configuration revisions і faults, а внутрішній pipeline відтворювати на host.
Повний внутрішній node trace потрібен лише для перевірки розбіжності або
короткого debug burst.

## Конфігурація event profile

Event collection повністю задається `ObservationConfig`, а не умовами,
зашитими в operator code. Config може містити subscriptions/rules і
змінюватися окремою командою observation/control. Названі debug profiles є
лише готовими presets, які розгортаються у цю config.

```text
mode: summary | metrics | trace | replay
subscriptions: [signal/node OID або bounded glob]
sample_period / decimation
trigger: condition, start, stop
burst: duration або event capacity
priority: fault > command > metrics
overflow: drop_low_priority | stop_trace | fault
destination: stream | ring_buffer
```

На пристрій glob приходить уже розгорнутим у bounded explicit list. Config
не змінює functional schema, execution order чи control parameters — він лише
визначає, які execution events materialize-яться та передаються назовні.

## Memory budget

Event profile не має права неявно резервувати необмежену RAM. У profile або
artifact capabilities задається бюджет:

```text
max_buffer_bytes
max_events
max_event_rate
```

Runtime перевіряє бюджет під час активації profile. Якщо profile не влазить,
команда відхиляється до початку збору даних.

Штатні правила storage:

- `summary` не резервує event ring;
- `stream` має лише bounded TX frame queue;
- `metrics` резервує ring пропорційно вибраним сигналам і decimation;
- `trace` резервує короткий bounded burst;
- `replay` може зберігати лише inputs/commands/config revisions, а повний
  internal trace передається назовні або вмикається на короткий час.

Переповнення є typed status/counter event. Воно не повинно мовчки збільшувати
пам'ять і не повинно блокувати control tick.

## Межа відповідальності

- CASF runtime створює typed execution events.
- CASF transport envelope передає їх без прив'язки до SPI/UART/CAN.
- control-agent буферизує, підтверджує sequence і пересилає події далі.
- server/collector зберігає події для replay, metrics та visualization.

Це окремий event stream, а не заміна звичайній telemetry subscription.
