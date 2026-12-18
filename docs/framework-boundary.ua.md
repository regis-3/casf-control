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
| System / `casf-runtime` | Communication, IPC, device lifecycle, event dispatch і platform contracts |
| Application / CASF Engine | CASF-control models, compiler, artifacts, execution graph і application protocols |
| Tasks | Agent/service, orchestration і зовнішня policy |

`casf-protocol` не є п’ятим runtime-рівнем: його універсальні контракти можуть
використовувати System і Application. `casf-control` є tooling/model частиною
Application/CASF Engine, а `casf-runtime` — System layer. `control-agent` є
Task/service-рівнем, навіть якщо конкретна реалізація працює поруч із runtime.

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
- Agent може використовувати protocol, CASF artifacts і runtime APIs, але не є
  частиною математичної моделі.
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

## Правило розміщення нового коду

Якщо код описує універсальний контракт або механізм виконання — він може бути
у CASF. Якщо код відповідає на питання «що робить цей конкретний пристрій» —
він має бути в product application layer.

Цей документ не визначає конкретні команди, поля повідомлень чи transport.
