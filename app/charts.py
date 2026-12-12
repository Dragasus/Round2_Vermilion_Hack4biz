"""Server-side SVG charts (no JS library needed)."""
from wcf import fmt


def balance_chart(weeks, buffer, w=860, h=280):
    pad_l, pad_r, pad_t, pad_b = 70, 20, 20, 36
    xs = [x["tuan"] for x in weeks]
    ys = [x["B"] for x in weeks] + [buffer, 0]
    lo, hi = min(ys), max(ys)
    span = (hi - lo) or 1
    lo -= span * 0.08
    hi += span * 0.08
    X = lambda t: pad_l + (t - 1) / (len(xs) - 1) * (w - pad_l - pad_r)
    Y = lambda v: pad_t + (hi - v) / (hi - lo) * (h - pad_t - pad_b)
    pts = " ".join(f"{X(x['tuan']):.1f},{Y(x['B']):.1f}" for x in weeks)
    out = [f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="Số dư dự báo 26 tuần">']
    # 13-week window band
    out.append(f'<rect x="{X(1):.1f}" y="{pad_t}" width="{X(13) - X(1):.1f}" height="{h - pad_t - pad_b}" class="band"/>')
    out.append(f'<text x="{X(7):.1f}" y="{pad_t + 12}" class="lbl c">13 tuần điều hành</text>')
    for v in (hi - (hi - lo) * i / 4 for i in range(5)):
        out.append(f'<line x1="{pad_l}" x2="{w - pad_r}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" class="grid"/>')
        out.append(f'<text x="{pad_l - 6}" y="{Y(v) + 4:.1f}" class="lbl r">{fmt.vnd(v)}</text>')
    out.append(f'<line x1="{pad_l}" x2="{w - pad_r}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" class="zero"/>')
    out.append(f'<line x1="{pad_l}" x2="{w - pad_r}" y1="{Y(buffer):.1f}" y2="{Y(buffer):.1f}" class="buffer"/>')
    out.append(f'<text x="{w - pad_r}" y="{Y(buffer) - 5:.1f}" class="lbl r buf">Mức an toàn {fmt.vnd(buffer)}</text>')
    out.append(f'<polyline points="{pts}" class="line"/>')
    for x in weeks:
        cls = "pt neg" if x["B"] < 0 else ("pt low" if x["B"] < buffer else "pt")
        out.append(f'<circle cx="{X(x["tuan"]):.1f}" cy="{Y(x["B"]):.1f}" r="3.2" class="{cls}"><title>Tuần {x["tuan"]} ({x["start"]}): '
                   f'thu {fmt.vnd(x["thu"])}, chi {fmt.vnd(x["chi"])}, số dư {fmt.vnd(x["B"])}</title></circle>')
    for t in (1, 4, 8, 13, 17, 21, 26):
        out.append(f'<text x="{X(t):.1f}" y="{h - 12}" class="lbl c">T{t}</text>')
    out.append("</svg>")
    return "".join(out)


def flows_chart(weeks, w=860, h=170):
    pad_l, pad_r, pad_t, pad_b = 70, 20, 10, 26
    m = max(max(x["thu"], x["chi"]) for x in weeks) or 1
    bw = (w - pad_l - pad_r) / len(weeks)
    Y = lambda v: pad_t + (1 - v / m) * (h - pad_t - pad_b)
    out = [f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="Thu chi theo tuần">']
    for i, x in enumerate(weeks):
        x0 = pad_l + i * bw
        out.append(f'<rect x="{x0 + 1:.1f}" y="{Y(x["thu"]):.1f}" width="{bw / 2 - 1.5:.1f}" height="{Y(0) - Y(x["thu"]):.1f}" class="in"><title>Tuần {x["tuan"]} thu {fmt.vnd(x["thu"])}</title></rect>')
        out.append(f'<rect x="{x0 + bw / 2:.1f}" y="{Y(x["chi"]):.1f}" width="{bw / 2 - 1.5:.1f}" height="{Y(0) - Y(x["chi"]):.1f}" class="out"><title>Tuần {x["tuan"]} chi {fmt.vnd(x["chi"])}</title></rect>')
    out.append(f'<text x="{pad_l - 6}" y="{Y(m) + 8:.1f}" class="lbl r">{fmt.vnd(m)}</text>')
    for t in (1, 4, 8, 13, 17, 21, 26):
        out.append(f'<text x="{pad_l + (t - 0.5) * bw:.1f}" y="{h - 8}" class="lbl c">T{t}</text>')
    out.append("</svg>")
    return "".join(out)
