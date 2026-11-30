"""Draw the A7 analysis charts in docs/images/ from the query output.

Export the query results first, then run this script:

    mkdir -p data/analysis
    for f in sql/analysis/*.sql; do
      docker compose exec -T postgres psql -U bikeflow -d bikeflow --csv \
        < "$f" > "data/analysis/$(basename "$f" .sql).csv"
    done
    pip install matplotlib   # only needed for this script
    python scripts/plot_analysis.py
"""

import matplotlib
import polars as pl

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

SRC = "data/analysis/"
OUT = "docs/images/"
TXT, TXT2, GRID = "#191919", "#666666", "#e6e6e6"
BLUE = "#257de0"
RAMP = [
    "#cce3fd",
    "#b6d5f8",
    "#9dc8f7",
    "#84b9f3",
    "#6aabf1",
    "#519ced",
    "#338ced",
    "#257de0",
    "#2370cd",
    "#1b64be",
    "#1757ac",
    "#0f4a96",
    "#0e3d7e",
]
plt.rcParams.update(
    {
        "font.size": 11,
        "text.color": TXT,
        "axes.labelcolor": TXT2,
        "xtick.color": TXT2,
        "ytick.color": TXT2,
        "axes.edgecolor": GRID,
        "font.family": "DejaVu Sans",
    }
)


def style(ax, grid_axis="x"):
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.grid(axis=grid_axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


def title(fig, t, sub):
    fig.text(0.01, 0.97, t, fontsize=15, fontweight="bold", va="top")
    fig.text(0.01, 0.905, sub, fontsize=10.5, color=TXT2, va="top")


# 1. heatmap: day of week x hour
d = pl.read_csv(SRC + "04_weekday_hour_profile.csv").sort("iso_dow", "hour_of_day")
days = d.unique("iso_dow", maintain_order=True)["day_name"].to_list()
m = d["avg_system_pickups"].to_numpy().reshape(7, 24)
fig, ax = plt.subplots(figsize=(12, 4.4))
fig.subplots_adjust(left=0.06, right=0.9, top=0.78, bottom=0.14)
im = ax.imshow(
    m, aspect="auto", cmap=LinearSegmentedColormap.from_list("b", RAMP), vmin=0
)
ax.set_xticks(range(24))
ax.set_xticklabels([f"{h}" for h in range(24)])
ax.set_yticks(range(7))
ax.set_yticklabels(days)
ax.set_xticks([x - 0.5 for x in range(1, 24)], minor=True)
ax.set_yticks([y - 0.5 for y in range(1, 7)], minor=True)
ax.grid(which="minor", color="white", linewidth=2)
ax.tick_params(which="both", length=0)
for s in ax.spines.values():
    s.set_visible(False)
ax.set_xlabel("Hour of day")
cb = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.02)
cb.outline.set_visible(False)
cb.set_label("Avg pickups per hour, whole system", color=TXT2)
cb.ax.tick_params(length=0)
peak = d.sort("avg_system_pickups", descending=True).row(0, named=True)
title(
    fig,
    "Weekdays have two commute peaks; weekends have one afternoon hump",
    f"Average system-wide pickups per hour, Jul–Sep 2026 (query 4). Busiest: {peak['day_name']} {peak['hour_of_day']}:00, "
    f"{peak['avg_system_pickups']:,.0f} pickups/hour.",
)
fig.savefig(OUT + "analysis_weekday_hour.png", dpi=160)
plt.close(fig)

# 2. rain vs dry
r = pl.read_csv(SRC + "03_rain_vs_dry.csv").sort("weather")
vals = dict(zip(r["weather"], r["avg_system_pickups_per_hour"]))
hrs = dict(zip(r["weather"], r["n_hours"]))
drop = 1 - vals["rain"] / vals["dry"]
fig, ax = plt.subplots(figsize=(8.5, 4.2))
fig.subplots_adjust(left=0.17, right=0.95, top=0.74, bottom=0.14)
labels = [f"Dry hours\n({hrs['dry']:,} h)", f"Rainy hours\n({hrs['rain']:,} h)"]
bars = ax.barh(
    labels[::-1],
    [vals["rain"], vals["dry"]],
    color=BLUE,
    height=0.55,
    edgecolor="white",
    linewidth=2,
)
for b, v in zip(bars, [vals["rain"], vals["dry"]]):
    ax.text(
        v + 80,
        b.get_y() + b.get_height() / 2,
        f"{v:,.0f}",
        va="center",
        color=TXT,
        fontsize=11,
    )
style(ax)
ax.set_xlim(0, vals["dry"] * 1.15)
ax.set_xlabel("Avg system pickups per hour")
title(
    fig,
    f"About {drop:.0%} fewer pickups when it rains",
    "Jul–Sep 2026, rain = precipitation > 0 mm (query 3). A plain comparison, not a causal effect.",
)
fig.savefig(OUT + "analysis_rain_vs_dry.png", dpi=160)
plt.close(fig)

# 3. peak top stations (two panels)
p = pl.read_csv(SRC + "01_peak_top_stations.csv")
fig, axes = plt.subplots(1, 2, figsize=(13, 5.2), sharex=True)
fig.subplots_adjust(left=0.2, right=0.97, top=0.8, bottom=0.11, wspace=0.75)
for ax, (peak_name, nice) in zip(
    axes, [("morning", "Morning peak (7–9 am)"), ("evening", "Evening peak (5–7 pm)")]
):
    s = p.filter(pl.col("peak") == peak_name).sort("avg_pickups")
    b = ax.barh(
        s["name"],
        s["avg_pickups"],
        color=BLUE,
        height=0.65,
        edgecolor="white",
        linewidth=2,
    )
    for bar, v in zip(b, s["avg_pickups"]):
        ax.text(
            v + 0.4,
            bar.get_y() + bar.get_height() / 2,
            f"{v:.1f}",
            va="center",
            fontsize=9.5,
            color=TXT,
        )
    style(ax)
    ax.set_title(nice, loc="left", fontsize=12, color=TXT, pad=8)
    ax.set_xlabel("Avg pickups per station-hour")
axes[0].set_xlim(0, p["avg_pickups"].max() * 1.15)
title(
    fig,
    "Busiest stations at rush hour",
    "Top 10 stations by average pickups per hour, Jul–Sep 2026, all days (query 1).",
)
fig.savefig(OUT + "analysis_peak_stations.png", dpi=160)
plt.close(fig)

# 4. weekday morning net outflow
n = pl.read_csv(SRC + "02_weekday_morning_net_outflow.csv").sort(
    "avg_net_inflow_per_hour", descending=True
)
fig, ax = plt.subplots(figsize=(8.5, 4.8))
fig.subplots_adjust(left=0.3, right=0.95, top=0.78, bottom=0.12)
out = (-n["avg_net_inflow_per_hour"]).to_list()
b = ax.barh(n["name"], out, color=BLUE, height=0.65, edgecolor="white", linewidth=2)
for bar, v in zip(b, out):
    ax.text(
        v + 0.3,
        bar.get_y() + bar.get_height() / 2,
        f"{v:.1f}",
        va="center",
        fontsize=9.5,
        color=TXT,
    )
style(ax)
ax.set_xlim(0, max(out) * 1.15)
ax.set_xlabel("Bikes lost per hour on net (pickups − dropoffs)")
title(
    fig,
    "Stations that lose the most bikes on weekday mornings",
    "Mon–Fri 7–9 am, Jul–Sep 2026 (query 2). Net outflow, not a prediction of running empty.",
)
fig.savefig(OUT + "analysis_morning_outflow.png", dpi=160)
plt.close(fig)
print("wrote 4 charts to", OUT)
