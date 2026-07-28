#!/usr/bin/env python3
"""
generate_presentation.py — Fleet presentation generator for Telamon de México K1 Max fleet.

Created by Arturo Rebolledo
"""

import csv
import io
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.chart.data import ChartData
from pptx.enum.chart import XL_CHART_TYPE

# ── Paths ─────────────────────────────────────────────────────────────────────
REPORTS_DIR = Path(__file__).resolve().parent.parent / "reports"
SUMMARY_CSV = REPORTS_DIR / "all_time_summary_extracted_2026-06-16.csv"
OUTPUT_PPTX = REPORTS_DIR.parent / "reports" / "fleet_presentation.pptx"
OUTPUT_PPTX = Path(__file__).resolve().parent.parent / "fleet_presentation.pptx"

# ── Brand colors ──────────────────────────────────────────────────────────────
DARK_BLUE   = RGBColor(0x0D, 0x2B, 0x55)   # slide backgrounds / headers
MID_BLUE    = RGBColor(0x1A, 0x5F, 0xA8)   # accent
LIGHT_BLUE  = RGBColor(0xD6, 0xE8, 0xFF)   # subtle fill
GREEN       = RGBColor(0x1E, 0xA3, 0x6A)
RED         = RGBColor(0xD6, 0x3F, 0x3F)
ORANGE      = RGBColor(0xF5, 0xA6, 0x23)
WHITE       = RGBColor(0xFF, 0xFF, 0xFF)
LIGHT_GRAY  = RGBColor(0xF4, 0xF6, 0xF9)
MID_GRAY    = RGBColor(0x8A, 0x99, 0xAA)

# Matplotlib hex equivalents
MPL_DARK    = "#0D2B55"
MPL_MID     = "#1A5FA8"
MPL_GREEN   = "#1EA36A"
MPL_RED     = "#D63F3F"
MPL_ORANGE  = "#F5A623"
MPL_LIGHT   = "#D6E8FF"
MPL_GRAY    = "#8A99AA"


# ── Data loading ──────────────────────────────────────────────────────────────

def load_summary():
    printers = []
    with open(SUMMARY_CSV, newline="") as f:
        for row in csv.DictReader(f):
            if row["reachable"] != "yes":
                continue
            name = row["printer"].replace("TELAMON", "")
            printers.append({
                "name": name,
                "completed": int(row["completed_count"]),
                "cancelled": int(row["cancelled_count"]),
                "failed":    int(row["failed_count"]),
                "wasted_h":  round(float(row["wasted_minutes"]) / 60, 1),
                "productive_h": round(float(row["productive_minutes"]) / 60, 1),
                "success_pct": float(row["success_rate_pct"]),
            })
    return printers


# ── Chart helpers ─────────────────────────────────────────────────────────────

def fig_to_image(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    buf.seek(0)
    plt.close(fig)
    return buf


def chart_success_rate(printers):
    names  = [p["name"] for p in printers]
    values = [p["success_pct"] for p in printers]
    colors = [MPL_GREEN if v >= 70 else MPL_ORANGE if v >= 55 else MPL_RED for v in values]

    fig, ax = plt.subplots(figsize=(10, 4))
    bars = ax.bar(names, values, color=colors, width=0.6, zorder=3)
    ax.set_ylim(0, 100)
    ax.set_ylabel("Success Rate (%)", color=MPL_DARK, fontsize=10)
    ax.set_facecolor("#F4F6F9")
    fig.patch.set_facecolor("white")
    ax.yaxis.grid(True, color="white", linewidth=1.5, zorder=0)
    ax.set_axisbelow(True)
    ax.tick_params(colors=MPL_DARK)
    ax.spines[:].set_visible(False)
    for bar, val in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1.5,
                f"{val:.1f}%", ha="center", va="bottom", fontsize=9,
                color=MPL_DARK, fontweight="bold")
    ax.axhline(70, color=MPL_MID, linewidth=1, linestyle="--", alpha=0.6)
    ax.text(len(names) - 0.5, 71.5, "70% target", color=MPL_MID, fontsize=8)
    fig.tight_layout()
    return fig_to_image(fig)


def chart_wasted_vs_productive(printers):
    names = [p["name"] for p in printers]
    waste = [p["wasted_h"] for p in printers]
    prod  = [p["productive_h"] for p in printers]
    x = range(len(names))

    fig, ax = plt.subplots(figsize=(10, 4))
    ax.bar(x, prod,  label="Productive",    color=MPL_GREEN,  width=0.4, align="center", zorder=3)
    ax.bar([i + 0.42 for i in x], waste, label="Wasted", color=MPL_RED, width=0.4, align="center", zorder=3)
    ax.set_xticks([i + 0.21 for i in x])
    ax.set_xticklabels(names)
    ax.set_ylabel("Hours", color=MPL_DARK, fontsize=10)
    ax.set_facecolor("#F4F6F9")
    fig.patch.set_facecolor("white")
    ax.yaxis.grid(True, color="white", linewidth=1.5, zorder=0)
    ax.set_axisbelow(True)
    ax.tick_params(colors=MPL_DARK)
    ax.spines[:].set_visible(False)
    ax.legend(framealpha=0, fontsize=9)
    fig.tight_layout()
    return fig_to_image(fig)


def chart_job_breakdown(printers):
    names      = [p["name"] for p in printers]
    completed  = [p["completed"] for p in printers]
    cancelled  = [p["cancelled"] for p in printers]
    failed     = [p["failed"] for p in printers]
    x = range(len(names))
    w = 0.28

    fig, ax = plt.subplots(figsize=(10, 4))
    ax.bar([i - w for i in x], completed, width=w, label="Completed", color=MPL_GREEN, zorder=3)
    ax.bar(x,                   cancelled, width=w, label="Cancelled", color=MPL_ORANGE, zorder=3)
    ax.bar([i + w for i in x], failed,    width=w, label="Failed",    color=MPL_RED, zorder=3)
    ax.set_xticks(list(x))
    ax.set_xticklabels(names)
    ax.set_ylabel("Jobs", color=MPL_DARK, fontsize=10)
    ax.set_facecolor("#F4F6F9")
    fig.patch.set_facecolor("white")
    ax.yaxis.grid(True, color="white", linewidth=1.5, zorder=0)
    ax.set_axisbelow(True)
    ax.tick_params(colors=MPL_DARK)
    ax.spines[:].set_visible(False)
    ax.legend(framealpha=0, fontsize=9)
    fig.tight_layout()
    return fig_to_image(fig)


# ── PPTX helpers ──────────────────────────────────────────────────────────────

def set_bg(slide, color):
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = color


def add_textbox(slide, text, left, top, width, height,
                font_size=18, bold=False, color=WHITE, align=PP_ALIGN.LEFT,
                italic=False):
    txb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf  = txb.text_frame
    tf.word_wrap = True
    p   = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.size = Pt(font_size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = color
    return txb


def add_rect(slide, left, top, width, height, fill_color, line_color=None):
    shape = slide.shapes.add_shape(
        1,  # MSO_SHAPE_TYPE.RECTANGLE
        Inches(left), Inches(top), Inches(width), Inches(height)
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill_color
    if line_color:
        shape.line.color.rgb = line_color
    else:
        shape.line.fill.background()
    return shape


def add_kpi_card(slide, left, top, label, value, sub="", good=None):
    card_color = LIGHT_BLUE
    add_rect(slide, left, top, 2.1, 1.35, card_color)
    add_textbox(slide, value, left + 0.12, top + 0.12, 1.9, 0.55,
                font_size=26, bold=True,
                color=GREEN if good is True else RED if good is False else MID_BLUE,
                align=PP_ALIGN.CENTER)
    add_textbox(slide, label, left + 0.08, top + 0.65, 1.95, 0.35,
                font_size=10, color=DARK_BLUE, align=PP_ALIGN.CENTER)
    if sub:
        add_textbox(slide, sub, left + 0.08, top + 0.98, 1.95, 0.28,
                    font_size=8, italic=True, color=MID_GRAY, align=PP_ALIGN.CENTER)


def add_image_from_buf(slide, buf, left, top, width, height):
    slide.shapes.add_picture(buf, Inches(left), Inches(top), Inches(width), Inches(height))


def add_slide_header(slide, title, subtitle=""):
    add_rect(slide, 0, 0, 10, 1.1, DARK_BLUE)
    add_textbox(slide, title, 0.3, 0.08, 9, 0.6, font_size=22, bold=True, color=WHITE)
    if subtitle:
        add_textbox(slide, subtitle, 0.3, 0.68, 9, 0.35, font_size=11,
                    color=LIGHT_BLUE, italic=True)
    add_rect(slide, 0, 1.1, 10, 0.06, MID_BLUE)


def footer(slide, text="Telamon de México · K1 Max Fleet Report · Created by Arturo Rebolledo"):
    add_textbox(slide, text, 0.2, 7.15, 9.6, 0.3, font_size=7,
                color=MID_GRAY, align=PP_ALIGN.CENTER)


# ── Slides ────────────────────────────────────────────────────────────────────

def slide_title(prs):
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank
    set_bg(slide, DARK_BLUE)

    # Top accent bar
    add_rect(slide, 0, 0, 10, 0.18, MID_BLUE)

    # Logo placeholder text
    add_textbox(slide, "TELAMON DE MÉXICO", 0.5, 0.35, 9, 0.55,
                font_size=13, bold=True, color=LIGHT_BLUE, align=PP_ALIGN.CENTER)

    # Main title
    add_textbox(slide, "K1 Max Fleet", 0.5, 1.0, 9, 1.1,
                font_size=44, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
    add_textbox(slide, "Performance Report", 0.5, 2.0, 9, 0.75,
                font_size=30, bold=False, color=LIGHT_BLUE, align=PP_ALIGN.CENTER)

    # Divider
    add_rect(slide, 3.5, 2.9, 3, 0.05, MID_BLUE)

    # Date and scope
    add_textbox(slide, "All-time · Data extracted June 16, 2026", 0.5, 3.1, 9, 0.4,
                font_size=12, color=MID_GRAY, align=PP_ALIGN.CENTER)
    add_textbox(slide, "8 active printers · 1,604 total jobs", 0.5, 3.55, 9, 0.4,
                font_size=11, color=MID_GRAY, align=PP_ALIGN.CENTER)

    # Bottom credit
    add_textbox(slide, "Created by Arturo Rebolledo", 0.5, 7.0, 9, 0.35,
                font_size=9, color=MID_GRAY, align=PP_ALIGN.CENTER, italic=True)


def slide_overview(prs, printers):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, LIGHT_GRAY)
    add_slide_header(slide, "Fleet Overview", "All-time cumulative results — 8 active printers")

    total_completed  = sum(p["completed"] for p in printers)
    total_cancelled  = sum(p["cancelled"] for p in printers)
    total_failed     = sum(p["failed"] for p in printers)
    total_jobs       = total_completed + total_cancelled + total_failed
    total_wasted     = sum(p["wasted_h"] for p in printers)
    total_productive = sum(p["productive_h"] for p in printers)
    fleet_rate       = round(total_completed / total_jobs * 100, 1) if total_jobs else 0

    best  = max(printers, key=lambda p: p["success_pct"])
    worst = min(printers, key=lambda p: p["success_pct"])

    kpis = [
        (0.3,  "Total Jobs",        str(total_jobs),              "",               None),
        (2.55, "Completed",         str(total_completed),         f"{fleet_rate}% success", True),
        (4.8,  "Cancelled/Failed",  str(total_cancelled + total_failed), "",        False),
        (7.05, "Wasted Machine Time", f"{total_wasted:.0f} h",   f"vs {total_productive:.0f}h productive", False),
    ]
    for left, label, value, sub, good in kpis:
        add_kpi_card(slide, left, 1.4, label, value, sub, good)

    add_rect(slide, 0.3, 3.0, 4.5, 1.5, WHITE)
    add_textbox(slide, "Best Performer", 0.45, 3.1, 4.2, 0.35, font_size=10,
                bold=True, color=MID_GRAY)
    add_textbox(slide, best["name"], 0.45, 3.42, 4.2, 0.5, font_size=22,
                bold=True, color=GREEN)
    add_textbox(slide, f"{best['success_pct']}% success rate · {best['completed']} jobs completed",
                0.45, 3.9, 4.2, 0.4, font_size=10, color=DARK_BLUE)

    add_rect(slide, 5.1, 3.0, 4.5, 1.5, WHITE)
    add_textbox(slide, "Needs Attention", 5.25, 3.1, 4.2, 0.35, font_size=10,
                bold=True, color=MID_GRAY)
    add_textbox(slide, worst["name"], 5.25, 3.42, 4.2, 0.5, font_size=22,
                bold=True, color=RED)
    add_textbox(slide, f"{worst['success_pct']}% success rate · {worst['cancelled']} cancellations",
                5.25, 3.9, 4.2, 0.4, font_size=10, color=DARK_BLUE)

    add_textbox(slide,
                f"The fleet processed {total_jobs} jobs since tracking began. "
                f"Cancelled and failed jobs consumed {total_wasted:.0f} hours of machine time.",
                0.3, 4.75, 9.4, 0.6, font_size=10, color=DARK_BLUE, italic=True)

    footer(slide)


def slide_success_rate(prs, printers):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, LIGHT_GRAY)
    add_slide_header(slide, "Success Rate by Printer",
                     "Completed ÷ total finished jobs (completed + cancelled + failed)")

    img = chart_success_rate(printers)
    add_image_from_buf(slide, img, 0.3, 1.25, 9.4, 4.2)

    add_rect(slide, 0.3, 5.6, 2.8, 0.55, WHITE)
    add_textbox(slide, "Green ≥ 70%   Orange 55–70%   Red < 55%",
                0.45, 5.68, 2.6, 0.35, font_size=9, color=DARK_BLUE)

    footer(slide)


def slide_job_breakdown(prs, printers):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, LIGHT_GRAY)
    add_slide_header(slide, "Job Breakdown by Printer",
                     "Count of completed, cancelled, and failed jobs per printer")

    img = chart_job_breakdown(printers)
    add_image_from_buf(slide, img, 0.3, 1.25, 9.4, 4.2)

    footer(slide)


def slide_wasted_time(prs, printers):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, LIGHT_GRAY)
    add_slide_header(slide, "Productive vs. Wasted Machine Time",
                     "Hours spent on completed jobs vs. hours lost to cancellations and failures")

    img = chart_wasted_vs_productive(printers)
    add_image_from_buf(slide, img, 0.3, 1.25, 9.4, 4.2)

    total_wasted     = sum(p["wasted_h"] for p in printers)
    total_productive = sum(p["productive_h"] for p in printers)
    efficiency       = round(total_productive / (total_wasted + total_productive) * 100, 1)

    add_rect(slide, 0.3, 5.6, 9.4, 0.6, WHITE)
    add_textbox(slide,
                f"Fleet total: {total_productive:.0f}h productive · {total_wasted:.0f}h wasted · "
                f"{efficiency}% time efficiency",
                0.5, 5.7, 9.0, 0.4, font_size=10, bold=True, color=DARK_BLUE)

    footer(slide)


def slide_per_printer_table(prs, printers):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, LIGHT_GRAY)
    add_slide_header(slide, "Per-Printer Detail", "All-time stats for each active printer")

    headers = ["Printer", "Completed", "Cancelled", "Failed", "Wasted (h)", "Productive (h)", "Success %"]
    col_widths = [1.4, 1.1, 1.1, 0.9, 1.1, 1.3, 1.0]
    col_starts = [0.2]
    for w in col_widths[:-1]:
        col_starts.append(col_starts[-1] + w)

    row_h = 0.42
    top_start = 1.25

    # Header row
    add_rect(slide, 0.2, top_start, 9.6, row_h, DARK_BLUE)
    for i, (h, left) in enumerate(zip(headers, col_starts)):
        add_textbox(slide, h, left + 0.05, top_start + 0.06, col_widths[i] - 0.1, 0.3,
                    font_size=9, bold=True, color=WHITE, align=PP_ALIGN.CENTER)

    sorted_p = sorted(printers, key=lambda p: p["success_pct"], reverse=True)
    for row_i, p in enumerate(sorted_p):
        top = top_start + row_h * (row_i + 1)
        bg = WHITE if row_i % 2 == 0 else LIGHT_BLUE
        add_rect(slide, 0.2, top, 9.6, row_h, bg)

        vals = [
            p["name"],
            str(p["completed"]),
            str(p["cancelled"]),
            str(p["failed"]),
            f"{p['wasted_h']:.1f}",
            f"{p['productive_h']:.1f}",
            f"{p['success_pct']:.1f}%",
        ]
        for i, (val, left) in enumerate(zip(vals, col_starts)):
            color = DARK_BLUE
            if i == 6:  # success %
                color = GREEN if p["success_pct"] >= 70 else RED if p["success_pct"] < 55 else ORANGE
            add_textbox(slide, val, left + 0.05, top + 0.08, col_widths[i] - 0.1, 0.28,
                        font_size=9, bold=(i == 0), color=color, align=PP_ALIGN.CENTER)

    add_textbox(slide, "Sorted by success rate (highest → lowest)",
                0.2, 7.05, 9.6, 0.28, font_size=8, italic=True, color=MID_GRAY)
    footer(slide)


def slide_conclusions(prs, printers):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, DARK_BLUE)
    add_rect(slide, 0, 0, 10, 0.18, MID_BLUE)

    add_textbox(slide, "Key Takeaways", 0.5, 0.4, 9, 0.7,
                font_size=28, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
    add_rect(slide, 3.5, 1.15, 3, 0.05, MID_BLUE)

    sorted_p = sorted(printers, key=lambda p: p["success_pct"], reverse=True)
    best     = sorted_p[0]
    worst    = sorted_p[-1]
    total_wasted = sum(p["wasted_h"] for p in printers)
    total_jobs   = sum(p["completed"] + p["cancelled"] + p["failed"] for p in printers)
    fleet_rate   = round(sum(p["completed"] for p in printers) / total_jobs * 100, 1)

    points = [
        (GREEN,  f"Best printer: {best['name']} — {best['success_pct']}% success rate"),
        (RED,    f"Most cancellations: {worst['name']} — {worst['success_pct']}% success rate"),
        (ORANGE, f"Fleet success rate: {fleet_rate}% across {total_jobs} total jobs"),
        (LIGHT_BLUE, f"Total wasted machine time: {total_wasted:.0f} hours"),
        (WHITE,  "K1MAX13 and K1MAX14 pending Moonraker installation"),
    ]

    for i, (color, text) in enumerate(points):
        top = 1.4 + i * 0.9
        add_rect(slide, 0.5, top, 0.08, 0.45, color)
        add_textbox(slide, text, 0.75, top + 0.02, 8.5, 0.45,
                    font_size=13, color=WHITE)

    add_textbox(slide, "Created by Arturo Rebolledo · Telamon de México",
                0.5, 7.05, 9, 0.3, font_size=8, color=MID_GRAY, align=PP_ALIGN.CENTER, italic=True)


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    printers = load_summary()
    print(f"Loaded {len(printers)} active printers.")

    prs = Presentation()
    prs.slide_width  = Inches(10)
    prs.slide_height = Inches(7.5)

    slide_title(prs)
    slide_overview(prs, printers)
    slide_success_rate(prs, printers)
    slide_job_breakdown(prs, printers)
    slide_wasted_time(prs, printers)
    slide_per_printer_table(prs, printers)
    slide_conclusions(prs, printers)

    prs.save(OUTPUT_PPTX)
    print(f"Saved: {OUTPUT_PPTX}")


if __name__ == "__main__":
    main()
