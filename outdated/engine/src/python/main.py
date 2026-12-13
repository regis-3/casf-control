# main.py
import time

from python.engine.supervisor.core import DynamicSupervisor
from python.engine.supervisor.ingestion import DynamicIngestionManager


def run_simulation():
    print("=" * 60)
    print("      STARTING UNICORN CONTROLLER V2 DIGITAL TWIN")
    print("=" * 60)

    # 1. Ініціалізація Супервізора
    supervisor = DynamicSupervisor()

    # 2. Запуск послідовності завантаження (Boot Sequence)
    success = supervisor.boot(
        devices_lib_dir="configs/library/devices",
        board_hardware_file="configs/system/unicorn_controller_v2/hardware.yaml",
        drivers_package="engine.hardware.drivers"
    )

    if not success:
        print("[FAIL] Boot sequence failed!")
        return

    print("\n--- 3. Running Hardware Polling Cycle (IMU Telemetry) ---")
    # Симуляція 3-х циклів опитування залізо-драйверів
    for tick in range(1, 4):
        print(f"\n[TICK {tick}] Polling active drivers...")
        for driver_id, driver in supervisor.drivers.items():
            driver.poll()
            device_data = driver.device.data
            print(f"  -> [{driver_id}] Status: {driver.device.status.value} | Data: {device_data}")
        time.sleep(0.1)

    print("\n--- 4. Testing Hot-Plug Ingestion (Dynamic Slave Node) ---")
    # Імітація приходу нового вузла по мережі/шині
    ingestion = DynamicIngestionManager(supervisor_core=supervisor)

    slave_payload = {
        "node_id": "SLAVE_MOTOR_CONTROLLER",
        "mcu_family": "STM32F4",
        "hardware_spec": {
            "id": "SLAVE_MOTOR_CONTROLLER",
            "device_type": "MOTOR_DRIVER",
            "kind": "DEVICE",
            "params": {"max_rpm": 5000}
        }
    }

    ingested = ingestion.process_incoming_config(slave_payload)
    print(f"[HOT-PLUG] Ingestion result: {ingested}")
    print("=" * 60)


if __name__ == "__main__":
    run_simulation()