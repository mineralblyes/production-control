from typing import Literal

from pydantic import BaseModel, JsonValue


class TaskStatusResponse(BaseModel):
    task_id: str
    status: Literal["PENDING", "PROGRESS", "SUCCESS", "FAILURE"]
    result: JsonValue
