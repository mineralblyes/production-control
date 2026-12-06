from pydantic import BaseModel


class WorkCenterRead(BaseModel):
    id: int
    identifier: str
    name: str
