"""Shared look for the talk figures (MLxOR Best Paper talk, 13 December 2026).

The paper's figures are sized for half a column of print.  The talk versions are
redrawn, not rescaled: 16:9 canvas, large type, thick lines, and one palette across
every slide.  The palette is the paper's (Okabe-Ito), so a figure looks like the
same object on the page and on the screen:

    SPO+ blue, least squares orange, random forest reddish purple -- colour
    encodes the METHOD; solid = reported (look-ahead), dashed = true-model; the
    shaded band between SPO+'s two curves is the gap the premium opens.

Every axes sits at the same fixed position on the same canvas (no tight_layout,
no bbox_inches="tight"), so two figures drawn with the same limits and ticks
overlay pixel for pixel: the Fig. 1 "before" and "after" slides differ only in
what is added.

Each figure is written as a PDF (for the slides) and a PNG (for previewing).
SOURCE_DATE_EPOCH is fixed and the PDF carries no creation date, so an unchanged
figure rebuilds byte-identically, as the paper's figures do.  Text uses DejaVu
Sans, which ships with matplotlib, so no system font is needed.
"""

import os

os.environ.setdefault("SOURCE_DATE_EPOCH", "1000000000")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("LAP_ROOT", os.path.join(HERE, ".."))
OUTDIR = os.environ.get("LAP_OUT", os.path.join(ROOT, "outputs"))
TALKDIR = os.path.join(OUTDIR, "talk")

FIGSIZE = (10.0, 5.625)               # inches, 16:9
AX_RECT = (0.105, 0.155, 0.865, 0.815)  # left, bottom, width, height -- fixed
PNG_DPI = 200

COLOR = {"SPOplus": "#0072B2", "LS": "#E69F00", "RF": "#CC79A7"}
NAME = {"SPOplus": "SPO+", "LS": "Least Squares", "RF": "Random Forest"}
INK, MUTED, GRID = "#1a1a1a", "#6b6b6b", "#e3e3e3"
LW = 4.0                              # data lines
DASH = (0, (3.0, 1.6))                # true-model curves; in units of LW


def style():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans"],
        "mathtext.fontset": "dejavusans",
        "font.size": 20, "axes.labelsize": 22,
        "xtick.labelsize": 20, "ytick.labelsize": 20, "legend.fontsize": 19,
        "axes.linewidth": 1.4, "xtick.major.width": 1.4, "ytick.major.width": 1.4,
        "xtick.major.size": 6, "ytick.major.size": 6,
        "lines.linewidth": LW, "lines.solid_capstyle": "round",
        "lines.dash_capstyle": "butt",
        "pdf.fonttype": 42,           # TrueType, so the text stays editable in slides
    })
    return plt


def new_axes(plt):
    fig = plt.figure(figsize=FIGSIZE)
    ax = fig.add_axes(AX_RECT)
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color(MUTED)
    ax.grid(axis="y", color=GRID, linewidth=1.0, zorder=0)
    ax.set_axisbelow(True)
    ax.tick_params(colors=MUTED)
    return fig, ax


def finish_ticks(ax):
    for lbl in ax.get_xticklabels() + ax.get_yticklabels():
        lbl.set_color(INK)


def save(fig, stem):
    """Write outputs/talk/<stem>.pdf and .png; return both paths."""
    import matplotlib.pyplot as plt
    os.makedirs(TALKDIR, exist_ok=True)
    pdf = os.path.join(TALKDIR, stem + ".pdf")
    png = os.path.join(TALKDIR, stem + ".png")
    fig.savefig(pdf, metadata={"CreationDate": None})
    fig.savefig(png, dpi=PNG_DPI, metadata={"Software": None})
    plt.close(fig)
    print(f"wrote {os.path.normpath(pdf)} (+ .png)")
    return pdf, png


def read_tabular_rows(path):
    """Data rows of a generated tabular, as lists of stripped cells."""
    if not os.path.exists(path):
        raise SystemExit(f"{path} is missing; build it first (make tables)")
    rows, body = [], False
    for line in open(path):
        line = line.strip()
        if line == "\\midrule":
            body = True
            continue
        if line == "\\bottomrule":
            break
        if body and "&" in line:
            rows.append([c.strip() for c in line.rstrip("\\").rstrip().rstrip("\\").split("&")])
    return rows
