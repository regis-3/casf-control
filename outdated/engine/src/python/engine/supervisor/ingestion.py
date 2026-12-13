# engine/supervisor/ingestion.py
from enum import Enum
from typing import Any, Dict, List
from pydantic import BaseModel, Field

# Используем единую универсальную схему L1 вместо устаревшего HardwareNode
from python.engine.hardware.schemas.core import DeviceSpec
from python.engine.system.schema import SystemQueue
from python.engine.execution.schema import TaskSpec


class NodeLifecycleState(str, Enum):
    DISCOVERED = "DISCOVERED"
    VALIDATED = "VALIDATED"
    ACTIVE = "ACTIVE"
    FAULT = "FAULT"


class NodeAnnouncePacket(BaseModel):
    """Сетевой пакет-объявление, отправляемый ведомым устройством (Slave/Node)

    при динамическом подключении к шине Hypervisor.
    """
    node_id: str  # Например, "SLAVE_MOTOR_FL" или "CAN_GATEWAY_NODE"
    mcu_family: str = "STM32H7"
    hardware_spec: DeviceSpec  # L1: Декларативное описание дерева железа и его портов
    required_queues: List[SystemQueue] = Field(default_factory=list)  # L2: Требуемые ресурсы/очереди
    provided_tasks: List[TaskSpec] = Field(default_factory=list)     # L3: Задачи execution graph


class DynamicIngestionManager:
    """Менеджер обработки и динамической интеграции конфигураций ведомых узлов."""

    def __init__(self, supervisor_core: Any) -> None:
        self.supervisor = supervisor_core
        self.registered_nodes: Dict[str, NodeLifecycleState] = {}

    def process_incoming_config(self, raw_config_payload: Dict[str, Any]) -> bool:
        """Принимает сырой JSON/YAML payload с шины, валидирует через Pydantic

        и динамически монтирует его во все три уровня Hypervisor (L1, L2, L3).
        """
        print("[INGESTION] Received incoming dynamic configuration payload...")

        try:
            # 1. Декларативный парсинг и валидация пакета через Pydantic
            packet = NodeAnnouncePacket.model_validate(raw_config_payload)
            print(f"[INGESTION] Successfully parsed manifest from Node: '{packet.node_id}'")

            # 2. Проверка на конфликты ресурсов и повторную регистрацию
            self._validate_node_compatibility(packet)

            # 3. Динамический монтинг дерева железа (L1) в Runtime Registry
            self._mount_hardware_node(packet.node_id, packet.hardware_spec)

            # 4. Выделение системных ресурсов L2 (очереди, буферы, DMA pools)
            self._allocate_system_resources(packet.required_queues)

            # 5. Подключение задач L3 к графу исполнения (Task Scheduler)
            self._attach_execution_tasks(packet.provided_tasks)

            self.registered_nodes[packet.node_id] = NodeLifecycleState.ACTIVE
            print(f"[INGESTION] Node '{packet.node_id}' is FULLY INTEGRATED and ACTIVE!")

            # 6. Оповещаем оркестратор об изменении топологии системы
            if hasattr(self.supervisor, "notify_application_topology_changed"):
                self.supervisor.notify_application_topology_changed(packet.node_id)
            return True

        except Exception as e:
            print(f"[INGESTION ERROR] Failed to integrate node: {e}")
            if "packet" in locals():
                self.registered_nodes[packet.node_id] = NodeLifecycleState.FAULT
            return False

    def _validate_node_compatibility(self, packet: NodeAnnouncePacket) -> None:
        """Проверка на отсутствие дублирования ID и валидация совместимости."""
        if (
            packet.node_id in self.registered_nodes
            and self.registered_nodes[packet.node_id] == NodeLifecycleState.ACTIVE
        ):
            raise ValueError(
                f"[INGESTION CONFLICT] Node ID '{packet.node_id}' is already registered and active!"
            )

    def _mount_hardware_node(self, node_id: str, hw_device: DeviceSpec) -> None:
        """Монтирует поступившее дерево приборов Device в L1 Hardware Registry."""
        if hasattr(self.supervisor, "hw_registry"):
            self.supervisor.hw_registry.register_dynamic_node(node_id, hw_device)
        elif hasattr(self.supervisor, "hardware_tree") and self.supervisor.hardware_tree:
            # Если плата — корневой контейнер, добавляем динамический узел в его subdevices
            self.supervisor.hardware_tree.subdevices.append(hw_device)

    def _allocate_system_resources(self, queues: List[SystemQueue]) -> None:
        """Динамически регистрирует L2 очереди системы."""
        if hasattr(self.supervisor, "system_registry"):
            for q in queues:
                self.supervisor.system_registry.register_queue(q)

    def _attach_execution_tasks(self, tasks: List[TaskSpec]) -> None:
        """Регистрирует L3 задачи динамического модуля в планировщике."""
        if hasattr(self.supervisor, "execution_registry"):
            for task in tasks:
                self.supervisor.execution_registry.register_task(task)