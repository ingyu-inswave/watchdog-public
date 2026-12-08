"""상태 표시줄(이슈 #20109) — 데스크톱 셸 바닥 줄의 칸과 펼친 판을 HTML 조각으로 짓는다. `GET /statusbar` 의 몸이다.

답은 `{"at": epoch 초, "line": {칸 이름: html}, "pane": {"key", "html"} | null}` 다. 셸은 5초마다 묻고 달라진 조각만 갈아 끼운다.
칸 하나는 `<a class="sb-c …">` 통째이고, 말할 것이 없는 칸(플러그인 없음, 알림 정상)은 빈 글이다. 판은 `<div class="sb-cols">` 안쪽
상자들이고 물은 판 하나만 짓는다. 꼴과 클래스 이름의 정본은 `specs/2026-12-08-statusbar-20108-r4-mockups/bars/` 다.

- 문턱은 `LIMITS` 표 하나다. 줄과 판, 현황 화면의 디스크 절(`console.DISK_WARN_PCT`)이 같이 읽는다.
- 값은 갈래마다 모은다(`mine`·`ops`·`box`). 값 하나가 예외를 내면 그 칸과 그 상자만 ○ 「못 읽음」이다.
- 「결정」과 「내 차례」는 메뉴 숫자(`menucount.Counter.view`)의 값 그대로다 — 콘솔이 `BOARD.menu` 에 꽂는다.
- 읽기만 한다. DB 는 읽기 전용으로 열고, 세션 목록 갱신이나 이슈·머지 셈을 걸지 않는다. 거는 것은 둘뿐이다 — 타워 판이 물을 때의
  프로세스 훑기(`procs_wanted`)와 계정 자리(`ACCT_SLOT`)의 플러그인이 스스로 하는 일.
- 이 모듈은 `console` 을 import 하지 않는다(콘솔은 `__main__` 이라 두 벌이 실린다)."""
import datetime as dt
import math
import operator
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
import issues
import menucount
import merge_lane
import merge_progress
import merge_queue
import merge_worker
import notify
import permask
import plugin_registry
import sessionlist
import settings_page
import teamapi
import teamver
import tracker
import ui

PATH = "/statusbar"
ACCT_SLOT = "statusbar.accounts"
KEEP_S = 4.0                    # 창 여럿이 묻는 간격(5초)보다 짧게 — 한 창이 앞 답을 두 번 받지 않는다
FRESH_S = 600.0                 # 막 켜진 경고가 바탕을 갖는 시간(판단 102)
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


def box_name():
    """이 기계의 이름 — site `[dashboard.machines] local`, 없으면 「이 머신」(대시보드와 같은 값)."""
    return merge_lane._role_names()["local"]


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
    """내 몫 — 결정·내 차례·권한 요청·알림 발송. 판도 이 값으로 그린다. `menu` 는 `menucount.Counter.view` 다(없으면 앞의 둘은 「세는 중」)."""
    try:
        got = {} if menu is None else menu()
    except Exception as e:  # noqa: BLE001
        got = dict.fromkeys((menucount.DECISIONS, menucount.ISSUES), Fail(str(e) or type(e).__name__))
    return _each({"dec": lambda: _tally(got, menucount.DECISIONS), "turn": lambda: _tally(got, menucount.ISSUES),
                  "perm": lambda: _perm(conn, now), "sink": lambda: notify.sink_state(conn, now=_iso(now))})


def _tally(got, path):
    """그 칸의 `Tally` — 메뉴가 비워 두는 칸(아직 못 셈)은 「세는 중」, 「?」인 칸(못 셈)은 「못 읽음」이다."""
    if path not in got:
        return Fail("아직 한 번도 못 셌다", "세는 중")
    return got[path] if got[path] is not None else Fail(f"{menucount.STALE_S:g}초 넘게 못 셌다. 까닭은 콘솔 로그에 있다")


def _perm(conn, now):
    rows = permask.open_rows(conn, now=now)
    out = []
    for r in rows[:ROWS]:
        since = _epoch(r["created_at"])
        out.append({"id": int(r["id"]), "line": permask.one_line(r), "iid": tracker.issue_of_sid(conn, r["session_id"] or ""),
                    "href": permask.perm_path(conn, r["id"]) or permask.session_path(conn, r)[0],
                    "age": "" if since is None else sessionlist.run_text((now.timestamp() - since) // 60, True)})
    return {"n": len(rows), "rows": out}


def ops(conn, now):
    """관제소 — 머지 큐·세션·배치·계정·현황·연결. 서지 않는 값(플러그인·팀 없음)은 None 이다."""
    return _each({"merge": lambda: _merge(conn, now), "sess": lambda: _sess(now), "batch": lambda: _batch(conn, now),
                  "acct": _acct, "infra": lambda: _infra(now), "conn": lambda: _conn(conn, now)})


def _merge(conn, now):
    """저장소마다 `{"repo", "halt": {"why", "at", "text"} | None, "run": (n, m, 단계) | None, "wait": 수}` — 등록 순."""
    halts, live = merge_queue._halts(conn), tracker.merge_reqs_live(conn)
    running = [r for r in live if r["state"] == "running"]
    steps = _steps(conn, now, running)
    out = []
    for key in dict.fromkeys([*config.MERGE_REPOS, *(merge_worker._repo_key(r) for r in live)]):
        mine_ = [r for r in live if merge_worker._repo_key(r) == key]
        out.append({"repo": merge_queue._repo_label(key), "halt": _halt(halts[key]) if halts.get(key) else None,
                    "run": next((steps[r["id"]] for r in mine_ if r["id"] in steps), None),
                    "wait": sum(1 for r in mine_ if r["state"] != "running")})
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
    age, err = sessionlist.list_age(now.timestamp())
    return {"age": age, "err": err, "n": sessionlist.list_live_n(), "busy": sessionlist.list_busy(), "level": "warn" if err else judge("sess", age)}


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
    """계정 자리의 값 — 등록한 플러그인이 없거나 계정이 없으면 None. 줄 이름(`short`)은 모두 같은 앞말에 번호가 붙었을 때 번호만이다."""
    fns = [fn for _plugin, fn in plugin_registry.FRAGMENTS.get(ACCT_SLOT) or ()]
    if not fns:
        return None
    # `plugin_registry.fragment_results` 는 실패를 부를 때마다 stderr 에 적는다 — 5초마다 묻는 자리라 까닭을 올려 `Board` 가 한 번만 적게 한다
    try:
        got = [fn() for fn in fns]
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"{type(e).__name__}: {e}") from e
    rows = [{"name": str(r.get("name") or "?"), "me": r.get("me") is True, "p5": _pct(r.get("p5")), "p7": _pct(r.get("p7")),
             "at": _pct(r.get("at"))} for rs in got for r in (rs or ()) if isinstance(r, dict)]
    stems = [re.fullmatch(r"(.*?)(\d+)", r["name"]) for r in rows]
    same = all(stems) and len({m[1] for m in stems}) == 1
    for r, m in zip(rows, stems):
        r["short"] = m[2] if same else r["name"]
    return rows or None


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
                     "line": "" if name == "disk" and _only_this_disk(text) else level})
    return {"age": age if age is None or age >= 0 else None, "rows": rows}


def _only_this_disk(text):
    """disk 점검 실패가 이 머신(`self`)의 넘침뿐인가 — 그 값은 디스크 칸이 말한다(판단 106). 다른 호스트의 넘침, 못 잰 것, 모르는 꼴은
    아니다. 글은 home 플러그인 `checks.check_disk` 가 짓는다."""
    return re.fullmatch(r"디스크 임계 초과: self \d+%", text) is not None


def _conn(conn, now):
    """연결 — 팀 서버와 사외 길의 `_link` 목록, 둘 다 안 쓰면 None. 한쪽을 못 읽어도 다른 쪽은 선다."""
    return [p for p in (_team(conn, now), _readable("사외", "/settings", ("offsite",), _offsite)) if p] or None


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
    level, word = LINK[link["state"]]
    label, why, cmd = teamver.words(link)
    return _link("팀", "/team", level, word, text=label, tip=" — ".join(x for x in (label, why, cmd) if x), why=why, cmd=cmd,
                 on={f"team:{link['state']}": _epoch(link.get("since"))})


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
        return _link("사외", "/settings", text="연결됨", tip=tip, ok=True)
    # 켜진 때는 처음 본 때다 — 중계 스레드의 `since` 는 마지막 상태 바뀜이라 다시 이을 때마다 새로 찍힌다. 잇는 중은 이어진 것이 아니라
    # 끊김의 기억을 지우지 않는다.
    if state in ("off", "connecting"):
        return _link("사외", "/settings", "", "잇는 중" if state == "connecting" else "꺼짐", text=text, tip=tip, hold=("offsite",))
    return _link("사외", "/settings", "stop", "끊김", text=text, tip=tip, on={"offsite": None})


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
                  "disk": lambda: {**read("disk"), "level": judge("disk", v["disk"]["pct"])},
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
    return {**m, "pct": pct, "level": judge("mem", pct)}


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
    "dec": ("/decisions", ui.icon("call_split"), "결정"),
    "turn": ("/issues", ui.icon("flag"), "내 차례"),
    "perm": ("/todos", ui.icon("lock_open"), "권한"),
    "sink": ("/notifications", ui.icon("notifications"), "알림"),
    "merge": ("/merge", ui.icon("account_tree"), "머지"),
    "sess": ("/sessions", ui.icon("hourglass_top"), "세션"),
    "batch": ("/batch", ui.icon("play_circle"), "배치"),
    "acct": ("/infra/claude", ui.icon("person"), "계정"),
    "infra": ("/infra", ui.icon("monitoring"), "현황"),
    "conn": ("/team", ui.icon("sync"), "연결"),
    "cpu": ("/infra", "", "CPU"),
    "load": ("/infra", "", "부하"),
    "temp": ("/infra", "", "온도"),
    "mem": ("/infra", "", "메모리"),
    "disk": ("/infra", "", "디스크"),
}


def _cell(key, tip, body, *, level="", cls="", calm=False, fresh=False, href=""):
    path, icon, label = CELLS[key]
    names = ["sb-c", *cls.split()]
    names += [c for c, on in (("sb-stop", level == "stop"), ("sb-calm", calm), ("sb-fresh", fresh)) if on]
    return (f'<a class="{" ".join(names)}" href="{ui.esc(ui.addr(href or path))}"{ui.tip(tip)} aria-label="{ui.esc(tip)}">'
            f'{icon}<span class="sb-lb">{label}</span>{body}</a>')


def _fail_cell(key, f):
    label = CELLS[key][2]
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


def _c_dec(v, now, fresh):
    what = " · ".join(f"{_named(r)}: 「{_cut(r['ask'])}」 {_since(r, now)}".strip() for r in v.rows)
    what += f" 외 {_rest(v)}건" if _rest(v) else ""
    return _hand("dec", v.n, f"결정 대기 {v.n}건 — {what if v.n else '답할 결정이 없다'}. 누르면 결정 화면")


def _c_turn(v, now, fresh):
    what = " · ".join(_named(r) + (f" {r['word']}" if r["key"].startswith(menucount.HALT) else "") for r in v.rows)
    what += f" 외 {_rest(v)}건" if _rest(v) else ""
    return _hand("turn", v.n, f"내 차례 {v.n}건 — {what if v.n else '내 차례인 이슈가 없다'}. 누르면 이슈 화면의 내 차례")


def _c_perm(v, now, fresh):
    if not v["n"]:
        tip = "권한 요청 0건 — 기다리는 세션이 없다. 누르면 할 일"
    else:
        tip = (f"권한 요청 {v['n']}건 — " + " · ".join(f"{_cut(r['line'])} {r['age']}".strip() for r in v["rows"]) + ". 누르면 할 일")
    return _hand("perm", v["n"], tip)


def _c_sink(v, now, fresh):
    label, why = ui.sink_words(v)
    return _cell("sink", f"{label} — {why}. 누르면 알림 설정", _val("못 보냄", "stop"), level="stop", fresh=fresh("sink", {v["why"]: None}))


def _lane_text(x):
    parts = []
    if x["halt"]:
        parts.append(f"멈춤 — {_cut(x['halt']['text'], 160)}")
    if x["run"]:
        parts.append(f"도는 중 — 단계 {x['run'][0]}/{x['run'][1]}" + (f"({x['run'][2]})" if x["run"][2] else ""))
    if x["wait"]:
        parts.append(f"대기 {x['wait']}")
    return f"{x['repo']} " + (", ".join(parts) or "쉼")


def _c_merge(v, now, fresh):
    tip = "머지 큐 — " + " · ".join(_lane_text(x) for x in v) + ". 누르면 머지 큐"
    halted, run, wait = [x["halt"] for x in v if x["halt"]], [x["run"] for x in v if x["run"]], sum(x["wait"] for x in v)
    new = fresh("merge", {x["repo"]: _epoch(x["halt"]["at"]) for x in v if x["halt"]})
    if halted:
        return _cell("merge", tip, _val("멈춤", "stop"), level="stop", fresh=new)
    if run:
        return _cell("merge", tip, _mk("sb-run") + _n(f"{run[0][0]}/{run[0][1]}" if len(run) == 1 else f"{len(run)}곳"))
    if wait:
        return _cell("merge", tip, _n(f"대기 {wait}"))
    return _cell("merge", tip, _mk("sb-off") + _n("쉼"), calm=True)


def _ago(sec, now):
    return ui.ago(_iso(now - dt.timedelta(seconds=sec)), now=now)


def _sess_word(v, now):
    """낡음을 말하는 낱말 — 나이가 문턱 안인데 다시 모으기가 실패했으면 그 말."""
    return _ago(v["age"], now) if judge("sess", v["age"]) else "갱신 실패"


def _c_sess(v, now, fresh):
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
    tip = "Claude 계정 — " + ", ".join(one(r) for r in v) + f". {warn}% 이상 주의, {stop}% 이상 위험. 누르면 Claude 계정"
    me = next((r for r in v if r["me"]), None)
    if me is None:
        return _cell("acct", tip, _mk("sb-off") + _n("모름"))
    used = [p for p in (me["p5"], me["p7"]) if p is not None]
    level, old = judge("acct", max(used, default=None)), _old_at(me, now)
    body = (_sub(me["short"], "sb-ax") + "".join(_meter(p, judge("acct", p)) for p in used) + (_val(f"{max(used)}%", level) if level else "")
            + (_sub(old) if old else ""))
    return _cell("acct", tip, body, level=level, calm=not level)


def _infra_old(v, now):
    """지금을 말하지 못하는 점검이면 그 낱말 — 낡은 값으로 정상·실패를 말하지 않는다(`now_model._snapshot_problems` 와 같은 규칙)."""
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
    tip = " ".join(f"{'팀 서버' if p['name'] == '팀' else '사외 길'} — {p['tip']}." for p in v)
    new = fresh("conn", {w: t for p in v for w, t in p["on"].items()}, [w for p in v for w in p["hold"]])
    if top["level"]:
        body = _val(top["word"], top["level"])
    else:
        body = _mk("sb-ok") if top["ok"] else _mk("sb-off") + _n(top["word"])
    return _cell("conn", tip, body, level=top["level"], cls="sb-conn", calm=not top["level"] and not any(p["fail"] for p in v), fresh=new,
                 href=top["href"])


def _c_cpu(v, now, fresh):
    tip = (f"{box_name()} CPU {v['pct']}%({warn_at('cpu')}% 이상 주의) — {v['cores']}코어. 점 그래프는 바닥선이 0%, 칸 꼭대기가 100%. 누르면 현황")
    return _cell("cpu", tip, dots("sb-cpu sb-mini", v["hist"], rows=4, width=96, tone=_cpu_tone) + _val(f"{v['pct']}%", v["level"]))


def _c_load(v, now, fresh):
    l1, l5, l15 = v["all"]
    tip = f"{box_name()} 부하 — 1분 {l1:.1f} · 5분 {l5:.1f} · 15분 {l15:.1f}"
    tip += f"(코어 수 {v['cores']} 를 넘으면 주의). 누르면 현황" if v["cores"] else ". 누르면 현황"
    meter = _meter(l1 * 100 / v["cores"], v["level"]) if v["cores"] else ""
    return _cell("load", tip, meter + _val(f"{l1:.1f}", v["level"]))


def _c_temp(v, now, fresh):
    tip = f"CPU 온도 {v['now']}°C"
    if v["high"]:
        tip += " — " + ", ".join(f"{v['high'] + rule[1]}°C 이상 {w}" for rule, w in zip(LIMITS["temp"], ("주의", "위험")))
    return _cell("temp", tip + ". 누르면 현황", _meter(v["now"], v["level"]) + _val(f"{v['now']}°", v["level"]), level=v["level"], calm=not v["level"])


def _c_mem(v, now, fresh):
    tip = (f"메모리 {_size(v['used'])} / {_size(v['total'])} 사용({v['pct']}%, {warn_at('mem')}% 이상 주의), 쓸 수 있는 것 {_size(v['free'])}."
           " 누르면 현황")
    return _cell("mem", tip, _meter(v["pct"], v["level"]) + _val(f"{v['pct']}%", v["level"]), calm=not v["level"])


def _c_disk(v, now, fresh):
    tip = (f"디스크 {v['path']} {v['pct']}% 사용({warn_at('disk')}% 를 넘으면 주의, {LIMITS['disk'][1][1]}% 이상 위험) — {_size(v['size'])} 가운데"
           f" {_size(v['avail'])} 남음. 누르면 현황")
    return _cell("disk", tip, _meter(v["pct"], v["level"]) + _val(f"{v['pct']}%", v["level"]), level=v["level"])


_DRAW = {"dec": _c_dec, "turn": _c_turn, "perm": _c_perm, "sink": _c_sink, "merge": _c_merge, "sess": _c_sess, "batch": _c_batch,
         "acct": _c_acct, "infra": _c_infra, "conn": _c_conn, "cpu": _c_cpu, "load": _c_load, "temp": _c_temp, "mem": _c_mem, "disk": _c_disk}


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
        if r["key"].startswith(menucount.HALT):     # 머지 정지 행 — 저장소 이름과 ■ 멈춤
            return _item("me.turn", r, _val(r["word"], "stop"))
        return _item("me.turn", r) + _kv("", _sub(_cut(r["word"])))
    return _listed(vals["turn"], "me.turn", "내 차례", "/issues", "내 차례인 이슈가 없다", "이슈 열기", line)


def _b_perm(vals, now):
    v = vals["perm"]

    def draw(v):
        go = _a("sb-go", "me.perm.go", "/todos", "할 일 열기")
        if not v["n"]:
            return f'<span class="sb-empty">기다리는 권한 요청이 없다</span>{go}'
        out = "".join(_kv("" if r["iid"] is None else f"#{int(r['iid'])}",
                          _a("sb-t", f"me.perm.{r['id']}", r["href"], ui.esc(_cut(r["line"]))) + _sub(r["age"])) for r in v["rows"])
        return out + (_kv("", _sub(f"외 {v['n'] - len(v['rows'])}건")) if v["n"] > len(v["rows"]) else "") + go
    return _section("me.perm", "권한 요청", "/todos", _rows(v, draw), count="" if isinstance(v, Fail) else _cnt(v["n"]))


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
        if x["wait"]:
            out += _sub("대기") + _n(x["wait"])
        return _kv(ui.esc(x["repo"]), out or _mk("sb-off") + _sub("쉼"))

    def draw(v):
        if not v:
            return '<span class="sb-empty">등록된 저장소가 없다</span>'
        busy = lambda x: (not x["halt"], not x["run"], not x["wait"])       # noqa: E731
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
                           one(r["p5"]) + one(r["p7"]) + (_sub(f"{_old_at(r, now)} 값") if _old_at(r, now) else "")) for r in v)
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
    title, href = ("현황 · 연결" if conn is not None else "현황", "/infra") if infra is not None else ("연결", "/team")
    return _section("ops.infra", title, href, ("" if infra is None else _rows(infra, checks)) + ("" if conn is None else _rows(conn, links, "연결")))


TALL = {"width": 3 * boxstat.KEEP, "fill": True}        # 판의 점 그래프 — 상자 폭이 늘 8분 전부다(표본 하나가 3)


def _b_cpu(vals, now):
    cpu, load, temp = vals["cpu"], vals["load"], vals["temp"]
    ok = not isinstance(cpu, Fail)

    def use(v):
        return _kv("사용", _val(f"{v['pct']}%", v["level"]) + _sub(f"{warn_at('cpu')}% 이상 주의", "sb-sub sb-opt"))

    def loads(v):
        l1, l5, l15 = v["all"]
        return _kv("부하", _val(f"{l1:.1f}", v["level"]) + (_sub(f"/ {v['cores']}") if v["cores"] else "") + _n(f"{l5:.1f}") + _n(f"{l15:.1f}")
                   + _sub("1·5·15분", "sb-sub sb-opt"))

    def heat(v):
        if v is None:
            return _off("센서 없음", "온도")
        return _kv("온도", _val(f"{v['now']}°", v["level"]) + (_sub(f"/ {v['high']}") if v["high"] else ""))

    def cores(v):
        tones = [_cpu_tone(p) if p is not None else "" for p in v["core_pct"]]
        bars = "".join(f'<i class="{_TONE.get(t, "sb-k")}" style="--v:{round(p or 0)}%"></i>' for p, t in zip(v["core_pct"], tones))
        hot = sum(1 for t in tones if t)
        return _kv("코어", f'<i class="sb-cores">{bars}</i>' + _sub(f"{warn_at('cpu')}% 이상", "sb-sub sb-opt") + (_mk("warn") if hot else "")
                   + _n(hot, "warn" if hot else "", "sb-num") + _sub(f"/ {v['cores']}"))
    body = (_rows(cpu, use, "사용") + _kv("지난 8분", dots("sb-cpu sb-tall", cpu["hist"] if ok else [], rows=6, tone=_cpu_tone, **TALL))
            + _rows(load, loads, "부하") + _rows(temp, heat, "온도") + (cores(cpu) if ok else ""))
    return _section("box.cpu", f"CPU · {cpu['cores']}코어" if ok else "CPU", "/infra", body, cls=" sb-wide2")


def _b_mem(vals, now):
    def mem(v):
        return (_kv("메모리", _meter(v["pct"], v["level"], "sb-w") + _val(_size(v["used"]), v["level"]) + _sub(f"/ {_size(v['total'])}"))
                + _kv("남음", _meter(v["free"] * 100 / v["total"], "", "sb-w") + _n(_size(v["free"]))))

    def disk(v):
        return _kv(ui.esc(f"디스크 {v['path']}"), _meter(v["pct"], v["level"], "sb-w") + _val(f"{v['pct']}%", v["level"]) + _sub(f"{_size(v['avail'])} 남음"))
    return _section("box.mem", "메모리 · 디스크", "/infra", _rows(vals["mem"], mem, "메모리") + _rows(vals["disk"], disk, "디스크"))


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
    return _section("box.net", "네트워크 · 8분", "/infra", _rows(v, draw) + blank)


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
    return _section("box.procs", "프로세스 · CPU 순", "/sessions", _rows(vals["procs"], draw))


# 판 → (상자 이름, 그리는 함수). 순서가 판의 왼쪽부터다.
BOXES = {
    "me": (("결정 대기", _b_dec), ("내 차례", _b_turn), ("권한 요청", _b_perm), ("알림 발송", _b_sink)),
    "ops": (("머지 큐", _b_merge), ("세션 · 배치", _b_sess), ("계정", _b_acct), ("현황 · 연결", _b_infra)),
    "box": (("CPU", _b_cpu), ("메모리 · 디스크", _b_mem), ("네트워크", _b_net), ("프로세스", _b_procs)),
}


# ── 들고 있기 ─────────────────────────────────────────────────────────────────────────────────────

def _open():
    """읽기 전용 연결 — `tracker.connect` 는 열 때마다 스키마를 다시 깔아 이 물음 하나보다 비싸다."""
    conn = dash_collect.open_ro()
    conn.row_factory = sqlite3.Row
    return conn


class Board:
    """`GET /statusbar` 의 답을 짓고 `KEEP_S` 동안 든다. 창이 여럿이어도 짓는 것은 하나다(`_lock`). 변경 번호(`seq`)가 올랐으면
    바로 다시 짓는다. 판은 물었을 때만, 든 줄과 같은 값으로 그린다."""

    def __init__(self, sampler, connect=_open, *, menu=None, clock=time.time, seq=changes.stamp):
        self._sampler, self._connect, self._clock, self._seq = sampler, connect, clock, seq
        self.menu = menu            # 메뉴 숫자 손잡이(`mine`) — 콘솔이 꽂는다
        self._lock = threading.Lock()
        self._fresh = Fresh(clock)
        self._kept = None           # (변경 번호, at, now, 값, 줄, {판: html})
        self._told = {}             # 칸 → 마지막으로 적은 실패 까닭

    def reply(self, pane=None):
        if pane == "box":
            self._sampler.procs_wanted()
        seq = self._seq()
        with self._lock:
            kept = self._kept
            # `<` 다 — 번호는 요청 들머리에 잡혀(`changes.begin`), 줄을 서는 동안 뒤 요청이 새 번호로 지은 답이 있을 수 있다
            if kept is None or kept[0] < seq or not 0 <= self._clock() - kept[1] < KEEP_S:
                kept = self._kept = self._build(seq)
            _seq, at, now, vals, line, panes = kept
            if pane in BOXES and pane not in panes:
                panes[pane] = self._pane(pane, vals, now)
            return {"at": at, "line": line, "pane": {"key": pane, "html": panes[pane]} if pane in BOXES else None}

    def _build(self, seq):
        at = self._clock()
        now = dt.datetime.fromtimestamp(at).replace(microsecond=0)
        try:
            conn = self._connect()
        except Exception as e:  # noqa: BLE001
            conn = _Dead(e)
        try:
            vals = {**mine(conn, now, self.menu), **ops(conn, now)}
        finally:
            if not isinstance(conn, _Dead):
                conn.close()
        vals.update(box(self._sampler, now))
        for p in () if isinstance(vals["conn"], Fail) else vals["conn"] or ():
            if p["fail"]:
                self._tell(f"conn.{p['name']}", Fail(p["fail"]))
            else:
                self._told.pop(f"conn.{p['name']}", None)
        return seq, at, now, vals, {k: self._cell(k, vals[k], now) for k in CELLS}, {}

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
        for name, draw in BOXES[key]:
            try:
                out += draw(vals, now)
            except Exception as e:  # noqa: BLE001 — 상자 하나만 접는다
                self._tell(f"{key}.{name}", Fail(f"{type(e).__name__}: {e}"))
                out += f'<section class="sb-bx"><span class="sb-bxh">{ui.esc(name)}</span>{_off("못 읽음")}</section>'
        return f'<div class="sb-cols">{out}</div>'


BOARD = Board(boxstat.SAMPLER)
