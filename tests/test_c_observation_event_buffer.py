import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class CObservationEventBufferTests(unittest.TestCase):
    def test_fixed_buffer_is_nonblocking_and_has_explicit_overflow(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            source = work / "buffer_test.c"
            source.write_text(
                r'''
#include <assert.h>
#include "cs_observation_event_buffer.h"

int main(void) {
    CsExecutionEvent storage[2] = {0};
    CsObservationEventBuffer buffer;
    CsExecutionEvent event = {.kind = CS_EXECUTION_EVENT_NODE_STEP, .tick = 7u, .dt = 0.001f};
    CsExecutionEvent output = {0};
    assert(cs_observation_event_buffer_init(&buffer, storage, 2u, CS_OBSERVATION_BUFFER_STOP));
    cs_observation_event_buffer_listener(&event, &buffer);
    event.tick = 8u;
    cs_observation_event_buffer_listener(&event, &buffer);
    event.tick = 9u;
    assert(cs_observation_event_buffer_push(&buffer, &event) == CS_OBSERVATION_BUFFER_STOPPED);
    assert(buffer.accepted == 2u && buffer.dropped == 1u && buffer.stopped);
    assert(cs_observation_event_buffer_pop(&buffer, &output) && output.tick == 7u);
    assert(cs_observation_event_buffer_pop(&buffer, &output) && output.tick == 8u);
    assert(!cs_observation_event_buffer_pop(&buffer, &output));
    return 0;
}
''', encoding="utf-8",
            )
            executable = work / "buffer_test"
            result = subprocess.run([
                "cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                "-I", ROOT / "c_runtime", source,
                ROOT / "c_runtime/cs_observation_event_buffer.c",
                "-lm", "-o", executable,
            ], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            run = subprocess.run([executable], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == "__main__":
    unittest.main()
