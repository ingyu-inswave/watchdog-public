"""상태 표시줄(이슈 #20109) — 데스크톱 셸 바닥 줄의 칸과 펼친 판을 HTML 조각으로 짓는다. `GET /statusbar` 의 몸이다.

답은 `{"at": epoch 초, "line": {칸 이름: html}, "asks": [이슈 번호] | null, "turns": {이슈 번호: {"sid", "state", "n"}} | null,
"pane": {"key", "html"} | null}` 다. 셸은 5초마다 묻고 달라진 조각만 갈아 끼운다.
칸 하나는 `<a class="sb-c …">` 통째이고, 말할 것이 없는 칸(플러그인 없음, 알림 정상)은 빈 글이다. 판은 `<div class="sb-cols">` 안쪽
상자들이고 물은 판 하나만 짓는다. 꼴과 클래스 이름의 정본은 `specs/2026-12-08-statusbar-20108-r4-mockups/bars/` 다.

- 문턱은 `LIMITS` 표 하나다. 줄과 판, 현황 화면의 디스크 절(`console.DISK_WARN_PCT`)이 같이 읽는다.
- 값은 갈래마다 모은다(`mine`·`ops`·`box`). 값 하나가 예외를 내면 그 칸과 그 상자만 ○ 「못 읽음」이다.
- 「결정」과 「내 차례」는 메뉴 숫자(`menucount.Counter.view`)의 값이다. 메뉴의 결정 칸이 함께 세는 권한 요청은 「권한」 칸이 세므로
  「결정」에서 뺀다(이슈 #20151) — 콘솔이 `BOARD.menu` 에 꽂는다.
- 보는 저장소(이슈 #20179 판 4 작업 3) — 값은 하나를 짓고, 그린 줄·판은 (접두, 범위)마다 든다. 결정·내 차례 칸은 셈의 `by`·행의 `repo`,
  권한 칸은 행의 `scope`, 머지 칸은 줄 키로 거른다(`_narrow`). 맨 앞 칸(`scope`)이 보는 저장소와 그 밖의 수·문제·줄 정지를 말한다(판단 61·78).
  범위는 요청 쿠키의 기억한 값(`ui.scope()`)이다 — 라우트가 넘기고, 잠시 보기는 따르지 않는다(판단 47).
- 다른 PC(이슈 #20676) — 일을 받는 PC 마다 한 칸(`far_boxes`)이 타워 다섯 칸 뒤에 선다. 일은 세션과 무거운 시험(이슈 #20848)이다. 값은 30초 표본(`pcs.json`)이라
  CPU 사용률과 그래프가 없고, 못 읽은 PC 는 「모름」이다. 타워 다섯 칸은 늘 콘솔이 도는 PC 의 것이다. 다른 PC 가 없으면 줄, 판, 폰의 부하가 모두 그대로다.
  폰의 띠에 서는 PC 는 `_standing` 이 가른다. 빼 둔 시험 PC 는 폰의 판에만 선다.
- 읽기만 한다. DB 는 읽기 전용으로 열고, 이슈·머지 셈을 걸지 않는다. 요청 밖에 거는 것은 셋이다 — 타워 판이 물을 때의
  프로세스 훑기(`procs_wanted`), 계정 자리(`ACCT_SLOT`)의 플러그인이 스스로 하는 일, 그리고 뒤 대화 칸 신호(`turns`)가 짓기마다
  부르는 산 목록 손잡이(`BOARD.agents`) — 콘솔이 꽂은 그 손잡이가 `_agents_warm()` 으로 목록이 `AGENTS_WARM_AGE`(20초)보다 낡았으면
  `claude agents` 갱신을 요청 밖에서 건다. 상태 표시줄이 열려 있는 동안 대략 20초마다 한 번이다(기다리지 않는다).
- 이 모듈은 `console` 을 import 하지 않는다(콘솔은 `__main__` 이라 두 벌이 실린다)."""
import datetime as dt
import math
import operator
import os
import re
import sqlite3
import sys
import threading
import time
import typing

import boxstat
import changes
import codestage
import config
import dash_collect
import deploymark
import driver
import issues
import menucount
import merge_lane
import merge_progress
import merge_queue
import merge_worker
import mirror
import pcmark
import pcs
import notify
import permask
import plugin_registry
import secretary_board
import secretary_ledger
import sessfacts
import sessguard
import sessionchat
import sessionlist
import settings_page
import teamapi
import teamver
import tracker
import transcript
import ui
import updateinfo

PATH = "/statusbar"
ACCT_SLOT = "statusbar.accounts"
ACCT_PCS = True                 # 그 자리의 답에 다른 PC 의 줄(`pc` 칸)을 받을 줄 안다 — 플러그인이 보고 싣는다
KEEP_S = 4.0                    # 창 여럿이 묻는 간격(5초)보다 짧게 — 한 창이 앞 답을 두 번 받지 않는다
FRESH_S = 600.0                 # 막 켜진 경고가 바탕을 갖는 시간(판단 102)
PC_OLD_S = 120.0                # 다른 PC 의 표본(30초마다)이 이보다 오래됐으면 지금 값이 아니다 — PC 탭의 값 멈춤 띠와 같은 값
ACCT_OLD_S = 1200               # 계정 값이 이보다 오래됐으면 값 시각을 적는다
ROWS = menucount.ROWS           # 판의 목록 줄 수
LANES = 6                       # 판의 머지 저장소 줄 수
CUT = 60
_FMT = "%Y-%m-%dT%H:%M:%S"

_ge, _gt, _le = operator.ge, operator.gt, operator.le
# 값 → (주의, 위험). 값은 화면에 보이는 수로 넘긴다 — 89.6% 는 「90%」로 보이므로 90 이다.
LIMITS = {
    "cpu": ((_ge, 90), None),                   # 사용률 % — 전체, 코어마다, 그래프 열마다
    "load": ((_gt, 1), None),                   # 1분 부하 ÷ 코어 수
    "temp": ((_ge, 0), (_ge, 10)),              # 센서가 준 높음 기준을 넘은 °C
    "mem": ((_ge, 90), None),                   # 사용 %
    # 개인 home 플러그인의 disk 점검(`homeconf.DISK_PCT_MAX`, docs/monitoring.md 「사용률 > 85%」)과 같은 문턱이다. 핵심은 개인 묶음을
    # import 하지 않아 값을 따로 든다 — 바꾸면 둘 다 바꾼다.
    "disk": ((_gt, 85), (_ge, 95)),
    "acct": ((_ge, 80), (_ge, 95)),             # 5시간·7일 창을 쓴 %
    "batch": ((_le, 3 * 3600), None),           # 마지막 실패 뒤 초
    "sess": ((_gt, sessionlist.BAR_OLD_S), None),       # 세션 목록의 나이 초 — 화면의 낡음 칩이 같은 값으로 물러난다
    # 기다림(PSI `some avg10` %) — 현황 성능 탭의 기다림 줄·탭 표지 문턱이다. 알림에는 잇지 않는다(이슈 #20163 r1 결정 7)
    "psi": ((_ge, 10), None),
}
SEVERITY = {"urgent": "stop"}                   # 현황 점검 등급 → 정도. 나머지(high·모르는 값)는 주의
LINK = {"behind": ("warn", "뒤처짐"), "blocked": ("stop", "멈춤"), "token": ("stop", "끊김")}     # `teamver` 상태 → (정도, 낱말)


def judge(key, value):
    """문턱 표로 잰 정도 — `""`(정상)·`"warn"`(주의)·`"stop"`(위험). 값을 모르면 `""` 다."""
    warn, stop = LIMITS[key]
    for word, rule in (("stop", stop), ("warn", warn)):
        if rule is not None and value is not None and rule[0](value, rule[1]):
            return word
    return ""


def warn_at(key):
    """주의가 켜지는 수 — 풍선 글과 현황 화면이 읽는다."""
    return LIMITS[key][0][1]


THIS = "이 머신"             # `merge_lane` 의 처음 이름


def box_name():
    """이 기계의 이름 — site `[dashboard.machines] local`, 없으면 「이 머신」(대시보드와 같은 값). 다른 PC 의 값도 함께 서면(이슈 #20676) 「이 머신」은 어느 것인지
    모르는 말이라 「관제소 PC」다 — 띄울 PC 고르기와 「PC」 카드가 부르는 이름이다."""
    name = merge_lane._role_names()["local"]
    return "관제소 PC" if name == THIS and _far() else name


def _run_pc(p):
    """시험만 받는 다른 PC 인가(이슈 #20848) — 내보내는 중이거나 무거운 시험까지 안 받게 둔 PC 는 아니다. 닿지 않는 PC 의 까닭에는 `noheavy` 가
    안 실려 등록 값(`slots`)을 본다."""
    return p.get("jobs") == "run" and p.get("ssh") != "local" and not p.get("leaving") and p.get("slots", 1) != 0


def _standing(p):
    """`(띠에 서나, 뺀 까닭 글)` — 설계 4절 표의 차례다. 빼 둔 PC, 아직 안 잰 PC, 꺼져 있는 것이 보통인 PC 는 안 선다."""
    codes = {r["code"]: r["text"] for r in p.get("reasons") or ()}
    gone = next((codes[c] for c in pcs.TAKEN_OUT if c in codes), "")
    if p.get("leaving") or gone or "unseen" in codes:
        return False, gone
    return bool(p.get("reach")) or pcs.alerting(p), ""


def _far():
    """다른 PC 의 칸도 함께 서나. 시험만 받는 PC 는 꺼짐·빼 둠으로 이름이 오락가락하지 않게 등록된 뜻만 본다."""
    try:
        if any(pc != mirror.LOOP for pc in mirror.pcs()):
            return True
    except mirror.Unreadable:
        return True                         # `far_boxes` 와 같은 쪽
    rows = (pcs.read_state() or {}).get("pcs")
    return isinstance(rows, list) and any(map(_run_pc, rows))


def group_name():
    """머신 묶음과 그 탭의 이름 — 다른 PC 의 칸도 함께 서면(이슈 #20676) 「PC」다."""
    return "PC" if _far() else box_name()


# ── 값 모으기 ─────────────────────────────────────────────────────────────────────────────────────

class Fail(typing.NamedTuple):
    """못 얻은 값 — 칸은 ○ 와 `word`, 풍선과 판은 `why` 까지."""
    why: str
    word: str = "못 읽음"


class _Dead:
    """못 연 DB 연결 자리 — 쓰는 값마다 그 까닭으로 실패하고, DB 를 안 보는 값은 산다."""

    def __init__(self, err):
        self._err = err

    def __getattr__(self, name):
        raise self._err


def _each(fns):
    out = {}
    for key, fn in fns.items():
        try:
            out[key] = fn()
        except Exception as e:  # noqa: BLE001 — 값 하나의 실패는 그 칸만 접는다(적는 것은 `Board`)
            out[key] = Fail(str(e) or type(e).__name__)
    return out


def _iso(d):
    return d.strftime(_FMT)


def _epoch(stamp):
    """우리 시각 글 → epoch 초, 못 읽으면 None."""
    try:
        return dt.datetime.strptime(str(stamp)[:19], _FMT).timestamp()
    except ValueError:
        return None


def mine(conn, now, menu=None):
    """내 몫 — 결정·내 차례·권한 요청·알림 발송·조수. 판도 이 값으로 그린다. `menu` 는 `menucount.Counter.view` 다(없으면 앞의 둘은 「세는 중」)."""
    try:
        got = {} if menu is None else menu()
    except Exception as e:  # noqa: BLE001
        got = dict.fromkeys((menucount.DECISIONS, menucount.ISSUES), Fail(str(e) or type(e).__name__))
    return _each({"dec": lambda: _tally(got, menucount.DECISIONS), "turn": lambda: _tally(got, menucount.ISSUES),
                  "perm": lambda: _perm(conn, now), "sink": lambda: notify.sink_state(conn, now=_iso(now)),
                  "sec": lambda: _sec(conn, now)})


def _sec(conn, now):
    """조수 칸의 값(이슈 #20111 판 3) — `/secretary/state` 와 같은 함수(`secretary_board.board`)다. 등록부를 못 읽으면 낱말이
    「상태 모름」이고 칸은 그대로 선다."""
    import next_action      # 함수 안 — 화면 묶음을 실으니 표시줄을 처음 지을 때만
    try:
        reg = sessguard.shown_rows()
    except sessguard.RegistryError:
        reg = None
    return secretary_board.board(conn, next_action.reader(conn), reg, now.timestamp())


def _tally(got, path):
    """그 칸의 `Tally` — 메뉴가 비워 두는 칸(아직 못 셈)은 「세는 중」, 「?」인 칸(못 셈)은 「못 읽음」이다."""
    if path not in got:
        return Fail("아직 한 번도 못 셌다", "세는 중")
    v = got[path]
    if v is not None:
        return v if isinstance(v, Fail) else v._replace(n=v.n - v.perms, perms=0)       # 권한 요청은 옆 칸이 센다
    return Fail(f"{menucount.STALE_S:g}초 넘게 못 셌다. 까닭은 콘솔 로그에 있다")


def _perm(conn, now):
    """열린 권한 요청 `{"n", "rows", "by"}` — 행은 범위마다 앞 `ROWS` 개의 합집합(오래된 것부터)이고 `scope` 를 단다. `by` 는 범위 → 수."""
    rows = permask.waiting(conn, now=now)
    out = []
    for r in menucount._top([{**r, "repo": r["scope"]} for r in rows]):
        since = _epoch(r["created"])
        out.append({"id": r["id"], "line": r["line"], "iid": r["iid"], "href": r["path"], "scope": r["scope"],
                    "age": "" if since is None else sessionlist.run_text((now.timestamp() - since) // 60, True)})
    return {"n": len(rows), "rows": out, "by": menucount._by(r["scope"] for r in rows)}


def ops(conn, now):
    """관제소 — 머지 큐·세션·배치·계정·현황·연결. 서지 않는 값(플러그인·팀 없음)은 None 이다."""
    return _each({"merge": lambda: _merge(conn, now), "sess": lambda: _sess(now), "batch": lambda: _batch(conn, now),
                  "acct": _acct, "infra": lambda: _infra(now), "conn": lambda: _conn(conn, now), "ver": lambda: _ver(conn)})


def _merge(conn, now):
    """저장소마다 `{"key", "repo", "halt": {"why", "at", "text"} | None, "run": (n, m, 단계) | None, "wait": 수}` — 등록 순. `key` 는 줄 키(범위 키)다."""
    halts, live = merge_queue._halts(conn), tracker.merge_reqs_live(conn)
    running = [r for r in live if r["state"] == "running"]
    steps = _steps(conn, now, running)
    out = []
    for key in dict.fromkeys([*config.MERGE_REPOS, *(merge_worker._repo_key(r) for r in live)]):
        mine_ = [r for r in live if merge_worker._repo_key(r) == key]
        row = {"key": key, "repo": merge_queue._repo_label(key), "halt": _halt(halts[key]) if halts.get(key) else None,
               "run": next((steps[r["id"]] for r in mine_ if r["id"] in steps), None),
               "wait": sum(1 for r in mine_ if r["state"] != "running")}
        if any(r["state"] == "running" for r in mine_) and (lost := pcmark.lost_home(key)):
            row.update(run=None, lost=lost)                 # 집이 안 닿는다(이슈 #20676) — 아직 도는지 모른다
        out.append(row)
    return out


def _halt(raw):
    """정지 글(`merge_worker._set_halt` — 「시각 · 큐 n #이슈 브랜치 무엇 — 요약」)에서 시각과 까닭 낱말."""
    known = {merge_worker.GATE_HALT: "게이트 실패", merge_worker.SYNC_HALT: merge_worker.SYNC_HALT}
    at = raw[:19] if _epoch(raw) is not None else ""
    return {"at": at, "text": raw, "why": next((w for k, w in known.items() if k in raw), "까닭은 머지 큐에")}


_STAGE_MEMO = (None, {})        # (단계 기록, {요청 id: (n, m, 단계 이름)}) — `Board` 의 잠금 안에서만 쓴다


def _steps(conn, now, rows):
    """도는 요청 id → (n, m, 단계 이름). 띠 셈(`live_bands`)이 이 줄에서 가장 무거워(CPU 14ms 안팎) 단계 기록이 그대로면 앞 값을 쓴다."""
    global _STAGE_MEMO
    if not rows:
        return {}
    ids = [r["id"] for r in rows]
    sig = [(r["id"], r["updated"]) for r in rows], tracker.merge_progress_map(conn, ids), tracker.merge_stages_map(conn, ids)
    if _STAGE_MEMO[0] != sig:
        bands = merge_progress.live_bands(conn, now)["bands"]
        _STAGE_MEMO = sig, {i: (b["idx"], b["total"], (b["current"] or {}).get("name") or "") for i, b in bands.items() if i in ids}
    return _STAGE_MEMO[1]


def _sess(now):
    import confline         # 함수 안 — 멈춤 판정과 그 글
    age, err = sessionlist.list_age(now.timestamp())
    got = {"age": age, "err": err, "n": sessionlist.list_live_n(), "busy": sessionlist.list_busy(), "level": "warn" if err else judge("sess", age)}
    if why := confline.held():
        got["held"] = why
    return got


def _batch(conn, now):
    since, until = _iso(now - dt.timedelta(days=1)), _iso(now + dt.timedelta(seconds=1))
    bad = tracker.batch_run_failures(conn, since, until)
    last = max(bad, key=lambda r: r["at"], default=None)
    at = None if last is None else _epoch(last["at"])
    return {"bad": len(bad), "runs": tracker.batch_run_total(conn, since, until), "last": last,
            "level": judge("batch", None if at is None else now.timestamp() - at)}


def _pct(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _acct():
    """계정 자리의 값 — Claude 를 안 쓰거나 등록한 플러그인이 없거나 계정이 없으면 None. 줄 이름(`short`)은 모두 같은 앞말에 번호가
    붙었을 때 번호만이다."""
    if not driver.uses_claude():
        return None
    fns = [fn for _plugin, fn in plugin_registry.FRAGMENTS.get(ACCT_SLOT) or ()]
    if not fns:
        return None
    # `plugin_registry.fragment_results` 는 실패를 부를 때마다 stderr 에 적는다 — 5초마다 묻는 자리라 까닭을 올려 `Board` 가 한 번만 적게 한다
    try:
        got = [fn() for fn in fns]
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"{type(e).__name__}: {e}") from e
    rows, far = [], []
    for r in (r for rs in got for r in (rs or ()) if isinstance(r, dict)):
        (far if r.get("pc") else rows).append(r)
    rows = [{"name": str(r.get("name") or "?"), "me": r.get("me") is True, "p5": _pct(r.get("p5")), "p7": _pct(r.get("p7")),
             "at": _pct(r.get("at"))} for r in rows]
    stems = [re.fullmatch(r"(.*?)(\d+)", r["name"]) for r in rows]
    same = all(stems) and len({m[1] for m in stems}) == 1
    for r, m in zip(rows, stems):
        r["short"] = m[2] if same else r["name"]
    return Accts(rows, [{k: str(r.get(k) or "") for k in ("pc", "name", "why", "last")} | {"bad": r.get("bad") is True} for r in far]) if far else rows or None


class Accts(list):
    """계정 칸 값 — 이 머신에서 재는 계정들. `pcs` 는 다른 PC 마다의 지금 로그인 `{"pc", "name", "why", "last", "bad"}` 이고(이슈 #20676) `why` 가 있으면
    모르는 것이다. 다른 PC 가 없으면 그냥 목록이다."""

    def __init__(self, rows, pcs):
        super().__init__(rows)
        self.pcs = pcs


def _infra(now):
    """현황 점검 `{"age": 초 | None, "rows": [{"name", "text", "level", "line"}]}` — 제공자가 없으면 None. `line` 은 줄이 셀 정도다."""
    provider = plugin_registry.PROVIDERS.get("infra")
    if provider is None:
        return None
    snap = provider.snapshot()
    snap = snap if isinstance(snap, dict) else {}
    try:
        age = int(now.timestamp() - float(snap.get("ts")))
    except (TypeError, ValueError, OverflowError):
        age = None
    rows = []
    for c in snap.get("checks") or ():
        ok, name, text = bool(c.get("ok")), str(c.get("name") or "?"), str(c.get("detail") or "")
        level = "" if ok else SEVERITY.get(c.get("severity"), "warn")
        rows.append({"name": name, "text": "정상" if ok else text or "실패", "level": level,
                     "line": "" if name in _DISK_CHECKS and _only_this_disk(text) else level})
    return {"age": age if age is None or age >= 0 else None, "rows": _one_local_disk(rows)}


_DISK_CHECKS = ("disk", "disk_urgent")      # 85% 점검과 92% 점검 — 둘 다 home 플러그인 `checks` 가 짓는다


def _only_this_disk(text):
    """disk 계열 점검 실패가 이 머신(`self`)의 넘침뿐인가 — 그 값은 디스크 칸이 말한다(판단 106). 다른 호스트의 넘침, 못 잰 것, 모르는 꼴은
    아니다. 글은 home 플러그인 `checks.check_disk`·`check_disk_urgent` 가 짓는다."""
    return re.fullmatch(r"디스크 임계 초과: self \d+%", text) is not None


def _one_local_disk(rows):
    """85%·92% 점검이 둘 다 이 머신만 넘쳤다고 하면 같은 넘침을 두 줄로 말하지 않는다 — 더 급한 쪽(`disk_urgent`)의 글을 남기고 `disk` 줄을 뺀다.
    한쪽이 다른 호스트나 못 잰 것까지 말하면 둘의 글이 다르니 둘 다 남는다."""
    only = {r["name"] for r in rows if r["level"] and r["name"] in _DISK_CHECKS and _only_this_disk(r["text"])}
    return [r for r in rows if not (r["name"] == "disk" and only == set(_DISK_CHECKS))]


def _conn(conn, now):
    """연결 — 팀 서버와 도메인으로 열기의 `_link` 목록, 둘 다 안 쓰면 None. 한쪽을 못 읽어도 다른 쪽은 선다."""
    return [p for p in (_team(conn, now), _readable("도메인", "/settings", ("offsite",), _offsite)) if p] or None


def _link(name, href, level="", word="", *, text, tip="", ok=False, on=None, hold=(), also=(), why="", cmd="", fail=""):
    """연결 하나. `on`·`hold` 는 `Fresh` 에 넘길 켜진 경고와 지금 알 수 없는 경고, `also` 는 판에서 그 밑에 서는 같은 연결의 다른 말, `why`·`cmd` 는
    판이 고를 수 있는 글로 내는 까닭과 명령, `fail` 은 못 읽은 까닭(저널 몫)이다."""
    return {"name": name, "href": href, "level": level, "word": word, "text": text, "tip": tip or text, "ok": ok, "on": on or {}, "hold": hold, "also": also,
            "why": why, "cmd": cmd, "fail": fail}


def _readable(name, href, hold, fn):
    """`fn()`, 예외면 ○ 「못 읽음」 줄 하나 — 예외가 올라가면 연결 칸이 통째로 ○ 가 되어 다른 쪽의 경고를 덮는다. `hold` 는 그쪽의 경고 이름이다."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        why = str(e) or type(e).__name__
        return _link(name, href, "", "못 읽음", text=f"못 읽음 — {_cut(why)}", tip=f"못 읽음: {why}", hold=hold, fail=why)


def _team(conn, now):
    """판 상태(`teamver`, 합류 전에도 본다)와 맞추기 상태(`teamsync`)를 하나로 — 칸의 정도와 낱말은 더 나쁜 쪽이고, 풍선(`tip`)과 판의 줄(`also`),
    켜진 경고(`on`)와 모르는 경고(`hold`)는 두 쪽 것을 다 싣는다. 화면 머리의 팀 띠와 팀 한 줄을 칸에서 감추니 한쪽만 말하면 나머지가 사라진다."""
    out = [p for p in (_readable("팀", "/team", [f"team:{k}" for k in LINK], lambda: _version(conn)),
                       _readable("팀", "/team", ["team:down", "team:refused", "team:upgrade", "team:pull", "team:held"], lambda: _sync(conn, now))) if p]
    if len(out) > 1 and all(p["fail"] for p in out):
        del out[1:]
    if not out:
        return None
    top = _worst(out)
    rest = [p for p in out if p is not top]
    return {**top, "tip": ". ".join(p["tip"] for p in (top, *rest)), "also": rest, "on": {w: t for p in out for w, t in p["on"].items()},
            "hold": [w for p in out for w in p["hold"]], "fail": next((p["fail"] for p in out if p["fail"]), "")}


def _version(conn):
    link = {} if not teamapi.url() else teamver.state(conn)
    # 떠나면 서버를 더 안 불러 막힘이 풀린 것을 모른다(`teamver.band`)
    if tracker.setting_get(conn, "team.state") == "left" or link.get("state") not in LINK:
        return None
    # 팀 갈래 설치(이슈 #20574)는 뒤처짐을 「버전」 칸의 「팀 버전 r97」이 맡는다 — 두 칸이 같은 말을 하면 못 받을 때도 주황이 남는다
    team = updateinfo.branch()["channel"] == updateinfo.TEAM
    if team and link["state"] == "behind":
        return None
    level, word = LINK[link["state"]]
    label, why, cmd = teamver.words(link)
    # 뒤처짐·멈춤은 이 관제소를 올릴 일이라 업데이트 화면으로 잇는다 — 화면 머리 띠(`teamver.band`)와 같다. 끊김은 연결 일이라 팀 화면이지만,
    # 팀 갈래는 다시 잇는 길이 업데이트 화면에도 있어 거기로 잇는다(시안 결정 17)
    return _link("팀", "/team" if link["state"] == "token" and not team else UPDATE_PATH, level, word, text=label,
                 tip=" — ".join(x for x in (label, why, cmd) if x), why=why, cmd=cmd, on={f"team:{link['state']}": _epoch(link.get("since"))})


UPDATE_PATH = "/update"         # 업데이트 화면(이슈 #20310) — 「버전」 칸과 팀 뒤처짐·멈춤이 잇는다
_VER_MEMO = (None, None)        # (열쇠, (A) 배포 전 값) — `Board` 의 잠금 안에서만 쓴다
_VER_FAIL = [None, 0.0]        # (열쇠, 못 잰 monotonic 시각) — 실패 뒤 60초 쉼


def _ver_scene(conn, cur, chk):
    """팀 갈래의 「버전」 칸 장면 — `updateinfo.team_case` 한 곳이 고른다(화면·띠와 같다). 멈춤(426)은 「팀」 칸이 말하니 둘째 줄을 링크 없이 다시
    골라 쓰고, 끊김은 번호만 말한다. 저장값만 읽는다."""
    link = ""
    if teamapi.url() and tracker.setting_get(conn, "team.state") != "left":
        link = teamver.state(conn).get("state") or ""
    scene = updateinfo.team_case(cur, chk, link)
    if scene == "blocked":
        scene = updateinfo.team_case(cur, chk, "")
    return "same" if scene == "token" else scene


def _ver(conn):
    """「버전」 칸의 값(이슈 #20310, 설계서 #20253 판 4 판단 26) — 망에 닿지 않는다. 갈래는 `updateinfo.branch` 이고
    `{"kind": "author", "base", "short", "at", "dirty", "pending": `updateinfo.author_pending` 값 | None}` ·
    `{"kind": "public", "number", "published", "latest", "at", "error"}`(최신은 확인이 남긴 `check.json`) · `{"kind": "unknown"}`.

    (A)의 배포 전 수는 `/merge` 알약과 같은 함수로 센다. 머지 요청을 다 읽는 셈이라 열쇠(배포 자리, 표 sha, 머지됨 요청의 가장 큰
    id·가장 늦은 시각)가 그대로면 앞 값을 쓴다 — 새 머지·새 배포가 오면 열쇠가 바뀐다. 못 세면 None 이고 칸은 sha 만 말한다."""
    global _VER_MEMO
    b = updateinfo.branch()
    dst = b["deploy_dir"]
    if b["kind"] == updateinfo.AUTHOR:
        mark = deploymark.read(dst)
        if mark is None:
            return {"kind": updateinfo.UNKNOWN}
        try:
            top = tuple(conn.execute("SELECT MAX(id), MAX(updated) FROM merge_request WHERE state='merged'").fetchone())
            key = (dst, mark["sha"], top)
            if _VER_MEMO[0] == key:
                pending = _VER_MEMO[1]
            elif _VER_FAIL[0] == key and time.monotonic() - _VER_FAIL[1] < 60:
                pending = None  # 방금 못 쟀다 — 4초마다 짓는 표시줄이 실패하는 git 을 매번 두드리지 않게 60초 쉰다
            else:
                pending = updateinfo.author_pending(conn, mark)
                # 실패는 기억하지 않는다(`deploymark.deployed_split` 과 같은 규칙) — 한때의 git 실패가 다음 머지까지 굳으면 안 된다
                if pending is not None and not pending.get("err"):
                    _VER_MEMO = key, pending
                else:
                    _VER_FAIL[:] = [key, time.monotonic()]
        except Exception:  # noqa: BLE001 — 수를 못 세도 버전은 말한다
            pending = None
        base = (config.merge_repo(updateinfo.repo_key()) or {}).get("base") or "main"
        return {"kind": updateinfo.AUTHOR, "base": base, "short": mark["sha"][:8], "at": mark["at"], "dirty": mark["dirty"],
                "pending": pending}
    if b["kind"] == updateinfo.PUBLIC:
        rel = updateinfo.read_release(dst)
        if rel is None:
            return {"kind": updateinfo.UNKNOWN}
        chk = updateinfo.read_check()
        out = {"kind": updateinfo.PUBLIC, "number": rel["number"], "published": rel["published"], "latest": chk["latest"],
               "at": chk["at"], "error": chk["error"]}
        if b["channel"] == updateinfo.TEAM:
            out["scene"] = _ver_scene(conn, rel["number"], chk)
        return out
    return {"kind": updateinfo.UNKNOWN}


def _sync(conn, now):
    ts = tracker._teamsync(conn)
    if ts is None:
        return None
    st = ts.status(conn, now=now)
    on, state = _sync_on(ts, st, now), st["state"]
    level, word = "", "" if state == "ok" else st["state_label"]
    if state in ("refused", "upgrade") or "team:down" in on:
        level = "stop"
    elif state not in ("ok", "down"):                   # 떠남·사본 — 서버를 부르지 않는 것이 정상이다
        pass
    elif st["pull_stuck"]:                              # 10분 안의 끊김은 경고가 아니라 그 밑의 경고가 앞에 선다
        level, word = "stop", "멈춤"
    elif st["warn"]:
        level, word = "warn", "막힌 줄"
    return _link("팀", "/team", level, word, text=issues.team_text(st), ok=not word, on=on if level else {},
                 # 한 번도 못 맞췄으면 끊김을 처음 본 때로 잰다 — 다시 부르기 전의 「맞음」은 이어진 것이 아니다
                 hold=() if st["last_pull"] or st["last_push"] else ("team:down",))


def _sync_on(ts, st, now):
    """맞추기의 켜진 경고 → 켜진 때. 끊김과 받기 멈춤은 마지막 맞춤에서 `WARN_DOWN_SEC` 가 지난 때다 — 다시 부르기 직전마다 상태가 잠깐
    「맞음」으로 돌아와, 처음 본 때로 재면 긴 끊김이 늘 새 경고가 된다. 그때가 아직 안 왔으면 끊김은 경고가 아니다(`warn` 은 받기 멈춤이나 막힌 줄 것이다)."""
    def after(stamp):
        t = _epoch(stamp)
        return None if t is None else t + ts.WARN_DOWN_SEC
    on = {}
    if st["state"] == "down":
        t = after(max(st["last_pull"], st["last_push"]))
        if t is None or t <= now.timestamp():
            on["team:down"] = t
    elif st["state"] != "ok":
        on[f"team:{st['state']}"] = None
    if st["pull_stuck"]:
        on["team:pull"] = after(st["last_pull"])
    if st["held"] or any(p["state"] == "held" for p in st["pending"]):
        on["team:held"] = None
    return on


def _offsite():
    st, on, _owner, _url = settings_page.relay_state()
    if not on:
        return None
    state = st.get("state") or "off"
    full = settings_page.RELAY_STATE_WORDS.get(state, state)
    text, tip = full.partition(" — ")[0], " ".join(x for x in (full, st.get("reason")) if x)
    if state == "up":
        return _link("도메인", "/settings", text="연결됨", tip=tip, ok=True)
    # 켜진 때는 처음 본 때다 — 중계 스레드의 `since` 는 마지막 상태 바뀜이라 다시 이을 때마다 새로 찍힌다. 잇는 중은 이어진 것이 아니라
    # 끊김의 기억을 지우지 않는다.
    if state in ("off", "connecting"):
        return _link("도메인", "/settings", "", "잇는 중" if state == "connecting" else "꺼짐", text=text, tip=tip, hold=("offsite",))
    return _link("도메인", "/settings", "stop", "끊김", text=text, tip=tip, on={"offsite": None})


_RANK = {"stop": 0, "warn": 1, "": 2}


def _worst(parts):
    return min(parts, key=lambda p: (_RANK[p["level"]], p["ok"]), default=None)


def box(sampler, now):
    """타워 — 수집기(`boxstat.Sampler`)의 한 회차에서 줄 다섯 칸과 판 네 상자의 값."""
    try:
        v = sampler.view()
        fail = _box_fail(v, now)
    except Exception as e:  # noqa: BLE001
        v, fail = {}, Fail(str(e) or type(e).__name__)
    if fail:
        return dict.fromkeys(("cpu", "load", "temp", "mem", "disk", "net", "procs"), fail)
    cores = v["cores"]

    def read(key):
        if v[key] is None:
            raise LookupError("이번 표본에서 못 읽었다")
        return v[key]
    return _each({"cpu": lambda: _cpu(v), "mem": lambda: _mem(read("mem")),
                  "load": lambda: {"all": read("load"), "cores": cores, "level": judge("load", round(v["load"][0], 1) / cores if cores else None)},
                  "temp": lambda: v["temp"] and _temp(v["temp"]),
                  "disk": lambda: _disks(read("disk")),
                  "net": lambda: v["net"], "procs": lambda: v["procs"]})


def _box_fail(v, now):
    if v["at"] is None:
        return Fail("수집기가 첫 값을 재고 있다", "재는 중")
    if abs(now.timestamp() - v["at"]) > boxstat.GAP_S:
        return Fail(f"수집기 응답 없음, 마지막 값 {_clock(v['at'], now)}")
    return None


def _cpu(v):
    if v["cpu"] is None:
        # 사용률은 앞 표본과의 차라 첫 표본에는 없다
        return Fail("사용률은 두 번 재야 나온다", "재는 중") if len(v["cpu_hist"]) <= 1 else Fail("이번 표본에서 사용률을 못 읽었다")
    pct = round(v["cpu"])
    return {"pct": pct, "level": judge("cpu", pct), "hist": v["cpu_hist"], "core_pct": v["core_pct"], "cores": v["cores"]}


def _temp(t):
    now, high = round(t["now"]), t["high"] and round(t["high"])
    return {"now": now, "high": high, "level": judge("temp", now - high if high else None)}


def _mem(m):
    pct = round(m["used"] * 100 / m["total"])
    swap = m.get("swap_total") or 0
    return {**m, "pct": pct, "level": judge("mem", pct), "swap_total": swap, "swap_used": m.get("swap_used") or 0,
            "swap_pct": round(m.get("swap_used", 0) * 100 / swap) if swap else None}


def _disks(rows):
    """디스크마다 `{path, pct, used, size, avail, level}`(마운트 지점 순)과 줄 칸이 말할 가장 찬 디스크(`top`) — 칸의 정도는 그 디스크의 것이다."""
    rows = [{**r, "level": judge("disk", r["pct"])} for r in rows]
    top = max(rows, key=lambda r: (r["pct"], r["path"] == "/"))
    return {"rows": rows, "top": top, "level": top["level"]}


def far_boxes(now, parted=False):
    """일을 받는 다른 PC 마다의 값, 등록 차례. 이어진 PC 도 설 시험 PC 도 없으면 None 이다.

    하나는 `{"name", "why"}`(모름)이거나 `{"name", "load", "cores", "mem", "disk", "level"}` 다 — 셋은 저마다 `(값, 정도)`, 그 값만 못 읽었으면 None.
    여기에 `strip`(폰의 띠에 서나)이 붙고, 시험만 받는 PC(이슈 #20848)는 `run` 도 붙는다. `parted` 면 빼 둔 시험 PC 도
    `{"name", "why", "out", "run"}` 으로 함께 준다. 표본 파일을 못 읽으면 이어진 적이 있는 PC 를 모두 모름으로 준다."""
    try:
        linked = [pc for pc in mirror.pcs() if pc != mirror.LOOP]
    except mirror.Unreadable:
        linked = None                       # 다른 PC 가 있을 수 있다
    rows = (pcs.read_state() or {}).get("pcs")
    if not isinstance(rows, list):
        if linked is None:
            raise LookupError("이어진 PC 의 목록과 표본을 못 읽었다")
        return [{"name": pc, "why": "PC 표본을 못 읽었다", "strip": True} for pc in linked] or None
    out = []
    for p in rows:
        if p.get("ssh") == "local":
            continue
        if _run_pc(p):
            strip, why = _standing(p)
            if strip:
                out.append({**_far_box(p, now), "strip": True, "run": True})
            elif why and parted:
                out.append({"name": p["name"], "why": why, "out": True, "run": True})
        elif p.get("jobs") == "session" and (linked is None or p.get("name") in linked):     # 저장만 하고 이어진 적 없는 PC 에는 세션이 안 뜬다(이슈 #20730)
            out.append({**_far_box(p, now), "strip": _standing(p)[0]})
    return None if linked == [] and not out else out


def _far_box(p, now):
    name, s = p["name"], p.get("sample")
    if not p.get("reach") or not s:
        return {"name": name, "why": next((r["text"] for r in p.get("reasons") or ()), "아직 안 쟀다")}
    if abs(now.timestamp() - p["at"]) > PC_OLD_S:
        return {"name": name, "why": f"{_clock(p['at'], now)} 뒤로 새 값이 없다"}
    cores, load = s.get("nproc"), s.get("load") and round(s["load"][0], 1)

    def pct(key, size, free):
        n = None if not size or free is None else round((size - free) * 100 / size)
        return None if n is None else (n, judge(key, n))
    out = {"load": None if load is None else (load, judge("load", load / cores if cores else None)),
           "mem": pct("mem", s.get("mem_total"), s.get("mem_avail")), "disk": pct("disk", s.get("home_size"), s.get("home_free"))}
    return {"name": name, "cores": cores, **out, "level": min((v[1] for v in out.values() if v), key=_RANK.get, default="")}


_OFF_ORDER = {"stop": 0, "warn": 1, "off": 2}


def phone_load(sampler, now):
    """폰 ＋ 단추의 부하(`/menu-counts` 의 `load`, 이슈 #20679) — 판정은 `box()` 의 답 그대로이고 여기서 다시 재지 않는다.

    `{"box", "cores", "l": [1·5·15분], "lv", "o": [[열쇠, 이름, 값, 정도]]}`. 부하를 못 얻으면 `cores`·`l`·`lv` 대신 `"fail": [낱말, 까닭]`
    이고, `o`(부하 말고 탈 난 값, `stop`·`warn`·`off` 차례)는 상자 전체가 못 읽힌 때만 빈다. 「재는 중」인 값과 센서가 없는 온도는 싣지 않는다.
    다른 PC 가 있으면 `pcs` 에 하나씩 `{"n", "l", "c", "lv", "o": [[이름, 값, 정도]]}`, 모르면 `{"n", "why"}`. 참일 때만 `s`(띠에 선다),
    `run`(시험만 받는 PC), `out`(빼 둔 PC, 까닭은 `why`)이 1 로 붙는다(이슈 #20848)."""
    got = box(sampler, now)
    name = box_name()
    load = got["load"]
    whole = isinstance(load, Fail) and all(v is load for v in got.values())     # 상자 전체가 못 읽히면 `box` 가 한 `Fail` 을 나눠 넣는다
    out = {"box": name}
    if isinstance(load, Fail):
        out["fail"] = [load.word, load.why]
    elif not load["cores"]:
        out["fail"] = ["못 읽음", "코어 수를 못 읽었다"]
    else:
        out.update(cores=load["cores"], l=[round(x, 1) for x in load["all"]], lv=load["level"])
    rows = []
    for key, label, read in (("temp", "온도", lambda v: f"{v['now']}°"), ("disk", "디스크", lambda v: f"{v['top']['pct']}%"),
                             ("mem", "메모리", lambda v: f"{v['pct']}%"), ("cpu", "CPU", lambda v: f"{v['pct']}%")):
        v = got[key]
        if whole or v is None:
            continue
        if isinstance(v, Fail):
            if v.word == "못 읽음":
                rows.append([key, label, v.word, "off"])
        elif v["level"]:
            rows.append([key, f"{label} {v['top']['path']}" if key == "disk" else label, read(v), v["level"]])
    out["o"] = sorted(rows, key=lambda r: _OFF_ORDER[r[3]])       # 정렬이 안정이라 같은 정도는 위 열쇠 차례다
    try:
        far = far_boxes(now, parted=True)
    except Exception as e:  # noqa: BLE001 — 다른 PC 를 못 읽어도 관제소 PC 의 부하는 산다
        far = [{"name": FAR_CELL[2], "why": str(e) or type(e).__name__}]
    if far is not None:
        out["pcs"] = [_phone_pc(p) for p in far]
    return out


def _phone_pc(p):
    """`far_boxes` 의 하나를 폰의 답 꼴로."""
    if "why" in p:
        got = {"n": p["name"], "why": p["why"]}
    else:
        got = {"n": p["name"], "l": p["load"] and p["load"][0], "c": p["cores"], "lv": p["load"][1] if p["load"] else "",
               "o": [[word, f"{v[0]}%" if v else "못 읽음", v[1] if v else ""] for word, v in (("메모리", p["mem"]), ("디스크", p["disk"]))]}
    got.update((key, 1) for key, field in (("s", "strip"), ("run", "run"), ("out", "out")) if p.get(field))
    return got


def glance_load(sampler, now):
    """한눈 알림의 PC 줄(이슈 #20886) — 관제소 PC 가 맨 앞이고 그 뒤는 폰의 띠에 서는 다른 PC(`phone_load` 의 `s`)다. 정도는 `box()`·`far_boxes()` 의
    답 그대로이고 여기서 다시 재지 않는다. `phone_load` 를 안 쓰는 까닭: 그 답은 탈이 난 값만 싣는데 알림은 여유일 때도 메모리를 말한다.

    하나는 `{"name", "x"(1분 부하 ÷ 코어), "lv", "mem", "disk"}`(둘은 `(%, 정도)`, 못 읽었으면 None)이거나, 부하를 못 읽었으면
    `{"name", "last"}` 다 — `last` 는 값을 마지막으로 읽은 epoch 초, 모르면 None. 콘솔이 막 떠 아직 안 잰 PC 는 `{"name", "wait": True}` 다."""
    got = box(sampler, now)
    load, mem, disk = (None if isinstance(got[k], Fail) else got[k] for k in ("load", "mem", "disk"))
    if load and load["cores"]:
        out = [{"name": box_name(), "x": round(load["all"][0], 1) / load["cores"], "lv": load["level"],
                "mem": mem and (mem["pct"], mem["level"]), "disk": disk and (disk["top"]["pct"], disk["level"])}]
    elif isinstance(got["load"], Fail) and got["load"].word == "재는 중":
        out = [{"name": box_name(), "wait": True}]
    else:
        out = [{"name": box_name(), "last": _stopped_at(sampler, now)}]
    try:
        far = [p for p in far_boxes(now) or () if p["strip"]]
    except Exception:  # noqa: BLE001 — 다른 PC 를 못 읽어도 관제소 PC 의 줄은 산다(`phone_load` 도 그때는 띠에 세우지 않는다)
        far = []
    rows = (pcs.read_state() or {}).get("pcs") if far else None
    rows = {p.get("name"): p for p in rows} if isinstance(rows, list) else {}
    for p in far:
        if "why" in p:
            row = rows.get(p["name"]) or {}
            out.append({"name": p["name"], "wait": True} if _unseen(p["name"], row, now) else {"name": p["name"], "last": row.get("last_ok_at")})
        elif p["load"] is None or not p["cores"]:          # 닿았는데 부하만 없다 — 언제부터인지는 모른다
            out.append({"name": p["name"], "last": None})
        else:
            out.append({"name": p["name"], "x": p["load"][0] / p["cores"], "lv": p["load"][1], "mem": p["mem"], "disk": p["disk"]})
    return out


def _unseen(name, row, now):
    """표본 파일의 한 줄 `row`(없으면 빈 사전)가 못 읽은 것이 아니라 아직 안 잰 것인가 — 콘솔이 다시 떠 앞 콘솔이 남긴 묵은
    줄뿐이다. 새로 등록해 안 잰 PC 는 띠에 안 서 여기 안 온다(`_standing`)."""
    return abs(now.timestamp() - (row.get("at") or 0)) > PC_OLD_S and name not in pcs.SAMPLER.view()


def _stopped_at(sampler, now):
    """수집기가 멈췄으면 마지막 값의 때. 돌고 있는데 부하만 못 읽었으면 None."""
    try:
        at = sampler.view()["at"]
    except Exception:  # noqa: BLE001
        return None
    return at if at is not None and abs(now.timestamp() - at) > boxstat.GAP_S else None


# ── 부품 ──────────────────────────────────────────────────────────────────────────────────────────

_TONE = {"warn": "sb-wr", "stop": "sb-dg"}


def _clock(at, now):
    """epoch 초나 우리 시각 글 → 「HH:MM」(오늘이 아니면 요일까지)."""
    return codestage.when(_iso(dt.datetime.fromtimestamp(at)) if isinstance(at, (int, float)) else at, now)


def _mk(kind):
    """표지 — `warn` ◆ · `stop` ■ · `sb-ok` ● · `sb-run` ◉ · `sb-off` ○."""
    return f'<i class="sb-mk {_TONE.get(kind, kind)}"></i>'


def _n(text, level="", cls="sb-n"):
    return f'<b class="{cls}{" " + _TONE[level] if level else ""}">{ui.esc(text)}</b>'


def _val(text, level):
    """수 하나 — 문턱이 울렸으면 표지와 색."""
    return (_mk(level) if level else "") + _n(text, level)


def _sub(text, cls="sb-sub"):
    return f'<span class="{cls}">{ui.esc(text)}</span>'


def _meter(pct, level="", size="sb-xs"):
    return f'<i class="sb-gm {_TONE.get(level, "sb-k")} {size}" style="--v:{min(100, max(0, int(pct)))}%"><i></i></i>'


def _size(b):
    """바이트 → `49.3G`·`244G`·`0B`(1024 단위, 세 자리 안쪽)."""
    b = float(b)
    for unit in "BKMGT":
        if b < 1024 or unit == "T":
            break
        b /= 1024
    return f"{b:.0f}{unit}" if unit == "B" or b >= 99.95 else f"{b:.1f}{unit}"


def _cut(text, n=CUT):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n].rstrip() + "…"


def dots(cls, hist, *, rows, width, vmax=100.0, tone=lambda v: "", fill=False):
    """점 그래프 — 표본 하나가 세로 한 열, 오른쪽 끝이 지금이고 바닥에서 쌓는다. 값이 없거나 0 인 열은 빈다.

    색마다 `<path>` 하나이고 점은 길이 0 인 선(`h0`)의 둥근 끝이다 — 색은 CSS 의 `stroke` 가 준다. 줄의 작은 그림은
    자리가 좁으면 왼쪽(옛 값)이 잘린다(`xMaxYMid slice`). `fill` 이면 폭 전체가 늘 `width` 다 — 열 사이만 자리에 맞춰 늘고 줄며 점은 그대로
    둥글다(`non-scaling-stroke`). 이때 CSS 높이는 `rows * 4` px 이어야 한다."""
    height, paths = rows * 4, {}
    for i, v in enumerate(reversed(hist[-(width // 3):])):
        if not v or v <= 0:
            continue
        n = min(rows, math.ceil(v * rows / vmax))
        paths.setdefault(_TONE.get(tone(v), "sb-k"), []).append(f"M{width - 1.5 - 3 * i:g} {height - 2}h0" + "m0-4h0" * (n - 1))
    keep = ' vector-effect="non-scaling-stroke"' if fill else ""
    body = "".join(f'<path class="{c}" d="{"".join(d)}" fill="none" stroke-width="2" stroke-linecap="round"{keep}/>' for c, d in paths.items())
    return (f'<svg class="sb-br {cls}" viewBox="0 0 {width} {height}" preserveAspectRatio="{"none" if fill else "xMaxYMid slice"}" aria-hidden="true">'
            f'<line class="sb-base" x1="0" x2="{width}" y1="{height - .25}" y2="{height - .25}"/>{body}</svg>')


def _cpu_tone(v):
    return judge("cpu", round(v))


# ── 줄의 칸 ───────────────────────────────────────────────────────────────────────────────────────

# 칸 이름 → (갈 곳, 아이콘, 이름표). 순서가 줄의 순서다.
CELLS = {
    # 보는 저장소(이슈 #20179 판 4, 판단 61·78) — 이름표는 그 범위의 이름이 갈음한다(`_c_scope`). 누르면 고르개 판(`data-scope-open`, `web/scope.js`)이고
    # 갈 곳 `/repos` 는 스크립트가 없을 때의 길이다
    "scope": ("/repos", ui.icon("source"), "보는 저장소"),
    "dec": ("/decisions", ui.icon("call_split"), "결정"),
    "turn": ("/issues", ui.icon("flag"), "내 차례"),
    "perm": ("/decisions", ui.icon("lock_open"), "권한"),
    "sink": ("/notifications", ui.icon("notifications"), "알림"),
    "sec": (secretary_board.PATH, ui.icon("room_service"), secretary_ledger.NAME),    # 「내 몫」 끝 칸(이슈 #20111 판 3, 시안 결정 57)
    "merge": ("/merge", ui.icon("account_tree"), "머지"),
    "sess": ("/sessions", ui.icon("smart_toy"), "세션"),
    "batch": ("/batch", ui.icon("play_circle"), "배치"),
    "acct": ("/infra/claude", ui.icon("person"), "계정"),
    # 현황 칸은 점검 상태를 보이니 점검 탭으로, 타워 다섯 칸은 성능 탭(`/infra`)의 그 판으로 간다(이슈 #20163, 사용자 답 20163.4)
    "infra": ("/infra/check", ui.icon("monitoring"), "현황"),
    "conn": ("/team", ui.icon("sync"), "연결"),
    "ver": (UPDATE_PATH, ui.icon("deployed_code"), "버전"),        # 이 관제소의 버전(이슈 #20310, 판단 26) — 늘 선다
    "cpu": ("/infra#cpu", "", "CPU"),
    "load": ("/infra#cpu", "", "부하"),
    "temp": ("/infra#cpu", "", "온도"),
    "mem": ("/infra#mem", "", "메모리"),
    "disk": ("/infra#disk", "", "디스크"),
}
FAR_CELL = ("/infra/pc", "", "다른 PC")      # 답의 `line["pcs"]` — 다른 PC 마다 한 칸을 묶은 조각(이슈 #20676). 뼈대(`desk.BAR`)에는 없고 있을 때만 온다


# 답의 `line["call"]` — 지금 통화(이슈 #20871). `pcs` 처럼 뼈대에는 칸이 없고 통화가 있을 때만 온다. 갈 곳은 칸마다 그 대화로 갈아 끼운다
CALL_CELL = ("/issues", ui.icon("call"), "통화")


def _spec(key):
    return FAR_CELL if key == "pcs" else CALL_CELL if key == "call" else CELLS[key]


def _cell(key, tip, body, *, level="", cls="", calm=False, fresh=False, href="", attrs="", icon=None, label=None):
    path, icon0, label0 = _spec(key)
    icon, label = icon0 if icon is None else icon, ui.esc(label0 if label is None else label)
    names = ["sb-c", *cls.split()]
    names += [c for c, on in (("sb-stop", level == "stop"), ("sb-calm", calm), ("sb-fresh", fresh)) if on]
    return (f'<a class="{" ".join(names)}"{attrs} href="{ui.esc(ui.addr(href or path))}"{ui.tip(tip)} aria-label="{ui.esc(tip)}">'
            f'{icon}<span class="sb-lb">{label}</span>{body}</a>')


def _fail_cell(key, f):
    label = _spec(key)[2]
    return _cell(key, f"{label} — {f.word}: {f.why}", _mk("sb-off") + _n(f.word))


class Fresh:
    """칸에 막 켜진 경고가 있나 — 켜진 경고 가운데 하나라도 켜진 지 `FRESH_S` 안이면 참. `on` 은 {경고 이름: 켜진 때(epoch 초) | None}
    이고 None 이면 처음 본 때로 잰다. 그 칸을 처음 봤을 때 이미 켜져 있던 것은 오래된 것이다 — 배포할 때마다 묵은 경고가 새 경고로 보이지
    않게. `hold` 는 지금 켜졌는지 알 수 없는 경고다: 앞의 기억을 그대로 두고, 처음 본 칸이면 켜져 있던 것으로 친다."""

    def __init__(self, clock=time.time):
        self._clock, self._at = clock, {}       # 칸 → {경고: 켜진 때}. 꺼진 경고는 빠진다

    def __call__(self, cell, on, hold=()):
        now, was = self._clock(), self._at.get(cell)
        first = float("-inf") if was is None else now
        at = {w: (was or {}).get(w, first) if t is None else t for w, t in on.items()}
        kept = {w: (was or {}).get(w, first) for w in hold if was is None or w in was}
        self._at[cell] = {**kept, **at}
        return any(0 <= now - t < FRESH_S for t in at.values())


def _hand(key, n, tip):
    """내 몫 칸 — 1 이상이면 채운 칸, 0 이어도 자리를 지킨다."""
    return _cell(key, tip, f'<b class="sb-big">{int(n)}</b>', cls="sb-hand sb-keep" + ("" if n else " sb-zero"))


def _named(r):
    return ("" if r["iid"] is None else f"#{int(r['iid'])} ") + _cut(r["title"])


def _rest(v):
    """목록에 못 든 수."""
    return v.n - len(v.rows)


def _since(r, now):
    """「24분째」(때를 모르면 빈 글) — 질문 카드는 물은 때가 없어 그 이름이다."""
    if r["since"] is None:
        return "질문 카드"
    at = _epoch(r["since"])
    return "" if at is None else sessionlist.run_text(max(0, now.timestamp() - at) // 60, True)


def _call_now():
    """지금 통화 — `GET /call/now` 와 같은 값이다(`calldoor.now`). 통화가 없거나 통화를 안 깐 관제소면 None."""
    import calldoor
    code, got = calldoor.now()
    return got if code == 200 and got else None


def _c_call(v, now, fresh):
    """통화 칸(이슈 #20871, 판단 20) — 어느 기기의 통화든 줄 끝에 선다. 이 창이 쥔 통화는 `web/callbar.js` 가 이 칸을 감추고 제 것을 그린다
    (5초 묻기를 기다리지 않고 `wdCall` 을 바로 따른다)."""
    if v.get("idea"):           # 이슈 없는 통화다(이슈 #20896). `iid` 는 0 이라 번호로 읽지 않는다. `left` 는 끝낸 뒤 이어 할 수 있는 10초다
        what = f"{v['device']}에서 " + ("통화를 끝냈다" if v.get("left") is not None else "아이디어 통화 중")
        return _cell("call", f"{what} — 누르면 그 통화", _n(what), href="/thoughts/call")
    iid = int(v["iid"])
    what = f"{v['device']}에서 " + ("조수와 통화 중" if v.get("sec") else f"통화 중 · #{iid}")
    return _cell("call", f"{what} — 누르면 그 대화", _n(what), href=f"/issues/{iid}/talk")


def _c_dec(v, now, fresh):
    what = " · ".join(f"{_named(r)}: 「{_cut(r['ask'])}」 {_since(r, now)}".strip() for r in v.rows)
    what += f" 외 {_rest(v)}건" if _rest(v) else ""
    return _hand("dec", v.n, f"결정 대기 {v.n}건 — {what if v.n else '답할 결정이 없다'}. 누르면 결정 화면")


def _c_turn(v, now, fresh):
    what = " · ".join(_named(r) for r in v.rows)
    what += f" 외 {_rest(v)}건" if _rest(v) else ""
    return _hand("turn", v.n, f"내 차례 {v.n}건 — {what if v.n else '내 차례인 이슈가 없다'}. 누르면 이슈 화면의 내 차례")


def _c_perm(v, now, fresh):
    if not v["n"]:
        tip = "권한 요청 0건 — 기다리는 세션이 없다. 누르면 결정 화면"
    else:
        tip = (f"권한 요청 {v['n']}건 — " + " · ".join(f"{_cut(r['line'])} {r['age']}".strip() for r in v["rows"]) + ". 누르면 결정 화면")
    return _hand("perm", v["n"], tip)


def _c_sink(v, now, fresh):
    label, why = ui.sink_words(v)
    return _cell("sink", f"{label} — {why}. 누르면 알림 설정", _val("못 보냄", "stop"), level="stop", fresh=fresh("sink", {v["why"]: None}))


def _c_sec(v, now, fresh):
    """조수 칸(시안 결정 7·8·57) — 쉬면 이름만, 조수가 작업 중이면 대화 머리와 같은 초록 점과 「작업 중」, 볼 것이 있으면 채운 칸과
    수(둘이면 볼 것이 이긴다). 안 끝난 임시 조수가 있으면 위로 펴지는 화살표가 붙는다. 폭이 모자라면 낱말(`sb-sw`)이 먼저 빠진다.
    링크는 `/secretary` 이고 `data-sec` 를 단다 — 누름은 결정 10 의 규칙 하나가 받는다. 조수 창을 여닫는 칸이라 `role="button"` 이다
    (눌린 꼴 `aria-pressed` 는 단추 역할에만 있다 — 이슈 #20243 판 2 전체 리뷰 Minor 9, Space 는 web/secretary.js 가 누름으로 받는다)."""
    name, see, temps = secretary_ledger.NAME, int(v["see"]), v["temps"]
    say = f"볼 것 {see}" if see else secretary_board.BUSY if v["busy"] else ""
    tip = f"{name} — {say}" if say else name
    tip += f" · {secretary_board.PICK_TITLE}" if temps else ""
    arrow = ui.icon("expand_less") if temps else ""
    if see:
        return _cell("sec", tip, f'<b class="sb-big">{see}</b>{arrow}', cls="sb-hand sb-keep", attrs=' data-sec role="button"')
    body = (f'<i class="mk ok" aria-hidden="true"></i><span class="sb-sub sb-sw">{secretary_board.BUSY}</span>' if v["busy"] else "")
    return _cell("sec", tip, body + arrow, attrs=' data-sec role="button"')


def _c_scope(v, now, fresh):
    """보는 저장소 칸(판단 61·78) — 범위 이름, 저장소를 고른 동안은 「· 다른 n」(못 셈이면 「?」)과 다른 범위의 문제·줄 정지(빨간 글)."""
    tail = "" if v["other"] is None else _sub("·") + _n(f"다른 {v['other']}")
    tail += "".join(_sub("·") + _n(t, "stop") for t in v["red"])
    say = " · ".join([v["name"], *([] if v["other"] is None else [f"다른 저장소 {v['other']}"]), *v["red"]])
    return _cell("scope", f"보는 저장소 {say} — 결정·내 차례·권한·머지 칸이 따라간다. 누르면 보는 저장소를 고른다", tail, label=v["name"],
                 attrs=" data-scope-open")


def _lane_text(x):
    parts = []
    if x["halt"]:
        parts.append(f"멈춤 — {_cut(x['halt']['text'], 160)}")
    if x["run"]:
        parts.append(f"도는 중 — 단계 {x['run'][0]}/{x['run'][1]}" + (f"({x['run'][2]})" if x["run"][2] else ""))
    if x.get("lost"):
        parts.append(f"모름 — {x['lost']}")
    if x["wait"]:
        parts.append(f"대기 {x['wait']}")
    return f"{x['repo']} " + (", ".join(parts) or "쉼")


def _c_merge(v, now, fresh):
    """머지 칸 — 선 줄이 있으면 빨강·`report_problem`·글 셋(판단 79): 「전체」면 「· <줄> 줄 정지」(둘 이상은 「· n줄 정지」), 저장소를 고른
    동안은 「정지」(첫 칸이 범위를 말한다). `v` 는 보는 범위의 줄(`Lanes`)이다."""
    tip = "머지 큐 — " + (" · ".join(_lane_text(x) for x in v) or "보는 저장소의 줄이 없다") + ". 누르면 머지 큐"
    halted, run, wait = [x for x in v if x["halt"]], [x["run"] for x in v if x["run"]], sum(x["wait"] for x in v)
    # 범위 밖에 선 줄은 그 기억만 남긴다 — 시각을 못 읽은 정지가 범위가 다른 기기의 물음마다 「막 켜짐」으로 되살아나지 않게
    new = fresh("merge", {x["repo"]: _epoch(x["halt"]["at"]) for x in v if x["halt"]}, getattr(v, "held", ()))
    if halted:
        word = "정지" if getattr(v, "scope", None) is not None else (
            f"{halted[0]['repo']} 줄 정지" if len(halted) == 1 else f"{len(halted)}줄 정지")
        # ■ 는 아이콘이 빠지는 좁은 폭(관제소 묶음이라 `t3` 부터)에서만 선다(statusbar.css) — 그때도 멈춤 표지가 남게
        body = ("" if word == "정지" else _sub("·")) + _mk("stop") + _n(word, "stop")
        return _cell("merge", tip, body, level="stop", fresh=new, icon=ui.icon("report_problem"))
    if run:
        return _cell("merge", tip, _mk("sb-run") + _n(f"{run[0][0]}/{run[0][1]}" if len(run) == 1 else f"{len(run)}곳"))
    if any(x.get("lost") for x in v):
        return _cell("merge", tip, _mk("sb-off") + _n("모름"))
    if wait:
        return _cell("merge", tip, _n(f"대기 {wait}"))
    return _cell("merge", tip, _mk("sb-off") + _n("쉼"), calm=True)


def _ago(sec, now):
    return ui.ago(_iso(now - dt.timedelta(seconds=sec)), now=now)


def _sess_word(v, now):
    """낡음을 말하는 낱말 — 나이가 문턱 안인데 다시 모으기가 실패했으면 그 말."""
    return _ago(v["age"], now) if judge("sess", v["age"]) else "갱신 실패"


def _c_sess(v, now, fresh):
    if why := v.get("held"):        # 발사를 멈춰 둔 동안은 그 말이 먼저다 — 누르면 설정의 「구성」 줄
        import confline
        new = fresh("sess", {"hold": None})
        count = "산 세션 수 모름" if v["n"] is None else f"산 세션 {v['n']}개"
        return _cell("sess", f"{confline.HELD} — {why}. {count}. 누르면 설정의 「구성」 줄", ("" if v["n"] is None else _n(v["n"])) + _val(confline.HELD, "stop"),
                     level="stop", href="/settings#pc-conf", fresh=new)
    since = None
    if v["level"] and v["age"] is not None:         # 낡음은 문턱을 넘긴 때, 실패는 마지막으로 모은 때부터로 친다
        since = now.timestamp() - v["age"] + (warn_at("sess") if judge("sess", v["age"]) else 0)
    new = fresh("sess", {"old": since} if v["level"] else {})
    count = "산 세션 수 모름" if v["n"] is None else f"산 세션 {v['n']}개"
    if v["level"]:
        # 나이만으로는 다시 모으는 중인지 모른다 — 목록을 묻는 화면이 없으면 아무도 걸지 않는다
        why = f"다시 모으기 실패: {v['err']}" if v["err"] else "새로고침 중" if v["busy"] else "아직 다시 모으지 않았다"
        old = "아직 모은 목록이 없다" if v["age"] is None else f"세션 목록이 {_ago(v['age'], now)} 값이라 지금 수가 아닐 수 있고 이슈 행의 세션 상태도 그때 값이다"
        return _cell("sess", f"{count} — {old}({why}). 누르면 세션 목록", _val(_sess_word(v, now), "warn"), cls="sb-staled", fresh=new)
    if v["age"] is None:
        return _fail_cell("sess", Fail("세션 목록을 아직 한 번도 못 모았다", "모으는 중"))
    if v["n"] is None:
        return _fail_cell("sess", Fail("세션 등록부를 못 읽은 목록이다", "모름"))
    return _cell("sess", f"{count}. 누르면 세션 목록", _n(v["n"]), calm=True)


def _c_batch(v, now, fresh):
    last = v["last"]
    new = fresh("batch", {"fail": _epoch(last["at"])} if v["level"] else {})
    tip = f"배치 — 지난 24시간 {v['runs']}번 돌아 {v['bad']}번 실패"
    if last:
        tip += f", 마지막 실패 {_clock(last['at'], now)}({ui.ago(last['at'], now=now)}, {last['key']})"
    tip += f". {warn_at('batch') // 3600}시간 안에 실패가 있으면 주의. 누르면 배치"
    if v["level"]:
        return _cell("batch", tip, _val("실패", v["level"]), fresh=new)
    return _cell("batch", tip, _mk("sb-ok"), calm=True)


def _pct_text(p):
    return "모름" if p is None else f"{p}%"


def _old_at(r, now):
    """값 시각 글 — 받은 지 `ACCT_OLD_S` 를 넘겼을 때만, 아니면 빈 글."""
    return _clock(r["at"], now) if r["at"] is not None and now.timestamp() - r["at"] > ACCT_OLD_S else ""


def _c_acct(v, now, fresh):
    one = lambda r: (f"{r['name']}{'(지금 로그인)' if r['me'] else ''} 5시간 {_pct_text(r['p5'])} · 7일 {_pct_text(r['p7'])}"     # noqa: E731
                     + (f" · {_old_at(r, now)} 값" if _old_at(r, now) else ""))
    warn, stop = (rule[1] for rule in LIMITS["acct"])
    far = [f"{p['pc']} {pcmark.UNKNOWN if p['why'] else p['name']}" for p in getattr(v, "pcs", ())]
    tip = "Claude 계정 — " + ", ".join([one(r) for r in v] + far) + f". {warn}% 이상 주의, {stop}% 이상 위험. 누르면 Claude 계정"
    me = next((r for r in v if r["me"]), None)
    if me is None:
        return _cell("acct", tip, _mk("sb-off") + _n("모름"))
    used = [p for p in (me["p5"], me["p7"]) if p is not None]
    level, old = judge("acct", max(used, default=None)), _old_at(me, now)
    body = (_sub(me["short"], "sb-ax") + "".join(_meter(p, judge("acct", p)) for p in used) + (_val(f"{max(used)}%", level) if level else "")
            + (_sub(old) if old else ""))
    return _cell("acct", tip, body, level=level, calm=not level)


def _infra_old(v, now):
    """지금을 말하지 못하는 점검이면 그 낱말 — 낡은 값으로 정상·실패를 말하지 않는다(옛 「지금」 경고 줄과 같은 규칙 — 그 줄은 이슈 #20229 로 걷었다)."""
    if not v["rows"]:
        return "모름"
    if v["age"] is None:
        return "시각 모름"
    return _ago(v["age"], now) if v["age"] > config.SNAPSHOT_STALE_SEC else ""


def _c_infra(v, now, fresh):
    old = _infra_old(v, now)
    if old:
        return _cell("infra", f"현황 점검 — 지금 값이 아니다({old}). 누르면 현황", _mk("sb-off") + _n(old))
    bad = sorted((r for r in v["rows"] if r["line"]), key=lambda r: _RANK[r["line"]])
    tip = "현황 점검 — " + " · ".join(f"{r['name']} {_cut(r['text'])}" for r in v["rows"]) + ". 누르면 현황"
    level = bad[0]["line"] if bad else ""
    new = fresh("infra", {r["name"]: None for r in bad})
    if not bad:
        return _cell("infra", tip, _mk("sb-ok"), calm=True)
    return _cell("infra", tip, _val(_cut(bad[0]["name"], 16) + (f" 외 {len(bad) - 1}" if len(bad) > 1 else ""), level), level=level, fresh=new)


def _c_conn(v, now, fresh):
    top = _worst(v)
    tip = " ".join(f"{'팀 서버' if p['name'] == '팀' else '도메인으로 열기'} — {p['tip']}." for p in v)
    new = fresh("conn", {w: t for p in v for w, t in p["on"].items()}, [w for p in v for w in p["hold"]])
    if top["level"]:
        body = _val(top["word"], top["level"])
    else:
        body = _mk("sb-ok") if top["ok"] else _mk("sb-off") + _n(top["word"])
    return _cell("conn", tip, body, level=top["level"], cls="sb-conn", calm=not top["level"] and not any(p["fail"] for p in v), fresh=new,
                 href=top["href"])


def _ver_when(at):
    """표·확인의 ISO 시각 → `12-11 13:26`(로컬, 판단 29). 못 읽으면 빈 글."""
    try:
        d = dt.datetime.fromisoformat(at)
    except (TypeError, ValueError):
        return ""
    return (d.astimezone() if d.tzinfo is not None else d).strftime("%m-%d %H:%M")


_TEAM_VER_TIP = {
    "new": "팀이 새 버전 r{n} 을 열었다 — 이 관제소는 r{cur}", "early": "팀이 새 버전 r{n} 을 열었다 — 이 관제소는 r{cur}(팀 서버는 아직 그 버전으로 돌지 않는다)",
    "srvoff-new": "팀 버전 r{n} 을 받을 수 있다 — 이 관제소는 r{cur}(팀 서버에는 닿지 못했다)",
    "ghoff": "팀 버전 r{n} 을 아직 받을 수 없다 — 공개 저장소에 닿지 못했다",
    "bothoff": "팀 버전 r{n} 을 아직 받을 수 없다 — 팀 서버와 공개 저장소에 닿지 못했다",
    "missing": "팀 버전 r{n} 을 받을 수 없다 — 공개 저장소에 그 발행이 없다",
    "mismatch": "팀 버전 r{n} 을 받지 않는다 — 공개 저장소의 r{n} 이 팀 서버가 알려 준 커밋과 다르다",
    "ahead": "팀 버전 r{n} 보다 앞선 버전이다", "same": "팀 버전과 같다", "srvoff": "팀 서버에 닿지 못했다 — 마지막으로 안 팀 버전과 같다",
    "unknown": "팀 버전을 아직 모른다"}


def _c_ver_team(v, tip, seen, miss, go, fresh):
    """팀 갈래의 「버전」 칸(이슈 #20574, 시안 `decisions.md` 3절) — 「r95 · 팀 버전 r97」(주황, 받을 수 있다) · 「팀 버전 r97 아직 못 받음」(회색, 기다리면 된다) ·
    「팀 버전 받을 수 없음」(빨강) · 앞서면 「r100 · 팀 버전 r95」(회색) · 그 밖은 번호만."""
    cur, latest, scene = v["number"], v["latest"], v["scene"]
    say = _TEAM_VER_TIP.get(scene, "").format(n=latest, cur=cur)
    tip += (f". {say}" if say else ". 최신 버전을 아직 확인하지 않았다") + seen + miss + go
    head = _n(f"r{cur} ·")
    if scene in ("new", "early", "srvoff-new"):
        return _cell("ver", tip, head + _val(f"팀 버전 r{latest}", "warn"), fresh=fresh("ver", {f"팀 r{latest}": None}))
    fresh("ver", {})
    if scene in ("ghoff", "bothoff"):
        return _cell("ver", tip, head + _sub(f"팀 버전 r{latest} 아직 못 받음"))
    if scene in ("missing", "mismatch"):
        return _cell("ver", tip, head + _val("팀 버전 받을 수 없음", "stop"))
    if scene == "ahead":
        return _cell("ver", tip, head + _sub(f"팀 버전 r{latest}"))
    return _cell("ver", tip, _n(f"r{cur}"))


def _c_ver(v, now, fresh):
    """「버전 main 17d8e5b8 · 배포 전 7」·「버전 r80 · 새 버전 r82」·「버전 모름」(판단 26). 누르면 업데이트 화면이다."""
    go = ". 누르면 업데이트"
    if v["kind"] == updateinfo.AUTHOR:
        name = f"{v['base']} {v['short']}"
        when = _ver_when(v["at"])
        tip = f"이 관제소 버전 {name}" + (f" — {when} 배포" if when else "") + (" · 커밋 안 된 변경 포함" if v["dirty"] else "")
        p = v["pending"]
        n = 0 if p is None or p["err"] else p["merges"]
        new = fresh("ver", {"pre": None} if n else {})
        if p is None or p["err"]:
            return _cell("ver", tip + ". 배포 전 머지 수는 못 쟀다" + go, _n(name))
        if not n:
            return _cell("ver", tip + f". 최신 — {v['base']} 의 마지막 머지까지 들어와 있다" + go, _n(name))
        many = f"{n}건 넘음" if p["over"] else f"{n}건"
        return _cell("ver", tip + f". 배포 전 {many} — 머지됐고 이 관제소에는 아직 없다" + go,
                     _n(f"{name} ·") + _val(f"배포 전 {n}{'+' if p['over'] else ''}", "warn"), fresh=new)
    if v["kind"] == updateinfo.PUBLIC:
        cur, latest = v["number"], v["latest"]
        tip = f"이 관제소 버전 r{cur}" + (f"(발행 {v['published']})" if v["published"] else "")
        checked = _ver_when(v["at"])
        miss = f". 최신 버전 확인 못 함 — {v['error']}" if v["error"] else ""
        seen = f"(확인 {checked})" if checked else ""
        if v.get("scene"):
            return _c_ver_team(v, tip, seen, miss, go, fresh)
        if latest is not None and latest > cur:
            new = fresh("ver", {f"r{latest}": None})
            return _cell("ver", tip + f". 새 버전 r{latest} 있음 — 이 관제소는 r{cur}{seen}{miss}" + go,
                         _n(f"r{cur} ·") + _val(f"새 버전 r{latest}", "warn"), fresh=new)
        fresh("ver", {})
        say = f". 최신 — r{cur}{seen}" if latest is not None else ". 최신 버전을 아직 확인하지 않았다"
        return _cell("ver", tip + say + miss + go, _n(f"r{cur}"))
    fresh("ver", {})
    return _cell("ver", "이 관제소의 버전을 모른다 — 배포 자리에 배포 표(DEPLOYED_FROM)도 발행 파일(release.json)도 없다" + go,
                 _mk("sb-off") + _n("모름"))


def _c_cpu(v, now, fresh):
    tip = (f"{box_name()} CPU {v['pct']}%({warn_at('cpu')}% 이상 주의) — {v['cores']}코어. 점 그래프는 바닥선이 0%, 칸 꼭대기가 100%. 누르면 성능")
    return _cell("cpu", tip, dots("sb-cpu sb-mini", v["hist"], rows=4, width=96, tone=_cpu_tone) + _val(f"{v['pct']}%", v["level"]))


LOAD_WHAT = "부하는 리눅스 load average — 실행 중이거나 CPU·디스크 차례를 기다리는 작업 수의 1·5·15분 평균이다"


def _c_load(v, now, fresh):
    l1, l5, l15 = v["all"]
    tip = f"{box_name()} 부하 1분 {l1:.1f} · 5분 {l5:.1f} · 15분 {l15:.1f}. {LOAD_WHAT}"
    tip += (f". 1분 값이 코어 수 {v['cores']} 를 넘으면(코어마다 1 넘게 밀리면) 주의, 막대는 1분 값 ÷ 코어 수. 누르면 성능"
            if v["cores"] else ". 누르면 성능")
    meter = _meter(l1 * 100 / v["cores"], v["level"]) if v["cores"] else ""
    return _cell("load", tip, meter + _val(f"{l1:.1f}", v["level"]))


def _c_temp(v, now, fresh):
    tip = f"CPU 온도 {v['now']}°C"
    if v["high"]:
        tip += " — " + ", ".join(f"{v['high'] + rule[1]}°C 이상 {w}" for rule, w in zip(LIMITS["temp"], ("주의", "위험")))
    return _cell("temp", tip + ". 누르면 성능", _meter(v["now"], v["level"]) + _val(f"{v['now']}°", v["level"]), level=v["level"], calm=not v["level"])


def _c_mem(v, now, fresh):
    swap = f" swap {_size(v['swap_used'])} / {_size(v['swap_total'])}({v['swap_pct']}%)." if v["swap_total"] else " swap 없음."
    tip = (f"메모리 {_size(v['used'])} / {_size(v['total'])} 사용({v['pct']}%, {warn_at('mem')}% 이상 주의), 쓸 수 있는 것 {_size(v['free'])}."
           f"{swap} 누르면 성능")
    return _cell("mem", tip, _meter(v["pct"], v["level"]) + _val(f"{v['pct']}%", v["level"]), calm=not v["level"])


def _c_disk(v, now, fresh):
    """가장 찬 디스크 하나를 그리고, 풍선은 모든 디스크를 적는다(이슈 #20163)."""
    top = v["top"]
    each = " · ".join(f"{r['path']} {r['pct']}%, {_size(r['size'])} 가운데 {_size(r['avail'])} 남음" for r in v["rows"])
    tip = (f"디스크 {len(v['rows'])}개 — {each}. 칸은 가장 찬 {top['path']} 의 값이다({warn_at('disk')}% 를 넘으면 주의,"
           f" {LIMITS['disk'][1][1]}% 이상 위험). 누르면 성능")
    return _cell("disk", tip, _meter(top["pct"], v["level"]) + _val(f"{top['pct']}%", v["level"]), level=v["level"])


def _far_href(p):
    return "/infra?pc=" + p["name"]


def _c_pcs(v, now, fresh):
    """다른 PC 마다 한 칸 — 이름과 1분 부하, 곁에는 문턱이 울렸거나 못 읽은 메모리와 디스크만."""
    out = ""
    for p in v:
        name = _cut(p["name"], 14)
        k = f' data-k="{ui.esc("pc." + p["name"])}"'
        if "why" in p:
            out += _cell("pcs", f"{p['name']} — 모름: {p['why']}. 누르면 성능", _mk("sb-off") + _n(pcmark.UNKNOWN), href=_far_href(p), attrs=k, label=name)
            continue
        load, cores = p["load"], p["cores"]
        parts = [("메모리", p["mem"]), ("디스크", p["disk"])]
        tip = " · ".join([f"{p['name']} 부하 {load[0]:.1f}" + (f" / {cores}코어" if cores else "") if load else f"{p['name']} 부하 못 읽음",
                          *(f"{word} {x[0]}%" if x else f"{word} 못 읽음" for word, x in parts)])
        body = (_meter(load[0] * 100 / cores, load[1]) if load and cores else "") + _sub("부하")
        body += _val(f"{load[0]:.1f}", load[1]) if load else _mk("sb-off") + _n("못 읽음")
        body += "".join(_sub(word) + (_val(f"{x[0]}%", x[1]) if x else _mk("sb-off") + _n("못 읽음")) for word, x in parts if not x or x[1])
        out += _cell("pcs", tip + ". 30초마다 잰 값이다. 누르면 성능", body, level=p["level"], href=_far_href(p), attrs=k, label=name)
    return out


_DRAW = {"call": _c_call, "scope": _c_scope, "dec": _c_dec, "turn": _c_turn, "perm": _c_perm, "sink": _c_sink, "sec": _c_sec, "merge": _c_merge, "sess": _c_sess, "batch": _c_batch,
         "acct": _c_acct, "infra": _c_infra, "conn": _c_conn, "ver": _c_ver, "cpu": _c_cpu, "load": _c_load, "temp": _c_temp, "mem": _c_mem, "disk": _c_disk, "pcs": _c_pcs}


# ── 판의 상자 ─────────────────────────────────────────────────────────────────────────────────────
# 포커스를 받는 요소는 모두 `data-k` 를 단다(`<판>.<상자>[.<무엇>]`) — 셸이 조각을 갈아 끼운 뒤 이 이름으로 포커스를 되돌린다.

def _a(cls, k, href, html):
    return f'<a class="{cls}" data-k="{ui.esc(k)}" href="{ui.esc(ui.addr(href))}">{html}</a>'


def _section(k, title, href, body, *, count="", cls=""):
    return f'<section class="sb-bx{cls}">{_a("sb-bxh", k, href, ui.esc(title) + count)}{body}</section>'


def _kv(k, v, cls=""):
    """한 줄 — 왼쪽 이름과 오른쪽 값(둘 다 HTML)."""
    return f'<span class="sb-kv{cls}"><span class="sb-k">{k}</span><span class="sb-v">{v}</span></span>'


def _off(text, k=""):
    return _kv(ui.esc(k), _mk("sb-off") + _sub(text), "" if k else " sb-wide")


def _rows(v, draw, k=""):
    """값 하나의 줄들 — 못 얻었으면 그 자리에 ○ 한 줄."""
    return _off(f"{v.word} — {_cut(v.why)}", k) if isinstance(v, Fail) else draw(v)


def _cnt(n):
    return f'<b class="sb-n sb-cnt{"" if n else " sb-zero"}">{int(n)}</b>'


def _listed(v, k, title, href, empty, go, line):
    """메뉴 숫자의 상자 — 행마다 `line(r)`, 못 든 것이 있으면 「외 n건 모두 보기」, 0 이면 빈 상태 한 줄과 그 화면 링크."""
    def draw(v):
        if not v.n:
            return f'<span class="sb-empty">{empty}</span>' + _a("sb-go", f"{k}.go", href, go)
        return "".join(map(line, v.rows)) + (_a("sb-go", f"{k}.go", href, f"외 {_rest(v)}건 모두 보기") if _rest(v) else "")
    return _section(k, title, href, _rows(v, draw), count="" if isinstance(v, Fail) else _cnt(v.n))


def _item(k, r, side=""):
    """목록 행의 첫 줄 — 번호(없으면 빈 칸)와 제목 링크."""
    return _kv("" if r["iid"] is None else f"#{int(r['iid'])}", _a("sb-t", f"{k}.{r['key']}", r["href"], ui.esc(_cut(r["title"]))) + side)


def _b_dec(vals, now):
    def line(r):
        return _item("me.dec", r) + _kv("", _sub(f"「{_cut(r['ask'])}」") + _sub(_since(r, now)))
    return _listed(vals["dec"], "me.dec", "결정 대기", "/decisions", "답할 결정이 없다", "결정 열기", line)


def _b_turn(vals, now):
    def line(r):
        return _item("me.turn", r) + _kv("", _sub(_cut(r["word"])))
    return _listed(vals["turn"], "me.turn", "내 차례", "/issues", "내 차례인 이슈가 없다", "이슈 열기", line)


def _b_perm(vals, now):
    v = vals["perm"]

    def draw(v):
        go = _a("sb-go", "me.perm.go", "/decisions", "결정 열기")
        if not v["n"]:
            return f'<span class="sb-empty">기다리는 권한 요청이 없다</span>{go}'
        out = "".join(_kv("" if r["iid"] is None else f"#{int(r['iid'])}",
                          _a("sb-t", f"me.perm.{r['id']}", r["href"], ui.esc(_cut(r["line"]))) + _sub(r["age"])) for r in v["rows"])
        return out + (_kv("", _sub(f"외 {v['n'] - len(v['rows'])}건")) if v["n"] > len(v["rows"]) else "") + go
    return _section("me.perm", "권한 요청", "/decisions", _rows(v, draw), count="" if isinstance(v, Fail) else _cnt(v["n"]))


def _b_sink(vals, now):
    def draw(v):
        if v is None:
            return '<span class="sb-empty">발송처가 모두 동작한다</span>' + _a("sb-go", "me.sink.go", "/notifications", "알림 설정 열기")
        label, why = ui.sink_words(v)
        return (_kv("", _val(label, "stop"), " sb-wide") + _kv("", _sub(why), " sb-wide sb-note")
                + _kv("", _a("sb-go", "me.sink.go", "/notifications", "알림 설정 열기"), " sb-wide"))
    return _section("me.sink", "알림 발송", "/notifications", _rows(vals["sink"], draw))


def _b_merge(vals, now):
    def lane(x):
        out = ""
        if x["halt"]:
            out += _val("멈춤", "stop") + _sub(f"{x['halt']['why']} {_clock(x['halt']['at'], now)}".strip(), "sb-sub sb-opt")
        if x["run"]:
            out += _mk("sb-run") + _n(f"{x['run'][0]}/{x['run'][1]}") + (_sub(f"단계 {x['run'][2]}") if x["run"][2] else "")
        if x.get("lost"):
            out += _sub("모름")
        if x["wait"]:
            out += _sub("대기") + _n(x["wait"])
        return _kv(ui.esc(x["repo"]), out or _mk("sb-off") + _sub("쉼"))

    def draw(v):
        if not v:
            return '<span class="sb-empty">등록된 저장소가 없다</span>'
        busy = lambda x: (not x["halt"], not x["run"] and not x.get("lost"), not x["wait"])       # noqa: E731
        shown = v if len(v) <= LANES else sorted(v, key=busy)[:LANES]
        return "".join(lane(x) for x in shown) + (_kv("", _sub(f"외 {len(v) - LANES}곳")) if len(v) > LANES else "")
    return _section("ops.merge", "머지 큐", "/merge", _rows(vals["merge"], draw))


def _b_sess(vals, now):
    def sess(v):
        count = _n(v["n"]) if v["n"] is not None else _mk("sb-off") + _sub("모름" if v["age"] is not None else "모으는 중")
        if not v["level"]:
            return _kv("산 세션", count)
        tail = " · 갱신 실패" if v["err"] else " · 새로고침 중" if v["busy"] else ""
        return _kv("산 세션", count + _val(_sess_word(v, now), "warn") + _sub("값" + tail, "sb-sub sb-opt"), " sb-staled")

    def batch(v):
        out = _kv(_a("sb-t", "ops.batch", "/batch", "배치 24시간"), _sub("실패") + _val(v["bad"], v["level"]) + _sub(f"/ {v['runs']}번"))
        last = v["last"]
        return out + (_kv("마지막 실패", _n(_clock(last["at"], now)) + _sub(ui.ago(last["at"], now=now)) + _sub(_cut(last["key"], 24))) if last else "")
    return _section("ops.sess", "세션 · 배치", "/sessions", _rows(vals["sess"], sess, "산 세션") + _rows(vals["batch"], batch, "배치 24시간"))


def _b_acct(vals, now):
    v = vals["acct"]
    if v is None:
        return ""

    def one(p):
        return _meter(p or 0, judge("acct", p)) + _n("?" if p is None else p, judge("acct", p), "sb-num")

    def draw(v):
        return "".join(_kv(_sub(r["short"], "sb-ax sb-cur" if r["me"] else "sb-ax") + (_sub("지금") if r["me"] else ""),
                           one(r["p5"]) + one(r["p7"]) + (_sub(f"{_old_at(r, now)} 값") if _old_at(r, now) else "")) for r in v) + far(v)

    def far(v):
        rows = getattr(v, "pcs", ())
        return "".join(_kv(pcmark.label(p["pc"]), (_mk("sb-off") + _n(pcmark.UNKNOWN) + _sub(f"{pcmark.LAST} {p['last']}" if p["last"] else p["why"]))
                           if p["why"] else (_mk("sb-dg") if p["bad"] else "") + _n(p["name"])) for p in rows) + (
            _kv("", _sub("자동 전환은 관제소 PC 에서만 된다"), "sb-wide") if rows else "")
    return _section("ops.acct", "계정 · 5시간·7일", CELLS["acct"][0], _rows(v, draw))


def _b_infra(vals, now):
    infra, conn = vals["infra"], vals["conn"]
    if infra is None and conn is None:
        return ""

    def checks(v):
        old = _infra_old(v, now)
        head = _off(f"지금 값이 아니다 — {old}") if old else ""
        return head + "".join(_kv(ui.esc(_cut(r["name"], 24)),
                                  _val(_cut(r["text"]), r["level"]) if r["level"] else _mk("sb-ok") + _sub(r["text"])) for r in v["rows"])

    def links(v):
        def say(p):
            return _val(p["text"], p["level"]) if p["level"] else _mk("sb-ok" if p["ok"] else "sb-off") + _sub(p["text"])

        def how(p):     # 화면 머리의 팀 띠를 칸에서 감춘다 — 명령을 고르고 복사할 곳이 여기다(풍선의 글은 못 고른다)
            code = f'<code class="sb-sub sb-cmd">{ui.esc(p["cmd"])}</code>' if p["cmd"] else ""
            return "".join(_kv("", x, " sb-wide sb-note") for x in (p["why"] and _sub(p["why"]), code) if x)
        return "".join(_kv(_a("sb-t", "ops.conn." + p["href"].strip("/"), p["href"], p["name"]), say(p)) + how(p)
                       + "".join(_kv("", say(x)) + how(x) for x in p["also"]) for p in v)
    title, href = ("현황 · 연결" if conn is not None else "현황", "/infra/check") if infra is not None else ("연결", "/team")
    return _section("ops.infra", title, href, ("" if infra is None else _rows(infra, checks)) + ("" if conn is None else _rows(conn, links, "연결")))


TALL = {"width": 3 * boxstat.KEEP, "fill": True}        # 판의 점 그래프 — 상자 폭이 늘 8분 전부다(표본 하나가 3)


def _b_cpu(vals, now):
    cpu, load, temp = vals["cpu"], vals["load"], vals["temp"]
    ok = not isinstance(cpu, Fail)

    def use(v):
        return _kv("사용", _val(f"{v['pct']}%", v["level"]) + _sub(f"{warn_at('cpu')}% 이상 주의", "sb-sub sb-opt"))

    def loads(v):
        l1, l5, l15 = v["all"]
        row = _kv("부하", _val(f"{l1:.1f}", v["level"]) + (_sub(f"/ {v['cores']}") if v["cores"] else "") + _n(f"{l5:.1f}") + _n(f"{l15:.1f}")
                  + _sub("1·5·15분", "sb-sub sb-opt"))
        # 기준을 풍선에만 두면 판을 연 사람이 못 본다(이슈 #20163 「부하는 계산 기준이 궁금함」)
        rule = f"실행·대기 작업 수 평균, 1분 값이 코어 수 {v['cores']} 를 넘으면 주의" if v["cores"] else "실행·대기 작업 수 평균"
        return row + _kv("", _sub(rule), " sb-wide sb-note")

    def heat(v):
        if v is None:
            return _off("센서 없음", "온도")
        return _kv("온도", _val(f"{v['now']}°", v["level"]) + (_sub(f"/ {v['high']}") if v["high"] else ""))

    def cores(v):
        tones = [_cpu_tone(p) if p is not None else "" for p in v["core_pct"]]
        bars = "".join(f'<i class="{_TONE.get(t, "sb-k")}" style="--v:{round(p or 0)}%"></i>' for p, t in zip(v["core_pct"], tones))
        hot = sum(1 for t in tones if t)
        # 「0 / 24」는 쓰는 코어 수로 읽힌다 — 무엇을 센 수인지를 숫자 앞에 늘 둔다(좁은 폭에서도 숨기지 않는다, 이슈 #20163)
        return _kv("코어", f'<i class="sb-cores">{bars}</i>' + _sub(f"{warn_at('cpu')}% 넘은 코어") + (_mk("warn") if hot else "")
                   + _n(hot, "warn" if hot else "", "sb-num") + _sub("개"))
    body = (_rows(cpu, use, "사용") + _kv("지난 8분", dots("sb-cpu sb-tall", cpu["hist"] if ok else [], rows=6, tone=_cpu_tone, **TALL))
            + _rows(load, loads, "부하") + _rows(temp, heat, "온도") + (cores(cpu) if ok else ""))
    return _section("box.cpu", f"CPU · {cpu['cores']}코어" if ok else "CPU", "/infra#cpu", body, cls=" sb-wide2")


def _b_mem(vals, now):
    def mem(v):
        swap = (_kv("swap", _meter(v["swap_pct"], "", "sb-w") + _n(_size(v["swap_used"])) + _sub(f"/ {_size(v['swap_total'])}"))
                if v["swap_total"] else _off("없음", "swap"))
        return (_kv("메모리", _meter(v["pct"], v["level"], "sb-w") + _val(_size(v["used"]), v["level"]) + _sub(f"/ {_size(v['total'])}"))
                + _kv("남음", _meter(v["free"] * 100 / v["total"], "", "sb-w") + _n(_size(v["free"]))) + swap)

    def disk(v):
        # 이름 칸은 마운트 지점의 끝 이름만 — 긴 경로가 이름 칸을 넓혀 위 막대들까지 밀었다. 전체 경로는 풍선에 둔다
        name = lambda p: f'<span title="{ui.esc(p)}">디스크 {ui.esc(p.rstrip("/").rpartition("/")[2] or "/")}</span>'     # noqa: E731
        return "".join(_kv(name(r["path"]), _meter(r["pct"], r["level"], "sb-w") + _val(f"{r['pct']}%", r["level"])
                           + _sub(f"{_size(r['avail'])} 남음")) for r in v["rows"])
    return _section("box.mem", "메모리 · swap · 디스크", "/infra#mem", _rows(vals["mem"], mem, "메모리") + _rows(vals["disk"], disk, "디스크"))


NET_FLOOR = 64 * 1024       # 그래프 눈금은 8분 최댓값이 정하되 이보다 낮추지 않는다 — 쉬는 망의 몇 KB 가 꽉 찬 그래프로 보인다


def _total(vals):
    vals = [x for x in vals if x is not None]
    return sum(vals) if vals else None


def _b_net(vals, now):
    def draw(v):
        if not v:
            return _off("장치 없음")
        out = ""
        for word, key, cls in (("받음", "rx", "sb-dn"), ("보냄", "tx", "sb-up")):
            rate = _total(d[key] for d in v)
            hist = _sum_tail([d[f"{key}_hist"] for d in v])
            top = max([x for x in hist if x is not None], default=0) * 1.1
            out += _kv(word, (_sub("재는 중") if rate is None else _n(_size(rate)))
                       + dots(f"sb-net {cls} sb-tall", hist, rows=4, vmax=max(top, NET_FLOOR), **TALL))
        if len(v) > 1:
            out += "".join(_kv(ui.esc(_cut(d["dev"], 24)), "".join(_sub(w) + _n("—" if d[k] is None else _size(d[k]))
                                                                  for w, k in (("받음", "rx"), ("보냄", "tx")))) for d in v[:2])
        return out
    v = vals["net"]
    blank = _kv("8분", dots("sb-net sb-dn sb-tall", [], rows=4, **TALL)) if isinstance(v, Fail) else ""
    return _section("box.net", "네트워크 · 8분", "/infra#net", _rows(v, draw) + blank)


def _sum_tail(hists):
    """장치별 고리를 오른쪽 끝(지금)에 맞춰 더한다 — 나중에 꽂은 장치의 고리는 짧다."""
    n = max(map(len, hists))
    return [_total(xs) for xs in zip(*([None] * (n - len(h)) + h for h in hists))]


def _b_procs(vals, now):
    def draw(v):
        if v["state"] != "ready":
            return _off("재는 중")
        return "".join(_kv(ui.esc(_cut(p["name"], 24)) + (f'<span class="sb-pc">×{int(p["n"])}</span>' if p["n"] > 1 else ""),
                           _n(f"{p['cpu']:.0f}%", cls="sb-num") + _sub(_size(p["rss"]))) for p in v["by_cpu"]) or _off("프로세스 없음")
    return _section("box.procs", "프로세스 · CPU 순", "/infra#procs", _rows(vals["procs"], draw))


def _b_pcs(vals, now):
    """네 상자 밑의 가로 띠 — PC 마다 한 줄이다. 다섯째 열로 세우면 1280 에서 타워의 상자들이 잘린다."""
    def one(p):
        name = _a("sb-t", "box.pc." + p["name"], _far_href(p), ui.esc(p["name"]))
        if "why" in p:
            return _kv(name, _mk("sb-off") + _n(pcmark.UNKNOWN) + f'<span class="sb-sub" title="{ui.esc(p["why"])}">{ui.esc(p["why"])}</span>')
        load, cores = p["load"], p["cores"]

        def part(word, x):
            return _sub(word) + (_val(f"{x[0]}%", x[1]) if x else _mk("sb-off") + _n("못 읽음"))
        first = _val(f"{load[0]:.1f}", load[1]) + (_sub(f"/ {cores}") if cores else "") if load else _mk("sb-off") + _n("못 읽음")
        return _kv(name, _sub("부하") + first + part("메모리", p["mem"]) + part("디스크", p["disk"]))
    return _section("box.pcs", FAR_CELL[2], FAR_CELL[0], _rows(vals["pcs"], lambda v: "".join(map(one, v)) or _off("일을 받는 다른 PC 없음")), cls=" sb-far")


# 판 → (상자 이름, 그리는 함수). 순서가 판의 왼쪽부터다.
BOXES = {
    "me": (("결정 대기", _b_dec), ("내 차례", _b_turn), ("권한 요청", _b_perm), ("알림 발송", _b_sink)),
    "ops": (("머지 큐", _b_merge), ("세션 · 배치", _b_sess), ("계정", _b_acct), ("현황 · 연결", _b_infra)),
    "box": (("CPU", _b_cpu), ("메모리 · swap · 디스크", _b_mem), ("네트워크", _b_net), ("프로세스", _b_procs)),
}


# ── 보는 저장소(이슈 #20179 판 4 작업 3) ─────────────────────────────────────────────────────────

class Lanes(list):
    """머지 칸 값 — 보는 범위의 줄들(`_merge` 행). `scope` 가 None 이면 「전체」다 — 칸 글이 다르다(판단 79). `held` 는 범위 밖에 선
    줄의 이름이다 — 칸이 그리지 않아도 「막 켜짐」 기억(`Fresh` 의 `hold`)은 남긴다."""

    def __init__(self, rows, scope, held=()):
        super().__init__(rows)
        self.scope = scope
        self.held = tuple(held)


def scope_name(key):
    """범위 키 → 사람이 읽는 이름 — 「전체」(None)·「저장소 없음」·「안 정함」·「폴더 모름」(`-`, 이슈 없는 줄의 폴더를 못 읽었다), 등록 키는
    머지 큐가 쓰는 이름 — 규칙은 `scope.name` 하나다(차례별 이름 칸도 그것을 쓴다)."""
    import scope
    return scope.name(key)


def _in_order(keys):
    """범위 키들을 등록 차례(`config.MERGE_REPOS`)로 — 등록 밖 키는 받은 차례로 뒤에."""
    reg = list(config.MERGE_REPOS)
    return sorted(keys, key=lambda k: reg.index(k) if k in reg else len(reg))


def _scope_val(vals, scope):
    """첫 칸의 값 — `{"name", "other": n | "?" | None, "red": [글]}`. `other` 는 이슈·결정 두 칸의 범위 밖 몫(판단 64 — 셈의 `by` 합이 그
    칸의 전체 수다), 못 셈이면 「?」, 아직 안 셌거나 「전체」면 None. `red` 는 다른 범위의 문제(이슈 칸 `bad_by`)와 선 줄(머지 값) 글이다."""
    out = {"name": scope_name(scope), "other": None, "red": []}
    if scope is None:
        return out
    hands = [vals["dec"], vals["turn"]]
    if any(isinstance(t, Fail) and t.word == Fail._field_defaults["word"] for t in hands):
        out["other"] = "?"
    elif not any(isinstance(t, Fail) for t in hands):
        out["other"] = sum(sum(t.by.values()) - t.by.get(scope, 0) for t in hands)
    turn, lanes = vals["turn"], vals["merge"]
    if not isinstance(turn, Fail):
        out["red"] += [f"{scope_name(k)} 문제 {turn.bad_by[k]}" for k in _in_order([k for k in turn.bad_by if k != scope])]
    if not isinstance(lanes, Fail):
        out["red"] += [f"{x['repo']} 줄 정지" for x in lanes or () if x["halt"] and x["key"] != scope]
    return out


def _narrow(vals, scope):
    """그 범위로 거른 값 — 결정·내 차례·권한·머지 넷만 바꾸고 나머지는 같은 값이다. 「전체」도 행을 앞 `ROWS` 개로 자른다(셈의 행은 범위마다 앞
    `ROWS` 개의 합집합이다). 못 얻은 값(`Fail`)은 그대로다. 첫 칸(`scope`) 값을 더한다."""
    def mine(r):
        return scope is None or r.get("repo") == scope

    def tally(t, minus=0):
        if isinstance(t, Fail):
            return t
        n = t.n if scope is None else t.by.get(scope, 0) - minus
        return t._replace(n=max(0, n), rows=[r for r in t.rows if mine(r)][:ROWS])
    out = dict(vals)
    dec = vals["dec"]
    out["dec"] = tally(dec, 0 if isinstance(dec, Fail) else dec.pby.get(scope, 0))
    out["turn"] = tally(vals["turn"])
    perm = vals["perm"]
    if not isinstance(perm, Fail):
        out["perm"] = {**perm, "n": perm["n"] if scope is None else perm["by"].get(scope, 0),
                       "rows": [r for r in perm["rows"] if scope is None or r["scope"] == scope][:ROWS]}
    lanes = vals["merge"]
    if not isinstance(lanes, Fail):
        out["merge"] = Lanes([x for x in lanes or () if scope is None or x["key"] == scope], scope,
                             [x["repo"] for x in lanes or () if x["halt"] and scope is not None and x["key"] != scope])
    try:
        out["scope"] = _scope_val(vals, scope)
    except Exception as e:  # noqa: BLE001 — 첫 칸만 접는다
        out["scope"] = Fail(f"{type(e).__name__}: {e}")
    return out


# ── 들고 있기 ─────────────────────────────────────────────────────────────────────────────────────

def _open():
    """읽기 전용 연결 — `tracker.connect` 의 스키마 점검을 지나지 않는다."""
    conn = dash_collect.open_ro()
    conn.row_factory = sqlite3.Row
    return conn


# ── 대화 신호 turns(이슈 #20156 판 2) ─────────────────────────────────────────────────────────────

_RUN = frozenset(("busy", "shell", "waking", "relay"))
_HALT = frozenset(("card", "perm", "perm_term", "wait", "ask", "held", "limit"))
_END = frozenset(("gone", "new"))


def turn_state(kind):
    """대화 면 머리 상태의 종류(`transcript.now_line` 의 `kind`, 인계 중이면 `relay`) → 일하는 중 `run` · 내 답을 기다림 `halt` ·
    쉬는 중 `wait` · 끝남 `end`. 모르는 종류는 `wait` 다 — 있는 세션을 없다고(`end`) 하지 않는다."""
    return "run" if kind in _RUN else "halt" if kind in _HALT else "end" if kind in _END else "wait"


def _count_of(path, facts=None):
    """그 세션 기록의 대화 줄 수(`transcript.talk_lines`), 기록이 없으면 0. 있는데 못 읽으면 던진다 — 부른 쪽이 앞 수를 싣는다. `facts` 는
    상태를 재며 방금 읽은 사실이다 — 있으면 다시 안 읽는다."""
    facts = facts or sessfacts.get(path)
    if facts is None and os.path.exists(path):
        raise OSError(f"기록을 못 읽었다: {path}")
    return facts["lines"] if facts else 0


def _issue_ids(conn, reg):
    """등록부에 산 행이 있는 세션이 붙은 이슈 번호 — 오름차순."""
    sids = [r["sid"] for r in reg if r.get("sid")]
    bgs = [r["bg"] for r in reg if r.get("bg")]
    where = " OR ".join(w for w, a in (("claude_sid IN (%s)", sids), ("bg_id IN (%s)", bgs)) if a)
    args = [*sids, *bgs]
    if not args:
        return []
    marks = [",".join("?" * len(a)) for a in (sids, bgs) if a]
    return [r[0] for r in conn.execute(f"SELECT DISTINCT issue_id FROM issue_session WHERE {where % tuple(marks)} ORDER BY issue_id", args)]


def _by(conn, sql, keys, key):
    """`sql` 의 `%s` 에 `keys` 를 끼워 한 번에 읽은 행 → `{key 칸의 값: 행들}`. 행이 없는 값도 빈 목록으로 든다."""
    out = {k: [] for k in keys}
    if out:
        for r in conn.execute(sql % ",".join("?" * len(out)), list(out)):
            out[r[key]].append(dict(r))
    return out


class _Read:
    """산 이슈 전부의 행을 표마다 SQL 한 번으로 읽은 것(이슈 #20676) — 이슈마다 네 번씩 물으면 산 세션 100개에서 짓기 CPU 의 3분의 1이다.
    행과 차례는 이슈 하나를 묻는 함수(`tracker.sessions_for`·`session_ctls`·`leases_open`, `permask.recent_of`)와 같다. 회차 행만 받는 세션을
    고르는 데 드는 칸(`sessionchat.issue_sids`)으로 줄였다 — 이슈마다 지난 회차까지 다 온다."""

    def __init__(self, conn, iids, at):
        self.conn, self.at, self.seen = conn, at, {}
        self.sessions = _by(conn, "SELECT id, issue_id, claude_sid, bg_id FROM issue_session WHERE issue_id IN (%s) ORDER BY created DESC, id DESC", iids,
                            "issue_id")
        self.leased = {r["issue_id"] for r in tracker.leases_open(conn)}
        self.ctls = self.perms = None

    def of(self, sids):
        """이 세션들의 멈춤·끄기 요청과 권한 요청까지 읽어 둔다."""
        self.ctls = _by(self.conn, "SELECT * FROM session_ctl WHERE sid IN (%s) ORDER BY id", sids, "sid")
        self.perms = sessionchat.perms_by(self.conn, sids, self.at)


def _head_of(conn, iid, sid, agents, reg, at, got):
    """그 이슈 받는 세션의 머리 상태 → (sid, 종류, 기록 자리) 또는 None. 인계 중이면 종류가 `relay` 다(`talkview.tab_state` 와 같은 판정).
    종류는 대화 면과 같은 판정이다(`sessionchat.head_kind`) — 등록부 상태·권한 요청은 기록이 안 바뀌어도 바뀌어 매번 다시 잰다. `got` 은 `_Read` 다."""
    if iid in got.leased:
        import talkview      # 함수 안 — 인계 잠금이 열린 이슈에서만, 콘솔 밖 시험이 이 묶음을 안 싣는다
        ths, recv, lock = talkview._recv(conn, iid, {}, "", agents, reg, at)
        relay, lock = talkview._relay_for(talkview.relay_of(conn, iid, ths, registry=reg), ths, recv, lock)
        if relay is not None and lock not in talkview.LOCK_NOW and recv:
            return recv, "relay", transcript.path_for(recv)
    head = sessionchat.head_kind(conn, iid, sid, agents=agents, registry=reg, now=at, sessions=got.sessions[iid], ctls=got.ctls[sid],
                                 perms=got.perms[sid], seen=got.seen)
    return None if head is None else (sid, *head)


def _recv_of(sessions, agents, reg):
    """그 이슈의 받는 세션 `(sid, 행)`, 등록부에 산 것이 없으면 None. 못 가리면 그 오류를 준다 — 그 이슈만 접게."""
    try:
        return next(((s, r) for s, r in sessionchat.issue_sids(sessions, agents, reg) if sessionchat._reg_of(reg, s, r.get("bg_id") or "")), None)
    except Exception as e:  # noqa: BLE001
        return e


def _turns(conn, now, memo, agents=None):
    """산 세션이 붙은 이슈 → `{이슈 번호: {"sid": 앞 8자, "state": run|wait|halt|end, "n": 줄 수}}`(이슈 #20156 판 2). 받는 세션은 이슈의
    세션 가운데 등록부에 산 가장 새 것이다. 상태는 매번 새로 재고(`_head_of`), 기록은 늘어난 만큼만 읽는다(`sessfacts.get`).
    `memo` 는 Board 가 드는 dict — `last`(이슈 → 앞 짓기의 값)·`failed`(이 짓기에서 못 지은 이슈 → 까닭).
    `agents` 는 살아 있는 목록({bg id: 행}, 모르면 None).

    **이슈 하나의 실패는 그 이슈만 접는다** — 못 지은 이슈는 앞 짓기의 값을 그대로 싣고(없으면 뺀다: 빼면 셸이 「산 세션 없음」으로 읽는다),
    까닭은 `memo["failed"]` 에 둔다(Board 가 `turns.<이슈>` 로 한 번만 적는다). 기록을 못 읽어(`OSError`) 줄 수만 못 센 이슈는
    새 상태에 그 세션의 앞 수(없으면 0)를 싣는다. 산 행 목록·이슈 찾기·행 읽기(`_Read`)의 실패는 던진다(Board 가 통째 Fail).
    산 이슈가 아니게 된 것은 `last` 에서 비운다 — 단 이 조회에서 깨진 등록부 파일이 있으면 빠진 이슈는 「모른다」라 앞 값을
    싣고 기억도 둔다(빼면 셸이 「세션이 끝났다」로 읽는다). 닿지 않는 PC 의 세션도 앞 값이다. 아무것도 쓰지 않는다."""
    last = memo.setdefault("last", {})
    failed = memo["failed"] = {}
    broken = []
    reg = sessguard.shown_rows(broken=broken)
    out, at, seen = {}, now.timestamp(), set()
    iids = _issue_ids(conn, reg)
    got = _Read(conn, iids, at)
    recv = {iid: _recv_of(got.sessions[iid], agents, reg) for iid in iids}
    got.of([m[0] for m in recv.values() if isinstance(m, tuple)])
    for iid in iids:
        seen.add(iid)
        try:
            mine = recv[iid]
            if isinstance(mine, Exception):
                raise mine
            if mine is not None and iid in last and sessionchat._reg_of(reg, mine[0], mine[1].get("bg_id") or "").get("lost"):
                out[iid] = last[iid]                # 닿지 않는 PC 의 세션 — 다시 재지 않고 앞 값(이슈 #20676)
                continue
            head = None if mine is None else _head_of(conn, iid, mine[0], agents, reg, at, got)
            if head is None:
                seen.discard(iid)
                continue
            sid, kind, path = head
            val = {"sid": sid[:8], "state": turn_state(kind), "n": 0}
            try:
                val["n"] = _count_of(path, got.seen.get(path)) if path else 0
            except OSError as e:  # 못 읽은 것은 수뿐이다 — 상태는 방금 잰 값을 싣고 수만 그 세션의 앞 값
                failed[iid] = f"{type(e).__name__}: {e}"
                prev = last.get(iid)
                if prev and prev["sid"] == val["sid"]:
                    val["n"] = prev["n"]
        except Exception as e:  # noqa: BLE001 — 이슈 하나가 나머지 이슈의 신호를 가리지 않는다
            failed[iid] = f"{type(e).__name__}: {e}"
            if iid in last:
                out[iid] = last[iid]
            continue
        out[iid] = last[iid] = val
    for iid in [k for k in last if k not in seen]:
        if broken:
            # 쓰는 중·사라진 등록부 파일이 있으면 빠진 행은 「끝났다」가 아니라 「모른다」다 — 앞 값을 싣고 기억도 둔다
            # (`sessionchat._after_claim` 과 같은 갈래, 이슈 #1159). 빼면 셸이 `end` 로 읽어 쉬는 세션이 「끝났다」로 남는다.
            out[iid] = last[iid]
        else:
            del last[iid]
    return out


class Board:
    """`GET /statusbar` 의 답을 짓고 `KEEP_S` 동안 든다. 창이 여럿이어도 짓는 것은 하나다(`_lock`). 변경 번호(`seq`)가 올랐으면
    바로 다시 짓는다. 판은 물었을 때만, 든 줄과 같은 값으로 그린다. 값은 하나이고 그린 글은 (접두(`config.base_path`), 보는 범위)마다
    따로다 — 링크가 접두를 품어, 직접 연 창과 도메인으로 연 창이 서로의 글을 받으면 남의 주소로 간다. 범위는 기기마다 달라(이슈 #20179 판 4)
    한 값을 범위마다 걸러(`_narrow`) 그린다."""

    def __init__(self, sampler, connect=_open, *, menu=None, agents=None, clock=time.time, seq=changes.stamp):
        self._sampler, self._connect, self._clock, self._seq = sampler, connect, clock, seq
        self.menu = menu            # 메뉴 숫자 손잡이(`mine`) — 콘솔이 꽂는다
        self.agents = agents        # 살아 있는 세션 목록 손잡이({bg id: 행} 또는 None, 묻지 않는다) — 콘솔이 꽂는다(이 모듈은 콘솔을 import 하지 않는다)
        self._turn_memo = {}        # `_turns` 의 기억 — 이슈별 앞 값, 이 짓기의 실패
        self._lock = threading.Lock()
        self._fresh = Fresh(clock)
        self._kept = None           # (변경 번호, at, now, 값, {(접두, 범위): (줄, {판: html}, 거른 값)})
        self._told = {}             # 칸 → 마지막으로 적은 실패 까닭

    def reply(self, pane=None, scope=None):
        """`scope` 는 보는 저장소의 범위 키(None = 전체) — 라우트가 요청의 기억한 값(`ui.scope()`)을 넘긴다."""
        if pane == "box":
            self._sampler.procs_wanted()
        seq = self._seq()
        with self._lock:
            kept = self._kept
            # `<` 다 — 번호는 요청 들머리에 잡혀(`changes.begin`), 줄을 서는 동안 뒤 요청이 새 번호로 지은 답이 있을 수 있다
            if kept is None or kept[0] < seq or not 0 <= self._clock() - kept[1] < KEEP_S:
                kept = self._kept = self._build(seq)
            _seq, at, now, vals, drawn = kept
            where = config.base_path(), scope
            if where not in drawn:
                narrow = _narrow(vals, scope)
                cells = {k: self._cell(k, narrow[k], now) for k in CELLS}
                if narrow["pcs"] is not None:
                    far = self._cell("pcs", narrow["pcs"], now)
                    cells["pcs"] = far and f'<span class="sb-pcs">{far}</span>'
                if narrow.get("call") is not None:
                    cells["call"] = self._cell("call", narrow["call"], now)
                drawn[where] = cells, {}, narrow
            line, panes, narrow = drawn[where]
            if pane in BOXES and pane not in panes:
                panes[pane] = self._pane(pane, narrow, now)
            asks = None if isinstance(vals["dec"], Fail) else list(vals["dec"].iids)        # 답할 결정이 있는 이슈 — 탭의 「답할 것」(이슈 #20088)
            # 뒤에 있는 대화 칸의 「새 변경」(이슈 #20156 판 2) — 산 세션이 있는 이슈만 싣고 못 지었으면 null(셸은 앞 값을 둔다)
            turns = None if isinstance(vals["turns"], Fail) else {str(k): v for k, v in vals["turns"].items()}
            return {"at": at, "line": line, "asks": asks, "turns": turns,
                    "pane": {"key": pane, "html": panes[pane]} if pane in BOXES else None}

    def _build(self, seq):
        at = self._clock()
        now = dt.datetime.fromtimestamp(at).replace(microsecond=0)
        try:
            conn = self._connect()
        except Exception as e:  # noqa: BLE001
            conn = _Dead(e)
        try:
            vals = {**mine(conn, now, self.menu), **ops(conn, now),
                    **_each({"turns": lambda: _turns(conn, now, self._turn_memo, self._agents_now())})}
        finally:
            if not isinstance(conn, _Dead):
                conn.close()
        vals.update(box(self._sampler, now), **_each({"pcs": lambda: far_boxes(now), "call": _call_now}))
        if isinstance(vals["turns"], Fail):
            self._tell("turns", vals["turns"])
        else:
            self._told.pop("turns", None)
            bad = self._turn_memo.get("failed") or {}
            for iid, why in bad.items():                     # 이슈 하나의 실패 — 그 이슈 몫으로 한 번만 적고, 다시 서면 지운다
                self._tell(f"turns.{iid}", Fail(why))
            for key in [k for k in self._told if k.startswith("turns.") and k[6:] not in map(str, bad)]:
                del self._told[key]
        for p in () if isinstance(vals["conn"], Fail) else vals["conn"] or ():
            if p["fail"]:
                self._tell(f"conn.{p['name']}", Fail(p["fail"]))
            else:
                self._told.pop(f"conn.{p['name']}", None)
        return seq, at, now, vals, {}

    def _agents_now(self):
        """살아 있는 목록 — 손잡이가 없거나 던지면 None(모름). 목록을 못 얻어도 줄은 선다 — 등록부가 산 것의 정본이다."""
        try:
            return None if self.agents is None else self.agents()
        except Exception:  # noqa: BLE001
            return None

    def _cell(self, key, v, now):
        if v is None:
            self._fresh(key, {})
            return ""
        if not isinstance(v, Fail):
            try:
                html = _DRAW[key](v, now, self._fresh)
                self._told.pop(key, None)
                return html
            except Exception as e:  # noqa: BLE001 — 칸 하나만 접는다
                v = Fail(f"{type(e).__name__}: {e}")
        self._tell(key, v)
        return _fail_cell(key, v)

    def _tell(self, key, f):
        if f.word == Fail._field_defaults["word"] and self._told.get(key) != f.why:     # 5초마다 짓는다 — 같은 까닭은 한 번만
            self._told[key] = f.why
            print(f"[statusbar] {key}: {f.why}", file=sys.stderr, flush=True)

    def _pane(self, key, vals, now):
        out = ""
        for name, draw in BOXES[key] + (((FAR_CELL[2], _b_pcs),) if key == "box" and vals["pcs"] is not None else ()):
            try:
                out += draw(vals, now)
            except Exception as e:  # noqa: BLE001 — 상자 하나만 접는다
                self._tell(f"{key}.{name}", Fail(f"{type(e).__name__}: {e}"))
                out += f'<section class="sb-bx"><span class="sb-bxh">{ui.esc(name)}</span>{_off("못 읽음")}</section>'
        return f'<div class="sb-cols">{out}</div>'


BOARD = Board(boxstat.SAMPLER)
