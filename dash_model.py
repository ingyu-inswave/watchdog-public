"""대시보드 모형 — 절·행·「살펴볼 것」을 dict 로 짠다(이슈 #2386 판 1).

`dash_collect.collect` 가 센 날것과 `dash_judge` 의 판정을 받아 화면(판 2)이 그대로 그릴 절·행을 낸다. `build` 는
인자만 보고 짓는다 — 파일·설정·DB 를 읽지 않는다(장비 이름과 저장소 이름은 호출 쪽이 넘긴다). 행 이름·꼬리·판 글은
시안 r3 `src/page.js` `model()` 의 같은 행을 옮겼다(계정 절은 개인 플러그인 조각이 같은 꼴로 낸다, 판 3).

판정은 반올림 전 값으로 하고, 화면 글(값·평소 범위·꼬리)만 소수 한 자리로 줄인다(결정 판단 53). 표시 자릿수는 시안
`fmtMin`·`fmtPct`·`diffTxt` 를 옮긴 `fmt_min`·`fmt_pct`·`fmt_diff` 가 정한다.

행 dict: key, name, cx(이름 꼬리), value, usual, verdict(urgent|err|warn|above|below|ok|nocmp), tail(판정 낱말 뒤
꼬리), metric(`dash_judge.metric` 결과 또는 None), hero(지금 값 행), stale(지난 값), sheet(판 글).
절 dict: key, name, short, sub, viz_head, rows, gaps[(이름, 까닭)], err(못 읽음 줄), err_btn((글, 주소) — 못 읽음 줄의
「다시 읽기」, 빈 꼴이면 갈 곳), empty(빈 꼴 문장), note, src_time((이름, "HH:MM") | None), hidden(빈 꼴이 몸통에서
뺀 주의 이상 행 — 그리지 않고 「살펴볼 것」·절 머리에만 센다. 조각 절은 없어도 된다).
주소: `go`·`err_btn` 의 주소는 접두 없는 콘솔 경로이고 렌더가 `ui.addr` 를 씌운다. `list_html` 안 링크는 이미 씌웠다.
"""
import math
from datetime import datetime, timedelta

import retract
import ui
from dash_collect import q
from dash_judge import (COUNT_FLOOR, MIN_N, QUEUE_FLOOR_MIN, RANK, RATE_FLOOR, REPEAT_MIN, USUAL, floor_of, metric,
                        median, queue_verdict, repeat_jobs, session_counts, session_verdict, win_value)

# 판정 → (아이콘, 낱말). 아이콘 이름은 판 2 의 아이콘 폰트 스캔이 이 표를 읽는다
VERDICT = {"urgent": ("priority_high", "급함"), "err": ("history", "확인 못 함"), "warn": ("warning", "주의"),
           "above": ("trending_up", "범위 위"), "below": ("trending_down", "범위 아래"),
           "ok": ("check_circle", "정상"), "nocmp": ("remove", "비교 없음")}
LOADING_ICON = "progress_activity"
MACHINES = (("tower", "local", "이 머신"), ("remote", "remote", "원격 게이트"), ("laptop", "laptop", "노트북"))
TRACKER_SECS = ("merge", "sess", "mach", "batch")
_POS = {"above": "범위 위", "below": "범위 아래", "in": "범위 안"}
_FMT = "%Y-%m-%dT%H:%M:%S"


# ── 표시 자릿수(시안 page.js 를 옮김) ───────────────────────────────────
def _jsround(x):
    """JS `Math.round` — 반은 올린다(파이썬 `round` 는 짝수로 간다)."""
    return math.floor(x + 0.5)


def _scaled(x, d, cut=_jsround):
    """x 를 소수 d 자리로 자른 값 — 판정 쪽 비교(`_r1`)와 글(`fmt_diff`)이 함께 쓴다. 곱한 값을 먼저 다듬는다:
    4.95 가 뺄셈 끝에 4.9499… 로 떨어지면 한쪽만 다듬을 때 비교와 글이 갈려 「+5%p · 문턱 5%p 안」이 선다."""
    p = 10 ** d
    return cut(round(x * p, 9)) / p


def _r1(x):
    return _scaled(x, 1)


def _plain(x):
    v = _r1(x)
    return str(int(v)) if v == int(v) else str(v)


def _loc(x):
    v = _r1(x)
    return f"{int(v):,}" if v == int(v) else f"{v:,.1f}"


def fmt_min(m):
    if m is None:
        return "건 없음"
    if m < 1:
        return f"{max(1, _jsround(m * 60))}초"
    if m < 10:
        return f"{_plain(m)}분"
    if m < 60:
        return f"{_jsround(m)}분"
    h, r = int(m // 60), _jsround(m - (m // 60) * 60)
    if r == 60:
        h, r = h + 1, 0
    return f"{h}시간" + (f" {r}분" if r else "")


def fmt_pct(p):
    return "건 없음" if p is None else f"{_plain(p)}%"


def fmt_diff(kind, x, u="", down=False, nd=1):
    """범위와의 차이·문턱 — 소수 `nd` 자리(기본 한 자리, 판단 53. 초 글은 `nd - 1` 자리). `down` 이면 내려 자른다 —
    문턱 안의 차이가 반올림으로 문턱과 같아 보이면(「+5%p · 문턱 5%p 안」) 화면 숫자가 판정과 어긋난다."""
    if x is None:
        return ""
    cut = math.floor if down else _jsround

    def txt(y, d):
        v = _scaled(y, d, cut)
        return f"{v:.{d}f}".rstrip("0").rstrip(".") if d else str(int(v))

    if kind == "time" and x < 1:
        return f"{txt(x * 60, nd - 1)}초"
    t = txt(x, nd)
    return f"{t}분" if kind == "time" else f"{t}%p" if kind == "rate" else f"{t}{u}"


def fmt_value(m, x, u):
    """지표 값 글 — 한 건 시간은 `fmt_min`, 비율은 `fmt_pct`, 횟수는 천 단위 쉼표 + 단위 `u`(None 은 「기록 없음」).
    판 그림의 축·툴팁(`dash_viz`)과 조각 절(판 3)이 같은 글을 쓰게 공개한다."""
    if m["kind"] == "time":
        return fmt_min(x)
    if m["kind"] == "rate":
        return fmt_pct(x)
    return "기록 없음" if x is None else _loc(x) + u


_fv = fmt_value     # 모듈 안 옛 이름


def _cnt(x, unit):
    """건수 글 — None(기록 시작 전, 결정 6.7)은 0 이 아니라 「기록 없음」."""
    return "기록 없음" if x is None else f"{x}{unit}"


def _range(kind, lo, hi, u):
    if kind == "count":
        return f"{_plain(lo)}~{_plain(hi)}{u}"
    if kind == "rate":
        return f"{_plain(lo)}~{_plain(hi)}%"
    a, b = fmt_min(lo), fmt_min(hi)
    for unit in ("분", "초"):
        if a.endswith(unit) and b.endswith(unit) and a[:-1].replace(".", "").isdigit() and b[:-1].replace(".", "").isdigit():
            return f"{a[:-1]}~{b}"
    return f"{a}~{b}"


def _band(m, u):
    return _range(m["kind"], m["band"][0], m["band"][1], u) if m["band"] else "표본 적음"


def _same_list(m, u):
    return "·".join("기록 없음" if x["v"] is None else _plain(x["v"]) for x in reversed(m["same"])) + u


def _exc_floor(m, u):
    """(범위와의 차이 글, 문턱 글) — 같은 줄에 나란히 서는 둘을 함께 짓는다.

    차이가 문턱 안인데 반올림하면 문턱 글과 같거나 커지는 때만 차이를 내려 자른다(4.97 → 4.9, 문턱 5). 늘 내려 자르면
    0.08%p 가 「범위 위 +0%p」가 된다. 내려 잘라도 문턱 글과 같으면(차이 2.31분 · 문턱 2.34분 → 둘 다 「2.3분」 — 시간
    문턱은 임의 소수다) 둘 다 소수 둘째 자리까지 쓴다(차이는 내려 자르고 문턱은 반올림)."""
    k, x, f = m["kind"], m["excess"], m["floor"]
    ft = fmt_diff(k, f, u)
    if x is None or x >= f or _r1(x) < _r1(f):
        return fmt_diff(k, x, u), ft
    xt = fmt_diff(k, x, u, down=True)
    if xt != ft:
        return xt, ft
    return fmt_diff(k, x, u, down=True, nd=2), fmt_diff(k, f, u, nd=2)


def _exc(m, u):
    return _exc_floor(m, u)[0]


def _floor(m, u):
    return _exc_floor(m, u)[1]


def _signed(m, u):
    return ("+" if m["pos"] == "above" else "−") + _exc(m, u)


def _ratio(x):
    if x is None or _r1(x) == 0:
        return ""
    return f"{_jsround(x) if x >= 10 else _plain(x)}배"


def _hm(s):
    return s[11:16] if s else ""


def _rel(s):
    return f"{s[5:10]} {s[11:16]}" if s else ""


# ── 판 글 ───────────────────────────────────────────────────────────
# 판정 기준 글의 수는 `dash_judge` 머리 상수에서 낸다(문턱을 바꾸면 글도 따라간다)
_DAYS = len(USUAL)
_BAND_DEF = f"평소 범위는 앞 {_DAYS}일(24시간씩)에서 가장 높은 날 하나와 가장 낮은 날 하나를 뺀 나머지의 범위다"
_T_LO, _T_HI = floor_of("time", (0, 0)), floor_of("time", (0, float("inf")))


def rule_of(m):
    k, c, n = (m["kind"], m["bad"]), _plain(COUNT_FLOOR), MIN_N
    if k == ("count", "low"):
        return (f"평소 범위보다 {c}건 이상 적고, 지난 4주 같은 요일 가운데 가장 적은 날보다도 {c}건 이상 적으면 주의(줄어듦). "
                f"많은 쪽은 「범위 위」로만 보인다. {_BAND_DEF}")
    if k == ("count", "high"):
        return f"평소 범위보다 {c}번 이상 많고, 지난 4주 같은 요일 가운데 가장 많은 날보다도 {c}번 이상 많으면 주의(늘어남). {_BAND_DEF}"
    if k == ("time", "high"):
        return (f"평소 범위보다 문턱 이상 길면 주의(느려짐). 문턱은 범위 위 끝의 절반을 {_plain(_T_LO)}분~{_plain(_T_HI)}분 사이로 "
                f"자른 값이다(지금 {fmt_diff('time', m['floor'])}). 짧은 쪽은 「범위 아래」로만 보인다. 건이 {n}개 미만인 날은 평소에서 "
                f"빼고, 지난 24시간 건이 {n}개 미만이면 판정하지 않는다. 한 건 시간은 요일을 보지 않는다. {_BAND_DEF}")
    return (f"평소 범위보다 {_plain(RATE_FLOOR)}%p 이상 높으면 주의(높아짐). 건수가 아니라 비율로 본다. 건이 {n}개 미만인 날은 "
            f"비율이 흔들려 평소에서 빼고, 지난 24시간 건이 {n}개 미만이면 판정하지 않는다. {_BAND_DEF}")


def used_of(m):
    return (f"앞 {_DAYS}일 가운데 {m['used']}일" + (f"(건이 {MIN_N}개 미만인 날 {m['dropped']}일은 뺐다)" if m["dropped"] else "")
            + (f"(기록이 시작되기 전인 날 {m['missing']}일은 없다)" if m["missing"] else ""))


def head_of(verdict, m, u=""):
    """판 머리 둘째 줄(판정 · 왜 · 차이와 문턱) — 시안 `verdictLine`. 지표가 없는 행(지금 값)은 낱말만."""
    w = VERDICT[verdict][1]
    if m is None:
        return w
    if m["st"] == "nocmp":
        return f"{w} · {m['why']}"
    if m["st"] == "ok":
        return f"{w} · 평소 범위 안"
    if m["st"] == "warn":
        return f"{w} · {m['why']} — 범위 {'위' if m['pos'] == 'above' else '아래'}로 {_exc(m, u)}(문턱 {_floor(m, u)})"
    if m["why"] == "같은 요일 범위 안":
        return f"{w} · 평소 범위 아래지만 지난 4주 같은 요일 범위 안이라 주의 아님"
    if m["why"] == "바닥값 안":
        return f"{w} · 나쁜 쪽이지만 {_exc(m, u)} 로 문턱 {_floor(m, u)} 안이라 주의 아님"
    side = "많은·긴" if m["pos"] == "above" else "적은·짧은"
    return f"{w} · {_exc(m, u)} — {side} 쪽은 나쁜 쪽이 아니라 주의 아님"


def _nums(m, u):
    """판 숫자 칸 — 지난 24시간 · 평소 범위 · 범위와의 차이 · 평소 중앙값 · 중앙값 대비 · 같은 요일 4번 · 건수(판단 14)."""
    out = [("지난 24시간", _fv(m, m["v"][0], u)), ("평소 범위", _band(m, u))]
    if m["pos"] and m["st"] != "nocmp":
        out.append(("범위와의 차이", "범위 안" if m["pos"] == "in"
                    else f"{_signed(m, u)} · 문턱 {_floor(m, u)}"))
    out.append(("평소 중앙값", _fv(m, m["med"], u)))
    if _ratio(m["ratio"]) and m["st"] != "nocmp":
        out.append(("중앙값 대비", _ratio(m["ratio"])))
    if m["kind"] == "count":
        out.append(("같은 요일 4번", _range("count", *m["same_rng"], u) if m["same_rng"]
                    else f"기록 {m['same_n']}번뿐 — 쓰지 않음"))
    if m["n"]:
        out.append(("건수", _cnt(m["n"][0], "건")))
    return out


def _list(title, items):
    """판 안 목록 — 줄바꿈, 말줄임 없음. 갈 곳이 있는 줄은 링크다(판단 32)."""
    if not items:
        return ""
    body = ""
    for x in items:
        inner = (f'<b>{ui.esc(x["b"])}</b><span class="t">{ui.esc(x.get("t", ""))}</span>'
                 + (f'<span class="d">{ui.esc(x["d"])}</span>' if x.get("d") else ""))
        body += (f'<a class="li go" href="{ui.addr(ui.esc(x["href"]))}">{inner}{ui.icon("chevron_right")}</a>'
                 if x.get("href") else f'<div class="li">{inner}</div>')
    return (f'<div class="ct">{ui.esc(title)}</div>' if title else "") + f'<div class="dl">{body}</div>'


def _sheet(title, head, read, act, src, go, *, rule="", used="", nums=(), extra=(), list_html="", empty="", **more):
    s = {"title": title, "head": head, "read": read, "act": act, "src": src, "go": go, "rule": rule, "used": used,
         "nums": list(nums), "extra": list(extra), "list_html": list_html, "empty": empty}
    s.update(more)
    return s


# ── 행·절 ───────────────────────────────────────────────────────────
def _row(key, name, verdict, value, *, usual="", cx="", tail="", m=None, hero=False, sheet=None):
    return {"key": key, "name": name, "cx": cx, "value": value, "usual": usual, "verdict": verdict, "tail": tail,
            "metric": m, "hero": hero, "stale": False, "sheet": sheet or {}}


def _tail(m, u):
    """판정 낱말 뒤 꼬리 — 시안 `mrow` 의 데스크톱 글."""
    if m["st"] == "nocmp":
        return m["why"]
    if m["st"] == "ok":
        return "범위 안"
    if m["st"] == "warn":
        return f"{_POS[m['pos']]} {_signed(m, u)}"
    if m["why"] == "같은 요일 범위 안":
        return "같은 요일 범위 안"
    if m["why"] == "바닥값 안":
        return f"{_signed(m, u)} · 문턱 {_floor(m, u)} 안"
    return _signed(m, u)


def _mrow(key, name, m, u, *, cx=None, hero=False, title=None, read="", act="", src="", go=("머지 큐 열기", "/merge"),
          extra=(), list_html="", **more):
    if cx is None:
        cx = f"같은 요일 4번 {_same_list(m, u)}" if m["kind"] == "count" and m["same_rng"] else ""
    v = m["verdict"]
    sheet = _sheet(title or name, head_of(v, m, u), read, act, src, go, rule=rule_of(m), used=used_of(m),
                   nums=_nums(m, u), extra=extra, list_html=list_html, **more)
    return _row(key, name, v, _fv(m, m["v"][0], u), usual=_band(m, u), cx=cx, tail=_tail(m, u), m=m, hero=hero,
                sheet=sheet)


# 핵심 절 — 이름 · 짧은 이름(살펴볼 것·768 묶음 행) · 머리 옆 풀이
_SECS = {"merge": ("머지 큐", "머지", None), "sess": ("세션", "세션", None),
         "mach": ("장비", "장비", "머지 게이트 한 번 걸린 시간(빠르기)"), "batch": ("배치", "배치", None)}


def _sec(key):
    name, short, sub = _SECS[key]
    return {"key": key, "name": name, "short": short, "sub": sub, "viz_head": "지난 15일", "rows": [], "hidden": [],
            "gaps": [], "err": None, "err_btn": None, "empty": None, "note": None, "src_time": None}


def _empty(sec, msg, go):
    """빈 꼴(판단 61) — 절 몸통에는 지금 값 행과 문장만 남긴다. 주의 이상인 행은 몸통에서 빠져도 `hidden` 에 남아
    「살펴볼 것」과 절 머리에 센다(판이 그 행을 연다)."""
    sec["hidden"] = [r for r in sec["rows"] if not r["hero"] and r["verdict"] in RANK]
    sec["rows"] = [r for r in sec["rows"] if r["hero"]]
    sec["empty"], sec["err_btn"] = msg, go


def section_head(sec):
    """절 머리 — 「급함 n · 확인 못 함 n · 주의 n · 범위 밖 n · 비교 없음 n」 가운데 0 이 아닌 것만, 없으면 「모두 정상」(판단 28).
    빈 꼴이 몸통에서 뺀 주의 행(`hidden`)도 센다. 못 읽음 줄(`err`)이 있는데 지난 값 행이 없으면 그 절 하나를 「확인 못 함」에
    더한다(6.6) — 낱말은 한 번만 선다."""
    c = {}
    for r in sec["rows"] + sec.get("hidden", []):
        k = "out" if r["verdict"] in ("above", "below") else r["verdict"]
        c[k] = c.get(k, 0) + 1
    c["err"] = c.get("err", 0) + _unread(sec)
    parts = [f"{w} {c[k]}" for k, w in (("urgent", "급함"), ("err", "확인 못 함"), ("warn", "주의"), ("out", "범위 밖"),
                                         ("nocmp", "비교 없음")) if c.get(k)]
    return " · ".join(parts) if parts else "모두 정상"


def _unread(sec):
    """못 읽음 줄이 섰는데 지난 값 행이 없는 절이면 1 — 「지금 도는 세션」은 다른 출처라 지난 값 행으로 치지 않는다."""
    stale = [r for r in sec["rows"] + sec.get("hidden", []) if r.get("stale") and r["verdict"] == "err" and r["key"] != "snow"]
    return 1 if sec.get("err") and not stale else 0


# ── 지표 ────────────────────────────────────────────────────────────
def _cut(xs, wins, start):
    return [None if (start is None or w["s"] < start) else x for x, w in zip(xs, wins)]


def _time(data, per, start_key):
    """창마다 건 값 목록 → (창 값, 창 건수). 기록 시작 전 창은 둘 다 None(결정 6.7)."""
    wins, start = data["windows"], data["source_start"].get(start_key)
    xs = data["per_win"][per]
    return _cut([win_value("time", x) for x in xs], wins, start), _cut([len(x) for x in xs], wins, start)


def _rate(num, den):
    return [f / t * 100 if (t and f is not None) else None for f, t in zip(num, den)]


def _metrics(data):
    S = data["series"]
    M = {"merged": metric("count", "low", S["merged"]),
         "failed": metric("rate", "high", _rate(S["failed"], S["tot"]), S["tot"]),
         "flaky": metric("rate", "high", _rate(S["flaky"], S["tot"]),
                         [t if f is not None else None for f, t in zip(S["flaky"], S["tot"])]),
         "bfail": metric("rate", "high", _rate(S["batch_failed"], S["batch_runs"]), S["batch_runs"]),
         "brun": metric("count", "low", S["batch_runs"])}
    for k in ("wait", "gate", "total"):
        M[k] = metric("time", "high", *_time(data, k, "gate"))
    M["round"] = metric("time", "high", *_time(data, "round", "session"))
    for k in ("launched", "reports", "closed"):
        M[k] = metric("count", "low", S[k])
    for m, _, _ in MACHINES:
        v, n = _time(data, "m_" + m, "laptop" if m == "laptop" else "gate")
        M["m_" + m] = metric("time", "high", v, n)
        M["m_" + m]["count"], M["m_" + m]["count_med"] = n[:15], median(n[1:15])
    return M


def _v0(xs):
    return xs[0] if xs else None


def _quiet(data, src, *vals):
    """빈 꼴을 켜나 — 그 출처에 기록이 아예 없거나(첫 기록 없음) 창 0 값이 정말 0 일 때만. 기록이 창 0 안에서
    시작했으면(첫날 설치) 창 0 은 None 이고(결정 6.7) 행을 그대로 둔다 — 「아무 일도 없었다」 문장은 거짓이 된다."""
    return data["source_start"].get(src) is None or all(v == 0 for v in vals)


# ── 절마다 ──────────────────────────────────────────────────────────
def _merge(data, M, repo_label):
    sec = _sec("merge")
    S, items, lm = data["series"], data["queue_items"], data["last_merge"]
    qn = len(items) + (data["submission_now"] or 0)
    st, thr = queue_verdict(items, M["total"]["med"])
    old = items[0] if items else None
    if old:
        cx = f"가장 오래 기다린 것 #{old['issue_id']} {repo_label(old['repo'])} {fmt_min(old['waited_min'])} · 문턱 {_jsround(thr)}분"
    else:
        cx = f"마지막 머지 {_rel(lm['finished_at'])} #{lm['issue_id']}" if lm else ""
    qitems = [{"b": f"#{x['issue_id']} {repo_label(x['repo'])}", "t": f"{fmt_min(x['waited_min'])} 기다림",
               "d": f"{x['state']} · {_rel(x['created'])} 걸음",
               "href": f"/issues/{x['issue_id']}" if x["issue_id"] else "/merge"} for x in items]
    tail = f"가장 오래 {fmt_min(old['waited_min'])}" if old else ""
    med2 = 2 * (M["total"]["med"] or 0)
    sec["rows"].append(_row("qnow", "지금 큐", st, f"{qn}건" if qn else "비어 있음", cx=cx, tail=tail, hero=True, sheet=_sheet(
        "지금 큐", head_of(st, None) + f" · {_hm(data['now'])}", "지금 큐에 몇 건이 서 있고, 가장 오래 선 것이 얼마나 됐나",
        "쌓였고 앞 건이 오래 서 있으면 그 건을 연다", "머지 큐 기록 — 끝나지 않은 요청. 지금 값 하나라 띠를 그리지 않는다",
        ("머지 큐 열기", "/merge"),
        rule=(f"비었으면 정상. 기다리는 건 가운데 가장 오래된 것(머지 요청을 건 때부터)이 평소 한 건 걸린 시간 중앙값의 2배"
              f"(지금 {_jsround(med2)}분)와 {QUEUE_FLOOR_MIN}분 중 긴 쪽(지금 {_jsround(thr)}분)을 넘으면 주의"),
        empty="" if items else ("지금 기다리거나 도는 머지가 없다." + (f" 마지막 머지는 {_rel(lm['finished_at'])} #{lm['issue_id']}." if lm else "")),
        list_html=_list(f"기다리는 것 {len(items)}건 — 오래된 것부터", qitems))))
    f0, t0, fl0 = _v0(S["failed"]), _v0(S["tot"]), _v0(S["flaky"])
    ft = f"{f0}건 / {t0}건" if t0 is not None else ""
    sec["rows"].append(_mrow("merged", "머지됨", M["merged"], "건", read="하루에 머지가 몇 건 끝났나",
                             act="평소 범위 아래로 떨어지면 큐가 막혔거나 세션이 멈췄는지 머지 큐에서 본다",
                             src="머지 큐 기록 — 머지됨으로 끝난 때"))
    fitems = [{"b": f"#{f['issue_id']} {repo_label(f['repo'])}", "t": _rel(f["updated"]),
               "d": (f["detail"] or "").split("\n")[0], "href": f"/issues/{f['issue_id']}"} for f in data["merge_failed_24h"]]
    sec["rows"].append(_mrow("failed", "실패율", M["failed"], "", cx=ft, title="머지 실패율", read="머지 게이트에서 몇 %가 떨어졌나",
                             act="같은 이슈가 되풀이 떨어졌으면 그 이슈를 연다. 대부분 세션이 고쳐 다시 건다",
                             src="머지 큐 기록 — 실패로 끝난 때", extra=[("실패", f"{f0} / {t0}건")] if t0 is not None else [],
                             list_html=_list(f"지난 24시간 실패 {len(fitems)}건 — 누르면 그 이슈", fitems)))
    RP = data["merge_repo_24h"]
    ritems = [{"b": f"{repo_label(k)} {RP[k]['n']}건 — {fmt_min(RP[k]['wait_min'])}",
               "t": "평소 없음" if RP[k]["wait_usual"] is None else f"앞 14일 {RP[k]['n_usual']}건의 중앙값 {fmt_min(RP[k]['wait_usual'])}",
               "d": (f"앞 14일 머지가 {RP[k]['n_usual']}건뿐이라 평소가 얇다 — 이 저장소의 첫 머지 요청 {(RP[k]['first'] or '')[5:10]}"
                     if RP[k]["thin"] else "")}
              for k in sorted(RP, key=lambda k: -(RP[k]["wait_min"] or 0))]
    w, g = M["wait"], M["gate"]
    sec["rows"].append(_mrow("wait", "기다림", w, "", cx=f"걸고 게이트가 시작될 때까지 · {_cnt(w['n'][0], '건의 중앙값')}",
                             title="머지 기다림", read="머지를 걸고 게이트가 시작될 때까지 줄에서 얼마나 섰나 — 저장소별",
                             act="한 저장소만 길면 그 저장소 게이트 자리가 하나뿐인지, 한 번에 몰아 걸었는지 머지 큐에서 본다",
                             src="머지 큐 기록 — 건 때부터 게이트 시작까지", list_html=_list("저장소별 — 지난 24시간", ritems)))
    sec["rows"].append(_mrow("gate", "게이트", g, "", cx=f"시험이 돈 시간 · {_cnt(g['n'][0], '건의 중앙값')}", title="게이트 걸린 시간",
                             read="시험이 느려졌나 — 한 건의 게이트 시작부터 끝까지 중앙값",
                             act="늘었으면 머지 큐의 단계 막대에서 느린 단계를 찾는다", src="머지 큐 기록 — 게이트 시작·끝(건너뛴 게이트 뺌)"))
    sec["rows"].append(_mrow("total", "한 건 걸린 시간", M["total"], "",
                             cx=f"기다림 {fmt_min(w['v'][0])} + 게이트 {fmt_min(g['v'][0])} · 걸고 끝날 때까지",
                             read="머지를 걸고 끝날 때까지 얼마나 걸렸나(기다림 + 게이트 + 올리기)",
                             act="기다림이 크면 순서·장비를, 게이트가 크면 시험을 본다", src="머지 큐 기록 — 건 때부터 끝난 때까지",
                             extra=[("기다림 중앙값", fmt_min(w["v"][0])), ("게이트 중앙값", fmt_min(g["v"][0]))]))
    flt = ("" if t0 is None else f"흔들린 시험 기록 없음 · 머지 {t0}건" if fl0 is None else f"{fl0}개 / 머지 {t0}건")
    sec["rows"].append(_mrow("flaky", "흔들린 시험", M["flaky"], "", cx=flt,
                             read="실패했다가 다시 돌려 통과한 시험이 머지 한 건에 얼마나 나왔나",
                             act="늘었으면 머지 큐의 「흔들린 시험」에서 그 시험을 이슈로 잡는다", src="머지 큐 기록 — 흔들린 시험",
                             extra=[("건수", flt)] if flt else []))
    if _quiet(data, "merge", _v0(S["merged"]), f0):
        msg = "이 24시간에 끝난 머지가 없다(머지 0 · 실패 0). 시간·비율 지표는 건이 없어 견주지 않는다."
        mm = M["merged"]
        if mm["pos"] == "in":
            msg += f" 머지 0 건은 평소 범위({_band(mm, '건')}) 안이다."
        elif mm["pos"] == "below" and mm["same_rng"]:
            msg += (f" 머지 0 건은 평소 범위({_band(mm, '건')}) 아래지만 지난 4주 같은 요일({_same_list(mm, '건')})과 견주면 "
                    f"{'평소다' if mm['why'] == '같은 요일 범위 안' else '적다'}.")
        elif mm["pos"] == "below":
            msg += f" 머지 0 건은 평소 범위({_band(mm, '건')}) 아래다."
        _empty(sec, msg, ("머지 큐 열기", "/merge"))
    return sec


_SESS_WORD = {"working": "일하는 중", "busy": "일하는 중", "blocked": "답 기다림", "still": "묻지 않고 멈춤", "machine": "저절로 이어짐", "failed": "실패로 멈춤", "done": "끝남(세지 않음)"}
_SESS_ORDER = {"blocked": 0, "failed": 1, "still": 2, "working": 3, "busy": 3, "machine": 4, "done": 5}


def _snow(now, agents, age_s):
    """지금 도는 세션 — 세션 상태 파일(지금 값)에서. tracker 와 따로 산다(6.6)."""
    states = (agents or {}).get("states") or {}
    issues = (agents or {}).get("issues") or {}
    c = session_counts(states)
    st = session_verdict(c, age_s)
    # `now` 는 `%Y-%m-%dT%H:%M:%S`(tracker 시각 꼴, 오프셋 없는 로컬)여야 한다 — 판 2 의 입구가 지킨다
    at = "" if age_s is None else (datetime.strptime(now, _FMT) - timedelta(seconds=age_s)).strftime("%H:%M")
    if st == "err":
        tail = f"세션 상태 {at} 값" if at else "세션 상태 없음"
    else:
        tail = " · ".join(x for x in (f"답 기다림 {c['blocked']}" if c["blocked"] else "",
                                      f"실패로 멈춤 {c['failed']}" if c["failed"] else "") if x)
    cx = (f"일하는 중 {c['working']} · 답 기다림 {c['blocked']}" + (f" · 실패로 멈춤 {c['failed']}" if c["failed"] else "")
          + (f" · 묻지 않고 멈춤 {c['still']}" if c["still"] else "") + (f" · 저절로 이어짐 {c['machine']}" if c["machine"] else "")
          + (f" · 알 수 없음 {c['unknown']}" if c["unknown"] else "") + (f" · 세션 상태 {at}" if at else "")) if agents else ""
    items = []
    for k, v in sorted(states.items(), key=lambda kv: _SESS_ORDER.get(kv[1], 6)):
        iss = issues.get(k)
        items.append({"b": f"#{iss['issue_id']} {iss['title']}" if iss else k,
                      "t": _SESS_WORD.get(v) or f"알 수 없음({v or '빈 값'})",
                      "href": f"/issues/{iss['issue_id']}/talk" if iss else "/sessions"})
    fresh_min, tick_min = retract.AGENTS_FRESH_S // 60, retract.AGENTS_FRESH_S // 2 // 60
    row = _row("snow", "지금 도는 세션", st, f"{c['working'] + c['blocked'] + c['still'] + c['machine']}개" if agents else "—", cx=cx, tail=tail, hero=True,
               sheet=_sheet("지금 도는 세션", head_of(st, None) + (f" · 세션 상태 {at}" if at else ""),
                            "지금 몇 개가 일하고 몇 개가 내 답을 기다리나", "답 기다림이 있으면 그 대화로 가서 답한다",
                            (f"세션 상태({at} 에 분류, " if at else "세션 상태(지금은 읽지 못했다, ")
                            + f"{tick_min}분마다 새로 쓴다). 지금 값 하나라 띠를 그리지 않는다",
                            ("이슈 열기", "/issues"),
                            rule=(f"답을 기다리거나 실패로 멈춘 세션이 하나라도 있으면 주의. 세션 상태가 {fresh_min}분 넘게 새로 "
                                  "쓰이지 않았으면 확인 못 함"),
                            list_html=_list("세션 — 누르면 그 이슈의 대화", items)))
    row["stale"] = st == "err" and bool(agents)
    return row, at


_SESS_COUNTS = (("launched", "띄움", "회", "회차를 몇 번 띄웠나(손으로 + 자동 이어 띄움)",
                 "리포트보다 훨씬 많으면 회차가 헛돈다 — 리포트 행과 견준다", "세션 기록 — 띄움", ("대화 목록 열기", "/issues")),
                ("reports", "리포트", "건", "세션이 결과 리포트를 몇 건 냈나 — 세션이 일을 끝내는 속도",
                 "평소 범위 아래면 세션이 막혔거나 한도에 걸렸는지 본다", "세션 기록 — 리포트", ("이슈 열기", "/issues")),
                ("closed", "닫힌 이슈", "건", "이슈가 몇 건 닫혔나", "리포트는 많은데 닫힘이 적으면 내 확인이 쌓였다 — 이슈 화면",
                 "세션 기록 — 닫힘", ("이슈 열기", "/issues")))


def _sess_rows(M):
    rows = [_mrow(k, name, M[k], u, read=read, act=act, src=src, go=go) for k, name, u, read, act, src, go in _SESS_COUNTS]
    r = M["round"]
    rows.append(_mrow("round", "회차 걸린 시간", r, "", cx=f"띄워서 리포트까지 · {_cnt(r['n'][0], '회차의 중앙값')}",
                      read="한 회차가 띄워서 리포트를 내기까지 얼마나 걸렸나", act="늘었으면 회차를 쪼개거나 막힌 세션을 본다",
                      src="세션 기록 — 리포트마다 그 이슈의 바로 앞 띄움까지", go=("대화 목록 열기", "/issues")))
    return rows


_MACH_DESC = {"tower": "관제소 이 머신에서 돈 게이트", "remote": "원격 게이트 — 기록에 어느 원격 장비인지 남지 않아 한 줄로 센다",
              "laptop": "노트북 레인에서 돈 게이트 단계"}


def _mach(data, M, names):
    sec = _sec("mach")
    for m, nk, default in MACHINES:
        v = M["m_" + m]
        name, c0, med = names.get(nk) or default, v["count"][0], v["count_med"]
        work = f"게이트 {_cnt(c0, '회')} · 평소 {_plain(med or 0)}회"
        sec["rows"].append(_mrow(
            "m-" + m, name, v, "", cx=work, read="이 장비가 게이트를 한 번 도는 데 평소보다 오래 걸렸나",
            act="느려졌고 다른 장비가 놀면 게이트 자리를 옮길지 정한다",
            src="머지 큐 기록 — 노트북 레인 단계" if m == "laptop" else "머지 큐 기록 — 게이트를 돈 자리",
            extra=[("게이트", work), ("실패", _cnt(_v0(data["machine_fail"][m]), "회"))],
            list_html=_list("", [{"b": "마지막 게이트", "t": _rel(data["machine_last"].get(m))}]),
            desc=_MACH_DESC[m], work={"v": v["count"], "med": med}))
        sec["rows"][-1]["sheet"]["head"] += f" · {_MACH_DESC[m]}"
    sec["gaps"] = [("원격 장비별 빠르기", "원격 게이트 기록에 어느 장비에서 돌았는지 남지 않는다"),
                   ("CPU·메모리 추이", "장비 화면은 지금 값만 그리고 남기지 않는다")]
    if all(r["verdict"] == "nocmp" for r in sec["rows"]) and all(
            _quiet(data, "laptop" if m == "laptop" else "gate", M["m_" + m]["count"][0]) for m, _, _ in MACHINES):
        S = data["series"]
        why = "(끝난 머지가 없었다)" if _quiet(data, "merge", _v0(S["merged"]), _v0(S["failed"])) else ""
        _empty(sec, f"이 24시간에 게이트를 돈 장비가 없다{why}. 장비 빠르기는 건이 없어 견주지 않는다.", ("머지 큐 열기", "/merge"))
    return sec


def _batch(data, M):
    sec = _sec("batch")
    S = data["series"]
    bf0, run0 = _v0(S["batch_failed"]), _v0(S["batch_runs"])
    cnt = "" if run0 is None else f"{bf0}회 / 실행 {run0}회"
    sec["rows"].append(_mrow("bfail", "배치 실패율", M["bfail"], "", cx=cnt, read="배치 실행 중 몇 %가 실패했나",
                             act="높아졌으면 배치 화면에서 실패한 작업을 연다", src="배치 실행 기록", go=("배치 열기", "/batch"),
                             extra=[("건수", cnt)] if cnt else []))
    rows24 = data["batch_failed_24h"]
    rep = repeat_jobs(rows24)
    top, st = (rep[0] if rep else None), ("warn" if rep else "ok")
    tail = f"{top['name']} {top['n']}번" if top else ""
    cx = (f"{top['name']} {top['n']}번 · 마지막 {_hm(top['last_at'])}" + (f" 외 {len(rep) - 1}" if len(rep) > 1 else "")
          if top else f"24시간에 {REPEAT_MIN}번 이상 실패한 작업 없음")
    # 갈 곳은 잡마다 — 설정 화면 머지 큐 카드로 옮긴 저장소 작업은 그 카드다(이슈 #20168, `dash_collect._with_home`)
    items = [{"b": j["name"], "t": f"{j['n']}번 · 마지막 {_rel(j['last_at'])}", "href": j.get("href") or "/batch"} for j in rows24]
    sec["rows"].append(_row("brep", "되풀이 실패", st, f"작업 {len(rep)}개" if rep else "없음", cx=cx, tail=tail, sheet=_sheet(
        "되풀이 실패", head_of(st, None), "한 작업이 계속 떨어지나", "그 작업의 마지막 출력을 연다(저장소 작업은 설정 화면 머지 큐 카드, 그 밖은 배치 화면)",
        "배치 실행 기록", ("배치 열기", "/batch"),
        rule=f"같은 배치 작업이 24시간에 {REPEAT_MIN}번 이상 실패하면 주의. 작업이 여럿이면 행은 하나이고 수만 늘어난다",
        empty="" if rep else f"지난 24시간에 {REPEAT_MIN}번 이상 실패한 작업이 없다.",
        list_html=_list("지난 24시간 실패한 작업 — 누르면 그 작업을 보는 화면", items))))
    if _quiet(data, "batch", run0):
        sec["rows"].insert(0, _mrow("brun", "배치 실행", M["brun"], "번", hero=True, read="배치가 하루에 몇 번 돌았나",
                                    act="0 이면 배치 화면에서 스케줄이 꺼졌는지, 실행기가 멈췄는지 본다", src="배치 실행 기록",
                                    go=("배치 열기", "/batch")))
        _empty(sec, "이 24시간에 배치가 한 번도 돌지 않았다. 실패율은 실행이 없어 견주지 않는다.", ("배치 열기", "/batch"))
    return sec


def _tracker_sections(data, repo_label, names):
    M = _metrics(data)
    return _merge(data, M, repo_label), _sess_rows(M), _mach(data, M, names), _batch(data, M)


# ── 전체 ────────────────────────────────────────────────────────────
def _failed_row(sec, at, n):
    """못 읽은 tracker 절 하나를 「살펴볼 것」에 세우는 행. `at` 은 지난 값을 읽은 때(없으면 빈 글), `n` 은 흐리게 된 행 수
    (0 이면 꼬리에 행 수를 붙이지 않는다 — 빈 꼴 문장만 선 절)."""
    name = f"{sec['short']} 기록"
    when = f"{at} 값" if at else "읽지 못했다"
    return _row(f"err-{sec['key']}", name, "err", "", tail=f"{when} · {n}행" if at and n else when,
                sheet=_sheet(name, f"확인 못 함 · {when}", sec["err"], "", "", sec["err_btn"]))


def agents_issue(conn, states):
    """세션 상태의 bg id 마다 이은 이슈(판단 32) — {bg_id: {issue_id, title}}. 판 2 가 `build` 의 `agents["issues"]` 로 넘긴다."""
    if not states:
        return {}
    rows = q(conn, "agents_issue", None, ids=",".join(states))
    return {r["bg_id"]: {"issue_id": r["issue_id"], "title": r["title"] or ""} for r in rows}


def build(now, data, *, data_err, last_good, agents, agents_age_s, plugin_sections, machine_names, repo_label):
    """절·행·「살펴볼 것」. `data` 는 `dash_collect.collect` 결과(못 읽었으면 None 과 `data_err`), `last_good` 은 지난 성공 결과,
    `agents` 는 `{"states": {bg_id: state}, "issues": agents_issue(...)}`(세션 상태 파일이 없으면 None), `agents_age_s` 는
    그 파일이 쓰인 지 몇 초, `plugin_sections` 는 조각이 낸 절(계정 절 등 — 맨 앞에 선다)."""
    if agents is not None and not (isinstance(agents, dict) and "states" in agents):
        # 세션 상태 파일(`{bg_id: state}`)을 그대로 넘기면 「0개 · 정상」이 조용히 선다 — 꼴을 틀리면 막는다
        raise TypeError('agents 는 {"states": {bg_id: state}, "issues": {...}} 꼴이어야 한다')
    failed = data is None
    shown = last_good if failed else data
    snow, agents_at = _snow(now, agents, agents_age_s)
    sess = _sec("sess")
    sess["gaps"] = [("동시에 돈 세션 수 추이", "지금 값만 남는다")]
    if shown is not None:
        merge, srows, mach, batch = _tracker_sections(shown, repo_label, machine_names)
        sess["rows"] = [snow] + srows
    else:
        merge, mach, batch = _sec("merge"), _sec("mach"), _sec("batch")
        sess["rows"] = [snow]
    core = [merge, sess, mach, batch]
    if failed:
        # 지난 값은 7일까지 묵을 수 있다 — 날이 다르면 날짜까지
        at = "" if not last_good else _hm(last_good["now"]) if last_good["now"][:10] == now[:10] else _rel(last_good["now"])
        err = f"tracker 기록을 {_hm(now)} 에 읽으려 했지만 실패했다" + (f". 아래 값은 {at} 에 읽은 것이다" if last_good else "")
        for sec in core:
            sec["err"], sec["err_btn"] = err, ("다시 읽기", "/dashboard")
            if not last_good:
                sec["empty"] = "읽지 못했다"
            for r in sec["rows"] + sec["hidden"]:
                if r["key"] != "snow":
                    r.update(stale=True, verdict="err", tail=f"{at} 값")
                    r["sheet"]["head"] = f"확인 못 함 · {at} 값"
    sections = [s for s in plugin_sections if s] + core
    look, above, below, ok_n, nocmp_n = [], [], [], 0, 0
    for sec in sections:
        rows = sec["rows"] + sec.get("hidden", [])
        if failed and any(sec is c for c in core):
            # 못 읽은 tracker 절은 살펴볼 것에 절마다 한 행(판단 31 — 흐린 행 스무 개가 폰 첫 화면을 채우지 않게).
            # 흐린 행은 절 몸통과 절 머리 셈에만 남는다. 지금 도는 세션은 다른 출처라 따로 든다
            n = sum(bool(r.get("stale")) and r["key"] != "snow" for r in rows)
            look.append(dict(_failed_row(sec, at, n), sec=sec["short"]))
            rows = [r for r in rows if r["key"] == "snow"]
        for r in rows:
            v = r["verdict"]
            if v in RANK:
                look.append(dict(r, sec=sec["short"]))
            elif v == "above":
                above.append(r["name"])
            elif v == "below":
                below.append(r["name"])
            elif v == "ok":
                ok_n += 1
            elif v == "nocmp":
                nocmp_n += 1
    look.sort(key=lambda r: RANK[r["verdict"]])
    # 머리 「확인 못 함 m」 — 묶음 행과 같은 수(못 읽은 tracker 절 하나씩 · 지금 도는 세션 · 조각 절의 행)
    look_err = sum(r["verdict"] == "err" for r in look)
    src = [("머지·세션·배치 기록", _hm(shown["now"]))] if shown is not None else []
    if agents_at:
        src.append(("세션 상태", agents_at))
    src += [s["src_time"] for s in plugin_sections if s and s.get("src_time")]
    return {"now": now, "sections": sections, "look": look, "look_err": look_err,
            "outside": {"above": above, "below": below}, "ok_n": ok_n, "nocmp_n": nocmp_n, "src_line": src,
            "windows": shown["windows"][:15] if shown else None, "same_windows": shown["same_windows"] if shown else None,
            "data_err": data_err if failed else None}
