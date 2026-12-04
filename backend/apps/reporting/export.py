"""CSV and PDF versions of a report (FR-115)."""

import csv
from io import BytesIO, StringIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

COLUMNS = {
    "sales": [
        ("label", "Group"),
        ("sales", "Sales"),
        ("gross_tzs", "Gross (TZS)"),
        ("refunds_tzs", "Refunds (TZS)"),
        ("commissions_tzs", "Commissions (TZS)"),
        ("net_tzs", "Net (TZS)"),
    ],
    "payments": [
        ("label", "Group"),
        ("attempts", "Attempts"),
        ("successful", "Successful"),
        ("failed", "Failed"),
        ("expired", "Expired"),
        ("refunded", "Refunded"),
        ("amount_tzs", "Amount (TZS)"),
        ("success_rate", "Success rate"),
    ],
    "usage": [
        ("label", "Group"),
        ("sessions", "Sessions"),
        ("vouchers", "Vouchers"),
        ("seconds", "Time (s)"),
        ("upload_bytes", "Upload (bytes)"),
        ("download_bytes", "Download (bytes)"),
    ],
}


def _cells(kind: str, report: dict) -> list[list]:
    columns = COLUMNS[kind]
    rows = [[title for _, title in columns]]
    for row in report["rows"]:
        rows.append([row.get(field, "") for field, _ in columns])
    totals = report["totals"]
    rows.append(["Total", *[totals.get(field, "") for field, _ in columns[1:]]])
    return rows


def to_csv(kind: str, report: dict) -> str:
    out = StringIO()
    writer = csv.writer(out)
    for row in _cells(kind, report):
        # Spreadsheet formula injection: text cells never start with = + - @.
        writer.writerow([f"'{c}" if isinstance(c, str) and c[:1] in "=+-@" else c for c in row])
    return out.getvalue()


def _fmt(value):
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:.1%}"
    return str(value)


def to_pdf(kind: str, report: dict, *, title: str, subtitle: str) -> bytes:
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title=title,
    )
    styles = getSampleStyleSheet()
    cells = _cells(kind, report)
    table = Table([[_fmt(c) for c in row] for row in cells], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8F3F0")),
                ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.HexColor("#0E7C66")),
                ("LINEABOVE", (0, -1), (-1, -1), 0.5, colors.grey),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    doc.build(
        [
            Paragraph(title, styles["Title"]),
            Paragraph(subtitle, styles["Normal"]),
            Spacer(1, 6 * mm),
            table,
        ]
    )
    return buffer.getvalue()
