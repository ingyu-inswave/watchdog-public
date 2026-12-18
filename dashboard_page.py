"""「대시보드」 화면 `/dashboard` — 지난 24시간이 평소(그 앞 14일)와 같았나(이슈 #2386 판 2).

셸(`render_page`)은 뼈대만 그리고 본문 자리를 `data-frag` 로 둔다 — `web/frag.js` 가 `/dashboard/body`(`render_body`)
응답으로 바꿔 낀다. 본문은 요청 때마다 다시 센다: tracker.db 를 읽기 전용으로 열어 `dash_collect.collect` → 플러그인
조각 자리 `dashboard.section`(계정·토큰 절 등) → `dash_model.build` → 여기서 HTML 로. 캐시는 「지난 값」 하나뿐이다 —
성공한 집계를 `cache.save(CACHE_NAME, …)` 로 남겨 다음에 tracker.db 를 못 읽었을 때 흐리게 보인다(판단 33). 지난 값을
먼저 보이는 SWR 은 쓰지 않는다(「기준 시각은 요청 때」, 결정 16절). 자동 새로고침도 없다(판단 23) — 머리 단추와 폰 당겨서
새로고침이 쪽을 다시 불러 다시 센다.

행은 `rowpanel.row` 로 그린다 — 누르면 폰은 아래 시트, 그 밖은 오른쪽 판(`web/rowpanel.js`). 행 안 보이는 칸(이름·값·
평소 범위·막대·판정)은 `.rp-t`·`.rp-tail` 안에 두고 `web/dashboard.css` 의 그리드가 768 이상에서 한 단 표로 펼친다
(`display:contents`). 판에는 판 제목(`.db-pt`)만 남고 행 칸은 감춘다. 판 내용은 숨은 `.rp-info`(판단 14 순서), 바닥 주
단추는 `rowpanel.primary`(모형의 `go`). 「살펴볼 것」 행은 같은 행의 `data-key` 앞에 `look-` 을 붙이고 제 판을 따로 든다.

화면 말과 꼴은 시안 r3 `src/page.html`·`src/page.js` 를 따른다. 시안에만 있는 것(결정 15절 「없다」 — 빈 24시간 시연,
toast, 시안 띠, 손맛 조정, 판 안 누름 알림)은 없다.
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta

import cache
import config
import dash_collect
import dash_model
import dash_viz
import merge_queue
import plugin_registry
import rowpanel
import ui
from dash_judge import MIN_N

PATH = "/dashboard"
BODY_PATH = "/dashboard/body"
SLOT = "dashboard.section"
# 지난 성공 집계 — 키의 꼴 번호(`-v1`)는 `collect` 의 반환 꼴이 바뀌면 올린다. 옛 꼴이 배포를 넘어 살아 `build` 가
# KeyError·TypeError 를 내면 지난 값 없이 다시 짓는다(`_build`)
CACHE_NAME = "dashboard-v1"
LAST_GOOD_TTL_S = 7 * 86400          # 지난 값은 7일까지(모형이 날이 다르면 날짜까지 적는다)
FAIL_TEXT = "대시보드를 그리지 못했다"
_FMT = "%Y-%m-%dT%H:%M:%S"
_DOW = "월화수목금토일"
# 뼈대에 그릴 핵심 절과 첫 세 행 이름(결정 6.6 「불러오는 중」) — 조각 절은 본문이 올 때 선다
_SKEL = (("merge", ("지금 큐", "머지됨", "실패율")), ("sess", ("지금 도는 세션", "띄움", "리포트")),
         ("mach", None), ("batch", ("배치 실패율", "되풀이 실패")))


def _now():
    return datetime.now().strftime(_FMT)


def _hm(s):
    return s[11:16] if s else ""


def _dow(s):
    return _DOW[datetime.strptime(s[:10], "%Y-%m-%d").weekday()]


def _ask(start):
    """화면 물음 줄(판단 35) — 창 0 이 시작한 날짜·시각·요일."""
    return f"지난 24시간({start[5:10]} {_hm(start)} {_dow(start)}부터)이 평소(그 앞 14일)와 같았나"


def _day_before(now):
    return (datetime.strptime(now, _FMT) - timedelta(days=1)).strftime(_FMT)


def _acct(q):
    return ((q or {}).get("acct") or [""])[0] == "1"


# ── 재료 ────────────────────────────────────────────────────────────
def _agents(conn):
    """(agents, 나이 초) — 세션 상태 파일(`config.AGENTS_STATE_PATH`, 핵심 tick 이 쓴다). 없거나 객체가 아니면 (None, None)
    — 「지금 도는 세션」만 확인 못 함이 된다(6.6). 이슈 잇기는 tracker 를 읽을 때만."""
    path = config.AGENTS_STATE_PATH
    try:
        age = max(0.0, time.time() - os.path.getmtime(path))
        with open(path, encoding="utf-8") as f:
            states = json.load(f)
    except (OSError, ValueError):
        return None, None
    if not isinstance(states, dict):
        return None, None
    issues = {}
    if conn is not None and states:
        try:
            issues = dash_model.agents_issue(conn, states)
        except Exception as e:  # noqa: BLE001 — 이슈 제목은 덧정보다
            print(f"[dashboard] 세션 이슈 잇기 실패: {type(e).__name__}: {e}", file=sys.stderr)
    return {"states": states, "issues": issues}, age


def _row_ok(r):
    """조각 행 꼴 — `key`·`name` 글, `verdict` 는 `dash_model.VERDICT` 의 낱말, `sheet`·`metric` 은 없거나 dict."""
    return (isinstance(r, dict) and isinstance(r.get("key"), str) and isinstance(r.get("name"), str)
            and isinstance(r.get("verdict"), str) and r["verdict"] in dash_model.VERDICT and isinstance(r.get("sheet") or {}, dict)
            and isinstance(r.get("metric") or {}, dict))


def _section_ok(s):
    """조각 절 꼴 — `key`·`name`·`short` 글, `rows`(와 있으면 `hidden`)는 꼴 맞는 행의 목록."""
    if not (isinstance(s, dict) and all(isinstance(s.get(k), str) and s.get(k) for k in ("key", "name", "short"))):
        return False
    rows, hidden = s.get("rows"), s.get("hidden", [])
    return isinstance(rows, list) and isinstance(hidden, list) and all(_row_ok(r) for r in rows + hidden)


def _plugin_sections(now, acct):
    """조각 절 — 예외는 `fragment_results` 가 그 조각만 빼고, None·꼴 어긋남(`_section_ok`)도 그 절만 뺀다(stderr 한 줄).
    꼴을 여기서 막지 않으면 행 하나의 빠진 키가 `dash_model.build` 에서 KeyError 로 터져 핵심 절까지 다 사라진다."""
    out = []
    for s in plugin_registry.fragment_results(SLOT, now=now, acct_fresh=acct):
        if _section_ok(s):
            out.append(s)
        elif s is not None:
            key = s.get("key") if isinstance(s, dict) else type(s).__name__
            print(f"[dashboard] 조각 절 꼴이 어긋나 뺐다: {key!r}", file=sys.stderr)
    return out


def _collect(now):
    """(data, data_err, agents, agents_age_s). 성공한 집계는 지난 값으로 남긴다."""
    data, err, conn = None, None, None
    try:
        conn = dash_collect.open_ro()
        data = dash_collect.collect(conn, now)
    except Exception as e:  # noqa: BLE001 — 못 읽음은 화면이 「확인 못 함」으로 말한다(6.6)
        err = f"{type(e).__name__}: {e}"
        print(f"[dashboard] tracker 읽기 실패: {err}", file=sys.stderr)
    try:
        agents, age = _agents(conn if data is not None else None)
    finally:
        if conn is not None:
            conn.close()
    if data is not None:
        try:
            cache.save(CACHE_NAME, data)
        except Exception as e:  # noqa: BLE001 — 지난 값을 못 남겨도 지금 화면은 선다
            print(f"[dashboard] 지난 값 저장 실패: {type(e).__name__}: {e}", file=sys.stderr)
    return data, err, agents, age


def _build(now, acct):
    data, err, agents, age = _collect(now)
    last = None
    if data is None:
        hit = cache.load(CACHE_NAME, ttl=LAST_GOOD_TTL_S)
        last = hit[0] if hit else None
    kw = dict(data_err=err, agents=agents, agents_age_s=age, plugin_sections=_plugin_sections(now, acct),
              machine_names=config.dash_machine_names(), repo_label=merge_queue._repo_label)
    try:
        return dash_model.build(now, data, last_good=last, **kw)
    except (LookupError, TypeError, ValueError, AttributeError) as e:
        if last is None:
            raise
        # 옛 꼴 지난 값(배포를 넘어 산 캐시) — 지난 값 없이 「읽지 못했다」로 다시 짓는다. 빈 목록이면 IndexError 라
        # KeyError·TypeError 만으로는 모자란다
        print(f"[dashboard] 지난 값 꼴이 어긋나 버렸다: {type(e).__name__}: {e}", file=sys.stderr)
        return dash_model.build(now, data, last_good=None, **kw)


# ── 조각 HTML ───────────────────────────────────────────────────────
def _vicon(v):
    return f'<span class="db-v-{v}">{ui.icon(dash_model.VERDICT[v][0])}</span>'


def _word(v):
    return f'<span class="db-w db-v-{v}">{ui.esc(dash_model.VERDICT[v][1])}</span>'


def _desk_line(r):
    """판정 칸(데스크톱) — 낱말 · 꼬리(범위와의 차이 등, 판단 41)."""
    tail = r.get("tail") or ""
    return _word(r["verdict"]) + (f" · {ui.esc(tail)}" if tail else "")


def _phone_line(r):
    """폰 둘째 줄(판단 9) — 판정 · 차이 · 짧으면 평소 범위. 시안 `mrow` 의 `pm`."""
    v, m, tail, usual = r["verdict"], r.get("metric"), r.get("tail") or "", r.get("usual") or ""
    if m and v == "ok":
        return f"{_word(v)} · 평소 {ui.esc(usual)}"
    if m and v in ("above", "below") and m.get("why") != "같은 요일 범위 안":
        line = f"{_word(v)} {ui.esc(tail)}"
        if m.get("why") != "바닥값 안" and len(usual) <= 8:      # 폰 둘째 줄이 넘치면 범위는 뺀다(판·띠에 있다)
            line += f" · 평소 {ui.esc(usual)}"
        return line
    return _desk_line(r)


def _unit(r):
    """하루 횟수 행의 단위(축·툴팁 글) — 모형이 쓴 값·평소 범위 글의 꼬리에서 읽는다(「70건」 → 「건」)."""
    m = r.get("metric")
    if not m or m.get("kind") != "count":
        return ""
    for txt in (r.get("value"), r.get("usual")):
        hit = re.search(r"\d([^\d.,~\s]+)$", txt or "")
        if hit:
            return hit.group(1)
    return ""


def _nums(pairs):
    cells = "".join(f'<div><span class="k">{ui.esc(k)}</span><span class="v">{ui.esc(v)}</span></div>' for k, v in pairs)
    return f'<div class="db-pv">{cells}</div>'


def _read(s):
    """무엇을 보나 · 판정 기준 · 평소로 센 날 · 무엇을 하나 · 어디서 오나(판단 14) — 빈 칸은 뺀다."""
    out = ""
    for k, key in (("무엇을 보나", "read"), ("판정 기준", "rule"), ("평소로 센 날", "used"), ("무엇을 하나", "act"),
                   ("어디서 오나", "src")):
        if s.get(key):
            cls = ' class="db-rs"' if key == "src" else ""
            out += f"<dt>{k}</dt><dd{cls}>{ui.esc(s[key])}</dd>"
    return f'<dl class="db-read">{out}</dl>' if out else ""


def _charts(r, s, windows, same_windows):
    """지난 15일 그림(제목은 실제 있는 표시만 풀이) → (하루 횟수) 지난 4주 같은 요일 그림(판단 14·45)."""
    m = r.get("metric")
    if not (m and m.get("v") and windows):
        return ""
    u, title, same = _unit(r), s.get("title") or r["name"], m["kind"] == "count"
    bits = [b for b, on in (("띠는 평소 범위", m.get("band")), ("점선은 중앙값", m.get("med") is not None),
                            ("같은 요일은 따로 칠했다", same),
                            (f"속 빈 막대는 건이 {MIN_N}개 미만이라 평소에서 뺀 날", m.get("excluded")),
                            ("바닥 점선은 건·기록이 없는 날(0 이 아니다)", any(x is None for x in m["v"]))) if on]
    out = (f'<div class="db-ct">지난 15일{" — " + ", ".join(bits) if bits else ""}</div>'
           + dash_viz.big_chart(m, windows, u=u, label=f"{title} 지난 15일 막대, 띠는 평소 범위"))
    if same and m.get("same_rng") and same_windows:
        w0 = windows[0]
        out += (f'<div class="db-ct">지난 4주 같은 요일 — {_dow(w0["s"])} {_hm(w0["s"])} ~ {_dow(w0["e"])} {_hm(w0["e"])}, '
                f'오래된 것부터. 띠는 넷의 범위</div>'
                + dash_viz.same_chart(m, same_windows, windows, u=u, label="지난 4주 같은 요일과 지난 24시간")
                + '<p class="db-cap">요일을 타는 하루 횟수만 같은 요일을 본다. 평소 범위는 앞 14일이고, 같은 요일은 그와 따로 '
                  '지난 4주의 같은 요일 넷이다.</p>')
    return out


def _work(r, s, windows):
    """장비 판 둘째 그림 — 일의 양(게이트 횟수, 판정하지 않는다). 점선은 앞 14일 중앙값(판단 18)."""
    w = s.get("work")
    if not (w and windows):
        return ""
    cm = {"kind": "count", "v": w["v"], "band": None, "med": w.get("med"), "excluded": []}
    title = s.get("title") or r["name"]
    return ('<div class="db-ct">일의 양 — 게이트 횟수(판정하지 않는다, 점선은 앞 14일 중앙값 — 0회인 날도 넣었다)</div>'
            + dash_viz.big_chart(cm, windows, u="회", same=False, label=f"{title} 날마다 게이트 횟수"))


def _info(r, windows, same_windows):
    """판 내용(판단 14) — 머리(판정 · 왜 · 차이와 문턱) → 숫자 → 그림 → 읽는 글 → 목록. 주 단추는 행의 `rp-acts`."""
    s, v = r.get("sheet") or {}, r["verdict"]
    word = dash_model.VERDICT[v][1]
    head = s.get("head") or word
    head_html = (_word(v) + ui.esc(head[len(word):])) if head.startswith(word) else ui.esc(head)
    parts = [f'<p class="db-phd">{_vicon(v)}<span>{head_html}</span></p>']
    if s.get("empty"):
        parts.append(f'<p class="db-pempty">{ui.esc(s["empty"])}</p>')
    pairs = list(s.get("nums") or []) + list(s.get("extra") or [])
    if pairs:
        parts.append(_nums(pairs))
    parts += [_charts(r, s, windows, same_windows), _read(s), _work(r, s, windows), s.get("list_html") or ""]
    return f'<div class="db-pk">{"".join(parts)}</div>'


def _go(go):
    return f'<a href="{ui.addr(ui.esc(go[1]))}">{ui.esc(go[0])}</a>'


def _row(r, windows, same_windows, *, sec=None):
    """행 하나. `sec` 를 주면 「살펴볼 것」 행이다(짧은 절 이름 머리, 열쇠 앞 `look-`)."""
    v, m, name, cx = r["verdict"], r.get("metric"), r["name"], r.get("cx") or ""
    s = r.get("sheet") or {}
    tip = (f"{sec} · " if sec else "") + name + (f" — {cx}" if cx else "")
    pf = f'<span class="db-pf">{ui.esc(sec)} · </span>' if sec else ""
    title_html = (f'<span class="db-nm" title="{ui.esc(tip)}"><b>{pf}{ui.esc(name)}</b>'
                  + (f'<span class="db-cx">{ui.esc(cx)}</span>' if cx else "") + "</span>"
                  f'<span class="db-pt">{ui.esc(s.get("title") or name)}</span>'
                  f'<span class="db-vl{" stale" if r.get("stale") else ""}">{ui.esc(r.get("value") or "")}</span>')
    if r.get("viz"):
        viz = r["viz"]                     # 조각이 미리 그린 그림(한도 막대 — `dash_viz.meter`)
    elif m and m.get("v"):
        same = m["kind"] == "count"
        viz = dash_viz.spark(m, same, f"{name} 지난 15일, 띠는 평소 범위" + (", 같은 요일은 따로 칠함" if same else ""))
    else:
        viz = ""
    tail_html = (f'<span class="db-tl db-mt">{_phone_line(r)}</span>'
                 f'<span class="db-tl db-us">{ui.esc(r.get("usual") or "")}</span>'
                 f'<span class="db-tl db-spc" aria-hidden="{"false" if viz else "true"}">{viz}</span>'
                 f'<span class="db-tl db-sw">{_desk_line(r)}</span>')
    go = s.get("go")
    acts = rowpanel.acts("", _go(go)) if go else ""
    cls = "db-r" + (" db-key" if r.get("hero") else "") + (" db-alert" if sec else "")
    return rowpanel.row(key=("look-" if sec else "") + r["key"], icon=dash_model.VERDICT[v][0], icon_html=_vicon(v),
                        title_html=title_html, tail_html=tail_html, acts_html=acts,
                        info_html=_info(r, windows, same_windows), cls=cls, attrs=rowpanel.FULL)


def _thead(first, chart):
    return (f'<div class="db-thead" aria-hidden="true"><span></span><span>{ui.esc(first)}</span>'
            f'<span class="r">지난 24시간</span><span class="r">평소 범위</span><span>{ui.esc(chart)}</span>'
            f'<span>판정</span><span></span></div>')


def _gaps(sec):
    """기록 없는 지표(판단 15) — 지표 행과 다른 꼴의 점선 틀. 누르지 않는다."""
    gaps = sec.get("gaps") or []
    if not gaps:
        return ""
    items = "".join(f"<li>{ui.esc(n)}: {ui.esc(why)}</li>" for n, why in gaps)
    return f'<div class="db-gap"><b>여기서 볼 수 없는 것</b> — 0 이 아니라 기록이 없다<ul>{items}</ul></div>'


def _head_cls(text):
    return ("db-hr u" if text.startswith("급함") else "db-hr e" if text.startswith("확인 못 함")
            else "db-hr w" if text.startswith("주의") else "db-hr")


def _sh(key, name, sub, right_html):
    return (f'<section class="db-sec" data-sec="{ui.esc(key)}"><div class="db-sh"><h2>{ui.esc(name)}</h2>'
            + (f'<span class="db-sub">{ui.esc(sub)}</span>' if sub else "") + right_html + "</div>")


def _section(sec, windows, same_windows):
    head = dash_model.section_head(sec)
    body = ""
    btn = sec.get("err_btn")
    if sec.get("err"):
        body += (f'<div class="db-err">{ui.icon("history")}<span class="t">{ui.esc(sec["err"])}</span>'
                 + (f'<a class="db-tbtn" href="{ui.addr(ui.esc(btn[1]))}" data-keep-label="next">{ui.icon("refresh")}{ui.esc(btn[0])}</a>'
                    if btn else "") + "</div>")          # 못 읽음 자리의 다음 동작 — 아이콘+글자(1-8, 이슈 #20279)
    rows = sec.get("rows") or []
    if sec.get("empty"):
        heroes = [r for r in rows if r.get("hero")]
        if heroes:
            body += (_thead("지표", sec.get("viz_head") or "지난 15일")
                     + f'<div class="db-list">{"".join(_row(r, windows, same_windows) for r in heroes)}</div>')
        go = (f'<br><a class="db-go" href="{ui.addr(ui.esc(btn[1]))}" data-keep-label="next">{ui.esc(btn[0])}{ui.icon("chevron_right")}</a>'
              if btn and not sec.get("err") else "")
        body += f'<div class="db-list"><p class="db-empty">{ui.esc(sec["empty"])}{go}</p></div>'
    elif rows:
        body += (_thead("지표", sec.get("viz_head") or "지난 15일")
                 + (f'<p class="db-mleg">{ui.esc(sec["note"])}</p>' if sec.get("note") else "")
                 + f'<div class="db-list">{"".join(_row(r, windows, same_windows) for r in rows)}</div>')
    return (_sh(sec["key"], sec["name"], sec.get("sub"), f'<span class="{_head_cls(head)}">{ui.esc(head)}</span>')
            + body + _gaps(sec) + "</section>")


def _look(out, windows, same_windows):
    """맨 위 「살펴볼 것」(판단 28·31) — 급함 → 확인 못 함 → 주의, 아래 줄에 범위 밖 이름과 정상·비교 없음 수."""
    look, ne = out["look"], out["look_err"]
    title = f"살펴볼 것 {len(look) - ne}" + (f" · 확인 못 함 {ne}" if ne else "") if look else "살펴볼 것 없음"
    up, dn = out["outside"]["above"], out["outside"]["below"]
    rest = ""
    if up or dn:
        where = ", ".join(x for x in ("위: " + " · ".join(up) if up else "", "아래: " + " · ".join(dn) if dn else "") if x)
        rest = f"범위 밖이지만 주의는 아닌 것 {len(up) + len(dn)} — {where}. "
    rest += f"정상 {out['ok_n']}." + (f" 비교 없음 {out['nocmp_n']}(건이 없거나 적다)." if out["nocmp_n"] else "")
    body = ""
    if look:
        body = (_thead("어디 · 지표", "그림")
                + f'<div class="db-list">{"".join(_row(r, windows, same_windows, sec=r.get("sec")) for r in look)}</div>')
    return (_sh("look", title, None, f'<span class="db-hr">{"급한 것부터" if look else ""}</span>')
            + body + f'<p class="db-rest">{ui.esc(rest)}</p></section>')


def _swatch(kind):
    if kind == "band":
        return ('<svg viewBox="0 0 16 12" aria-hidden="true"><rect x="0" y="2" width="16" height="8" fill="var(--band)"/>'
                '<line x1="0" y1="2.5" x2="16" y2="2.5" stroke="var(--band-edge)"/>'
                '<line x1="0" y1="9.5" x2="16" y2="9.5" stroke="var(--band-edge)"/></svg>')
    return f'<svg viewBox="0 0 16 12" aria-hidden="true"><rect x="5" y="1" width="6" height="11" fill="var({kind})"/></svg>'


def _legend():
    """읽는 법 줄(판단 44) — 막대 그림의 세 표시 견본(SVG 사각형, 아이콘 아님) + 뜻풀이."""
    return ('<div class="db-legend" aria-label="막대 그림 읽는 법">'
            f'<span>{_swatch("band")}평소 범위</span><span>{_swatch("--bar-same")}같은 요일</span>'
            f'<span>{_swatch("--bar")}지난 24시간</span>'
            '<span class="lx">띠는 앞 14일에서 가장 높은 날·낮은 날 하나씩 뺀 범위. 같은 요일 막대는 요일을 타는 하루 횟수 '
            '지표에만 칠한다.</span></div>')


# 폰 떠 있는 메뉴 「이 화면」 칸(`ui.page(acts=…)`) — 아이콘만인 다시 읽기 단추의 글자 이름. 대상은 콘솔 주소다
ACTS = (("refresh", "다시 읽기", "refresh", PATH),)


def _top(ask, when):
    """머리 줄 — 물음 · 「HH:MM 기준」 · 새로고침(판단 23 — 누르면 쪽을 다시 불러 다시 센다)."""
    return (f'<div class="db-top"><p class="db-ask">{ui.esc(ask)}</p><span class="db-when">{ui.esc(when)}</span>'
            f'<a class="db-rf" href="{ui.addr(PATH)}" aria-label="다시 읽기"{ui.tip("다시 읽기")}>{ui.icon("refresh")}</a></div>')


def _html(out):
    now, windows, same_windows = out["now"], out["windows"], out["same_windows"]
    start = windows[0]["s"] if windows else _day_before(now)
    src = " · ".join(f"{n} {t}" for n, t in out["src_line"])
    return ('<div class="db" data-dash><div class="db-wrap">' + _top(_ask(start), f"{_hm(now)} 기준") + _legend()
            + (f'<p class="db-src">출처 시각 — {ui.esc(src)}</p>' if src else "")
            + _look(out, windows, same_windows)
            + "".join(_section(s, windows, same_windows) for s in out["sections"]) + _usage_link() + "</div></div>")


def _usage_link():
    """토큰 사용량 화면으로 가는 길 하나(이슈 #20436) — 메뉴 밖 화면이라 여기와 이슈 화면 비용 요약·검색 창에서 들어간다.
    폰 위쪽 1/3 에 서지 않게 본문 맨 끝이다(`ui.PHONE_TOP` 「/dashboard」 행을 늘리지 않는다)."""
    return (f'<p class="db-usage"><a href="{ui.esc(ui.url("/usage"))}">{ui.icon("data_usage")}토큰 사용량 — 어느 이슈가 얼마나 썼나'
            f'{ui.icon("chevron_right")}</a></p>')


# ── 화면 ────────────────────────────────────────────────────────────
def render_body(q, now=None):
    """`GET /dashboard/body` — 다시 세서 그린 본문(뿌리 하나). `q` 에 `acct=1` 이면 조각에 `acct_fresh=True`."""
    now = now or _now()
    return _html(_build(now, _acct(q)))


def _skeleton(now):
    """불러오는 중 뼈대(결정 6.6) — 「살펴볼 것 · 불러오는 중」 머리와 핵심 절마다 세 행 「읽는 중」."""
    names = config.dash_machine_names()
    mach = tuple(names.get(nk) or default for _m, nk, default in dash_model.MACHINES)
    secs = ""
    for key, rows in _SKEL:
        row_html = "".join(
            f'<div class="db-r db-load" aria-busy="true"><span class="rp-ic">'
            f'<span class="db-v-load db-spin">{ui.icon(dash_model.LOADING_ICON, spin=False)}</span></span>'
            f'<span class="db-nm"><b>{ui.esc(n)}</b></span><span class="db-vl"><span class="db-skel"></span></span>'
            f'<span class="db-mt">읽는 중</span><span class="db-sw db-v-load">읽는 중</span></div>'
            for n in (rows or mach)[:3])
        secs += (_sh(key, dash_model._SECS[key][0], None, '<span class="db-hr">불러오는 중</span>')
                 + f'<div class="db-list">{row_html}</div></section>')
    return (_top(_ask(_day_before(now)), "")
            + _sh("look", "살펴볼 것", None, '<span class="db-hr">불러오는 중</span>') + "</section>" + secs)


def render_page(token="", q=None):
    """`GET /dashboard` — 셸과 뼈대. 본문 자리는 `data-frag`(`acct=1` 이면 그대로 본문에 넘긴다 — `web/frag.js` 는
    `data-frag` 경로만 보낸다). 실패하면 자리가 「대시보드를 그리지 못했다」 한 줄(새로고침 링크)이 된다."""
    del token
    src = BODY_PATH + ("?acct=1" if _acct(q) else "")
    body = (f'<style>{ui.DASHBOARD_CSS}</style>'
            f'<div class="db db-wait" data-frag="{ui.esc(ui.addr(src))}" data-fail="{FAIL_TEXT}">'
            f'<div class="db-wrap">{_skeleton(_now())}</div></div>'
            # 행 → 판: 밀기 엔진(폰 상세 시트)이 먼저, 그다음 판 스크립트(`todos.render_page` 관용)
            f"<script>{ui.SWIPE_JS}</script><script>{ui.ROWPANEL_JS}</script>")
    return ui.page("대시보드", body, active=PATH, acts=ACTS)
