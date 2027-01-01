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
import json
import re
import shlex
import sqlite3
import time
import traceback
import urllib.parse

import config
import consolecopy_restore
import copystate
import heavyline
import linewords
import mirror
import pccheck
import pcgoes
import pcnet
import pcs
import perf_view
import term_view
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


HUB_NAME = "관제소 PC"


def _here(*josa):
    """ssh 대상 `local` 의 이름 — 다른 PC 가 세션을 돌면(이슈 #20676) 「관제소 PC」, 없으면 「이 머신」이다. `josa` 는 두 이름에 붙는 조사의 짝."""
    try:
        far = any(pc != mirror.LOOP for pc in mirror.pcs())
    except mirror.Unreadable:
        far = True                      # 상태 줄(`statusbar.group_name`)과 같은 쪽
    return (HUB_NAME if far else "이 머신") + (josa[0 if far else 1] if josa else "")


def _nm(p):
    """그 PC 를 부르는 이름 — 다른 PC 가 세션을 돌면 관제소 PC 는 어디서나 「관제소 PC」다(용어집, 띄울 PC 고르기와 같은 말). 등록한 이름은 `_ssh_of` 가 그
    곁에 적는다. 없으면 등록한 이름 그대로다."""
    here = _here() if p["ssh"] == "local" else ""
    return here if here == HUB_NAME else p["name"]


def _ssh_of(p, tail=""):
    """이름 곁에 서는 자리 — 관제소 PC 면 등록한 이름, 아니면 ssh 대상."""
    if p["ssh"] != "local":
        return p["ssh"]
    here = _here()
    return (p["name"] if here == HUB_NAME else here) + tail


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
    """상태 여섯 → `(낱말, 아이콘, 색)`. 차례는 결정 3 — 빼 둠 > 재는 중 > 닿지 않음(「이름 안 풀림」과 「답 없음」) > 손볼 것 > 그 밖 안 받음 > 과부하만 > 받는다."""
    codes, alert = _codes(p), _alerting(p)
    if "off" in codes:
        return "안 받는다", "pause_circle", "mut"
    if "unseen" in codes:
        return "재는 중", "progress_activity", "mut"
    if "down" in codes:
        return pcs.lost_word(p), "priority_high", "dg" if alert else "mut"
    if "auth" in codes or "agent" in codes:
        return "손볼 것", FIX_ICON, "dg" if alert else "wr"
    if codes == ["busy"]:
        return "과부하", "warning", "wr"
    if codes:
        return "안 받는다", "pause_circle", "mut"
    return "받는다", "check_circle", "ok"


# ── 시험 줄 ──────────────────────────────────────────────────────────────────
# `line` 은 `linestate.for_view` 의 것이다 — `{"unread": True}` 거나 안 넘겼으면(None) 받는지와 비었는지를 모른다.

def _lined(line):
    """줄을 읽었나."""
    return bool(line) and not line.get("unread")


def _on_pc(p, line):
    """그 PC 를 쥔 줄의 행(도는 것, 시작하는 것) — 도는 것이 먼저다."""
    return sorted((r for r in line["running"] if r["pc"] == p["name"]), key=lambda r: (r["state"] != "run", r["id"]))


def _state(p, line):
    """카드와 한눈 줄의 상태 → `(낱말, 아이콘, 색)` — 받는 PC 만 줄이 덮어쓴다. 까닭이 있는 PC 의 낱말은 `status` 그대로다."""
    got = status(p)
    if got[0] != "받는다":
        return got
    if not _lined(line):
        return linewords.UNREAD, "sync", "mut"
    return ("시험 도는 중", "progress_activity", "mut") if _on_pc(p, line) else got


def _heavy(p, line):
    """무거운 시험 한 마디 — PC 마다 한 번에 하나라 수가 없다."""
    if not p["slots"]:
        return "안 받는다"
    if not _lined(line):
        return linewords.UNREAD
    if _on_pc(p, line):
        return "도는 중"
    # 열린 PC 인지는 줄이 보내는 규칙 그대로다 — 과부하만인 PC 에는 줄이 그래도 보낸다
    return "비었다" if heavyline.open_pcs([p]) else "안 받는다"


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
    if code == "down" and (host := pcs.lost_name(p)):
        return (f"PC 는 켜져 있을 수 있다 — 이 머신에서 getent hosts {host} 이 답하는지와 공유기를 본다"
                + ("" if p.get("on_mode") == "always" else " · 가끔 켜는 PC 라 알리지 않는다"))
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
    if code == "noheavy":
        return "설정의 이 PC 고치기에서 「무거운 시험」을 「받는다」로 바꾸면 다시 받는다"
    if code == "busy":
        return _busy_hint(p.get("sample") or {})
    if code in pcnet.CODES:                 # 관제소 PC 가 넘으면 무거운 실행만 멈춘다(`pcpick._LATE` 는 작업자 몫, 이슈 #20768)
        text = ("자정에 다시 받는다 · 도는 시험은 끝까지 간다 · 한도는 설정에서 바꾼다" if code == "cap_day"
                else "최근 1시간의 양이 한도 아래로 내려오면 다시 받는다 · 도는 시험은 끝까지 간다")
        return text + (" · 세션은 계속 뜬다" if p.get("ssh") == "local" else "")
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


def check_body(token, p, got, now, v=None, f=None):
    """점검 칸의 속 — `p` 는 보드 항목, `got` 은 `KEEPER.view()` 의 그 PC 값이나 None. 도는 중이면 `data-busy` 가 서고 `web/pcs.js` 가 다시 받는다.
    `v`(`goes_of`)가 있으면 이 PC 로 못 가는 일도 모자란 것으로 센다 — 점검은 PC 만 봐서, 종류가 요구하는 프로그램이 없어도 「모자란 것이 없다」고 한다.
    `f`(`far_of` 의 그 PC 값)가 있으면 세션 PC 라 준비, 세션, 정리의 칸이다."""
    name = ui.esc(p["name"])
    if got and got.get("ssh") not in (None, p["ssh"]) and not got["busy"]:
        got = None                                      # 옛 주소의 답이다
    if f:
        return _leave_body(token, p, f, now) if f["leave"] else _session_body(token, p, got, now, v, f)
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


def check_box(token, p, got, now, v=None, f=None):
    """점검 칸 한 벌 — 속이 바뀌어도 이 상자는 남아 읽어 주는 기계가 결과를 듣는다."""
    src = ui.esc(ui.addr(f"{CHECK_PATH}?name={urllib.parse.quote(p['name'])}"))
    return f'<div class="pcs pc-ck" data-pcck="{src}" aria-live="polite">{check_body(token, p, got, now, v, f)}</div>'


def check_reply(name, token, now):
    """`GET CHECK_PATH?name=` 의 조각, 등록 안 된 이름이면 None."""
    board = pcs.current_board(now)
    p = next((p for p in board if p["name"] == name), None)
    if p is None:
        return None
    got = pccheck.KEEPER.view().get(name)
    f = (far_of([p]) or {"pcs": {}})["pcs"].get(name)
    return check_body(token, p, got, now, None if got and got["busy"] else goes_of(board, now), f)      # 도는 동안은 1.5초마다 불린다


# ── 세션 PC(이슈 #20676 판 7) — 준비, 세션, 정리의 칸. 꼴은 시안 `specs/2026-12-26-workers-20676-mockups/pc-card/` 다 ──────────

def far_of(board):
    """세션까지 맡긴 다른 PC 의 카드가 읽을 것 → `{"pcs": {이름: 사실}, "logins": `pcleave.logins_left`, "failed": 다리를 마지막으로 맞추다 진 까닭, "hub": 관제소
    PC 의 이름, "mem": `_memory` 의 답}`, 못 읽었으면 `pcs` 가 비고 `err` 가 까닭이다. 그런 PC 도 빼는 중인 PC 도 없고 다른 PC 를 쓴 적도 없으면 None 이고 SQL 이 없다.

    사실은 `{"leave": `pcleave.view`, "ready": `pcready.state`, "link": 다리의 상태, "live": 산 배경 세션들, "n": 그 수(막 띄운 것까지), "terms": 사람 터미널의 수, "lost": 닿지 않는
    까닭, "homes": 집인 저장소들, "repos": `_repos_of`, "err": 못 읽은 까닭, "hub": 관제소 PC 의 이름}`."""
    mine = [p for p in board or () if p["ssh"] != "local" and (p["jobs"] == "session" or p.get("leaving"))]
    import errand
    if not mine and not errand.used():
        return None
    try:
        return _far_read(mine)
    except Exception as e:  # noqa: BLE001 — 읽은 PC 값까지 잃지 않는다. 못 읽은 것은 맨 위의 띠가 말한다
        traceback.print_exc()
        return {"pcs": {}, "logins": [], "failed": None, "hub": "", "err": f"{type(e).__name__}: {e}"}


def _memory():
    """세션 PC 들과 7일 동안 함께 고친 기억 → `(겹친 수, 부딪힌 수, `gather.last_clash` 의 답)`, 적힌 것이 없으면 None."""
    import gather
    if not (seen := gather.overlaps(days=7).values()):
        return None
    both, clash = map(sum, zip(*seen))
    return (both, clash, gather.last_clash(days=7) if clash else None) if both else None


def _far_read(mine):
    import pcleave
    import pclink
    import tracker
    conn = tracker.connect()
    try:
        links = {r["name"]: r for r in pclink.links()} if mine else {}
        hub = conn.execute("SELECT name FROM pc WHERE ssh='local' LIMIT 1").fetchone()
        return {"pcs": {p["name"]: {**_facts(conn, p, links.get(p["name"]) or {}), "hub": hub[0] if hub else ""} for p in mine}, "logins": pcleave.logins_left(conn),
                "failed": pclink._last_failed(), "hub": hub[0] if hub else "", "mem": _memory() if mine else None}
    finally:
        conn.close()


def _facts(conn, p, link):
    import pcleave
    import pcready
    f = {"leave": None, "ready": pcready.state(p["name"]), "link": link, "live": [], "n": 0, "terms": 0, "lost": "", "homes": [], "repos": [], "err": ""}
    try:
        f["leave"] = pcleave.view(conn, p)
        if f["leave"] is None:
            f.update(_now_on(conn, p["name"]), repos=_repos_of(conn, p["name"], f["ready"]))
    except Exception as e:  # noqa: BLE001 — 한 PC 를 못 읽어도 카드는 선다. 못 읽은 것은 그 칸이 말한다
        traceback.print_exc()
        f["err"] = f"{type(e).__name__}: {e}"
    return f


def _now_on(conn, name):
    """그 PC 에 지금 있는 것 — 빼기가 기다리는 것과 같은 함수로 센다. 화면이 「없다」고 한 세션을 정리가 기다리지 않게."""
    import pcleave
    got = pcleave._sessions(conn, name)
    return {"live": pcleave._named(conn, got["live"]), "n": len(got["live"]) + got["sent"], "terms": got["terms"], "lost": got["lost"], "homes": pcleave._homes(conn, name)}


def _repos_of(conn, name, st):
    """켜 둔 저장소마다 `{"name", "ok", "why", "fix", "cmd", "on"}` — 그 PC 가 그 저장소의 세션을 받나."""
    import pcready
    out = []
    for r in conn.execute("SELECT key, label FROM repo WHERE enabled=1 ORDER BY rowid").fetchall():
        key, got = r["key"], st["repos"].get(r["key"])
        item = next((i for i in (got or {"items": ()})["items"] if i["level"] in ("block", "unknown")), None)
        good, why = pcready.takes(name, key) if st["ok"] else (got is not None and item is None, "")
        if got is None and not good:
            item = pcs.item("place", "block", "폴더가 없다", cmd=f"{shlex.quote(pcs.config.CLI_BIN)}/pc repo {key} {name}", on=pcs.HUB)
        out.append({"name": r["label"] or key, "ok": good, "why": "" if good else item["text"] if item else why or "아직 모른다",
                    **{k: item[k] if item and not good else "" for k in ("fix", "cmd", "on")}})
    return out


def _far(far, p):
    return ((far or {}).get("pcs") or {}).get(p["name"])


def _linked(f):
    """다리가 이어져 있고 관제소의 코드가 놓여 부탁을 받나 → `(이어졌나, 다 됐나)`."""
    import pclink
    up = bool(f["link"].get("alive")) and f["link"].get("state") == pclink.LINKED
    return up, up and isinstance(f["link"].get("errand"), dict) and f["link"]["errand"].get("up") is True


def _missing(items):
    return [i for i in items if i["level"] in ("block", "unknown")]


def _step(p, f):
    """세션 준비의 지금 단(1~4), 갖춘 적이 있는데 지금 다리가 끊겼거나 산 목록이 안 오면 0."""
    st, (_up, code) = f["ready"], _linked(f)
    front = _missing(st["front"])
    if not code and p.get("session_up") and st["known"] and (st["ok"] or front and {i["key"] for i in front} == {"reach"}):
        return 0
    if not st["known"] or front:
        return 1
    if not code:
        return 2
    return 3 if not st["ok"] else 0 if f["lost"] else 4


def _blind(p, f):
    """거기서 세션이 도는지 지금 모르는 까닭, 알거나 아직 세션을 안 받는 PC 면 빈 글. 고르는 쪽(`sessguard.away_why`)이 모르는 PC 로 보는 것과 같다."""
    if not f or f["leave"] or f["err"] or _step(p, f) != 0:
        return ""
    import sessguard
    m = f["link"].get("mirror")
    return _link_why(f) or (m.get("why") if isinstance(m, dict) else "") or f["lost"].removesuffix(sessguard.LOST_TAIL) or "까닭을 못 들었다"


def _receives(f):
    """세션을 받는 만큼 갖춘 PC 인가 — 자리 수를 보여도 되나. 지금 끊겨 있어도 든다 — 그때의 수는 「모름」이다(`_blind`)."""
    return bool(f) and not f["leave"] and not f["err"] and f["ready"]["ok"]


def _pinned(p, f):
    """칸이 카드 맨 위에 남나 — 준비하거나 정리하는 동안이다."""
    return bool(f) and bool(f["leave"] or f["err"] or 0 < _step(p, f) < 4)


def _link_why(f):
    """다리가 안 이어진 까닭 한 줄."""
    import pclink
    link = f["link"]
    if link.get("unread"):
        return link["why"]
    if not link or not link.get("alive"):
        return "이 PC 의 다리가 아직 안 떴다"
    if link.get("state") != pclink.LINKED:
        return " — ".join(x for x in (link.get("state"), link.get("why")) if x) or "다리가 아직 말하지 않았다"
    errand, code = (link.get(k) if isinstance(link.get(k), dict) else {} for k in ("errand", "code"))
    return str(errand.get("why") or code.get("why") or "")


def _sess_note(p, f):
    """목록에서 받는 일 밑에 서는 글 → `(글, 색)`."""
    if not f:
        return "", ""
    if f["leave"]:
        got = f["leave"]
        tail = " — 닿지 않는다" if got["lost"] else f" — {got['why']}" if got["n"] != 2 and got["why"] else ""
        return f"세션 정리 {got['n']} / {len(got['steps'])}{tail}", "dg" if got["lost"] else "mut"
    if f["err"]:
        return f"세션은 모른다 — 못 읽었다({f['err']})", "dg"
    at, st = _step(p, f), f["ready"]
    if at == 4:
        return ("세션 자리가 0 이라 세션이 안 온다", "wr") if not p["session_slots"] else ("", "")
    if at == 0:
        return f"세션이 도는지 모른다 — {_blind(p, f)}", "dg"
    if at == 2:
        return "세션은 아직 — 잇는 중", "mut"
    n = len(_missing(st["front" if at == 1 else "back"]))
    return ("세션은 아직 — " + (f"모자란 것 {n}" if n else st["why"] or "확인하는 중"), "wr" if n else "mut")


def _hub_seats(p):
    return f'세션 {p["session_slots"]}' if p["session_slots"] else "세션은 전체 상한만큼"


def _cmd(text, about="", what="명령"):
    """복사 단추가 달린 한 줄. `about` 은 무엇을 고치는 것인가다 — 단추가 여럿이라 읽어 주는 기계가 가려 부르게 단추 이름에 싣는다."""
    name = f"{what} 복사" + (f" — {about}" if about else "")
    return (f'<div class="pc-cmd"><code>{ui.esc(text)}</code><button class="pc-copy" type="button" data-copy="{ui.esc(text)}" title="{what} 복사 (c)" aria-label="{ui.esc(name)}">'
            f'{ui.icon("content_copy")}</button></div>')


def _ssh(target, cmd):
    """그 PC 에서 칠 명령을 관제소 PC 의 터미널에서 치는 한 줄로 — 따옴표가 겹치지 않는 쪽으로 싼다. `claude` 는 로그인 셸의 PATH 에만 있을 수 있다."""
    def bare(s):
        return not re.search(r'["$`\\!]', s)
    if re.search(r"\bclaude\b", cmd):
        cmd = f'bash -lc "{cmd}"' if bare(cmd) else f"bash -lc {shlex.quote(cmd)}"
    said = f"'{cmd}'" if "'" not in cmd else f'"{cmd}"' if bare(cmd) else shlex.quote(cmd)
    return f"ssh -t {shlex.quote(target)} {said}"


def _need(p, i):
    """모자란 것 하나 — 까닭 한 줄, 고치는 법 한 줄, 관제소 PC 의 터미널에서 칠 명령 한 상자. 명령은 모두 한 터미널에서 치는 꼴로 적는다."""
    cmd = i["cmd"]
    if cmd and i["on"] != pcs.HUB:
        cmd = _ssh(p["ssh"], cmd)
    return (f'<li><span class="pc-q">{ui.esc(i["text"])}</span>' + (f'<span class="w">{ui.esc(i["fix"])}</span>' if i["fix"] else "") + (_cmd(cmd, i["text"]) if cmd else "") + "</li>")


_RUNG = {"ok": "check_circle", "no": "warning", "now": "progress_activity", "wait": "circle", "hold": "hourglass_top", "dg": "priority_high"}


def _rung(kind, name, right="", body=""):
    return (f'<li class="{kind}"><div class="rh">{ui.icon(_RUNG[kind])}<span class="rn">{ui.esc(name)}</span><span class="rs">{ui.esc(right)}</span></div>'
            + (f'<div class="rb">{body}</div>' if body else "") + "</li>")


def _box_head(title, chip, when="", act=""):
    word, ic, tone = chip
    return (f'<div class="ckh"><h3>{ui.esc(title)}</h3><span class="st {tone}">{ui.icon(ic)}{ui.esc(word)}</span>'
            + (f'<span class="s12">{when}</span>' if when else "") + act + "</div>")


def _far_form(op, token, name, button, **fields):
    hid = "".join(f'<input type="hidden" name="{k}" value="{ui.esc(v)}">' for k, v in fields.items())
    return f'<form method="post" action="{ui.esc(ui.addr(FORM_PATHS[FORM_OPS.index(op)]))}">{_hidden(token, name, SETTINGS_BACK)}{hid}{button}</form>'


def _more(title, body, open_=False):
    return f'<details class="pmore"{" open" if open_ else ""}><summary>{ui.icon("expand_more")}<span>{title}</span></summary>{body}</details>'


def _notes(items):
    return '<ul class="pc-notes">' + "".join(f'<li>{ui.icon("info")}<span>{ui.esc(" — ".join(x for x in (i["text"], i["fix"]) if x))}</span></li>' for i in items) + "</ul>"


def _repo_list(p, repos):
    def one(r):
        cmd = r["cmd"] and (r["cmd"] if r["on"] == pcs.HUB else _ssh(p["ssh"], r["cmd"]))
        return (f'<li class="{"ok" if r["ok"] else "no"}"><div class="rr">{ui.icon("check_circle" if r["ok"] else "pause_circle")}<span>{ui.esc(r["name"])}</span>'
                f'<span class="y">{"받는다" if r["ok"] else ui.esc(r["why"])}</span></div>' + (f'<span class="w">{ui.esc(r["fix"])}</span>' if r["fix"] else "") + (_cmd(cmd, f'{r["name"]} {r["why"]}') if cmd else "") + "</li>")
    good, no = [r for r in repos if r["ok"]], [r for r in repos if not r["ok"]]
    return (f'<h4 class="pc-h4">세션을 받는 저장소 {len(good)} / {len(repos)}</h4>' + (f'<ul class="pc-rp">{"".join(map(one, good))}</ul>' if good else "")
            + (_more(f"안 받는 저장소 {len(no)} — 받게 하는 명령", f'<ul class="pc-rp">{"".join(map(one, no))}</ul>') if no else ""))


def _ago(since, now):
    m = max(0, int(now - since) // 60)
    return f"{m // 60}시간 {m % 60}분째" if m >= 60 else f"{m}분째" if m else "방금"


def _live_list(rows, now):
    out = []
    for r in rows:
        tail = f'<span class="ti">{ui.esc(r["title"] or "이름 없는 세션")}</span><span class="s12">{_ago(r["since"], now) if r["since"] else ""}</span>'
        out.append(f'<li><a href="{ui.esc(ui.addr("/issues/" + str(int(r["issue"]))))}"><b>#{int(r["issue"])}</b>{tail}</a></li>' if r["issue"] else f'<li><span class="r"><b>{ui.esc(r["bg"])}</b>{tail}</span></li>')
    return f'<ul class="pc-ss">{"".join(out)}</ul>' if out else ""


def _heavy_bad(p, got, v, f):
    """이 PC 의 점검이 말한 모자란 것 가운데 세션과 상관없는 것 — 무거운 실행을 막는다."""
    bad, _rest = pccheck.split((got or {}).get("lines") or [])
    known = {f"✘ {i['text']}" for i in (*f["ready"]["front"], *f["ready"]["back"], *(i for r in f["ready"]["repos"].values() for i in r["items"]))}
    return [g for g in bad if g[0] not in known] + [(f'✘ {n["repo"]} {n["kind"]} — 이 PC 로 못 간다', [f'→ {n["why"]}'])
                                                    for n in ((v or {"pcs": {}})["pcs"].get(p["name"]) or {}).get("no") or ()]


def _session_body(token, p, got, now, v, f):
    """세션 PC 의 칸 — 다 갖추기 전에는 네 단, 갖춘 뒤에는 도는 세션과 받는 저장소."""
    import pclink
    name, st, busy = p["name"], f["ready"], bool(got and got["busy"])
    again = _far_form("check", token, name, f'<button class="pbtn" type="submit">{ui.icon("refresh")}다시 점검</button>')
    when = f'{_when(st["at"], now)} 에 봤다' if st["at"] else ""
    at = _step(p, f)
    if f["err"]:
        return _box_head(f"{name} 세션", ("못 읽었다", "priority_high", "dg"), "", again) + f'<p class="pc-at">{ui.esc(f["err"])}</p>'
    heavy = _heavy_bad(p, got, v, f)
    tail = _more(f"무거운 실행에 모자란 것 {len(heavy)}", '<ul class="ck">' + "".join(_check_group(*g) for g in heavy) + "</ul>") if heavy else ""
    see = f'<p class="s12" data-busy>그 PC 를 불러 보는 중이다. <a href="{ui.esc(ui.addr("/settings?pcck=" + urllib.parse.quote(name) + "#sec-pc"))}">다시 보기</a></p>' if busy else ""
    passed = [i for i in (*st["front"], *st["back"]) if i["level"] == "ok"]
    notes = [i for i in (*st["front"], *st["back"]) if i["level"] == "notice"]
    if at in (0, 4):
        full, zero = f["n"] >= p["session_slots"], not p["session_slots"]
        shut = [r["text"] for r in p["reasons"] if r["code"] in ("off", "power", "net", "closed", *pcnet.CODES)]        # 나머지는 무거운 실행의 까닭이다 — 세션은 다리로 간다
        busy_pc = "busy" in _codes(p)
        chip = (("점검하는 중", "progress_activity", "mut") if busy else ("모름" if _linked(f)[0] else "닿지 않음", "priority_high", "dg") if at == 0 else
                ("지금은 안 받는다", "pause_circle", "mut") if full or shut else ("받는다", "check_circle", "ok"))
        why = (f"도는지 모른다 — {_blind(p, f)}" if at == 0 else "자리가 0 이라 새 세션이 안 온다. 아래에서 자리를 늘린다" if zero else
               " · ".join([*shut, *(["자리가 찼다"] if full else [])]) + " — 다음 이슈는 다른 PC 로 가거나 줄에 선다" if shut or full else "과부하라 다른 PC 를 먼저 고른다" if busy_pc else "")
        count = "" if at == 0 else f'<span>도는 세션 <b>{f["n"]}</b> / {p["session_slots"]}</span>'
        term = f'<span>사람 터미널 {f["terms"]}</span>' if f["terms"] and at else ""
        ok = '<ul class="ck">' + "".join(f'<li class="yes"><p>{ui.esc(i["text"])}</p></li>' for i in passed) + "</ul>"
        return (_box_head(f"{name} 세션", chip, when, again) + see + f'<p class="pc-sum">{count}{term}' + (f"<span>{ui.esc(why)}</span>" if why else "") + "</p>"
                + ('<p class="s12">마지막으로 본 세션</p>' if at == 0 and f["live"] else "") + _live_list(f["live"], now) + ("" if at == 0 else _repo_list(p, f["repos"])) + tail
                + _more(f"갖춘 것 {len(passed)}" + (f" · 알림 {len(notes)}" if notes else ""), (_notes(notes) if notes else "") + ok))
    front, back = _missing(st["front"]), _missing(st["back"])
    need = front if at == 1 else back if at == 3 else []
    up, _code = _linked(f)
    link_why = _link_why(f)
    needs = f'<ul class="pc-need">{"".join(_need(p, i) for i in need)}</ul>'

    def step(i, label, done, now_text, unmet=()):
        if i != at:
            return _rung("ok", label, done) if i < at else _rung("wait", label)
        return _rung("no", label, f"모자란 것 {len(unmet)}", needs) if unmet else _rung("now" if busy or i == 2 else "hold", label, now_text)
    stuck = at == 2 and (f["link"].get("state") == pclink.REFUSED or f["link"].get("unread") or up and bool(link_why))
    said = "코드를 놓는 중" if up else "잇는 중"
    second = _rung("no", "잇고 코드 놓기", "안 이어진다", f'<p>{ui.esc(link_why)}</p>') if stuck else step(2, "잇고 코드 놓기", "이어짐", said)
    chip = (("점검하는 중", "progress_activity", "mut") if busy else (f"모자란 것 {len(need)}", "warning", "wr") if need else ("안 이어진다", "warning", "wr") if stuck else
            (said, "progress_activity", "mut") if at == 2 else ("못 물었다", "warning", "wr") if at == 1 and st["at"] else ("아직 안 봤다", "hourglass_top", "mut"))
    lead = ("명령은 모두 " + (f"관제소 PC({f['hub']})" if f["hub"] else "관제소 PC") + "의 터미널에서 친다. 친 뒤 " if any(i["cmd"] for i in need) else "고친 뒤 ") + "「다시 점검」을 누른다." + (
        " 안 눌러도 5분마다 다시 본다." if p["reach"] else "")
    dial = f'<p class="pc-at" data-busy>{ui.esc(link_why)}</p>' if at == 2 and not stuck and not busy else ""
    return (_box_head(f"{name} 세션 준비", chip, when, again) + see + (f'<p class="pc-at">{ui.esc(lead)}</p>' if need else "") + '<ol class="pc-rungs">'
            + step(1, "이어지기 전 확인", f"갖춘 것 {sum(i['level'] == 'ok' for i in st['front'])}", st["why"] or "확인하는 중", front) + second
            + step(3, "이어진 뒤 확인", "", "확인하는 중", back) + _rung("wait", "세션을 받는다", "아직 — 새 세션을 안 보낸다") + "</ol>" + dial
            + (f'<h4 class="pc-h4">막지 않는 알림 {len(notes)}</h4>{_notes(notes)}' if notes and at == 3 else "")
            + (_repo_list(p, f["repos"]) if at == 3 and st["repos"] else "") + tail
            + ('<p class="pc-at">그동안에도 무거운 실행은 그대로 받는다.</p>' if p["takes"] and p["slots"] else ""))


def _stop_box(token, p, f, delete=False):
    """「세션 그만 받기」와 세션 PC 의 「지우기」 — 누르면 거둘 것과 도는 세션을 말하는 확인 칸이 펴진다."""
    name, n = p["name"], f["n"]
    live = ("지금 닿지 않아 도는 세션을 모른다. 다시 닿으면 이어서 정리한다." if f["lost"] or f["err"] or _blind(p, f) else f"도는 세션 {n}개는 끝나기를 기다린다." if n else "도는 세션이 없다.")
    # 「지금 멈추고 다른 PC 에서 이어 간다」는 `pcleave.can_move()` 가 참이 되면(task 7) 이 줄 자리에 라디오 `how` 로 선다
    homes = f"{', '.join(f['homes'])} 저장소의 집을 다른 PC 로 옮기고, " if f["homes"] else ""
    cls, ic, what, go = (" dg", "delete", f"{name} 지우기", "정리하고 지운다") if delete else ("", "link_off", "세션 그만 받기", "정리를 시작한다")
    fields = {"how": "wait", **({"del": "1"} if delete else {})}
    return (f'<details class="pc-stop"><summary class="pbtn{cls}"><span class="when-closed">{ui.icon(ic)}{ui.esc(what)}</span><span class="when-open">그만</span></summary>'
            f'<div class="pc-ask{cls}" role="group" aria-label="{ui.esc(what)} 확인"><p><b>{ui.esc(name)} 에 새 세션을 띄우지 않는다.</b> '
            f'{"정리가 끝나면 등록에서 지운다." if delete else "정리가 끝나면 무거운 실행만 받는다."}</p><p>{live}</p>'
            f'<p class="s12">그 뒤 {ui.esc(homes)}다리와 작업 허가를 거둔다. 관제소가 보낸 Claude 로그인도 거두고, 거기서 따로 한 로그인은 그대로 둔다. 워크트리와 커밋은 {ui.esc(name)} 에 남는다.'
            f'{" PC 쪽 키 줄과 pcagent 는 그 PC 에서 따로 지운다(설치 안내 「되돌리기」)." if delete else ""}</p>{_net_max_after(p) if delete else ""}'
            + _far_form("leave", token, name, f'<button class="pbtn{cls}" type="submit">{ui.icon(ic)}{go}</button>', **fields) + "</div></details>")


def _left(target, *items, at=""):
    """사람이 칠 것 하나씩 — 준 차례대로다. `at` 은 관제소 PC 에서 닿지 않아 그 앞에 가서 칠 PC 다."""
    return '<ul class="pc-need">' + "".join(f'<li><span class="pc-q">{ui.esc(i["text"])}</span><span class="w">{f"{ui.esc(at)} 앞에서 친다. " if at else ""}{ui.esc(i["note"])}</span>{_cmd(i["cmd"] if at else _ssh(target, i["cmd"]), i["text"])}</li>'
                                            for i in items) + "</ul>"


def _leave_body(token, p, f, now):
    """정리하는 PC 의 칸 — 다섯 걸음(`pcleave.view`)."""
    from repo_state import josa         # 함수 안 — 조사 도우미만 쓴다
    got, name, n = f["leave"], p["name"], ui.esc(p["name"])
    can, cur = got["can"], got["steps"][got["n"] - 1]
    kinds = {"ok": "ok", "wait": "wait", "bad": "dg", "hand": "no", "now": "now"}
    there = name if (got["lost"] or cur["state"] == "bad") and not p.get("reach") else ""
    rows = []
    for s in got["steps"]:
        kind, body = kinds[s["state"]], _left(p["ssh"], *s["left"], at=there) if s["left"] else ""
        if s["key"] == "sessions" and s is cur:
            kind, body = "dg" if s["state"] == "bad" else "hold", _live_list(got["live"], now)
            body += f'<p class="s12">사람 터미널 {got["terms"]}개는 안 기다린다</p>' if got["terms"] else ""
            if got["lost"] and (can["move"] or got["how"] == "move"):          # 닿지 않는 PC 의 세션은 못 멈춘다. 끊긴 PC 의 고르기가 할 일이다
                import pclost_view
                body += (f'<p class="s12">{"「지금 옮긴다」를 골랐다. 닿지 않는 동안에는 세션을 못 멈춰 다시 닿으면 옮긴다" if got["how"] == "move" else "닿지 않는 동안에는 세션을 못 멈춘다"}. '
                         f'<a href="{ui.esc(ui.addr(pclost_view.href(name)))}">기다릴지 옮길지 고르기</a></p>')
            elif can["move"] and got["how"] != "move":
                body += ('<p class="s12">기다리지 않고 옮기면 도는 세션을 멈추고 다른 PC 에서 이어 간다.</p><div class="pc-acts">'
                         + _far_form("leave", token, name, f'<button class="pbtn" type="submit">{ui.icon("play_circle")}지금 옮긴다</button>', how="move", **({"del": "1"} if got["del"] else {})) + "</div>")
            elif got["how"] == "move":
                body += '<p class="s12">「지금 옮긴다」를 골랐다 — 세션을 하나씩 멈추고 다른 PC 에서 이어 간다</p>'
        rows.append(_rung(kind, s["name"], _when(got["at"], now) if s["key"] == "block" else s["text"], body))
    chip = ((f"{name} 에 닿지 않는다", "priority_high", "dg") if got["lost"] else ("멈췄다", "priority_high", "dg") if cur["state"] == "bad" else
            (f'{got["n"]} / {len(got["steps"])}', "hourglass_top" if cur["key"] == "sessions" or got["why"] else "progress_activity", "mut"))
    cancel = _far_form("leave-cancel", token, name, f'<button class="pbtn" type="submit">{ui.icon("undo")}정리 취소</button>') if can["cancel"] else ""
    acts = ""
    if can["permit_gone"]:
        acts += _far_form("permit-gone", token, name, f'<button class="pbtn" type="submit">{ui.icon("check")}{n} 에서 허가를 지웠다</button>')
    if can["force"]:
        acts += _far_form("leave-force", token, name, f'<button class="pbtn dg" type="submit">{ui.icon("delete")}그래도 뺀다</button>')
    wait = (f"그대로 두면 {josa(name, '이', '가')} 다시 닿을 때 저절로 마저 거둔다." + (" 기다리지 않으려면 등록만 지운다. 그때는 위 명령을 사람이 친다." if can["force"] else f" {got['no_force']}" if got["no_force"] else "")
            if got["lost"] or cur["state"] == "bad" else f"끝나면 {got['end']}. 이 화면을 닫아도 5분 점검이 이어서 한다.")
    say = " ".join(x for x in (got["home_note"] and got["home_note"] + ".", wait) if x)
    return (_box_head(f"{name} 세션 정리", chip, "", cancel) + f'<ol class="pc-rungs">{"".join(rows)}</ol>'
            + (f'<p class="pc-at">{ui.esc(got["lost"])}</p>' if got["lost"] else "") + f'<p class="pc-at">{ui.esc(say)}</p>' + (f'<div class="pc-acts">{acts}</div>' if acts else ""))


_LINK_UNIT = re.compile(r"watchdog-(?:link-(.+?)|dbdoor)(?:-[0-9a-f]{8})?(?:\.service)?(?=[\s:,]|$)")
_FAILED_SHOWN = 3
_WHY_MAX = 300                  # `pclink._oneline` 이 자르는 길이


def _failed_lines(why, names=(), cut=False):
    """다리를 맞추다 진 까닭(`pclink.sync` 가 「; 」로 이은 글)을 PC 마다 한 줄로 → `[(PC 이름, 까닭)]`. `cut` 은 글이 끝에서 잘렸나다. 유닛 이름은 뺀다 — `bin/pc-link status` 가 보인다. 문의
    유닛과 관제소 PC 가 자기에게 놓은 다리는 관제소 PC 의 줄이고, 유닛이 없는 글은 앞줄에 붙거나 이름 없이 선다."""
    out, parts = [], why.split("; ")
    for part in parts:
        m = _LINK_UNIT.search(part)
        if cut and part is parts[-1] and out and (m is None or m[1] and m[1] not in names):
            break                       # 잘린 끝이라 어느 PC 인지 모른다
        if m is None and out:
            out[-1][1] += "; " + part
            continue
        pc = "" if m is None else HUB_NAME if m[1] in (None, mirror.LOOP) else m[1]
        text = part if m is None else re.sub(r"^유닛 \S+ [을를] ", "DB 문을 " if m[1] is None else "다리를 ", part)
        text = _LINK_UNIT.sub("그 유닛", text)
        if (at := next((r for r in out if pc and r[0] == pc), None)) is not None:
            at[1] += "; " + text
        else:
            out.append([pc, text])
    return [tuple(r) for r in out]


def _failed_band(far):
    """세션 PC 의 값을 못 읽은 까닭(`far_of` 의 `err`)이나 다리를 마지막으로 맞추다 진 까닭 — 저장은 됐어도 다리가 안 섰다. PC 마다 한 줄이고 셋이 넘으면 나머지는 센다."""
    if err := (far or {}).get("err"):
        return (f'<div class="pcs"><div class="band dg" role="alert">{ui.icon("priority_high")}<div><p class="t">세션을 맡긴 PC 의 값을 못 읽었다</p><p>{ui.esc(err)}</p>'
                '<p class="s12">거기서 도는 세션과 갖춘 것은 지금 모른다. 나머지 PC 값은 아래 그대로다</p></div></div></div>')
    got = (far or {}).get("failed")
    if not got:
        return ""
    cut = len(got["why"]) >= _WHY_MAX
    lines = _failed_lines(got["why"], far.get("pcs") or (), cut)
    said = "".join(f'<p>{f"<b>{ui.esc(pc)}</b> — " if pc else ""}{ui.esc(text)}</p>' for pc, text in lines[:_FAILED_SHOWN])
    if cut or len(lines) > _FAILED_SHOWN:           # 잘린 글 뒤에 몇이 더 있는지는 모른다
        said += f"<p>그 밖에 {len(lines) - _FAILED_SHOWN}대{' 이상' if cut else ''}</p>" if len(lines) > _FAILED_SHOWN else "<p>더 있을 수 있다</p>"
    return (f'<div class="pcs"><div class="band dg" role="alert">{ui.icon("priority_high")}<div><p class="t">PC 를 잇는 다리를 못 맞췄다</p>{said}'
            f'<p class="s12">{ui.esc(got.get("at") or "때를 모른다")} · 5분 점검이 다시 맞춘다. 유닛 이름과 상태는 <code>bin/pc-link status</code> 가 보인다</p></div></div></div>')


def _logins(token, far, now):
    """뺐는데 Claude 로그인을 안 거둔 PC 들 — 행이 지워진 뒤에도 여기 남는다."""
    out = ""
    for r in (far or {}).get("logins") or ():
        done = _far_form("login-gone", token, r["pc"], f'<button class="pbtn" type="submit">{ui.icon("check")}거뒀다</button>')
        out += (f'<div class="pcs pc-ck">{_box_head(r["pc"] + " 에 남은 로그인", ("사람이 거둔다", "warning", "wr"), "", done)}{_left(r["ssh"], r["hand"], *r.get("more") or ())}'
                f'<p class="pc-at">관제소 PC 의 터미널에서 친다. {_when(r["at"], now)} 에 세션을 그만 받았다.</p></div>')
    return out


def _overlap(mem):
    if not mem:
        return ""
    both, clash, last = mem
    head = f"다른 PC 의 세션이 같은 기억 파일을 고친 것 7일 {both}번"
    if not last:
        return f'<div class="ln">{head}</div>'
    at, pc, name = last
    return _more(f'{head} · <span class="hot">부딪힌 것 {clash}번</span>',
                 f'<div class="in"><p class="s12">부딪힌 곳은 한 PC 의 것을 쓰고 다른 것은 git 이력에 둔다. 마지막 부딪힘 — {at.astimezone():%m-%d %H:%M} {ui.esc(pc)}, {ui.esc(name.rsplit("/", 1)[-1])}</p></div>')


def _foot(board, far):
    """카드 끝의 한 줄씩 — 다른 세션 PC 가 있을 때만."""
    if not (far or {}).get("pcs"):
        return ""
    import batch
    import sitecfg
    names, hub = {p["name"] for p in board}, far["hub"]
    rows, away, lost, to = [], 0, 0, next((n for n, f in far["pcs"].items() if not f["leave"]), "")
    for key, item in batch.CATALOG.items():
        res = str(item.get("where") or "")
        if not res.startswith("res:"):
            continue
        res = res[4:]
        pc = str(sitecfg.get("pc.resources." + res) or "")
        off, there = pc and pc not in names, pc if pc and pc != hub else "관제소 PC"
        away, lost = away + bool(pc and pc != hub), lost + bool(off)
        tip = (f"{pc} 는 등록된 PC 가 아니라 돌지 않는다. 그 줄을 고친다. 관제소 PC 에서 돌리려면 지운다." if off else item.get("res_note") or "")
        line = "" if item.get("res_note") or pc or not to else _cmd(f'{res} = "{to}"', str(item.get("name") or key), "줄")        # 적힌 줄이 있는데 또 더하면 키가 겹쳐 사이트 설정이 깨진다
        rows.append(f'<li><div class="rr">{ui.icon("warning" if off else "schedule")}<span>{ui.esc(item.get("name") or key)}</span><span class="y{" hot" if off else ""}">{ui.esc(there)}</span></div>'
                    + (f'<span class="w">{ui.esc(tip)}</span>' if tip else "") + line + "</li>")
    mem = _overlap(far.get("mem"))
    if not rows:
        return f'<div class="pcs pc-foot">{mem}</div>' if mem else ""
    state = f'<span class="hot">등록 안 된 PC 에 적힌 것 {lost}</span>' if lost else f"관제소 PC 밖에서 도는 것 {away}" if away else "지금은 모두 관제소 PC"
    return ('<div class="pcs pc-foot">' + mem + _more(f"정해진 PC 에서만 도는 배치 {len(rows)} — {state}",
            '<div class="in"><p class="s12">사이트 설정 <code>[pc.resources]</code> 가 정한다. 적은 것이 없으면 관제소 PC 에서 돈다. 옮기려면 그 절에 아래 줄을 한 번 더하고 배포한다. '
            f'사이트 설정의 정본을 저장소에 두었으면 정본을 고친다.</p><ul class="pc-rp">{"".join(rows)}</ul></div>', bool(lost)) + "</div>")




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


def _net_max(p):
    """카드의 최대 속도(이슈 #20768) → `(값 줄, 그 아래의 까닭과 명령)`. 정하지 않았고 걸려 있지도 않으면 둘 다 빈 글이다."""
    v = pcs.net_max_view(p, p.get("sample"), config.WD_DIR)
    if not v:
        return "", ""
    head, _, tail = v["text"].removeprefix("최대 속도 ").partition(" · ")
    hot = ' class="over"' if v["state"] in ("wait", "left") else ""
    row = (f'<div class="kv"><dt>최대 속도</dt><dd><b{hot}>{ui.esc(head)}</b>'
           + (f' <span class="u">{ui.esc(tail)}</span>' if tail else "") + "</dd></div>")
    if not v["why"]:
        return row, ""
    cmd = f'<code class="cmd">{ui.esc(v["cmd"])}</code>' if v["cmd"] else ""          # 점검 칸의 명령과 같은 꼴이다
    return row, f'<ul class="ck"><li class="{"no" if cmd else "note"}"><p>{ui.esc(v["why"])}</p>{cmd}</li></ul>'


def _term_btn(row, cls="tbtn"):
    """「터미널」 — 링크라 스크립트가 없어도, Ctrl 누름으로도 열린다. 그냥 누르면 `web/termopen.js` 가 PC 마다 하나인 창으로(폰은 화면 전체로) 연다."""
    name = ui.esc(row["name"])
    return f'<a class="{cls}" data-t data-term="{name}" href="{ui.esc(ui.addr("/term?pc=" + urllib.parse.quote(row["name"], safe="")))}" aria-label="{name} 터미널">터미널</a>'


def _alive(row):
    return f'<span class="alive"><i></i>{ui.esc(row["state"])}</span>' if row["state"] else ""


def _term_row(row):
    """카드 안 첫 줄(시안 판단 16) — 왼쪽은 그 PC 의 호스트 이름과 산 셸, 오른쪽이 「터미널」. 폰 폭에서는 한눈 줄이 대신한다."""
    return f'<div class="kv tr"><dt>{ui.esc(row["label"])}{_alive(row)}</dt><dd>{_term_btn(row)}</dd></div>' if row else ""


def _att_row(row):
    name, win = ui.esc(row["name"]), row["kind"] == "windows"
    body = (f'{ui.icon("computer" if win else "terminal")}<span class="w"><b>{name}</b><span class="s12">{ui.esc(row["label"])}</span>{_alive(row)}</span>'
            f'<span class="e">{"원격 데스크톱" if win else "터미널"}</span>')
    if win:
        return (f'<li><button type="button" class="row" data-t data-term="{name}" data-rdp="{ui.esc(json.dumps(row["rdp"], ensure_ascii=False))}">{body}</button></li>')
    return f'<li>{_term_btn(row, "row").replace(">터미널</a>", f">{body}</a>")}</li>'


def _att(term, board):
    """「붙기만 하는 PC」 — 손으로 더한 것. 없으면 아무것도 없다."""
    have = {p["name"] for p in board}
    rows = [r for r in term["rows"] if r["name"] not in have] if term else []
    if not rows:
        return ""
    return ('<div class="sec"><h3>붙기만 하는 PC</h3><span class="s12">일은 안 보내고, 켜졌는지도 안 잰다</span></div>'
            f'<ul class="att" aria-label="붙기만 하는 PC">{"".join(map(_att_row, rows))}</ul>')


def _term_need(term):
    """허락 전인 기기에서 맨 위에 서는 한 줄(판단 32). 이 브라우저의 열쇠를 봐야 아는 때는 감춘 채 내고 `web/termopen.js` 가 세운다."""
    if not term or term["lock"] is False:
        return ""
    return (f'<p class="need" data-need{"" if term["lock"] else " hidden"}>{ui.icon("lock")}<span>이 기기는 아직 터미널을 못 연다. 「터미널」을 누르면 허락받는 차례가 나온다. '
            '<b>밖에서 쓸 기기는 사무실에 있을 때 허락해 둔다.</b></span></p>')


def _term_foot(term):
    """맨 아래 한 줄 — 꺼져 있으면(None) 켜는 링크. 손님과 보는 사람에게는(False) 없다."""
    link = f'href="{ui.esc(ui.addr(term_view.SETTINGS))}"'
    if term is None:
        return f'<p class="foot">터미널과 원격 데스크톱으로 붙는 기능은 꺼져 있다 — <a {link}>설정에서 켠다</a>.</p>'
    if term and term.get("unknown"):          # 꺼진 것이 아니다
        return '<p class="foot">터미널을 여는 자리를 못 읽었다 — 30초 뒤 다시 읽는다.</p>'
    return f' 붙기만 할 서버와 윈도우 PC 는 <a {link}>설정 › PC 에 붙기</a>에서 더한다.' if term else ""


def _vals(p, now, line=None, f=None, first=""):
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
    t = p.get("traffic")                # `pcnet.Meter.look` — 못 쟀으면 None 이고 0 으로 그리지 않는다(이슈 #20768)
    capped = {h["code"] for h in pcnet.over(p, t)}
    seen = []                           # 오늘 합이 덮는 때 — 중간부터 셌거나 마지막 셈이 묵었으면
    if t and t["since"]:
        seen.append(f'{_when(t["since"], now)} 부터')
    if t and now - t["at"] > pcnet.GAP_S:
        seen.append(f'{_when(t["at"], now)} 까지')

    def used(code, key, col, tail=()):
        if not t:
            return b("안 쟀음")
        cap, hot = p.get(col) or 0, code in capped
        notes = ["GB", *([] if cap else ["한도 없음"]), *(["넘음"] if hot else []), *tail]      # 넘은 것은 색만으로 말하지 않는다
        return f'{b(pcnet.gb(t[key]), hot)}{f" / {cap}" if cap else ""} <span class="u">{" · ".join(notes)}</span>'
    top, why = _net_max(p)
    return ('<dl class="vals">' + first
            + ("" if not _receives(f) else kv("빈 세션 자리", f'{b("모름" if _blind(p, f) else max(0, p["session_slots"] - f["n"]))} / {p["session_slots"]}'))
            + kv("무거운 시험", b(_heavy(p, line)))
            + kv('부하 <span class="u">코어당</span>',
                 f'{b(_num(s.get("load5_core"), "{:.2f}"))} <span class="u">5분{" 바쁨" if p.get("crowded") else ""}</span> · '
                 f'<span{over if over15 else ""}>{_num(l15, "{:.2f}")}</span> <span class="u">15분</span>')
            + kv("CPU 기다림", f'{b(_pct(s.get("psi_cpu60")))} <span class="u">1분</span>')
            + kv("쓸 수 있는 메모리", f'{b(_gib(s.get("mem_avail")), over_av)} / {_gib(s.get("mem_total"))} <span class="u">GiB</span>')
            + kv("메모리 기다림", f'{b(_pct(pm), over_pm)} <span class="u">1분</span>')
            + kv("오늘 주고받은 양", used("cap_day", "day", "net_cap_gb", seen))
            + kv("최근 1시간", used("cap_hour", "hour", "net_hour_gb"))
            + top + "</dl>" + why)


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
    """받는 일의 짧은 글 — 저장한 값이다. 아직 세션을 못 받는 PC 면 까닭이 곁에 선다(`_sess_note`)."""
    return "세션까지" if p["jobs"] == "session" else "무거운 실행만"


def _line_pruns(p, line, board):
    """줄을 읽은 카드의 아래쪽(판단서 9절) — 도는 것, 이 PC 가 받을 수 있는 기다림, 「줄에서 보기」."""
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
    """줄을 못 읽은 카드의 도는 실행 줄(이슈 #20228 판 3) — 오래 돈 순 셋까지 `<저장소> <종류> · #<이슈> · <n>분째`, 넘으면 `… 그리고 n건`.
    없으면 빈 글."""
    runs = sorted(p.get("runs") or [], key=lambda r: pcs.run_started(r, now))
    if not runs:
        return ""

    def line(r):
        bits = [f'{r.get("repo") or ""} {r.get("kind") or ""}'.strip(), f'#{r["issue_id"]}' if r.get("issue_id") else "", f"{pcs.run_mins(r, now)}분째"]
        return f'<li>{ui.esc(" · ".join(b for b in bits if b))}</li>'
    lis = [line(r) for r in runs[:_RUNS_SHOWN]]
    if len(runs) > _RUNS_SHOWN:
        lis.append(f"<li>… 그리고 {len(runs) - _RUNS_SHOWN}건</li>")
    return '<ul class="pruns">' + "".join(lis) + "</ul>"


def _card(p, now, token, line=None, board=(), v=None, f=None, term=None):
    name, call = p["name"], ui.esc(_nm(p))
    word, ic, tone = _state(p, line)
    meta = [_ssh_of(p), _ON.get(p["on_mode"], p["on_mode"]), f'차례 {p["rank"]}']
    if p["jobs"] == "session" and p["ssh"] == "local":
        meta.append(_hub_seats(p))
    if p.get("only_on_power"):
        meta.append("전원에 꽂혔을 때만")
    if p.get("only_on_net"):
        meta.append(f'사내망 {p["only_on_net"]}')
    if p.get("at"):
        meta.append(_when(p["at"], now, secs=True) + " 잼")
    h = (f'<section class="card pc-card" data-pc-name="{ui.esc(name)}" id="pc-{ui.esc(name)}" tabindex="-1" '
         f'aria-label="{call} {word}">'
         f'<div class="ph2"><a class="nm" href="{ui.esc(ui.addr("/settings#pc-edit-" + name))}" '
         f'title="설정에서 {call} 고치기">{call}</a>'
         f'<span class="tag">{_jobs_tag(p)}</span>'
         # 「시험 도는 중」의 그림은 멈춰 있다(9절) — 도는 그림은 「재는 중」 몫이다
         f'<span class="st {tone}">{ui.icon(ic, spin=False if word == "시험 도는 중" else None)}{word}</span></div>'
         f'<p class="meta">{" · ".join(ui.esc(m) for m in meta)}</p>')
    if f:
        note, tone = _sess_note(p, f)
        h += f'<p class="meta"><a class="pc-sn {tone}" href="{ui.esc(ui.addr("/settings?pcck=" + name + "#sec-pc"))}">{ui.esc(note)}</a></p>' if note else ""
    h += _why(p, now)
    if way := pcs.way_text(p):
        h += f'<p class="meta" data-way>{ui.icon("info")} {ui.esc(way)}</p>'
    if p.get("sample"):
        h += _vals(p, now, line, f, _term_row(term))
    elif row := _term_row(term):          # 안 닿는 PC 와 빼 둔 PC 에도 첫 줄로 선다 — 그때야말로 붙어 보고 싶다
        h += f'<dl class="vals trs">{row}</dl>'
    if not p.get("sample") and p.get("kind") is not None and p.get("kind") != "ok":
        h += '<p class="novals">값 없음 — 닿으면 다음에 잴 때 찬다</p>'
    if not p.get("sample"):
        top, why = _net_max(p)
        h += f'<dl class="vals">{top}</dl>{why}' if top else ""
    tail = _line_pruns(p, line, board) if _lined(line) else _pruns(p, now)
    if _receives(f):
        tail += ('<dl class="goes"><div><dt>세션을 받는 저장소</dt><dd>'
                 + ("모름" if _blind(p, f) else ui.esc(", ".join(r["name"] for r in f["repos"] if r["ok"])) or "없다") + "</dd></div></dl>")
    return h + tail + _goes(p, v, now) + _acts(p, now, token) + "</section>"


def _glance(board, line=None, term=None):
    """폰 한눈 줄(결정 28) — PC 마다 두 줄. 받으면 부하·쓸 수 있는 메모리, 안 받으면 첫 까닭. 줄 전체가 그 카드로 간다.
    PC 에 붙기가 켜져 있으면(`term`, 이름 → 줄) 줄 끝에 「터미널」이 서고, 그 자리에 있던 무거운 시험의 형편은 둘째 줄 앞으로 간다(이슈 #20898)."""
    out = []
    for p in board:
        word, ic, tone = _state(p, line)
        heavy = _heavy(p, line)
        s = p.get("sample") or {}
        if p["takes"] and s:
            l2 = f'부하 {_num(s.get("load5_core"), "{:.2f}")} · 메모리 {_gib(s.get("mem_avail"))} GiB 쓸 수 있음'
        else:
            l2 = p["reasons"][0]["text"] if p["reasons"] else ""
        if row := (term or {}).get(p["name"]):
            l2 = " · ".join(x for x in ("" if heavy in word else "시험 " + heavy, l2.replace(" 쓸 수 있음", "")) if x)
            out.append(f'<li class="gl"><a href="#pc-{ui.esc(p["name"])}" data-jump>'
                       f'<span class="msr st {tone}" aria-hidden="true">{ic}</span>'
                       f'<span class="l1"><b>{ui.esc(_nm(p))}</b><span class="st {tone}">{word}</span><span class="s12">{ui.esc(row["label"])}</span></span>'
                       f'<span class="l2">{ui.esc(l2)}{_alive(row)}</span></a>{_term_btn(row)}</li>')
            continue
        out.append(f'<li><a href="#pc-{ui.esc(p["name"])}" data-jump>'
                   f'<span class="msr st {tone}" aria-hidden="true">{ic}</span>'
                   f'<span class="l1"><b>{ui.esc(_nm(p))}</b><span class="st {tone}">{word}</span></span>'
                   f'<span class="fr">{"" if heavy in word else "무거운 시험 " + heavy}</span><span class="l2">{ui.esc(l2)}</span></a></li>')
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


def _lost_bands(token, board, now, at):
    """끊긴 세션 PC 의 띠와 두 단추(이슈 #20676). 세션을 받는 다른 PC 가 등록돼 있지 않으면 DB 도 안 연다."""
    if not any(p["ssh"] != "local" and p["jobs"] == "session" for p in board or ()):
        return ""
    import pclost_view
    return pclost_view.bands(token, now, at)


def _body(board, now, token, error, line=None, v=None, far=None, term=False):
    if board is None:
        return (f'<div class="band dg" role="alert">{ui.icon("report_problem")}<div><p><b>PC 값을 못 읽었다</b> — '
                f'{ui.esc(error or "모름")}</p><p class="s12">등록은 {_settings_link()} 에서 본다 · 30초 뒤 다시 읽는다</p></div></div>')
    if not board:
        return ('<div class="pempty"><p>등록한 PC 가 없다 — 무거운 실행을 나눠 받을 PC 를 설정에서 더한다. '
                f'{_here(" 는", "은")} ssh 대상 <code>local</code> 이다.</p>'
                f'<a class="pbtn" href="{ui.esc(ui.addr(SETTINGS_HREF))}">{ui.icon("add")}PC 더하기</a></div>'
                + (_term_need(term) if term and any(r["kind"] != "windows" for r in term["rows"]) else "")          # 윈도우 줄은 허락이 들지 않는다
                + _att(term, board) + (_term_foot(term) if term is None or bool(term and term.get("unknown")) else ""))
    rows = {r["name"]: r for r in term["rows"]} if term else {}
    taking = [p for p in board if p["takes"]]
    nots = [p for p in board if not p["takes"]]
    h = _term_need(term) + _lost_bands(token, board, now, "pc") + _stale_band(board, now) + _idle_band(v)
    free = sum(_heavy(p, line) == "비었다" for p in board) if _lined(line) else linewords.UNREAD
    said = (f'<p>일을 받는 PC <b class="num">{len(taking)}</b> / {len(board)} · '
            f'비어 있는 PC <b class="num">{free}</b></p>')
    h += '<div class="sum">' + (f'<div class="sumt">{said}<span class="s12">터미널 고르기 <kbd>t</kbd></span></div>' if rows else said)
    if nots:
        h += ('<p class="sumwhy">안 받는 PC — '
              + " · ".join(f'<a href="#pc-{ui.esc(p["name"])}" data-jump>{ui.esc(_nm(p))}</a> {status(p)[0]}' for p in nots)
              + "</p>")
    h += _glance(board, line, rows) + "</div>" + _att(term, board)
    h += '<div class="pgrid" data-rows>' + "".join(_card(p, now, token, line, board, v, _far(far, p), rows.get(p["name"])) for p in board) + "</div>" + _repos(v, now, why=False)
    apart = term is None or bool(term and term.get("unknown"))          # 꺼졌거나 못 읽었으면 제 줄로 선다
    h += (_term_foot(term) if apart else "") + (f'<p class="foot">과부하 — 15분 부하 코어당 {pcs.LOAD15_PER_CORE_MAX:g} · 메모리 기다림(1분) {pcs.PSI_MEM60_MAX:g}% · '
          f'쓸 수 있는 메모리 {pcs.MEM_AVAIL_MIN_PCT:g}% 가운데 하나를 넘으면. 바쁨으로 뜬 PC 도 일을 받는다. '
          f'늘 켜 둔 PC 가 닿지 않으면 5분 점검에서 두 번 이어진 뒤 '
          f'알린다. 등록은 {_settings_link()}.{"" if apart else _term_foot(term)}</p>')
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
    watch = ""
    if copystate.status(pc, now)["watch"] is False:
        watch = (f'<div class="meta" data-copy-watch>관제소 PC 가 죽으면 폰에 알릴 감시가 {ui.esc(pc)} 에 없다. 그 PC 에서 친다: '
                 f'<code>python3 {ui.esc(consolecopy_restore.DEFAULT_ROOT)}/bin/console-copy --watch on</code></div>')
    if bad:
        return f'<p class="set-err" data-copy>{ui.icon("report_problem")}<span>{text}</span></p>{watch}'
    return f'<div class="meta" data-copy>{text}</div>{watch}'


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


def render_page(board, *, bad, warn, now, token, error="", line=None, goes=None, far=None, term=None):
    """현황 PC 탭 한 장. `board` 는 `pcs.current_board` 꼴, 못 읽었으면 None(그때 `error` 가 까닭 글). `bad`·`warn` 은 다른 두 탭의
    표지(`perf_view.tabs`). `line` 은 `linestate.for_view` 의 것이다(시험 줄, 이슈 #2669), `goes` 는 `goes_of`, `far` 는 `far_of` 의 답이다.
    `term` 은 `termopen.facts` 의 답 — 꺼져 있으면 None, 못 읽었으면 `termopen.UNKNOWN`, 손님과 보는 사람이면 False(이슈 #20898). 쪽 전체가 `REFRESH_S` 마다 다시 그려지고 메뉴가 열려 있으면 `web/fresh.js` 가 미룬다.
    키(`o`·메뉴 `1~4`)와 한눈 줄 누름의 포커스 옮기기는 `web/pcs.js`, 메뉴 바깥 누름·Esc·화살표는 `web/rowmenu.js` 다."""
    last = f' data-last="{ui.esc(term["last"])}"' if term else ""          # `t` 가 먼저 가는 PC — 마지막에 붙은 것
    body = (f'<style>{ui.INFRA_CSS}{ui.PCS_CSS}{ui.TERMOPEN_CSS if term else ""}</style>'
            + perf_view.tabs("pc", bad=bad, warn=warn, sub=f"{REFRESH_S}초마다 · {_when(now, now, secs=True)}", pc_bad=trouble(board))
            + f'<div class="pcs" data-pcs{last}>{_copy_band(board, now)}{_failed_band(far)}{_body(board, now, token, error, line, goes, far, term)}</div>'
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
                 "only_on_net": "", "wd_dir": "", "net_cap_gb": 0, "net_hour_gb": 0, "net_over": "hold", "net_max_mbps": 0}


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


def _num_input(fid, name, lo, hi, val, *, optional=False):
    """`optional` 은 비워도 되는 칸이다 — 0(제한 없음)은 빈 칸으로 그린다."""
    need = 'placeholder="제한 없음"' if optional else "required"
    return (f'<input type="number" id="{ui.esc(fid)}" name="{name}" {need} min="{lo}" max="{hi}" step="1" '
            f'value="{ui.esc("" if optional and not val else val)}">')


def _text_input(fid, name, val, *, pat, req=False, extra=""):
    return (f'<input type="text" id="{ui.esc(fid)}" name="{name}"{" required" if req else ""} value="{ui.esc(val)}" pattern="{ui.esc(pat)}" '
            f'autocomplete="off" spellcheck="false" placeholder=" "{extra}>')


def _seats_guess(sample):
    """메모리로 어림한 세션 자리(GiB ÷ 4, 1~8). 아직 못 잰 PC 면 2 다."""
    total = (sample or {}).get("mem_total")
    return max(1, min(8, total // (4 << 30))) if total else 2


SEATS_ALONE = 16            # 다른 PC 가 없는 관제소의 「세션 자리」 칸 — 막는 데 안 쓰는 수라 앞의 위끝을 그대로 둔다


def _session_fields(p, v, far):
    """「받는 일」과 「세션 자리」 두 칸. 켠 PC 를 되돌리는 길은 라디오가 아니라 「세션 그만 받기」다 — 저장 한 번에 세션과 집이 함께 흔들리지 않게."""
    fid, gid, hid = f"{p}-ss", f"{p}-jobs-l", '<input type="hidden" name="{}" value="{}">'
    run = "무거운 실행만 — 저장소가 정해 둔 시험·빌드만 간다 · 세션까지 — "
    pick = _radios("jobs", v["jobs"], [("run", "무거운 실행만"), ("session", "세션까지")])
    if v["ssh"] == "local":
        top = pcs.SEATS_MAX if far or int(v["session_slots"] or 0) > SEATS_ALONE else SEATS_ALONE
        cap = (f"동시에 뜰 세션 수(0~{top}). 0 이면 전체 상한만 따른다. 받는 일이 무거운 실행만이면 0 으로 저장된다" if far else
               f"동시에 뜰 세션 수(0~{top}). 이 수로 막는 것은 아직 안 된다 — 적어 둘 뿐이다. 받는 일이 무거운 실행만이면 0 으로 저장된다")
        return _fld("받는 일", pick, run + ("새 이슈의 세션이 이 PC 에도 뜬다" if far else "이슈의 「PC」 칸에서 이 PC 를 고르면 세션도 여기에 뜬다"), gid=gid), _fld(
            "세션 자리", _num_input(fid, "session_slots", 0, top, v["session_slots"]), cap, fid=fid)
    if v.get("leaving"):
        return _fld("받는 일", hid.format("jobs", ui.esc(v["jobs"])) + hid.format("session_slots", ui.esc(v["session_slots"])) + '<span class="pc-na">세션을 정리하는 중</span>',
                    "정리가 끝나면 무거운 실행만 받는다", gid=gid), ""
    on, guess = v["jobs"] == "session", _seats_guess(v.get("sample"))
    seats = _num_input(fid, "session_slots", 0, pcs.SEATS_MAX, v["session_slots"] if on else v["session_slots"] or guess)
    say = f"동시에 뜰 세션 수(0~{pcs.SEATS_MAX}). 0 이면 세션이 안 온다"
    if on:
        return _fld("받는 일", hid.format("jobs", "session") + '<span class="pc-na pc-set">세션까지</span>',
                    "되돌리는 길은 위의 「세션 그만 받기」다. 도는 세션과 저장소의 집을 먼저 정리한다", gid=gid), _fld("세션 자리", seats, say, fid=fid)
    total = (v.get("sample") or {}).get("mem_total")
    say += "" if v["session_slots"] else f". 메모리 {_gib(total)} GiB 를 보고 {guess} 를 채워 두었다" if total else f". 메모리를 아직 못 재 {guess} 를 채워 두었다"
    return _fld("받는 일", pick, run + "이슈의 세션도 이 PC 에 뜬다. 저장하면 갖출 것을 확인하고, 다 갖춘 뒤에 세션을 받는다", gid=gid), _fld(
        "세션 자리", seats, say, fid=fid).replace('class="pc-f"', 'class="pc-f pc-ssf"', 1)


def _form(token, row, *, new, rank, far=None):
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
              f"{_here(' 는', '은')} <code>local</code>. 사내 직결 이름(<code>사용자@이름.local</code>)으로 적으면 사내망을 벗어날 때 저절로 빠진다. "
              "키와 토큰은 이 폼이 받지 않는다", fid=f"{p}-ssh")
    jobs, seats = _session_fields(p, v, far)
    h += jobs + seats
    h += _fld("무거운 시험", _radios("slots", "1" if int(v["slots"]) else "0", [("1", "받는다"), ("0", "안 받는다")]),
              "받으면 전체 시험이나 빌드가 차례대로 한 번에 하나씩 온다", gid=f"{p}-slots-l")
    h += _fld("켜 두는 방식", _radios("on_mode", v["on_mode"], [("always", "늘 켜 둠"), ("sometimes", "가끔 켬")]),
              "늘 켜 둠 — 닿지 않으면 5분 점검 두 번 뒤 알린다 · 가끔 켬 — 꺼져도 알리지 않는다", gid=f"{p}-on-l")
    h += _fld("차례", _num_input(f"{p}-rank", "rank", 1, 999, v["rank"]),
              ("새 PC 는 지금 맨 끝 다음 차례로 채워 둔다. " if new else "") + "작을수록 먼저 고른다(1~999). 같으면 이름 순", fid=f"{p}-rank")
    traffic = v.get("traffic") or {}
    for name, label, what, key, unit in (("net_cap_gb", "하루 트래픽 한도(GB)", "받은 것과 보낸 것을 더한 양이다", "top_day", "날"),
                                         ("net_hour_gb", "1시간 트래픽 한도(GB)", "최근 60분 동안 오간 양이다", "top_hour", "1시간")):
        say, top = f"{what}. 비우면 제한이 없다.", traffic.get(key)
        if top:                                 # 한도를 고르는 근거 — `[날, 바이트]`
            say += f" 최근 7일 가운데 가장 많이 쓴 {unit}은 {top[0][5:]} 의 {pcnet.gb(top[1])} GB 다"
        h += _fld(label, _num_input(f"{p}-{name}", name, 1, pcs.NET_CAP_MAX, v[name], optional=True), say, fid=f"{p}-{name}")
    h += _fld("최대 속도(Mbps)", _num_input(f"{p}-net_max_mbps", "net_max_mbps", 1, pcs.NET_MAX_TOP, v["net_max_mbps"], optional=True),
              "받는 속도와 보내는 속도에 저마다 듣는다. 비우면 제한이 없다. PC 전체가 느려지고, 너무 낮으면 시험이 시한을 넘길 수 있다. "
              "그 PC 에서 관리자 명령을 한 번 쳐야 듣는다", fid=f"{p}-net_max_mbps")
    h += _fld("한도를 넘으면", _radios("net_over", v["net_over"], [("hold", "알리고 새 일을 안 보낸다"), ("alert", "알리기만")]),
              "하루 한도와 1시간 한도에 함께 듣는다. 알림은 한도마다 하루 한 번이다. 도는 시험은 끝까지 가고, 하던 이슈는 다음 회차도 이 PC 에 뜬다", gid=f"{p}-over-l")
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


def _net_max_after(p):
    """지우기 확인에 붙는 최대 속도의 뒤처리(이슈 #20768) — 정하지 않은 PC 면 빈 글이다. 지운 뒤에는 말할 카드가 없다."""
    if not p.get("net_max_mbps"):
        return ""
    return (f'<p class="s12">최대 속도({p["net_max_mbps"]} Mbps)도 함께 푼다. 지금 꺼져 있거나 안 닿는 PC 는 안 풀리고 제한이 남는다. '
            f'관리자 프로그램까지 걷으려면 그 PC 에서 <code>sudo python3 /usr/local/sbin/watchdog-netmax net-max-remove</code> 를 친다.</p>')


def _delete_box(token, name, call="", more=""):
    """지우기 확인(결정 20) — `<details>` 요약이 「지우기」 ↔ 「그만」으로 바뀌고, 펼치면 한 문장과 한 단추. 도는 것 잠금은 판 3 몫이다. `call` 은 화면이 부르는 이름(`_nm`)이다, 안 주면 `name` 이다."""
    import repo_state       # 함수 안 — 조사 도우미만 쓴다
    call = call or name
    n = ui.esc(call)
    eul = ui.esc(repo_state.josa(call, "을", "를")[len(call):].strip())
    return (f'<details class="pc-del"><summary class="pbtn dg"><span class="when-closed">{ui.icon("delete")}{n} 지우기</span>'
            f'<span class="when-open">그만</span></summary>'
            f'<div class="pc-cf" role="group" aria-label="{n} 지우기 확인"><p><b>{n}</b> {eul} 등록에서 지운다. '
            f'PC 쪽 키 줄과 pcagent 는 그 PC 에서 따로 지운다(설치 안내 「되돌리기」).</p>{more}'
            f'<form method="post" action="{ui.esc(ui.addr(FORM_PATHS[FORM_OPS.index("delete")]))}">'
            f'{_hid(token)}<input type="hidden" name="name" value="{ui.esc(name)}">'
            f'<button class="pbtn dg" type="submit">{ui.icon("delete")}{n} {eul} 지운다</button></form></div></details>')


def _on_cells(p):
    cond = [_ON.get(p["on_mode"], p["on_mode"])]
    if p.get("only_on_power"):
        cond.append("전원에 꽂혔을 때만")
    if p.get("only_on_net"):
        cond.append(f'사내망 {p["only_on_net"]}')
    caps = [f"{word} {p[col]} GB" for col, word in (("net_cap_gb", "하루"), ("net_hour_gb", "1시간")) if p.get(col)]
    if caps and p.get("net_over") == "alert":
        caps.append("넘으면 알리기만")
    top = [f"최대 {p['net_max_mbps']} Mbps"] if p.get("net_max_mbps") else []
    return cond + caps + top


def _jobs_slots(p, f=None):
    """받는 일 한 줄 — 무거운 시험은 안 받을 때만 말한다. 아직 세션을 못 받는 PC 의 세션 자리 수는 싣지 않는다 — 되는 것처럼 읽힌다."""
    seats = f' · {_hub_seats(p)}' if p["jobs"] == "session" and p["ssh"] == "local" else f' · 세션 {"모름" if _blind(p, f) else f["n"]} / {p["session_slots"]}' if _receives(f) else ""
    return f'{_jobs_tag(p)}{"" if p["slots"] else " · 무거운 시험 안 받는다"}{seats}'


def _bad_note(p, v):
    n = v and (v["pcs"].get(p["name"]) or {}).get("bad")
    return f'<span class="pc-s12 pc-bad">점검에서 모자란 것 {n}</span>' if n else ""


def _st_html(p):
    word, ic, tone = status(p)
    return f'<span class="st {tone}">{ui.icon(ic)}{word}</span>'


def _reg_row(p, v=None, f=None):
    jobs, (note, tone) = _jobs_slots(p, f), _sess_note(p, f)
    n = ui.esc(p["name"])
    first = f'<span class="pc-s12">{ui.esc(p["reasons"][0]["text"])}</span>' if p["reasons"] else ""
    ssh, call = _ssh_of(p, " · local"), ui.esc(_nm(p))
    return (f'<tr data-pc-name="{n}"><td class="n">{p["rank"]}</td>'
            f'<td class="nw"><a class="pc-nm" href="#pc-edit-{n}" title="{call} 고치기 (Enter)"><b>{call}</b></a></td>'
            f'<td><span class="pc-s12">{ui.esc(ssh)}</span></td>'
            f'<td><span class="nw">{ui.esc(jobs)}</span>{f"""<span class="pc-s12 {tone}">{ui.esc(note)}</span>""" if note else ""}</td>'
            f'<td>{" · ".join(ui.esc(c) for c in _on_cells(p))}</td><td>{_st_html(p)}{first}{_bad_note(p, v)}</td>'
            f'<td class="go"><a class="pbtn" href="#pc-edit-{n}">{ui.icon("edit")}고치기</a></td></tr>')


def _reg_item(p, v=None, f=None):
    jobs, (note, tone) = _jobs_slots(p, f), _sess_note(p, f)
    n = ui.esc(p["name"])
    ssh = _ssh_of(p)
    l2 = " · ".join(x for x in (ssh, jobs.partition(" · ")[2], _ON.get(p["on_mode"], p["on_mode"])) if x)
    return (f'<li data-pc-name="{n}"><a href="#pc-edit-{n}"><span><b>{ui.esc(_nm(p))}</b> <span class="pc-s12">{_jobs_tag(p)}</span></span>'
            f'{_st_html(p)}<span class="l2">{ui.esc(l2)}'
            + (f'<span class="pc-s12 {tone}">{ui.esc(note)}</span>' if note else "") + f'{_bad_note(p, v)}</span></a></li>')


def _edit_panel(p, now, token, rank, got=None, v=None, far=None):
    f = _far(far, p)
    n = ui.esc(p["name"])
    return (f'<div class="pc-ed" id="pc-edit-{n}" tabindex="-1"><div class="pc-eh"><h3>{ui.esc(_nm(p))} 고치기</h3><a class="pc-end" href="#sec-pc">그만</a></div>'
            f'<div class="pcs pc-now">{_st_html(p)}{_why(p, now)}{_acts(p, now, token, SETTINGS_BACK)}</div>'
            + check_box(token, p, got, now, v, f) + (f'<div class="pc-acts">{_stop_box(token, p, f)}</div>' if f and not f["leave"] else "")
            + _form(token, p, new=False, rank=rank, far=far)
            + ("" if f and f["leave"] else f'<div class="pc-delwrap">{_stop_box(token, p, f, delete=True) if f else _delete_box(token, p["name"], _nm(p), _net_max_after(p))}</div>') + "</div>")


def _new_panel(token, rank):
    return (f'<div class="pc-ed" id="{NEW_ID}" tabindex="-1"><div class="pc-eh"><h3>새 PC</h3><a class="pc-end" href="#sec-pc">그만</a></div>'
            '<p class="pc-lead">더한 뒤 그 PC 에 관제소 키 줄과 pcagent 를 두는 일은 터미널에서 한다 — 폰에서는 등록 값까지만 끝난다.</p>'
            + _form(token, None, new=True, rank=rank) + "</div>")


def settings_card(token, board, now=None, error="", head_tail="", goes=None, checks=None, pcck="", far=None, copy_pc=""):
    """설정 화면 「PC」 카드(`settings_page.render_page` 가 「도메인으로 열기」 뒤에 싣는다). `board` 는 `pcs.current_board` 꼴이고,
    못 읽었으면 None(`error` 가 까닭 글). `head_tail` 은 머리 제목 뒤에 붙는 조각(설정 화면의 「바로 걸림」 꼬리표 — 이슈 #20485, 이미
    이스케이프한 것). `goes` 는 `goes_of` 의 답, `checks` 는 `pccheck.KEEPER.view()`, `pcck` 는 방금 저장해 점검을 볼 PC 이름이다(모르는 이름은
    버린다). `far` 는 `far_of` 의 답이고, 준비하거나 정리하는 PC 의 칸은 `pcck` 가 없어도 맨 위에 선다.
    `copy_pc` 는 설정 `copy.pc` 의 값이다 — 「구성」 줄(`confline`)이 끊긴 PC 와 다리의 띠 아래에, 옮기는 중과 사본으로 켠 때는 그 위에 선다. 카드는 `<div class="card" id="sec-pc">` 로 시작한다 — 절 이동 칩 시험이 그 꼴만 센다."""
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
    seen = "".join(check_box(token, p, checks.get(p["name"]), now, goes, _far(far, p)) for p in board if p["name"] == pcck or _pinned(p, _far(far, p)))
    if board:
        reg = ('<table class="pc-reg"><thead><tr><th class="n">차례</th><th>이름</th><th>ssh 대상</th><th>받는 일 · 자리</th>'
               '<th>켜 두는 방식 · 쓸 조건</th><th>지금</th><th><span class="pc-sr">고치기</span></th></tr></thead>'
               '<tbody data-rows>' + "".join(_reg_row(p, goes, _far(far, p)) for p in board) + "</tbody></table>"
               '<ul class="pc-list" data-rows>' + "".join(_reg_item(p, goes, _far(far, p)) for p in board) + "</ul>")
    else:
        reg = f'<p class="pc-empty">등록한 PC 가 없다. {_here(" 는", "은")} ssh 대상 <code>local</code> 로 더한다.</p>'
    panels = "".join(_edit_panel(p, now, token, rank, checks.get(p["name"]), goes, far) for p in board) + _new_panel(token, rank)
    more = f'<div class="pcs">{_repos(goes, now, why=True)}</div>' if goes else ""
    idle = f'<div class="pcs">{_idle_band(goes)}</div>' if goes and goes["idle"] else ""
    import confline                                          # 함수 안 — 설정 카드에서만 싣는다
    top, conf = confline.card(board, copy_pc, now)
    bands = _lost_bands(token, board, now, "set") + _failed_band(far)
    return head + lead + f'<div class="pcset">{conf + bands if top else bands + conf}{seen}{_logins(token, far, now)}{idle}{reg}{panels}{_foot(board, far)}{more}</div></div>'
