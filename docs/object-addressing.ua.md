# Адресація об’єктів функціональної схеми

У моделі CASF кожен вузол має локальний `id`, унікальний серед дочірніх
об’єктів одного батьківського вузла. Повна адреса утворюється з ієрархії
батьківських вузлів і називається `path`.

```text
id: pid
path: application.gyro_control.yaw_pipeline.pid
type: PID
```

`id` є локальним ім’ям екземпляра, а `type` визначає його реалізацію або
контракт вузла. Не слід змішувати `type` з адресою екземпляра.

Порти адресуються додаванням імені порту:

```text
application.gyro_control.yaw_pipeline.pid.error
application.gyro_control.yaw_pipeline.pid.output
```

Метрики та інші спостережувані значення можуть бути дочірніми адресами
вузла:

```text
application.gyro_control.yaw_pipeline.pid.metrics.integral
```

Повний `path` є канонічним ідентифікатором для конфігурації, логів,
візуалізації, зв’язування сигналів і посилань між будь-якими об’єктами
системи. Він не обмежений telemetry. Для компактних embedded-повідомлень
той самий шлях може мати ієрархічне числове представлення NID. Відповідність
між NID і повним шляхом належить схемі або конфігурації розгортання.

Фізичні об’єкти та функціональні вузли можуть мати різні корені, наприклад
`hardware.device.sensor1` і
`application.control.pipeline.pid`. Зв’язок між ними описується
сигналами та портами, а не змішуванням їхніх локальних ідентифікаторів.

Це functional-schema addressing і воно не повинно змішуватися з OID об'єктів
deployment у `casf-runtime`. У functional schema canonical address — це
текстовий `path`, а `CsNodeOid` є компактним числовим NID цього path. Якщо
deployment також має OID для hardware, system або control-chain item, зв'язок
між адресами задається окремим deployment mapping; автоматичної тотожності між
ними немає.

## Глобальне дерево об'єктів і змонтовані провайдери

CASF може працювати з глобальним object tree, не знаючи внутрішньої природи
кожного об'єкта. Запис дерева має адресу, descriptor, capabilities, дочірні
об'єкти та доступні операції читання, запису, subscribe або execute. Реалізацію
під цією адресою надає provider/adapter.

Тому в одному дереві можуть бути:

- власний functional `CsNode` і його ports/signals;
- змонтоване дерево SNMP або OPC UA;
- virtual filesystem Linux;
- hardware/system object або віддалений agent.

CASF-control працює з контрактом об'єкта та його адресою, а не з протоколом
SNMP, OPC UA, VFS чи конкретною структурою backend. Provider може створювати
вузли динамічно, але їхні адреси й capabilities повинні бути стабільними на
час дії subscription або control operation. Functional graph може посилатися
на об'єкт дерева через окремий object reference; це не робить зовнішній об'єкт
`CsNode` і не вимагає знати його реалізацію.

Provider може бути повноцінним bridge до SNMP/OPC UA/VFS або компактним
system-level registry на STM32. В останньому випадку entries краще задавати
статично чи compile-time, а кількість children, розмір payload, частоту
subscription і час операції обмежувати ресурсами deployment.

## Джерело події

`Event.source` посилається на вже існуючий об’єкт цього дерева. Event не
створює окрему адресу і не додає ще одну ієрархію. Наприклад, сигнал
`application.gyro_control.yaw_pipeline.rate` може бути джерелом події
`signal.sample`, а змонтований об’єкт `hardware.imu0.status` — джерелом
`diagnostic.sample`.

`Event.type` описує семантику повідомлення, а не тип об’єкта дерева:
`signal.sample` і `metric.sample` — це event types, тоді як `PID`, `IMU` або
`device` — object types у descriptor-ах.

Це поки контракт і test stub, а не реалізація цих backend-ів. Набір реальних
operations не фіксуємо, доки не стане зрозуміло, які саме object queries та
commands потрібні control-agent і visualization.

Для перевірки контракту вже є `StaticObjectProvider` — bounded in-memory
reference implementation з `register`, `describe` і `list_children`. Його можна
використовувати для конфігурацій, host-тестів і майбутнього compile-time
registry на STM32; це не прив'язує CASF до конкретного backend protocol.
