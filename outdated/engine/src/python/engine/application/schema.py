from typing import List
from pydantic import BaseModel, Field


class ComponentPort(BaseModel):
    name: str  # "accel_raw_in"
    data_type: str  # "Vector3f"


class ApplicationComponent(BaseModel):
    id: str  # "COMP_ATTITUDE_ESTIMATOR"
    input_ports: List[ComponentPort] = Field(default_factory=list)
    output_ports: List[ComponentPort] = Field(default_factory=list)
    params: dict = Field(default_factory=dict)  # Наприклад {"kalman_q": 0.001}
