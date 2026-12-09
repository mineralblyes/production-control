from collections import Counter
from datetime import timedelta
from io import BytesIO
from math import ceil
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Group, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Flowable,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .excel_generator import PRODUCT_HEADERS


def generate_pdf_report(data: dict) -> bytes:
    
    if "ReportFont" not in pdfmetrics.getRegisteredFontNames():
        font_path = Path(__file__).resolve().parent / "fonts" / "Inter-Regular.ttf"
        pdfmetrics.registerFont(TTFont("ReportFont", str(font_path)))

    style = ParagraphStyle("Report", fontName="ReportFont", fontSize=9, leading=13)

    title_style = ParagraphStyle("ReportTitle", parent=style, fontSize=15, leading=20, spaceAfter=12)
    
    table_style = TableStyle(
        [
            ("FONTNAME", (0, 0), (-1, -1), "ReportFont"),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E4EBF2")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.lightgrey),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]
    )

    def rows(values):
        return [
            [Paragraph(escape(str(value)), style) for value in row] for row in values
        ]

    story: list[Flowable] = [Paragraph("Отчёт по партии", title_style)]

    for title, values in (
        ("Партия", data["batch"]),
        ("Статистика", data["statistics"]),
    ):
        story.extend(
            [
                Paragraph(title, title_style),
                Table(
                    rows([("Показатель", "Значение"), *values]),
                    colWidths=[220, 530],
                    style=table_style,
                ),
                Spacer(1, 14),
            ]
        )

    start, end = data["shift_start"], data["shift_end"]
    hours = max(1, ceil((end - start).total_seconds() / 3600))
    counts = Counter(
        int((timestamp - start).total_seconds() // 3600)
        for timestamp in data["aggregation_times"]
        if start <= timestamp < end
    )

    maximum = max(1, max(counts.values(), default=0))
    drawing = Drawing(750, 250)
    drawing.add(Line(50, 55, 730, 55))
    drawing.add(Line(50, 55, 50, 215))

    for hour, count in counts.items():
        bar = Rect(
            50 + hour * 680 / hours,
            55,
            680 / hours * 0.8,
            count * 160 / maximum,
        )
        bar.setProperties({"fillColor": colors.HexColor("#24476A"), "strokeColor": None})
        drawing.add(bar)

    for index in range(5):
        value = maximum * index / 4
        drawing.add(
            String(
                45,
                52 + index * 40,
                f"{value:g}",
                fontName="ReportFont",
                fontSize=8,
                textAnchor="end",
            )
        )
        
    # Подписи прореживаются; количество столбцов зависит от продукции, а не длины смены.
    for hour in sorted(
        {index * (hours - 1) // min(hours, 12) for index in range(min(hours, 12) + 1)}
    ):
        label = String(
            0,
            0,
            (start + timedelta(hours=hour)).strftime("%d.%m %H:%M"),
            fontName="ReportFont",
            fontSize=7,
        )
        group = Group(label)
        group.translate(50 + hour * 680 / hours, 45)
        group.rotate(-45)
        drawing.add(group)
    drawing.add(
        String(
            50,
            230,
            "Агрегация по часам смены (UTC)",
            fontName="ReportFont",
            fontSize=12,
        )
    )
    story.extend(
        [
            drawing,
            Paragraph("Продукция", title_style),
            LongTable(
                rows([PRODUCT_HEADERS, *data["products"]]),
                colWidths=[45, 320, 100, 285],
                repeatRows=1,
                style=table_style,
            ),
        ]
    )
    output = BytesIO()
    SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        leftMargin=40,
        rightMargin=40,
        topMargin=30,
        bottomMargin=30,
    ).build(story)
    return output.getvalue()
