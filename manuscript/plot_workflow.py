"""Draw the agent workflow schematic (Fig. 1)."""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

HERE = Path(__file__).resolve().parent
INK, MUTED = "#0b0b0b", "#52514e"
AGENT_FILL, AGENT_EDGE = "#e3eefb", "#2a78d6"
MD_FILL, MD_EDGE = "#f0efec", "#8a8984"
HUMAN = "#eb6834"

plt.rcParams.update({"font.size": 7.5, "pdf.fonttype": 42, "savefig.bbox": "tight"})

# (title, body, kind). Kind sets the fill: agent work or simulation. Bodies are generic across stages.
STEPS = [
    ("Propose", "a new term,\ncoefficients or\na sampled\nfunction, with a\nstated failure\ncondition", "agent"),
    ("Implement", "code the energy,\nforces and virials\nand check them\nby finite\ndifferences", "agent"),
    ("Screen", "short MD of the\nproperties used\nfor selection", "md"),
    ("Confirm", "freeze model\nand protocol,\nthen run\nindependent\nreplicas with\nfresh seeds", "md"),
    ("Diagnose", "agents and\nreviewer\nagents compare\nresults with\nthe target", "agent"),
]
W, H, Y, DX = 1.85, 1.5, 1.5, 2.2
XS = [1.0 + i*DX for i in range(len(STEPS))]


def box(ax, x, title, body, kind):
    fill, edge = (AGENT_FILL, AGENT_EDGE) if kind == "agent" else (MD_FILL, MD_EDGE)
    ax.add_patch(FancyBboxPatch((x - W/2, Y - H/2), W, H, boxstyle="round,pad=0,rounding_size=0.08",
                                fc=fill, ec=edge, lw=1.0))
    ax.text(x, Y + H/2 - 0.17, title, ha="center", va="center", fontweight="bold", color=INK, fontsize=8)
    ax.text(x, Y - 0.15, body, ha="center", va="center", color=MUTED, linespacing=1.15, fontsize=6.6)


def arrow(ax, a, b, color=MUTED, rad=0.0, lw=1.0, ls="-"):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=9, color=color, lw=lw, ls=ls,
                                 connectionstyle=f"arc3,rad={rad}", shrinkA=0, shrinkB=0))


def human_gate(ax, x, text):
    # Badge above the transition it controls, with a tick down to the arrow.
    top = Y + H/2 + 0.2
    ax.plot([x, x], [Y, top], color=HUMAN, lw=.9, zorder=4)
    ax.plot(x, top, "o", ms=9, mfc=HUMAN, mec="white", mew=1.0, zorder=5)
    ax.text(x, top, "H", ha="center", va="center", color="white", fontsize=6, fontweight="bold", zorder=6)
    ax.text(x, top + 0.14, text, ha="center", va="bottom", color=INK, fontsize=6.5, linespacing=1.1)


def main():
    fig, ax = plt.subplots(figsize=(7.05, 2.75))
    xend = XS[-1] + W/2 + 1.35
    ax.set(xlim=(0.05, xend + 0.05), ylim=(0.03, 3.4))
    ax.axis("off")

    for (title, body, kind), x in zip(STEPS, XS):
        box(ax, x, title, body, kind)
    for x0, x1 in zip(XS, XS[1:]):
        arrow(ax, (x0 + W/2, Y), (x1 - W/2, Y))

    # Humans approve every simulation campaign and every accept or reject decision.
    human_gate(ax, (XS[1] + XS[2])/2, "approve\nlaunch")
    xr = XS[-1] + W/2
    arrow(ax, (xr, Y), (xend, Y))
    human_gate(ax, xr + 0.4, "approve\ndecision")
    ax.text(xr + 0.12, Y - 0.12, "accepted: parent\nof the next stage", ha="left", va="top", color=INK, fontsize=6.5)

    # Rejection loops back to a new proposal under the boxes. A failed screen returns above them, over the gates.
    arrow(ax, (XS[-1], Y - H/2), (XS[0], Y - H/2), color=AGENT_EDGE, rad=-0.13, lw=1.1)
    ax.text((XS[0] + XS[-1])/2, 0.16, "rejected or falsified: record the failure and form the next hypothesis",
            ha="center", va="center", color=INK, fontsize=6.5)
    ytop = 3.15
    ax.plot([XS[2], XS[2], XS[0]], [Y + H/2, ytop, ytop], color=MD_EDGE, lw=.9, ls=(0, (3, 2)))
    arrow(ax, (XS[0], ytop), (XS[0], Y + H/2), color=MD_EDGE, lw=.9, ls=(0, (3, 2)))
    ax.text((XS[0] + XS[2])/2, ytop + 0.06, "fails screen", ha="center", va="bottom", color=MUTED, fontsize=6.5)

    # Key.
    ky = ytop + 0.12
    kx = xend - 3.6
    for i, (fill, edge, label) in enumerate(((AGENT_FILL, AGENT_EDGE, "agent"), (MD_FILL, MD_EDGE, "simulation"))):
        ax.add_patch(FancyBboxPatch((kx + i*1.2, ky - 0.08), 0.22, 0.16, boxstyle="round,pad=0,rounding_size=0.03",
                                    fc=fill, ec=edge, lw=.9))
        ax.text(kx + i*1.2 + 0.3, ky, label, va="center", color=INK, fontsize=6.5)
    ax.plot(kx + 2.75, ky, "o", ms=9, mfc=HUMAN, mec="white")
    ax.text(kx + 2.75, ky, "H", ha="center", va="center", color="white", fontsize=6, fontweight="bold")
    ax.text(kx + 2.95, ky, "human", va="center", color=INK, fontsize=6.5)

    out = HERE/"figures"/"workflow.pdf"
    fig.savefig(out)
    fig.savefig(out.with_suffix(".png"), dpi=200)
    print(out)


if __name__ == "__main__":
    main()
