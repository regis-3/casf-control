# Модель задач і запуску CASF

Цей документ фіксує мінімальну межу між функціональною схемою, виконанням
artifact-а та application-level обв'язкою. Він не вводить DMA, IRQ або повний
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

Application-level `TaskSpec` визначає, як artifact запустити:

- який artifact завантажити;
- які input/output bindings використати;
- які domains активувати;
- resource request для task-а;
- які observation subscriptions увімкнути.

Observation, trace, metrics і diagnostics належать цьому рівню, бо саме
обв'язка знає, куди передавати дані та скільки пам'яті дозволити для буфера.

У metric observation `signal` визначає, що вимірюється, а `value` є одним
конкретним sample цього signal у вказаному tick/time. Collector не рахує
average, `Counter` або інший reducer: кожен прийнятий sample залишається
окремим bounded record.

```json
{
  "id": "gyro_control_task",
  "kind": "control",
  "artifact": "gyro_control",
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
        "select": "gyro.*",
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

`casf-runtime` виконує artifact і приймає runtime binding. Він не повинен
вимагати конкретний timer або DMA на рівні CASF API. Platform backend пізніше
може надати такі джерела запуску.

`ExecutionStorageSchema` є внутрішнім описом artifact-а: signal lifetime,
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
