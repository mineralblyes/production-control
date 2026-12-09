import csv
from collections.abc import Iterable, Sequence
from io import BytesIO, StringIO

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

PRODUCT_HEADERS = ("id", "Код", "Агрегирована", "Время агрегации (UTC)")


def _append_row(
    sheet: Worksheet,
    row_number: int,
    row: Sequence[object],
) -> None:
    sheet.append(
        [
            ILLEGAL_CHARACTERS_RE.sub(lambda match: f"\\x{ord(match[0]):02x}", value)
            if isinstance(value, str)
            else value
            for value in row
        ]
    )
    # Значения из внешней системы должны оставаться текстом, включая ведущий '='.
    for column in range(1, len(row) + 1):
        cell = sheet.cell(row_number, column)
        if isinstance(cell.value, str):
            cell.data_type = "s"


def generate_excel_export(rows: Iterable[Sequence[object]]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Партии"
    for row_number, row in enumerate(rows, 1):
        _append_row(sheet, row_number, row)
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def generate_csv_export(rows: Iterable[Sequence[object]]) -> bytes:
    output = StringIO(newline="")
    writer = csv.writer(output)
    for row in rows:
        # CSV не хранит тип ячейки, поэтому экранируем начало возможной формулы.
        writer.writerow(
            "'" + value
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
            else value
            for value in row
        )
    return output.getvalue().encode("utf-8-sig")


def generate_excel_report(data: dict) -> bytes:
    workbook = Workbook()
    default_sheet = workbook.active
    if default_sheet is not None:
        workbook.remove(default_sheet)
    for name, rows in (
        ("Партия", [("Поле", "Значение"), *data["batch"]]),
        ("Продукция", [PRODUCT_HEADERS, *data["products"]]),
        ("Статистика", [("Показатель", "Значение"), *data["statistics"]]),
    ):
        sheet = workbook.create_sheet(name)
        for row_number, row in enumerate(rows, 1):
            _append_row(sheet, row_number, row)
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="24476A")
        for index, column in enumerate(sheet.columns, 1):
            width = min(60, max(len(str(cell.value or "")) for cell in column) + 2)
            sheet.column_dimensions[get_column_letter(index)].width = max(14, width)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()
