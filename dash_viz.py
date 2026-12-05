"""대시보드 그림 — 행의 막대 칸·판의 큰 그림·같은 요일 그림·한도 막대를 인라인 SVG 로(이슈 #2386 판 2).

시안 r3 `src/page.js` 의 `spark`·`bigChart`·`sameChart`·`meter` 를 옮겼다. 크기와 꼴은 시안 그대로이고 `viewBox` 로
칸 폭에 맞춘다 — 행 막대는 160×24 를 CSS 가 144·112·72px 로 늘이고(`preserveAspectRatio="none"`), 판 그림은 448 폭을
판 폭에 맞춰 줄인다. 색은 토큰 이름만 쓴다(`--bar`·`--bar-old`·`--bar-same`·`--band`·`--band-edge`, 결정 5절 —
차트 파생 넷은 `web/dashboard.css` 가 든다).

막대 꼴(판단 46): 맨 오른쪽(지난 24시간)만 `--bar`, 같은 요일(창 7·14)은 하루 횟수에서만 `--bar-same`, 평소에서 뺀 날은
속 빈 막대, 기록·건이 없는 날(None)은 바닥 점선(0 과 다르다), 0 은 1px 막대. 띠(평소 범위)는 옅은 면 + 위아래 가장자리 선.

`m` 은 `dash_judge.metric` 결과(kind·v·band·med·excluded, 하루 횟수면 same·same_rng). `windows` 는 `dash_model.build` 의
창 0~14(`{"i","s","e"}`), `same_windows` 는 창 7·14·21·28. 축·툴팁 글은 모형의 글 함수가 정한다(`u` 는 하루 횟수 단위).
"""
from datetime import datetime

import dash_model
import ui
from dash_judge import MIN_N

SAME_IN15 = (7, 14)          # 15일 막대 안의 같은 요일 창
_DOW = "월화수목금토일"


def _f(x):
    return f"{x:.1f}"


def _md(s):
    return s[5:10] if s else ""


def _hm(s):
    return s[11:16] if s else ""


def _dow(s):
    return _DOW[datetime.strptime(s[:10], "%Y-%m-%d").weekday()] if s else ""


def _fmt(m, x, u):
    return dash_model.fmt_value(m, x, u)


def _fill(oi, same):
    if oi == 0:
        return "--bar"
    return "--bar-same" if same and oi in SAME_IN15 else "--bar-old"


def _bars(m, s, *, x0, w, h, t, gap, same, top, tip=None):
    """막대 줄 — `s` 는 옛 날부터(왼쪽이 옛 날). `top` 은 그림의 최댓값."""
    n = len(s)
    bw = (w - gap * (n - 1)) / n
    ex = set(m.get("excluded") or ())
    out = ""
    for i, v in enumerate(s):
        x, oi = x0 + i * (bw + gap), n - 1 - i
        title = f"<title>{ui.esc(tip(oi, v))}</title>" if tip else ""
        if v is None:
            out += (f'<line x1="{_f(x)}" y1="{_f(t + h - 1)}" x2="{_f(x + bw)}" y2="{_f(t + h - 1)}" stroke="var(--muted)" '
                    f'stroke-dasharray="2 2" vector-effect="non-scaling-stroke">{title}</line>')
            continue
        bh = max(1, v / top * h)
        if oi in ex:
            out += (f'<rect x="{_f(x + 0.5)}" y="{_f(t + h - bh + 0.5)}" width="{_f(max(1, bw - 1))}" '
                    f'height="{_f(max(0.5, bh - 1))}" fill="none" stroke="var(--bar-old)" '
                    f'vector-effect="non-scaling-stroke">{title}</rect>')
        else:
            out += (f'<rect x="{_f(x)}" y="{_f(t + h - bh)}" width="{_f(bw)}" height="{_f(bh)}" '
                    f'fill="var({_fill(oi, same)})">{title}</rect>')
    return out


def _band_rect(band, x0, w, y):
    if not band:
        return ""
    return (f'<rect x="{x0}" y="{_f(y(band[1]))}" width="{w}" height="{_f(max(1, y(band[0]) - y(band[1])))}" '
            f'fill="var(--band)"/>')


def _band_edges(band, x0, x1, y, clamp=None):
    if not band:
        return ""
    out = ""
    for b in (band[0], band[1]):
        yy = clamp(y(b)) if clamp else y(b)
        out += (f'<line x1="{x0}" y1="{_f(yy)}" x2="{x1}" y2="{_f(yy)}" stroke="var(--band-edge)" stroke-width="1" '
                f'vector-effect="non-scaling-stroke"/>')
    return out


def _top(*vals):
    return max([1e-9] + [v or 0 for v in vals])


def spark(m, same, label):
    """행의 막대 칸 — 지난 15일 막대 위에 띠. 160×24 를 CSS 가 칸 폭으로 늘인다."""
    s = list(reversed(m["v"]))
    w, h = 160, 24
    band = m.get("band")
    top = _top(*s, band[1] if band else 0)

    def y(v):
        return h - v / top * h

    body = (_band_rect(band, 0, w, y) + _bars(m, s, x0=0, w=w, h=h, t=0, gap=2, same=same, top=top)
            + _band_edges(band, 0, w, y, lambda v: min(h - 0.5, max(0.5, v))))
    return (f'<svg class="db-sp" viewBox="0 0 {w} {h}" preserveAspectRatio="none" role="img" '
            f'aria-label="{ui.esc(label)}">{body}</svg>')


def meter(pct, even_pct, stale):
    """한도 막대(판단 30) — 채운 막대 = 쓴 %, 점선 = 고르게 쓰면 지금 있을 자리, 굵은 눈금 = 80% 문턱.
    못 읽었으면 막대를 `--control-border` 로 흐리게(판단 33)."""
    w, h, y, bh = 160, 24, 8, 8
    fill = "--control-border" if stale else "--warn" if pct >= 80 else "--bar"
    label = (f"{pct}% 사용" + (f", 고르게 쓰면 {dash_model._jsround(even_pct)}%" if even_pct is not None else "")
             + ", 문턱 80%" + (", 지난 값" if stale else ""))
    even = (f'<line x1="{_f(w * even_pct / 100)}" y1="2" x2="{_f(w * even_pct / 100)}" y2="22" stroke="var(--text)" '
            f'stroke-dasharray="3 2" vector-effect="non-scaling-stroke"/>') if even_pct is not None else ""
    return (f'<svg class="db-sp" viewBox="0 0 {w} {h}" preserveAspectRatio="none" role="img" aria-label="{ui.esc(label)}">'
            f'<rect x="0" y="{y}" width="{w}" height="{bh}" rx="4" fill="var(--surface-2)"/>'
            f'<rect x="0" y="{y}" width="{_f(w * min(max(pct, 0), 100) / 100)}" height="{bh}" rx="4" fill="var({fill})"/>'
            f'<rect x="{_f(w * 0.8 - 1)}" y="4" width="2" height="16" fill="var(--muted)"/>{even}</svg>')


def big_chart(m, windows, *, u="", label="", same=None):
    """판의 지난 15일 그림(448×136) — 띠 · 중앙값 점선 · 왼쪽 축 글(최댓값 · 띠 두 끝) · 아래 날짜(판단 42).
    띠가 없는 지표(`band` None — 장비 「일의 양」)는 띠 없이 중앙값 점선만. 같은 요일 막대 색은 하루 횟수만(`same` 기본)."""
    s = list(reversed(m["v"]))
    n = len(s)
    w, h, left, bottom, top_pad = 448, 136, 48, 20, 8
    cw, ch = w - left - 4, h - bottom - top_pad
    band, base = m.get("band"), m.get("med")
    top = _top(*s, band[1] if band else 0, base or 0)
    same = m["kind"] == "count" if same is None else same
    ex = set(m.get("excluded") or ())

    def y(v):
        return top_pad + ch - v / top * ch

    def tip(oi, v):
        wi = windows[oi]
        return (f"{_md(wi['s'])}({_dow(wi['s'])}) {_hm(wi['s'])} ~ {_md(wi['e'])}({_dow(wi['e'])}) {_hm(wi['e'])} · "
                + ("건·기록 없음" if v is None else _fmt(m, v, u))
                + (f" · 건 {MIN_N}개 미만이라 평소에서 뺌" if oi in ex else ""))

    bw = (cw - 4 * (n - 1)) / n
    body = (_band_rect(band, left, cw, y)
            + f'<line x1="{left}" y1="{top_pad + ch}" x2="{w - 4}" y2="{top_pad + ch}" stroke="var(--border)"/>'
            + _bars(m, s, x0=left, w=cw, h=ch, t=top_pad, gap=4, same=same, top=top, tip=tip))
    for i in range(n):
        oi, x = n - 1 - i, left + i * (bw + 4)
        if i % 7 == 0 or oi == 0:
            body += (f'<text x="{_f(x + bw if oi == 0 else x + bw / 2)}" y="{h - 4}" font-size="12" '
                     f'text-anchor="{"end" if oi == 0 else "middle"}" fill="var(--muted)">'
                     f'{"지난 24시간" if oi == 0 else ui.esc(_md(windows[oi]["e"]))}</text>')
    labels = [(top, _fmt(m, top, u))] if top > 1e-9 else []      # 값이 모두 비면 최댓값 글은 거짓이다
    if band:
        body += _band_edges(band, left, w - 4, y)
        labels += [(band[1], _fmt(m, band[1], u)), (band[0], _fmt(m, band[0], u))]
    if base is not None:
        body += (f'<line x1="{left}" y1="{_f(y(base))}" x2="{w - 4}" y2="{_f(y(base))}" stroke="var(--text)" '
                 f'stroke-dasharray="4 4"/>')
    placed = []
    for v, t in labels:
        yy = min(top_pad + ch, max(top_pad + 8, y(v) + 4))
        if any(abs(p - yy) < 14 for p in placed):
            continue
        placed.append(yy)
        body += f'<text x="0" y="{_f(yy)}" font-size="12" fill="var(--muted)">{ui.esc(t)}</text>'
    return f'<svg class="db-chart" viewBox="0 0 {w} {h}" role="img" aria-label="{ui.esc(label)}">{body}</svg>'


def same_chart(m, same_windows, windows, *, u="", label=""):
    """판의 같은 요일 그림(448×112, 판단 45) — 같은 요일 창 넷(오래된 것부터) + 지난 24시간 막대, 띠는 넷의 범위."""
    by_i = {x["i"]: x for x in same_windows}
    pts = [{"v": x["v"], "w": by_i.get(x["i"]), "last": False} for x in reversed(m["same"])]
    pts.append({"v": m["v"][0], "w": windows[0], "last": True})
    w, h, left, bottom, top_pad, gap = 448, 112, 48, 20, 8, 24
    cw, ch, n = w - left - 4, h - bottom - top_pad, len(pts)
    bw = (cw - gap * (n - 1)) / n
    top = _top(*(p["v"] for p in pts))
    rg = m.get("same_rng")

    def y(v):
        return top_pad + ch - v / top * ch

    body = (_band_rect(rg, left, cw, y) + _band_edges(rg, left, w - 4, y)
            + f'<line x1="{left}" y1="{top_pad + ch}" x2="{w - 4}" y2="{top_pad + ch}" stroke="var(--border)"/>')
    for i, p in enumerate(pts):
        x, wi = left + i * (bw + gap), p["w"] or {}
        if p["v"] is None:
            body += (f'<line x1="{_f(x)}" y1="{top_pad + ch - 1}" x2="{_f(x + bw)}" y2="{top_pad + ch - 1}" '
                     f'stroke="var(--muted)" stroke-dasharray="2 2"><title>기록 없음</title></line>')
        else:
            bh = max(1, p["v"] / top * ch)
            tip = f"{_md(wi.get('s'))} {_hm(wi.get('s'))} ~ {_md(wi.get('e'))} {_hm(wi.get('e'))} · {_fmt(m, p['v'], u)}"
            body += (f'<rect x="{_f(x)}" y="{_f(top_pad + ch - bh)}" width="{_f(bw)}" height="{_f(bh)}" '
                     f'fill="var({"--bar" if p["last"] else "--bar-same"})"><title>{ui.esc(tip)}</title></rect>')
        body += (f'<text x="{_f(x + bw / 2)}" y="{h - 4}" font-size="12" text-anchor="middle" fill="var(--muted)">'
                 f'{"지난 24시간" if p["last"] else ui.esc(_md(wi.get("s")))}</text>')
    if top > 1e-9:
        body += f'<text x="0" y="{top_pad + 8}" font-size="12" fill="var(--muted)">{ui.esc(_fmt(m, top, u))}</text>'
    return f'<svg class="db-chart db-sm" viewBox="0 0 {w} {h}" role="img" aria-label="{ui.esc(label)}">{body}</svg>'
