"""Writes the job list to Job_Matches.xlsx (clickable links, status dropdown, run log)."""
from __future__ import annotations

from . import EXCEL_PATH, db
from .profile import load_config

COLUMNS = [("Score", 8), ("Job Title", 42), ("Company", 26), ("Location", 26), ("Mode", 13), ("Open to BD?", 11),
           ("Source", 18), ("Posted", 11), ("Job Link", 48), ("Exp. Asked", 10), ("Why it matches", 60),
           ("Status", 14), ("Applied On", 12), ("Notes", 30), ("First Seen", 11), ("Still hiring?", 13)]
STATUSES = ["Not Applied", "Applied", "Interview", "Offer", "Rejected", "Not Interested"]


def export_excel(path=EXCEL_PATH):
    from openpyxl import Workbook
    from openpyxl.formatting.rule import ColorScaleRule
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    min_score = load_config()["min_score"]
    jobs = db.rows("SELECT * FROM jobs WHERE score>=? ORDER BY first_seen DESC, score DESC", (min_score,))
    wb = Workbook()
    ws = wb.active
    ws.title = "Jobs"
    head = PatternFill("solid", fgColor="1F3A5F")
    ws.append([h for h, _ in COLUMNS])
    for i, (_, w) in enumerate(COLUMNS, 1):
        c = ws.cell(row=1, column=i)
        c.font, c.fill, c.alignment = Font(bold=True, color="FFFFFF"), head, Alignment(vertical="center")
        ws.column_dimensions[c.column_letter].width = w
    for j in jobs:
        ws.append([j["score"], j["title"], j["company"], j["location"], j["mode"], j["eligible"], j["source"], j["posted"],
                   j["url"], f'{j["exp_years"]}+ yrs' if j["exp_years"] is not None else "", j["why"], j["status"],
                   j["applied_on"], j["notes"], (j["first_seen"] or "")[:10],
                   {"open": "Yes", "closed": "Closed"}.get(j.get("hiring"), "Not checked")])
        cell = ws.cell(row=ws.max_row, column=9)
        cell.hyperlink, cell.style = j["url"], "Hyperlink"
    n = max(ws.max_row, 2)
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:P{n}"
    ws.conditional_formatting.add(f"A2:A{n}", ColorScaleRule(start_type="num", start_value=40, start_color="F8696B",
                                                             mid_type="num", mid_value=65, mid_color="FFEB84",
                                                             end_type="num", end_value=90, end_color="63BE7B"))
    dv = DataValidation(type="list", formula1='"' + ",".join(STATUSES) + '"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add("L2:L5000")

    rl = wb.create_sheet("Run Log")
    rl.append(["Started", "Source", "Fetched", "Fit your profile", "New matches", "Error"])
    for c in rl[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), head
    for r in db.rows("SELECT * FROM runs ORDER BY id DESC LIMIT 1000"):
        rl.append([r["started"], r["source_name"], r["fetched"], r["matched"], r["added"], r["error"]])
    for col, w in zip("ABCDEF", (20, 30, 10, 14, 12, 60)):
        rl.column_dimensions[col].width = w
    wb.save(path)
    return path
