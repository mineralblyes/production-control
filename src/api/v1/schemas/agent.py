from datetime import date

from pydantic import BaseModel, Field

from .batch import BatchListParams


class AgentRequest(BaseModel):
    question: str = Field(
        min_length=1,
        pattern=r"\S",
        examples=["Сколько продукции агрегировал Цех №1 вчера?"],
    )


class ToolCall(BaseModel):
    name: str
    args: dict


class AgentResponse(BaseModel):
    answer: str
    tool_calls: list[ToolCall]


class DashboardArgs(BaseModel, extra="forbid"):
    day: date | None = None
    work_center_name: str | None = Field(None, min_length=1, max_length=100, pattern=r"\S")


class StatisticsArgs(BaseModel, extra="forbid"):
    batch_id: int = Field(gt=0, le=2_147_483_647)


class BatchFilters(BatchListParams, extra="forbid"):
    pass


class FindBatchesArgs(BaseModel, extra="forbid"):
    filters: BatchFilters


class CompareArgs(BaseModel, extra="forbid"):
    ids: list[int] = Field(min_length=2, max_length=10)
