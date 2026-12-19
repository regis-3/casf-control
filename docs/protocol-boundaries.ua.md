# Межі протоколів CASF

Transport може бути спільним, але семантика повідомлень розділяється на два
контракти.

## Universal control protocol

Control-chain є topology/routing/dependency model, а не окремий wire protocol.
Один universal control protocol працює між control-chain items і mounted
objects та адресує target через object/control-chain path. Він переносить:

- команди та їх payload;
- lifecycle/state transitions і handover;
- запуск, зупинку, pause/resume та reload tasks;
- stage/validate/activate/rollback artifacts і functional schemas;
- зміну runtime configuration і параметрів;
- capabilities, object descriptors і browse/list queries;
- control faults і acknowledgements.

Команда запуску functional schema не повинна знати, чи schema виконується
локально, на device-agent або на іншій control-chain item. Це визначається
deployment routing і capabilities target-а. Протокол не знає внутрішньої
математики CASF pipeline, але може передати artifact/config для його запуску.

Мінімальна структура control request містить `version`, `plane: control`,
`request_id`, `target`, `command` і `payload`. Response містить `request_id`,
`status`, `payload` та `error` для `rejected/failed`. Назви command залишаються
розширюваними рядками; transport не входить у ці структури.

## Functional-schema observation protocol

Цей рівень описує виконання functional schema та призначений для logging,
metrics, diagnostics, trace і visualization. Він переносить:

- signal samples і node outputs;
- node state/state fields;
- execution timing (`timestamp`, `dt`, `sequence`);
- declared functional events and bounded trace records;
- faults, counters і bounded trace events.

Він посилається на functional `path`/node OID і не повинен перетворювати
telemetry event на control command.

Мінімальна observation event structure містить `version`, `plane: observation`,
`event_id`, `source`, `kind`, `value`, `timestamp`, `sequence` і `metadata`.
Для functional event додатково використовується `event_name`, який має бути
оголошений у відповідному Pipeline event catalog.
`kind` може бути `signal`, `metric`, `log`, `diagnostic`, `trace`, `state` або
розширеним application kind.

Для metric observation `signal`/`source` ідентифікує вимірювану величину,
а `value` містить її один конкретний sample. Це не означає автоматичну
агрегацію: average, counter або histogram є окремою похідною операцією
зовнішнього consumer-а.

Observation collector може передати bounded batch у цей protocol через
`drain_protocol()`. Метод лише перетворює вже накопичені записи і не виконує
transport або control actions.

## Спільний transport

Обидва контракти можуть використовувати один SPI, Unix socket, UART, CAN або
інший transport і навіть спільний binary envelope. Envelope повинен мати
version і message kind/plane, щоб receiver відрізняв `control` від
`observation`. Control-agent може маршрутизувати обидва типи, але правила
permissions, buffering, rate limits і persistence для них задаються окремо.

Конкретний transport packet format і adapters залишаються поза
`casf-control`; тут фіксується лише semantic separation.

## Deployment namespaces і loader

`hardware`, `software/application` та `hypervisor/system` — це namespaces
глобального object tree/deployment, а не додаткові CASF-рівні. Deployment може
використовувати лише потрібні namespaces.

Loader/orchestrator читає deployment і виконує bounded lifecycle:

1. discover/validate доступні namespaces, providers і capabilities;
2. initialize hardware/system objects, які реально потрібні deployment;
3. load/stage software, artifacts і functional schemas;
4. explicit activate tasks/schemas;
5. start окремі observation subscriptions.

Якщо hypervisor/system service або software component не використовується,
loader не повинен його створювати лише через наявність у framework. На малому
target lifecycle може бути compile-time/static, на host — динамічним, але
control request і deployment semantics залишаються однаковими.

Hypervisor/orchestrator може запускати доступну йому частину всіх чотирьох
CASF-рівнів у dependency order: Hardware → System → Application → Tasks. Для
кожного deployment він формує scoped view — тільки descriptors і capabilities,
дозволені його власним scope та підлеглим items. Він не отримує автоматичного
доступу до прихованої реалізації об'єктів і не стає п'ятим CASF-рівнем.

Control-chain item може бути standalone. Тоді вона володіє власним deployment
manifest, artifacts і lifecycle. Якщо item має підлеглі items, її manifest
може посилатися на child manifests, але не копіює їхню внутрішню конфігурацію;
кожен child зберігає власну частину конфігурації та може мати незалежний
lifecycle у межах дозволеного scope.

Startup policy item також є явною частиною deployment contract:
`resume_active` відновлює останній валідний active bundle після reboot без
очікування сервера; `wait_for_command` залишає item пасивною до зовнішньої
команди `start`/`resume`. Наявність локального manifest не означає його
автоматичну активацію.

Bounded lifecycle item має transport-independent transitions:
`discover → validate → stage → activate`, а після активації — `start`, `stop`,
`resume`, `rollback`. Transport лише доставляє команду; він не змінює semantics
переходів або правила ownership manifest.

`control-agent` має explicit onboarding boundary: за замовчуванням він
disabled; локальна конфігурація або власний provisioning/UI interface вмикає
endpoint, identity, trust/credential reference і reconnect policy. Після цього
agent сам робить outbound connect та register(capabilities) після reboot.
Central service може залишити його в `pending approval`; автоматичне
підключення не означає автоматичну довіру або активацію задач.

Мінімальний runtime onboarding contract має `AgentBootstrapConfig` (endpoint,
stable identity, `credential_ref`, enabled/startup/reconnect policy),
`AgentRegistrationRequest` (identity, platform, capabilities) і
`AgentRegistrationResponse` зі статусом `accepted`, `pending` або `rejected`.
Credential secret у цих структурах не передається.

Цей contract реалізується на runtime boundary (у `casf-runtime`), а не в
functional control model. Local config loader приймає decoded mapping і
повертає typed `AgentBootstrapConfig`; він не залежить від JSON/YAML parser або
filesystem.
Відсутній чи `enabled: false` config повертає disabled/no-config state і не
запускає auto-connect. Увімкнений config зобов'язаний мати `agent_id`, endpoint
і `credential_ref`.

Agent є execution/service wrapper, а не спеціальний тип control-chain item або
functional node. Він може містити одну чи кілька control-chain items,
functional schemas та їхній runtime. Onboarding, reconnect, registration,
transport і local configuration належать wrapper-рівню; підлегла control-chain
item не повинна знати, на якій target platform її запустили всередині agent.

Wrapper lifecycle має бути явним: `disabled → configured → connecting →
pending_approval → connected`. Відмова повертає wrapper у `configured`,
розрив — у `stopped`, `disable` повертає у `disabled`, а `revoke` є terminal
state до зовнішнього re-provisioning. Це lifecycle agent service, не lifecycle
functional node.
