# План доробок (`TODO`) для `control_model`

> Перелік пріоритизованих завдань за результатами [інженерного аудиту](engineering-analysis.ua.md) та [аудиту міграції](migration-audit.ua.md). Кожен пункт прив’язаний до конкретних файлів і критеріїв перевірки.

Стан після стабілізації: імпорти розв'язані, C-артефакт має версію `4`, заголовок і C-файл генеруються з шаблонів. Позначки нижче відображають залишок роботи, а не історичний стан аудиту.

---

## P0 — Критичні дефекти безпеки та коректності

- [x] **Циклічний імпорт Python.** `Pipeline.export_c()` завантажує експортер під час виклику; імпорт компілятора й тестів працює.
- [x] **Fail-safe для `NaN` / `Inf` і переповнення `f32`.** `Pipeline.step()` перевіряє вхід, `dt`, проміжні виходи та наступний стан. При помилці повертає попередній `pool[]` і CDC-канали, обнуляє доступні виходи та піднімає виняток. Пошкоджений ззовні стан треба виправити або скинути. C повертає `false` і обнуляє виходи. [`test_step_safety.py`](../tests/test_step_safety.py) перевіряє `NaN`, `Inf`, переповнення, стан і відновлення FIFO.
- [x] **Зріз `target_unit`, fan-out і CDC на межі.** При розрізі CDC між різними `unit` належить зовнішньому адаптеру; його `direction`, порт, домени, `mode`, `init` і `capacity` зберігає `plan.boundary_cdc` та показує `inspect --unit`. Внутрішні CDC лишаються в плані. [`test_boundary_cut.py`](../tests/test_boundary_cut.py) перевіряє Python/C fan-out, усі чотири режими CDC і передачу сигналу в два домени. Контракт описаний у [мануалі](manual/ua/manual-integration.ua.md).
- [x] **`NodeFlattener`: цикли, параметри й дочірні вузли атомарних операторів.** Цикл композитів дає `GraphCompilationError`; базові `params` успадковуються; `state_init` для композиту й `children` для атомарного оператора явно заборонені. Регресії є в [`test_schema_validation.py`](../tests/test_schema_validation.py).

---

## P1 — Готовність до реального embedded / STM32 (Multi-Rate RTOS / ISR)

- [x] **Залишити C-виконавець універсальним і повторно використовуваним.** `control_model_pipeline.c` та `control_model_cdc.c` виконують незмінні таблиці моделі в наданій статичній пам'яті (`pool[]`, стани, FIFO). У них немає залежності від IRQ, RTOS, атомарних операцій чи heap. `step_io()` перевіряє пакет входів і виконує один послідовний такт; той самий план можна викликати повторно. FIFO зберігає витіснення найстарішого зразка. Перевірки: [`test_c_step_io.py`](../tests/test_c_step_io.py), [`test_cdc_c_runtime.py`](../tests/test_cdc_c_runtime.py).

- [x] **Захистити спільний екземпляр моделі в системному адаптері для термоконтролера.** `thermal_controller_owner` приймає цілі пари зразків через статичну SPSC-чергу `casf-runtime`; IRQ лише викликає `push_isr()`, а один власник виконує `poll()`, змінює PID та скидає модель. Ознака готовності атомарна; `RT_FULL` явно відхиляє зразок, не змінюючи FIFO самої моделі. Хостовий тест перевіряє переповнення, порядок, конкурентні producer/consumer і відмову виходу. Застосунок відповідає за частоту виклику власника, обробку `RT_FULL` та пропущених тактів. Інші плати/моделі потребують власного адаптера за цим контрактом; прямий `pool_data()` і всі обхідні виклики до моделі заборонені під час конкурентної роботи.

- [ ] **Підтвердити FreeRTOS і платформну синхронізацію в `casf-runtime`.** Поточний адаптер використовує SPSC-чергу з C11 атоміками й перевіряє lock-free на цілі, але хостовий POSIX-тест не підтверджує ISR-безпечність конкретного STM32/FreeRTOS toolchain. У сусідньому репозиторії ще немає FreeRTOS backend критичних секцій і немає перевірки взаємодії з пріоритетами IRQ та SMP. Потрібні цільовий тест, перевірка згенерованого коду `push_isr()` (включно з копіюванням зразка), WCET і `.map`. Його SPSC-черга повертає `RT_FULL`, тоді як FIFO моделі витісняє найстаріший зразок; це різні контракти. `../casf-runtime` у цій роботі не змінено.

- [x] **Позбутися `double` у конфігураційному API для MCU**
  - `ControlModelConfigUpdate.value` і адаптер плати використовують `float`; C-артефакт має версію `4` після розширення API `step_io()`/`set_enabled()`. Тести `ctypes` приведено до актуального ABI. Значення поза діапазоном `float` Python відхиляє до передачі в C.

- [ ] **Ізолювати запис входів / читання виходів від `state` і `cfg` у C API**
  - **Зроблено:** додано перевірені `set_input`/`get_output`, приклад STM32 використовує їх. Залишилося обмежити або винести з публічного API змінний `pool_data()`; зараз він лишається для низькорівневих тестів.
  - **Де:** [`src/control_model/compiler/c_exporter.py`](../src/control_model/compiler/c_exporter.py).
  - **Ризик:** `{symbol}_pool_data()` відкриває запис у весь `pool[]`, зокрема в `state` і `cfg`.

- [ ] **Спроєктувати платформний адаптер для пристроїв, пам'яті, черг і зворотного зв'язку**
  - Відокремити алгоритм керування від HAL/RTOS: контракт часу й виклику доменів, читання входів і запис виходів, статична пам'ять, критичні секції та черги CDC. Для STM32, настільного SIL і наступних платформ зробити окремі адаптери до одного контракту, без платформних `#ifdef` у математичних операторах. Перед реалізацією зафіксувати вимоги до ISR, володіння буферами, переповнення FIFO і поведінки при помилці.

- [ ] **Реальна перевірка на платі STM32**
  - **Де:** [`stm32cube/thermal_controller/`](../stm32cube/thermal_controller/thermal_controller_board.c).
  - **Що зробити:** зібрати `ThermalControllerFirmware` у реальному STM32Cube-проєкті, перевірити `.map` (`.rodata` у Flash, `.bss`/`.data` у RAM), виміряти реальний WCET через DWT CYCCNT, перевірити стек під перериваннями.

---

## P2 — Розширення операторів, очищення архітектури та виправлення дрібних багів

- [ ] **Розширити набір базових операторів і прибрати дублікат PID**
  - **Зроблено:** додано `Adder`, `Multiplier`, `Divider`, `LPF`, `Derivative`, `RateLimiter`, `Deadband`, `SaturateAsym`; `PID_Advanced` має окрему D-ланку. Залишилися `Biquad`/`LUT1D`, єдине джерело метаданих Python↔C та поглиблені тести чисельних країв.
  - **Де:** [`src/control_model/execution/operators.py`](../src/control_model/execution/operators.py), [`c_runtime/control_model_ops.h`](../c_runtime/control_model_ops.h), [`c_runtime/control_model_ops.c`](../c_runtime/control_model_ops.c), [`src/control_model/compiler/c_exporter.py`](../src/control_model/compiler/c_exporter.py).

- [x] **Винести генерацію оболонки C-артефакту в шаблони**
  - [`pipeline.h.tpl`](../src/control_model/compiler/templates/pipeline.h.tpl) і [`pipeline.c.tpl`](../src/control_model/compiler/templates/pipeline.c.tpl) описують публічний контракт і статичну оболонку; експортер заповнює їх перевіреними таблицями плану. Шаблони включені в пакет через `pyproject.toml`.

- [ ] **Уніфікувати або зачистити раннери в Python (`DirectRunner`, `TableRunner`, `Pipeline`)**
  - **Зроблено:** адаптер прямого виконання повторно використовує буфер `pool[]`; рішення про єдиний публічний API раннерів ще не прийняте.
  - **Де:** [`src/control_model/execution/runners.py`](../src/control_model/execution/runners.py), [`src/control_model/execution/plan.py`](../src/control_model/execution/plan.py), [`src/control_model/execution/flat_executor.py`](../src/control_model/execution/flat_executor.py).
  - **Що зробити:** вирішити, чи тримати `TableRunner`/`SlicedModel` поруч із `Pipeline`; якщо `DirectRunner` лишається еталоном, прибрати з нього алокацію тимчасового `pool[]` на кожен виклик у `_adapt_pool_to_direct`, а інтерфейс `step` / `probe` уніфікувати.

- [ ] **Виправити дрібні баги компілятора, експортера та симуляції**
  - [x] Заборонити колізію макросів доменів/портів із службовими макросами `{SYMBOL}_DOMAIN_COUNT` тощо в [`c_exporter.py`](../src/control_model/compiler/c_exporter.py#L115-L141).
  - [x] Підтримати pass-through зв’язки (`in.x -> out.y`) у доменах без операторів; додати окремий тест для порожнього домену.
  - [ ] Узгодити поведінку `enabled = false` для `cut_out_ports` і рішення щодо `enabled` при `reset()`.
  - [x] Видалити невикористане поле `execution_table` зі схеми ([`format.py`](../src/control_model/model/format.py#L46), [`schema.py`](../src/control_model/model/schema.py#L73)).
  - [ ] `SimulationRunner` тепер рахує час від номера такту, а `LiveTelemetry` закриває UDP-сокет через `close()`/контекстний менеджер. Залишилося перевірити довгі запуски та прибрати або документувати параметр `bus`.

---

## P3 — Опціональні та історичні напрямки (за потреби проєкту)

- [ ] **Перевірити історичний SIL-сценарій гімбала**
  - **Де:** `outdated/ctrlmodel/configs/`, `config/local/gimbal/` (див. [`migration-audit.ua.md`](migration-audit.ua.md#L18)).
  - **Що зробити:** зафіксувати актуальні сигнали/контракти та додати відтворюваний регресійний тест Python ↔ C для `GimbalSilSim` (зараз перевірено лише компіляцію та `init`, не повну траєкторію).

- [ ] **Динамічний завантажувач плану на MCU (лише якщо потрібна зміна топології без перепрошивки)**
  - **Де:** описано в [`manual-integration.ua.md`](manual/ua/manual-integration.ua.md#L12).
  - **Що зробити:** спроєктувати версійований бінарний формат таблиць, ліміти статичної RAM під буфери та валідатор у C без `malloc`.
