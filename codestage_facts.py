"""끝남 뒤 단계 재료 모으기(이슈 #2415) — 저장소마다 `RepoFacts` 한 장을 만들고, 이슈·흐름 행·저장소 행에 단계를 단다.

셈은 `codestage`(순수)가 하고 이 모듈은 재료만 읽는다. **읽기만 한다** — `git fetch` 없음(시안 판단 15: 로컬
`origin/<base>` 조상으로 push 를 가른다 — 그 ref 는 이슈 목록이 거는 낡은 받기 `console._kick_stale_fetch` 와 머지 워커의
push 가 새로 둔다, 이슈 #20229), 파일·DB 쓰기 없음, 머지·배포 동작 무변경. 재료는 넷이다.

- **git 조상 판정**은 `deploymark.deployed_split` 하나다 — 같은 (저장소, ref sha, sha 묶음)은 기억한 답, 실패는 기억하지
  않는다(판단 31). 못 쟀으면 그 저장소 `err` 에 사유를 적고, 그 저장소 머지 행은 「단계 모름」이 된다(판단 16).
- **배포 저장소**(`merge_worker.deploy_spec`): 배포 표 `DEPLOYED_FROM` 의 sha 조상 · 배포 락 · 미완 표식 · 안 뜬 사본(`.bad`) · 이슈 로그의
  `[배포]`/`[배포 실패]`/`[배포 되돌림]` 줄(`merge_worker` 의 배포 뒤 로그). 착지 시각은 그 이슈의
  머지 뒤 첫 `[배포] <키> — rc=0` 줄, 없으면 비운다(표의 `at` 은 마지막 배포 시각이지 그 머지가 놓인 시각이 아니다).
- **push 저장소**: 로컬 `origin/<base>` 조상. push 시각은 그 ref 의 reflog 에서 머지 뒤 항목을 차례로 걸어 그 sha 를
  처음 품은 항목(걸음 `PUSH_WALK` 상한, 못 찾으면 시각 없이). 그 셈은 (저장소, origin sha, 착지 sha 묶음, 창 시작 날짜)
  마다 한 번 기억한다(`deploymark` 기억, 못 잰 셈은 빼고).
- **push 전 게이트**는 플러그인 조각 자리 `merge.lane`(계약은 `plugin_registry.FRAGMENT_SLOTS` 주석)이 답한다 — 코어는
  플러그인을 모른다. 답이 없으면 단계 표에서 그 칸이 빠진다(4절). 회차가 이 머지를 돌렸나는 회차 head 의 조상인가로
  가르고, 가장 이른 그런 회차가 말한다(R5).

흐름·저장소 행 함수는 `tracker.merge_reqs` 를 **한 번** 읽고(해소 판정은 전체 행 — `merge_queue.superseded_fn`
머리말), 이슈 함수(`for_issues`)는 그 이슈의 요청만 읽는다. 어느 쪽이든 묶어서 `gather` 를 한 번 부른다."""
import datetime as _dt
import os
import re

import codestage
import config
import defaults
import deploymark
import linewords
import links
import pcmark
import pcs
import pcwait
import plugin_registry
import tracker

ISO = "%Y-%m-%dT%H:%M:%S"
PUSH_WALK = 5                         # push 시각 찾기 — sha 마다 reflog 항목 다섯까지만 판정한다
DEPLOY_LINES = ("[배포] ", "[배포 실패] ", "[배포 되돌림] ")
HANDOFF_LINE = ("[인계]",)
NO_PATH = "저장소 자리를 모른다"
NO_ORIGIN = "원격 ref 를 못 읽었다 — 다음 갱신에 다시 잰다"
_OK_LINE = re.compile(r"\[배포\] (\S+) — rc=0(?:\D|$)")
_HANDOFF_REF = re.compile(r"#(\d+)")


def _naive(at):
    """ISO 시각(오프셋이 붙어도 된다) → 로컬 naive `YYYY-MM-DDTHH:MM:SS`. 비었거나 못 읽으면 ""."""
    if not at or not isinstance(at, str):
        return ""
    try:
        d = _dt.datetime.fromisoformat(at)
    except ValueError:
        return ""
    if d.tzinfo is not None:
        d = d.astimezone().replace(tzinfo=None)
    return d.strftime(ISO)


def _lane(key, spec, now):
    """조각 자리 `merge.lane` 의 첫 dict 답 — 없으면 None."""
    for v in plugin_registry.fragment_results("merge.lane", repo=key, spec=spec, now=now):
        if isinstance(v, dict):
            return v
    return None


def _blank(key, label, base, steps, push_how):
    return {"key": key, "label": label, "base": base, "steps": steps, "push_how": push_how, "err": "",
            "landed": {}, "pre": frozenset(), "deploy": None, "gate": None, "push_next": "", "progress": {}}


def gather(conn, reqs, now, *, only_requested=False):
    """저장소 키 → `RepoFacts`(꼴은 `codestage` 머리말). 등록 차례(`config.MERGE_REPOS`), 그 밖 키가 `reqs` 에 있으면 뒤에
    (사유 = `config.repo_problem` 또는 「저장소 자리를 모른다」). 잴 머지 sha 는 넘겨받은 요청의 것뿐이다.
    `only_requested` 면 `reqs` 에 든 저장소만 잰다(이슈·흐름 행·전에 끝남 — 요청 없는 저장소의 git·조각 답은 안 쓴다).
    저장소 행(R15)은 요청이 없어도 저장소마다 한 행이라 전부 잰다."""
    by_repo = {}
    for r in reqs:
        by_repo.setdefault(r.get("repo") or "", []).append(r)
    keys = list(config.MERGE_REPOS)
    keys += [k for k in by_repo if k and k not in keys]
    if only_requested:
        keys = [k for k in keys if k in by_repo]
    return {key: _repo_facts(conn, key, by_repo.get(key, []), now) for key in keys}


def _repo_facts(conn, key, reqs, now):
    spec = config.merge_repo(key)
    if spec is None:
        rf = _blank(key, key, "", codestage.steps_of(None), "")
        rf["err"] = config.repo_problem(key) or NO_PATH
        return rf
    base, path = spec.get("base") or "", spec.get("path") or ""
    push_how = (spec.get("push") or {}).get("how") or ""
    import merge_worker                              # 무거운 모듈 — 부를 때만
    deploys = bool(merge_worker.deploy_spec(spec))
    lane = _lane(key, spec, now) if spec.get("push") and not deploys else None
    lgate = lane.get("gate") if isinstance(lane, dict) and isinstance(lane.get("gate"), dict) else None
    steps = codestage.steps_of(spec, (lgate or {}).get("name") or "")
    rf = _blank(key, spec.get("label") or key, base, steps, push_how)
    rf["progress"] = _progress(conn, reqs, now)
    if any(r.get("state") == "running" for r in reqs) and (lost := pcmark.lost_home(key)):
        rf["lost"] = lost
    if len(steps) == 1:
        return rf                                    # 끝 단계가 머지다 — git 을 안 잰다
    merged = [(r, links.merge_sha_of(r)) for r in reqs]
    merged = [(r, s) for r, s in merged if s]
    if not path or not os.path.isdir(path):
        rf["err"] = config.repo_problem(key) or NO_PATH
        return rf
    if deploys:
        _deploy_facts(conn, rf, path, merged)
    else:
        _push_facts(rf, path, base, merged, lane, lgate, now)
        if rf["gate"] is not None:
            _gate_wait(conn, rf["gate"], key, now)
    return rf


def _gate_wait(conn, gate, key, now):
    """배치 게이트가 기다리는 PC 자리의 글을 `waiting` 에 싣는다(이슈 #20631). 산 기다림은 게이트가 도는 증거다 — `running_since` 는 미리
    돌리기 작업이 띄운 회차만 알려서, 비었으면 기다리기 시작한 때를 회차 시작으로 친다. 시험 줄이 켜졌으면 PC 가 아니라 줄의 순번이다."""
    if defaults.get(conn, "line.on"):
        _line_wait(conn, gate, key, now)
        return
    w = pcwait.batch_of(pcs.live_waits(conn, now.timestamp()), key)
    if w is not None:
        gate["waiting"] = pcwait.words(w)
        gate["running_since"] = gate["running_since"] or _naive(w["queued"])


def _line_wait(conn, gate, key, now):
    """`_gate_wait` 의 줄 몫(이슈 #2669) — 「시험 줄 4번째 · 11분째」. 기다리는 배치 행이 있을 때만 줄을 읽는다(화면이 자주 부른다)."""
    if not conn.execute("SELECT 1 FROM pc_run WHERE repo=? AND caller='batch' AND state='queued' LIMIT 1", (key,)).fetchone():
        return
    import linestate                                  # 지연 import — 순환 피하기, 기다리는 배치가 있을 때만
    got = linewords.gate_reason(linestate.safe(conn, now.timestamp()), key)
    if got:
        gate["waiting"], since = got
        gate["running_since"] = gate["running_since"] or _dt.datetime.fromtimestamp(since).strftime(ISO)


def _progress(conn, reqs, now):
    running = [r for r in reqs if (r.get("state") or "") == "running"]
    if not running:
        return {}
    import merge_progress                             # 무거운 모듈 — 도는 요청이 있을 때만
    out = {}
    for r in running:
        b = merge_progress.band(conn, int(r["id"]), now, with_next=False)
        if not b:
            continue
        cur = b.get("current") or {}
        out[int(r["id"])] = {"stage": cur.get("name") or "", "idx": int(b.get("idx") or 0),
                             "total": int(b.get("total") or 0), "start_hm": b.get("start_hm") or "",
                             "remote": bool(b.get("remote_batch"))}
    return out


def _deploy_facts(conn, rf, path, merged):
    import merge_queue                                # 사유 글의 정본 — 글자를 복제하지 않는다
    import merge_worker
    mark = deploymark.read()
    split = deploymark.deployed_split(path, mark["sha"], [s for _r, s in merged]) if mark else None
    if split is None:
        rf["err"] = merge_queue.DEPLOY_ERR_TEXT
        return
    dep, pre = split
    logs = tracker.log_lines_like(conn, {int(r["issue_id"]) for r, _s in merged}, DEPLOY_LINES)
    rf["deploy"] = {"running": bool(merge_worker.deploy_running()), "pending": deploymark.pending(),
                    "bad": deploymark.bad_copy(), "logs": logs}
    landed = {}
    for r, s in merged:
        if s not in dep:
            continue
        fin = r.get("updated") or ""
        ok_at = next((at for at, text in logs.get(int(r["issue_id"])) or ()
                      if at >= fin and (m := _OK_LINE.match(text or "")) and m.group(1) == rf["key"]), "")
        landed[s] = ok_at                             # 줄이 없으면 "" — 표의 `at`(마지막 배포)을 빌려 오지 않는다
    rf["landed"], rf["pre"] = landed, frozenset(pre)


def _push_facts(rf, path, base, merged, lane, lgate, now):
    ref = f"origin/{base}"
    origin = deploymark.ref_sha(path, ref)
    split = deploymark.deployed_split(path, origin, [s for _r, s in merged]) if origin else None
    if lane:
        rf["push_next"] = _naive(((lane.get("push") or {}).get("next")) or "")
    if lgate is not None:
        runs = sorted((x for x in (lgate.get("runs") or ()) if isinstance(x, dict) and _naive(x.get("start"))),
                      key=lambda x: _naive(x.get("start")))
        rf["gate"] = {"name": lgate.get("name") or "", "cover": {},
                      "running_since": _naive(lgate.get("running_since") or ""),
                      "last_start": _naive(runs[-1].get("start")) if runs else "",
                      "next": _naive(lgate.get("next") or ""),
                      "waiting": "",
                      "repair_next": _naive(((lane.get("repair") or {}).get("next")) or "")}
    if split is None:
        rf["err"] = NO_ORIGIN
        return
    dep, pre = split
    first = {}                                        # sha → 그 sha 가 머지된 가장 이른 시각
    for r, s in merged:
        fin = r.get("updated") or ""
        if s not in first or fin < first[s]:
            first[s] = fin
    since = (now - _dt.timedelta(days=codestage.EARLIER_DAYS)).strftime(ISO)
    rf["landed"] = _push_times(path, ref, origin, {s: first[s] for s in dep}, since)
    rf["pre"] = frozenset(pre)
    if rf["gate"] is not None:
        rf["gate"]["cover"] = _cover(path, runs, {s: first[s] for s in pre})


def _push_times(path, ref, origin, landed_first, since):
    """착지한 sha → push 시각. 7일 안 머지만 reflog 를 걷는다(그 밖은 시각 "") — 머지 뒤 항목을 시각 차례로, sha 마다
    `PUSH_WALK` 걸음까지, 처음 그 sha 를 품은 항목의 시각. `origin` = 이미 잰 `ref` 의 sha(reflog 가 다시 안 잰다).

    셈 전체를 (저장소, ref, origin sha, (sha, 머지 시각) 묶음, 창 시작 날짜) 열쇠로 한 번 기억한다 — 걸음마다 다른 sha
    묶음으로 조상 판정 열쇠가 쌓여 기억을 채우지 않게. 창은 날짜로만 열쇠에 든다(같은 날 안에서는 창 끝에 걸친 sha 가 시각을
    더 오래 지닐 뿐 틀린 시각은 아니다). reflog 를 못 읽었거나 조상 판정이 한 번이라도 실패한 셈은 기억하지 않는다."""
    key = ("push_times", path, ref, origin, tuple(sorted(landed_first.items())), since[:10])
    hit = deploymark._recall(key)
    if hit is not None:
        return dict(hit)
    out = {s: "" for s in landed_first}
    todo = {s: fin for s, fin in landed_first.items() if fin >= since}
    if not todo:
        return out
    log = deploymark.reflog(path, ref, head=origin)
    ok = bool(log)
    walked = {s: 0 for s in todo}
    for at, head in log:
        cand = [s for s, fin in todo.items() if fin <= at and walked[s] < PUSH_WALK]
        if not cand:
            if all(walked[s] >= PUSH_WALK for s in todo):
                break
            continue
        split = deploymark.deployed_split(path, head, cand)
        if split is None:
            ok = False
        hit = split[0] if split is not None else set()
        for s in cand:
            if s in hit:
                out[s] = at
                del todo[s]
            else:
                walked[s] += 1
        if not todo:
            break
    if ok:
        deploymark._remember(key, dict(out))
    return out


def _cover(path, runs, pre_first):
    """끝 단계 전 sha → 그 sha 를 처음 품은 판정 회차(R5) `{"start", "finish", "ok", "failed_lanes"}`. 회차는 시작
    오름차순이고, 회차마다 그 회차 시작 전에 머지된 남은 sha 만 묶어 조상 판정을 한 번 부른다(그런 sha 가 없으면 안 부른다)."""
    cover, left = {}, dict(pre_first)
    for run in runs:
        if not left:
            break
        start, head = _naive(run.get("start")), run.get("head") or ""
        cand = [s for s, fin in left.items() if fin <= start]
        if not cand or not head:
            continue
        split = deploymark.deployed_split(path, head, cand)
        if split is None:
            continue
        info = {"start": start, "finish": _naive(run.get("finish") or ""), "ok": run.get("ok"),
                "failed_lanes": [str(x) for x in (run.get("failed_lanes") or ())]}
        for s in split[0]:
            cover[s] = info
            left.pop(s, None)
    return cover


# ── 이슈·흐름 행·저장소 행 ──

def _by_issue(reqs):
    out = {}
    for r in reqs:
        out.setdefault(int(r["issue_id"]), []).append(r)
    return out


def _metas(conn, iids):
    """이슈 id → (`issue_stage` 의 meta, 인계 대상 「#N」 또는 "")."""
    iids = sorted({int(i) for i in iids})
    chain = tracker.chain_index(conn)
    meta = tracker.issue_meta_map(conn, iids)
    out = {}
    for iid in iids:
        _root, state, done_at = chain.get(iid, (iid, "", None))
        out[iid] = {"state": state or "", "end_kind": (meta.get(iid) or {}).get("end_kind") or "", "done_at": done_at}
    handed = [i for i, m in out.items() if m["state"] == "done" and m["end_kind"] == "인계"]
    lines = tracker.log_lines_like(conn, handed, HANDOFF_LINE) if handed else {}
    hand = {}
    for iid in handed:
        last = (lines.get(iid) or [("", "")])[-1][1]
        m = _HANDOFF_REF.search(last)
        hand[iid] = f"#{m.group(1)}" if m else ""
    return out, hand


def for_issues(conn, iids, now, *, flows=None):
    """이슈 id → `Stage`. 요청은 그 이슈 자신의 것만. `flows` = {이슈 id: {"bucket", "layer", "live"}}(열린 이슈의 R23)."""
    iids = sorted({int(i) for i in iids})
    if not iids:
        return {}
    # 상세의 조각(`/issues/<id>/todoline`)이 이슈 하나로 부른다 — 표 전체를 읽지 않고 그 이슈 것만, 차례는 `tracker.merge_reqs` 처럼 늦은 것부터
    by = {i: tracker.merge_reqs_for(conn, i)[::-1] for i in iids}
    facts = gather(conn, [r for iid in iids for r in by.get(iid, ())], now, only_requested=True)
    metas, hand = _metas(conn, iids)
    flows = flows or {}
    return {iid: codestage.issue_stage(metas[iid], by.get(iid, []), facts, now, handoff=hand.get(iid, ""),
                                       flow=flows.get(iid))
            for iid in iids}


def own_stages(conn, by_iid, now):
    """이슈 id → 그 이슈 **자신의** 요청만 본 `Stage`(이슈 #20145 r2 판단 6 — 사슬의 다른 이슈 머지를 제 것이라 하지 않는다).
    by_iid: {이슈 id: [요청 행]} — 부르는 쪽이 단계로 칠 요청만 넘긴다(장부 없는 열린 이슈의 문서만 담은 요청은 뺀다). 재료 한 벌."""
    by_iid = {int(i): list(rs) for i, rs in by_iid.items()}
    if not by_iid:
        return {}
    facts = gather(conn, [r for rs in by_iid.values() for r in rs], now, only_requested=True)
    metas, hand = _metas(conn, list(by_iid))
    return {iid: codestage.issue_stage(metas[iid], rs, facts, now, handoff=hand.get(iid, "")) for iid, rs in by_iid.items()}


def for_rows(conn, rows, now):
    """흐름 행(`flow.build` 행)마다 `row["code"] = Stage` 와 `row["code_meta"]`(그 meta)를 단다(자유 행 — 이슈 없는 세션 — 은 건너뛴다). 요청은 사슬
    구성원(`member_ids`) 전체의 것, 열린 이슈의 R23 재료는 행 자신(`bucket`·`layer`·`session.live`)."""
    rows = [r for r in rows if r.get("iid")]
    if not rows:
        return
    members = {int(r["iid"]): {int(m) for m in (r.get("member_ids") or ())} | {int(r["iid"])} for r in rows}
    wanted = set().union(*members.values())
    by = _by_issue(r for r in tracker.merge_reqs(conn) if int(r["issue_id"]) in wanted)
    facts = gather(conn, [r for iid in wanted for r in by.get(iid, ())], now, only_requested=True)
    metas, hand = _metas(conn, list(members))
    for row in rows:
        iid = int(row["iid"])
        reqs = [r for m in members[iid] for r in by.get(m, ())]
        meta = dict(metas[iid])
        if row.get("layer") == "closed" or row.get("state") == "done":
            meta["state"] = "done"
        flow = {"bucket": row.get("bucket") or "", "layer": row.get("layer") or "",
                "live": bool((row.get("session") or {}).get("live"))}
        row["code"] = codestage.issue_stage(meta, reqs, facts, now, handoff=hand.get(iid, ""), flow=flow)
        row["code_meta"] = meta                       # 시트 덧줄 「이슈: HH:MM 닫힘(끝 갈래)」 재료(`codestage_view.issue_info`)


def repo_rows(conn, now):
    """저장소마다 `RepoStage`(등록 차례) — 지금 「머지·내보내기」 저장소 행(R15)."""
    import merge_queue                                # 해소 판정의 정본 — 무거운 모듈이라 부를 때만
    rows = tracker.merge_reqs(conn)
    since = (now - _dt.timedelta(days=codestage.EARLIER_DAYS)).strftime(ISO)
    probe = [r for r in rows if (r.get("state") == "merged" and (r.get("updated") or "") >= since)
             or r.get("state") == "running"]
    facts = gather(conn, probe, now)
    superseded = merge_queue.superseded_fn(rows)
    return [codestage.repo_stage(rf, rows, now, superseded) for rf in facts.values()]
