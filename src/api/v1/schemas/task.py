from typing import Literal

from pydantic import BaseModel, JsonValue


class TaskAcceptedResponse(BaseModel):
    task_id: str
    status: Literal["PENDING"] = "PENDING"


class TaskStatusResponse(BaseModel):
    task_id: str
    status: Literal["PENDING", "PROGRESS", "SUCCESS", "FAILURE"]
    result: JsonValue
