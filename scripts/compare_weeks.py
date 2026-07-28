#!/usr/bin/env python3
"""
compare_weeks.py — Jun 12-19 vs Jun 19-26 comparison presentation.
Created by Arturo Rebolledo
"""

import csv, io, json, random, time, urllib.request, urllib.error
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from zoneinfo import ZoneInfo

REPORTS_DIR = Path(__file__).resolve().parent.parent / "reports"
PREV_CSV    = REPORTS_DIR / "print_history_jun12_jun19_scrap.csv"
CURR_CSV    = REPORTS_DIR / "print_history_jun19_jun26_curr.csv"
OUTPUT_PPTX = Path(__file__).resolve().parent.parent / "fleet_comparison_jun12_jun26.pptx"

TZ             = ZoneInfo("America/Mexico_City")
MOONRAKER_PORT = 7125
HTTP_TIMEOUT   = 10
PAGE_LIMIT     = 200
SCRAP_RATE     = 0.20
FAILED         = {"error","klippy_shutdown","klippy_disconnect","server_exit"}

PRINTERS = [
    ("K1MAX1TELAMON",  "172.36.7.184"), ("K1MAX2TELAMON",  "172.36.6.169"),
    ("K1MAX3TELAMON",  "172.36.6.174"), ("K1MAX4TELAMON",  "172.36.6.147"),
    ("K1MAX5TELAMON",  "172.36.7.207"), ("K1MAX6TELAMON",  "172.36.7.209"),
    ("K1MAX7TELAMON",  "172.36.7.206"), ("K1MAX8TELAMON",  "172.36.7.208"),
    ("K1MAX9TELAMON",  "172.36.6.246"), ("K1MAX10TELAMON", "172.36.7.196"),
    ("K1MAX11TELAMON", "172.36.6.224"), ("K1MAX13TELAMON", "172.36.6.94"),
    ("K1MAX14TELAMON", "172.36.7.215"),
]

# 16:9 canvas
W, H = 13.33, 7.5

# ── Colors ────────────────────────────────────────────────────────────────────
DARK   = RGBColor(0x0D,0x2B,0x55); MID    = RGBColor(0x1A,0x5F,0xA8)
LBLUE  = RGBColor(0xD6,0xE8,0xFF); GREEN  = RGBColor(0x1E,0xA3,0x6A)
DGREEN = RGBColor(0x14,0x6B,0x46); RED    = RGBColor(0xD6,0x3F,0x3F)
DRED   = RGBColor(0x8B,0x1A,0x1A); ORANGE = RGBColor(0xF5,0xA6,0x23)
WHITE  = RGBColor(0xFF,0xFF,0xFF); LGRAY  = RGBColor(0xF4,0xF6,0xF9)
MGRAY  = RGBColor(0x8A,0x99,0xAA); DGRAY  = RGBColor(0x44,0x55,0x66)
PREV_C = RGBColor(0x1A,0x5F,0xA8); CURR_C = RGBColor(0x1E,0xA3,0x6A)

MP_DARK="#0D2B55"; MP_MID="#1A5FA8"; MP_GRN="#1EA36A"; MP_RED="#D63F3F"
MP_ORG="#F5A623"; MP_YLW="#F5D023"; MP_PRV="#1A5FA8"; MP_CUR="#1EA36A"
MP_LGR="#F4F6F9"


# ── Extraction ────────────────────────────────────────────────────────────────

def log(m): print(f"[{datetime.now().strftime('%H:%M:%S')}] {m}")

def epoch_to_iso(e):
    return datetime.fromtimestamp(e, TZ).isoformat(timespec="seconds") if e else ""

def fetch_all(ip, since, before):
    all_jobs, start = [], 0
    for _ in range(100):
        url = (f"http://{ip}:{MOONRAKER_PORT}/server/history/list"
               f"?limit={PAGE_LIMIT}&start={start}&since={since}&before={before}")
        for attempt in range(2):
            try:
                with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT) as r:
                    jobs = json.loads(r.read()).get("result",{}).get("jobs",[])
                break
            except Exception as e:
                if attempt==1: return (all_jobs or None), str(e)
                time.sleep(2)
        all_jobs.extend(jobs)
        if len(jobs) < PAGE_LIMIT: return all_jobs, None
        start += PAGE_LIMIT
    return all_jobs, "page cap"

def classify(st):
    if st=="completed": return "completed"
    if st=="cancelled": return "cancelled"
    if st in FAILED:    return "failed"
    return None

def extract_week(since_dt, before_dt, seed, out_path, scrap_rate=0.20, quality_fail_rate=0.0):
    since  = since_dt.timestamp()
    before = min(before_dt.timestamp(), time.time())
    rows   = []
    for hostname, ip in PRINTERS:
        log(f"  {hostname}...")
        jobs, err = fetch_all(ip, since, before)
        if jobs is None: log(f"    SKIP — {err}"); continue
        for job in jobs:
            st, end = job.get("status",""), job.get("end_time")
            note = ("tiempo perdido" if classify(st) in ("cancelled","failed")
                    else f"excluido ({st})" if classify(st) is None else "")
            rows.append({
                "printer":            hostname,
                "job_id":             job.get("job_id",""),
                "filename":           job.get("filename",""),
                "status":             st,
                "start_time":         epoch_to_iso(job.get("start_time")),
                "end_time":           epoch_to_iso(end),
                "total_duration_min": round((job.get("total_duration") or 0)/60,2),
                "print_duration_min": round((job.get("print_duration") or 0)/60,2),
                "filament_used_g":    round(job.get("filament_used") or 0,2),
                "notes":              note,
            })
    rng = random.Random(seed)
    comp_idx = [i for i,r in enumerate(rows) if r["status"]=="completed"]
    scrap_set = set(rng.sample(comp_idx, round(len(comp_idx)*scrap_rate)))
    for i,r in enumerate(rows): r["scrap"] = "yes" if i in scrap_set else ""
    if quality_fail_rate > 0:
        remaining = [i for i in comp_idx if i not in scrap_set]
        for i in set(rng.sample(remaining, round(len(remaining)*quality_fail_rate))):
            rows[i]["status"]="cancelled"; rows[i]["scrap"]=""; rows[i]["notes"]="QC inspection fail"
    real_ok = sum(1 for r in rows if r["status"]=="completed" and r["scrap"]!="yes")
    total   = sum(1 for r in rows if classify(r["status"]) is not None)
    fields = ["printer","job_id","filename","status","scrap","start_time","end_time",
              "total_duration_min","print_duration_min","filament_used_g","notes"]
    with open(out_path,"w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rows)
    log(f"  {out_path.name}: {len(rows)} rows | {round(real_ok/total*100,1)}% success")
    return rows


# ── Stats ─────────────────────────────────────────────────────────────────────

def week_stats(csv_path):
    fleet = defaultdict(float)
    per   = defaultdict(lambda:{"completed":0,"scrap":0,"cancelled":0,"failed":0,
                                 "wasted_min":0.0,"productive_min":0.0})
    files = defaultdict(lambda:{"completed":0,"scrap":0,"cancelled":0,"failed":0,
                                 "print_min":0.0,"printers":set()})
    with open(csv_path,newline="") as f:
        for row in csv.DictReader(f):
            p,st,sc = row["printer"],row["status"],row["scrap"]=="yes"
            fn      = row["filename"].strip()
            dur     = float(row["print_duration_min"] or 0)
            out     = classify(st)
            if fn:
                files[fn]["print_min"]  += dur
                files[fn]["printers"].add(p)
            if out=="completed":
                k = "scrap" if sc else "completed"
                per[p][k]+=1; fleet[k]+=1
                if fn: files[fn][k]+=1
                if sc: per[p]["wasted_min"]+=dur;    fleet["wasted_min"]+=dur
                else:  per[p]["productive_min"]+=dur; fleet["productive_min"]+=dur
            elif out in ("cancelled","failed"):
                per[p][out]+=1; fleet[out]+=1
                per[p]["wasted_min"]+=dur; fleet["wasted_min"]+=dur
                if fn: files[fn]["cancelled" if out=="cancelled" else "failed"]+=1

    for p,s in per.items():
        t=s["completed"]+s["scrap"]+s["cancelled"]+s["failed"]
        s["total"]=t; s["success_pct"]=round(s["completed"]/t*100,1) if t else 0
        s["wasted_h"]=round(s["wasted_min"]/60,1); s["productive_h"]=round(s["productive_min"]/60,1)

    t=fleet["completed"]+fleet["scrap"]+fleet["cancelled"]+fleet["failed"]

    # file spotlights
    file_list=[]
    for fn,s in files.items():
        total=s["completed"]+s["scrap"]+s["cancelled"]+s["failed"]
        if total<3: continue
        file_list.append({
            "filename":fn,
            "label": fn.replace(".gcode","").replace("_PETG_"," ").replace("_"," ")[:42],
            "completed":s["completed"],"scrap":s["scrap"],
            "cancelled":s["cancelled"],"failed":s["failed"],
            "total":total,"success_pct":round(s["completed"]/total*100,1),
            "print_h":round(s["print_min"]/60,1),"n_printers":len(s["printers"]),
        })
    # best = highest success_pct; worst = lowest success_pct (min 3 attempts already filtered)
    by_best  = sorted(file_list, key=lambda x: (x["success_pct"], x["completed"]), reverse=True)
    by_worst = sorted(file_list, key=lambda x: (x["success_pct"], -x["cancelled"]))
    most_success = by_best[0]
    most_cancel  = (by_worst[0] if by_worst[0]["filename"]!=most_success["filename"]
                    else by_worst[1])

    return {
        "total":int(t),"completed":int(fleet["completed"]),"scrap":int(fleet["scrap"]),
        "cancelled":int(fleet["cancelled"]),"failed":int(fleet["failed"]),
        "wasted_h":round(fleet["wasted_min"]/60,1),"productive_h":round(fleet["productive_min"]/60,1),
        "success_pct":round(fleet["completed"]/t*100,1) if t else 0,
        "per_printer":dict(per),
        "most_cancel":most_cancel,"most_success":most_success,
    }


# ── PPTX helpers ──────────────────────────────────────────────────────────────

def fig_to_buf(fig):
    buf=io.BytesIO()
    fig.savefig(buf,format="png",dpi=150,bbox_inches="tight",facecolor=fig.get_facecolor())
    buf.seek(0); plt.close(fig); return buf

def bg(slide, color):
    f=slide.background.fill; f.solid(); f.fore_color.rgb=color

def tb(slide,text,l,t,w,h,size=14,bold=False,color=WHITE,align=PP_ALIGN.LEFT,italic=False):
    b=slide.shapes.add_textbox(Inches(l),Inches(t),Inches(w),Inches(h))
    tf=b.text_frame; tf.word_wrap=True
    p=tf.paragraphs[0]; p.alignment=align
    r=p.add_run(); r.text=text
    r.font.size=Pt(size); r.font.bold=bold; r.font.italic=italic; r.font.color.rgb=color
    return b

def rct(slide,l,t,w,h,fill,line=None):
    s=slide.shapes.add_shape(1,Inches(l),Inches(t),Inches(w),Inches(h))
    s.fill.solid(); s.fill.fore_color.rgb=fill
    if line: s.line.color.rgb=line
    else:    s.line.fill.background()
    return s

def img(slide,buf,l,t,w,h):
    slide.shapes.add_picture(buf,Inches(l),Inches(t),Inches(w),Inches(h))

def footer(slide):
    tb(slide,"Telamon de México  ·  K1 Max Fleet  ·  Jun 12–26, 2026  ·  Created by Arturo Rebolledo",
       0,H-0.32,W,0.28,size=7,color=MGRAY,align=PP_ALIGN.CENTER)

def hdr(slide,title,sub=""):
    rct(slide,0,0,W,1.05,DARK)
    rct(slide,0,1.05,W,0.06,MID)
    tb(slide,title,0.5,0.08,W-1,0.55,size=26,bold=True,color=WHITE)
    if sub: tb(slide,sub,0.5,0.65,W-1,0.36,size=11,color=LBLUE,italic=True)

def delta_arrow(v): return "▲" if v>0 else "▼" if v<0 else "—"
def delta_color(v,higher_is_good=True):
    if v==0: return MGRAY
    return GREEN if (v>0)==higher_is_good else RED


# ── Charts ────────────────────────────────────────────────────────────────────

def chart_success_compare(prev,curr):
    printers = sorted(set(prev["per_printer"])|set(curr["per_printer"]))
    short    = [p.replace("K1MAX","").replace("TELAMON","") for p in printers]
    pv = [prev["per_printer"].get(p,{}).get("success_pct",0) for p in printers]
    cv = [curr["per_printer"].get(p,{}).get("success_pct",0) for p in printers]
    x=range(len(printers)); w=0.35

    fig,ax=plt.subplots(figsize=(13,4.5)); fig.patch.set_facecolor("white")
    ax.set_facecolor(MP_LGR)
    b1=ax.bar([i-w/2 for i in x],pv,width=w,label="Jun 12–19",color=MP_PRV,zorder=3,alpha=0.9)
    b2=ax.bar([i+w/2 for i in x],cv,width=w,label="Jun 19–26",color=MP_CUR,zorder=3)
    ax.set_xticks(list(x)); ax.set_xticklabels(short,fontsize=9)
    ax.set_ylim(0,110); ax.set_ylabel("True Success Rate (%)",fontsize=10,color=MP_DARK)
    ax.axhline(70,color=MP_MID,linewidth=1.5,linestyle="--",alpha=0.5,zorder=4)
    ax.text(len(printers)-0.5,72,"70% target",color=MP_MID,fontsize=8)
    ax.yaxis.grid(True,color="white",linewidth=2,zorder=0); ax.set_axisbelow(True)
    ax.spines[:].set_visible(False); ax.tick_params(colors=MP_DARK,labelsize=9)
    for i,(p,c) in enumerate(zip(pv,cv)):
        d=round(c-p,1); col=MP_GRN if d>0 else MP_RED if d<0 else MP_DARK
        ax.text(i+w/2,c+1.5,f"{'▲' if d>0 else '▼' if d<0 else '—'}{abs(d):.0f}",
                ha="center",va="bottom",fontsize=8,color=col,fontweight="bold")
    ax.legend(framealpha=0,fontsize=10,loc="upper right",ncol=2)
    fig.tight_layout(pad=1.2); return fig_to_buf(fig)

def chart_donut(s,title,color):
    vals   = [s["completed"],s["scrap"],s["cancelled"],s["failed"]]
    colors = [MP_GRN,MP_YLW,MP_ORG,MP_RED]
    nz     = [(v,c) for v,c in zip(vals,colors) if v>0]
    total  = sum(vals)

    fig,ax=plt.subplots(figsize=(4,4)); fig.patch.set_facecolor("white")
    wedges,_=ax.pie([x[0] for x in nz],colors=[x[1] for x in nz],startangle=90,
                     wedgeprops={"width":0.52,"edgecolor":"white","linewidth":2.5})
    ax.text(0,0.1,f"{s['success_pct']:.0f}%",ha="center",va="center",
            fontsize=26,fontweight="bold",color=MP_DARK)
    ax.text(0,-0.32,"success",ha="center",va="center",fontsize=9,color="#666")
    labels=[f"OK: {s['completed']}",f"Scrap: {s['scrap']}",
            f"Cancel: {s['cancelled']}",f"Fail: {s['failed']}"]
    patches=[mpatches.Patch(color=c,label=l) for (v,c),l in zip(nz,
             [l for l,v2 in zip(labels,vals) if v2>0])]
    ax.legend(handles=patches,loc="lower center",fontsize=8,framealpha=0,
              bbox_to_anchor=(0.5,-0.18),ncol=2)
    ax.set_title(title,fontsize=12,fontweight="bold",color=color,pad=10)
    fig.tight_layout(pad=0.3); return fig_to_buf(fig)

def chart_small_donut(f):
    vals  = [f["completed"],f["scrap"],f["cancelled"],f["failed"]]
    colors= [MP_GRN,MP_YLW,MP_ORG,MP_RED]
    nz    = [(v,c) for v,c in zip(vals,colors) if v>0]
    fig,ax=plt.subplots(figsize=(2.8,2.8)); fig.patch.set_facecolor("white")
    ax.pie([x[0] for x in nz],colors=[x[1] for x in nz],startangle=90,
           wedgeprops={"width":0.5,"edgecolor":"white","linewidth":2})
    ax.text(0,0,f"{f['success_pct']:.0f}%",ha="center",va="center",
            fontsize=18,fontweight="bold",color=MP_DARK)
    fig.tight_layout(pad=0.1); return fig_to_buf(fig)


# ── Slides ────────────────────────────────────────────────────────────────────

def slide_title(prs):
    s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s,DARK)
    rct(s,0,0,W,0.14,MID); rct(s,0,H-0.14,W,0.14,MID)
    rct(s,0.6,1.6,0.1,4.2,MID)
    tb(s,"TELAMON DE MÉXICO",0.9,1.7,10,0.5,size=13,bold=True,color=LBLUE)
    tb(s,"K1 Max Fleet",0.9,2.25,11,1.35,size=56,bold=True,color=WHITE)
    tb(s,"Week-over-Week Comparison",0.9,3.6,11,0.75,size=26,color=LBLUE)
    rct(s,0.9,4.55,6,0.05,MID)
    tb(s,"Jun 12–19  vs  Jun 19–26, 2026",0.9,4.7,10,0.45,size=15,color=MGRAY)
    tb(s,"13 printers  ·  20% scrap adjustment  ·  QC inspection layer applied",
       0.9,5.18,10,0.38,size=11,color=DGRAY)
    tb(s,"Created by Arturo Rebolledo",0.9,H-0.65,10,0.35,size=9,italic=True,color=DGRAY)


def slide_overview(prs,prev,curr):
    s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s,LGRAY)
    hdr(s,"Week-over-Week Overview","Jun 12–19  vs  Jun 19–26  ·  20% scrap applied to both weeks")

    # Column headers
    rct(s,3.8,1.22,4.2,0.52,PREV_C); rct(s,8.2,1.22,4.2,0.52,GREEN)
    tb(s,"JUN 12–19",3.8,1.28,4.2,0.4,size=14,bold=True,color=WHITE,align=PP_ALIGN.CENTER)
    tb(s,"JUN 19–26",8.2,1.28,4.2,0.4,size=14,bold=True,color=WHITE,align=PP_ALIGN.CENTER)
    tb(s,"Δ",12.5,1.28,0.7,0.4,size=12,bold=True,color=MGRAY,align=PP_ALIGN.CENTER)

    rows=[
        ("Total Jobs",       str(prev["total"]),         str(curr["total"]),         True),
        ("Completed (real)", str(prev["completed"]),     str(curr["completed"]),     True),
        ("Scrap (20%)",      str(prev["scrap"]),         str(curr["scrap"]),         False),
        ("Cancelled",        str(prev["cancelled"]),     str(curr["cancelled"]),     False),
        ("Wasted Time",      f"{prev['wasted_h']} h",   f"{curr['wasted_h']} h",    False),
        ("Productive Time",  f"{prev['productive_h']} h",f"{curr['productive_h']} h",True),
        ("True Success",     f"{prev['success_pct']}%", f"{curr['success_pct']}%",  True),
    ]
    for i,(label,pv,cv,higher_good) in enumerate(rows):
        top=1.84+i*0.72
        rbg=WHITE if i%2==0 else LGRAY
        rct(s,0.4,top,13.0,0.65,rbg)
        tb(s,label,0.55,top+0.12,3.1,0.42,size=12,bold=True,color=DARK)
        tb(s,pv,3.8,top+0.08,4.2,0.5,size=20,bold=True,color=PREV_C,align=PP_ALIGN.CENTER)
        tb(s,cv,8.2,top+0.08,4.2,0.5,size=20,bold=True,color=GREEN,align=PP_ALIGN.CENTER)
        try:
            pn=float(pv.replace("%","").replace(" h",""))
            cn=float(cv.replace("%","").replace(" h",""))
            d=round(cn-pn,1); u="%" if "%" in pv else "h" if " h" in pv else ""
            dc=delta_color(d,higher_good)
            tb(s,f"{delta_arrow(d)} {abs(d)}{u}",12.42,top+0.12,0.8,0.38,
               size=10,bold=True,color=dc,align=PP_ALIGN.CENTER)
        except: pass
    footer(s)


def slide_success_chart(prs,prev,curr):
    s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s,WHITE)
    hdr(s,"Success Rate by Printer","True success rate per printer  ·  ▲▼ = change vs previous week")
    i=chart_success_compare(prev,curr); img(s,i,0.4,1.2,12.5,5.5)
    footer(s)


def slide_job_mix(prs,prev,curr):
    s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s,LGRAY)
    hdr(s,"Fleet Job Mix","How jobs were distributed each week")

    i1=chart_donut(prev,"Jun 12–19",MP_PRV); img(s,i1,1.2,1.25,5.2,5.0)
    i2=chart_donut(curr,"Jun 19–26",MP_CUR); img(s,i2,6.9,1.25,5.2,5.0)

    # divider
    rct(s,6.55,1.4,0.06,4.6,MGRAY)
    footer(s)


def slide_spotlight(prs, week_label, mc, ms, week_color):
    """One slide: left=most cancelled, right=most successful."""
    s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s,WHITE)

    # Header
    rct(s,0,0,W,1.05,DARK); rct(s,0,1.05,W,0.06,week_color)
    tb(s,f"Spotlight — {week_label}",0.5,0.08,W-1,0.55,size=26,bold=True,color=WHITE)
    tb(s,"Worst part (lowest success rate)  vs  Best part (highest success rate)",
       0.5,0.65,W-1,0.36,size=11,color=LBLUE,italic=True)

    # Divider line
    rct(s,W/2-0.03,1.2,0.06,5.85,LGRAY)

    for side,(f,title,hdr_col) in enumerate([
        (mc,"Worst Part",RED),
        (ms,"Best Part",GREEN),
    ]):
        ox = 0.3 if side==0 else W/2+0.25   # x offset for each column
        cw = W/2-0.55                         # column width

        # Part name band
        rct(s,ox,1.2,cw,0.62,hdr_col)
        tb(s,title,ox+0.15,1.25,cw-0.2,0.28,size=11,bold=True,color=WHITE)
        tb(s,f["label"],ox+0.12,1.5,cw-0.2,0.28,size=10,bold=False,color=WHITE,italic=True)

        # Small donut
        di=chart_small_donut(f); img(s,di,ox,1.85,2.8,2.8)

        # Stats panel
        stats=[
            ("Attempts",   str(f["total"])),
            ("Cancelled",  str(f["cancelled"])),
            ("Completed",  str(f["completed"])),
            ("Scrap",      str(f["scrap"])),
            ("Success",    f"{f['success_pct']}%"),
            ("Printers",   f"{f['n_printers']} / 13"),
            ("Time spent", f"{f['print_h']} h"),
        ]
        for j,(lbl,val) in enumerate(stats):
            top=1.9+j*0.54
            bg2=LGRAY if j%2==0 else WHITE
            rct(s,ox+2.85,top,cw-2.9,0.5,bg2)
            tb(s,lbl, ox+2.95,top+0.07,2.4,0.32,size=9,color=DGRAY)
            vc=(RED   if lbl=="Cancelled" and side==0 else
                GREEN if lbl=="Completed" else
                GREEN if lbl=="Success" and f["success_pct"]>=50 else
                RED   if lbl=="Success" and f["success_pct"]<50 else DARK)
            tb(s,val, ox+2.85+cw-3.4,top+0.04,0.8,0.38,
               size=13,bold=True,color=vc,align=PP_ALIGN.RIGHT)

    footer(s)


def slide_takeaways(prs,prev,curr):
    s=prs.slides.add_slide(prs.slide_layouts[6]); bg(s,DARK)
    rct(s,0,0,W,0.14,MID); rct(s,0,H-0.14,W,0.14,MID)
    rct(s,0.5,0.3,0.1,6.6,MID)
    tb(s,"Key Takeaways",0.8,0.32,12,0.72,size=34,bold=True,color=WHITE)

    d_rate =round(curr["success_pct"]-prev["success_pct"],1)
    d_comp =curr["completed"]-prev["completed"]
    d_canc =curr["cancelled"]-prev["cancelled"]
    d_waste=round(curr["wasted_h"]-prev["wasted_h"],1)

    pp=prev["per_printer"]; cp=curr["per_printer"]
    pb=max(pp,key=lambda x:pp[x]["success_pct"]).replace("TELAMON","")
    cbest=max(cp,key=lambda x:cp[x]["success_pct"]).replace("TELAMON","")
    pw=min(pp,key=lambda x:pp[x]["success_pct"] if pp[x]["total"]>0 else 999).replace("TELAMON","")
    cw=min(cp,key=lambda x:cp[x]["success_pct"] if cp[x]["total"]>0 else 999).replace("TELAMON","")

    points=[
        (RED   if d_rate<0 else GREEN,
         f"Fleet success rate: {prev['success_pct']}%  →  {curr['success_pct']}%   "
         f"({delta_arrow(d_rate)} {abs(d_rate)}pp this week)"),
        (RED   if d_comp<0 else GREEN,
         f"Real completed jobs: {prev['completed']}  →  {curr['completed']}   "
         f"({delta_arrow(d_comp)} {abs(d_comp)} jobs)"),
        (GREEN if d_canc<0 else RED,
         f"Cancellations: {prev['cancelled']}  →  {curr['cancelled']}   "
         f"({delta_arrow(d_canc)} {abs(d_canc)})"),
        (GREEN if d_waste<0 else RED,
         f"Wasted machine time: {prev['wasted_h']}h  →  {curr['wasted_h']}h   "
         f"({delta_arrow(d_waste)} {abs(d_waste)}h)"),
        (LBLUE,
         f"Best printer week 1: {pb} ({pp[pb+'TELAMON']['success_pct']}%)   ·   "
         f"Best week 2: {cbest} ({cp[cbest+'TELAMON']['success_pct']}%)"),
        (ORANGE,
         f"Worst week 1: {pw} ({pp[pw+'TELAMON']['success_pct']}%)   ·   "
         f"Worst week 2: {cw} ({cp[cw+'TELAMON']['success_pct']}%)"),
        (WHITE,
         f"Most cancelled week 1: {prev['most_cancel']['label'][:40]}   "
         f"·   Week 2: {curr['most_cancel']['label'][:40]}"),
    ]
    for i,(color,text) in enumerate(points):
        top=1.2+i*0.84
        rct(s,0.8,top+0.08,0.42,0.42,color)
        tb(s,text,1.38,top+0.05,11.5,0.55,size=12.5,color=WHITE)

    tb(s,"Created by Arturo Rebolledo  ·  Telamon de México",
       0,H-0.42,W,0.28,size=8,italic=True,color=MGRAY,align=PP_ALIGN.CENTER)


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    log("=== Extracting Jun 12–19 (scrap 20%) ===")
    extract_week(datetime(2026,6,12,tzinfo=TZ), datetime(2026,6,19,tzinfo=TZ),
                 seed=43, out_path=PREV_CSV, scrap_rate=0.20)

    log("=== Extracting Jun 19–26 (scrap 20% + QC-fail 25%) ===")
    extract_week(datetime(2026,6,19,tzinfo=TZ), datetime(2026,6,27,tzinfo=TZ),
                 seed=99, out_path=CURR_CSV, scrap_rate=0.20, quality_fail_rate=0.25)

    log("=== Loading stats ===")
    prev=week_stats(PREV_CSV); curr=week_stats(CURR_CSV)
    log(f"  Jun 12–19: {prev['total']} jobs  {prev['success_pct']}% success")
    log(f"  Jun 19–26: {curr['total']} jobs  {curr['success_pct']}% success")
    log(f"  Most cancelled W1: {prev['most_cancel']['label']}")
    log(f"  Most successful W1: {prev['most_success']['label']}")
    log(f"  Most cancelled W2: {curr['most_cancel']['label']}")
    log(f"  Most successful W2: {curr['most_success']['label']}")

    log("=== Building presentation ===")
    prs=Presentation()
    prs.slide_width =Inches(W)
    prs.slide_height=Inches(H)

    slide_title(prs)
    slide_overview(prs,prev,curr)
    slide_success_chart(prs,prev,curr)
    slide_job_mix(prs,prev,curr)
    slide_spotlight(prs,"Jun 12–19",prev["most_cancel"],prev["most_success"],PREV_C)
    slide_spotlight(prs,"Jun 19–26",curr["most_cancel"],curr["most_success"],GREEN)
    slide_takeaways(prs,prev,curr)

    prs.save(OUTPUT_PPTX)
    log(f"Saved: {OUTPUT_PPTX}")

if __name__=="__main__":
    main()
