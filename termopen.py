"""termopen — 터미널과 원격 데스크톱을 여는 자리의 재료(이슈 #20898, 시안 판단 7·8·16·28·29·31·32).

현황 PC 탭(`pc_view`)과 검색 창(`palette`)이 같은 줄을 쓴다. 여는 일은 `web/termopen.js` 가 한다.

- `facts(conn, board, now)` → `{"rows", "last", "lock"}`, 기능이 꺼져 있으면 None. `rows` 의 줄은 `{"name", "kind", "label", "state", "lock"}` 이고
  윈도우 줄에는 `rdp`(`termhosts.rdp` 의 답)가 더 있다.
- `safe(…)` 는 같은 답을 던지지 않고 준다. 무엇이 깨졌으면 `UNKNOWN`(줄이 비고 `unknown` 이 참)이다 — None 은 「꺼져 있다」라 그것으로 답하지 않는다.
- `label` 은 이름 옆에 늘 서는 글(`termhosts.label`), `state` 는 산 셸의 글이고 없으면 빈 글이다.
- `lock` 은 「이 기기는 허락 전」이다. True 는 확실히 그렇다(지금 길로 허락한 기기가 하나도 없다), None 은 기기 파일을 못 읽었거나 이 브라우저가 제 열쇠를 봐야 안다
  (`wdTermOpen.mine`), False 는 허락이 드는 자리가 아니다(윈도우 줄, 도메인에서 안 열기로 한 관제소의 도메인 화면).
"""
import sys
import time

import config
import defaults
import pcs
import termdoor
import termhosts
import termkeys

KEY = "pc:"                 # 검색 창의 줄 열쇠 머리 — 「최근 연 것」에도 이 열쇠로 남는다


UNKNOWN = {"rows": [], "last": "", "lock": False, "unknown": True}
_said = {}                  # 자리 → 마지막에 적은 까닭. 30초마다 다시 읽는 화면이 같은 줄을 쌓지 않게, 나으면 지운다


def _say(what, e=None):
    """못 읽은 까닭을 한 번만 적는다. 예외의 글에는 기기 파일의 속이 섞일 수 있어 이름만 적는다."""
    why = type(e).__name__ if e else None
    if why and _said.get(what) != why:
        print(f"termopen: {what} 못 읽었다 — {why}", file=sys.stderr, flush=True)
    _said[what] = why


def _shells():
    """PC 이름 → 셸을 연 때. 셸을 못 세어도 화면은 선다."""
    try:
        got = {s["pc"]: s["since"] for s in termdoor.shells()}
    except Exception as e:      # noqa: BLE001
        _say("산 셸을", e)
        return {}
    _say("산 셸을")
    return got


def _state(since, now):
    if not isinstance(since, (int, float)):
        return "연 셸이 돈다"
    d = time.localtime(since)
    return time.strftime("%H:%M" if d[:3] == time.localtime(now)[:3] else "%m-%d %H:%M", d) + " 에 연 셸이 돈다"


def _lock(conn):
    way = "domain" if config.request_is_relay() else "direct"
    if way == "domain" and not defaults.get(conn, "term.domain"):
        return False
    try:
        mine = any(d["way"] == way for d in termkeys.devices())
    except Exception as e:      # noqa: BLE001
        _say("허락한 기기를", e)
        return None
    _say("허락한 기기를")
    return None if mine else True


def facts(conn, board=None, now=None):
    if not termkeys.on(conn):
        return None
    now = time.time() if now is None else now
    live, lock, rows = _shells(), _lock(conn), []
    for p in termhosts.places(conn, pcs.current_board() if board is None else board):
        row = {"name": p["name"], "kind": p["kind"], "label": termhosts.label(p),
               "state": _state(live[p["name"]], now) if p["name"] in live else "", "lock": lock}
        if p["kind"] == "windows":
            try:
                row.update(lock=False, rdp=termhosts.rdp(p))
            except termhosts.Refused:       # 표에 손으로 적힌 이상한 줄 — 링크로 못 나간다
                continue
        rows.append(row)
    last = conn.execute("SELECT pc FROM term_log ORDER BY id DESC LIMIT 1").fetchone()
    return {"rows": rows, "last": last[0] if last else "", "lock": lock}


def safe(conn, board=None, now=None):
    try:
        got = facts(conn, board, now)
    except Exception as e:      # noqa: BLE001
        _say("붙을 PC 를", e)
        return UNKNOWN
    _say("붙을 PC 를")
    return got


def names(items):
    """`palette.items` 의 답에서 지금 설 수 있는 줄의 열쇠."""
    return {KEY + p["name"] for p in items.get("places", ())}
