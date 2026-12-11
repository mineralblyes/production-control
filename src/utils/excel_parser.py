import csv
from collections.abc import Iterator, Sequence
from io import BytesIO, StringIO
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.worksheet._read_only import ReadOnlyWorksheet

from ..api.v1.schemas.batch import BatchCreate


def parse_batch_import(content: bytes, extension: str) -> list[tuple[int, dict]]:
    workbook = None
    reader: Iterator[Sequence[object]]
    try:
        if extension == ".csv":
            stream = StringIO(content.decode("utf-8-sig"), newline="")
            header_line = stream.readline()
            stream.seek(0)
            try:
                dialect = csv.Sniffer().sniff(header_line, delimiters=",;\t")
            except csv.Error:
                dialect = csv.excel
            reader = iter(csv.reader(stream, dialect=dialect))
        elif extension == ".xlsx":
            with ZipFile(BytesIO(content)) as archive:
                if (
                    sum(entry.file_size for entry in archive.infolist())
                    > 100 * 1024 * 1024
                ):
                    raise ValueError("Распакованный XLSX превышает 100 МБ")
            workbook = load_workbook(BytesIO(content), read_only=True, data_only=False)
            if not workbook.worksheets:
                raise ValueError("В XLSX нет рабочих листов")
            sheet = workbook.worksheets[0]
            if isinstance(sheet, ReadOnlyWorksheet):
                sheet.reset_dimensions()
            reader = iter(sheet.iter_rows(values_only=True))
        else:
            raise ValueError("Допустимы только XLSX и CSV")
        header = next(reader, None)
        if not header:
            raise ValueError("Файл пуст")
        headers = [str(value).strip() if value is not None else "" for value in header]
        required = {
            field.validation_alias or name
            for name, field in BatchCreate.model_fields.items()
            if field.is_required()
        }
        if len(headers) != len(set(headers)) or not required.issubset(headers):
            raise ValueError(
                "Проверь русские названия колонок: обязательные колонки отсутствуют или повторяются"
            )
        result = []
        for row_number, row in enumerate(reader, 2):
            if any(value is not None and value != "" for value in row):
                result.append((row_number, dict(zip(headers, row))))
        return result
    except (BadZipFile, UnicodeDecodeError, csv.Error) as exc:
        raise ValueError("Некорректный файл импорта") from exc
    finally:
        if workbook is not None:
            workbook.close()
