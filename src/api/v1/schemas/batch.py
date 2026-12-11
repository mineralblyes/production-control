from datetime import UTC, date, datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from .common import PaginationParams
from .product import ProductRead
from .work_center import WorkCenterRead


def _as_utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        value = value.replace(tzinfo=ZoneInfo("Europe/Moscow"))
    try:
        return value.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError("Дата и время выходят за допустимый диапазон в UTC") from exc


class BatchBase(BaseModel):
    """Базовая схема партии с общими полями"""
    is_closed: bool = False
    closed_at: datetime | None = None
    task_description: str = Field(max_length=2000)
    work_center_identifier: str = Field(min_length=1, max_length=100)
    shift: str = Field(min_length=1, max_length=100)
    team: str = Field(min_length=1, max_length=100)
    batch_number: int
    batch_date: date
    nomenclature: str = Field(min_length=1, max_length=2000)
    ekn_code: str = Field(min_length=1, max_length=100)
    shift_start: datetime
    shift_end: datetime

    @model_validator(mode="after")
    def check_shift_time(self):
        for field in ("shift_start", "shift_end"):
            setattr(self, field, _as_utc(getattr(self, field)))
        if self.shift_end <= self.shift_start:
            raise ValueError("shift_end должен быть позже shift_start")
        return self



class SkippedBatch(BaseModel):
    batch_number: int
    batch_date: date
    reason: Literal["already_exists"]


class BatchCreateResponse(BaseModel):
    created: list[ShowBatch]
    skipped: list[SkippedBatch]



class BatchCreate(BatchBase):
    """Схема для создания партии"""
    is_closed: bool = Field(default=False, validation_alias="СтатусЗакрытия")
    task_description: str = Field(max_length=2000, validation_alias="ПредставлениеЗаданияНаСмену")
    work_center_identifier: str = Field(min_length=1, max_length=100, validation_alias="ИдентификаторРЦ")
    work_center_name: str = Field(min_length=1, max_length=100, validation_alias="РабочийЦентр")
    shift: str = Field(min_length=1, max_length=100, validation_alias="Смена")
    team: str = Field(min_length=1, max_length=100, validation_alias="Бригада")
    batch_number: int = Field(ge=-2_147_483_648, le=2_147_483_647, validation_alias="НомерПартии")
    batch_date: date = Field(validation_alias="ДатаПартии")
    nomenclature: str = Field(min_length=1, max_length=2000, validation_alias="Номенклатура")
    ekn_code: str = Field(min_length=1, max_length=100, validation_alias="КодЕКН")
    shift_start: datetime = Field(validation_alias="ДатаВремяНачалаСмены")
    shift_end: datetime = Field(validation_alias="ДатаВремяОкончанияСмены")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "СтатусЗакрытия": False,
                    "ПредставлениеЗаданияНаСмену": "Изготовить 1000 болтов М10",
                    "РабочийЦентр": "Цех №1",
                    "Смена": "1 смена",
                    "Бригада": "Бригада Иванова",
                    "НомерПартии": 22222,
                    "ДатаПартии": "2024-01-30",
                    "Номенклатура": "Болт М10х50",
                    "КодЕКН": "EKN-12345",
                    "ИдентификаторРЦ": "RC-001",
                    "ДатаВремяНачалаСмены": "2024-01-30T08:00:00",
                    "ДатаВремяОкончанияСмены": "2024-01-30T20:00:00"
                }
            ]
        }
    }



class BatchDetail(BaseModel):
    """Схема для отображения партии"""
    id: int
    is_closed: bool = False
    closed_at: datetime | None = None
    batch_number: int
    batch_date: date
    nomenclature: str = Field(min_length=1, max_length=2000)
    work_center: WorkCenterRead
    products: list[ProductRead]

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "id": 1,
                    "is_closed": False,
                    "closed_at": None,
                    "batch_number": 22222,
                    "batch_date": "2024-01-30",
                    "nomenclature": "Болт М10х50",
                    "work_center": {"id": 1, "identifier": "RC-001", "name": "Цех №1"},
                    "products": [
                        {"id": 1, "unique_code": "12gRV60MMsn1", "is_aggregated": False, "aggregated_at": None}
                    ]
                }
            ]
        }
    }


class ShowBatch(BatchBase, BatchDetail):
    pass


class BatchListItem(BatchBase):
    id: int
    work_center: WorkCenterRead


class BatchProductionStats(BaseModel):
    total: int
    aggregated: int
    remaining: int
    aggregation_rate: float


class BatchTimeline(BaseModel):
    shift_duration_hours: float
    elapsed_hours: float
    units_per_hour: float
    estimated_completion_at: datetime | None


class BatchTeamPerformance(BaseModel):
    team: str
    average_units_per_hour: float
    efficiency: float


class BatchStatistics(BaseModel):
    production_stats: BatchProductionStats
    timeline: BatchTimeline
    team_performance: BatchTeamPerformance


class BatchComparisonRequest(BaseModel):
    batch_ids: list[Annotated[int, Field(strict=True, ge=-2_147_483_648, le=2_147_483_647)]] = Field(
        min_length=2,
        max_length=10,
    )

    @field_validator("batch_ids")
    @classmethod
    def validate_batch_ids(cls, batch_ids: list[int]) -> list[int]:
        if len(set(batch_ids)) != len(batch_ids):
            raise ValueError("Идентификаторы партий должны быть уникальными")
        return batch_ids


class BatchComparisonItem(BaseModel):
    batch_id: int
    total: int
    aggregated: int
    aggregation_rate: float
    duration_hours: float
    units_per_hour: float


class BatchComparisonAverages(BaseModel):
    total: float
    aggregated: float
    aggregation_rate: float
    duration_hours: float
    units_per_hour: float


class BatchComparisonResponse(BaseModel):
    items: list[BatchComparisonItem]
    averages: BatchComparisonAverages


class BatchDateFilters(BaseModel):
    is_closed: bool | None = None
    date_from: date | None = None
    date_to: date | None = None

    @model_validator(mode="after")
    def check_date_range(self):
        if self.date_from is not None and self.date_to is not None and self.date_from > self.date_to:
            raise ValueError("date_from должен быть не позже date_to")
        return self


class BatchListParams(PaginationParams, BatchDateFilters):
    batch_number: int | None = Field(None, ge=-2_147_483_648, le=2_147_483_647)
    batch_date: date | None = None
    work_center_identifier: str | None = Field(None, min_length=1, max_length=100)
    shift: str | None = Field(None, min_length=1, max_length=100)


class BatchExportRequest(BaseModel):
    format: Literal["excel", "csv"]
    filters: BatchDateFilters = Field(default_factory=BatchDateFilters)


class BatchReportRequest(BaseModel):
    format: Literal["excel", "pdf"]
    email: EmailStr | None = None

    model_config = {"extra": "forbid"}


class BatchImportError(BaseModel):
    row: int
    error: str


class BatchImportResult(BaseModel):
    total: int
    created: int = 0
    skipped: int = 0
    errors: list[BatchImportError] = Field(default_factory=list)


class BatchUpdate(BaseModel):
    """Схема для обновления партии (всё опционально кроме: id, batch_number, batch_date)"""
    ### id: int
    is_closed: bool | None = None
    closed_at: datetime | None = None
    task_description: str | None = Field(None, max_length=2000)
    work_center_id: int | None = Field(None, ge=-2_147_483_648, le=2_147_483_647)
    work_center_identifier: str | None = Field(None, min_length=1, max_length=100)
    shift: str | None = Field(None, min_length=1, max_length=100)
    team: str | None = Field(None, min_length=1, max_length=100)
    ### batch_number: int
    ### batch_date: date
    nomenclature: str | None = Field(None, min_length=1, max_length=2000)
    ekn_code: str | None = Field(None, min_length=1, max_length=100)
    shift_start: datetime | None = None
    shift_end: datetime | None = None

    model_config = {"extra": "forbid"}

    @field_validator("closed_at", "shift_start", "shift_end")
    @classmethod
    def normalize_datetime(cls, value: datetime | None) -> datetime | None:
        return _as_utc(value) if value is not None else None

    @model_validator(mode="after")
    def check_fields(self):
        for field in self.model_fields_set - {"closed_at"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} не может быть null")
        if self.work_center_id is not None and self.work_center_identifier is not None:
            raise ValueError("Передай только один идентификатор рабочего центра")
        return self
