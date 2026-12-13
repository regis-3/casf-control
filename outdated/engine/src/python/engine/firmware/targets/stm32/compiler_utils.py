class Stm32CompilerUtils:
    """Генератор C-макросів та низькорівневих обгорток для STM32 / GCC."""

    @staticmethod
    def get_version_keep_macro() -> str:
        return '#define FW_VERSION_KEEP(raw_version) __asm__ volatile("" ::"r"(raw_version))'

    @staticmethod
    def generate_version_c_file(fw_version: str, git_hash: str) -> str:
        """Зсунутий C-код збереження версії прошивки у Flash."""
        return f"""/* Zgeneryovano avtomatichno z Engine Firmware Layer */
#include <stdint.h>

{Stm32CompilerUtils.get_version_keep_macro()}

const char g_fw_version_string[] __attribute__((section(".version_section"))) = "{fw_version}_{git_hash}";

void sys_firmware_version_keep(void) {{
    FW_VERSION_KEEP(g_fw_version_string);
}}
"""

    @staticmethod
    def generate_icache_enable_c_code() -> str:
        """C-код для увімкнення I-Cache (CMSIS)."""
        return """void SCB_EnableICache(void)
{
#if defined(__ICACHE_PRESENT) && (__ICACHE_PRESENT == 1U)
    if (SCB->CCR & SCB_CCR_IC_Msk) return;

    __DSB();
    __ISB();
    SCB->ICIALLU = 0UL;
    __DSB();
    __ISB();
    SCB->CCR |= (uint32_t)SCB_CCR_IC_Msk;
    __DSB();
    __ISB();
#endif
}"""
