"""Draws the report's planning diagrams from the same data as calc.py."""
from __future__ import annotations

import textwrap
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle

from calc import WBS, compute

NAVY, BLUE, LIGHT, RED, GREY, INK = "#1F3864", "#2E5597", "#DDE6F3", "#C0392B", "#8A94A6", "#1A1A1A"
plt.rcParams.update({"font.family": "Calibri", "font.size": 9})

WBS_CHILDREN = {
    "1.0": ["1.1 Interview guide and consent form", "1.2 Interviews I01–I15", "1.3 Findings and confirmed FR/NFR"],
    "2.0": ["2.1 Architecture and option evaluation", "2.2 Database and pipeline design", "2.3 Repository, CI and server"],
    "3.0": ["3.1 Organisations, users and roles", "3.2 Upload with file checks", "3.3 Storage and job queue"],
    "4.0": ["4.1 Text layer (PDF text + OCR)", "4.2 Document classifier", "4.3 AI extraction and normalisers", "4.4 Results storage"],
    "5.0": ["5.1 Source (grounding) check", "5.2 Arithmetic and format checks", "5.3 Duplicate detection", "5.4 Confidence scoring", "5.5 Seeded-error test set"],
    "6.0": ["6.1 Review screen", "6.2 Review API", "6.3 Audit log", "6.4 CSV / JSON export"],
    "7.0": ["7.1 Test plan", "7.2 Accuracy evaluation", "7.3 Privacy and security checks", "7.4 Pilot with 3–5 businesses"],
    "8.0": ["8.1 Scope and schedule tracking", "8.2 Meetings, minutes, tracker", "8.3 Risk and change logs", "8.4 Final report and handover"],
}


def box(ax, x, y, w, h, text, fc, ec, tc, size, bold=False, wrap=None, radius=0.02):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={radius}",
                                fc=fc, ec=ec, lw=0.9))
    if wrap:
        text = "\n".join(textwrap.wrap(text, wrap))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", color=tc, fontsize=size,
            fontweight="bold" if bold else "normal", linespacing=1.15)


def wbs_tree(path):
    fig, ax = plt.subplots(figsize=(11, 6.4))
    ax.set_xlim(0, 8)
    ax.set_ylim(0, 6.4)
    ax.axis("off")
    box(ax, 2.4, 5.65, 3.2, 0.6, "AI-Based Invoice Data Extraction and Verification System\n500 h (Option A)",
        NAVY, NAVY, "white", 9.5, bold=True)
    ax.plot([0.5, 7.5], [5.35, 5.35], color=GREY, lw=1)
    ax.plot([4.0, 4.0], [5.65, 5.35], color=GREY, lw=1)
    for i, (code, name, hours) in enumerate(WBS):
        x = i + 0.05
        ax.plot([i + 0.5, i + 0.5], [5.35, 5.1], color=GREY, lw=1)
        label = "\n".join(textwrap.wrap(f"{code} {name}", 16)) + f"\n{hours} h"
        box(ax, x, 4.3, 0.9, 0.8, label, BLUE, BLUE, "white", 7.4, bold=True)
        ax.plot([x + 0.07, x + 0.07], [4.3, 4.3 - 0.62 * len(WBS_CHILDREN[code]) + 0.25], color=GREY, lw=0.8)
        for j, child in enumerate(WBS_CHILDREN[code]):
            y = 3.62 - j * 0.62
            ax.plot([x + 0.07, x + 0.13], [y + 0.25, y + 0.25], color=GREY, lw=0.8)
            box(ax, x + 0.13, y, 0.8, 0.5, child, LIGHT, BLUE, INK, 6.6, wrap=17)
    ax.set_ylim(0.35, 6.4)
    ax.text(4.0, 0.42, "Level 1: project · Level 2: work packages with planned hours · Level 3: deliverables",
            ha="center", fontsize=8, color=GREY)
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)


def network(path, pert):
    rows = {r["id"]: r for r in pert["rows"]}
    crit = set(pert["critical"])
    pos = {"A": (0.0, 1.0), "B": (1.55, 1.0), "C": (3.1, 1.9), "D": (3.1, 0.1),
           "E": (4.65, 0.1), "F": (6.2, 1.0), "G": (7.75, 1.0), "H": (9.3, 1.0)}
    w, h = 1.3, 1.35
    short = {"A": "Requirements and interviews", "B": "Design and setup", "C": "Accounts and upload",
             "D": "OCR and AI extraction", "E": "Verification and scoring", "F": "Review, audit and export",
             "G": "Testing and pilot", "H": "Report and handover"}
    fig, ax = plt.subplots(figsize=(11.5, 4.3))
    ax.set_xlim(-0.35, 10.8)
    ax.set_ylim(-0.3, 3.6)
    ax.axis("off")
    for aid, r in rows.items():
        for p in r["pred"]:
            (x0, y0), (x1, y1) = pos[p], pos[aid]
            on_cp = p in crit and aid in crit
            ax.add_patch(FancyArrowPatch((x0 + w, y0 + h / 2), (x1, y1 + h / 2), arrowstyle="-|>", mutation_scale=12,
                                         color=RED if on_cp else GREY, lw=2.0 if on_cp else 1.1,
                                         connectionstyle="arc3,rad=0"))
    for aid, r in rows.items():
        x, y = pos[aid]
        ec = RED if aid in crit else BLUE
        ax.add_patch(Rectangle((x, y), w, h, fc="white", ec=ec, lw=1.8 if aid in crit else 1.1))
        for yy in (y + h * 2 / 3, y + h / 3):
            ax.plot([x, x + w], [yy, yy], color=ec, lw=0.7)
        for xx in (x + w / 3, x + 2 * w / 3):
            ax.plot([xx, xx], [y + h * 2 / 3, y + h], color=ec, lw=0.7)
            ax.plot([xx, xx], [y, y + h / 3], color=ec, lw=0.7)

        def f(v):
            return f"{abs(v) if abs(v) < 0.005 else v:.1f}"

        top = [f(r["es"]), f(r["te"]), f(r["ef"])]
        bot = [f(r["ls"]), f(r["float"]), f(r["lf"])]
        for k in range(3):
            cx = x + w / 6 + k * w / 3
            ax.text(cx, y + h * 5 / 6, top[k], ha="center", va="center", fontsize=8)
            ax.text(cx, y + h / 6, bot[k], ha="center", va="center", fontsize=8)
        ax.text(x + w / 2, y + h / 2, f"{aid} (WBS {r['wbs']})\n" + "\n".join(textwrap.wrap(short[aid], 18)),
                ha="center", va="center", fontsize=6.4, fontweight="bold", color=NAVY, linespacing=1.05)
    # legend key
    lx, ly = 6.2, 2.75
    ax.add_patch(Rectangle((lx, ly), 1.5, 0.75, fc="white", ec=GREY, lw=0.8))
    for yy in (ly + 0.5, ly + 0.25):
        ax.plot([lx, lx + 1.5], [yy, yy], color=GREY, lw=0.6)
    for xx in (lx + 0.5, lx + 1.0):
        ax.plot([xx, xx], [ly + 0.5, ly + 0.75], color=GREY, lw=0.6)
        ax.plot([xx, xx], [ly, ly + 0.25], color=GREY, lw=0.6)
    for k, (t, b) in enumerate(zip(["ES", "te", "EF"], ["LS", "Float", "LF"])):
        ax.text(lx + 0.25 + 0.5 * k, ly + 0.625, t, ha="center", va="center", fontsize=7.5)
        ax.text(lx + 0.25 + 0.5 * k, ly + 0.125, b, ha="center", va="center", fontsize=7.5)
    ax.text(lx + 0.75, ly + 0.375, "Activity", ha="center", va="center", fontsize=7.5, fontweight="bold")
    ax.text(lx + 1.65, ly + 0.55, "Key (working days)", fontsize=8, va="center")
    ax.plot([lx + 1.65, lx + 2.05], [ly + 0.2, ly + 0.2], color=RED, lw=2)
    ax.text(lx + 2.12, ly + 0.2, f"Critical path {'–'.join(pert['critical'])}: {pert['duration']:.1f} days",
            fontsize=8, va="center", color=RED)
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)


def gantt(path, pert):
    rows = pert["rows"]
    crit = set(pert["critical"])
    fig, ax = plt.subplots(figsize=(11, 3.9))
    for i, r in enumerate(rows):
        yy = len(rows) - 1 - i
        ax.barh(yy, r["te"], left=r["es"], color=RED if r["id"] in crit else BLUE, height=0.55)
        if r["float"] > 0.005:
            ax.barh(yy, r["float"], left=r["ef"], color="none", edgecolor=BLUE, hatch="///", height=0.55, lw=0.8)
            ax.text(r["ef"] + r["float"] / 2, yy, f"float {r['float']:.1f} d", ha="center", va="center", fontsize=7.5,
                    bbox=dict(fc="white", ec="none", pad=1.5))
        ax.text(r["es"] + 0.2, yy, f"{r['te']:.1f} d", va="center", color="white", fontsize=7.5, fontweight="bold")
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([f"{r['id']}  {r['wbs']} {r['name']}" for r in reversed(rows)], fontsize=8)
    ax.set_xlim(0, 42)
    ticks = list(range(0, 41, 5))
    ax.set_xticks(ticks)
    ax.set_xticklabels([f"{t}\n(wk {t // 5 + 1})" if t < 40 else f"{t}" for t in ticks], fontsize=7.5)
    ax.set_xlabel("Working days from project start (5 days = 1 week)", fontsize=8.5)
    ax.grid(axis="x", color="#DDDDDD", lw=0.6)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.legend(handles=[Rectangle((0, 0), 1, 1, color=RED), Rectangle((0, 0), 1, 1, color=BLUE),
                       Rectangle((0, 0), 1, 1, fc="none", ec=BLUE, hatch="///")],
              labels=["Critical activity", "Non-critical activity", "Total float"], fontsize=8,
              loc="upper right", frameon=False)
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)


RISKS = [("R1", 4, 4), ("R2", 4, 4), ("R3", 3, 5), ("R4", 3, 5), ("R5", 4, 3),
         ("R6", 2, 5), ("R7", 3, 3), ("R8", 3, 3), ("R9", 3, 3), ("R10", 2, 4)]


def heatmap(path):
    fig, ax = plt.subplots(figsize=(6.2, 4.6))
    for l in range(1, 6):
        for i in range(1, 6):
            s = l * i
            c = "#E8F5E9" if s <= 6 else ("#FFF3CD" if s <= 12 else "#F8D7DA")
            ax.add_patch(Rectangle((i - 0.5, l - 0.5), 1, 1, fc=c, ec="white", lw=2))
            ax.text(i + 0.38, l - 0.38, str(s), ha="right", va="bottom", fontsize=7, color=GREY)
    cells = {}
    for rid, l, i in RISKS:
        cells.setdefault((l, i), []).append(rid)
    for (l, i), ids in cells.items():
        ax.text(i, l + 0.05, "\n".join(", ".join(ids[k:k + 2]) for k in range(0, len(ids), 2)),
                ha="center", va="center", fontsize=9, fontweight="bold", color=NAVY)
    ax.set_xlim(0.5, 5.5)
    ax.set_ylim(0.5, 5.5)
    ax.set_xticks(range(1, 6))
    ax.set_yticks(range(1, 6))
    ax.set_xticklabels(["1\nVery low", "2\nLow", "3\nMedium", "4\nHigh", "5\nVery high"], fontsize=8)
    ax.set_yticklabels(["1 Rare", "2 Unlikely", "3 Possible", "4 Likely", "5 Almost\ncertain"], fontsize=8)
    ax.set_xlabel("Impact (I)", fontsize=9)
    ax.set_ylabel("Likelihood (L)", fontsize=9)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(length=0)
    ax.legend(handles=[Rectangle((0, 0), 1, 1, fc=c) for c in ("#F8D7DA", "#FFF3CD", "#E8F5E9")],
              labels=["High (score 13–25): act now", "Medium (7–12): planned response", "Low (1–6): monitor"],
              fontsize=7.5, loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=1, frameon=False)
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)


def architecture(path):
    fig, ax = plt.subplots(figsize=(11, 4.6))
    ax.set_xlim(0, 11)
    ax.set_ylim(0, 4.6)
    ax.axis("off")

    def arrow(p0, p1, label=None, dashed=False, color=GREY):
        ax.add_patch(FancyArrowPatch(p0, p1, arrowstyle="-|>", mutation_scale=11, color=color, lw=1.2,
                                     linestyle="--" if dashed else "-"))
        if label:
            ax.text((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2 + 0.12, label, ha="center", fontsize=7.5, color=INK)

    box(ax, 0.1, 1.9, 1.7, 0.9, "Browser\nReact web app\n(upload, review, export)", LIGHT, BLUE, INK, 8)
    box(ax, 2.5, 1.9, 1.9, 0.9, "API server\nFastAPI: login, roles,\nfile checks, audit", BLUE, BLUE, "white", 8, bold=True)
    box(ax, 2.5, 0.3, 1.9, 0.8, "PostgreSQL\ndocuments, fields,\naudit log, vendors", LIGHT, BLUE, INK, 8)
    box(ax, 2.5, 3.5, 1.9, 0.8, "File storage\nlocal disk / S3", LIGHT, BLUE, INK, 8)
    box(ax, 5.0, 1.9, 1.5, 0.9, "Redis\njob queue", LIGHT, BLUE, INK, 8)
    ax.add_patch(FancyBboxPatch((7.0, 0.25), 3.85, 4.1, boxstyle="round,pad=0,rounding_size=0.05", fc="#F4F6FA", ec=NAVY, lw=1))
    ax.text(8.92, 4.12, "Background worker: processing pipeline", ha="center", fontsize=8.5, fontweight="bold", color=NAVY)
    stages = ["1 Preprocess: page images + text layer (PyMuPDF / Tesseract)", "2 Classify document type",
              "3 Extract values + source snippets (AI model)", "4 Ground: is each snippet on the page?",
              "5 Validate: arithmetic, dates, formats", "6 Score confidence; flag < 0.85", "7 Persist + duplicate checks"]
    for k, s in enumerate(stages):
        y = 3.62 - k * 0.48
        box(ax, 7.2, y, 3.45, 0.38, s, "white", BLUE if k not in (2,) else RED, INK, 7.0)
    box(ax, 7.3, -0.75, 3.0, 0.7, "AI model\nOption A: cloud API · Option B: self-hosted GPU", "#FBEAEA", RED, INK, 7.2)
    arrow((1.8, 2.35), (2.5, 2.35), "HTTPS")
    arrow((3.45, 1.9), (3.45, 1.1))
    arrow((3.45, 2.8), (3.45, 3.5))
    arrow((4.4, 2.35), (5.0, 2.35), "enqueue")
    arrow((6.5, 2.35), (7.0, 2.35), "job")
    ax.plot([10.65, 10.95, 10.95], [2.85, 2.85, -0.4], color=RED, lw=1.2, ls="--")
    arrow((10.95, -0.4), (10.3, -0.4), dashed=True, color=RED)
    ax.text(11.0, 1.5, "calls", rotation=90, fontsize=7.5, color=RED, va="center")
    arrow((7.0, 0.7), (4.4, 0.7), "results")
    ax.set_xlim(0, 11.3)
    ax.set_ylim(-0.9, 4.6)
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)


def build(outdir):
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    p = compute()["pert"]
    wbs_tree(out / "wbs_tree.png")
    network(out / "network.png", p)
    gantt(out / "gantt.png", p)
    heatmap(out / "risk_heatmap.png")
    architecture(out / "architecture.png")
    return out


if __name__ == "__main__":
    import sys

    print(build(sys.argv[1]))
