#!/usr/bin/env python3
"""Plot the raw signals in a Flipper Zero .ir file, one image per button.

Usage:
    python flipper_ir_plot.py remote.ir
    python flipper_ir_plot.py remote.ir -o plots --format svg
    python flipper_ir_plot.py remote.ir --button Off --button On

Requires Python 3.9+ and matplotlib (pip install matplotlib).

Each image shows:
  * carrier frequency, duty cycle, total length and number of timings
  * a few cycles of the carrier, drawn from the frequency and duty cycle
  * the whole transmission to scale
  * every frame zoomed in, with each timing labelled in microseconds

In raw Flipper data the timings alternate mark, space, mark, space...
(LED on, LED off), always starting with a mark.
"""

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ImportError:
    sys.exit("This script needs matplotlib. Install it with: pip install matplotlib")

MARK = "#257de0"
INK = "#191919"
MUTED = "#666666"
GRID = "#e7e7e7"
BASELINE = "#c2c2c2"

FIG_WIDTH = 14.0            # inches
LEFT, RIGHT = 0.95, 0.35    # side margins, inches
LABEL_SIZE = 7.5            # timing labels, points


# ---------------------------------------------------------------- parsing

@dataclass
class Signal:
    name: str
    line: int
    fields: dict = field(default_factory=dict)
    frequency: float = 0.0
    duty: float = 0.0
    data: list = field(default_factory=list)


def parse_ir(path):
    """Return every button in the file, raw or not, in file order."""
    lines = Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines()
    header = next((ln for ln in lines if ln.strip()), "")
    if not re.match(r"Filetype:\s*IR (signals|library) file", header.strip(), re.I):
        raise ValueError("not a Flipper IR file (missing 'Filetype: IR signals file')")

    signals = []
    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.lower()
        if key == "name":
            signals.append(Signal(value or "unnamed", number))
        elif signals:
            fields = signals[-1].fields
            if key == "data" and "data" in fields:
                fields["data"] += " " + value
            else:
                fields[key] = value
    return signals


def load_raw(signal):
    """Convert and check the fields of a raw signal. Raises ValueError."""
    for key in ("frequency", "duty_cycle", "data"):
        if not signal.fields.get(key):
            raise ValueError(f"missing '{key}'")
    signal.frequency = float(signal.fields["frequency"])
    signal.duty = float(signal.fields["duty_cycle"])
    signal.data = [int(v) for v in signal.fields["data"].split()]
    if not signal.frequency > 0:
        raise ValueError("frequency must be above 0")
    if not 0 < signal.duty <= 1:
        raise ValueError("duty_cycle must be above 0 and at most 1")
    if any(v <= 0 for v in signal.data):
        raise ValueError("timings must all be above 0")


# ----------------------------------------------------------------- timing

def to_segments(data):
    """Turn durations into (start_us, duration_us, is_mark)."""
    segments, t = [], 0
    for i, duration in enumerate(data):
        segments.append((t, duration, i % 2 == 0))
        t += duration
    return segments


def split_frames(segments, gap_us):
    """Split at spaces of gap_us or longer. The gaps belong to no frame."""
    frames, current = [], []
    for seg in segments:
        if not seg[2] and seg[1] >= gap_us:
            if current:
                frames.append(current)
            current = []
        else:
            current.append(seg)
    if current:
        frames.append(current)
    return frames


def wrap_frame(frame, row_us):
    """Break a frame into rows of at most row_us, never inside a pulse."""
    rows, current = [], []
    for seg in frame:
        if current and seg[0] + seg[1] - current[0][0] > row_us:
            rows.append(current)
            current = []
        current.append(seg)
    rows.append(current)
    return rows


def span(segments):
    return segments[-1][0] + segments[-1][1] - segments[0][0]


# ---------------------------------------------------------------- drawing

def style_axis(ax, xlabel=None):
    ax.set_yticks([])
    for side in ("top", "left", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(BASELINE)
    ax.tick_params(axis="x", colors=MUTED, labelsize=8, length=3, color=BASELINE)
    ax.grid(axis="x", color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)
    if xlabel:
        ax.set_xlabel(xlabel, color=MUTED, fontsize=8.5)


def draw_pulses(ax, segments, origin):
    """Filled block for LED on, line at zero for LED off. x is in ms."""
    marks = [((s - origin) / 1000, d / 1000) for s, d, is_mark in segments if is_mark]
    ax.broken_barh(marks, (0, 1), facecolor=MARK, linewidth=0)
    start = (segments[0][0] - origin) / 1000
    ax.plot([start, start + span(segments) / 1000], [0, 0], color=MARK, linewidth=1.2)


def label_timings(ax, segments, origin, ms_per_inch):
    """Marks above the pulse, spaces below the line. Returns how many didn't fit."""
    skipped = 0
    last_end = {True: float("-inf"), False: float("-inf")}
    for start, duration, is_mark in segments:
        text = str(duration)
        center = (start - origin + duration / 2) / 1000
        half = len(text) * LABEL_SIZE * 0.64 / 72 * ms_per_inch / 2
        if center - half < last_end[is_mark]:
            skipped += 1
            continue
        last_end[is_mark] = center + half + 0.02 * ms_per_inch
        ax.text(center, 1.10 if is_mark else -0.14, text, ha="center",
                va="bottom" if is_mark else "top", fontsize=LABEL_SIZE,
                color=INK if is_mark else MUTED)
    return skipped


def plot_signal(signal, out_path, source, gap_us, row_ms, dpi):
    segments = to_segments(signal.data)
    frames = split_frames(segments, gap_us)
    longest = max(max(d for _, d, _ in f) for f in frames)
    row_us = max(min(max(span(f) for f in frames), row_ms * 1000), longest)
    rows = [(i, frame, part) for i, frame in enumerate(frames)
            for part in wrap_frame(frame, row_us)]

    # Vertical layout, in inches from the top.
    header_h, overview_h, row_h = 2.75, 1.45, 1.28
    height = header_h + overview_h + 0.45 + row_h * len(rows) + 0.75
    fig = plt.figure(figsize=(FIG_WIDTH, height), facecolor="white")
    plot_w = FIG_WIDTH - LEFT - RIGHT

    def add_axes(x, top, w, h):
        return fig.add_axes([x / FIG_WIDTH, 1 - (top + h) / height,
                             w / FIG_WIDTH, h / height])

    def put(x, top, text, **kw):
        fig.text(x / FIG_WIDTH, 1 - top / height, text, va="top",
                 parse_math=False, **kw)

    # Title and headline numbers
    total_ms = sum(signal.data) / 1000
    period = 1e6 / signal.frequency
    on_time = period * signal.duty
    put(0.4, 0.28, signal.name, fontsize=20, fontweight="bold", color=INK)
    put(0.4, 0.70, source, fontsize=9.5, color=MUTED)
    stats = [("Carrier frequency", f"{signal.frequency / 1000:g} kHz"),
             ("Duty cycle", f"{signal.duty * 100:g}%"),
             ("Signal length", f"{total_ms:.1f} ms"),
             ("Timings", f"{len(signal.data):,}")]
    for i, (label, value) in enumerate(stats):
        x, top = 0.4 + 2.0 * (i % 2), 1.12 + 0.72 * (i // 2)
        put(x, top, label, fontsize=9, color=MUTED)
        put(x, top + 0.19, value, fontsize=17, fontweight="bold", color=INK)

    # Carrier: a few ideal cycles built from the two header values
    cx = 5.0
    put(cx, 0.72, "Carrier inside each mark", fontsize=11, fontweight="bold", color=INK)
    put(cx, 0.94, "Ideal wave drawn from the frequency and duty cycle",
        fontsize=8.5, color=MUTED)
    ax = add_axes(cx, 1.18, FIG_WIDTH - RIGHT - cx, 0.98)
    cycles = 5
    ax.broken_barh([(i * period, on_time) for i in range(cycles)], (0, 1),
                   facecolor=MARK, linewidth=0)
    ax.plot([0, cycles * period], [0, 0], color=MARK, linewidth=1.2)
    ax.set_xlim(0, cycles * period)
    ax.set_ylim(-0.05, 1.75)
    style_axis(ax, "Time (µs)")
    ax.grid(False)
    ax.text(on_time / 2, 1.08, f"on {on_time:.1f} µs", ha="center", va="bottom",
            fontsize=8.5, color=INK) if signal.duty > 0.28 else \
        ax.text(0, 1.08, f"on {on_time:.1f} µs", ha="left", va="bottom",
                fontsize=8.5, color=INK)
    ax.annotate("", xy=(2 * period, 1.2), xytext=(period, 1.2),
                arrowprops=dict(arrowstyle="<->", color=MUTED, linewidth=0.9,
                                shrinkA=0, shrinkB=0))
    ax.text(1.5 * period, 1.27, f"one cycle {period:.1f} µs", ha="center",
            va="bottom", fontsize=8.5, color=INK)

    # Whole transmission
    put(0.4, header_h, "Whole signal", fontsize=11, fontweight="bold", color=INK)
    ax = add_axes(LEFT, header_h + 0.28, plot_w, 0.72)
    draw_pulses(ax, segments, 0)
    ax.set_xlim(0, total_ms)
    ax.set_ylim(-0.08, 1.08)
    style_axis(ax, "Time (ms)")
    ax.grid(False)
    for start, duration, is_mark in segments:
        if not is_mark and duration >= gap_us and duration / 1000 / total_ms > 0.09:
            ax.text((start + duration / 2) / 1000, 0.5, f"{duration / 1000:.1f} ms gap",
                    ha="center", va="center", fontsize=8.5, color=MUTED)

    # Frames
    top = header_h + overview_h + 0.12
    put(0.4, top, "Frames" if len(frames) > 1 else "Frame",
        fontsize=11, fontweight="bold", color=INK)
    put(LEFT + 0.35, top + 0.02,
        "Blue = LED on (mark), duration above.  Flat line = LED off (space), "
        "duration below.  All durations in µs.", fontsize=8.5, color=MUTED)
    top += 0.33
    ms_per_inch = row_us / 1000 / plot_w
    skipped = 0
    for n, (i, frame, part) in enumerate(rows):
        ax = add_axes(LEFT, top + n * row_h, plot_w, row_h - 0.34)
        origin = frame[0][0]
        left = (part[0][0] - origin) / 1000
        draw_pulses(ax, part, origin)
        ax.set_xlim(left, left + row_us / 1000)
        ax.set_ylim(-0.55, 1.5)
        skipped += label_timings(ax, part, origin, ms_per_inch)
        style_axis(ax, "Time from start of frame (ms)" if n == len(rows) - 1 else None)
        ax.text(-0.012, (0.5 + 0.55) / 2.05, f"{i + 1}" if part[0] is frame[0] else "…",
                transform=ax.transAxes, ha="right", va="center", fontsize=13,
                fontweight="bold", color=INK, parse_math=False)
    if skipped:
        noun = "label" if skipped == 1 else "labels"
        put(0.4, height - 0.27, f"{skipped} timing {noun} left out for lack of room; "
            "lower --row-ms to show more.", fontsize=8.5, color=MUTED)

    fig.savefig(out_path, dpi=dpi, facecolor="white")
    plt.close(fig)
    return len(frames), skipped


# --------------------------------------------------------------------- cli

def safe_name(name, used):
    base = re.sub(r"[^\w.-]+", "_", name).strip("._") or "signal"
    candidate, n = base, 2
    while candidate.lower() in used:
        candidate, n = f"{base}_{n}", n + 1
    used.add(candidate.lower())
    return candidate


def positive(text):
    value = float(text)
    if not value > 0:
        raise argparse.ArgumentTypeError("must be above 0")
    return value


def main():
    ap = argparse.ArgumentParser(
        description="Plot the raw signals in a Flipper Zero .ir file, one image per button.")
    ap.add_argument("ir_file", type=Path)
    ap.add_argument("-o", "--out", type=Path,
                    help="output folder (default: <file name>_plots next to the .ir file)")
    ap.add_argument("-f", "--format", choices=("png", "svg", "pdf"), default="png")
    ap.add_argument("-b", "--button", action="append", metavar="NAME",
                    help="only plot this button; repeat for more")
    ap.add_argument("--gap", type=positive, default=10000, metavar="US",
                    help="a space this long or longer starts a new frame (default: 10000 µs)")
    ap.add_argument("--row-ms", type=positive, default=26, metavar="MS",
                    help="longest stretch of a frame on one row (default: 26 ms)")
    ap.add_argument("--dpi", type=positive, default=150)
    args = ap.parse_args()

    try:
        signals = parse_ir(args.ir_file)
    except (OSError, ValueError) as err:
        sys.exit(f"{args.ir_file}: {err}")

    if args.button:
        wanted = {b.lower() for b in args.button}
        missing = wanted - {s.name.lower() for s in signals}
        if missing:
            names = ", ".join(s.name for s in signals) or "none"
            sys.exit(f"No button named {', '.join(sorted(missing))}. In this file: {names}")
        signals = [s for s in signals if s.name.lower() in wanted]

    out = args.out or args.ir_file.with_name(args.ir_file.stem + "_plots")
    out.mkdir(parents=True, exist_ok=True)

    used, plotted = set(), 0
    for signal in signals:
        kind = signal.fields.get("type", "").lower()
        if kind != "raw":
            print(f"skipped  {signal.name}: type is '{kind or 'missing'}', "
                  "so the file holds no raw timings", file=sys.stderr)
            continue
        try:
            load_raw(signal)
        except ValueError as err:
            print(f"skipped  {signal.name} (line {signal.line}): {err}", file=sys.stderr)
            continue
        path = out / f"{safe_name(signal.name, used)}.{args.format}"
        frames, _ = plot_signal(signal, path, args.ir_file.name,
                                args.gap, args.row_ms, args.dpi)
        plotted += 1
        print(f"plotted  {signal.name}: {frames} frame{'s' * (frames != 1)} -> {path}")

    if not plotted:
        sys.exit("No raw signals were plotted.")


if __name__ == "__main__":
    main()
