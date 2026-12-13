"""Graphiques PNG pour Discord, selon la charte du CRM (GUIDE-CRM.md §5) :
couleurs de séries dans un ordre fixe, « Autres » en gris, un seul axe par graphique,
légende dès 2 séries, période de comparaison en pointillés gris, couleurs d'état toujours libellées.
"""
from __future__ import annotations

import io
from typing import Iterable, Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter, MaxNLocator  # noqa: E402

from . import config, fmt  # noqa: E402

BG = "#2b2d31"
PANEL = "#2b2d31"
TEXT = "#dbdee1"
MUTED = "#949ba4"
GRID = "#3f4147"
COMPARE = "#80848e"

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 11,
        "axes.edgecolor": GRID,
        "axes.labelcolor": TEXT,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "text.color": TEXT,
        "axes.titleweight": "bold",
        "axes.titlesize": 14,
        "axes.titlepad": 14,
        "legend.frameon": False,
    }
)


def color(i: int) -> str:
    return config.SERIES[i] if 0 <= i < len(config.SERIES) else config.OTHER


def _fig(w: float = 10, h: float = 5.2):
    fig, ax = plt.subplots(figsize=(w, h), dpi=110)
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(PANEL)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    return fig, ax


def _png(fig, subtitle: str = "") -> io.BytesIO:
    if subtitle:
        fig.text(0.01, 0.01, subtitle, color=MUTED, fontsize=9, ha="left", va="bottom")
    buf = io.BytesIO()
    fig.tight_layout(rect=(0, 0.03 if subtitle else 0, 1, 1))
    fig.savefig(buf, format="png", facecolor=fig.get_facecolor())
    plt.close(fig)
    buf.seek(0)
    return buf


def _yfmt(kind: str):
    if kind == "eur":
        return FuncFormatter(lambda v, _: fmt.eur(v, 0))
    if kind == "pct":
        return FuncFormatter(lambda v, _: fmt.pct(v))
    return FuncFormatter(lambda v, _: fmt.num(v))


def _thin(labels: Sequence[str], max_n: int = 12) -> list[int]:
    n = len(labels)
    if n <= max_n:
        return list(range(n))
    step = -(-n // max_n)
    return list(range(0, n, step))


def line(
    labels: Sequence[str],
    series: Iterable[tuple[str, Sequence[float]]],
    title: str,
    kind: str = "int",
    compare: tuple[str, Sequence[float]] | None = None,
    subtitle: str = "",
    bars: bool = False,
) -> io.BytesIO:
    """Courbe (ou colonnes) d'une ou plusieurs séries sur un même axe, période de comparaison en pointillés gris."""
    fig, ax = _fig()
    x = list(range(len(labels)))
    series = list(series)
    if bars and len(series) == 1:
        name, values = series[0]
        ax.bar(x, values, color=color(0), width=0.7, label=name, zorder=3)
    else:
        bottom = [0.0] * len(x)
        for i, (name, values) in enumerate(series):
            if bars:
                ax.bar(x, values, bottom=bottom, color=color(i), width=0.7, label=name, zorder=3)
                bottom = [b + v for b, v in zip(bottom, values)]
            else:
                ax.plot(x, values, color=color(i), linewidth=2.6, marker="o" if len(x) <= 14 else None, markersize=4, label=name, zorder=3)
                if len(series) == 1:
                    ax.fill_between(x, values, color=color(i), alpha=0.12, zorder=2)
    if compare:
        name, values = compare
        ax.plot(x, list(values)[: len(x)], color=COMPARE, linewidth=1.8, linestyle=(0, (4, 3)), label=name, zorder=2)
    ax.yaxis.set_major_formatter(_yfmt(kind))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=6, integer=kind == "int"))
    ax.set_ylim(bottom=0)
    ax.grid(axis="y", color=GRID, linewidth=0.8, zorder=0)
    ticks = _thin(labels)
    ax.set_xticks(ticks)
    ax.set_xticklabels([labels[i] for i in ticks], rotation=0)
    ax.set_xlim(-0.6, max(len(x) - 0.4, 0.6))
    if len(series) + (1 if compare else 0) >= 2:
        # Légende au-dessus de la zone de tracé : elle ne masque jamais les données.
        ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncols=3, fontsize=10, borderaxespad=0.2)
        ax.set_title(title, loc="left", pad=30)
    else:
        ax.set_title(title, loc="left")
    return _png(fig, subtitle)


def hbar(items: Sequence[tuple[str, float]], title: str, kind: str = "int", colors: Sequence[str] | None = None, subtitle: str = "", value_labels: Sequence[str] | None = None) -> io.BytesIO:
    """Barres horizontales triées (classements). Une seule mesure : une seule couleur, sauf couleurs imposées."""
    items = list(items)
    h = max(3.0, 0.48 * len(items) + 1.6)
    fig, ax = _fig(10, h)
    labels = [fmt.clip(a, 42) for a, _ in items][::-1]
    values = [b for _, b in items][::-1]
    cols = list(colors)[::-1] if colors else [color(0)] * len(values)
    bars = ax.barh(range(len(values)), values, color=cols, height=0.66, zorder=3)
    ax.set_yticks(range(len(values)))
    ax.set_yticklabels(labels, color=TEXT)
    ax.tick_params(axis="y", length=0)
    ax.xaxis.set_major_formatter(_yfmt(kind))
    ax.xaxis.set_major_locator(MaxNLocator(nbins=5, integer=kind == "int"))
    ax.grid(axis="x", color=GRID, linewidth=0.8, zorder=0)
    ax.spines["left"].set_visible(False)
    vmax = max(values) if values else 1
    texts = list(value_labels)[::-1] if value_labels else [fmt.eur(v) if kind == "eur" else fmt.num(v) for v in values]
    for bar, txt in zip(bars, texts):
        ax.text(bar.get_width() + vmax * 0.01, bar.get_y() + bar.get_height() / 2, txt, va="center", color=TEXT, fontsize=10)
    ax.set_xlim(0, vmax * 1.18 if vmax else 1)
    ax.set_title(title, loc="left")
    return _png(fig, subtitle)


def donut(parts: Sequence[tuple[str, float, str]], title: str, center: str = "", subtitle: str = "") -> io.BytesIO:
    """Anneau de répartition ; parts = (libellé, valeur, couleur)."""
    parts = [p for p in parts if p[1] > 0]
    fig, ax = _fig(9, 5.2)
    ax.set_aspect("equal")
    if not parts:
        parts = [("Aucune donnée", 1, GRID)]
    total = sum(p[1] for p in parts)
    wedges, _ = ax.pie(
        [p[1] for p in parts],
        colors=[p[2] for p in parts],
        startangle=90,
        counterclock=False,
        wedgeprops={"width": 0.36, "edgecolor": BG, "linewidth": 2},
    )
    if center:
        ax.text(0, 0, center, ha="center", va="center", fontsize=18, fontweight="bold", color=TEXT)
    labels = [f"{fmt.clip(p[0], 30)} — {fmt.num(p[1])} ({fmt.pct(p[1] / total)})" for p in parts]
    ax.legend(wedges, labels, loc="center left", bbox_to_anchor=(1.0, 0.5), fontsize=10)
    ax.set_title(title, loc="left")
    return _png(fig, subtitle)


def heatmap(rows: Sequence[str], cols: Sequence[str], values: Sequence[Sequence[float]], title: str, subtitle: str = "") -> io.BytesIO:
    """Commandes par jour de la semaine et heure : nuances d'une seule couleur (grenat)."""
    from matplotlib.colors import LinearSegmentedColormap

    fig, ax = _fig(11, 4.4)
    cmap = LinearSegmentedColormap.from_list("mk", [PANEL, "#5c1a2e", config.SERIES[0], "#ff6b8e"])
    im = ax.imshow(values, aspect="auto", cmap=cmap, vmin=0)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels(rows, color=TEXT)
    ticks = list(range(0, len(cols), 2))
    ax.set_xticks(ticks)
    ax.set_xticklabels([cols[i] for i in ticks])
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    vmax = max((max(r) for r in values), default=0)
    for y, r in enumerate(values):
        for x, v in enumerate(r):
            if v:
                ax.text(x, y, fmt.num(v), ha="center", va="center", fontsize=8, color=TEXT if v < vmax * 0.7 else "#ffffff")
    cb = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01)
    cb.outline.set_visible(False)
    cb.ax.tick_params(colors=MUTED)
    cb.ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.set_title(title, loc="left")
    return _png(fig, subtitle)


STATE_COLORS = {"good": config.GOOD, "warning": config.WARNING, "critical": config.CRITICAL}
STATE_LABELS = {"good": "OK", "warning": "Bientôt épuisé", "critical": "Épuisé"}


def stock(items: Sequence[dict], title: str, subtitle: str = "") -> io.BytesIO:
    """Stock par titre ; couleur d'état + libellé écrit à côté de chaque barre (jamais la couleur seule)."""
    rows = [(i["title"], max(0, int(i.get("stock") or 0)), i.get("state") or "good", i) for i in items]
    labels = []
    for _, v, st, item in rows:
        months = item.get("months_left")
        extra = f" · {fmt.num(months, 1)} mois" if months is not None else ""
        labels.append(f"{fmt.num(v)} ex. — {STATE_LABELS.get(st, st)}{extra}")
    return hbar(
        [(r[0], r[1]) for r in rows],
        title,
        colors=[STATE_COLORS.get(r[2], config.OTHER) for r in rows],
        subtitle=subtitle,
        value_labels=labels,
    )
