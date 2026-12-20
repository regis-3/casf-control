# Модель задач і запуску CASF

Цей документ фіксує мінімальну межу між функціональною схемою, виконанням
pipeline та application-level обв'язкою. Він не вводить DMA, IRQ або повний
системний scheduler.

## Functional schema

Functional schema описує control behavior: входи, виходи, вузли, links та
логічні execution domains. Domain є execution context, а не thread або OS task.
Він задає timing/activation contract, потрібний для `dt`, інтеграторів і
фільтрів.

```json
{
  "domains": {
    "control_1khz": {
      "activation": {"kind": "manual", "nominal_period_us": 1000},
      "min_dt_us": 500,
      "max_dt_us": 10000
    },
    "imu_processing": {
      "activation": {"kind": "manual"}
    }
  }
}
```

У майбутньому `manual` може бути замінено або реалізовано через timer, DMA,
IRQ, socket чи інше джерело. Functional schema не знає, яке саме джерело
використано.

## Task/application wrapper

Application-level `TaskSpec` визначає, як pipeline запустити:

- який pipeline payload завантажити;
- які input/output bindings використати;
- які domains активувати;
- resource request для task-а;
- які observation subscriptions увімкнути.

Observation, trace, metrics і diagnostics належать цьому рівню, бо саме
обв'язка знає, куди передавати дані та скільки пам'яті дозволити для буфера.

У signal observation `signal` визначає, що вимірюється, а `value` є одним
конкретним sample цього signal у вказаному tick/time. Metric observation
вмикається явно через `kind: metric`; це означає, що producer уже надав
метричне значення, а не що collector має його обчислити. Collector не рахує
average, `Counter` або інший reducer: кожен прийнятий sample залишається
окремим bounded record.

У protocol layer один такий record має тип `Event`:

```json
{
  "type": "signal.sample",
  "source": "pipeline.gyro.yaw.rate",
  "payload": 0.12,
  "timestamp": 12.5,
  "sequence": 42,
  "metadata": {"unit": "rad/s"}
}
```

`Event` не є командою, task або подією керування сам по собі. `payload` — дані
конкретної події; `type` визначає семантику (`signal.sample`, `metric.sample`,
`functional.event`, `diagnostic.sample` або `trace.sample`). Для
`functional.event` ім'я події передається всередині payload.

Внутрішні callback-и executor-а (`node_step`, `tick_committed`, `tick_failed`)
є execution stream і можуть мати службові поля, потрібні самому runtime.
`ObservationCollector` відбирає з цього stream дозволені значення та формує
нейтральні `Event` для зовнішнього sink-а. Внутрішній callback не є wire
форматом і не повинен протікати до transport без такого перетворення.

```json
{
  "id": "gyro_control_task",
  "kind": "control",
  "pipeline": "gyro_control",
  "execution": {"storage_policy": "stable_slots"},
  "resources": {
    "runtime_memory_bytes": 8192,
    "trace_memory_bytes": 16384
  },
  "observation": {
    "scope": ["imu.*", "gyro.*", "diagnostics.*"],
    "subscriptions": [
      {
        "id": "control_metrics",
        "selectors": "gyro.*",
        "kind": "metric",
        "rate_hz": 100,
        "decimation": 1
      }
    ]
  }
}
```

Поки domains активуються application-level ручними викликами executor-а:

```text
executor.step(domain="imu_processing", inputs=...)
executor.step(domain="control_1khz", inputs=..., dt=...)
```

## Runtime

`casf-runtime` виконує pipeline payload і приймає runtime binding. Він не повинен
вимагати конкретний timer або DMA на рівні CASF API. Platform backend пізніше
може надати такі джерела запуску.

`ExecutionStorageSchema` є внутрішнім описом pipeline execution: signal lifetime,
logical-to-physical slot mapping і потрібні pools. Це не окремий authored
application config.

`casf-runtime` окремо надає системні ресурси: memory regions, scheduler,
timers, DMA та transport. Їх конкретне розміщення не входить у functional
schema.

## Базові рішення

- functional schema не знає про SPI, Unix socket, DMA, IRQ або Linux;
- `stable_slots` є default storage policy;
- lifetime-based slot reuse — окрема opt-in оптимізація;
- observation не змінює control execution і не визначає physical slot layout;
- повний event/trace потік завжди bounded;
- manual activation є першим runtime шляхом до появи повного системного ядра.
