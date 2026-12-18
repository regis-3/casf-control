# Одиниці виміру та timing

Числовий тип `f32` не описує фізичний зміст значення. Functional schema має
окремо вказувати одиницю сигналу, порту та параметра.

```json
{
  "in": {
    "imu.gyro_x": "f32",
    "target.yaw": "f32"
  },
  "units": {
    "in.imu.gyro_x": "rad/s",
    "in.target.yaw": "rad",
    "gyro.yaw.error": "rad",
    "gyro.yaw.output": "mA"
  }
}
```

Одиниця є metadata сигналу, а не частиною runtime value. Observation може
додавати unit до descriptor-а або event record, але не повинна пакувати його в
кожне числове значення.

## Python/host

На Python-рівні CASF може використовувати `Pint` для:

- перевірки сумісності одиниць на links;
- конверсії конфігураційних параметрів у canonical units;
- перевірки одиниць під час SIL, replay та генерації artifact-а.

`Pint` не є залежністю STM32 runtime. Після компіляції artifact містить
нормалізовані числові параметри та компактний unit metadata/ID, якщо runtime або
diagnostics потребують цієї інформації.

## Timing

Для часу використовуються явні поля з одиницею в назві:

```text
timestamp_us — timestamp події
dt_us        — часовий крок execution domain
duration_us  — тривалість виконання
```

У functional schema timing contract може задавати `period_us` або
`frequency_hz`; loader нормалізує це до внутрішнього періоду. Scheduler і
джерело clock залишаються application/runtime відповідальністю.

## Межа відповідальності

```text
functional schema
  → unit contract сигналів і параметрів

casf-control Python
  → перевірка та нормалізація через Pint

compiled artifact
  → canonical numeric values + optional unit IDs

casf-runtime / STM32
  → виконання без Pint
```

Автоматичні unit-converter nodes не додаються для кожної конверсії. Конверсія
виконується під час підготовки конфігурації або явно оформлюється окремим
математичним вузлом, якщо вона є частиною control behavior.
