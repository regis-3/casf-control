# engine/hardware/drivers/icm20602_driver.py
from python.engine.hardware.runtime.driver import BaseDriver, register_driver


@register_driver("ICM20602")  # 💥 Драйвер сам себе підключає під відповідний device_type
class Icm20602Driver(BaseDriver):
    """Драйвер для IMU ICM20602."""

    def initialize(self) -> bool:
        gyro_range = self.spec.params.get("gyro_range_dps", 2000)
        accel_range = self.spec.params.get("accel_range_g", 16)

        print(f"[{self.device_id}] Initializing ICM20602 Driver (Gyro: {gyro_range}dps, Accel: {accel_range}g)...")
        self.device.is_initialized = True
        self.device.status = self.device.status.OK
        return True

    def poll(self) -> None:
        if not self.device.is_initialized:
            self.device.record_error()
            return

        self.device.update_data({
            "accel": [0.01, -0.02, 9.81],
            "gyro": [0.0, 0.1, -0.05],
            "temp_c": 36.6
        })

    def shutdown(self) -> None:
        print(f"[{self.device_id}] Shutting down ICM20602 Driver.")
        self.device.is_initialized = False