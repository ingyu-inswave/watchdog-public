"""pulse_view — 처리 중 줄의 출력 칸, ⋯ 의 「처리 중 합계」, 값 표의 두 줄(이슈 #20699).

값은 `outpulse.entry` 가 낸 dict 그대로 받고 여기는 글과 html 만 짓는다. 문장은 `said` 한 곳에만 있다 — 처음 그린 목록과 5초마다
고쳐 쓰는 `/issues/pulse` 가 같은 함수를 불러야 두 글이 안 갈린다. `outpulse` 를 import 하지 않는다(그쪽이 이 모듈을 부른다).

`now` 는 모두 epoch 초다. 모르는 값은 None 이고 0 으로 적지 않는다. 클래스는 칸 `wf-tk`, 합계 `wf-tka`, 그 안은 모두 `wtk-…` 다
(CSS 는 `web/shell.css` 「진행 중 줄의 출력 칸」)."""
import math

import ui

ROW_FULL = 7000         # 줄의 막대가 꽉 차는 1분 출력
TOTAL_FULL = 20000      # ⋯ 의 「처리 중 합계」 막대가 꽉 차는 1분 출력 — 여러 세션이 겹쳐 줄의 자보다 크다
FLOOR = 12              # %. 출력이 있던 분은 아무리 적어도 이만큼 선다


# ── 수와 시간의 꼴 ──
# 반올림은 정수로 한다 — 화면 스크립트가 같은 셈을 하는데 두 언어의 소수 반올림은 딱 절반인 값에서 갈린다.

def unit(n) -> str:
    """950 · 8.7K · 129.2K · 1.20M — 회차, 합계, 「+N」. 소수를 남겨 새 출력마다 숫자가 움직여 보인다."""
    n = int(n)
    if n < 1000:
        return str(n)
    if n < 999_950:                             # 이 위는 소수 한 자리로 「1000.0K」가 된다
        t = (n + 50) // 100
        return f"{t // 10}.{t % 10}K"
    h = (n + 5000) // 10_000
    return f"{h // 100}.{h % 100:02d}M"


def short(n) -> str:
    """8.7K · 182K · 1.2M — 이슈 합. 견주는 값이라 1만부터 소수가 없다."""
    n = int(n)
    if n < 9950:
        return unit(n)
    k = (n + 500) // 1000
    if k < 1000:
        return f"{k}K"
    t = (n + 50_000) // 100_000
    return f"{t // 10}.{t % 10}M"


def dur(sec) -> str:
    """45초 · 4분 · 2시간 — 큰 단위 하나만."""
    s = max(0, int(sec))
    return f"{s}초" if s < 60 else f"{s // 60}분" if s < 3600 else f"{s // 3600}시간"


def mins(m) -> str:
    """36분 · 1시간 57분, 10시간부터는 시간만."""
    h, r = divmod(max(0, int(m)), 60)
    if not h:
        return f"{r}분"
    return f"{h}시간 {r}분" if r and h < 10 else f"{h}시간"


def _exact(sec):
    m, s = divmod(max(0, int(sec)), 60)
    return " ".join(x for x in (f"{m}분" if m else "", f"{s}초" if s or not m else "") if x)


def height(v, full) -> int:
    """막대 높이(%). 제곱근이라 적은 출력도 보인다."""
    return 0 if v <= 0 else max(FLOOR, min(100, int(math.sqrt(v / full) * 100 + 0.5)))


# ── 문장 ──

def _state(e, now):
    """(데스크톱 글, 폰 글, 올림 글 앞에 설 글, 값 표에 덧댈 글) — 평소와 다른 줄의 형편. 평소면 모두 빈 글이다. 앞의 둘은 html 이다.

    게이트 단계 이름은 `wtk-g` 로 싼다. 「plugin-edgesquare」처럼 긴 이름이 오면 이름만 줄어야 끝에 선 %와 늦은 시간이 안 잘린다."""
    k, at, g = e["wait"]["k"], e["wait"]["at"], e["gate"]
    if k == "tool":
        d = dur(now - at)
        return f"명령 {d}째", f"명령 {d}", f"명령 {d}째", f"명령 {d}째"
    if k == "quiet":
        t = f"{dur(now - at)}째 출력 없음"
        return f"<b>{t}</b>", f"<b>{t}</b>", t, ""      # 마지막 응답이 이미 하는 말이라 값 표에 되풀이하지 않는다
    if k != "gate":
        return "", "", "", ""
    step = f"{g['idx']}/{g['total']}"
    much = f"{dur(g['late_s'])} 늦음" if g["late_s"] else f"{g['pct']}%" if g["pct"] is not None else ""
    tip = f"{g['stage']} — 단계 {g['total']}개 가운데 {g['idx']}번째"
    if g["elapsed_s"] is not None and g["normal_s"]:
        tip += f". {_exact(g['elapsed_s'])} 지났고 보통 {_exact(g['normal_s'])} 걸린다"
    return (f'<span class="wtk-g">{ui.esc(g["stage"])}</span> {step}' + (f" · <b>{much}</b>" if much else ""), f"<b>{much}</b>" if much else step, tip,
            f"{g['stage']} {step}" + (f" · {much}" if much else ""))


def _shares(e):
    """(이번 회차 글, 이슈 전체 글) — 끝자리까지. 토큰을 모르면 시간만 적고, 둘 다 모르면 빈 글이다."""
    run = mins(e["run"]) if e["run"] is not None else ""
    irun = mins(e["irun"]) if e["irun"] is not None else ""
    mine = " · ".join(x for x in (f"{e['round']:,}토큰" if e["round"] is not None else "", run) if x)
    whole = " · ".join(x for x in (f"{e['issue']:,}토큰{' 이상' if e['missing'] else ''}" if e["issue"] is not None else "", irun) if x)
    return mine, f"이슈 전체 {whole}" if whole else ""


def said(e, now) -> dict:
    """줄 하나의 글 모두. `sub`(데스크톱 아랫줄)와 `subm`(폰의 숫자 자리)은 html 이고 나머지는 이스케이프하지 않은 글이다.

    run 회차의 진행 시간 · tip 올림 글이자 읽기 이름 · vt 값 표 「출력 토큰」 · vtlast 값 표 「마지막 응답」 · cls 막대 상자에 더할 클래스.
    형편은 올림 글 앞에도 적는다 — 칸이 `role="img"` 라 안의 글은 읽히지 않는다."""
    sub, subm, state, doing = _state(e, now)
    mine, whole = _shares(e)
    last = f"{dur(now - e['last'])} 전" if e["last"] is not None else ""
    if not sub and e["round"] is not None:
        sub = " ".join(x for x in (short(e["issue"]) if e["issue"] is not None else "", mins(e["irun"]) if e["irun"] is not None else "") if x)
        sub = f"이슈 {sub}" if sub else ""
    tail = " · ".join(x for x in (whole or (f"이번 회차 {mine}" if mine else ""), f"마지막 응답 {last}" if last else "") if x)
    tip = " / ".join(x for x in (state, f"이번 회차 {mine}" if whole and mine else "", tail) if x)
    return {"run": mins(e["run"]) if e["run"] is not None else "", "sub": sub, "subm": subm, "tip": tip,
            "vt": " / ".join(x for x in (mine, whole) if x) if e["round"] is not None else "",
            "vtlast": " · ".join(x for x in (last, doing) if x) if last else "",
            "cls": "gate" if e["gate"] else ""}


# ── html ──

def _bars(e):
    g = e["gate"]
    if g:
        done = 100 if g["late_s"] or g["pct"] is None else g["pct"]      # 보통을 모르면 도는 단계라는 것만 칠한다. 0 은 안 시작한 꼴이다
        segs = {"done": '<i class="full"></i>', "run": f'<i><em style="width:{done}%"></em></i>'}
        return f'<span class="wtk-bars gate">{"".join(segs.get(s, "<i></i>") for s in g["segs"])}</span>'
    return _minutes(e["bars"], ROW_FULL, e["live"]) if e["bars"] else ""


def _minutes(bars, full, live):
    marks = [""] * (len(bars) - 1) + [' class="now"' if live else ""]
    return ('<span class="wtk-bars">'
            + "".join(f'<i><em{m} style="height:{height(v, full)}%"></em></i>' for v, m in zip(bars, marks)) + "</span>")


def cell(e, now, *, slim=False) -> str:
    """줄의 칸. 화면 스크립트가 이 클래스와 `data-` 이름으로 찾아 고친다. 토큰을 모르면 막대도 숫자도 없이 진행 시간만 선다.
    slim: 작업 목록의 칸(이슈 #20762) — 막대와 「34.7K 토큰」뿐이다. 진행 시간은 행의 첫 칸이 말하고 나머지는 올림 글과 값 표에 있다. 토큰을 모르는
    동안에도 빈 칸은 선다 — 알게 되면 화면 스크립트가 거기에 채운다."""
    s = said(e, now)
    tip = ui.esc(s["tip"])
    num = f"<b>{unit(e['round'])}</b> " if e["round"] is not None else ""
    head = (f'<span class="wf-tk{" slim" if slim else ""}" data-tk="{ui.esc(e["key"])}" data-n="{"" if e["round"] is None else e["round"]}" data-k="{e["wait"]["k"]}"'
            f' role="img" aria-label="{tip}" title="{tip}">{_bars(e)}')
    if slim:
        return head + f'<span class="wtk-num">{num + "토큰" if num else ""}</span></span>'
    return (head + f'<span class="wtk-num">{num}<span class="wtk-run">{s["run"]}</span></span>'
            f'<span class="wtk-sub"><span class="wtk-d">{s["sub"]}</span><span class="wtk-m">{s["subm"]}</span></span><i class="wtk-plus"></i></span>')


def total(rows):
    """⋯ 의 「처리 중 합계」 — 받은 줄들의 이번 회차 출력과 최근 10분을 그대로 더한다. 토큰을 아는 줄이 없으면 숨은 채 선다. 도는 이슈가 생기면
    web/outpulse.js 가 켠다."""
    got = [r["tk"] for r in rows if r.get("tk") and r["tk"]["round"] is not None]
    n, bars = sum(e["round"] for e in got), [sum(x) for x in zip(*(e["bars"] for e in got))] or [0] * 10
    tip = f"처리 중 {len(got)}개 줄의 이번 회차 출력 합 {n:,}토큰 · 최근 10분 {sum(bars):,}토큰"
    return (f'<div class="wf-tka" data-tka data-n="{n}" title="{tip}"{"" if got else " hidden"}><span>처리 중 합계</span>'
            f'{_minutes(bars, TOTAL_FULL, any(e["live"] for e in got))}<span><b>{unit(n)}</b> 토큰</span></div>')


def table(e, now) -> dict:
    """값 표의 두 줄 `{"out", "outlast"}` — 감싼 `data-tkv`·`data-tkl` 로 화면 스크립트가 열린 시트와 판의 글도 고친다. 모르는 줄은 빈 글."""
    s, key = said(e, now), ui.esc(e["key"])
    return {k: f'<span {at}="{key}">{ui.esc(s[src])}</span>' if s[src] else ""
            for k, at, src in (("out", "data-tkv", "vt"), ("outlast", "data-tkl", "vtlast"))}
