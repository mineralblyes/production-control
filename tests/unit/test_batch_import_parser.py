import csv
from io import BytesIO, StringIO

import pytest
from openpyxl import Workbook

from src.utils.excel_parser import parse_batch_import

HEADERS = (
    "ПредставлениеЗаданияНаСмену",
    "ИдентификаторРЦ",
    "РабочийЦентр",
    "Смена",
    "Бригада",
    "НомерПартии",
    "ДатаПартии",
    "Номенклатура",
    "КодЕКН",
    "ДатаВремяНачалаСмены",
    "ДатаВремяОкончанияСмены",
)
ROW = (
    "Собрать привод",
    "RC-001",
    "Цех №1",
    "1 смена",
    "А",
    "101",
    "2024-01-30",
    "Привод",
    "EKN-01",
    "2024-01-30T08:00:00",
    "2024-01-30T20:00:00",
)


@pytest.mark.parametrize("extension", [".csv", ".xlsx"])
def test_batch_import_reads_russian_columns_and_keeps_source_row_numbers(extension):
    rows = [HEADERS, ROW, [None] * len(HEADERS), ROW]
    if extension == ".csv":
        stream = StringIO(newline="")
        csv.writer(stream, delimiter=";").writerows(rows)
        content = stream.getvalue().encode("utf-8-sig")
    else:
        workbook = Workbook()
        sheet = workbook.active
        assert sheet is not None
        for row in rows:
            sheet.append(row)
        stream = BytesIO()
        workbook.save(stream)
        workbook.close()
        content = stream.getvalue()

    expected = dict(zip(HEADERS, ROW, strict=True))
    assert parse_batch_import(content, extension) == [(2, expected), (4, expected)]


@pytest.mark.parametrize(
    ("content", "extension", "error"),
    [
        (b"", ".csv", "Файл пуст"),
        (b"wrong,columns\n1,2", ".csv", "обязательные колонки"),
        (b"not a workbook", ".xlsx", "Некорректный файл"),
        (b"", ".txt", "Допустимы только XLSX и CSV"),
    ],
)
def test_batch_import_rejects_invalid_files(
    content,
    extension,
    error,
):
    with pytest.raises(ValueError, match=error):
        parse_batch_import(content, extension)
