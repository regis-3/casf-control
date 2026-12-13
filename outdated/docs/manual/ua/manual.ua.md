# Мануал `control_model`: такти, CDC та знімки стану

[English version](../eng/manual.md) · [Український README](../../../../README.ua.md) · [English README](../../../../README.md)

Цей документ описує архівний API під `outdated/`. Поточне ядро, табличне виконання та формати SPI описані в [мануалі розробника](../../../../docs/developer-guide.ua.md). Використання результату на STM32 — окремий приклад застосування. Цілі архітектури й вимоги наведені у [специфікації](../../../../docs/specification.ua.md).

`CASF` — назва всього проєкту; цей компонент має предметну назву `control_model`. Python-пакет імпортується як `control_model`, а спільні C-функції й типи мають префікс `control_model_` / `ControlModel`. Назви з `casf` не входять в API моделі.

## Карта компонентів

| Каталог | Що в ньому знаходиться | Від чого залежить |
| --- | --- | --- |
| `../../../outdated/control_model` | `Node`, `Link`, `Domain`, `BlockSchema`: опис схеми без виконання | Стандартна бібліотека Python |
| `../../../outdated/control_model` | `SchemaCompiler`, проміжні `Instruction`, розріз за `target_unit`, генератор C-таблиць | Модель та контракти операторів |
| `../../../outdated/control_model` | `SlicedModel`, `CompiledPlan`, `ExecutionState`, `Pipeline`, Python-оператори, CDC-канали, `DirectRunner` і `TableRunner` | Модель та підготовлений план |
| `../../../outdated/c_runtime` | Статичні C-оператори, CDC і виконання згенерованих таблиць | Заголовки C та математична бібліотека |
| `../../../outdated/control_model` | Події, планувальник, запис стану й телеметрія | Виконання моделі |

Звичайний шлях даних: **опис моделі → компілятор → `Pipeline` → Python або C-виконання**. Симуляція викликає той самий `Pipeline` і додає час, події та телеметрію навколо нього. Для Python використовуйте `from control_model.compiler import SchemaCompiler`, `from control_model.execution import Pipeline`, `from control_model.simulation import SimulationRunner`. Старі імпорти `casf_control.*` замінено; семантика такту збережена. Зміни публічного API симуляції й розрізу описані в [частині про інтеграцію](manual-integration.ua.md). Стан перенесення історичного коду — в [аудиті](../../migration-audit.ua.md).

```mermaid
flowchart LR
    Schema[Схема JSON] --> Compiler[SchemaCompiler: перевірка і розгортання]
    Compiler --> Plan[CompiledPlan: незмінний граф і адреси]
    Plan --> Py[Pipeline + ExecutionState]
    Plan --> Export[Експортер C]
    Py --> Sim[Симуляція, телеметрія, тести]
    Export --> Tables[Статичні таблиці та масиви C]
    Tables --> Runtime[Спільні оператори й C-виконавець]
    Runtime --> Parity[Порівняння Python/C]
    Sim --> Parity
    Runtime -. за потреби .-> App[Застосунок, зокрема STM32]
```

`../../../outdated` не є цільовим станом або списком обов’язкового перенесення. Історичні схеми та код можна брати як ідеї чи тестові випадки, якщо вони допомагають перевіряти загальний інструмент.

## Частини мануалу

- [Модель і такт](manual-model.ua.md)
- [Виконання, CDC і генерація C](manual-execution.ua.md)
- [Інтеграція та приклади](manual-integration.ua.md)
- [CLI і сценарії](manual-cli.ua.md)
