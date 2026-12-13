from typing import List
from pydantic import BaseModel, Field


class TaskSpec(BaseModel):
    id: str  # "TASK_TELEMETRY"
    period_ms: int = 10  # 100 Гц
    priority: int = 3  # Абстрактний рівень пріоритету
    stack_size_bytes: int = 2048
    entry_point: str  # Назва точки входу L4 логіки


class RouteSpec(BaseModel):
    id: str  # "ROUTE_IMU_TO_FUSION"
    source_task: str  # "TASK_SENSORS"
    destination_queue: str  # "Q_IMU_DATA" (Посилання на L2)


class ExecutionManifest(BaseModel):
    tasks: List[TaskSpec] = Field(default_factory=list)
    routes: List[RouteSpec] = Field(default_factory=list)
