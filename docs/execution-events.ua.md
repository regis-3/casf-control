# Події виконання CASF

Signal є лише значенням. Для діагностики та replay потрібна подія виконання:
факт того, що конкретний node був виконаний у конкретному tick-у, з певними
входами, параметрами та результатом.

## Event envelope

Кожна подія має спільний нейтральний envelope:

```text
type      — семантика події: signal.sample, metric.sample, functional.event, ...
source    — logical OID/path джерела
payload   — дані події; форма залежить від type
timestamp — monotonic timestamp або timestamp pair
sequence  — порядок події у потоці
metadata  — optional службові поля: tick, dt, subscription, attempt_id
```

`type`, `source` і `payload` є базовим інтерфейсом. `timestamp`, `sequence` та
`metadata` потрібні для ordering, replay і діагностики, але не змінюють семантику
payload. Значення події є typed payload, а не довільний текстовий log.

У configuration поле subscription `kind` описує, що саме збирати. Після drain
воно розгортається в event `type`: `signal` → `signal.sample`, `metric` →
`metric.sample`, `event` → `functional.event`. Це різні рівні одного контракту,
а не дві паралельні системи типів.

Для `functional.event` `source` залишається адресою об’єкта, який опублікував
подію. Ім’я на кшталт `sample.ready` є частиною payload і не створює нового
вузла в object tree.

Після selection/decimation observation records проходять через bounded buffer. Його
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

Для штатного потоку використовуються binary frames і dictionary pipeline:
імена/OID не повторюються в кожній події, а передаються як компактні індекси.
Timestamp може бути delta від попереднього tick-а.

Для довгого replay краще записувати зовнішні inputs, commands, timing,
configuration revisions і faults, а внутрішній pipeline відтворювати на host.
Повний внутрішній node trace потрібен лише для перевірки розбіжності або
короткого debug burst.

Pipeline може опублікувати лише event із власного event catalog через
`ExecutionSession.publish_event(event_name, payload)`. Публікація додає
`functional_event` у session stream, але не змінює state, signal slots або
порядок виконання control tick.

Hardware/runtime events (SPI, IMU, DMA, transport faults) не належать до цього
catalog і визначаються на device/runtime boundary.

## Observation configuration

Event collection повністю задається `ObservationConfig`, а не умовами,
зашитими в operator code. Config може містити subscriptions і
змінюватися окремою командою observation/control. Названі debug policies є
лише готовими presets, які розгортаються у цю config.

Event trigger не оголошує нову подію. Його `name` має посилатися на event,
заздалегідь оголошений у Pipeline event catalog. Runtime binding
відхиляє observation configuration, якщо така подія відсутня в catalog.
Якщо config містить `pipeline`, його ідентифікатор також має збігатися з
ідентифікатором pipeline під час binding.

```text
mode: summary | metrics | trace | replay
subscriptions: [signal/node OID або bounded glob]
decimation та optional `rate_hz` за timestamp execution event
trigger: condition, start, stop
`max_records_per_subscription`: bounded record capacity для однієї subscription
priority: fault > command > metrics
overflow: drop_low_priority | stop_trace | fault
destination: stream | ring_buffer
```

Для окремого functional event selector використовує namespace `event:`,
наприклад `event:sample.*`. Такий selector materialize-ить сам event payload;
він не запускає наступний control tick.

На пристрій glob приходить уже розгорнутим у bounded explicit list. Config
не змінює functional schema, execution order чи control parameters — він лише
визначає, які execution events materialize-яться та передаються назовні.

`decimation` рахує node-step events. `rate_hz` є per-subscription upper bound, а
`max_event_rate` — global upper bound для emitted
observations за monotonic event timestamp; він не створює timer і не запускає
окремий потік. Якщо timestamp відсутній або рухається назад, collector
відхиляє event.

`max_records_per_subscription` обмежує кількість прийнятих sink-ом records для
конкретної subscription. Після досягнення ліміту subscription мовчки перестає materialize-ити нові
observations; новий збір потребує нової configuration/collector instance.

Execution callback лише додає records у bounded buffer. Зовнішній transport або
recorder забирає їх окремим polling-кроком через `drain(max_records=N)`.
Collector не викликає transport, файл або socket усередині control tick.

## Memory budget

Observation configuration не має права неявно резервувати необмежену RAM. У
configuration або
pipeline capabilities задається бюджет:

```text
max_buffer_bytes
max_events
max_event_rate
```

Runtime перевіряє бюджет під час активації configuration. Якщо configuration не влазить,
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
