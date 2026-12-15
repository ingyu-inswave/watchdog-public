"""현황 성능 탭(이슈 #20163) — 수집기(`boxstat.Sampler`)의 값으로 JSON 한 벌(`DATA_PATH`)과 화면 뼈대·탭 줄을 짓는다.

- 성능 탭이 현황의 첫 탭이고 주소는 `/infra` 다. 점검 탭은 `/infra/check`, 옛 주소 `/infra/perf` 는 `/infra` 로 302(사용자 답 20163.4).
- 화면은 뼈대 한 장이고 그리기는 `web/perf.js` 가 `DATA_PATH` 의 JSON 으로 한다. 쪽은 스스로 새로 고치지 않고 5초마다 값만 받는다.
- 값의 단위: 바이트, B/s, %, 프로세스 CPU 는 코어 하나 = 100. 문턱은 `statusbar.LIMITS` 하나를 읽는다.
- 명령줄은 수집기가 가린 값(`boxstat.Sampler.cmdline` → `mask_cmdline`)만 나간다. 보이는 줄과 펼친 묶음만 읽는다.
- 이 모듈은 `console` 을 import 하지 않는다(콘솔은 `__main__` 이라 두 벌이 실린다)."""
import sqlite3
import threading
import time

import boxstat
import issueload
import statusbar
import ui

PATH = "/infra"
PC_PATH = "/infra/pc"       # PC 탭(이슈 #20228) — 그리기는 `pc_view`(그 모듈의 `PATH` 가 이 값이다)
CHECK_PATH = "/infra/check"
OLD_PATH = "/infra/perf"
DATA_PATH = "/infra/perf/data"
TICK_MS = 5000
N_DEFAULT, N_MAX = 14, 40
OPEN_MAX = 300
MEMBERS = 5
REST_MIN = 20.0         # 표에 없는 CPU(코어 하나 = 100)가 이만큼은 돼야 「그 밖」 줄을 낸다(r1 결정 18)
VIEWS = ("name", "one", "issue")
SORTS = ("cpu", "rss")
TITLE_TTL_S = 60.0      # 이슈 제목을 이만큼 들고 있는다(이슈별 보기 — 5초마다 DB 를 열지 않는다)
_TITLES = {}            # N → (읽은 시각, 제목)
_TITLES_LOCK = threading.Lock()


def parse_query(query):
    """`parse_qs` 꼴 질의 → `{"view", "sort", "n", "open"}`. 모르는 값·범위 밖은 기본값이다."""
    def one(k):
        return (query.get(k) or [""])[0]
    n = one("n")
    n = int(n) if n.isdecimal() and 1 <= int(n) <= N_MAX else N_DEFAULT
    view, sort = one("view"), one("sort")
    return {"view": view if view in VIEWS else "name", "sort": sort if sort in SORTS else "cpu", "n": n,
            "open": one("open")[:OPEN_MAX]}


def _order(sort):
    other = "rss" if sort == "cpu" else "cpu"
    return lambda r: (-r[sort], -r[other], r["name"], r["pid"] if r["pid"] is not None else -1)


def _db_titles(ids):
    """이슈 번호들 → `{N: 제목}` — 트래커 DB 를 짧게 열어 읽는다. 못 열면 `{}`(줄 이름은 「#N」만 남는다). 늦게 import 한다(콘솔 두 벌 방지)."""
    import tracker
    try:
        conn = tracker.connect()
    except (sqlite3.Error, OSError):
        return {}
    try:
        return {n: (tracker.get(conn, n) or {}).get("title") or "" for n in ids}
    except sqlite3.Error:
        return {}
    finally:
        conn.close()


def issue_titles(ids, *, read=None, clock=time.monotonic):
    """`{N: 제목}` — `TITLE_TTL_S` 동안 들고 있는다. 못 읽은 번호는 빠진다(캐시하지 않아 다음 회차에 다시 읽는다). `read(ids)` 는 시험이 갈아 끼운다."""
    now, out, miss = clock(), {}, []
    with _TITLES_LOCK:
        for n in ids:
            hit = _TITLES.get(n)
            if hit and now - hit[0] < TITLE_TTL_S:
                out[n] = hit[1]
            else:
                miss.append(n)
    if miss:
        got = (read or _db_titles)(miss)
        with _TITLES_LOCK:
            for n, t in got.items():
                _TITLES[n] = (now, t)
        out.update(got)
    return out


def _issue_label(g, titles=None):
    """이슈별 보기의 줄 이름 — 이슈 `#N 제목`, 게이트 `머지 게이트 #N`, 그 밖은 고정 글. `titles` 가 없으면 번호만."""
    kind, iid = g["kind"], g["iid"]
    if kind == "issue":
        t = (titles or {}).get(iid) or ""
        return f"#{iid} {t}".rstrip()
    if kind == "gate":
        return f"머지 게이트 #{iid}" if iid is not None else "머지 게이트"
    if kind == "shared":
        return f"공유 — {g['key'].partition(':')[2]} 데몬"          # `s:gradle` → 「공유 — gradle 데몬」, `s:kotlin` 도 같은 꼴
    return {"free": "이슈 없는 세션"}.get(kind, "그 밖")


def table(ptab, *, view, sort, n, open_key, cmd, attr=None, title_read=None):
    """프로세스 표(순수) — `ptab` 은 `Sampler.proc_table()` 꼴, `cmd(pid, start) -> str | None` 은 명령줄 읽기.

    `view="one"` 은 pid 마다 한 줄, `"name"` 은 이름으로 묶어 cpu·rss 를 더하고 대표는 그 이름에서 cpu 가 가장 큰 프로세스다.
    `"issue"` 는 `issueload.groups` 가 매긴 열쇠(이슈·머지 게이트·이슈 없는 세션·공유 데몬·그 밖)로 묶고(`attr` 기본은 `issueload.ATTR`,
    줄 열쇠 `i:N` 꼴, 줄에 `kind`·`iid` 가 더 붙는다) 제목은 그 줄이 나갈 때만 읽는다(`title_read` 는 시험이 갈아 끼운다).
    앞 `n` 줄만 내고 그 줄의 대표만 명령줄을 읽는다. `open_key` 와 같은 묶음 줄에만 `members`(cpu 큰 순 다섯)와 `members_more`."""
    procs = ptab["rows"]
    if view == "one":
        rows = [{"key": f"p:{p.pid}", "name": p.name, "n": 1, "pid": p.pid, "cpu": p.cpu, "rss": p.rss, "_rep": p}
                for p in procs]
    elif view == "issue":
        rows = [{"key": g["key"], "name": _issue_label(g), "n": g["n"], "pid": None, "cpu": g["cpu"], "rss": g["rss"],
                 "_rep": max(g["_ps"], key=lambda p: (p.cpu, p.rss)), "_ps": g["_ps"], "kind": g["kind"], "iid": g["iid"]}
                for g in issueload.groups(procs, attr or issueload.ATTR)]
    else:
        groups = {}
        for p in procs:         # `proc_table` 은 cpu 큰 순이라 묶음마다 처음 만난 것이 대표다
            groups.setdefault(p.name, []).append(p)
        rows = [{"key": f"n:{name}", "name": name, "n": len(ps), "pid": None, "cpu": sum(p.cpu for p in ps),
                 "rss": sum(p.rss for p in ps), "_rep": max(ps, key=lambda p: (p.cpu, p.rss)), "_ps": ps}
                for name, ps in groups.items()]
    rows.sort(key=_order(sort))
    titles = issue_titles([r["iid"] for r in rows[:n] if r.get("kind") == "issue"], read=title_read) if view == "issue" else None
    shown = []
    for r in rows[:n]:
        rep, ps = r.pop("_rep"), r.pop("_ps", None)
        r["cmd"] = cmd(rep.pid, rep.start) or ""
        r["comm"] = rep.name if view == "issue" else r["name"]
        if view == "issue":
            r["name"] = _issue_label(r, titles)
        if ps is not None and r["key"] == open_key:
            top = sorted(ps, key=lambda p: (-p.cpu, -p.rss, p.pid))
            r["members"] = [{"pid": p.pid, "cpu": p.cpu, "rss": p.rss, "cmd": cmd(p.pid, p.start) or ""} for p in top[:MEMBERS]]
            r["members_more"] = max(0, len(ps) - MEMBERS)
        shown.append(r)
    return {"count": ptab["count"], "at": ptab["at"], "view": view, "sort": sort, "sum_cpu": sum(p.cpu for p in procs),
            "more": max(0, len(rows) - n), "rows": shown}


def wait_level(psi):
    """기다림(PSI) 정도 — 셋 가운데 가장 큰 값을 `statusbar.judge("psi", …)` 로. 못 읽었으면 `""`.
    값은 화면이 보이는 소수 한 자리로 잰다 — 9.6 은 「9.6%」로 보여 문턱 10 아래다."""
    vals = [v for v in (psi or {}).values() if v is not None]
    return statusbar.judge("psi", round(max(vals), 1)) if vals else ""


def _state(v, now):
    """`statusbar._box_fail` 과 같은 규칙 — 첫 값 전이거나 CPU 표본이 둘 미만이면 `start`, 마지막 값이 `GAP_S` 넘게 묵으면 `fail`."""
    if v["at"] is None or sum(1 for x in v["cpu_hist"] if x is not None) < 2:
        return "start"
    return "fail" if abs(now - v["at"]) > boxstat.GAP_S else "ok"


def _limits():
    lim = statusbar.LIMITS
    both = lambda k: [rule[1] for rule in lim[k]]       # noqa: E731
    return {"cpu": statusbar.warn_at("cpu"), "load": statusbar.warn_at("load"), "mem": statusbar.warn_at("mem"),
            "disk": both("disk"), "psi": statusbar.warn_at("psi"), "temp": both("temp")}


def _cpu(v):
    hist = [x for x in v["cpu_hist"] if x is not None]
    t = v["temp"]
    return {"now": v["cpu"], "hist": list(v["cpu_hist"]), "avg": round(sum(hist) / len(hist)) if hist else None,
            "max": round(max(hist)) if hist else None, "cores": list(v["core_pct"]), "ncpu": v["cores"] or len(v["core_pct"]) or None,
            "topo": v["topo"], "load": None if v["load"] is None else list(v["load"]), "tasks": v["tasks"],
            "temp": None if t is None else {"now": t["now"], "high": t["high"], "hist": list(v["temp_hist"])}}


def _mem(v):
    m = v["mem"]
    if m is None:
        return None
    return {"total": m["total"], "used": m["used"], "cache": m.get("cache"), "free": m.get("memfree"), "avail": m["free"],
            "hist": list(v["mem_hist"])}


def _swap(v):
    m, io = v["mem"], v["swap_io"]
    return {"total": m and m["swap_total"], "used": m and m["swap_used"], "in": io["in"], "out": io["out"],
            "hist": io["hist"], "devs": v["swaps"]}


def _disks(v):
    io = {d["path"]: d for d in v["disk_io"]}
    out = []
    for d in v["disk"] or ():
        x = io.get(d["path"]) or {}
        out.append({"path": d["path"], "pct": d["pct"], "size": d["size"], "used": d["used"], "avail": d["avail"],
                    "dev": x.get("dev"), "kind": x.get("kind", ""), "temp": x.get("temp"), "r": x.get("r"), "w": x.get("w"),
                    "busy": x.get("busy"), "hist": x.get("hist", [])})
    return out


def _procs(sampler, v, q):
    state = v["procs"]["state"]
    ptab = sampler.proc_table() if state == "ready" else {"at": None, "count": 0, "rows": ()}
    got = table(ptab, view=q["view"], sort=q["sort"], n=q["n"], open_key=q["open"], cmd=sampler.cmdline)
    rest = None
    if q["view"] == "name" and got["rows"] and v["cpu"] is not None:
        left = round(v["cpu"] * (v["cores"] or len(v["core_pct"])) - got["sum_cpu"], 1)
        rest = left if left >= REST_MIN else None
    return {"state": state, **got, "rest": rest}


def reply(sampler, query, *, bad, now):
    """`GET /infra/perf/data` 의 몸 — 꼴은 계획 `specs/2026-12-09-perf-tab-20163-plan.md` Task 2. `bad` 는 실패한 점검 수(모르면 None)."""
    v = sampler.view()
    q = parse_query(query)
    return {"at": v["at"], "state": _state(v, now), "t": list(v["t_hist"]), "limits": _limits(), "checks_bad": bad,
            "cpu": _cpu(v), "psi": v["psi"], "wait": wait_level(v["psi"]), "mem": _mem(v), "swap": _swap(v),
            "disks": _disks(v), "net": v["net"], "procs": _procs(sampler, v, q)}


def tabs(active, *, bad, warn, sub, pc_bad=None):
    """현황 탭 줄 「성능 · PC · 점검」 — 켠 쪽에 `aria-current`, 점검이 실패했으면 점검 탭에 위험 표지와 수, 기다림이 주의면 성능 탭에
    주의 표지, 늘 켜 둔 PC 가 닿지 않거나 손볼 것이 있으면(`pc_view.trouble` 의 `{"down", "fix"}`, 모르면 None) PC 탭에 위험 표지와 둘을 더한 수. 오른쪽 `.tsub` 는 갱신 글(성능
    그리기가 「멈춤」으로 바꾼다). `active` 는 `perf`·`pc`·`check`.

    `<nav>` 가 아니라 `div[role=navigation]` 이다 — 셸에서 `body > nav` 는 폰 하단 탭 하나를 뜻한다(`web/shell.css` 의 `nav{position:fixed}`,
    `web/sheet.js`·`web/menucnt.js`·`web/infind.js` 의 `body > nav` 질의). 탭 줄이 본문 앞 `body` 직계라 `<nav>` 면 그 자리를 빼앗는다."""
    def tab(key, href, label, mark, say):
        on = ' aria-current="page"' if key == active else ""
        return (f'<a class="tab" href="{ui.esc(ui.addr(href))}"{on} aria-label="{ui.esc(say)}">{ui.esc(label)}'
                f'{" " + mark if mark else ""}</a>')
    def danger(n):
        return f'<i class="mk dg" aria-hidden="true"></i><span class="tc">{int(n)}</span>' if n else ""
    pc_down, pc_fix = (int(pc_bad.get("down") or 0), int(pc_bad.get("fix") or 0)) if pc_bad else (0, 0)
    pc_say = " · ".join(t for t in ((f"닿지 않음 {pc_down}대" if pc_down else ""), (f"손볼 것 {pc_fix}대" if pc_fix else "")) if t)
    perf_mark = '<i class="mk wr" aria-hidden="true"></i>' if warn else ""
    return ('<div class="itabs" role="navigation" aria-label="현황 보기">'
            + tab("perf", PATH, "성능", perf_mark, "성능" + (" — 기다림 주의" if warn else ""))
            + tab("pc", PC_PATH, "PC", danger(pc_down + pc_fix), "PC" + (f" — {pc_say}" if pc_say else ""))
            + tab("check", CHECK_PATH, "점검", danger(bad), "점검" + (f" — 실패 {int(bad)}건" if bad else ""))
            + f'<span class="tsub">{ui.esc(sub)}</span></div>')


def render_page(*, bad, warn, pc_bad=None):
    """성능 탭 뼈대 — 탭 줄과 `data-perf` 자리 하나. `pc_bad` 는 PC 탭 표지의 `{"down", "fix"}`(`tabs`). 값과 그림은 `web/perf.js` 가 `DATA_PATH` 를 받아 채운다.
    쪽은 스스로 새로 고치지 않는다(`refresh` 없음). `p` 는 이 탭의 멈춤 키, `m` 은 메모리 순 키라 화면 보내기·마킹에서 뗀다
    (`sendkey=False`·`markkey=False`)."""
    body = (f"<style>{ui.INFRA_CSS}{ui.PERF_CSS}</style>" + tabs("perf", bad=bad, warn=warn, sub="5초마다", pc_bad=pc_bad)
            + f'<div class="pf" data-perf data-src="{ui.esc(ui.addr(DATA_PATH))}" data-tick="{TICK_MS}">'
            '<p class="pf-boot">재는 중</p></div>'
            + f"<script>{ui.PERF_JS}</script>")
    return ui.page("현황", body, active="/infra", recent="현황 · 성능", sendkey=False, markkey=False)
