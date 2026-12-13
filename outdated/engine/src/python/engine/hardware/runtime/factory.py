# engine/hardware/sim/factory.py
from typing import Any, Dict
from python.engine.hardware.schemas.core import DeviceSpec as DeviceSpec, LogicalPortSpec
from python.engine.hardware.runtime.registry import DeviceTypeRegistry
from python.engine.hardware.runtime import driver_registry  # Імпортуємо динамічний реєстр
from python.engine.hardware.runtime import BaseDriver


class HardwareFactory:
    """Збирач специфікацій та інстанціатор драйверів через DriverRegistry."""

    def __init__(self, registry: DeviceTypeRegistry) -> None:
        self.registry = registry

    def build_board_tree(self, manifest_data: Dict[str, Any]) -> DeviceSpec:
        board_id = manifest_data.get("board_id", manifest_data.get("id", "UNKNOWN_BOARD"))

        if "system_node" in manifest_data:
            return self.create_device_spec(manifest_data["system_node"])

        raw_nodes = manifest_data.get("nodes", [])
        child_specs = [self.create_device_spec(node_data) for node_data in raw_nodes]

        return DeviceSpec(
            id=board_id,
            device_type="BOARD",
            kind="CONTAINER",
            params={"mcu_target": manifest_data.get("mcu_target")},
            subdevices=child_specs,
        )

    def create_device_spec(self, node_data: Dict[str, Any]) -> DeviceSpec:
        device_type_name = node_data.get("device_type")

        if device_type_name:
            if not self.registry.is_known(device_type_name):
                raise KeyError(
                    f"[FACTORY ERROR] Unknown device_type '{device_type_name}' "
                    f"referenced by node '{node_data.get('id')}'."
                )

            dev_type_spec = self.registry.get_type(device_type_name)

            merged_ports = {
                k: v.model_copy(deep=True) for k, v in dev_type_spec.ports.items()
            }
            if "ports" in node_data:
                for port_name, raw_port in node_data["ports"].items():
                    merged_ports[port_name] = LogicalPortSpec.model_validate(raw_port)

            merged_params = dev_type_spec.default_params.copy()
            if "params" in node_data:
                merged_params.update(node_data["params"])

            raw_children = node_data.get("subdevices", node_data.get("nodes", []))
            subdevices = [self.create_device_spec(child) for child in raw_children]

            return DeviceSpec(
                id=node_data["id"],
                device_type=dev_type_spec.device_type,
                kind=node_data.get("kind", dev_type_spec.kind),
                driver_name=node_data.get("driver_name", dev_type_spec.driver_name),
                ports=merged_ports,
                params=merged_params,
                subdevices=subdevices,
            )
        else:
            raw_children = node_data.get("subdevices", node_data.get("nodes", []))
            subdevices = [self.create_device_spec(child) for child in raw_children]

            raw_ports = {
                k: LogicalPortSpec.model_validate(v)
                for k, v in node_data.get("ports", {}).items()
            }

            return DeviceSpec(
                id=node_data["id"],
                device_type=device_type_name or node_data.get("kind", "CUSTOM_NODE"),
                kind=node_data.get("kind", "DEVICE"),
                driver_name=node_data.get("driver_name"),
                ports=raw_ports,
                params=node_data.get("params", {}),
                subdevices=subdevices,
            )

    def create_driver(self, spec: DeviceSpec) -> BaseDriver:
        """Динамічно створює екземпляр Driver через DriverRegistry."""
        driver_cls = driver_registry.get_driver_class(spec.device_type)
        if not driver_cls:
            raise KeyError(
                f"[FACTORY ERROR] No Driver class registered in DriverRegistry for device_type '{spec.device_type}'"
            )
        return driver_cls(spec=spec)