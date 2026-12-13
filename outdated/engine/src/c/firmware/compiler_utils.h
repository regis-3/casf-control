#ifndef COMPILER_UTILS_H
#define COMPILER_UTILS_H

#include "stm32h7xx.h"

#define FW_VERSION_KEEP(raw_version) __asm__ volatile("" ::"r"(raw_version))

static inline void sys_enable_icache(void) {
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
}

#endif /* COMPILER_UTILS_H */