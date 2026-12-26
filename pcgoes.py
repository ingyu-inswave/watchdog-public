"""등록한 PC 로 무엇이 갈 수 있나(이슈 #20730) — 설정 「PC」 카드, 현황 「PC」 탭, `bin/pc list` 가 같은 값과 같은 글을 낸다.

PC 를 등록해도 저장소가 선언(`.watchdog/repo.toml` 의 `[pcrun.kinds.<종류>]`)에 종류를 적지 않으면 그 저장소의 일은 하나도 안 간다. 등록부만 보면
「받는다」라서 사람은 다 된 줄 안다. 그래서 저장소마다 갈 일과 못 가는 까닭, PC 마다 마지막으로 받은 일을 낸다.

- `look(board, now)` 가 화면과 API 의 재료 한 벌이다(DB·설정·점검 결과를 읽는다). `view` 는 순수 함수다.
- 못 가는 까닭은 `pc-run` 이 거절할 것과 같은 것만 적는다: 원격 끔·사이트 값(`pcrun.remote_blocker`·`resolve_env`), 자리 0, 메모리, 필요한 것
  (`pcagent.needs_missing` 에 점검(`pccheck`)의 답을 먹인다), 씨앗. 지금 잠깐 못 받는 것(과부하·빼 둠)은 PC 의 까닭(`pcs.reasons`)이 말한다.
- **모르는 것은 「간다」고 하지 않는다.** 점검이 답하지 못하는 프로그램은 「확인 못 함」이고, 지난 거절이 원장에 있으면 그것을 까닭으로 쓴다.
- 무엇이 무거운 일인지 짐작하지 않는다. 선언하지 않은 저장소에는 선언하는 이슈로 가는 길(`TODO_PATH`)만 놓는다.
"""
import re
import time

import config
import pcagent
import pcrun
import pcs
import repos

UNDECLARED = "이 저장소는 PC 로 보낼 일이 정해져 있지 않다"
REFUSED_S = 3600                # 「지난 1시간」 — 이 안에 거절된 것을 노는 까닭으로 말한다
TODO_ID = "pcrun"               # 새 이슈 판의 이름(`newissue.preset` 의 `want`)
_CODES = (("memory", "쓸 수 있는 메모리가 모자랐다"), ("busy", "빈 자리가 없었다"), ("needs", "필요한 프로그램이 없었다"), ("닿지", "닿지 않았다"),
          ("씨앗", "저장소 씨앗이 없거나 못 봤다"), ("auth", "관제소 키를 안 받았다"), ("hostkey", "관제소 키를 안 받았다"), ("push", "작업본을 못 보냈다"),
          ("sync", "딸린 파일을 못 보냈다"), ("안", "안 받는 때였거나 쓸 값이 없었다"))
_OTHER = "그 밖의 까닭"         # 모르는 거절도 센다 — 0번으로 세면 「부른 곳이 없다」는 거짓말이 된다
MERGE_ONLY = "실행 자리가 1 이면 머지 게이트 몫뿐이다 — 세션과 배치가 부른 것은 안 온다. 2 이상으로 올린다"
_NEEDS_NOTE = r"(?:^| · ){} needs(?:\(([^)]*)\))?"
_KNOWN = ("git", "node", "openssl")        # 점검의 답(`pcagent.probe`)에 자리가 있는 실행 파일


def todo_path(key):
    """선언하는 이슈를 채워 여는 주소 — 저장소 화면의 새 이슈 판이다."""
    return f"/repos?new={key}&for={TODO_ID}#new"


def has_remote(board):
    """일을 나눠 받을 다른 PC 가 하나라도 등록됐나 — 없으면 저장소마다 갈 일을 말할 것이 없다."""
    return any(p["ssh"] != "local" for p in board or ())


# ── 재료 읽기 ────────────────────────────────────────────────────────────────

def repo_rows():
    """등록한 저장소마다 `{"key", "name", "kinds", "gate", "gate_kind", "home", "why"}`, 등록 순. `gate` 는 머지 게이트를 PC 로 보내는 저장소인가고
    `gate_kind` 는 그때 부르는 종류, `home` 은 머지가 도는 작업자(빈 글이면 관제소 PC)다. `why` 는 선언을 못 읽은 까닭이다(그때 「정해져 있지 않다」고 하지 않는다)."""
    import tracker
    conn = tracker.connect()
    try:
        rows = conn.execute("SELECT key, label, enabled FROM repo ORDER BY rowid").fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        if not r["enabled"]:
            continue
        spec = config.merge_repo(r["key"])
        remote = (spec or {}).get("remote") or {}
        gate = remote.get("client") == config.PCRUN_CLIENT
        out.append({"key": r["key"], "name": (spec or {}).get("label") or r["label"] or r["key"],
                    "kinds": ((spec or {}).get("pcrun") or {}).get("kinds") or {},
                    "gate": gate, "gate_kind": next(iter(remote.get("args") or ()), "") if gate else "", "home": (spec or {}).get("home") or "",
                    "why": "" if spec else config.repo_problem(r["key"]).removesuffix("선언 오류: ") or "아직 읽지 않았다"})
    return out


def runs_seen(conn, now):
    """원장에서 읽는 다섯 — `live`(지금 산 실행), `called`(저장소·종류마다 마지막으로 부른 때), `last`(PC·저장소·종류마다 마지막으로 돈 실행), `needs`(PC·저장소·종류마다 「필요한 것이 없다」로 거절된 마지막 때와 없던
    것), `refused`(PC 마다 지난 `REFUSED_S` 안에 못 보낸 까닭과 수)."""
    last = [dict(r) for r in conn.execute(
        "SELECT pc, repo, kind, issue_id, started, ended, state FROM pc_run WHERE id IN "
        "(SELECT MAX(id) FROM pc_run WHERE pc!='' AND started!='' GROUP BY pc, repo, kind) ORDER BY started DESC")]
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - REFUSED_S))
    names = [r["name"] for r in pcs.rows(conn)]
    needs, refused = {}, {}
    for r in conn.execute("SELECT repo, kind, note, queued FROM pc_run WHERE note LIKE '% needs%' ORDER BY id DESC LIMIT 200"):
        for name in names:
            if m := re.search(_NEEDS_NOTE.format(re.escape(name)), r["note"]):
                needs.setdefault((name, r["repo"], r["kind"]), {"at": r["queued"], "what": re.sub(r"^없다: ", "", m[1] or "")})
    for r in conn.execute("SELECT note FROM pc_run WHERE note!='' AND queued>=? ORDER BY id DESC", (since,)):
        head = r["note"].split("여기서 돈다", 1)[0]          # 뒤는 같은 까닭의 되풀이다
        for name in names:
            if m := re.search(rf"(?:^| · ){re.escape(name)} ([^\s(·]+)", head):
                word = next((w for code, w in _CODES if m[1].startswith(code)), _OTHER)
                got = refused.setdefault(name, {})
                got[word] = got.get(word, 0) + 1
    called = {(r["repo"], r["kind"]): r["at"] for r in conn.execute("SELECT repo, kind, MAX(queued) AS at FROM pc_run GROUP BY repo, kind")}
    live = [{k: r[k] for k in ("repo", "kind", "pc", "state")} for r in pcs.live_runs(conn, now)]
    return {"last": last, "needs": needs, "refused": refused, "called": called, "live": live}


def look(board, now):
    """화면과 API 가 쓰는 한 벌 — `view` 의 답."""
    import pccheck
    import sitecfg
    import tracker
    conn = tracker.connect()
    try:
        seen = runs_seen(conn, now)
    finally:
        conn.close()
    return view(board, repo_rows(), seen, pccheck.KEEPER.view(), now, site=sitecfg.get, busy_load=pcs._setting("pc.busy_load"),
                tower=pcs.tower_sample(board), line=bool(pcs._setting("line.on")))


# ── 판정(순수) ───────────────────────────────────────────────────────────────

def needs_gap(needs, probe):
    """점검의 답(`pcagent.probe`)으로 본 필요한 것 → `(없는 것, 답이 말하지 않는 것)`. 견주기는 PC 쪽 거절과 같은 함수다."""
    if not needs:
        return [], []
    if not isinstance(probe, dict):
        return [], list(needs)
    live = probe.get("live") if isinstance(probe.get("live"), dict) else None
    ver = re.match(r"(\d+)\.(\d+)", str(probe.get("python") or ""))
    known, blind = [], []
    for n in needs:
        head = re.split(r"[>=]", n, maxsplit=1)[0]
        ok = bool(ver) if head == "python" else "java" in probe if head == "java" else "git" in probe if n == "git" else (
            live is not None and (head in ("node", "playwright", "playwright-chromium") or n in _KNOWN))
        (known if ok else blind).append(n)
    tools = {**(live or {}), "java": probe.get("java")}
    where = {"git": probe.get("git"), "openssl": tools.get("openssl"), "node": (tools.get("node") or {}).get("path")}
    miss = pcagent.needs_missing(known, version=(int(ver[1]), int(ver[2])) if ver else (0, 0), which=where.get,
                                 find_spec=lambda _n: None, tools=tools) if known else []
    return miss, blind


def needs_text(needs):
    """필요한 것의 선언 낱말 → 사람이 읽는 글(`node>=22.0` 은 「node 22.0 이상」)."""
    return ", ".join(re.sub(r"^([^>]+)>=(.+)$", r"\1 \2 이상", n) for n in needs)


def _stamp(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))


def gap(key, kind, spec, p, seen, check, site, *, line=False, gate=False):
    """그 종류가 이 PC 로 못 가는 까닭과 아직 모르는 것 → `(까닭, 모르는 것)`. 둘 다 빈 글이면 간다."""
    if p["ssh"] == "local":
        return ("" if spec.get("tower", True) else "관제소 PC 에서는 안 돌리는 일이다"), ""
    why = pcrun.remote_blocker({"sync": spec.get("sync") or (), "env": spec.get("env") or {}}, key, site)
    if why:
        return why, ""
    if not p["slots"]:
        return "실행 자리가 0 이다", ""
    if p["slots"] == 1 and not line and not gate:        # `pcrun.free_for` — 자리 하나는 늘 머지 몫이다. 한 줄이 켜지면 자리 수를 안 본다
        return MERGE_ONLY, ""
    version = (p.get("sample") or {}).get("version")
    if line and version is not None and version < pcs.LINE_AGENT_MIN:
        return f"PC 쪽 프로그램 판이 낮아 한 줄의 시험을 안 받는다({version} < {pcs.LINE_AGENT_MIN}) — 다시 복사한다", ""
    env, missing = pcrun.resolve_env(spec.get("env") or {}, site("pcrun.env", {}), p["name"])
    if missing:
        return pcrun.env_gap(p["name"], missing), ""
    total = (p.get("sample") or {}).get("mem_total")
    if total and (total >> 20) - spec["mem_mb"] < pcagent.MEM_FLOOR_MB:
        return f"메모리가 모자란다 — {spec['mem_mb'] / 1024:.0f} GiB 를 쓰는 일인데 이 PC 는 모두 {total / (1 << 30):.0f} GiB 다", ""
    check = check or {}
    miss, blind = needs_gap(spec.get("needs") or (), check.get("probe"))
    if "JAVA_HOME" in env:                                   # 점검은 PATH 의 java 를 봤다 — 이 종류는 다른 java 를 쓴다
        moved = [n for n in miss if n.startswith("java")]
        miss, blind = [n for n in miss if n not in moved], blind + moved
    # 거절과 점검과 실행 가운데 나중 것이 이긴다 — 깔고 다시 점검했는데 옛 거절이 남거나, 지워진 씨앗을 옛 실행이 덮으면 둘 다 거짓이다
    ran = next((r["started"] for r in seen["last"] if (r["pc"], r["repo"], r["kind"]) == (p["name"], key, kind)), "")
    looked = _stamp(check["at"]) if check.get("at") and isinstance(check.get("probe"), dict) else ""
    if miss and looked > ran:
        return f"그 PC 에 없는 것: {needs_text(miss)} — 깐 뒤 다시 점검한다", ""
    no = seen["needs"].get((p["name"], key, kind))
    old = f"지난번에 PC 가 거절했다({no['at'][5:16].replace('T', ' ')}) — 없는 것: {needs_text([no['what']]) or '적히지 않았다'}" if no and no["at"] > ran else ""
    if old and no["at"] >= looked:
        return old, ""
    seed = (check.get("seeds") or {}).get(key)
    if seed in ("none", "foreign") and looked > ran:
        return f"저장소 씨앗이 없다 — 그 저장소에서 bin/pc seed {p['name']} 를 한 번 친다", ""
    only = MERGE_ONLY if p["slots"] == 1 and not line else ""
    if ran and not old:                                       # 돌아 본 적이 있으면 점검이 못 본 것도 있는 것이다
        return "", only
    if not looked:
        return "", only or "아직 점검하지 못했다"
    return "", " · ".join(t for t in (only, f"확인 못 한 것: {needs_text(blind)}" + (f"({old})" if old else "") if blind else "") if t)


def view(board, rows, seen, checks, now, *, site, busy_load=0, tower=None, line=False):
    """`look` 의 순수 몫 — JSON 으로 그대로 나간다.

    `repos`: 저장소마다 `{"key", "name", "why", "kinds": [{"kind", "to": [PC], "no": [{"pc", "why"}], "maybe": [{"pc", "why"}],
    "shut": [`to` 가운데 지금 안 받는 PC]}], "last"}` ·
    `pcs`: PC 이름마다 `{"go": [{"repo", "kinds"}], "no": [{"repo", "kind", "why"}], "last", "bad": 점검에서 모자란 수(못 가는 일을 더한 것)나 None,
    "ck": 그 가운데 점검의 ✘ 만}` ·
    `idle`: 관제소 PC 가 바쁜데 노는 PC 가 있을 때의 줄들."""
    names = {r["key"]: r["name"] for r in rows}
    per = {p["name"]: {"go": [], "no": [], "last": None, "bad": None} for p in board}
    out = []
    for r in rows:
        kinds = []
        for kind, spec in r["kinds"].items():
            home = r.get("home", "") if kind == r.get("gate_kind") else ""       # 머지 게이트는 집이 본 등록부로 고른다(`pcs._seen_from`)
            row = {"kind": kind, "to": [], "no": [], "maybe": [], "shut": [], "home": home}
            for p in board:
                me, check = per[p["name"]], checks.get(p["name"])
                why, unsure = gap(r["key"], kind, spec, p, seen, check if check and check.get("ssh") == p["ssh"] else None, site,
                                  line=line, gate=r.get("gate", False))
                if why:
                    if home == p["name"]:
                        why += " (머지 게이트는 이 PC 에서 바로 돈다)"
                    if p["ssh"] != "local":              # 관제소 PC 에서 안 도는 것은 못 가는 것이 아니라 그렇게 정한 것이다
                        row["no"].append({"pc": p["name"], "why": why})
                        me["no"].append({"repo": r["name"], "kind": kind, "why": why})
                    continue
                if unsure:
                    row["maybe"].append({"pc": p["name"], "why": unsure})
                row["to"].append(p["name"])
                if not p["takes"]:
                    row["shut"].append(p["name"])
                mine = next((g for g in me["go"] if g["repo"] == r["name"]), None)
                if mine is None:
                    me["go"].append(mine := {"repo": r["name"], "kinds": []})
                mine["kinds"].append(kind + ("(확인 못 함)" if unsure else ""))
            kinds.append(row)
        out.append({"key": r["key"], "name": r["name"], "why": r["why"], "kinds": kinds,
                    "last": next((x for x in seen["last"] if x["repo"] == r["key"]), None)})
    for name, me in per.items():
        got = next((x for x in seen["last"] if x["pc"] == name), None)
        me["last"] = got and {**got, "repo": names.get(got["repo"], got["repo"])}
        check = checks.get(name)
        if check and check.get("at") and check["ssh"] == next(p["ssh"] for p in board if p["name"] == name):
            me["ck"] = sum(1 for ln in check["lines"] if ln.startswith("✘"))
            me["bad"] = me["ck"] + len(me["no"])             # 점검 칸이 세는 것과 같다(`pc_view.check_body`)
    return {"repos": out, "pcs": per, "idle": idle_lines(board, out, per, seen, tower, busy_load, now)}


def _quiet_why(name, repos, seen, now):
    """갈 수 있는 일이 있고 거절도 없는데 노는 PC 의 까닭 — 원장에 산 실행이 있으면 그것을, 없으면 마지막으로 부른 때를 말한다."""
    mine = {(r["key"], k["kind"]): f"{r['name']} {k['kind']}" for r in repos for k in r["kinds"] if name in k["to"]}
    live = [x for x in seen["live"] if (x["repo"], x["kind"]) in mine]
    for x in live:
        if x["state"] == "running":
            return f"이 PC 로도 갈 수 있는 일({mine[x['repo'], x['kind']]})이 {x['pc'] or '관제소 PC'} 에서 이미 돌고 있어서다"
    for x in live:
        return f"이 PC 로도 갈 수 있는 일({mine[x['repo'], x['kind']]})을 지금 보내는 중이거나 차례를 기다린다"
    what = names_text(list(mine.values()))
    at = max((seen["called"].get(k, "") for k in mine), default="")
    if at < _stamp(now - REFUSED_S):
        return f"지난 1시간에 이 PC 로 갈 수 있는 일({what})을 부른 기록이 없다"
    return f"이 PC 로 갈 수 있는 일({what}) 가운데 지금 도는 것이 없다. 마지막으로 부른 때는 {at[11:16]} 이다"


def idle_lines(board, repos, per, seen, tower, busy_load, now):
    """관제소 PC 가 바쁜데 일을 받는 다른 PC 가 놀 때의 줄들 — PC 마다 까닭 한 줄, 여럿이면 머리 한 줄을 앞에 둔다. 바쁨은 PC 카드의 「바쁨」·「과부하」와 같은 잣대다."""
    if not (pcs.overloaded(tower) or pcs.crowded(tower, busy_load)):
        return []
    load = (tower or {}).get("load5_core")
    head = "관제소 PC 는 바쁜데" + (f"(5분 부하 코어당 {load:.2f})" if load is not None else "")
    bare = [r["name"] for r in repos if not r["kinds"] and not r["why"]]
    declared, refused = any(r["kinds"] for r in repos), seen["refused"]
    out = []
    for p in board:
        if p["ssh"] == "local" or not p["takes"] or p.get("runs") or p.get("waits"):
            continue
        me = per[p["name"]]
        if not repos:
            why = "등록한 저장소가 없다"
        elif not declared:
            unread = [r["name"] for r in repos if r["why"]]
            why = "PC 로 보낼 일을 정한 저장소가 하나도 없어서다" if not unread else f"보낼 일을 읽은 저장소가 없어서다({names_text(unread)} 의 선언을 못 읽었다)"
        elif not me["go"]:
            first = me["no"][0] if me["no"] else None
            why = "정해 둔 일이 이 PC 로는 못 가서다" + (f"({first['repo']} {first['kind']}: {first['why']})" if first else "")
        elif refused.get(p["name"]):
            word, n = max(refused[p["name"]].items(), key=lambda kv: kv[1])
            why = f"지난 1시간에 {sum(refused[p['name']].values())}번 보내려다 못 보냈다({word}" + (f" {n}번)" if len(refused[p["name"]]) > 1 else ")")
        else:
            why = _quiet_why(p["name"], repos, seen, now)
        out.append((p["name"], why))
    if len(out) == 1:
        out = [f"{head} {out[0][0]} 에서는 도는 일이 없다 — {out[0][1]}"]
    elif out:
        out = [f"{head} 일을 받는 PC {len(out)}대에서는 도는 일이 없다"] + [f"{name} — {why}" for name, why in out]
    if out and declared and bare:
        out.append(f"{names_text(bare)} 쪽 일은 정해 둔 것이 없어 관제소 PC 에서만 돈다")
    return out


def names_text(names, keep=3):
    return ", ".join(names[:keep]) + (f" 외 {len(names) - keep}곳" if len(names) > keep else "")


# ── 글 ───────────────────────────────────────────────────────────────────────

def last_text(last, now, repo=True):
    """마지막으로 받은 일 한 줄 — `저장소 종류 · #이슈 · 때`. 받은 적이 없으면 그렇다고 한다."""
    if not last:
        return "아직 없다"
    at = last["started"]
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    when = at[11:16] if at[:10] == day else at[5:16].replace("T", " ")
    bits = [f"{last['repo']} {last['kind']}" if repo else f"{last['pc']} 에서 {last['kind']}", f"#{last['issue_id']}" if last.get("issue_id") else "",
            when + (" 부터 도는 중" if last["state"] == "running" else "")]
    return " · ".join(b for b in bits if b)


def to_text(k):
    """종류 하나가 갈 PC 들 — 지금 안 받는 PC 는 그렇다고 적는다(까닭은 PC 의 줄이 말한다)."""
    to = ", ".join(pc + ("(지금 안 받는다)" if pc in k["shut"] else "") for pc in k["to"]) or "갈 PC 가 없다"
    return to + (f" (머지 게이트는 {k['home']} 에서 고른다 — 관제소 PC 로는 안 간다)" if k.get("home") else "")


def go_text(me):
    return " · ".join(f"{g['repo']} {', '.join(g['kinds'])}" for g in me["go"]) or "없다"


def pc_lines(name, v, now):
    """`bin/pc list` 의 PC 한 대 아래 줄들."""
    me = v["pcs"].get(name)
    if me is None:
        return []
    out = [f"  갈 수 있는 일: {go_text(me)}", f"  마지막으로 받은 일: {last_text(me['last'], now)}"]
    out += [f"  못 가는 일: {n['repo']} {n['kind']} — {n['why']}" for n in me["no"]]
    if me.get("ck"):                                          # 못 가는 일은 위 줄이 이미 말했다
        out.append(f"  점검에서 모자란 것 {me['ck']} — bin/pc check {name}")
    return out


def repo_lines(v, base):
    """`bin/pc list` 끝의 「저장소마다」 줄들. `base` 는 관제소 주소다."""
    if not v["repos"]:
        return ["", "등록한 저장소가 없다 — PC 로 보낼 일은 저장소가 정한다"]
    out = ["", "저장소마다 PC 로 갈 일"]
    for r in v["repos"]:
        if r["why"]:
            out.append(f"  {r['key']}  선언을 못 읽어 모른다 — {r['why']}")
        elif not r["kinds"]:
            out.append(f"  {r['key']}  {UNDECLARED} — 정하는 이슈: {base.rstrip('/')}{todo_path(r['key'])}")
        else:
            out.append(f"  {r['key']}  " + " · ".join(f"{k['kind']} → {to_text(k)}" for k in r["kinds"]))
    return out


def prompt_hint(board, line=False):
    """종류를 선언하지 않은 저장소의 발사문에 싣는 절 — 놀고 있는 다른 PC 가 없으면 빈 글. `line` 은 한 줄(설정 `line.on`)이 켜졌나다 —
    꺼져 있으면 세션 몫의 빈 자리(`pcrun.free_for`)가 있어야 한다. 위치 글자는 자리표시자다(실행기가 채운다)."""
    idle = [p["name"] for p in board or () if p.get("ssh", "") != "local" and p.get("takes") and p.get("free")
            and (line or pcrun.free_for(p, "session", p.get("runs") or []))]
    if not idle:
        return ""
    return ("\n## 쓸 수 있는 PC\n\n"
            f"일을 받을 수 있는 PC 가 있다({names_text(idle)}). {UNDECLARED}. 그래서 무거운 실행도 이 자리에서 돈다. "
            f"`{repos.DEFAULT_MANIFEST}` 에 `[pcrun.kinds.<종류>]` 를 선언하면 `{{wd_bin}}/pc-run <종류>` 로 보낼 수 있다"
            "(칸은 `{wd_dir}/docs/deploy.md` 「무거운 실행 보내기」).\n")


def todo(name):
    """선언하는 이슈의 채운 글 — 새 이슈 판이 연다. 무엇을 보낼지는 그 저장소를 읽은 세션이 고르고 사람이 머지에서 본다."""
    return {"id": TODO_ID, "title": f"{name} 의 무거운 일을 등록한 PC 로 보낼 수 있게 선언한다", "body": (
        "등록한 PC 가 있어도 이 저장소에는 PC 로 보낼 일이 정해져 있지 않아 모든 일이 관제소 PC 에서 돈다.\n\n"
        "## 할 일\n"
        "1. 이 저장소에서 몇 분 넘게 코어를 쓰는 명령(전체 시험, 빌드)을 찾아 걸린 시간과 메모리를 잰다.\n"
        "2. 다른 PC 에서 돌려도 되는 것만 고른다. 이 PC 의 파일이나 서비스에 기대는 것, 바깥을 바꾸는 것은 빼고 까닭을 적는다.\n"
        f"3. `{repos.DEFAULT_MANIFEST}` 에 종류마다 `[pcrun.kinds.<종류>]` 를 선언한다. 칸은 `cmd`(명령), `mem_mb`(메모리 상한), `needs`(PC 에 있어야 하는 것)이고 "
        "뜻은 관제소 디렉터리의 `docs/deploy.md` 「무거운 실행 보내기」에 있다.\n"
        "4. 저장소 안에서 관제소의 `bin/pc check <PC>` 로 모자란 것을 보고, `bin/pc seed <PC>` 로 씨앗을 심는다.\n"
        "5. `bin/pc-run <종류>` 로 실제로 한 번 돌려 그 PC 에서 끝나는지 본다.\n\n"
        "## 기대하는 결과\n"
        "설정 › PC 의 「저장소마다 PC 로 갈 일」에 이 저장소의 종류와 갈 수 있는 PC 가 보인다. 보낼 만한 일이 없으면 까닭을 적고 닫는다.")}
