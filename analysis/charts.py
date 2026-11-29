"""Draw the survey charts from results/survey_aggregate.csv.

Writes three PNG files to results/figures/:
  leak_types.png           % of files with each leak type (PDF and Office side by side)
  leak_rate_by_format.png  % of files with at least one leak, per format
  tool_leaks.png           leak rates for PDFs made by each Creator tool (from tool_leaks.csv)

Only the aggregate CSVs are read, so this runs without the corpus.

Usage:
    python analysis/charts.py
"""

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # write files only, no window
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "results" / "survey_aggregate.csv"
TOOL_DATA = ROOT / "results" / "tool_leaks.csv"
FIGURES = ROOT / "results" / "figures"
TOP_TOOLS = 10

# Colors (one series per chart, so one bar color)
BAR = "#2a78d6"
TEXT = "#0b0b0b"
TEXT_SECONDARY = "#52514e"
GRID = "#e4e3df"
BACKGROUND = "#fcfcfb"

# Readable names for the measures in the CSV
LABELS = {
    "leak:pdf_revisions": "Earlier versions kept (>1 save)",
    "leak:pdf_images_with_metadata": "Images with EXIF/XMP",
    "leak:pdf_form_fields": "Form fields",
    "leak:pdf_optional_content": "Hidden layers",
    "leak:pdf_signatures": "Digital signatures",
    "leak:pdf_annotations": "Annotations",
    "leak:pdf_javascript": "JavaScript",
    "leak:pdf_attachments": "Attached files",
    "leak:word_rsids": "Word revision IDs (rsids)",
    "leak:word_comments": "Word comments",
    "leak:word_resolved_comments": "Word resolved comments",
    "leak:external_relationships": "External links / paths",
    "leak:printer_settings": "Printer settings",
    "leak:embedded_objects": "Embedded files",
    "leak:excel_defined_names": "Excel defined names",
    "leak:excel_hidden_sheets": "Excel hidden sheets",
    "leak:excel_very_hidden_sheets": "Excel very hidden sheets",
    "leak:excel_hidden_rows": "Excel hidden rows",
    "leak:excel_hidden_columns": "Excel hidden columns",
    "leak:excel_external_links": "Excel links to other workbooks",
    "leak:excel_pivot_caches": "Excel pivot caches",
    "leak:pptx_slides_with_notes": "Speaker notes",
    "leak:pptx_hidden_slides": "Hidden slides",
    "field:author": "Author name",
    "field:last_modified_by": "Last modified by",
    "field:company": "Company",
    "any_pattern": "Sensitive string (user path, email, ...)",
}


def read_rows():
    with open(DATA, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def shares(rows, file_format, prefix, tld="all"):
    """{measure: share} for one group, for measures starting with prefix."""
    return {
        r["measure"]: float(r["share"])
        for r in rows
        if r["format"] == file_format and r["tld"] == tld and r["measure"].startswith(prefix)
    }


def file_count(rows, file_format):
    for r in rows:
        if r["format"] == file_format and r["tld"] == "all" and r["measure"] == "files":
            return int(r["files"])


def style(ax):
    """Light grid, no box, gray axis text."""
    ax.set_facecolor(BACKGROUND)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=TEXT_SECONDARY, length=0)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def bar_panel(ax, values, title, sort=True):
    """Horizontal bars, % written at the end of each bar.
    sort=True puts the biggest bar on top; sort=False keeps the order of values
    (first item on top)."""
    if sort:
        items = sorted(values.items(), key=lambda kv: kv[1])
    else:
        items = list(values.items())[::-1]  # barh draws the first item at the bottom
    names = [name for name, _ in items]
    numbers = [value * 100 for _, value in items]
    ax.barh(names, numbers, height=0.6, color=BAR)
    for y, value in enumerate(numbers):
        ax.text(value + 1, y, f"{value:.1f}%", va="center", fontsize=8, color=TEXT_SECONDARY)
    ax.set_xlim(0, 110)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xticklabels(["0%", "25%", "50%", "75%", "100%"])
    ax.set_title(title, loc="left", fontsize=11, color=TEXT)
    style(ax)


def save(fig, name):
    FIGURES.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURES / name, dpi=150, bbox_inches="tight", facecolor=BACKGROUND)
    plt.close(fig)
    print(f"Wrote {FIGURES / name}")


def leak_types(rows):
    fig, axes = plt.subplots(1, 2, figsize=(13, 7), facecolor=BACKGROUND)
    for ax, file_format, title in ((axes[0], "pdf", "PDF"), (axes[1], "office", "Office (DOCX, XLSX, PPTX)")):
        values = {}
        for prefix in ("leak:", "field:", "any_pattern"):
            values.update(shares(rows, file_format, prefix))
        values = {LABELS.get(m, m): v for m, v in values.items()}
        bar_panel(ax, values, f"{title}, n = {file_count(rows, file_format):,}")
    fig.suptitle("Share of files with each leak type", x=0.01, ha="left", fontsize=14, color=TEXT)
    fig.tight_layout()
    save(fig, "leak_types.png")


def leak_rate_by_format(rows):
    formats = ["pdf", "docx", "xlsx", "pptx"]
    rates = [shares(rows, f, "any_leak")["any_leak"] * 100 for f in formats]
    names = [f"{f.upper()}\nn = {file_count(rows, f):,}" for f in formats]

    fig, ax = plt.subplots(figsize=(7, 4.5), facecolor=BACKGROUND)
    ax.bar(names, rates, width=0.55, color=BAR)
    for x, value in enumerate(rates):
        ax.text(x, value + 2, f"{value:.0f}%", ha="center", fontsize=10, color=TEXT)
    ax.set_ylim(0, 110)
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.set_yticklabels(["0%", "25%", "50%", "75%", "100%"])
    style(ax)
    ax.grid(axis="x", visible=False)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_title("Files with at least one leak, by format", loc="left", fontsize=13, color=TEXT)
    fig.text(0.01, -0.04, "Every DOCX counts because Word stores revision IDs (rsids) in all of them. "
             "Author / company fields are not counted here.", fontsize=8, color=TEXT_SECONDARY)
    save(fig, "leak_rate_by_format.png")


def tool_leaks():
    """One panel per leak, one bar per PDF Creator tool (same order in every panel)."""
    with open(TOOL_DATA, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["source"] == "pdf"]
    totals = {r["tool"]: int(r["total"]) for r in rows}
    top = sorted(totals, key=lambda t: -totals[t])[:TOP_TOOLS]  # most files first
    measures = ["field:author", "field:company", "leak:pdf_images_with_metadata", "leak:pdf_revisions"]

    fig, axes = plt.subplots(1, len(measures), figsize=(17, 5.5), sharey=True, facecolor=BACKGROUND)
    for ax, measure in zip(axes, measures):
        share = {r["tool"]: float(r["share"]) for r in rows if r["measure"] == measure}
        values = {}
        for tool in top:
            name = "(no Creator field)" if tool == "(empty)" else tool[:30]
            values[f"{name} (n = {totals[tool]})"] = share.get(tool, 0)
        bar_panel(ax, values, LABELS[measure], sort=False)
    fig.suptitle("PDF leaks depend on the program that made the file (share of that program's PDFs)",
                 x=0.01, ha="left", fontsize=14, color=TEXT)
    fig.tight_layout()
    save(fig, "tool_leaks.png")


def main():
    rows = read_rows()
    leak_types(rows)
    leak_rate_by_format(rows)
    tool_leaks()


if __name__ == "__main__":
    main()
