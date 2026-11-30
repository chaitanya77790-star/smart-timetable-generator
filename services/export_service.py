import csv
import io
from helpers import DAYS, break_label, slot_times


def rows_for(c, grid, v):
    times, _ = slot_times(c)
    rows = [["Time"] + DAYS[:c["days"]]]
    for p in range(c["periods"]):
        if c["brk"] and p == c["brk"]:
            rows.append([break_label(c)] + ["Break"] * c["days"])
        row = [times[p]]
        for d in range(c["days"]):
            x = grid.get((d, p))
            if not x:
                row.append("")
                continue
            second = {"c": x["fname"] + ", " + x["room_no"], "f": x["clabel"] + ", " + x["room_no"], "r": x["clabel"] + ", " + x["fname"]}[v]
            row.append(f"{x['sname']} ({x['scode']})\n{second}")
        rows.append(row)
    return rows


def to_csv(rows):
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue().encode("utf-8")


def to_xlsx(rows, title):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Timetable"
    ws.append([title])
    ws["A1"].font = Font(bold=True, size=14)
    for r in rows:
        ws.append(r)
    for cell in ws[2]:
        cell.font = Font(bold=True, color="09080E")
        cell.fill = PatternFill("solid", fgColor="FE6807")
    for row in ws.iter_rows(min_row=3):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = 24
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_pdf(rows, title):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
    t = Table(rows, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .5, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#FE6807")),
                           ("FONTSIZE", (0, 0), (-1, -1), 8), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    doc.build([Paragraph(title, getSampleStyleSheet()["Title"]), Spacer(1, 8), t])
    return buf.getvalue()
