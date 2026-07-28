#!/usr/bin/env python3
"""
generate_presentation_jun26.py — Fleet presentation Jun 19-26, clean executive style.

Created by Arturo Rebolledo
"""

import csv
import io
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN

REPORTS_DIR = Path(__file__).resolve().parent.parent / "reports"
SUMMARY_CSV = REPORTS_DIR / "summary_combined_jun26.csv"
DETAIL_CSV  = REPORTS_DIR / "print_history_combined_jun26.csv"
OUTPUT_PPTX = Path(__file__).resolve().parent.parent / "fleet_presentation_jun26.pptx"

# ── Colors ────────────────────────────────────────────────────────────────────
DARK_BLUE  = RGBColor(0x0D, 0x2B, 0x55)
MID_BLUE   = RGBColor(0x1A, 0x5F, 0xA8)
LIGHT_BLUE = RGBColor(0xD6, 0xE8, 0xFF)
GREEN      = RGBColor(0x1E, 0xA3, 0x6A)
DARK_GREEN = RGBColor(0x14, 0x6B, 0x46)
RED        = RGBColor(0xD6, 0x3F, 0x3F)
DARK_RED   = RGBColor(0x8B, 0x1A, 0x1A)
ORANGE     = RGBColor(0xF5, 0xA6, 0x23)
WHITE      = RGBColor(0xFF, 0xFF, 0xFF)
LIGHT_GRAY = RGBColor(0xF4, 0xF6, 0xF9)
MID_GRAY   = RGBColor(0x8A, 0x99, 0xAA)
DARK_GRAY  = RGBColor(0x44, 0x55, 0x66)

MPL_DARK   = "#0D2B55"
MPL_MID    = "#1A5FA8"
MPL_GREEN  = "#1EA36A"
MPL_RED    = "#D63F3F"
MPL_ORANGE = "#F5A623"
MPL_YELLOW = "#F5D023"
MPL_GRAY   = "#8A99AA"
MPL_LIGHT  = "#D6E8FF"


# ── Data ──────────────────────────────────────────────────────────────────────

def load_data():
    FAILED = {"error", "klippy_shutdown", "klippy_disconnect", "server_exit"}

    # Summary per printer
    printers = []
    with open(SUMMARY_CSV, newline="") as f:
        for row in csv.DictReader(f):
            if row["printer"] == "FLEET TOTAL":
                fleet = row
                continue
            printers.append({
                "name":         row["printer"].replace("TELAMON", ""),
                "scope":        row["scope"],
                "completed":    int(row["completed"]),
                "scrap":        int(row["scrap"]),
                "cancelled":    int(row["cancelled"]),
                "failed":       int(row["failed"]),
                "wasted_h":     float(row["wasted_h"]),
                "productive_h": float(row["productive_h"]),
                "success_pct":  float(row["true_success_rate_pct"]),
            })

    # Fleet totals
    totals = {
        "completed":    int(fleet["completed"]),
        "scrap":        int(fleet["scrap"]),
        "cancelled":    int(fleet["cancelled"]),
        "failed":       int(fleet["failed"]),
        "wasted_h":     float(fleet["wasted_h"]),
        "productive_h": float(fleet["productive_h"]),
        "success_pct":  float(fleet["true_success_rate_pct"]),
        "total_jobs":   int(fleet["completed"]) + int(fleet["scrap"]) + int(fleet["cancelled"]) + int(fleet["failed"]),
    }

    # File stats
    files = defaultdict(lambda: {
        "completed": 0, "scrap": 0, "cancelled": 0, "failed": 0,
        "print_min": 0.0, "filament_g": 0.0, "printers": set(),
    })
    with open(DETAIL_CSV, newline="") as f:
        for row in csv.DictReader(f):
            fn = row["filename"].strip()
            if not fn: continue
            st, sc = row["status"], row["scrap"] == "yes"
            files[fn]["print_min"]  += float(row["print_duration_min"] or 0)
            files[fn]["filament_g"] += float(row["filament_used_g"] or 0)
            files[fn]["printers"].add(row["printer"])
            if st == "completed":
                files[fn]["scrap" if sc else "completed"] += 1
            elif st == "cancelled":
                files[fn]["cancelled"] += 1
            elif st in FAILED:
                files[fn]["failed"] += 1

    file_list = []
    for fn, s in files.items():
        total = s["completed"] + s["scrap"] + s["cancelled"] + s["failed"]
        if total < 3: continue
        file_list.append({
            "filename":    fn,
            "label":       fn.replace(".gcode", "").replace("_PETG_", " · ").replace("_", " "),
            "short":       fn.replace(".gcode", "").replace("_PETG", "").split("_")[0],
            "completed":   s["completed"],
            "scrap":       s["scrap"],
            "cancelled":   s["cancelled"],
            "failed":      s["failed"],
            "bad":         s["scrap"] + s["cancelled"] + s["failed"],
            "total":       total,
            "success_pct": round(s["completed"] / total * 100, 1),
            "print_h":     round(s["print_min"] / 60, 1),
            "filament_kg": round(s["filament_g"] / 1000, 2),
            "n_printers":  len(s["printers"]),
        })

    most_cancelled = sorted(file_list, key=lambda x: x["cancelled"], reverse=True)[0]
    most_successful = sorted(file_list, key=lambda x: x["completed"], reverse=True)[0]

    return printers, totals, most_cancelled, most_successful


# ── PPTX helpers ──────────────────────────────────────────────────────────────

def fig_to_buf(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
    buf.seek(0)
    plt.close(fig)
    return buf


def set_bg(slide, color):
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = color


def tb(slide, text, l, t, w, h, size=14, bold=False, color=WHITE,
       align=PP_ALIGN.LEFT, italic=False):
    txb = slide.shapes.add_textbox(Inches(l), Inches(t), Inches(w), Inches(h))
    tf  = txb.text_frame
    tf.word_wrap = True
    p   = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.size    = Pt(size)
    run.font.bold    = bold
    run.font.italic  = italic
    run.font.color.rgb = color
    return txb


def rect(slide, l, t, w, h, fill, line=None):
    s = slide.shapes.add_shape(1, Inches(l), Inches(t), Inches(w), Inches(h))
    s.fill.solid()
    s.fill.fore_color.rgb = fill
    if line:
        s.line.color.rgb = line
    else:
        s.line.fill.background()
    return s


def add_img(slide, buf, l, t, w, h):
    slide.shapes.add_picture(buf, Inches(l), Inches(t), Inches(w), Inches(h))


def footer(slide):
    tb(slide, "Telamon de México  ·  K1 Max Fleet  ·  Jun 19–26, 2026  ·  Created by Arturo Rebolledo",
       0, 7.18, 10, 0.28, size=7, color=MID_GRAY, align=PP_ALIGN.CENTER)


def big_number_card(slide, l, t, value, label, sub="", value_color=WHITE, bg=DARK_BLUE):
    rect(slide, l, t, 2.25, 1.6, bg)
    tb(slide, value, l + 0.1, t + 0.12, 2.05, 0.85,
       size=36, bold=True, color=value_color, align=PP_ALIGN.CENTER)
    tb(slide, label, l + 0.1, t + 0.95, 2.05, 0.38,
       size=10, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
    if sub:
        tb(slide, sub, l + 0.1, t + 1.3, 2.05, 0.25,
           size=8, italic=True, color=MID_GRAY, align=PP_ALIGN.CENTER)


# ── Charts ────────────────────────────────────────────────────────────────────

def chart_success_bar(printers):
    """Single horizontal bar chart — clean and readable."""
    sorted_p = sorted(printers, key=lambda x: x["success_pct"])
    names  = [p["name"] for p in sorted_p]
    values = [p["success_pct"] for p in sorted_p]
    colors = [MPL_GREEN if v >= 70 else MPL_ORANGE if v >= 50 else MPL_RED for v in values]

    fig, ax = plt.subplots(figsize=(8, 5))
    fig.patch.set_facecolor("white")
    ax.set_facecolor("#F7F9FC")

    bars = ax.barh(names, values, color=colors, height=0.6, zorder=3)
    ax.set_xlim(0, 110)
    ax.axvline(70, color=MPL_MID, linewidth=1.5, linestyle="--", alpha=0.7, zorder=4)
    ax.text(71, -0.7, "70% target", color=MPL_MID, fontsize=8, va="bottom")

    ax.xaxis.grid(True, color="white", linewidth=2, zorder=0)
    ax.set_axisbelow(True)
    ax.spines[:].set_visible(False)
    ax.tick_params(left=False, bottom=False, labelsize=9, colors=MPL_DARK)
    ax.set_xlabel("True Success Rate (%)", color=MPL_DARK, fontsize=10, labelpad=8)

    for bar, val in zip(bars, values):
        ax.text(val + 1.5, bar.get_y() + bar.get_height() / 2,
                f"{val:.0f}%", va="center", fontsize=9, fontweight="bold", color=MPL_DARK)

    fig.tight_layout(pad=1.5)
    return fig_to_buf(fig)


def chart_donut(f):
    vals   = [f["completed"], f["scrap"], f["cancelled"], f["failed"]]
    labels = ["Completed", "Scrap", "Cancelled", "Failed"]
    colors = [MPL_GREEN, MPL_YELLOW, MPL_ORANGE, MPL_RED]
    vals_nz   = [(v, l, c) for v, l, c in zip(vals, labels, colors) if v > 0]

    fig, ax = plt.subplots(figsize=(3.5, 3.5))
    fig.patch.set_facecolor("white")
    wedges, _ = ax.pie(
        [x[0] for x in vals_nz],
        colors=[x[2] for x in vals_nz],
        startangle=90,
        wedgeprops={"width": 0.55, "edgecolor": "white", "linewidth": 2},
    )
    patches = [mpatches.Patch(color=c, label=f"{l} ({v})") for v, l, c in vals_nz]
    ax.legend(handles=patches, loc="lower center", fontsize=8,
              framealpha=0, bbox_to_anchor=(0.5, -0.18), ncol=2)
    ax.text(0, 0, str(f["total"]), ha="center", va="center",
            fontsize=22, fontweight="bold", color=MPL_DARK)
    ax.text(0, -0.35, "attempts", ha="center", va="center",
            fontsize=9, color=MPL_GRAY)
    fig.tight_layout(pad=0.5)
    return fig_to_buf(fig)


# ── Slides ────────────────────────────────────────────────────────────────────

def slide_title(prs):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, DARK_BLUE)

    # Top stripe
    rect(slide, 0, 0, 10, 0.12, MID_BLUE)
    # Bottom stripe
    rect(slide, 0, 7.38, 10, 0.12, MID_BLUE)

    # Left accent bar
    rect(slide, 0.5, 1.5, 0.08, 4.0, MID_BLUE)

    tb(slide, "TELAMON DE MÉXICO", 0.75, 1.6, 8.5, 0.5,
       size=12, bold=True, color=LIGHT_BLUE)
    tb(slide, "K1 Max Fleet", 0.75, 2.15, 8.5, 1.4,
       size=52, bold=True, color=WHITE)
    tb(slide, "Performance Report", 0.75, 3.5, 8.5, 0.7,
       size=24, color=LIGHT_BLUE)

    rect(slide, 0.75, 4.4, 4.0, 0.04, MID_BLUE)

    tb(slide, "Jun 19 – 26, 2026", 0.75, 4.6, 5, 0.4,
       size=13, color=MID_GRAY)
    tb(slide, "13 active printers  ·  1,141 jobs  ·  20% scrap adjustment",
       0.75, 5.05, 8, 0.35, size=11, color=DARK_GRAY)

    tb(slide, "Created by Arturo Rebolledo", 0.75, 6.8, 8.5, 0.3,
       size=9, italic=True, color=DARK_GRAY)


def slide_overview(prs, totals):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, LIGHT_GRAY)

    # Header band
    rect(slide, 0, 0, 10, 1.0, DARK_BLUE)
    tb(slide, "Fleet at a Glance", 0.4, 0.12, 9, 0.5,
       size=24, bold=True, color=WHITE)
    tb(slide, "Jun 19–26  ·  All 13 printers  ·  20% scrap reclassification applied",
       0.4, 0.62, 9, 0.3, size=10, color=LIGHT_BLUE)

    # 6 big number cards — 3 per row
    cards = [
        (0.3,  1.2, str(totals["total_jobs"]),        "TOTAL JOBS",         "",                      WHITE),
        (2.65, 1.2, str(totals["completed"]),          "COMPLETED (REAL)",   f"{totals['success_pct']:.0f}% true success", GREEN),
        (5.0,  1.2, str(totals["scrap"]),              "SCRAP (20% adj.)",   "reclassified from OK",  ORANGE),
        (7.35, 1.2, str(totals["cancelled"]),          "CANCELLED",          "",                      RED),
        (0.3,  3.0, f"{totals['wasted_h']:.0f} h",    "WASTED MACHINE TIME","lost to bad jobs",      RED),
        (2.65, 3.0, f"{totals['productive_h']:.0f} h","PRODUCTIVE TIME",    "real completed jobs",   GREEN),
    ]
    for l, t, val, label, sub, vc in cards:
        big_number_card(slide, l, t, val, label, sub, value_color=vc)

    # Efficiency insight box
    eff = round(totals["productive_h"] / (totals["productive_h"] + totals["wasted_h"]) * 100)
    rect(slide, 5.0, 3.0, 4.6, 1.6, DARK_BLUE)
    tb(slide, f"{eff}%", 5.0, 3.08, 4.6, 0.9,
       size=52, bold=True, color=LIGHT_BLUE, align=PP_ALIGN.CENTER)
    tb(slide, "TIME EFFICIENCY", 5.0, 3.95, 4.6, 0.35,
       size=10, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
    tb(slide, "productive ÷ total machine hours", 5.0, 4.3, 4.6, 0.25,
       size=8, italic=True, color=MID_GRAY, align=PP_ALIGN.CENTER)

    footer(slide)


def slide_success_rate(prs, printers):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, WHITE)

    rect(slide, 0, 0, 10, 1.0, DARK_BLUE)
    tb(slide, "Success Rate by Printer", 0.4, 0.12, 9, 0.5,
       size=24, bold=True, color=WHITE)
    tb(slide, "True success = completed (real) ÷ total jobs · after 20% scrap reclassification",
       0.4, 0.62, 9, 0.3, size=10, color=LIGHT_BLUE)

    img = chart_success_bar(printers)
    add_img(slide, img, 0.3, 1.1, 7.2, 5.6)

    # Legend + best/worst panel
    rect(slide, 7.65, 1.1, 2.1, 5.6, LIGHT_GRAY)

    best  = max(printers, key=lambda p: p["success_pct"])
    worst = min(printers, key=lambda p: p["success_pct"])

    tb(slide, "BEST", 7.75, 1.2, 1.9, 0.3, size=8, bold=True, color=MID_GRAY)
    rect(slide, 7.75, 1.52, 1.9, 0.05, GREEN)
    tb(slide, best["name"], 7.75, 1.6, 1.9, 0.45,
       size=16, bold=True, color=GREEN, align=PP_ALIGN.CENTER)
    tb(slide, f"{best['success_pct']:.0f}%", 7.75, 2.02, 1.9, 0.55,
       size=28, bold=True, color=DARK_GREEN, align=PP_ALIGN.CENTER)
    tb(slide, f"{best['completed']} completed", 7.75, 2.55, 1.9, 0.3,
       size=9, color=DARK_GRAY, align=PP_ALIGN.CENTER)

    rect(slide, 7.75, 3.05, 1.9, 0.04, MID_GRAY)

    tb(slide, "NEEDS ATTENTION", 7.75, 3.2, 1.9, 0.3, size=8, bold=True, color=MID_GRAY)
    rect(slide, 7.75, 3.52, 1.9, 0.05, RED)
    tb(slide, worst["name"], 7.75, 3.6, 1.9, 0.45,
       size=16, bold=True, color=RED, align=PP_ALIGN.CENTER)
    tb(slide, f"{worst['success_pct']:.0f}%", 7.75, 4.02, 1.9, 0.55,
       size=28, bold=True, color=DARK_RED, align=PP_ALIGN.CENTER)
    tb(slide, f"{worst['cancelled']+worst['scrap']} bad jobs", 7.75, 4.55, 1.9, 0.3,
       size=9, color=DARK_GRAY, align=PP_ALIGN.CENTER)

    # Legend
    for col, label in [(MPL_GREEN, "≥ 70%  good"), (MPL_ORANGE, "50–70%  ok"), (MPL_RED, "<50%  critical")]:
        y = {"≥ 70%  good": 5.65, "50–70%  ok": 5.98, "<50%  critical": 6.31}[label]
        fig, ax = plt.subplots(figsize=(0.18, 0.18))
        ax.set_facecolor(col); fig.patch.set_facecolor(col)
        fig.subplots_adjust(0,0,1,1); ax.axis("off")
        buf = fig_to_buf(fig)
        add_img(slide, buf, 7.75, y, 0.18, 0.18)
        tb(slide, label, 8.0, y - 0.02, 1.7, 0.25, size=8, color=DARK_GRAY)

    footer(slide)


def slide_spotlight_cancel(prs, f):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, WHITE)

    # Dark header
    rect(slide, 0, 0, 10, 1.0, DARK_RED)
    tb(slide, "Most Cancelled Part", 0.4, 0.08, 9, 0.5,
       size=24, bold=True, color=WHITE)
    tb(slide, "The file with the highest number of cancellations across the fleet",
       0.4, 0.62, 9, 0.3, size=10, italic=True, color=RGBColor(0xFF,0xCC,0xCC))

    # Part name
    rect(slide, 0.3, 1.1, 9.4, 0.85, LIGHT_GRAY)
    part_label = f["label"][:70]
    tb(slide, part_label, 0.5, 1.18, 9.0, 0.65,
       size=17, bold=True, color=DARK_BLUE, align=PP_ALIGN.LEFT)

    # Donut left
    img = chart_donut(f)
    add_img(slide, img, 0.3, 2.1, 4.0, 4.0)

    # Stats right
    stats = [
        ("Total attempts",    str(f["total"]),          WHITE,   DARK_BLUE),
        ("Cancelled",         str(f["cancelled"]),       RED,     WHITE),
        ("Completed (real)",  str(f["completed"]),       GREEN,   WHITE),
        ("Scrap (20% adj.)",  str(f["scrap"]),           ORANGE,  WHITE),
        ("Success rate",      f"{f['success_pct']:.0f}%", MID_BLUE, WHITE),
        ("Printers ran it",   f"{f['n_printers']} / 13", DARK_BLUE, WHITE),
        ("Time lost",         f"{f['print_h']} h",       DARK_BLUE, WHITE),
    ]
    for i, (label, value, bg, txt) in enumerate(stats):
        top = 2.1 + i * 0.72
        rect(slide, 4.55, top, 5.15, 0.62, bg)
        tb(slide, label, 4.7, top + 0.06, 3.2, 0.28, size=10, color=txt)
        tb(slide, value, 7.8, top + 0.04, 1.7, 0.4, size=18, bold=True,
           color=txt, align=PP_ALIGN.RIGHT)

    footer(slide)


def slide_spotlight_success(prs, f):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, WHITE)

    rect(slide, 0, 0, 10, 1.0, DARK_GREEN)
    tb(slide, "Most Successful Part", 0.4, 0.08, 9, 0.5,
       size=24, bold=True, color=WHITE)
    tb(slide, "The file with the highest number of real completions across the fleet",
       0.4, 0.62, 9, 0.3, size=10, italic=True, color=RGBColor(0xCC,0xFF,0xDD))

    rect(slide, 0.3, 1.1, 9.4, 0.85, LIGHT_GRAY)
    tb(slide, f["label"][:70], 0.5, 1.18, 9.0, 0.65,
       size=17, bold=True, color=DARK_BLUE)

    img = chart_donut(f)
    add_img(slide, img, 0.3, 2.1, 4.0, 4.0)

    stats = [
        ("Total attempts",    str(f["total"]),           WHITE,   DARK_BLUE),
        ("Completed (real)",  str(f["completed"]),        GREEN,   WHITE),
        ("Cancelled",         str(f["cancelled"]),        ORANGE,  WHITE),
        ("Scrap (20% adj.)",  str(f["scrap"]),            ORANGE,  WHITE),
        ("Success rate",      f"{f['success_pct']:.0f}%", MID_BLUE, WHITE),
        ("Printers ran it",   f"{f['n_printers']} / 13", DARK_BLUE, WHITE),
        ("Productive time",   f"{f['print_h']} h",       DARK_BLUE, WHITE),
    ]
    for i, (label, value, bg, txt) in enumerate(stats):
        top = 2.1 + i * 0.72
        rect(slide, 4.55, top, 5.15, 0.62, bg)
        tb(slide, label, 4.7, top + 0.06, 3.2, 0.28, size=10, color=txt)
        tb(slide, value, 7.8, top + 0.04, 1.7, 0.4, size=18, bold=True,
           color=txt, align=PP_ALIGN.RIGHT)

    footer(slide)


def slide_takeaways(prs, printers, totals, most_cancelled, most_successful):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_bg(slide, DARK_BLUE)

    rect(slide, 0, 0, 10, 0.12, MID_BLUE)
    rect(slide, 0, 7.38, 10, 0.12, MID_BLUE)
    rect(slide, 0.4, 0.25, 0.08, 6.6, MID_BLUE)

    tb(slide, "Key Takeaways", 0.65, 0.3, 9, 0.65,
       size=30, bold=True, color=WHITE)

    best  = max(printers, key=lambda p: p["success_pct"])
    worst = min(printers, key=lambda p: p["success_pct"])
    eff   = round(totals["productive_h"] / (totals["productive_h"] + totals["wasted_h"]) * 100)

    points = [
        (GREEN,      f"Best printer: {best['name']}  —  {best['success_pct']:.0f}% true success rate"),
        (RED,        f"Worst printer: {worst['name']}  —  {worst['success_pct']:.0f}% · most bad jobs"),
        (ORANGE,     f"Fleet success rate: {totals['success_pct']:.0f}% across {totals['total_jobs']} total jobs"),
        (LIGHT_BLUE, f"Time efficiency: {eff}%  —  {totals['wasted_h']:.0f}h wasted out of {totals['productive_h']+totals['wasted_h']:.0f}h total"),
        (RED,        f"Most cancelled: {most_cancelled['label'][:45]}  ({most_cancelled['cancelled']} cancels, {most_cancelled['n_printers']} printers)"),
        (GREEN,      f"Most successful: {most_successful['label'][:43]}  ({most_successful['completed']} completions, {most_successful['success_pct']:.0f}%)"),
        (ORANGE,     f"K1MAX5, K1MAX7, K1MAX8 back online — history recovered and included"),
    ]

    for i, (color, text) in enumerate(points):
        top = 1.1 + i * 0.83
        rect(slide, 0.65, top + 0.06, 0.45, 0.45, color)
        tb(slide, text, 1.25, top + 0.04, 8.4, 0.55, size=13, color=WHITE)

    tb(slide, "Created by Arturo Rebolledo  ·  Telamon de México",
       0, 7.1, 10, 0.28, size=8, italic=True, color=MID_GRAY, align=PP_ALIGN.CENTER)


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print("Loading data...")
    printers, totals, most_cancelled, most_successful = load_data()
    print(f"  {len(printers)} printers  |  most cancelled: {most_cancelled['label'][:40]}")
    print(f"  most successful: {most_successful['label'][:40]}")

    prs = Presentation()
    prs.slide_width  = Inches(10)
    prs.slide_height = Inches(7.5)

    print("Building slides...")
    slide_title(prs)
    slide_overview(prs, totals)
    slide_success_rate(prs, printers)
    slide_spotlight_cancel(prs, most_cancelled)
    slide_spotlight_success(prs, most_successful)
    slide_takeaways(prs, printers, totals, most_cancelled, most_successful)

    prs.save(OUTPUT_PPTX)
    print(f"Saved: {OUTPUT_PPTX}")


if __name__ == "__main__":
    main()
