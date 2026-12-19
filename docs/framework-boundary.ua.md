# Межа між framework і конкретною системою

## Загальне правило

Компонент належить до framework, якщо його можна використати без конкретного
продукту, сенсорів, transport, плати або конкретних назв об’єктів. Компонент, який
описує поведінку конкретного пристрою, належить application layer.

## Рівні

Базовою архітектурою є чотири рівні CASF Runtime:

```text
Hardware → System / CASF Runtime → Application / CASF Engine → Tasks
```

| Рівень | Відповідальність |
| --- | --- |
| Hardware | SPI/UART/CAN та інші фізичні drivers |
| System / `casf-runtime` | Communication, IPC, service/agent wrapper lifecycle, event dispatch і platform contracts |
| Application / CASF Engine | CASF-control models, compiler, artifacts, execution graph і application protocols |
| Tasks | Concrete control tasks, orchestration і product-specific policy |

`casf-protocol` не є п’ятим runtime-рівнем: його універсальні контракти можуть
використовувати System і Application. `casf-control` є tooling/model частиною
Application/CASF Engine, а `casf-runtime` — System layer. `control-agent` є
deployment role/container, а не окремим CASF-рівнем: його generic service
wrapper належить System/runtime layer, а control-chain items і product policy
всередині нього належать Application/Tasks.

Generic lifecycle/control/onboarding/deployment protocol має бути визначений у
`casf-runtime`, оскільки він застосовується до всіх чотирьох рівнів. У цьому
repository залишаються functional-schema contracts, node/signal semantics,
execution artifacts і functional observation semantics; вони можуть бути
payload-ами runtime protocol. Це не означає package dependency: `casf-control`
має залишатися standalone, а сумісність забезпечується versioned neutral
contracts, serialized artifacts і узгодженим ABI.

Kubernetes може бути зовнішнім optional adapter-ом, але не dependency цього
repository. Він може запускати Application workloads через mapping CASF
artifacts/deployment contracts на власні resources.

Системний `DeploymentSupervisor` не належить до functional model цього
repository. CASF-control лише створює artifacts, які supervisor може stage та
activate через neutral runtime contract.

## Runtime і моделі

`casf-runtime` надає execution interfaces та primitives: lifecycle, events,
resources, contexts, dispatch і platform integration. Він не повинен містити
конкретну control- або FSM-модель.

Модулі на кшталт `casf-control`, `casf-fsm` чи `casf-automata` описують моделі,
їхню валідацію, lowering і artifacts. Runtime може виконувати їх через спільні
інтерфейси, але не повинен залежати від конкретної моделі.

Конкретні стани, схеми й device semantics належать product application, навіть
якщо вони побудовані на reusable CASF-моделі.

## Межа залежностей

- Загальний protocol не повинен залежати від CASF-моделі.
- `casf-control` не повинен знати про transport або конкретну плату.
- `casf-runtime` не повинен знати product-specific device semantics або modes.
- Agent wrapper може використовувати protocol, CASF artifacts і runtime APIs,
  але не є частиною математичної моделі. Внутрішні items залишаються
  platform-neutral.
- CASF artifact є лише одним типом payload у загальному protocol.

## Routing і dispatch

Ланка керування може приймати рішення, кому передати повідомлення або яку
локальну функцію викликати. Це належить до generic routing/dispatch layer, а не
до CASF execution graph. CASF graph маршрутизує сигнали між вузлами, тоді як
control-link layer маршрутизує повідомлення між об’єктами або endpoint-ами.

Конкретна policy маршрутизації може належати runtime або application, залежно
від того, чи вона універсальна, чи описує конкретну топологію пристрою. На
цьому етапі фіксується лише розділення цих понять; формат policy і правила
автоматичного делегування залишаються відкритими.

### Object tree

Окремим generic-контрактом CASF може надавати глобальне дерево об'єктів. CASF
бачить адресу, descriptor, capabilities, children і доступні операції, але не
знає, чи реалізує об'єкт SNMP, OPC UA, virtual filesystem, hardware driver або
віддалений agent. Такі піддерева монтуються через provider/adapter.

`CsNode` залишається executable functional node. Зовнішній об'єкт дерева не
стає `CsNode` лише через те, що його можна адресувати або підписатися на його
значення. Functional graph посилається на нього через object reference, а
protocol-specific implementation залишається за межами `casf-control`.

Інтеграція з SNMP, OPC UA, Linux VFS або подібними системами можлива через
окремі provider/adapters. Вони можуть бути частиною system/application
integration, але не повинні ставати залежністю ядра `casf-control`.

На STM32 той самий контракт можна реалізувати спрощено на System-рівні:
статичний або compile-time object registry, bounded descriptors, локальні
read/write/subscribe/execute operations і transport adapter. Повний SNMP/OPC UA
stack для цього не потрібен; важливо зберегти однакову адресу, capabilities та
семантику помилок на межі provider-а.

На поточному етапі реалізуються лише generic interfaces і test doubles. Реальні
SNMP, OPC UA, VFS або STM32 protocol adapters не входять у цю задачу. STM32
stub можна додати окремо лише для перевірки bounded System boundary, коли буде
визначено конкретний набір потрібних operations.

Окремо існують два semantic protocol planes: universal control protocol і
functional-schema observation protocol. Universal control protocol охоплює
керування control-chain items, tasks, artifacts і запуск functional schemas.
Вони можуть мати спільний transport, але control commands не змішуються з
signal metrics, logs, diagnostics або visualization events. Деталі зафіксовані
в `protocol-boundaries.ua.md`.

Namespaces `hardware`, `software/application` і `hypervisor/system` належать
deployment/object-tree моделі, а не додають нові CASF-рівні. Loader/orchestrator
має ініціалізувати та завантажувати лише заявлені об'єкти, providers, services і
artifacts, після чого окремо активувати tasks та functional schemas. Hypervisor
може запускати всі чотири рівні в межах доступного scope, але не отримує
доступу до внутрішньої реалізації підлеглих objects.

Режим запуску item (`resume_active` або `wait_for_command`) належить до
deployment/lifecycle contract. Він не змінює functional schema і не повинен
бути захований у transport adapter.

## Правило розміщення нового коду

Якщо код описує універсальний контракт або механізм виконання — він може бути
у CASF. Якщо код відповідає на питання «що робить цей конкретний пристрій» —
він має бути в product application layer.

Цей документ не визначає конкретні команди, поля повідомлень чи transport.

`DeploymentSupervisor` є optional runtime component: його відсутність не
повинна змінювати functional artifact або робити agent/control-chain item
непридатними до ручного чи static запуску.
