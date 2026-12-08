"""repo_state — 저장소 판정(이슈 #20028): 등록된 저장소마다 세션·머지·push·배포·코드 가운데 무엇이 되고, 안 되면 왜이고
무엇을 하면 되는가. 저장소 화면, 저장소 고르기, 띄우기 줄이 이 판정 하나를 같이 쓴다(결정 5).

`collect` 가 DB 와 파일에서 재료를 한 번에 모으고 `judge` 가 그 재료만으로 정한다. 결정 번호와 8.n절은
`specs/2026-12-07-repos-screen-mockups/decisions.md`, 낱말은 같은 폴더의 `work/app.js` 가 정본이다.

불변식:
- git 을 부르지 않고 DB 에 쓰지 않는다(결정 62). 파일은 묶인 폴더가 있는지와 `.claude.json` 을 보고, 머지가 멈췄을 때만 머지 큐가
  보는 세션 등록부와 대화 기록도 읽는다. 선언은 마지막 점검이 남긴 사본이다.
- 멈춘 머지를 세션이 고치고 있는지는 여기서 짐작하지 않는다. 머지 큐의 판정(`merge_queue.repair_map`)을 그대로 쓴다 — 5분마다 쓰는
  세션 상태 파일로 재면 방금 뜬 수리 세션을 놓쳐 「사람이 봐야 한다」고 한다.
- `judge` 는 순수 함수다 — DB 도 파일도 열지 않고 재료를 바꾸지 않는다.
- 되는 일은 `manifest_ok` 가 아니라 `repos.spec_of` 가 명세를 내는지로 정한다(결정 59) — 사이트 설정 덮기 오류는 선언이
  정상이어도 머지와 코드 보기를 막는다. 세션은 명세를 안 본다(`repos.launch_cwd`): 선언이 깨져도 뜬다.
- 머지 정지는 이 프로세스의 지연 사전(`config.MERGE_REPOS`)이 아니라 등록 표의 키로 묻는다. 다른 프로세스(배치)가 점검해
  되살린 저장소가 사전에 아직 없으면 정지를 놓쳐 「작업 가능」이라고 하게 된다.
- 머지 큐 쪽 모듈과 `batch` 는 함수 안에서 싣는다 — 이슈 화면이 이 모듈을 부르면 순환이 된다.
- 특정 저장소 키나 개인 경로를 적지 않는다(새 핵심 파일 그물).
"""
import datetime as _dt
import os
import re
import shlex

import config
import repo_jobs
import repos
import tracker

RECENT_DAYS = 30                                  # 머지 줄의 「최근 30일 n건」
_WEIGHT = {"bad": 0, "fix": 1, "wait": 2}         # 무거운 차례(결정 35) — 같은 무게는 세션, 머지, push 순 그대로
_STATE = {"bad": "nolaunch", "fix": "fix", "wait": "wait"}
# 멈춘 머지를 고치는 일이 저절로 이어지는 상태(`merge_queue.repair_state` 의 키) → (지금, 그다음)
_REPAIR_WAIT = {
    "repairing": ("세션이 고치고 있다", "고친 요청이 통과하면 저절로 다시 돈다."),
    "repair_wait": ("고치는 세션이 다른 머지를 기다린다", "그 머지가 끝나면 관제소가 세션을 깨워 이어 고친다."),
    "repair_held": ("고칠 세션이 앞 세션이 끝나기를 기다린다", "앞 세션이 끝나면 관제소가 고칠 세션을 띄운다."),
}
_NOT_USED = ("none", "없음", "이 저장소는 쓰지 않는다")
_OFF = ("none", "꺼짐", "꺼져 있다")
_HALT_AT_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d")   # 정지 글 머리의 시각(`merge_worker._set_halt`)
_HOURS_RE = re.compile(r"([^:/]+) (\d\d:00(?: · \d\d:00)*)")   # 「평일 07:00 · 12:00」 — 요일 묶음 하나, 모두 정각


# ------------------------------------------------------------------ 재료 모으기

def _declared_push(text):
    """선언 원문의 push 방식 — `{"how", "job", "after_merge"}`, 안 쓰면 `{}`, 읽을 수 없으면 None. 깨진 선언도 푼다:
    배치 push 는 선언을 안 보고 도므로 깨졌어도 「막힘」이 아니다(8.4절)."""
    m = repos.loose_manifest(text)
    if m is None:
        return None
    p = m.get("push")
    if p is None:
        return {}
    how = p.get("how") if isinstance(p, dict) else None
    if how == "none":
        return {}
    if how == "direct":
        return {"how": how, "job": "", "after_merge": bool(p.get("after_merge"))}
    if how == "batch" and isinstance(p.get("job"), str) and p["job"]:
        return {"how": how, "job": p["job"], "after_merge": False}
    return None


def _tasks(key, manifest, states, when_text, ahead):
    """선언 작업(`[[jobs]]`·`[[on.merge]]`·`[[on.push]]`)과 배치 행의 켜짐. 주기의 시각은 행의 스케줄이 이긴다 — 심은 뒤
    스케줄은 배치 화면 몫이다(`batch.sync_repo_jobs`). 행이 아직 없으면 꺼진 것이다. 앞으로의 모습을 재는 중이면(`ahead`) 그것을
    「꺼진 채 생긴다」고 말한다(`born`, 결정 17)."""
    out = []
    for t in repo_jobs.tasks_of(manifest):
        st = states.get(repo_jobs.job_key(key, t.key)) or {}
        when = {"merge": "머지 뒤", "push": "push 뒤"}.get(t.trigger) or (
            _days(st.get("when") or when_text(t.when)) or "시각 없음")
        out.append({"when": when, "on": bool(st.get("enabled")), "born": ahead and not st, "name": t.name, "action": t.action,
                    "run": t.run, "prompt": t.prompt})
    return out


def _repairs(conn, metas, now):
    """멈춘 저장소 → 그 정지를 풀 수리의 상태. 정지를 건 이슈가 그 줄에 올린 실패마다 머지 큐의 판정(`merge_queue.repair_state`)을
    보고, 기다리면 되는 것이 하나라도 있으면 그것을, 없으면 가장 새것을 낸다 — 정지 기록의 요청은 처음 실패한 것 그대로라 다시
    올려 또 실패하면 수리 세션은 뒤 요청에 붙는다. 저절로 안 풀리는 기다림에는 `stuck` 이 붙는다(`_settle`)."""
    import merge_queue
    import merge_worker
    halted = {k: (m or {}).get("issue") for k, m in metas.items()}
    metas = {k: m for k, m in metas.items() if m}
    if not metas:
        return {}
    rows = tracker.merge_reqs(conn)                # 새것부터. 해소·재등록·기다리는 요청을 알려면 다 있어야 한다
    states, out = merge_queue.repair_map(conn, rows, now), {}
    sweeps = merge_worker.held_sweeper(rows, now=now)
    for key, m in metas.items():
        got = [_settle(conn, m["issue"], states[r["id"]], rows, halted, sweeps(r)) for r in rows
               if r["state"] == "failed" and r["issue_id"] == m["issue"] and r["id"] >= m["row"]
               and merge_queue._repo_of(r) == key]
        out[key] = next((x for x in got if x["key"] in _REPAIR_WAIT and not x.get("stuck")), None) or next(
            (x for x in got if x["key"] in merge_queue.OPEN_FAIL_KEYS), None) or (got[0] if got else {"key": "failed"})
    return out


def _settle(conn, issue, rep, rows, halted, swept):
    """머지 큐의 수리 판정(`rep`)에 「저절로 풀리나」를 더한다 — 안 풀리는 기다림에는 `stuck` 이 붙는다.

    `repair_wait` 는 기다리는 머지가 승인 전이거나 그 줄이 남의 정지(`halted`: 멈춘 저장소 → 정지를 건 이슈)에 막혔을 때다.
    `repair_held` 는 막은 세션이 답을 기다리거나 사람이 터미널에서 띄워 쉴 때, 그리고 일하는 세션이 없는데 스윕이 그 보류를 더 집지
    않을 때다(`swept` 가 거짓, `stuck` 은 `"unswept"`). 쉬는 관제소 세션은 스윕이 멈추고 수리를 띄운다(`sessguard.clear_for_launch`).
    수리 세션이 없거나 끝났어도(`failed`·`repair_over`) 이 이슈의 다른 세션이 일하고 있으면 고치는 중이다 — 수리 발사가 실패하면
    머지 큐가 사람에게 이슈에서 세션을 띄우라고 한다. 세션을 못 읽으면 모르는 것이다."""
    import merge_queue
    import sessguard
    if rep["key"] == "repair_wait":
        t = next(r for r in rows if r["id"] == rep["wait"])
        lane = merge_queue._repo_of(t)
        return dict(rep, stuck=t["state"] == "waiting" or (
            t["state"] != "running" and lane in halted and halted[lane] != t["issue_id"]))
    if rep.get("unread") or rep["key"] not in ("repair_held", "repair_over", "failed"):
        return rep
    try:
        live = sessguard.live_bound(conn, issue, sessguard.registry_rows())
    except sessguard.RegistryError:
        return {"key": "failed", "unread": True}
    works = any(x["status"] not in ("idle", "waiting") for x in live)
    if rep["key"] != "repair_held":
        return {"key": "repairing"} if works else rep
    owned = tracker.owned_bg_ids(conn)
    if any(x["status"] == "waiting" or x["status"] == "idle" and x["bg"] not in owned for x in live):
        return dict(rep, stuck=True)
    return dict(rep, stuck="" if works or swept else "unswept")


def collect(conn, *, pairs=None, claude_json=None, now=None):
    """`judge` 의 재료 한 벌. `claude_json` 은 `.claude.json` 자리(없으면 기본 자리). `pairs` 는 `repos.pairs` 꼴의 등록 전부다 — 안
    주면 지금 등록을 읽고, 더하기·묶기·켜기·끄기의 확인 화면은 그것을 마친 모습을 준다(`repo_add`). 아직 안 적은 저장소도 같은
    판정을 받는다."""
    import batch
    import merge_queue
    import merge_worker
    now = now or _dt.datetime.now().replace(microsecond=0)
    ahead = pairs is not None
    pairs = pairs if ahead else repos.pairs(conn)
    names = repos.display_names([(row, repos.declared_label(er)) for row, er in pairs])
    states = batch.job_states(conn)
    items, jobs = {}, {k for k in batch.CATALOG if batch.push_owner_path(k)}
    for row, er in pairs:
        key, er = row["key"], er or {}
        path = os.path.expanduser((er.get("local_path") or "").strip())
        spec, why = repos.spec_of(row, er, config._repo_overrides(key))
        absent = repos.manifest_absent(er)             # 선언이 없다 — 깨짐이 아니라 게이트 없이 돈다(이슈 #20089 작업 5)
        m = repos.validate_manifest(er["manifest_text"], base=row["base"])[0] if spec and not absent else None
        loose = {} if absent else repos.loose_manifest(er.get("manifest_text"))
        push = {} if absent else _declared_push(er.get("manifest_text"))
        if push and push["job"]:
            jobs.add(push["job"])
        items[key] = {
            "name": names[key], "github": row["github"] or "", "base": row["base"], "enabled": bool(row["enabled"]),
            "manifest": row.get("manifest_path") or repos.DEFAULT_MANIFEST,
            "team": bool(row.get("team")), "redirect": row.get("merge_redirect") or "",
            "path": path, "exists": bool(path) and os.path.isdir(path), "real": os.path.realpath(path) if path else "",
            "trusted": bool(path) and repos.trusted(path, claude_json),
            "probed_at": er.get("reported_at") or "", "spec": spec, "why": why, "push": push,
            "manifest_ok": bool(er.get("manifest_ok")), "absent": absent, "sha": er.get("manifest_sha") or "",
            "deploy": None if loose is None else "deploy" in loose,
            "tasks": _tasks(key, m, states["key"], batch.when_text, ahead) if m else []}
    owners = {j: batch.push_owner_path(j) for j in jobs}
    halts = merge_queue._halts(conn, items)
    metas = {k: merge_worker._halt_meta(conn, k) for k in halts}
    live = tracker.merge_reqs_live(conn)
    return {
        "now": now, "home": os.path.expanduser("~"), "repos": items, "default": repos.repo_key_for(conn),
        "auto": tracker.setting_get(conn, merge_worker.auto_key(), "1") == "1",
        # 아래 넷은 `merge_rows` 의 `facts` 꼴이다 — `repair_row`·`_unc_in` 이 그대로 읽는다.
        "halts": halts, "halt_meta": metas, "rows": live, "uncertain": merge_queue.uncertain_map(conn, live),
        "repairs": _repairs(conn, metas, now),
        "merged": tracker.merge_counts(conn, (now - _dt.timedelta(days=RECENT_DAYS)).isoformat()),
        "jobs": {j: {"known": j in batch.CATALOG, "made": j in states["catalog"],
                     "enabled": bool((states["catalog"].get(j) or {}).get("enabled")),
                     "when": _days((states["catalog"].get(j) or {}).get("when") or ""),
                     "path": owners[j], "real": os.path.realpath(os.path.expanduser(owners[j])) if owners[j] else ""}
                 for j in sorted(jobs)},
        "open": tracker.open_tag_counts(conn, [repos.REPO_TAG_PREFIX + k for k in items]),
        # 저장소를 안 고른 이슈(결정 23) — 전체 기본으로 오는 열린 이슈 수와 프로젝트마다의 기본(`repos.project_defaults`).
        "unpicked": repos.unpicked_open(conn), "projects": repos.project_defaults(conn),
    }


# ------------------------------------------------------------------ 글 도우미

def josa(word, a, b):
    """이름 뒤 조사 — 받침이 있으면 `a`, 없으면 `b`. 끝이 영문·숫자면 소리로 가르고 한 칸 띈다. 소리 없는 끝 e 는 앞 글자를
    본다(「home 으로」). 「로」는 ㄹ 받침 뒤에도 그대로다(「서울로」)."""
    c, ro = re.sub(r"(?<=[lmn])e$", "", word.lower())[-1:] or " ", b == "로"
    if "가" <= c <= "힣":
        tail = (ord(c) - 0xAC00) % 28
        return word + (b if not tail or ro and tail == 8 else a)
    return f"{word} " + (a if c in ("mn036" if ro else "lmnr013678") else b)


def _days(text):
    """`batch._sched_summary` 글의 요일을 짧게 — 「매주 월·화·수·목·금」은 「평일」, 「매주 토·일」은 「주말」."""
    return text.replace("매주 월·화·수·목·금", "평일").replace("매주 토·일", "주말")


def _batch_text(when):
    """「평일 07 · 12 · 18시에 배치로」. 정각이 아닌 시각이 섞이면 시각을 그대로 둔다."""
    m = _HOURS_RE.fullmatch(when)
    if m:
        return f"{m.group(1)} {m.group(2).replace(':00', '')}시에 배치로"
    return f"{when} 에 배치로"


def _short(path, home):
    return "~" + path[len(home):] if path == home or path.startswith(home.rstrip("/") + "/") else path


def _shell(path, shown):
    """셸에 칠 경로 — 따옴표가 필요 없으면 `~` 꼴을 쓴다(따옴표 안의 `~` 는 안 풀린다)."""
    return shown if re.fullmatch(r"[\w@%+=:,./~-]+", shown) else shlex.quote(path)


def _cap(t, href=""):
    s, cell, text = t
    return {"s": s, "cell": cell, "text": text, "href": href}


def _fix(kind, title, lines, *, raw="", cmd="", code="", go=None, pick=False, todo=None):
    """손볼 것 하나. `cmd` 는 PC 에서 칠 명령, `code` 는 그대로 옮겨 적을 글(선언 파일 꼴 등)이다."""
    return {"kind": kind, "title": title, "lines": lines, "raw": raw, "cmd": cmd, "code": code, "go": go, "pick": pick,
            "todo": todo}


def _todo(fid, r, what, body, *, pc=False):
    """손볼 것을 이슈로 담을 때의 글(결정 38). `pc` 는 사람이 PC 에서 할 일인가 — 세션을 못 띄우는 저장소면 늘 그렇다."""
    return {"id": fid, "title": f"{r['name']} {what}", "body": body, "pc": pc or not _can_launch(r)}


def _can_launch(r):
    return r["enabled"] and r["exists"] and r["trusted"]


# ------------------------------------------------------------------ 갈래마다의 판정 — 저마다 (되는 일, [(손볼 것, 낱말, 꼬리)])

NO_LAUNCH = "세션 못 띄움"


def _session(r, shown):
    if not r["enabled"]:
        return _OFF, []
    if not r["path"]:
        return ("bad", "안 됨", "이 PC 에 묶은 폴더가 없다"), [(_fix(
            "bad", "이 PC 에 묶은 폴더가 없다",
            ["등록은 됐지만 어느 폴더에서 일할지 모른다.",
             "이미 내려받은 폴더가 있으면 여기서 고른다. 없으면 PC 에서 먼저 내려받는다."],
            pick=True), NO_LAUNCH, "묶은 폴더 없음")]
    if not r["exists"]:
        return ("bad", "안 됨", "폴더가 없다"), [(_fix(
            "bad", "폴더가 없다",
            [f"{shown} 가 지금 이 PC 에 없다. 세션도 머지도 이 폴더에서 돈다.",
             "PC 에서 폴더를 되살린 뒤 점검한다. 옮겼다면 옮긴 폴더를 고른다."],
            pick=True), NO_LAUNCH, "폴더 없음")]
    if not r["trusted"]:
        cmd = f"cd {_shell(r['path'], shown)} && claude"
        return ("bad", "안 됨", "폴더 신뢰가 없다"), [(_fix(
            "bad", "세션을 못 띄운다",
            ["Claude 가 이 폴더를 믿는다는 확인을 아직 받지 않았다.",
             "PC 에서만 풀 수 있다. 아래 명령을 한 번 실행해 신뢰를 고른 뒤 「점검 다시」를 누른다."],
            cmd=cmd, todo=_todo("trust", r, "폴더 신뢰하기", f"PC 에서 한 번 실행하고 신뢰를 고른다.\n\n{cmd}", pc=True)),
            NO_LAUNCH, "폴더 신뢰 없음")]
    return ("ok", "됨", f"{shown} 에서 뜬다"), []


def _stop(r):
    """머지·push·배포·코드가 한꺼번에 서는 까닭 하나 — 없으면 None."""
    if not r["enabled"]:
        return _OFF
    if not r["path"]:
        return "bad", "안 됨", "폴더를 묶어야 안다"
    if not r["exists"]:
        return "bad", "안 됨", "폴더가 없다"
    if r["spec"] is None:
        if repos.is_override_error(r["why"]):
            return "bad", "막힘", "사이트 설정이 틀려 막혔다"
        return "bad", "막힘", "선언 파일이 깨져 막혔다" if r["probed_at"] else "아직 점검하지 않았다"
    return None


def _blocked(key, r, push_stopped, batch_runs):
    """명세를 못 만든 저장소의 손볼 것 — 선언 깨짐, 사이트 설정 덮기 오류, 묶고 아직 안 잰 것. 세션은 뜬다."""
    raw = repos.raw_error(r["why"])
    title = "머지 · push · 코드 보기가 막혔다" if push_stopped else "머지 · 코드 보기가 막혔다"
    halted = "잘못된 명령이 돌지 않게 " + ("세웠다. 배치 push 는 그대로 돈다." if batch_runs else "전부 세웠다.")
    if repos.is_override_error(r["why"]):
        how = f"PC 에서 사이트 설정의 [repos.{key}] 절을 고친다."
        return _fix("fix", title, [f"{repos.human_error(raw)}. {halted}", how], raw=raw,
                    todo=_todo("site", r, "사이트 설정 고치기", f"{raw}\n{how}", pc=True)), "사이트 설정 오류"
    if not r["probed_at"]:
        return _fix("fix", title, ["폴더는 묶었지만 선언 파일을 아직 읽지 않았다.", "「점검 다시」를 누른다."]), "아직 점검하지 않았다"
    return _fix("fix", title, [
        f"{repos.human_error(raw)}. {halted}",
        "세션에 맡기면 고친 브랜치까지 만든다. 머지 큐도 막혀 있어 마지막 머지와 push 는 PC 에서 사람이 한다."],
        raw=raw, todo=_todo("decl", r, "선언 파일 고치기", (
            f"{r['manifest']} 검사가 실패한다: {raw}\n"
            f"{r['base']} 에 머지할 브랜치를 만든다. 머지 큐가 막혀 있으니 머지와 push 는 사람에게 넘긴다."))), "선언 파일 깨짐"


NO_GATE_WORD, NO_GATE_TAIL = "게이트 없음", "선언 쓰는 법"


def _no_gate(r):
    """선언이 없는 저장소의 손볼 것(결정 20089.2) — 무엇도 막지 않는다. 게이트 없이 머지하고 있다는 것과 선언 쓰는 법을 보인다."""
    text = repos.min_manifest(r["base"])
    where = f"{r['manifest']} 로 {r['base']} 에"
    return _fix("fix", "머지 전에 도는 시험이 없다", [
        f"선언 파일이 없어 {r['base']} 로 시험(게이트) 없이 머지한다. 세션과 머지는 그대로 된다.",
        f"머지 전에 시험을 돌리려면 아래 다섯 줄을 {where} 올리고 cmd 를 이 저장소의 시험 명령으로 바꾼다. "
        "머지 뒤 원격으로 밀려면 [push] 절에 how = \"direct\", after_merge = true 를 더한다."],
        code=text, todo=_todo("manifest", r, "선언 파일 올리기",
                              f"아래를 {where} 올린다. cmd 는 머지 전에 돌릴 시험 명령이다.\n\n{text.strip()}")), \
        NO_GATE_WORD, NO_GATE_TAIL


def _repair_why(x):
    """저절로 안 풀리는 정지의 `(까닭, 사람이 먼저 할 일)` — `x` 는 `_repairs` 의 값. 할 일이 빈 글이면 실패한 까닭부터 본다."""
    k = x["key"]
    if x.get("unread"):
        return "세션이 고치고 있는지 알 수 없다", ""
    if k == "repair_idle":
        return "고치던 세션이 답을 기다린다" if x.get("ask") else "고치던 세션이 멈춰 있다", "그 세션 대화에서 답하면 이어 고친다."
    if x.get("stuck") == "unswept":
        return "고칠 세션이 저절로 뜨지 않는다", "이슈에서 세션을 띄워 고친다."
    if k == "repair_held":
        return "앞 세션이 사람을 기다려 고칠 세션이 못 뜬다", "앞 세션에 답하거나 그 세션을 끝낸다."
    return {"repair_wait": "고치는 세션이 기다리는 머지도 멈춰 있다", "repair_over": "고치던 세션이 다시 올리지 않고 끝났다",
            "superseded": "실패한 브랜치는 이미 머지됐다", "landed": "실패한 브랜치는 이미 머지됐다",
            "reregistered": "다시 올린 요청이 저절로 돌지 않는다"}.get(k, "고친 요청이 아직 없다"), ""


def _merge(key, r, facts):
    """명세가 선 저장소의 머지(8.6절). 정지, 확인 불가 순이고 둘이 겹치면 둘 다 낸다."""
    import merge_rows
    import merge_worker
    lane, human = f"/merge#lane-{key}", "사람이 봐야 한다 · 세션은 뜬다"
    caps, out = [], []
    unc = merge_rows._unc_in(facts, key)            # 하나라도 있으면 줄 전체가 사람을 기다린다 — 고친 요청도 저절로 안 돈다
    if facts["halts"].get(key):
        meta = facts["halt_meta"].get(key)
        rep = merge_rows.repair_row(facts, key)
        at = _HALT_AT_RE.match(str(facts["halts"][key]))
        when = merge_rows._when(at.group(0), facts["now"]) if at else ""
        head = f"시험이 실패해 {when + ' 에 ' if when else ''}머지를 멈췄고, "
        wait = why = todo = ""
        then = "통과하면 저절로 다시 돈다."
        if not meta:
            why = "멈춘 까닭의 기록이 없다"
            head = "머지가 멈췄는데 "
        elif rep is not None and unc:
            why = "고친 요청도 확인을 기다린다"
        elif rep is not None:
            wait = "고친 요청을 지금 시험하고 있다" if rep["state"] == "running" else "고친 요청이 차례를 기다린다"
        elif meta["reds"] >= merge_worker.REPAIR_RED_LIMIT:
            why = "세 번 이어 실패해 더 고치지 않는다"
        elif (x := facts["repairs"][key])["key"] not in _REPAIR_WAIT or x.get("stuck"):
            why, todo = _repair_why(x)
        elif unc:
            why = "고친 요청이 와도 확인하기 전에는 돌지 않는다"
        else:
            wait, then = _REPAIR_WAIT[x["key"]]
        if wait:
            rest = sum(1 for x in facts["rows"] if x["state"] == "approved" and merge_rows._repo(x) == key
                       and (rep is None or x["id"] != rep["id"]))
            caps.append(("wait", "고치는 중", wait))
            out.append((_fix("wait", "기다리면 된다", [
                f"{head}{wait}. {then}",
                "새 일은 평소처럼 맡겨도 된다."
                + (f" 다른 머지 {rest}건이 {'이 시험을 ' if rep is not None else ''}기다린다." if rest else "")],
                go=("시험이 어디까지 갔나 보기" if rep is not None else "실패 기록 보기", lane)),
                "머지 고치는 중", "기다리면 된다 · 세션은 뜬다"))
        else:
            caps.append(("bad", "멈춤", why))
            out.append((_fix("fix", "사람이 봐야 다시 돈다", [
                f"{head}{why}.", f"{todo} 실패한 까닭이 풀렸으면 머지 큐에서 정지를 푼다." if todo
                else "실패한 까닭을 보고, 풀렸으면 그 화면에서 정지를 푼다."],
                go=("실패 기록 보고 정지 풀기", lane)), "머지 멈춤", human))
    if unc:
        caps.append(("bad", "확인", "끝났는지 모른다"))
        out.append((_fix("fix", "머지가 끝났는지 모른다", [
            "머지하던 프로그램이 도중에 멈췄다. 확인하기 전에는 다음 머지를 하지 않는다.",
            "머지가 됐는지 보고 그 화면에서 푼다."], go=("확인하고 풀기", lane)), "머지 확인 필요", human))
    if caps:
        return next((c for c in caps if c[0] == "bad"), caps[0]), out
    if r["redirect"]:
        return ("none", "딴 곳", f"여기서 안 받는다 — {r['redirect']}"), []
    total, recent = facts["merged"].get(key, (0, 0))
    if not total:
        return ("wait", "처음", "아직 해 본 적 없다"), []
    return ("ok", "됨", f"최근 {RECENT_DAYS}일 {recent}건" if facts["auto"] else "사람이 승인하면 머지한다"), []


def _push_job(r, facts):
    """이 저장소의 배치 push 잡 → `(잡 키, 상태, 남의 것인가)`. 배치가 아니면 `("", {}, False)`.

    선언에서 push 방식을 못 읽었으면(문법 오류 등) 이 폴더를 미는 잡(`push_path`)이 있는지로 안다 — 그 잡은 선언을 안 본다."""
    p, jobs = r["push"], facts["jobs"]
    job = (p or {}).get("job") or ""
    if p is None and r["real"]:
        job = next((k for k, j in jobs.items() if j["real"] == r["real"]), "")
    if not job:
        return "", {}, False
    j = jobs[job]
    return job, j, bool(j["real"]) and j["real"] != r["real"]


def _push(key, r, facts, stop):
    """push 줄(8.5절). 배치 push 는 저장소 행이 아니라 잡이 도는 것이라 선언이 깨지거나 저장소를 꺼도 돈다 — 전체 기본
    저장소를 끈 때만 배치 세션이 뜰 자리가 없어 함께 선다(8.4절). 폴더가 없으면 잡도 할 일이 없다."""
    p = r["push"]
    if p == {} and (r["path"] or not r["enabled"]):
        return _NOT_USED, []
    job, j, foreign = _push_job(r, facts)
    if stop and not (job and not foreign and r["exists"] and (r["enabled"] or key != facts["default"])):
        return stop, []
    if not job:
        return (("ok", "바로", "머지 뒤 바로") if p["after_merge"] else ("ok", "손으로", "머지 큐에서 손으로 민다")), []
    if foreign:
        owner = next((o["name"] for o in facts["repos"].values() if o["real"] == j["real"]), "")
        whose = f"{owner} 원본을" if owner else f"다른 폴더({_short(j['path'], facts['home'])})를"
        # 임자가 없으면 폴더가 어긋난 것이다 — 선언을 바꾸면 배치 게이트를 건너뛴다
        how = ("선언의 push 를 「머지 뒤 바로」로 바꾼다." if owner else
               f"PC 에서 배치 작업 {job} 의 폴더 설정을 이 저장소의 폴더({_short(r['path'], facts['home'])})에 맞춘다. 선언은 그대로 둔다.")
        todo = (_todo("push", r, "선언의 push 고치기", (
            f"{r['manifest']} 의 [push] 를 how = \"direct\", after_merge = true 로 바꾼다.\n"
            f"지금은 배치 작업 {josa(job, '으로', '로')} 적혀 있고, 그 작업은 {whose} 민다.")) if owner else
                _todo("job", r, "배치 작업 폴더 맞추기", how, pc=True))
        return ("bad", "안 됨", "이 저장소를 밀지 않는다"), [(_fix(
            "fix", "머지한 코드가 GitHub 에 올라가지 않는다",
            [f"선언에 적힌 push 작업은 {whose} 미는 작업이다. 이 저장소의 커밋은 PC 에만 쌓인다."
             + (" 원본이 두 번 밀리지는 않는다." if owner else ""), how], todo=todo),
            "push 안 됨", "머지까지만 된다")]
    if j["made"] and j["enabled"] and j["when"]:
        return ("ok", "배치", _batch_text(j["when"]) + (" 그대로 돈다" if stop else "")), []
    if not r["enabled"]:
        return stop, []
    if not j["made"]:
        text, lines = "배치 작업이 없다", [
            f"선언에 적힌 배치 작업 {josa(job, '이', '가')} 배치 화면에 없다.",
            "배치 화면에서 다시 만든다." if j["known"] else "관제소가 모르는 이름이다. 선언의 push 작업 이름을 고친다."]
    else:
        text, lines = "배치 작업이 꺼져 있다", [
            f"배치 작업 {josa(job, '이', '가')} 꺼져 있다." if not j["enabled"] else f"배치 작업 {job} 에 켜진 시각이 없다.",
            "배치 화면에서 켠다." if not j["enabled"] else "배치 화면에서 시각을 켜거나 더한다."]
    return ("bad", "안 돎", text), [(_fix("fix", "push 가 저절로 돌지 않는다", lines, go=("배치 화면 열기", "/batch")),
                                  "push 안 됨", "머지까지만 된다")]


# ------------------------------------------------------------------ 사람 없이 도는 일(결정 56)

def _task_cmd(t):
    if t["action"] == "session":
        first = next((ln.strip() for ln in t["prompt"].splitlines() if ln.strip()), "")
        return f"세션을 띄운다: {first}"
    return f"관제소 플러그인 작업 {t['run']}" if t["action"] == "plugin" else " ".join(t["run"])


GATE_WHEN = "머지 전에 도는 시험 · 브랜치가 기준 브랜치 최신을 이미 담았으면 건너뛴다"


def _auto(r, facts):
    """선언이 사람 없이 돌리는 것과, 머지가 실패하면 관제소가 띄우는 고치는 세션(결정 42). `[submit]` 은 실행하는 곳이 없어
    빠지고, 손으로 미는 push 도 빠진다. 명세를 못 만들면 빈 목록이다."""
    spec = r["spec"]
    if spec is None:
        return []
    out = []

    def add(when, what, cmd):
        out.append({"when": when, "what": what, "cmd": cmd})
    if spec.get("sync"):
        add("머지할 때마다 시험 앞에서", "원 저장소 따라 받기", " ".join(spec["sync"]["cmd"]))
    rem, gate = spec.get("remote"), " ".join(spec["gate"])
    if gate:                                       # 선언이 없는 저장소는 게이트가 없다(이슈 #20089 작업 5)
        # 기록 저장소가 아니면 브랜치가 기준 브랜치 최신을 이미 담았을 때 워커가 시험을 건너뛴다(`merge_worker` 의 `gate_ran`,
        # 이슈 #20089) — 「머지할 때마다」라고 적으면 건너뛴 머지를 본 사람이 고장으로 읽는다.
        when = "머지할 때마다 도는 시험" if spec.get("gate_ledger") else GATE_WHEN
        add(when + (" · 원격 장비가 먼저, 안 되면 이 PC" if rem else ""), "머지 게이트",
            f"{' '.join([rem['client'], *rem['args']])}\n{gate}" if rem else gate)
    if spec.get("skip_check"):
        add("시험을 건너뛴 머지에서", "짧은 점검", " ".join(spec["skip_check"]["cmd"]))
    add(("시험이 실패하거나 충돌하면" if gate else "충돌하면") + " · 그 브랜치 폴더에서 권한 확인 없이 뜬다",
        "고치는 Claude 세션", "")
    if spec.get("deploy"):
        add("머지 뒤", "배포", " ".join(spec["deploy"]["cmd"]))
    job, j, foreign = _push_job(r, facts)
    if job and j["made"]:
        owner = next((o["name"] for o in facts["repos"].values() if o["real"] == j["real"]), "다른 폴더") if foreign else ""
        add((j["when"] or "켜진 시각 없음") + ("" if j["enabled"] else " · 꺼짐")
            + (f" · 이 저장소가 아니라 {josa(owner, '을', '를')} 민다" if foreign else ""), "push", f"배치 세션 {job}")
    elif not job and r["push"] and r["push"]["after_merge"]:
        add("머지 뒤 바로", "push", f"git push origin {r['base']}")
    for t in r["tasks"]:
        add(t["when"] + (" · 켜짐" if t["on"] else " · 꺼진 채 생긴다" if t["born"] else " · 꺼짐"), t["name"].split(" — ")[0], _task_cmd(t))
    return out


# ------------------------------------------------------------------ 판정

def judge(key, facts):
    """저장소 하나의 판정. 순수 함수 — `facts` 는 `collect` 의 값이고 모르는 키는 KeyError. 돌려주는 사전:

    - `key`·`name`·`github`·`base`·`path`(홈은 `~`, 안 묶었으면 빈 글)·`team`·`enabled`·`trusted`·`redirect`
    - `folder` 묶은 폴더가 지금 있는가, `manifest_ok`·`sha` 마지막 점검의 선언 판정과 커밋(점검 전이면 거짓과 빈 글), `absent`
      선언 파일이 없어 게이트 없이 도는가(깨짐이 아니다 — `manifest_ok` 는 거짓이다)
    - `default` 전체 기본인가, `unpicked` 저장소를 안 골라 여기로 오는 열린 이슈 수(전체 기본이 아니면 0), `projects` 이 저장소를
      기본으로 정한 프로젝트 이름들
    - `state` 는 `ok`·`wait`(기다리면 된다)·`fix`(손볼 것이 있다, 세션은 뜬다)·`nolaunch`(세션을 못 띄운다)·`off`.
      `word` 행 낱말, `tail` 꼬리(「외 n」은 안 든다), `more` 앞세운 것 말고 남은 손볼 것 수(기다리면 되는 것은 안 센다)
    - `can_launch` 세션이 뜨는가 — 켜짐, 묶은 폴더, 폴더가 있음, 신뢰
    - `caps` 되는 일 다섯(`session`·`merge`·`push`·`deploy`·`code`) → `s`(`ok`·`wait`·`bad`·`none`)·`cell`(표)·`text`(시트)·`href`
    - `fixes` 무거운 차례 → `kind`(`bad`·`fix`·`wait`)·`title`·`lines`·`raw`(검사 원문)·`cmd`(PC 명령)·`go`(단추 글, 주소)·
      `pick`(폴더를 골라 푼다)·`todo`(이슈로 맡기거나 담을 일 — `id`·`title`·`body`·`pc`(PC 에서 할 일), 없으면 None)
    - `auto` 사람 없이 도는 일, `probed_at` 마지막 점검, `open_issues` 보관을 뺀 열린 이슈 수

    주소(`href`·`go`)에는 사외 접두가 없다 — 그리는 쪽이 `ui.addr` 로 싼다."""
    r = facts["repos"][key]
    shown = _short(r["path"], facts["home"])
    stop = _stop(r)
    session, found = _session(r, shown)
    push, push_found = _push(key, r, facts, stop)
    merge, merge_found = (stop, []) if stop else _merge(key, r, facts)
    if stop and r["enabled"] and r["exists"]:
        fix, tail = _blocked(key, r, push == stop, push[0] == "ok")
        merge_found = [(fix, "머지 막힘", f"{tail} · 세션은 뜬다")]
    if merge_found or merge[0] == "none":          # 머지도 서 있거나 여기서 안 받는다 — 「머지까지만 된다」가 아니다
        push_found = [(f, w, "세션은 뜬다") for f, w, _t in push_found]
    found += merge_found + push_found
    if r["absent"] and not stop:
        found.append(_no_gate(r))
    deploy = (_NOT_USED if r["deploy"] is False and (r["path"] or not r["enabled"])
              else stop or ("ok", "됨", "머지 뒤 바로"))
    code = stop or ("ok", "됨", f"기본 브랜치 {r['base']}")
    found.sort(key=lambda x: _WEIGHT[x[0]["kind"]])
    if not r["enabled"]:
        state, word, tail = "off", "꺼짐", "새 세션과 머지를 받지 않는다"
    elif found:
        first, word, tail = found[0]
        state = _STATE[first["kind"]]
    elif r["redirect"]:
        state, word, tail = "ok", "작업 가능", "세션 · 코드 · 머지는 딴 곳에서 받는다"
    else:
        state, word = "ok", "작업 가능"
        tail = " · ".join(n for n, c in (("세션", session), ("머지", merge), ("push", push), ("배포", deploy), ("코드", code))
                          if c[0] != "none")
    return {
        "key": key, "name": r["name"], "github": r["github"], "base": r["base"], "path": shown, "team": r["team"],
        "enabled": r["enabled"], "trusted": r["trusted"], "redirect": r["redirect"],
        "folder": r["exists"], "manifest_ok": r["manifest_ok"], "absent": r["absent"], "sha": r["sha"],
        "default": key == facts["default"], "unpicked": facts["unpicked"] if key == facts["default"] else 0,
        "projects": [name for _p, name, k in facts["projects"] if k == key],
        "state": state, "word": word, "tail": tail,
        "more": sum(1 for f, _w, _t in found[1:] if f["kind"] != "wait"),
        "can_launch": _can_launch(r),
        "caps": {"session": _cap(session),
                 "merge": _cap(merge, f"/merge#lane-{key}" if not stop and merge[0] != "none" else ""),
                 "push": _cap(push), "deploy": _cap(deploy), "code": _cap(code, "" if stop else f"/code/{key}")},
        "fixes": [f for f, _w, _t in found], "auto": _auto(r, facts), "probed_at": r["probed_at"],
        "open_issues": facts["open"].get(repos.REPO_TAG_PREFIX + key, 0),
    }


def judge_all(conn, **kw):
    """등록된 저장소 전부의 판정 — 등록 순. `kw` 는 `collect` 의 인자."""
    facts = collect(conn, **kw)
    return [judge(key, facts) for key in facts["repos"]]
