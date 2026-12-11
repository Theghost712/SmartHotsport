"""Printable voucher sheets (FR-049): 24 cards per A4 page, cut along the grey lines."""

from io import BytesIO

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from apps.portal.strings import data_amount, duration

from .services import format_code

COLUMNS, ROWS = 3, 8
MARGIN = 10 * mm


def _card(pdf, x, y, width, height, voucher, business_name: str, accent) -> None:
    terms = voucher.terms
    pdf.setStrokeColor(HexColor("#C8CED4"))
    pdf.setDash(2, 2)
    pdf.rect(x, y, width, height)
    pdf.setDash()
    pdf.setFillColor(accent)
    pdf.rect(x, y + height - 6 * mm, width, 6 * mm, stroke=0, fill=1)
    pdf.setFillColor(HexColor("#FFFFFF"))
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawString(x + 2.5 * mm, y + height - 4.2 * mm, business_name[:38])
    pdf.setFillColor(HexColor("#1D232B"))
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawString(x + 2.5 * mm, y + height - 10.5 * mm, terms["package_name"][:30])
    pdf.drawRightString(x + width - 2.5 * mm, y + height - 10.5 * mm, f"TSh {terms['price_tzs']:,}")
    pdf.setFont("Courier-Bold", 15)
    pdf.drawCentredString(x + width / 2, y + height - 18.5 * mm, format_code(voucher.code))
    usage = terms.get("usage_seconds") or terms["validity_seconds"]
    details = f"{duration(usage, 'sw')} · {data_amount(terms.get('data_limit_bytes'), 'sw')}"
    pdf.setFont("Helvetica", 7)
    pdf.drawCentredString(x + width / 2, y + 7 * mm, details)
    pdf.drawCentredString(
        x + width / 2, y + 3.5 * mm, "Unganisha Wi-Fi, weka namba hii. Join the Wi-Fi, enter code."
    )


def render_batch(vouchers, *, business_name: str, accent_hex: str) -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4, pageCompression=1)
    pdf.setTitle(f"{business_name} vouchers")
    page_width, page_height = A4
    width = (page_width - 2 * MARGIN) / COLUMNS
    height = (page_height - 2 * MARGIN) / ROWS
    accent = HexColor(accent_hex)
    per_page = COLUMNS * ROWS
    for index, voucher in enumerate(vouchers):
        slot = index % per_page
        if index and slot == 0:
            pdf.showPage()
        column, row = slot % COLUMNS, slot // COLUMNS
        x = MARGIN + column * width
        y = page_height - MARGIN - (row + 1) * height
        _card(pdf, x, y, width, height, voucher, business_name, accent)
    pdf.save()
    return buffer.getvalue()
