import subprocess
import tempfile
import unittest
from pathlib import Path

from control_model.compiler import SchemaCompiler
from examples.thermal_sil import SCHEMA_DIRS


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT.parent / "casf-runtime"


HARNESS = r"""
#include <assert.h>
#include <math.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdint.h>
#include "thermal_controller_owner.h"

static float outputs[2048];
static unsigned writes;
static bool fail_write;

static bool write_heater(void *context, float command) {
    (void)context;
    assert(writes < sizeof(outputs) / sizeof(outputs[0]));
    outputs[writes++] = command;
    return !fail_write;
}

typedef struct {
    ThermalControllerOwner *owner;
    atomic_bool done;
} Producer;

static void *produce(void *argument) {
    Producer *producer = argument;
    for (unsigned i = 0; i < 1000; ++i) {
        rt_status_t status;
        do {
            status = thermal_controller_owner_push_isr(producer->owner,
                         22.1f + (float)(i % 3u) * 0.1f, 22.0f);
            if (status == RT_FULL) sched_yield();
        } while (status == RT_FULL);
        assert(status == RT_OK);
    }
    atomic_store(&producer->done, true);
    return 0;
}

int main(void) {
    ThermalControllerOwner owner;
    ThermalControllerSample storage[3]; /* two usable slots */
    ThermalControllerBoardIo io = {.write_heater = write_heater};
    uint32_t processed = 99u;

    assert(!thermal_controller_owner_init(&owner, &io, storage, 1u));
    assert(thermal_controller_owner_init(&owner, &io, storage, 3u));
    assert(writes == 1u && outputs[0] == 0.0f);
    assert(thermal_controller_owner_apply_pid(&owner, 0.4f, 0.0f, 2.0f));
    assert(thermal_controller_owner_push_isr(&owner, NAN, 22.0f) == RT_INVALID);
    assert(thermal_controller_owner_push_isr(&owner, 22.0f, INFINITY) == RT_INVALID);
    assert(thermal_controller_owner_push_isr(&owner, 22.1f, 22.0f) == RT_OK);
    assert(thermal_controller_owner_push_isr(&owner, 22.2f, 22.0f) == RT_OK);
    assert(thermal_controller_owner_push_isr(&owner, 22.3f, 22.0f) == RT_FULL);
    assert(writes == 1u); /* ISR path did not call model or board output */
    assert(thermal_controller_owner_poll(&owner, 1u, &processed));
    assert(processed == 1u && writes == 2u);
    assert(fabsf(outputs[1] - 0.04f) < 0.0001f);
    assert(thermal_controller_owner_push_isr(&owner, 22.3f, 22.0f) == RT_OK);
    assert(thermal_controller_owner_poll(&owner, 8u, &processed));
    assert(processed == 2u && writes == 4u);
    assert(fabsf(outputs[2] - 0.08f) < 0.0001f);
    assert(fabsf(outputs[3] - 0.12f) < 0.0001f);
    assert(thermal_controller_owner_poll(&owner, 8u, &processed));
    assert(processed == 0u);

    ThermalControllerSample concurrent_storage[17];
    assert(thermal_controller_owner_init(&owner, &io, concurrent_storage, 17u));
    assert(thermal_controller_owner_apply_pid(&owner, 0.4f, 0.0f, 2.0f));
    Producer producer = {.owner = &owner};
    atomic_init(&producer.done, false);
    pthread_t thread;
    assert(pthread_create(&thread, 0, produce, &producer) == 0);
    unsigned total = 0;
    for (unsigned tries = 0; tries < 1000000u && total < 1000u; ++tries) {
        assert(thermal_controller_owner_poll(&owner, 8u, &processed));
        total += processed;
        if (processed == 0u) sched_yield();
    }
    assert(pthread_join(thread, 0) == 0);
    assert(atomic_load(&producer.done));
    assert(total == 1000u);
    assert(writes == 1005u); /* two init writes and 1003 model steps */

    fail_write = true;
    assert(thermal_controller_owner_push_isr(&owner, 23.0f, 22.0f) == RT_OK);
    assert(!thermal_controller_owner_poll(&owner, 1u, &processed));
    assert(processed == 0u);
    assert(thermal_controller_owner_push_isr(&owner, 23.0f, 22.0f) == RT_INVALID);
    assert(!thermal_controller_owner_reset(&owner));

    fail_write = false;
    assert(thermal_controller_owner_init(&owner, &io, storage, 3u));
    fail_write = true;
    assert(!thermal_controller_owner_reset(&owner));
    assert(thermal_controller_owner_push_isr(&owner, 23.0f, 22.0f) == RT_INVALID);
    return 0;
}
"""

GENERIC_HARNESS = r"""
#include <assert.h>
#include <stdint.h>
#include "cs_owner.h"

typedef struct { uint32_t domain; uint32_t sequence; } Event;
static uint32_t seen_domain[3];
static unsigned seen;

static bool consume(void *context, const void *item) {
    (void)context;
    const Event *event = item;
    assert(seen < 3u && event->sequence == seen);
    seen_domain[seen++] = event->domain;
    return event->sequence != 2u;
}

int main(void) {
    CsOwner owner;
    Event storage[4], scratch;
    uint32_t processed = 99u;
    assert(cs_owner_init(&owner, storage, 4u, sizeof(Event),
                                    &scratch, consume, 0));
    const Event events[] = {{2u, 0u}, {0u, 1u}, {2u, 2u}, {1u, 3u}};
    for (unsigned i = 0; i < 3u; ++i)
        assert(cs_owner_push_isr(&owner, &events[i]) == RT_OK);
    assert(cs_owner_push_isr(&owner, &events[3]) == RT_FULL);
    assert(cs_owner_poll(&owner, 2u, &processed));
    assert(processed == 2u && seen == 2u);
    assert(seen_domain[0] == 2u && seen_domain[1] == 0u);
    assert(!cs_owner_poll(&owner, 2u, &processed));
    assert(processed == 0u && seen == 3u && seen_domain[2] == 2u);
    assert(cs_owner_push_isr(&owner, &events[3]) == RT_INVALID);
    return 0;
}
"""


@unittest.skipUnless((RUNTIME / "include/casf/runtime/ipc.h").is_file(),
                     "sibling casf-runtime checkout is required")
class ThermalControllerOwnerTests(unittest.TestCase):
    def test_generic_owner_keeps_domain_event_order(self):
        with tempfile.TemporaryDirectory() as directory:
            harness = Path(directory, "generic_owner_test.c")
            harness.write_text(GENERIC_HARNESS)
            executable = Path(directory, "generic_owner_test")
            subprocess.run([
                "cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-pthread",
                "-I", str(ROOT / "system"), "-I", str(RUNTIME / "include"),
                str(ROOT / "system/cs_owner.c"),
                str(RUNTIME / "core/ipc.c"), str(RUNTIME / "core/memory.c"),
                str(RUNTIME / "platform/os/posix/backend.c"),
                str(harness), "-o", str(executable),
            ], check=True, capture_output=True, text=True)
            subprocess.run([str(executable)], check=True, timeout=20,
                           capture_output=True, text=True)

    def test_irq_queue_single_model_owner(self):
        compiler = SchemaCompiler(SCHEMA_DIRS)
        firmware = compiler.compile("ThermalControllerFirmware")
        with tempfile.TemporaryDirectory() as directory:
            _, generated = firmware.export_c(directory, "thermal_controller")
            harness = Path(directory, "owner_test.c")
            harness.write_text(HARNESS)
            executable = Path(directory, "owner_test")
            subprocess.run([
                "cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-pthread",
                "-I", str(ROOT / "c_runtime"),
                "-I", str(ROOT / "system"),
                "-I", str(ROOT / "stm32cube/thermal_controller"),
                "-I", str(RUNTIME / "include"), "-I", directory,
                *(str(ROOT / "c_runtime" / name) for name in (
                    "cs_cdc.c", "cs_ops.c", "cs_pipeline.c")),
                str(generated),
                str(ROOT / "stm32cube/thermal_controller/thermal_controller_board.c"),
                str(ROOT / "system/cs_owner.c"),
                str(ROOT / "stm32cube/thermal_controller/thermal_controller_owner.c"),
                str(RUNTIME / "core/ipc.c"), str(RUNTIME / "core/memory.c"),
                str(RUNTIME / "platform/os/posix/backend.c"),
                str(harness), "-lm", "-o", str(executable),
            ], check=True, capture_output=True, text=True)
            subprocess.run([str(executable)], check=True, timeout=20,
                           capture_output=True, text=True)


if __name__ == "__main__":
    unittest.main()
