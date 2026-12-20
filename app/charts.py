"""Server-side SVG for the balance charts. Each chart is drawn twice, wide and narrow, so labels stay
readable on a phone; CSS shows one. The hover layer (crosshair + tooltip) is in static/app.js and reads
the JSON next to the chart; the same 26 weeks are also available as a table on the RM page."""
import json
import math
from itertools import count

from markupsafe import Markup

from wcf import fmt

NAMES = {"now": "If nothing is done", "after": "After the loan", "plan": "Lowest-cost plan"}
_uid = count(1)


def _ticks(lo, hi, n=4):
    """Round axis values that always include 0."""
    raw = (hi - lo) / n or 1
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    return [i * step for i in range(math.ceil(lo / step), math.floor(hi / step) + 1)]


def _tick(v):
    if not v:
        return "0"
    big = abs(v) >= 1e9 or (abs(v) >= 1e8 and v % 1e9 == 5e8)
    s = f"{v / 1e9:g}bn" if big else f"{v / 1e6:g}m"
    return s.replace("-", "−")


def _pill(x, y, text, w, cls, lo, hi):
    """A label on a plate, kept inside the plot."""
    tw = len(text) * 7.1 + 18
    left = min(max(x - tw / 2, lo), hi - tw)
    return (f'<g class="tag {cls}"><rect x="{left:.1f}" y="{y - 15:.1f}" width="{tw:.1f}" height="22" rx="4"/>'
            f'<text x="{left + tw / 2:.1f}" y="{y:.1f}">{text}</text></g>')


def _svg(d, size, toggle, show_buffer, full=False):
    w, h = ((1100, 300) if full else (1060, 380) if show_buffer else (730, 330)) if size == "wide" else (360, 270 if full else 290)
    pl, pr, pt, pb = (66, 14, 34, (54 if d.get("events") else 30)) if size == "wide" else (52, 8, 34, 26)
    uid = f"c{next(_uid)}"
    keys = [k for k in ("now", "after", "plan") if d.get(k)]
    ys = [v for k in keys for v in d[k]] + [0] + ([d["buffer"]] if show_buffer else [])
    lo, hi = min(ys), max(ys)
    span = (hi - lo) or 1
    lo, hi = (lo - span * 0.07 if lo < 0 else 0), hi + span * 0.06
    n, x1, y1 = len(d["now"]), w - pr, h - pb

    def X(i):
        return pl + i / (n - 1) * (x1 - pl)

    def Y(v):
        return pt + (hi - v) / (hi - lo) * (y1 - pt)

    def line(vals):
        return " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(vals))

    def area(vals):
        return f"{X(0):.1f},{Y(0):.1f} {line(vals)} {X(n - 1):.1f},{Y(0):.1f}"
    z = Y(0)
    out = [f'<svg viewBox="0 0 {w} {h}" class="chart {size}" data-x0="{pl}" data-x1="{x1}" role="img" aria-label="{d["alt"]}">'
           f'<defs><clipPath id="{uid}u"><rect x="0" y="0" width="{w}" height="{z:.1f}"/></clipPath>'
           f'<clipPath id="{uid}d"><rect x="0" y="{z:.1f}" width="{w}" height="{h}"/></clipPath>'
           f'<pattern id="{uid}h" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="7" height="7" class="hb"/><rect width="2" height="7" class="hl"/></pattern></defs>']
    for v in _ticks(lo, hi):
        if v:
            out.append(f'<line x1="{pl}" x2="{x1}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" class="grid"/>')
        out.append(f'<text x="{pl - 8}" y="{Y(v) + 4:.1f}" class="ax e">{_tick(v)}</text>')
    last = None
    for i, s in enumerate(d["starts"]):
        m = int(s[5:7])
        if m != last and i < n - 1 and (i == 0 or i > (1 if size == "wide" else 2)):
            out.append(f'<text x="{X(i):.1f}" y="{h - 8}" class="ax">{"Month " if size == "wide" else "M"}{m}</text>')
        last = m
    # today: money above zero, the hole below it
    out.append(f'<g class="v-now"><polygon points="{area(d["now"])}" class="water" clip-path="url(#{uid}u)"/>'
               f'<polygon points="{area(d["now"])}" fill="url(#{uid}h)" clip-path="url(#{uid}d)"/></g>')
    if toggle and d.get("after"):
        fill = line(d["now"]) + " " + " ".join(reversed(line(d["after"]).split(" ")))
        out.append(f'<g class="v-after"><polygon points="{area(d["after"])}" class="water" clip-path="url(#{uid}u)"/><polygon points="{fill}" class="fill"/></g>')
    if show_buffer:
        out.append(f'<line x1="{pl}" x2="{x1}" y1="{Y(d["buffer"]):.1f}" y2="{Y(d["buffer"]):.1f}" class="buffer"/>')
    out.append(f'<line x1="{pl}" x2="{x1}" y1="{z:.1f}" y2="{z:.1f}" class="zero"/>')
    for k in keys:
        if toggle and k == "plan":
            continue
        out.append(f'<polyline points="{line(d[k])}" class="line s-{k}{" v-after" if toggle and k == "after" else ""}"/>')
    i = d["low"] - 1
    lx, ly = X(i), Y(d["now"][i])
    if d["first"]:
        f = d["first"] - 1
        cash = "" if size != "wide" else (" of cash" if d["short"] else " on cash")  # phones: both labels share one line
        out.append(f'<g class="v-now"><line x1="{X(f):.1f}" x2="{X(f):.1f}" y1="{pt - 6}" y2="{Y(d["now"][f]):.1f}" class="mark"/>'
                   + _pill(X(f), 20, f'{"Short" if d["short"] else "Low"}{cash} from {fmt.d(d["starts"][f])[:5]}', w, "t-ink", pl, x1) + "</g>")
        if d["back"]:
            b = d["back"] - 1
            if X(b) - X(f) > (190 if size == "wide" else 165):
                out.append(f'<g class="v-now"><line x1="{X(b):.1f}" x2="{X(b):.1f}" y1="{pt - 6}" y2="{Y(d["now"][b]):.1f}" class="mark"/>'
                           + _pill(X(b), 20, f'Enough{" cash" if size == "wide" else ""} from {fmt.d(d["starts"][b])[:5]}', w, "t-ink", pl, x1) + "</g>")
    low = d["now"][i]
    word = f"Largest shortfall {fmt.vnd(-low)}" if low < 0 else f"Lowest {fmt.vnd(low)}"
    deep = ly - z
    ty = ly + 24 if ly + 34 < y1 else (z + deep * 0.55 + 4 if deep > 46 else ly - 14)
    half, run = len(word) * 7.1 / 2 + 9, next((j for j in range(i, n) if d["now"][j] >= 0), n) - i
    if low < 0 and ty < ly and X(min(i + run, n - 1)) - lx > 2 * half + 24:
        lx_tag = lx + half + 14  # inside the hole, clear of the line
    else:
        lx_tag = lx
    out.append(f'<g class="v-now"><circle cx="{lx:.1f}" cy="{ly:.1f}" r="5" class="low {"neg" if low < 0 else ""}"/>'
               + _pill(lx_tag, ty, word, w, "t-gap" if low < 0 else "t-ink", pl, x1) + "</g>")
    if toggle and d.get("after"):
        mid = [j for j in range(n) if d["after"][j] - d["now"][j] > span * 0.15]
        if mid:
            j = mid[len(mid) // 2]
            out.append('<g class="v-after">' + _pill(X(j), (Y(d["after"][j]) + Y(d["now"][j])) / 2 + 4, "The loan fills this gap", w, "t-fill", pl, x1) + "</g>")
    if size == "wide" and d.get("events"):  # dated cash events: a numbered marker on the axis, the words in the key under the chart
        for j, ev in enumerate(d["events"]):
            k = ev["week"] - 1
            if not 0 <= k < n:
                continue
            ex = X(k)
            out.append(f'<g class="ev ev-{ev["kind"]}"><title>{ev["label"]}</title>'
                       f'<path d="M{ex - 6:.1f},{y1:.1f} L{ex:.1f},{y1 - 9:.1f} L{ex + 6:.1f},{y1:.1f} Z"/>'
                       f'<circle cx="{ex:.1f}" cy="{y1 + 13:.1f}" r="8"/><text x="{ex:.1f}" y="{y1 + 17:.1f}">{j + 1}</text></g>')
    out.append(f'<line class="cross" y1="{pt}" y2="{y1}" x1="0" x2="0" visibility="hidden"/></svg>')
    return "".join(out)


def balance_chart(d, toggle=False, show_buffer=False, full=False):
    """toggle=True: one picture with a switch between today and the proposal. Otherwise all lines together.
    full=True: the wide picture is drawn for a full-width column, so its text keeps its size."""
    d = {"buffer": 0, **d}
    short = [v for v in d["now"] if v < 0]
    d["alt"] = (f"26-week balance forecast: largest shortfall {fmt.vnd(-min(d['now']))}, {len(short)} weeks short of cash" if short
                else f"26-week balance forecast: lowest {fmt.vnd(min(d['now']))}, no week short of cash")
    can = toggle and d.get("after")
    uid = f"v{next(_uid)}"
    out = ['<div class="bal' + (" toggles" if can else "") + '">']
    if can:
        out.append(f'<div class="switch" role="radiogroup" aria-label="Balance view"><input type="radio" name="{uid}" id="{uid}n" class="sw-now" checked><label for="{uid}n">If nothing is done</label>'
                   f'<input type="radio" name="{uid}" id="{uid}a" class="sw-after"><label for="{uid}a">With the proposed loan</label></div>')
    out.append('<div class="plot">' + _svg(d, "wide", toggle, show_buffer, full) + _svg(d, "narrow", toggle, show_buffer) + '<div class="ctip" hidden></div></div>')
    evs = [ev for ev in d.get("events") or [] if 1 <= ev["week"] <= len(d["now"])]
    if evs:
        out.append('<p class="evkey">' + "".join(f'<span class="ev-{ev["kind"]}"><b>{j + 1}</b>{ev["label"]}</span>' for j, ev in enumerate(evs)) + "</p>")
    keys = [k for k in ("now", "after", "plan") if d.get(k) and not (toggle and k == "plan")]
    names = {**NAMES, **(d.get("names") or {})}
    tip = {"series": [{"key": k, "name": names[k], "values": [fmt.vnd(v) for v in d[k]]} for k in keys], "weeks": [f"Week from {fmt.d(s)}" for s in d["starts"]]}
    if d.get("thu") and not toggle:
        tip.update(thu=[fmt.vnd(v) for v in d["thu"]], chi=[fmt.vnd(v) for v in d["chi"]])
    out.append(f'<script type="application/json">{json.dumps(tip, ensure_ascii=False).replace("<", chr(92) + "u003c")}</script>')
    if not toggle:
        out.append('<p class="legend">' + "".join(f'<span><i class="k k-{k}"></i>{names[k]}</span>' for k in keys)
                   + (f'<span><i class="k k-buf"></i>Safety buffer {fmt.vnd(d["buffer"])}</span>' if show_buffer else "") + "</p>")
    out.append("</div>")
    return Markup("".join(out))


def flows_chart(weeks):
    """Money in above the line, money out below it, week by week."""
    m = max(max(x["thu"], x["chi"]) for x in weeks) or 1
    cols = "".join(
        f'<div class="fw" title="Week from {fmt.d(x["start"])}: in {fmt.vnd(x["thu"])}, out {fmt.vnd(x["chi"])}">'
        f'<i class="in" style="height:{x["thu"] / m * 100:.1f}%"></i><i class="out" style="height:{x["chi"] / m * 100:.1f}%"></i></div>' for x in weeks)
    top = max(weeks, key=lambda x: x["chi"])
    return Markup(f'<div class="flows" role="img" aria-label="Weekly receipts and payments, with a data table below">{cols}</div>'
                  f'<p class="legend"><span><i class="k k-in"></i>Money in</span><span><i class="k k-out"></i>Money out</span>'
                  f'<span>Largest outflow: {fmt.vnd(top["chi"])}, week from {fmt.d(top["start"])[:5]}</span></p>')


def starts_chart(by_week, names):
    """Radar: how many customers drop below their safety buffer in each week, one bar per week."""
    rows = [x for x in by_week if x["count"]][:8]
    m = max((x["count"] for x in rows), default=1)
    out = []
    for x in rows:
        segs = "".join(f'<i class="w-{g}" style="width:{n / m * 100:.1f}%" title="{names[g]}: {n} customers"></i>' for g, n in x["groups"].items())
        out.append(f'<li><span>Week from {fmt.d(x["start"])[:5]}</span><div class="wbar">{segs}</div><b>{x["count"]} customers</b><small>need {fmt.vnd(x["need"])}</small></li>')
    return Markup(f'<ul class="weeks">{"".join(out)}</ul>') if out else Markup('<p class="muted">No customer runs short within 26 weeks.</p>')
