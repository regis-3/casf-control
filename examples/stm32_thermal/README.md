# ThermalController adapter

[Українська](README.ua.md)

The adapter joins two inputs, `target` and `measurement`, in a single queue entry with a reception timestamp. The input interrupt or task calls `thermal_adapter_submit()`. The control task calls `thermal_adapter_poll()` at 10 Hz. It takes one entry per call, passes both values to the generated model, and sends a normalized duty cycle to the PWM callback.

```mermaid
flowchart LR
    input["Input IRQ or task"] -->|"target, measurement, received_ms"| queue["SPSC queue · 3 entries"]
    queue -->|"one entry per poll"| owner["Control task · 10 Hz"]
    tuning["PID update"] --> owner
    owner -->|"step_io / apply_config"| model["Generated ThermalController"]
    model -->|"heater"| owner
    owner -->|"duty 0…1"| pwm["Board PWM callback"]
```

Run the host example from the repository root. It checks queue overflow, PID tuning, timestamp wraparound, and the result when the PWM callback fails.

```bash
python3 examples/stm32_thermal/export_model.py
cc -std=c11 -ffp-contract=off -I build/stm32_thermal \
  examples/stm32_thermal/thermal_adapter{,_host}.c \
  build/stm32_thermal/thermal_controller_pipeline.c \
  build/stm32_thermal/c_runtime/{cs_execution,cs_cdc,cs_operators,cs_value}.c \
  -lm -o build/stm32_thermal/host
build/stm32_thermal/host
```

- Initialize the adapter before enabling reception. Use one producer and one control task per generated model. Full queue submissions return `false`, leaving queued entries in order. The queue uses lock-free atomics checked at initialization.
- The control task applies parameter updates between polls. The model uses the configured `dt = 0.1` s. The board clock only determines the age of an input. Report receive time and poll time in milliseconds from the same wrapping 32-bit clock.
- The demo sends zero duty for missing, expired, and invalid inputs. A rejected model tick leaves the model state at its last successful tick. A PWM error occurs after the model tick and the adapter reports it to the task. For a failed nonzero write it attempts a zero write.
- The board supplies the input transport, PWM callback, and recovery policy. The host example does not exercise SPI peripherals, FreeRTOS timing, or a real heater.
