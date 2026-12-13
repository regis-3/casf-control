#include "main.h"
#include "firmware/targets/compiler_utils.h"
#include "hardware/bsp/bsp_hardware.h"
#include "hardware/port/pal.h"
#include "supervisor/supervisor.h"
#include "generated_board_manifest.h" // Всі дані про плату і девайси підтягнуто сюди!

int main(void)
{
    // 1. Системна ініціалізація ядра STM32
    FW_VERSION_KEEP();
    sys_enable_icache();
    SCB_EnableDCache();
    HAL_Init();

    // 2. Статичний розподіл пам'яті C-Engine у RAM (0% malloc, 0% global pollution)
    static pal_instance_t      pal;
    static engine_supervisor_t supervisor;

    // 3. Ініціалізація заліза BSP (автоматично реєструє шини в pal за їхніми bus_id)
    if (!bsp_hardware_init(&pal)) {
        Error_Handler();
    }

    // 4. Декларативний запуск двигуна за маніфестом з YAML
    // Supervisor просканує g_board_manifest і сам підключить 4x ICM20602 до потрібних пінів
    if (!supervisor_boot(&supervisor, &pal, &g_board_manifest)) {
        Error_Handler();
    }

    // 5. Автономний рантайм-цикл C-Engine
    while (1) {
        uint32_t now_ms = HAL_GetTick();
        supervisor_pr   ocess(&supervisor, now_ms, (uint64_t)now_ms * 1000U);
    }
}