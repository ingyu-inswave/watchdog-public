"""PC 화면 — 주소·폼 동작 이름·값 꼴과 현황 PC 탭 그리기(이슈 #20228 판 2). 설정 화면 등록 카드는 Task 9 가 더한다.

- `PATH` 는 현황의 PC 탭, `DATA_PATH` 는 그 탭의 값 JSON(`reply`)이다. 탭 줄은 `perf_view.tabs` 하나다.
- 설정 화면의 등록 카드는 동작마다 따로 폼을 쏜다(`FORM_PATHS`) — 처리는 `pcs.handle_form`, 돌아갈 곳(`BACKS`)은 폼의 `back` 칸이 고른다.
- 탭 화면 꼴은 시안 2회차 결정표(`ux-r2/decisions.md`)다 — 카드 하나에 PC 하나, 상태 여섯(결정 3), 까닭마다 다음 할 일(30),
  빼 두기는 제품 행 메뉴(`details.rowmenu`) 꼴 하나에 기한 넷(5·6), 폰은 요약 밑 한눈 줄(28). 쪽 전체가 30초마다 다시 그려진다(42).
- 도는 원격 실행·도는 세션 줄, 빼 두기 확인·되돌리기, 「꽉 참」은 판 3·5 몫이라 그리지 않는다.
- 이 모듈은 `console` 을 import 하지 않는다(콘솔은 `__main__` 이라 두 벌이 실린다).
"""
import copy
import datetime
import sqlite3
import time
import traceback
import urllib.parse

import copystate
import heavyline
import linewords
import pccheck
import pcgoes
import pcs
import perf_view
import ui

PATH = perf_view.PC_PATH
DATA_PATH = "/infra/pc/data"
CHECK_PATH = "/settings/pc/check"        # GET 은 점검 칸 조각, POST 는 「다시 점검」(`FORM_PATHS` 의 하나)
FORM_OPS = pcs.FORM_OPS
FORM_PATHS = tuple(f"/settings/pc/{op}" for op in FORM_OPS)
BACKS = pcs.FORM_BACKS
SETTINGS_HREF = "/settings#sec-pc"
STALE_S = 120               # 닿은 PC 의 마지막 표본이 모두 이보다 묵으면 값 멈춤 띠(결정 26, K1)
REFRESH_S = 30

DURATIONS = (("1h", "1시간"), ("3h", "3시간"), ("today", "오늘 끝"), ("until_on", "다시 쓸 때까지"))
_ON = {"always": "늘 켜 둠", "sometimes": "가끔 켬"}


def reply(board, now):
    """`DATA_PATH` 의 몸 — `board` 는 `pcs.current_board` 꼴. 사본이라 부르는 쪽 값을 안 건드리고 표본 `hist` 는 싣지 않는다."""
    out = []
    for row in copy.deepcopy(board):
        row.pop("hist", None)
        out.append(row)
    return {"ts": int(now), "pcs": out}


# ── 판정(화면 몫) ────────────────────────────────────────────────────────────

def _codes(p):
    return [r["code"] for r in p["reasons"]]


_alerting = pcs.alerting


def trouble(board):
    """탭 표지의 수 — 알릴 PC(`_alerting`)를 `{"down": 닿지 않음 수, "fix": 손볼 것 수}` 로. 판을 못 읽었으면(None) None."""
    if board is None:
        return None
    bad = [p for p in board if _alerting(p)]
    down = sum(1 for p in bad if "down" in _codes(p))
    return {"down": down, "fix": len(bad) - down}


FIX_ICON = "handyman"        # 「손볼 것」 — 고치는 연장. 튜플 자리라 `icon_scan._constant_icons` 가 이 이름으로 읽는다(이슈 #20504)


def status(p):
    """상태 여섯 → `(낱말, 아이콘, 색)`. 차례는 결정 3 — 빼 둠 > 재는 중 > 닿지 않음 > 손볼 것 > 그 밖 안 받음 > 과부하만 > 받는다."""
    codes, alert = _codes(p), _alerting(p)
    if "off" in codes:
        return "안 받는다", "pause_circle", "mut"
    if "unseen" in codes:
        return "재는 중", "progress_activity", "mut"
    if "down" in codes:
        return "닿지 않음", "priority_high", "dg" if alert else "mut"
    if "auth" in codes or "agent" in codes:
        return "손볼 것", FIX_ICON, "dg" if alert else "wr"
    if codes == ["busy"]:
        return "과부하", "warning", "wr"
    if codes:
        return "안 받는다", "pause_circle", "mut"
    return "받는다", "check_circle", "ok"


# ── 시험 줄 ──────────────────────────────────────────────────────────────────
# `line` 은 `linestate.for_view` 의 것이다 — None 이면 줄이 꺼져 카드가 등록 값 그대로고, `{"unread": True}` 면 받는지와 비었는지를 모른다.

def _lined(line):
    """겹쳐 그릴 줄이 있나 — 켜졌고 읽었다."""
    return bool(line) and not line.get("unread")


def _on_pc(p, line):
    """그 PC 를 쥔 줄의 행(도는 것, 시작하는 것) — 도는 것이 먼저다."""
    return sorted((r for r in line["running"] if r["pc"] == p["name"]), key=lambda r: (r["state"] != "run", r["id"]))


def _state(p, line):
    """카드와 한눈 줄의 상태 → `(낱말, 아이콘, 색)` — 받는 PC 만 줄이 덮어쓴다. 까닭이 있는 PC 의 낱말은 `status` 그대로다."""
    got = status(p)
    if got[0] != "받는다" or not line:
        return got
    if line.get("unread"):
        return linewords.UNREAD, "sync", "mut"
    return ("시험 도는 중", "progress_activity", "mut") if _on_pc(p, line) else got


def _seats(p, line):
    """`(빈 실행 자리, 자리 수)` — 줄이 켜진 동안은 PC 마다 하나다. 못 읽으면 `(None, None)`."""
    if not line:
        return p["free"], p["slots"]
    if line.get("unread"):
        return None, None
    # 열린 PC 인지는 줄이 보내는 규칙 그대로다 — 과부하만인 PC 에는 줄이 그래도 보낸다
    return (max(0, 1 - len(_on_pc(p, line))) if heavyline.open_pcs([p]) else 0), 1


# ── 글 조각 ───────────────────────────────────────────────────────────────────

def _when(t, now, secs=False):
    """시각 글 — 오늘이면 `HH:MM(:SS)`, 아니면 `MM-DD HH:MM(:SS)`."""
    d = time.localtime(t)
    hm = "%H:%M:%S" if secs else "%H:%M"
    return time.strftime(hm if d[:3] == time.localtime(now)[:3] else "%m-%d " + hm, d)


def _num(v, fmt):
    return "—" if v is None else fmt.format(v)


def _pct(v):
    return "—" if v is None else (f"{v:.1f}%" if v < 10 else f"{round(v)}%")


def _gib(v):
    return _num(None if v is None else v / (1 << 30), "{:.1f}")


def _off_hint(p, now):
    if p.get("off_until") == pcs.OFF_UNTIL_ON:
        return "다시 쓰기 전까지 안 받는다"
    by = p.get("off_by") or ""
    who = "bin/pc" if by.startswith("cli") else (by or "누군가")
    try:
        at = datetime.datetime.fromisoformat(p.get("off_at") or "").strftime("%H:%M")
    except ValueError:
        return "시각이 지나면 저절로 다시 받는다"
    return f"{who}에서 {at} 에 뺐다 · 시각이 지나면 저절로 다시 받는다"


def _busy_hint(s):
    if (s.get("psi_mem60") or 0) > pcs.PSI_MEM60_MAX:
        return f"메모리 기다림(1분) {_pct(s['psi_mem60'])} — {pcs.PSI_MEM60_MAX:g}% 를 넘었다"
    if (s.get("load15_core") or 0) > pcs.LOAD15_PER_CORE_MAX:
        return f"15분 부하 코어당 {s['load15_core']:.2f} — {pcs.LOAD15_PER_CORE_MAX:g} 를 넘었다"
    return f"쓸 수 있는 메모리 {_pct(s.get('mem_avail_pct'))} — {pcs.MEM_AVAIL_MIN_PCT:g}% 밑이다"


def hint(code, p, now):
    """까닭마다 다음 할 일 한 줄(결정 30). 10분 쉬기는 인증·호스트 키 실패만이다(`pcs.Sampler.tick`)."""
    if code == "off":
        return _off_hint(p, now)
    if code == "unseen":
        return "30초 안에 잰다"
    if code == "down":
        return ("늘 켜 둔 PC — 5분 점검에서 두 번 이어지면 알린다. PC 전원과 망을 본다" if p.get("on_mode") == "always"
                else "가끔 켜는 PC 라 알리지 않는다 — 켜고 사내망에 붙으면 다음에 잴 때 돌아온다")
    if code in ("auth", "agent"):
        rest = " · 실패한 PC 는 10분 뒤에 다시 잰다" if p.get("kind") in ("auth", "hostkey") else ""
        return "그 명령이 터미널에서 칠 명령을 찍는다" + rest
    if code == "power":
        return "전원을 꽂으면 30초 안에 다시 받는다"
    if code == "net":
        return f"사내망({p.get('only_on_net')})에 붙으면 30초 안에 다시 받는다"
    if code == "closed":
        return "PC 앞에서 python3 ~/.local/share/watchdog-pc/pcagent.py open 으로 연다"
    if code == "busy":
        return _busy_hint(p.get("sample") or {})
    return ""


# ── 갈 수 있는 일(이슈 #20730) — 현황 PC 탭과 설정 「PC」 카드가 같은 조각을 쓴다 ─────────────────

_BARE_SHOWN = 4              # 선언 없는 저장소는 이만큼만 펴 둔다 — 저장소가 스물이면 단추 스물이 카드를 덮는다


def goes_of(board, now):
    """`pcgoes.look` 의 답, 다른 PC 가 없거나 못 읽었으면 None(그 칸들만 빠지고 화면은 선다)."""
    if not pcgoes.has_remote(board):
        return None
    try:
        return pcgoes.look(board, now)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return None


def _idle_band(v):
    if not v or not v["idle"]:
        return ""
    return (f'<div class="band" role="status" data-idle>{ui.icon("info")}<div>' + "".join(f"<p>{ui.esc(t)}</p>" for t in v["idle"]) + "</div></div>")


def _bad_link(name, n):
    return f'<a href="{ui.esc(ui.addr(f"/settings?pcck={urllib.parse.quote(name)}#sec-pc"))}">모자란 것 {n}</a>'


def _goes(p, v, now):
    """카드의 갈 일 칸 — 갈 수 있는 일, 못 가는 일과 까닭, 마지막으로 받은 일, 점검에서 모자란 수."""
    me = v and v["pcs"].get(p["name"])
    if not me:
        return ""
    rows = [("갈 수 있는 일", ui.esc(pcgoes.go_text(me)))]
    if me["no"]:
        rows.append(("못 가는 일", "".join(f'<p>{ui.esc(n["repo"])} {ui.esc(n["kind"])} <span class="u">{ui.esc(n["why"])}</span></p>' for n in me["no"])))
    rows.append(("마지막으로 받은 일", ui.esc(pcgoes.last_text(me["last"], now))))
    if me["bad"]:
        rows.append(("점검", _bad_link(p["name"], me["bad"])))
    return '<dl class="goes">' + "".join(f"<div><dt>{a}</dt><dd>{b}</dd></div>" for a, b in rows) + "</dl>"


def _kind_row(k, why):
    """종류 하나 — 갈 수 있는 PC, 확인 못 한 것. `why` 면(또는 갈 PC 가 하나도 없으면) 안 가는 PC 와 까닭도."""
    maybe = {m["pc"]: m["why"] for m in k["maybe"]}
    h = f'<p><b>{ui.esc(k["kind"])}</b> → {ui.esc(pcgoes.to_text(k))}</p>'
    h += "".join(f'<p class="s12">{ui.esc(pc)} — {ui.esc(w)}</p>' for pc, w in maybe.items() if pc not in k["shut"])
    if why or not k["to"]:
        h += "".join(f'<p class="s12">{ui.esc(n["pc"])} 로는 안 간다 — {ui.esc(n["why"])}</p>' for n in k["no"])
    return h


def _repo_row(r, now, why):
    name = f'<b class="rn">{ui.esc(r["name"])}</b>'
    if r["why"]:
        return f'<li>{name}<div class="rk"><p>선언을 못 읽어 모른다 — {ui.esc(r["why"])}</p></div></li>'
    if not r["kinds"]:
        return (f'<li data-bare>{name}<div class="rk"><p>{pcgoes.UNDECLARED}</p></div>'
                f'<a class="pbtn" href="{ui.esc(ui.addr(pcgoes.todo_path(urllib.parse.quote(r["key"]))))}" title="{ui.esc(r["name"])} 에서 PC 로 보낼 일을 찾아 선언하는 이슈">'
                f'{ui.icon("add")}정하는 이슈</a></li>')
    return (f'<li>{name}<div class="rk">{"".join(_kind_row(k, why) for k in r["kinds"])}'
            f'<p class="s12">마지막으로 PC 가 받은 일: {ui.esc(pcgoes.last_text(r["last"], now, repo=False))}</p></div></li>')


def _repos(v, now, *, why):
    """「저장소마다 PC 로 갈 일」 — 하나만 선언해도 PC 는 가끔 쓰이므로 저장소마다 한 줄씩 말한다."""
    if v is None:
        return ""
    h = '<section class="prepos" aria-labelledby="prepos-h"><h3 id="prepos-h">저장소마다 PC 로 갈 일</h3>'
    if not v["repos"]:
        return h + (f'<p>등록한 저장소가 없다 — PC 로 보낼 일은 저장소가 정한다. <a href="{ui.esc(ui.addr("/repos"))}">저장소</a>에서 더한다.</p></section>')
    said = [r for r in v["repos"] if r["kinds"] or r["why"]]
    bare = [r for r in v["repos"] if not r["kinds"] and not r["why"]]
    shown, rest = (bare, []) if len(bare) <= _BARE_SHOWN + 1 else (bare[:_BARE_SHOWN], bare[_BARE_SHOWN:])
    h += "<ul data-rows>" + "".join(_repo_row(r, now, why) for r in said + shown) + "</ul>"
    if rest:
        h += (f'<details class="pmore"><summary>{ui.icon("expand_more")}정해져 있지 않은 저장소 {len(rest)}곳 더</summary><ul data-rows>'
              + "".join(_repo_row(r, now, why) for r in rest) + "</ul></details>")
    return h + "</section>"


# ── 점검 칸(이슈 #20730) — 저장한 자리에서 모자란 것과 고치는 법을 본다 ────────────────────────────

def _check_group(head, tail):
    cls = {"✘": "no", "✔": "yes"}.get(head[:1], "note")
    out = f'<li class="{cls}"><p>{ui.esc(head[2:])}</p>'
    for t in tail:
        out += f'<code class="cmd">{ui.esc(t[2:])}</code>' if t.startswith("$ ") else f'<p class="fix">{ui.esc(t.removeprefix("→ "))}</p>' if t.startswith("→") else (
            f'<code class="cmd">{ui.esc(t)}</code>' if t.startswith("command=") else f'<p class="fix">{ui.esc(t)}</p>')
    return out + "</li>"


def check_body(token, p, got, now, v=None):
    """점검 칸의 속 — `p` 는 보드 항목, `got` 은 `KEEPER.view()` 의 그 PC 값이나 None. 도는 중이면 `data-busy` 가 서고 `web/pcs.js` 가 다시 받는다.
    `v`(`goes_of`)가 있으면 이 PC 로 못 가는 일도 모자란 것으로 센다 — 점검은 PC 만 봐서, 종류가 요구하는 프로그램이 없어도 「모자란 것이 없다」고 한다."""
    name = ui.esc(p["name"])
    if got and got.get("ssh") not in (None, p["ssh"]) and not got["busy"]:
        got = None                                      # 옛 주소의 답이다
    again = (f'<form method="post" action="{ui.esc(ui.addr(CHECK_PATH))}">{_hidden(token, p["name"], SETTINGS_BACK)}'
             f'<button class="pbtn" type="submit">{ui.icon("refresh")}다시 점검</button></form>')
    if got and got["busy"]:
        see = f"/settings?pcck={urllib.parse.quote(p['name'])}#sec-pc"
        return (f'<div class="ckh" data-busy><h3>{name} 점검</h3><span class="st mut">{ui.icon("progress_activity")}점검하는 중</span></div>'
                f'<p class="s12">그 PC 를 불러 필요한 것이 있는지 본다. 끝나면 여기에 결과가 선다. <a href="{ui.esc(ui.addr(see))}">다시 보기</a></p>')
    if not got or not got.get("at"):
        return f'<div class="ckh"><h3>{name} 점검</h3><span class="st mut">아직 안 봤다</span>{again}</div>'
    bad, rest = pccheck.split(got["lines"])
    note = [g for g in rest if g[0] == pcs.CHECK_SESSION_NOTE]
    rest = [g for g in rest if g not in note]
    bad += [(f'✘ {n["repo"]} {n["kind"]} — 이 PC 로 못 간다', [f'→ {n["why"]}']) for n in ((v or {"pcs": {}})["pcs"].get(p["name"]) or {}).get("no") or ()]
    st = (f'<span class="st wr">{ui.icon("warning")}모자란 것 {len(bad)}</span>' if bad else f'<span class="st ok">{ui.icon("check_circle")}모자란 것이 없다</span>')
    h = f'<div class="ckh"><h3>{name} 점검</h3>{st}<span class="s12">{_when(got["at"], now)} 에 봤다</span>{again}</div>'
    h += "".join(f'<p class="cknote">{ui.esc(g[0][2:])}</p>' for g in note)
    if bad:
        h += '<ul class="ck">' + "".join(_check_group(*g) for g in bad) + "</ul>"
    if rest:
        h += (f'<details class="pmore"><summary>{ui.icon("expand_more")}갖춘 것과 알림 {len(rest)}</summary><ul class="ck">' + "".join(_check_group(*g) for g in rest) + "</ul></details>")
    return h


def check_box(token, p, got, now, v=None):
    """점검 칸 한 벌 — 속이 바뀌어도 이 상자는 남아 읽어 주는 기계가 결과를 듣는다."""
    src = ui.esc(ui.addr(f"{CHECK_PATH}?name={urllib.parse.quote(p['name'])}"))
    return f'<div class="pcs pc-ck" data-pcck="{src}" aria-live="polite">{check_body(token, p, got, now, v)}</div>'


def check_reply(name, token, now):
    """`GET CHECK_PATH?name=` 의 조각, 등록 안 된 이름이면 None."""
    board = pcs.current_board(now)
    p = next((p for p in board if p["name"] == name), None)
    if p is None:
        return None
    got = pccheck.KEEPER.view().get(name)
    return check_body(token, p, got, now, None if got and got["busy"] else goes_of(board, now))      # 도는 동안은 1.5초마다 불린다


# ── 카드 ──────────────────────────────────────────────────────────────────────

def _hidden(token, name, back=PATH):
    return (f'<input type="hidden" name="token" value="{ui.esc(token)}">'
            f'<input type="hidden" name="name" value="{ui.esc(name)}">'
            f'<input type="hidden" name="back" value="{ui.esc(back)}">')


def _menu(p, now, token, label, back=PATH):
    """빼 두기 메뉴 — 제품 `details.rowmenu` 꼴. 항목마다 풀리는 시각을 지금 시각으로 셈한다(결정 5)."""
    name = p["name"]
    n = len(p.get("runs") or [])
    moving = f"도는 실행 {n}건은 다른 PC 로 옮긴다 — " if n else ""
    items = []
    for i, (val, word) in enumerate(DURATIONS, 1):
        tm = "기한 없음" if val == "until_on" else _when(pcs.parse_for(val, now), now) + " 까지"
        items.append(f'<button class="mi" role="menuitem" type="submit" name="for" value="{val}">'
                     f'<span class="n">{i}</span><span>{word}</span><span class="tm">{ui.esc(tm)}</span></button>')
    return (f'<details class="rowmenu pmenu"><summary class="pbtn" aria-haspopup="menu" title="{ui.esc(label)} (o)">'
            f'{ui.esc(label)}{ui.icon("expand_more")}</summary>'
            f'<div class="rmenu" role="menu" aria-label="{ui.esc(name)} {ui.esc(label)}">'
            f'<p class="hd">{ui.esc(name)} 에 새 일을 보내지 않는다 — {moving}풀리는 시각</p>'
            f'<form method="post" action="{ui.esc(ui.addr(FORM_PATHS[FORM_OPS.index("off")]))}">'
            f'{_hidden(token, name, back)}{"".join(items)}</form></div></details>')


def _acts(p, now, token, back=PATH):
    """빼 두기 단추 한 벌 — 현황 카드(`back` 은 이 화면)와 설정 고치기 판(`back` 은 `/settings`)이 같이 쓴다."""
    if "off" in _codes(p):
        return ('<div class="pacts">'
                f'<form class="onf" method="post" action="{ui.esc(ui.addr(FORM_PATHS[FORM_OPS.index("on")]))}">'
                f'{_hidden(token, p["name"], back)}<button class="pbtn" type="submit" data-on title="다시 쓰기 (o)">'
                f'{ui.icon("play_arrow")}다시 쓰기</button></form>{_menu(p, now, token, "기한 바꾸기", back)}{_perf_link(p, back)}</div>')
    return f'<div class="pacts">{_menu(p, now, token, "빼 두기", back)}{_perf_link(p, back)}</div>'


def _perf_link(p, back):
    """그 PC 의 성능 판으로 가는 글 링크(이슈 #20559 판단 19) — 현황 카드에만. 설정 고치기 판은 등록을 고치는 자리다."""
    if back != PATH:
        return ""
    return f'<a class="perf-go" href="{ui.esc(ui.addr(perf_view.PATH + "?pc=" + p["name"]))}">성능 보기</a>'


def _vals(p, line=None):
    s = p["sample"]
    l15 = s.get("load15_core")
    over15 = l15 is not None and l15 > pcs.LOAD15_PER_CORE_MAX
    av = s.get("mem_avail_pct")
    over_av = av is not None and av < pcs.MEM_AVAIL_MIN_PCT
    pm = s.get("psi_mem60")
    over_pm = pm is not None and pm > pcs.PSI_MEM60_MAX

    over = ' class="over"'

    def b(text, hot=False):
        return f'<b{over if hot else ""}>{text}</b>'

    def kv(dt, dd):
        return f'<div class="kv"><dt>{dt}</dt><dd>{dd}</dd></div>'
    free, slots = _seats(p, line)
    return ('<dl class="vals">'
            + kv("빈 실행 자리", b(linewords.UNREAD) if free is None else f'{b(free)} / {slots}')
            + kv('부하 <span class="u">코어당</span>',
                 f'{b(_num(s.get("load5_core"), "{:.2f}"))} <span class="u">5분{" 바쁨" if p.get("crowded") else ""}</span> · '
                 f'<span{over if over15 else ""}>{_num(l15, "{:.2f}")}</span> <span class="u">15분</span>')
            + kv("CPU 기다림", f'{b(_pct(s.get("psi_cpu60")))} <span class="u">1분</span>')
            + kv("쓸 수 있는 메모리", f'{b(_gib(s.get("mem_avail")), over_av)} / {_gib(s.get("mem_total"))} <span class="u">GiB</span>')
            + kv("메모리 기다림", f'{b(_pct(pm), over_pm)} <span class="u">1분</span>')
            + "</dl>")


def _why(p, now):
    """까닭 칸(결정 3·4·30) — 알릴 PC 만 위험색, 손볼 것·과부하는 주의색, 그 밖은 옅은 회색. 까닭이 없으면 빈 글."""
    if not p["reasons"]:
        return ""
    box = "dg" if _alerting(p) else ("wr" if status(p)[2] == "wr" else "")
    return (f'<ul class="why{" " + box if box else ""}">'
            + "".join(f'<li><span class="t">{ui.esc(r["text"])}</span><span class="h">{ui.esc(hint(r["code"], p, now))}</span></li>'
                      for r in p["reasons"]) + "</ul>")


_RUNS_SHOWN = 3


def _jobs_tag(p):
    """받는 일의 짧은 글 — 세션이 뜰 수 없는 PC 면 「세션까지」로 저장했어도 무거운 실행만이다(까닭은 곁의 글이 말한다)."""
    return "세션까지" if p["jobs"] == "session" and p.get("session_up") else "무거운 실행만"


def _line_pruns(p, line, board):
    """줄이 켜진 카드의 아래쪽(판단서 9절) — 도는 것, 이 PC 가 받을 수 있는 기다림, 「줄에서 보기」."""
    name = p["name"]
    here = next((x["name"] for x in board if x.get("ssh") == "local"), "tower")

    def what(r):
        return " ".join(f"#{i}" for i in r["issue_ids"]) or linewords.name(r, here)

    def when(r):
        return "시작하는 중" if r["state"] == "called" else linewords.ago(line["now"] - r["started"])
    runs = _on_pc(p, line)
    lis = [f'<li>{ui.esc(f"{linewords.who(r)} · {what(r)} · {when(r)}")}</li>' for r in runs[:_RUNS_SHOWN]]
    if len(runs) > _RUNS_SHOWN:
        lis.append(f"<li>… 그리고 {len(runs) - _RUNS_SHOWN}건</li>")
    waits = [r for r in line["waiting"] if name in r["can"]]
    if line["halted"] and (p["takes"] or waits):
        lis.append("<li>줄이 멈춰 있다</li>")
    elif waits:
        lis.append(f'<li class="h">기다림 {len(waits)}건</li>')
        for r in waits[:_RUNS_SHOWN]:
            waited = f" · {linewords.ago(line['now'] - r['came'])}" if r["came"] else ""
            lis.append(f'<li><b>{r["no"]}번째</b> {ui.esc(what(r) + waited)}</li>')
        if len(waits) > _RUNS_SHOWN:
            lis.append(f"<li>외 {len(waits) - _RUNS_SHOWN}건</li>")
    # 안 받는 PC — 과부하만인 PC 는 머지를 받으므로 「안 받는 PC」가 아니다(`heavyline.open_pcs`)
    again = 0 if name in heavyline.open_pcs(line["pcs"]) else sum(name in r["cands"] and name not in r["can"] for r in line["waiting"])
    if again:
        lis.append(f'<li class="h">다시 쓰면 받을 기다림 {again}건</li>')
    h = '<ul class="pruns">' + "".join(lis) + "</ul>" if lis else ""
    if runs or waits or again:
        h += f'<div><a class="ln-go" href="{ui.esc(ui.url("/merge#line"))}">줄에서 보기</a></div>'
    return h


def _pruns(p, now):
    """도는 실행 줄(이슈 #20228 판 3) — 오래 돈 순 셋까지 `<저장소> <종류> · #<이슈> · <n>분째`, 넘으면 `… 그리고 n건`. 그 아래 이 PC 의
    자리를 기다리는 실행 셋까지 `기다림 · <저장소> <종류> · #<이슈> · <n>분`(이슈 #20631). 둘 다 없으면 빈 글."""
    runs = sorted(p.get("runs") or [], key=lambda r: pcs.run_started(r, now))
    waits = sorted(p.get("waits") or [], key=lambda w: -w["mins"])
    if not runs and not waits:
        return ""

    def line(r, tail, head=""):
        bits = [head, f'{r.get("repo") or ""} {r.get("kind") or ""}'.strip(), f'#{r["issue_id"]}' if r.get("issue_id") else "", tail]
        return f'<li>{ui.esc(" · ".join(b for b in bits if b))}</li>'
    lis = [line(r, f"{pcs.run_mins(r, now)}분째") for r in runs[:_RUNS_SHOWN]]
    if len(runs) > _RUNS_SHOWN:
        lis.append(f"<li>… 그리고 {len(runs) - _RUNS_SHOWN}건</li>")
    lis += [line(w, f'{w["mins"]}분' if w["mins"] else "", "기다림") for w in waits[:_RUNS_SHOWN]]
    if len(waits) > _RUNS_SHOWN:
        lis.append(f"<li>… 그리고 기다림 {len(waits) - _RUNS_SHOWN}건</li>")
    return '<ul class="pruns">' + "".join(lis) + "</ul>"


def _card(p, now, token, line=None, board=(), v=None):
    name = p["name"]
    word, ic, tone = _state(p, line)
    meta = ["이 머신" if p["ssh"] == "local" else p["ssh"], _ON.get(p["on_mode"], p["on_mode"]), f'차례 {p["rank"]}']
    if p["jobs"] == "session":
        meta.append(f'세션 자리 {p["session_slots"]}' if p.get("session_up") else pcs.SESSION_NOT_YET)
    if p.get("only_on_power"):
        meta.append("전원에 꽂혔을 때만")
    if p.get("only_on_net"):
        meta.append(f'사내망 {p["only_on_net"]}')
    if p.get("at"):
        meta.append(_when(p["at"], now, secs=True) + " 잼")
    h = (f'<section class="card pc-card" data-pc-name="{ui.esc(name)}" id="pc-{ui.esc(name)}" tabindex="-1" '
         f'aria-label="{ui.esc(name)} {word}">'
         f'<div class="ph2"><a class="nm" href="{ui.esc(ui.addr("/settings#pc-edit-" + name))}" '
         f'title="설정에서 {ui.esc(name)} 고치기">{ui.esc(name)}</a>'
         f'<span class="tag">{_jobs_tag(p)}</span>'
         # 「시험 도는 중」의 그림은 멈춰 있다(9절) — 도는 그림은 「재는 중」 몫이다
         f'<span class="st {tone}">{ui.icon(ic, spin=False if word == "시험 도는 중" else None)}{word}</span></div>'
         f'<p class="meta">{" · ".join(ui.esc(m) for m in meta)}</p>')
    h += _why(p, now)
    if p.get("sample"):
        h += _vals(p, line)
    elif p.get("kind") is not None and p.get("kind") != "ok":
        h += '<p class="novals">값 없음 — 닿으면 다음에 잴 때 찬다</p>'
    tail = _line_pruns(p, line, board) if _lined(line) else _pruns(p, now)
    return h + tail + _goes(p, v, now) + _acts(p, now, token) + "</section>"


def _glance(board, line=None):
    """폰 한눈 줄(결정 28) — PC 마다 두 줄. 받으면 부하·쓸 수 있는 메모리, 안 받으면 첫 까닭. 줄 전체가 그 카드로 간다."""
    out = []
    for p in board:
        word, ic, tone = _state(p, line)
        free, slots = _seats(p, line)
        seats = linewords.UNREAD if free is None else f"{free} / {slots}"
        s = p.get("sample") or {}
        if p["takes"] and s:
            l2 = f'부하 {_num(s.get("load5_core"), "{:.2f}")} · 메모리 {_gib(s.get("mem_avail"))} GiB 쓸 수 있음'
        else:
            l2 = p["reasons"][0]["text"] if p["reasons"] else ""
        out.append(f'<li><a href="#pc-{ui.esc(p["name"])}" data-jump>'
                   f'<span class="msr st {tone}" aria-hidden="true">{ic}</span>'
                   f'<span class="l1"><b>{ui.esc(p["name"])}</b><span class="st {tone}">{word}</span></span>'
                   f'<span class="fr">빈 자리 {seats}</span><span class="l2">{ui.esc(l2)}</span></a></li>')
    return '<ul class="glance" aria-label="PC 한눈에">' + "".join(out) + "</ul>"


def _stale_band(board, now):
    """값 멈춤 띠(결정 26·K1) — 닿은 PC 의 보드 항목 `at`(콘솔 쪽 회차 벽시계) 가운데 가장 새것도 `STALE_S` 넘게 묵었으면.
    모두 안 닿으면 띠를 안 낸다. PC 시계(`sample.at`)는 어긋날 수 있어 보지 않는다."""
    ats = [p["at"] for p in board if p.get("reach") and p.get("at") is not None]
    if not ats or now - max(ats) <= STALE_S:
        return ""
    return (f'<div class="band" role="status">{ui.icon("schedule")}<div>값이 2분 넘게 안 바뀌었다 — 마지막 잰 시각 '
            f'{_when(max(ats), now, secs=True)}. 콘솔의 재는 일이 섰을 수 있다(콘솔을 다시 띄우면 돈다).</div></div>')


def _settings_link(text="설정 › PC"):
    return f'<a href="{ui.esc(ui.addr(SETTINGS_HREF))}">{text}</a>'


def _body(board, now, token, error, line=None, v=None):
    if board is None:
        return (f'<div class="band dg" role="alert">{ui.icon("report_problem")}<div><p><b>PC 값을 못 읽었다</b> — '
                f'{ui.esc(error or "모름")}</p><p class="s12">등록은 {_settings_link()} 에서 본다 · 30초 뒤 다시 읽는다</p></div></div>')
    if not board:
        return ('<div class="pempty"><p>등록한 PC 가 없다 — 무거운 실행을 나눠 받을 PC 를 설정에서 더한다. '
                '이 머신은 ssh 대상 <code>local</code> 이다.</p>'
                f'<a class="pbtn" href="{ui.esc(ui.addr(SETTINGS_HREF))}">{ui.icon("add")}PC 더하기</a></div>')
    taking = [p for p in board if p["takes"]]
    nots = [p for p in board if not p["takes"]]
    h = _stale_band(board, now) + _idle_band(v)
    frees = [_seats(p, line)[0] for p in (board if line else taking)]     # 줄이 켜지면 닫힌 PC 는 0 이라 다 더해도 열린 PC 의 수다
    h += (f'<div class="sum"><p>일을 받는 PC <b class="num">{len(taking)}</b> / {len(board)} · '
          f'빈 실행 자리 <b class="num">{linewords.UNREAD if None in frees else sum(frees)}</b></p>')
    if nots:
        h += ('<p class="sumwhy">안 받는 PC — '
              + " · ".join(f'<a href="#pc-{ui.esc(p["name"])}" data-jump>{ui.esc(p["name"])}</a> {status(p)[0]}' for p in nots)
              + "</p>")
    h += _glance(board, line) + "</div>"
    h += '<div class="pgrid" data-rows>' + "".join(_card(p, now, token, line, board, v) for p in board) + "</div>" + _repos(v, now, why=False)
    h += (f'<p class="foot">과부하 — 15분 부하 코어당 {pcs.LOAD15_PER_CORE_MAX:g} · 메모리 기다림(1분) {pcs.PSI_MEM60_MAX:g}% · '
          f'쓸 수 있는 메모리 {pcs.MEM_AVAIL_MIN_PCT:g}% 가운데 하나를 넘으면. 바쁨으로 뜬 PC 도 일을 받지만 도는 실행이 없는 PC, 안 바쁜 PC 순으로 먼저 받는다. '
          f'늘 켜 둔 PC 가 닿지 않으면 5분 점검에서 두 번 이어진 뒤 '
          f'알린다. 등록은 {_settings_link()}.</p>')
    return h


def copy_words(pc, registered, now, *, when=None, brief=False):
    """사본 PC 한 줄(이슈 #20676) — `(탈이 났나, HTML 조각)`, `copy.pc` 가 비었으면 None. `registered` 는 고를 수 있는 PC 이름이다.

    `when(epoch)` 은 마지막 사본의 때를 적는 꼴이다(기본은 `ui.ts`). `brief` 는 배치 타일 꼬리 몫 — PC 이름과 까닭 글 없이 상태만
    적는다(꼬리는 두 줄에서 말줄임이다)."""
    if not pc:
        return None
    name = ui.esc(pc)
    if pc not in registered:
        return True, f"등록 안 된 PC: {name} — 사본을 보내지 않는다"
    st = copystate.status(pc, now)
    parts = [] if brief else [f"사본 PC <b>{name}</b>"]
    if st["ok_at"] is not None:
        at = datetime.datetime.fromtimestamp(st["ok_at"])
        parts.append("마지막 사본 " + (when(at) if when else
                                   ui.ts(at.isoformat(timespec="seconds"), now=datetime.datetime.fromtimestamp(now))))
    if st["running"]:
        parts.append("처음 사본을 보내는 중" if st["first"] else "보내는 중")
    elif st["ok_at"] is None:
        # 상태 파일이 깨졌으면 보낸 적이 있는지 모른다 — 「없다」로 말하지 않는다
        parts.append("보낸 사본이 있는지 모른다" if st["secrets_lost"] else "아직 다 보낸 사본이 없다")
    if st["late"]:
        parts.append("늦음")
    if not brief:
        parts += ["떠 두기에서 " + ui.esc(s["err"]) for s in st["steps"] if s["name"] == "떠 두기" and s["ok"] and s.get("err")]
    if st["error"]:
        parts.append("실패" if brief else "실패 — " + ui.esc(st["error"]))
    return bool(st["late"] or st["error"]), " · ".join(parts)


def copy_note(pc, registered, now):
    """설정 화면 「사본을 둘 PC」 칸 밑 조각."""
    words = copy_words(pc, registered, now)
    if words is None:
        return ""
    bad, text = words
    if bad:
        return f'<p class="set-err" data-copy>{ui.icon("report_problem")}<span>{text}</span></p>'
    return f'<div class="meta" data-copy>{text}</div>'


def _copy_band(board, now):
    """현황 PC 탭 카드 위의 사본 한 줄. 끔이거나 등록·설정을 못 읽었으면 없다."""
    if board is None:
        return ""
    try:
        pc = pcs._setting("copy.pc")
    except sqlite3.Error:
        return ""
    words = copy_words(pc, {p["name"] for p in board if p["ssh"] != "local"}, now)
    if words is None:
        return ""
    bad, text = words
    if bad:
        return f'<div class="band dg" data-copy>{ui.icon("report_problem")}<div><p>{text}</p></div></div>'
    return f'<div class="sum" data-copy><p>{text}</p></div>'


def render_page(board, *, bad, warn, now, token, error="", line=None, goes=None):
    """현황 PC 탭 한 장. `board` 는 `pcs.current_board` 꼴, 못 읽었으면 None(그때 `error` 가 까닭 글). `bad`·`warn` 은 다른 두 탭의
    표지(`perf_view.tabs`). `line` 은 `linestate.for_view` 의 것이다(시험 줄, 이슈 #2669), `goes` 는 `goes_of` 의 답이다. 쪽 전체가 `REFRESH_S` 마다 다시 그려지고 메뉴가 열려 있으면 `web/fresh.js` 가 미룬다.
    키(`o`·메뉴 `1~4`)와 한눈 줄 누름의 포커스 옮기기는 `web/pcs.js`, 메뉴 바깥 누름·Esc·화살표는 `web/rowmenu.js` 다."""
    if line and line.get("on") is False:      # 꺼진 줄은 겹쳐 그릴 것이 없다
        line = None
    body = (f"<style>{ui.INFRA_CSS}{ui.PCS_CSS}</style>"
            + perf_view.tabs("pc", bad=bad, warn=warn, sub=f"{REFRESH_S}초마다 · {_when(now, now, secs=True)}", pc_bad=trouble(board))
            + f'<div class="pcs" data-pcs>{_copy_band(board, now)}{_body(board, now, token, error, line, goes)}</div>'
            + f"<script>{ui.ROWMENU_JS}</script><script>{ui.PCS_JS}</script>")
    return ui.page("현황", body, active="/infra", recent="현황 · PC", refresh=REFRESH_S)


# ── 설정 화면 「PC」 카드(작업 9, 결정 17~22·35·39~41) ──────────────────────────────
# 저장 폼(`set-form`) 밖이다 — 동작마다 제 폼으로 `FORM_PATHS` 를 바로 쏘고(즉시 저장), 성공하면 303 으로 `/settings#sec-pc` 에 돌아와 판이 닫힌다.
# 고치기 판은 서버가 PC 마다(+ 새 PC) 다 그려 두고 CSS `:target` 으로 하나만 보인다(스크립트 없이 돈다).

SETTINGS_BACK = "/settings"
NEW_ID = "pc-new"          # 새 PC 판의 주소 — `pc-edit-<이름>` 꼴이 아니라서 어떤 PC 이름과도 안 겹친다(이름 `new` 도 제 판을 가진다)
_PAT_NAME = r"[a-z0-9][a-z0-9\-]{0,23}"
_PAT_SSH = r"local|([A-Za-z0-9][A-Za-z0-9._\-]{0,31}@)?[A-Za-z0-9][A-Za-z0-9.\-]{0,252}"
_PAT_NET = r"[0-9]{1,3}(\.[0-9]{1,3}){3}(/[0-9]{1,2})?"
_PAT_DIR = r"\/[A-Za-z0-9._\/\-]{1,200}"   # 앞 `\/` — `/` 로 시작하는 속성값은 「접두 없는 주소」 그물(test_base_path)이 센다
_NEW_DEFAULTS = {"ssh": "", "slots": 1, "jobs": "run", "session_slots": 0, "on_mode": "always", "only_on_power": 0,
                 "only_on_net": "", "wd_dir": ""}


def _hid(token, back=SETTINGS_BACK):
    return (f'<input type="hidden" name="token" value="{ui.esc(token)}">'
            f'<input type="hidden" name="back" value="{ui.esc(back)}">')


def _fld(label, ctl, help_="", *, fid=None, gid=None):
    """칸 하나 — 글 칸은 `<label for=fid>`, 고르기 칸(라디오·조건)은 `role=group` + 이름 글(`gid` 를 `aria-labelledby` 가 가리킨다)."""
    if fid:
        lb = f'<label class="pc-lb" for="{ui.esc(fid)}">{label}</label>'
        grp = ""
    else:
        lb = f'<span class="pc-lb" id="{ui.esc(gid)}">{label}</span>'
        grp = f' role="group" aria-labelledby="{ui.esc(gid)}"'
    hp = f'<span class="pc-hp">{help_}</span>' if help_ else ""
    return f'<div class="pc-f"{grp}>{lb}<div class="pc-ctl">{ctl}{hp}</div></div>'


def _radios(name, cur, opts, shut=()):
    """`shut` 은 고를 수 없는 값들이다 — 지금 고른 값은 막지 않는다(막으면 폼이 그 칸을 안 보낸다)."""
    return ('<div class="pc-opts">'
            + "".join(f'<label class="pc-o{" shut" if v in shut and v != cur else ""}"><input type="radio" name="{name}" value="{ui.esc(v)}"'
                      f'{" checked" if v == cur else " disabled" if v in shut else ""}>{w}</label>'
                      for v, w in opts) + "</div>")


def _num_input(fid, name, lo, hi, val):
    return (f'<input type="number" id="{ui.esc(fid)}" name="{name}" required min="{lo}" max="{hi}" step="1" value="{ui.esc(val)}">')


def _text_input(fid, name, val, *, pat, req=False, extra=""):
    return (f'<input type="text" id="{ui.esc(fid)}" name="{name}"{" required" if req else ""} value="{ui.esc(val)}" pattern="{ui.esc(pat)}" '
            f'autocomplete="off" spellcheck="false" placeholder=" "{extra}>')


def _form(token, row, *, new, rank):
    """등록 칸 한 벌 — 고치기 폼(`/settings/pc/update`, 이름은 숨김)과 더하기 폼(`/settings/pc/add`, 이름 칸). 칸 이름은 표 칸이다.
    브라우저가 먼저 막는다 — 범위·꼴이 `pcs.validate` 와 같다(결정 39). 쓰이지 않는 칸도 잠그지 않는다(결정 22)."""
    v = {**_NEW_DEFAULTS, "rank": rank, **(row or {})}
    p = "pcf_new" if new else "pcf-" + row["name"]
    h = (f'<form class="pc-form" method="post" action="{ui.esc(ui.addr(FORM_PATHS[FORM_OPS.index("add" if new else "update")]))}"'
         f' data-draft="{"pc-new" if new else "pc:" + ui.esc(row["name"])}">'
         + _hid(token))
    if new:
        h += _fld("이름", _text_input(f"{p}-name", "name", "", pat=_PAT_NAME, req=True, extra=' maxlength="24"'),
                  "영소문자·숫자·<code>-</code> 24자. 정한 뒤에는 못 바꾼다 — <code>bin/pc</code> 와 화면이 부르는 이름이다", fid=f"{p}-name")
    else:
        h += f'<input type="hidden" name="name" value="{ui.esc(row["name"])}">'
    h += _fld("ssh 대상", _text_input(f"{p}-ssh", "ssh", v["ssh"], pat=_PAT_SSH, req=True),
              "이 머신은 <code>local</code>. 사내 직결 이름(<code>사용자@이름.local</code>)으로 적으면 사내망을 벗어날 때 저절로 빠진다. "
              "키와 토큰은 이 폼이 받지 않는다", fid=f"{p}-ssh")
    up = bool(v.get("session_up"))                        # 세션이 뜰 수 있는 PC 인가(`pcs.session_pcs`) — 이어지면 아래 글과 막음이 저절로 풀린다
    h += _fld("받는 일", _radios("jobs", v["jobs"], [("run", "무거운 실행만"), ("session", "세션까지")], shut=() if up else ("session",)),
              "무거운 실행만 — 저장소가 정해 둔 시험·빌드만 간다 · 세션까지 — " + (
                  "이슈의 「PC」 칸에서 이 PC 를 고르면 세션도 여기에 뜬다" if up else
                  "<b>아직 안 된다.</b> " + ("그렇게 저장해 두었지만 지금은 무거운 실행만 간다" if v["jobs"] == "session" else "이 PC 에 세션을 띄울 수 있게 되면 고를 수 있다")),
              gid=f"{p}-jobs-l")
    h += _fld("실행 자리", _num_input(f"{p}-slots", "slots", 0, 64, v["slots"]),
              "동시에 돌 무거운 실행 수(0~64). <code>bin/pc check</code> 가 코어·메모리로 자리 수를 제안한다", fid=f"{p}-slots")
    if up:
        h += _fld("세션 자리", _num_input(f"{p}-ss", "session_slots", 0, 16, v["session_slots"]),
                  "동시에 뜰 세션 수(0~16). 이 수로 막는 것은 아직 안 된다 — 적어 둘 뿐이다. 받는 일이 무거운 실행만이면 0 으로 저장된다", fid=f"{p}-ss")
    else:
        kept = f' 「세션까지」로 두는 동안은 저장해 둔 {v["session_slots"]} 이 남는다.' if v["session_slots"] else ""
        h += _fld("세션 자리", f'<input type="hidden" name="session_slots" value="{ui.esc(v["session_slots"])}"><span class="pc-na">아직 안 된다</span>',
                  f"이 PC 에 세션이 뜰 수 있게 되면 여기에 수를 적는다.{kept}", gid=f"{p}-ss-l")
    h += _fld("켜 두는 방식", _radios("on_mode", v["on_mode"], [("always", "늘 켜 둠"), ("sometimes", "가끔 켬")]),
              "늘 켜 둠 — 닿지 않으면 5분 점검 두 번 뒤 알린다 · 가끔 켬 — 꺼져도 알리지 않는다", gid=f"{p}-on-l")
    h += _fld("차례", _num_input(f"{p}-rank", "rank", 1, 999, v["rank"]),
              ("새 PC 는 지금 맨 끝 다음 차례로 채워 둔다. " if new else "") + "작을수록 먼저 고른다(1~999). 같으면 이름 순", fid=f"{p}-rank")
    net = _text_input(f"{p}-net", "only_on_net", v["only_on_net"], pat=_PAT_NET, extra=' aria-label="사내망 대역"')
    h += _fld("쓸 조건",
              f'<label class="pc-o"><input type="checkbox" name="only_on_power" value="1"{" checked" if v["only_on_power"] else ""}>'
              f'전원에 꽂혔을 때만</label><span class="pc-sub">사내망 대역 — 비우면 안 본다</span>{net}',
              "둘 다 적으면 둘 다 맞아야 받는다. 대역은 바깥에서도 닿는 길(wg0 같은)로 적은 PC 만 쓴다 — 예 <code>192.0.2.0/24</code>",
              gid=f"{p}-cond-l")
    h += _fld("PC 쪽 관제소 디렉터리", _text_input(f"{p}-wd", "wd_dir", v["wd_dir"], pat=_PAT_DIR),
              "세션이 뜨는 PC 에서 쓸 자리다. 아직 읽는 곳이 없어 비워도 된다", fid=f"{p}-wd")
    word, ic = ("더하기", "add") if new else ("이 PC 저장", "save")
    return (h + f'<div class="pc-fbtns"><button class="pbtn" type="submit">{ui.icon(ic)}{word}</button>'
            f'<a class="pbtn" href="#sec-pc">그만</a></div></form>')


def _delete_box(token, name):
    """지우기 확인(결정 20) — `<details>` 요약이 「지우기」 ↔ 「그만」으로 바뀌고, 펼치면 한 문장과 한 단추. 도는 것 잠금은 판 3 몫이다."""
    import repo_state       # 함수 안 — 조사 도우미만 쓴다
    n = ui.esc(name)
    eul = ui.esc(repo_state.josa(name, "을", "를")[len(name):].strip())
    return (f'<details class="pc-del"><summary class="pbtn dg"><span class="when-closed">{ui.icon("delete")}{n} 지우기</span>'
            f'<span class="when-open">그만</span></summary>'
            f'<div class="pc-cf" role="group" aria-label="{n} 지우기 확인"><p><b>{n}</b> {eul} 등록에서 지운다. '
            f'PC 쪽 키 줄과 pcagent 는 그 PC 에서 따로 지운다(설치 안내 「되돌리기」).</p>'
            f'<form method="post" action="{ui.esc(ui.addr(FORM_PATHS[FORM_OPS.index("delete")]))}">'
            f'{_hid(token)}<input type="hidden" name="name" value="{n}">'
            f'<button class="pbtn dg" type="submit">{ui.icon("delete")}{n} {eul} 지운다</button></form></div></details>')


def _on_cells(p):
    cond = [_ON.get(p["on_mode"], p["on_mode"])]
    if p.get("only_on_power"):
        cond.append("전원에 꽂혔을 때만")
    if p.get("only_on_net"):
        cond.append(f'사내망 {p["only_on_net"]}')
    return cond


def _jobs_slots(p):
    """받는 일과 자리 → `(한 줄, 덧붙일 말)`. 세션이 뜰 수 없는 PC 의 세션 자리 수는 싣지 않는다 — 되는 것처럼 읽힌다."""
    up = p["jobs"] == "session" and p.get("session_up")
    return (f'{_jobs_tag(p)} · 실행 {p["slots"]}' + (f' · 세션 {p["session_slots"]}' if up else ""),
            pcs.SESSION_NOT_YET if p["jobs"] == "session" and not up else "")


def _bad_note(p, v):
    n = v and (v["pcs"].get(p["name"]) or {}).get("bad")
    return f'<span class="pc-s12 pc-bad">점검에서 모자란 것 {n}</span>' if n else ""


def _st_html(p):
    word, ic, tone = status(p)
    return f'<span class="st {tone}">{ui.icon(ic)}{word}</span>'


def _reg_row(p, v=None):
    jobs, not_yet = _jobs_slots(p)
    n = ui.esc(p["name"])
    first = f'<span class="pc-s12">{ui.esc(p["reasons"][0]["text"])}</span>' if p["reasons"] else ""
    ssh = "이 머신 · local" if p["ssh"] == "local" else p["ssh"]
    return (f'<tr data-pc-name="{n}"><td class="n">{p["rank"]}</td>'
            f'<td class="nw"><a class="pc-nm" href="#pc-edit-{n}" title="{n} 고치기 (Enter)"><b>{n}</b></a></td>'
            f'<td><span class="pc-s12">{ui.esc(ssh)}</span></td>'
            f'<td><span class="nw">{ui.esc(jobs)}</span>{f"""<span class="pc-s12">{ui.esc(not_yet)}</span>""" if not_yet else ""}</td>'
            f'<td>{" · ".join(ui.esc(c) for c in _on_cells(p))}</td><td>{_st_html(p)}{first}{_bad_note(p, v)}</td>'
            f'<td class="go"><a class="pbtn" href="#pc-edit-{n}">{ui.icon("edit")}고치기</a></td></tr>')


def _reg_item(p, v=None):
    jobs, not_yet = _jobs_slots(p)
    n = ui.esc(p["name"])
    ssh = "이 머신" if p["ssh"] == "local" else p["ssh"]
    l2 = " · ".join(x for x in (ssh, jobs.partition(" · ")[2], _ON.get(p["on_mode"], p["on_mode"]), not_yet) if x)
    return (f'<li data-pc-name="{n}"><a href="#pc-edit-{n}"><span><b>{n}</b> <span class="pc-s12">{_jobs_tag(p)}</span></span>'
            f'{_st_html(p)}<span class="l2">{ui.esc(l2)}{_bad_note(p, v)}</span></a></li>')


def _edit_panel(p, now, token, rank, got=None, v=None):
    n = ui.esc(p["name"])
    return (f'<div class="pc-ed" id="pc-edit-{n}" tabindex="-1"><div class="pc-eh"><h3>{n} 고치기</h3><a class="pc-end" href="#sec-pc">그만</a></div>'
            f'<div class="pcs pc-now">{_st_html(p)}{_why(p, now)}{_acts(p, now, token, SETTINGS_BACK)}</div>'
            + check_box(token, p, got, now, v)
            + _form(token, p, new=False, rank=rank) + f'<div class="pc-delwrap">{_delete_box(token, p["name"])}</div></div>')


def _new_panel(token, rank):
    return (f'<div class="pc-ed" id="{NEW_ID}" tabindex="-1"><div class="pc-eh"><h3>새 PC</h3><a class="pc-end" href="#sec-pc">그만</a></div>'
            '<p class="pc-lead">더한 뒤 그 PC 에 관제소 키 줄과 pcagent 를 두는 일은 터미널에서 한다 — 폰에서는 등록 값까지만 끝난다.</p>'
            + _form(token, None, new=True, rank=rank) + "</div>")


def settings_card(token, board, now=None, error="", head_tail="", goes=None, checks=None, pcck=""):
    """설정 화면 「PC」 카드(`settings_page.render_page` 가 「도메인으로 열기」 뒤에 싣는다). `board` 는 `pcs.current_board` 꼴이고,
    못 읽었으면 None(`error` 가 까닭 글). `head_tail` 은 머리 제목 뒤에 붙는 조각(설정 화면의 「바로 걸림」 꼬리표 — 이슈 #20485, 이미
    이스케이프한 것). `goes` 는 `goes_of` 의 답, `checks` 는 `pccheck.KEEPER.view()`, `pcck` 는 방금 저장해 점검을 볼 PC 이름이다(모르는 이름은
    버린다). 카드는 `<div class="card" id="sec-pc">` 로 시작한다 — 절 이동 칩 시험이 그 꼴만 센다."""
    now = time.time() if now is None else now
    head = (f'<div class="card" id="sec-pc"><div class="card-head"><span class="card-title">PC</span>' + head_tail
            + ('' if board is None else f'<a class="pbtn end" href="#{NEW_ID}">{ui.icon("add")}PC 더하기</a>') + "</div>")
    if board is None:
        return head + f'<p class="meta">못 읽었다: {ui.esc(error or "모름")}</p></div>'
    rank = min(999, max((p["rank"] for p in board), default=0) + 1)
    import settings_page                                     # 함수 안 — 설정 화면이 이 모듈을 부른다
    lead = (f'<p class="pc-lead">{settings_page.card_lead("sec-pc")} '
            f'지금 상태는 <a href="{ui.esc(ui.addr(PATH))}">현황 › PC</a>. '
            'ssh 키·토큰은 그 PC 에 사람이 터미널에서 둔다 — 저장하면 점검이 돌고 모자란 것과 칠 명령이 여기에 선다(터미널에서는 <code>bin/pc check &lt;이름&gt;</code>).</p>')
    checks = checks or {}
    seen = next((check_box(token, p, checks.get(p["name"]), now, goes) for p in board if p["name"] == pcck), "")
    if board:
        reg = ('<table class="pc-reg"><thead><tr><th class="n">차례</th><th>이름</th><th>ssh 대상</th><th>받는 일 · 자리</th>'
               '<th>켜 두는 방식 · 쓸 조건</th><th>지금</th><th><span class="pc-sr">고치기</span></th></tr></thead>'
               '<tbody data-rows>' + "".join(_reg_row(p, goes) for p in board) + "</tbody></table>"
               '<ul class="pc-list" data-rows>' + "".join(_reg_item(p, goes) for p in board) + "</ul>")
    else:
        reg = '<p class="pc-empty">등록한 PC 가 없다. 이 머신은 ssh 대상 <code>local</code> 로 더한다.</p>'
    panels = "".join(_edit_panel(p, now, token, rank, checks.get(p["name"]), goes) for p in board) + _new_panel(token, rank)
    more = f'<div class="pcs">{_repos(goes, now, why=True)}</div>' if goes else ""
    idle = f'<div class="pcs">{_idle_band(goes)}</div>' if goes and goes["idle"] else ""
    return head + lead + f'<div class="pcset">{seen}{idle}{reg}{panels}{more}</div></div>'
