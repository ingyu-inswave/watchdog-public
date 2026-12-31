"""redfollow — 여러 번 진 머지 요청의 뒤를 맡는다(이슈 #20837).

머지 워커가 상한에 닿은 요청을 여기에 묻는다(`after_limit`). 무엇을 했는지는 이슈의 사건(`session_event`, `detail` 은 큐 번호)으로 남고, 수리를
띄우는 쪽(`merge_worker.launch_repair`)과 화면(`merge_queue.halt_repair`)이 그 사건을 읽는다. 사건은 큐 번호로 찾는다 — 이슈를 팀으로 올리면 이슈
번호가 바뀐다.

5분 점검(`sweep`, `merge_worker --tick`)이 그 뒤를 잇는다 — 카드를 올리고, 답대로 하고, 경합으로 내려간 요청을 다시 줄에 세우고, 아무도 안 맡은
실패에 수리를 띄운다.

**이어지는 실패**는 그 이슈, 그 저장소의 마지막 머지보다 큐 번호가 큰 요청들이다. 그 앞의 사건은 세지 않는다.
"""
import contextlib
import datetime as dt
import os
import re
import sqlite3
import sys

import config
import defaults
import gatelog
import prompt_pieces
import tracker

DIAGNOSED_EV = "merge_diagnosed"        # 앞 실패를 모두 읽는 진단 세션을 띄우기로 했다. 이어지는 실패에 한 번이다
CARD_EV = "merge_red_card"              # 결정 카드가 필요하다. 다른 PC 의 워커는 카드를 못 올려 사건만 적는다
RELINED_EV = "merge_relined"            # 경합이나 도중의 탈로 내려간 요청을 저절로 다시 줄에 세웠다
RELINE_OUT_EV = "merge_relined_out"     # 다시 세운 뒤에도 또 내려가 상한의 길로 넘겼다. 알림만 가는 설정이면 이것이 유일한 자국이다
ORPHAN_EV = "merge_red_orphan"          # 아무도 안 맡은 실패에 수리를 띄웠다
CARD_UP_EV = "merge_red_card_up"        # 카드를 올렸다. `detail` 은 `<큐 번호> <결정 번호>`, 카드가 거절돼 알림으로 물러났으면 결정 번호가 0 이다
CARD_DONE_EV = "merge_red_card_done"    # 그 카드의 답대로 했다. `detail` 은 `CARD_UP_EV` 와 같다

SINCE_KEY = "merge.red_sweep_since"     # 점검이 처음 돈 때(`setting`). 이보다 앞서 진 요청은 다시 세우지도 새로 맡지도 않는다
RELINE_AFTER = dt.timedelta(hours=1)
ORPHAN_AFTER = dt.timedelta(minutes=30)
CARD_AFTER = dt.timedelta(minutes=10)   # 진단 사건은 띄우기보다 먼저 적힌다 — 세션 행이 생기기 전의 틈을 「그냥 끝났다」로 읽지 않는다
ORPHAN_WITHIN = dt.timedelta(days=3)
LAUNCHES = 2                            # 한 점검이 띄우는 세션의 수

LISTED = 8                      # 진단 지시문과 카드에 싣는 실패의 수
WHY_MAX = 200                   # 그 한 줄에 싣는 까닭의 글자 수


def repo_of(row):
    return row.get("repo") or config.MERGE_REPO_DEFAULT


def landed(rows, issue, repo):
    """그 이슈, 그 저장소의 마지막으로 머지된 큐 번호, 없으면 0. `rows` 의 차례는 묻지 않는다."""
    return max((r["id"] for r in rows if r["state"] == "merged" and r["issue_id"] == issue and repo_of(r) == repo), default=0)


def _since(rows, issue, repo):
    last = landed(rows, issue, repo)
    return sorted((r for r in rows if r["issue_id"] == issue and repo_of(r) == repo and r["id"] > last), key=lambda r: r["id"])


def run(rows, issue, repo):
    """이어지는 실패의 행들, 큐 번호 차례."""
    return [r for r in _since(rows, issue, repo) if r["state"] == "failed"]


def events(conn, rids, *kinds):
    """그 큐 번호들에 적힌 사건 → `[{"id", "at", "kind", "rid"}]`, 적힌 차례."""
    rids = [str(int(i)) for i in rids]
    if not rids:
        return []
    return [dict(r, rid=int(r["rid"])) for r in conn.execute(
        f"SELECT id, at, kind, detail AS rid FROM session_event WHERE kind IN ({','.join('?' * len(kinds))})"
        f" AND detail IN ({','.join('?' * len(rids))}) ORDER BY id", (*kinds, *rids))]


def run_events(conn, row, *kinds):
    """`row` 의 이어지는 실패에 적힌 사건(꼴은 `events`). 거두거나 다시 줄에 선 요청의 것도 든다 — 빼면 한 번뿐인 진단이 또 뜬다."""
    rows = tracker.merge_reqs_for(conn, row["issue_id"])
    return events(conn, [r["id"] for r in _since(rows, row["issue_id"], repo_of(row))], *kinds)


def stages(conn, rows, rids):
    """상한에 닿은 요청이 어디까지 갔나 → {큐 번호: `DIAGNOSED_EV` | `CARD_EV`}, 마지막 것 하나다. 상한에 안 닿았거나 그 뒤에 머지가 들어간 요청은
    없다. `rows` 는 그 이슈들의 머지 요청 전부다."""
    last = {e["rid"]: e["kind"] for e in events(conn, rids, DIAGNOSED_EV, CARD_EV)}
    by = {r["id"]: r for r in rows if r["id"] in last}
    return {rid: last[rid] for rid, r in by.items() if rid > landed(rows, r["issue_id"], repo_of(r))}


def after_limit(conn, row):
    """상한에 닿은 요청을 어떻게 하나 → `diagnose`(진단 세션을 띄운다) | `card`(카드를 청해 두었다) | `notify`(사람에게 알린다).

    사건을 여기서 적는다. 띄우기보다 먼저여야 산 세션에 막혔다가 나중에 떠도 진단 지시문이 나온다. **못 적으면 `notify` 다** — 적히지 않는 상한은
    진단 세션을 끝없이 띄운다."""
    how = defaults.get_or_factory("gate.red_end", conn)
    if how == "notify":
        return how
    try:
        if how == "diagnose" and run_events(conn, row, DIAGNOSED_EV):
            how = "card"
        tracker.add_event(conn, DIAGNOSED_EV if how == "diagnose" else CARD_EV, row["issue_id"], detail=str(row["id"]))
    except sqlite3.Error:
        with contextlib.suppress(sqlite3.Error):
            conn.rollback()             # 반쯤 적힌 것이 뒤의 commit 에 묻어가지 않게
        return "notify"
    return how


def section(conn, row):
    """수리 지시문의 앞에 붙는 절 — 닫힌 이슈라는 말, 상한에 닿은 요청의 앞 실패들(`_history`), 결정 카드에 사람이 쓴 글. 해당하는 것이 없으면
    빈 글이다."""
    return _closed(conn, row) + _history(conn, row) + _said(conn, row)


def _closed(conn, row):
    issue = tracker.get(conn, row["issue_id"])
    if issue is None or issue["state"] != "done":
        return ""
    return (f"**이슈 #{row['issue_id']} 은 이미 닫혔지만 브랜치 `{row['branch']}` 는 아직 `{row['base']}` 에 안 들어갔다.** "
            "이 브랜치를 넣는 것까지만 하고 이슈의 다른 일은 하지 않는다. 다시 등록하면 이슈는 저절로 열린다.\n\n")


def _said(conn, row):
    """카드에 글로 온 답. 띄우는 때마다 결정에서 읽는다 — 산 세션에 막혔다가 나중에 떠도 실린다."""
    up = _last(_pairs(conn, CARD_UP_EV), row["id"])
    d = _decision(conn, up["did"]) if up else None
    if d is None or _meant(d) != "go" or d["answer_opt"] or not (d["answer"] or "").strip():
        return ""
    quoted = "\n".join(f"> {x}" for x in prompt_pieces.protect(d["answer"].strip()).splitlines())
    return f"**이 요청을 어떻게 할지 묻는 결정 카드에 사람이 글로 답했다. 이 말을 먼저 따른다.**\n\n{quoted}\n\n"


def _history(conn, row):
    """상한에 닿은 요청(`stages`)의 앞 실패들과 할 일. 아니면 빈 글이다.

    다른 PC 의 행이면 그 PC 에서 도는 세션의 글이라 로그를 파일이 아니라 명령으로 읽게 한다."""
    iid, repo = row["issue_id"], repo_of(row)
    rows = tracker.merge_reqs_for(conn, iid)
    if row["id"] not in stages(conn, rows, [row["id"]]):
        return ""
    import merge_queue     # 지연 import — merge_queue 가 merge_worker 를, 그것이 이 모듈을 머리에서 부른다
    failed = run(rows, iid, repo)
    names = [s.get("tmux") or "" for s in tracker.sessions_for(conn, iid)]
    bin_ = "{wd_bin}" if row.get("pc") else config.CLI_BIN
    lines = []
    for r in failed[-LISTED:]:
        rid, path = r["id"], gatelog.path(r["id"])
        why = " ".join((r["detail"] or "").split())[:WHY_MAX] or "까닭이 안 적혔다"
        log = "게이트 로그 없음" if not os.path.isfile(path) else \
            f"게이트 로그 `{bin_}/merge-status log {rid}`" if row.get("pc") else f"게이트 로그 `{path}`"
        fixed = "있었다" if any(n.startswith(merge_queue._repair_label(rid)) for n in names) else "없었다"
        lines.append(f"- 큐 {rid} · {(r['updated'] or '')[5:16].replace('T', ' ')} · {prompt_pieces.protect(why)} · {log} · 수리 세션이 {fixed}")
    cut = f", 앞의 {len(failed) - LISTED}건은 뺐다" if len(failed) > LISTED else ""
    return (
        f"**보통 수리로는 안 풀린 요청이다. 고치기 전에 앞 실패를 모두 읽어라.** 이슈 #{iid} 의 요청이 저장소 `{repo}` 에서 마지막 머지 뒤로 "
        f"{len(failed)}번 졌다(새것이 맨 뒤다{cut}).\n\n" + "\n".join(lines) + "\n\n"
        "1. 위의 게이트 로그와 이슈 로그에 남은 앞 수리의 기록을 모두 읽고, 같은 까닭이 되풀이되는지부터 가린다. 되풀이된 까닭은 "
        f'`{bin_}/issue-log {iid} "<한 줄>"` 로 남긴다.\n'
        "2. 고칠 수 있으면 그 까닭을 고쳐 아래에 적힌 대로 다시 올린다.\n"
        f"3. 사람이 고를 것이 있으면 `{bin_}/issue-ask {iid} --title …` 로 결정 카드를 올린다(칸은 `--help`).\n\n"
        "다시 올리지도 묻지도 않고 끝내면 관제소가 이 요청을 어떻게 할지 사람에게 묻는다.\n\n")


# ── 결정 카드 ─────────────────────────────────────────────────

def _pairs(conn, kind):
    """`CARD_UP_EV`·`CARD_DONE_EV` 사건 → `[{"id", "at", "rid", "did"}]`, 적힌 차례."""
    out = []
    for r in conn.execute("SELECT id, at, detail FROM session_event WHERE kind=? ORDER BY id", (kind,)):
        rid, did = r["detail"].split()
        out.append({"id": r["id"], "at": r["at"], "rid": int(rid), "did": int(did)})
    return out


def _last(evs, rid):
    return next((e for e in reversed(evs) if e["rid"] == rid), None)


def _decision(conn, did):
    """그 결정의 지금 행. 다른 이슈로 이월됐으면 이어받은 것이다. 없으면 None."""
    seen = set()
    d = tracker.get_decision(conn, did)
    while d is not None and d["state"] == "carried" and d["carried_to"] and d["id"] not in seen:
        seen.add(d["id"])
        d = tracker.get_decision(conn, d["carried_to"])
    return d


def _meant(d):
    """카드의 답 → `go`(세션을 띄운다. 글로 온 답도 이것이다) | `drop`(요청을 거둔다) | `leave`(그대로 둔다) | ""(답이 없다)."""
    if d is None or d["state"] != "answered":
        return ""
    opts, opt = tracker.decision_options(d), d["answer_opt"]
    if opt and opt <= len(opts) and opts[opt - 1].startswith(tracker.STATUS_QUO_PREFIX):     # `add_decision` 이 끝에 붙인 보기
        return "leave"
    return "drop" if opt == 2 else "go"


def _lane(row):
    return repo_of(row), row["branch"], row.get("executor") or "", row.get("pc") or ""      # 다른 PC 의 같은 이름은 딴 브랜치다


def _passed_on(conn, row):
    """그 요청에 더 물을 것이 없는 까닭 — 이미 들어갔거나 내려졌거나 뒤 요청이 이어받았다. 아직 물을 것이 있으면 빈 글이다."""
    if row is None or row["state"] in ("merged", "canceled"):
        return "요청이 이미 끝났다"
    later = [r["id"] for r in tracker.merge_reqs(conn) if r["id"] > row["id"] and _lane(r) == _lane(row)]
    return f"뒤 요청(큐 {max(later)})이 이어받았다" if later else ""


def awaits(conn, did):
    """그 결정이 아직 진 채인 요청의 카드인가 — 닫힌 이슈의 것이어도 기한으로 만료하지 않는다(`batch.settle_closed_issue_decisions`). 이슈를 팀으로
    올리면 결정이 새 번호로 이월되니 사건의 번호를 따라간다."""
    for e in _pairs(conn, CARD_UP_EV):
        d = _decision(conn, e["did"]) if e["did"] else None
        if d is not None and d["id"] == did and not _passed_on(conn, tracker.merge_req(conn, e["rid"])):
            return True
    return False


def _mark(rid):
    """카드가 어느 요청의 것인지 말하는 글. 사건을 못 적은 카드를 이것으로 찾는다. 앞 실패의 줄에는 이 꼴을 안 쓴다."""
    return f"(큐 {rid})"


def _plain(why):
    """까닭 글을 카드에 실을 수 있게 — 게이트의 글에는 보기 번호나 기본값 절로 읽힐 표시와 파일 이름이 있어 그대로 실으면 카드가 깨지거나 거절된다."""
    import decisions        # 지연 import — decisions 가 이 모듈을 부르는 모듈들을 머리에서 부른다
    why = re.sub(r"[^0-9A-Za-z가-힣_.,%-]+", " ", why or "").replace("기본값", "기본 값")
    while decisions._FILE_NAME_RE.search(why):
        why = decisions._FILE_NAME_RE.sub(lambda m: m.group(1).rpartition(".")[0], why)
    return " ".join(why.split())[:WHY_MAX].strip() or "까닭이 안 적혔다"


def _brief(detail):
    """실패 하나를 카드의 한 줄로 — 진 시험을 아는 빨강이면 종료코드와 파일 경로 대신 어느 시험이 어떻게 졌는지만 말한다."""
    import merge_worker     # 지연 import — merge_worker 가 이 모듈을 머리에서 부른다
    text = " ".join((detail or "").split()).removesuffix(merge_worker.NO_HALT_TAIL).partition(" — 로그: ")[0].partition(merge_worker.HALT_TAIL)[0]
    for head, said in ((merge_worker.MINE_HEAD, "같은 시험이 두 번 졌다"), (merge_worker.TWICE_HEAD, "두 번 돌아 두 번 다 졌다"),
                       (merge_worker.ONCE_HEAD, "게이트가 졌다"), ("진 시험: ", "게이트가 졌다")):
        names = text.partition(head)[2]
        if names:
            names = re.sub(r"\([^()\s]+ (?:에서|에) (?:통과|안 짐|없음)\)", "", names).replace(" / ", ", 그다음 판에서는 ")
            names = _plain(re.sub(r"[^\s,]+[.]py::", "", names))
            return f"{said}, {names}".replace(" ,", ",")
    return _plain(text)


def card(conn, row):
    """그 요청의 결정 글 → (`[결정 필요]` 한 줄, 고칠 말 목록). 글을 못 지었으면 앞이 빈 글이다."""
    import decisions
    rid, branch = row["id"], row["branch"]
    failed = run(tracker.merge_reqs_for(conn, row["issue_id"]), row["issue_id"], repo_of(row))
    shown = failed[-LISTED:]
    ask = "브랜치 {} 의 머지를 더 시도할까"
    room = tracker._TITLE_MAX - len(ask.format(""))
    bg = [f"이 브랜치의 요청{_mark(rid)}이 {row['base']} 에 못 들어갔다, 같은 이슈의 요청이 마지막 머지 뒤로 {len(failed)}번 졌고 관제소는 저절로는 더 고치지 않는다"]
    bg += [f"큐 {r['id']}, {(r['updated'] or '')[5:16].replace('T', ' ')}, {_brief(r['detail'])}" for r in shown]
    see = [f"큐 {r['id']} 게이트 로그 => /merge/{r['id']}/gate" for r in shown if gatelog.linked(r)]
    return decisions.compose_decision(
        title=ask.format(branch if len(branch) <= room else branch[:room - 1] + "…"), bg=bg, see=see or ["머지 큐 => /merge"],
        opts=["세션을 한 번 더 띄운다 => 앞 실패를 모두 읽은 세션이 고쳐서 다시 올린다, 보기 대신 글로 답하면 그 글을 읽고 그대로 한다",
              "요청을 거둔다 => 이 요청만 머지 큐에서 내리고 브랜치와 커밋은 그대로 둔다"],
        pick=1, why="거두면 이 브랜치의 일이 들어가지 않은 채 끝난다", wait=True)


def _put(iid, text):
    """`issues.handle_log` 로 카드를 올린다 → (코드, 거절 글). 출처를 `cli` 로 심는다 — 결정 글 검사가 그 출처에만 돈다."""
    import issues
    src = tracker.src_carry()
    tracker.set_src("cli", "merge-worker", session="")
    try:
        code, said, _loc = issues.handle_log(iid, {"text": [text]})
    finally:
        tracker.clear_src()
        tracker.src_put(src)
    return code, said


def _open_card(conn, row):
    return next((d for d in tracker.decisions(conn, row["issue_id"], state="open") if _mark(row["id"]) in (d["body"] or "")), None)


# ── 5분 점검 ──────────────────────────────────────────────────

class _Sweep:
    def __init__(self, conn, now):
        import merge_queue      # 지연 import — 이 모듈은 merge_worker 의 머리에서 불린다
        import merge_worker
        self.conn, self.now, self.mq, self.mw = conn, now, merge_queue, merge_worker
        self.out = {"answered": 0, "relined": 0, "carded": 0, "orphans": 0, "launched": 0, "reasons": []}
        self.since = tracker.setting_get(conn, SINCE_KEY, "")
        if not self.since:
            self.since = self._iso(now)
            tracker.setting_set(conn, SINCE_KEY, self.since)

    @staticmethod
    def _iso(when):
        return when.isoformat(timespec="seconds")

    def go(self):
        # 답이 먼저다 — 답으로 거둔 요청을 아래 단계가 집지 않는다. 카드가 마지막 단계보다 먼저여야 카드 선 요청에 수리가 안 뜬다
        for name, items, do in (("답", self._answers, self._answer), ("풀린 카드", self._open_ups, self._withdraw),
                                ("다시 줄", self._failed, self._reline),
                                ("카드", self._failed, self._card), ("안 맡은 실패", self._failed, self._orphan)):
            try:
                todo = items()
            except Exception as e:  # noqa: BLE001 — 한 단계의 탈이 다른 단계를 막지 않는다
                self._broke(name, e)
                continue
            for it in todo:
                try:
                    do(it)
                except Exception as e:  # noqa: BLE001 — 한 요청의 탈이 다른 요청을 막지 않는다
                    self._broke(f"{name} 큐 {it.get('rid') or it.get('id')}", e)
        return self.out

    def _broke(self, what, e):
        with contextlib.suppress(sqlite3.Error):
            self.conn.rollback()
        self.out["reasons"].append(f"{what}: {type(e).__name__}: {e}"[:200])
        print(f"[redfollow] {what}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)

    # 재료

    def _newest(self):
        """같은 자리(저장소·브랜치·PC)의 마지막 요청들의 큐 번호. 취소된 뒤 요청도 앞 실패를 끝낸다(`merge_worker.held_sweeper` 와 같다)."""
        self.rows = tracker.merge_reqs(self.conn)
        last = {}
        for r in self.rows:
            last[_lane(r)] = max(last.get(_lane(r), 0), r["id"])
        return set(last.values())

    def _failed(self):
        """뒤 요청이 없는 실패들, 큐 번호 차례. 상한에 어디까지 갔나(`stage`)와 카드 사건도 여기서 함께 읽는다."""
        newest = self._newest()
        got = sorted((r for r in self.rows if r["state"] == "failed" and r["id"] in newest), key=lambda r: r["id"])
        self.stage = stages(self.conn, self.rows, [r["id"] for r in got])
        self.ups, self.dones = _pairs(self.conn, CARD_UP_EV), _pairs(self.conn, CARD_DONE_EV)
        return got

    def _agents(self):
        if not hasattr(self, "agents"):
            import issues
            self.agents = issues._launch_agents()
        return self.agents

    def _busy(self, row):
        """그 이슈에 도는 세션이 있거나 이 요청의 수리를 방금 띄웠나. 조회에 실패하면 도는 것으로 본다."""
        import issues
        agents = self._agents()
        return (agents is None or bool(issues.live_sessions_of(self.conn, row["issue_id"], agents))
                or self.mq._fresh_repair(tracker.sessions_for(self.conn, row["issue_id"]), row["id"], self.now))

    def _repairing(self, row):
        """이 요청의 수리 세션이 도나. 집이 다른 PC 인 저장소는 카드를 청한 때와 수리가 뜬 때가 엇갈릴 수 있다. 조회에 실패하면 안 도는 것으로 본다
        — 카드가 늦는 것보다 낫다."""
        import issues
        live = {bg for bg, _state in issues.live_sessions_of(self.conn, row["issue_id"], self._agents())}
        return any(s.get("bg_id") in live and str(s.get("tmux") or "").startswith(self.mq._repair_label(row["id"]))
                   for s in tracker.sessions_for(self.conn, row["issue_id"]))

    def _taken(self, row, begun):
        """`begun` 뒤로 누가 맡고 있나 — 보류 중인 수리(재집기가 아직 집는 것만이다), 저절로 뜰 기다림, 도는 세션."""
        import batch
        held = row["updated"] >= self._iso(self.now - dt.timedelta(days=self.mw.HELD_REPAIR_DAYS)) and self.mw._held(self.conn, row) is not None
        return (held or batch._resumes_itself(self.conn, row["issue_id"], begun) or self._busy(row))

    def _verdict(self, row):
        detail = row["detail"] or ""
        return self.mw.manual_verdict(detail, self.mw._held_verdict(self.conn, row), detail.startswith(self.mw.SYNC_HALT)) or "contention"

    def _event(self, kind, row, detail):
        tracker.add_event(self.conn, kind, row["issue_id"], detail=detail)

    def _log(self, row, head, text):
        self.mw._log(self.conn, row["issue_id"], f"[{head}] {row['branch']} (큐 {row['id']}) — {text}")

    # 답대로 하기

    def _answers(self):
        self._failed()
        done = {(e["rid"], e["did"]): e["id"] for e in self.dones}
        undone = {}
        for r in self.conn.execute("SELECT id, detail FROM session_event WHERE kind='decision_reopen' ORDER BY id"):
            undone[r["detail"]] = r["id"]

        def fresh(e):
            """처리한 뒤 사람이 답을 되돌렸으면 끝낸 짝이어도 새 답이다. 답한 시각으로 재지 않는다 — 다른 PC 의 시계가 빠르면 한 답을 점검마다 새 답으로 읽는다."""
            was = done.get((e["rid"], e["did"]))
            d = _decision(self.conn, e["did"]) if was is not None else None
            return was is None or d is not None and undone.get(str(d["id"]), 0) > was
        # 답하기 전에 다시 진 요청은 열린 카드 하나에 사건이 둘이다 — 답은 한 번이다
        return list({(e["rid"], e["did"]): e for e in self.ups if e["did"] and fresh(e)}.values())

    def _answer(self, up):
        meant = _meant(_decision(self.conn, up["did"]))
        row = tracker.merge_req(self.conn, up["rid"])
        if not meant or row is None:            # 아직 답이 없거나 거둬진 결정이다
            return
        pair = f"{up['rid']} {up['did']}"
        if meant == "leave":
            self._event(CARD_DONE_EV, row, pair)
        elif row["state"] != "failed" or meant == "go" and (row["id"] not in self._newest() or self.mq.branch_in_base(row) is True):
            self._event(CARD_DONE_EV, row, pair)
            self._log(row, "머지 카드 답", "답이 왔지만 그사이 이 브랜치가 들어갔거나 요청이 끝났거나 뒤 요청이 이어받았다, 아무것도 하지 않는다")
        elif meant == "drop":
            self._drop(row)                     # 사건보다 먼저다 — 두 번 해도 같고, 답을 잃는 것이 더 나쁘다
            self._event(CARD_DONE_EV, row, pair)
        elif self.out["launched"] >= LAUNCHES or self._blocked_for_good(row):
            return                              # 답은 결정에 남아 있다. 다음 점검이 다시 본다
        else:
            self._event(CARD_DONE_EV, row, pair)        # 띄우기보다 먼저다 — 사이에 죽으면 안 뜬다. 두 번 뜨지는 않는다
            self.out["launched"] += 1
            self.mw.launch_repair(row, self._verdict(row), row["detail"] or "")
        self.out["answered"] += 1

    def _blocked_for_good(self, row):
        """지금 띄우면 막히고, 진 지 오래돼 보류 재집기(`merge_worker.sweep_held_repairs`)도 안 집을 요청인가. 답은 며칠 뒤에도 온다. 하루를 앞당겨
        보는 것은 막던 세션이 도는 사이에 기한이 지나지 않게 하는 여유다."""
        old = self.now - dt.timedelta(days=self.mw.HELD_REPAIR_DAYS - 1)
        if (row["updated"] or "") >= self._iso(old):
            return False
        why = self.mw.repair_refusal(self.conn, row)
        if why:
            self.out["reasons"].append(f"{row['branch']}: {why[:120]}")
        return bool(why)

    def _drop(self, row):
        self.mq.handle_dismiss(row["id"], {})
        now = tracker.merge_req(self.conn, row["id"])["state"]
        if now == "failed":
            raise RuntimeError("요청을 못 내렸다")
        repo = repo_of(row)
        meta = self.mw._halt_meta(self.conn, repo)
        if self.mq._halts(self.conn, [repo]) and meta and int(meta["issue"]) == int(row["issue_id"]):
            self._log(row, "머지 카드 답", f"요청을 거뒀다. 이 이슈가 세운 저장소 {repo} 의 머지 줄은 그대로 서 있다, 사람이 머지 큐 화면에서 정지를 푼다")

    # 물을 것이 없어진 카드

    def _open_ups(self):
        """아직 답을 기다리는 카드의 사건들. 카드가 열려 있으면 같은 이슈의 다른 브랜치 실패를 아무도 안 맡으니 풀린 것은 거둔다."""
        got = {}
        for e in _pairs(self.conn, CARD_UP_EV):
            d = _decision(self.conn, e["did"]) if e["did"] else None
            if d is not None and d["state"] == "open":
                got[e["rid"], d["id"]] = dict(e, did=d["id"])
        return list(got.values())

    def _withdraw(self, up):
        row = tracker.merge_req(self.conn, up["rid"])
        why = _passed_on(self.conn, row) or ("브랜치가 이미 들어갔다" if row["state"] == "failed" and self.mq.branch_in_base(row) is True else "")
        if not why or not tracker.set_decision_state(self.conn, up["did"], "dropped", expect_state="open"):
            return
        if row is not None:
            self._log(row, "머지 카드 거둠", f"{why}, 더 시도할지 물은 결정을 거뒀다")
        # 세션의 물음에는 이미 답했고 이 카드만 남아 멈춰 있던 이슈다 — 거둔 것을 알려 주는 답이 따로 오지 않는다
        iid = tracker.get_decision(self.conn, up["did"])["issue_id"]
        issue = tracker.get(self.conn, iid)
        if (issue is not None and tracker.WAIT_DECISION_TAG in (issue["tags"] or "").split(",")
                and not tracker.decisions(self.conn, iid, state="open")):
            import batch
            batch.resume_on_decision(self.conn, iid, by=tracker.last_answer_source(self.conn, iid), source="hold-release")

    # 경합이나 도중의 탈로 내려간 요청을 한 번 다시 줄에

    def _reline(self, row):
        """고칠 것이 없는 실패의 길 — 다른 git 작업과 겹친 `경합:` 과, 게이트의 판정 없이 도중에 탈이 난 것(`merge_worker.TROUBLE_HEADS`)."""
        rid, trouble = row["id"], (row["detail"] or "").startswith(self.mw.TROUBLE_HEADS)
        if (not (trouble or (row["detail"] or "").startswith("경합:")) or row["updated"] < self.since
                or row["updated"] > self._iso(self.now - RELINE_AFTER)):
            return
        evs = run_events(self.conn, row, RELINED_EV, RELINE_OUT_EV, DIAGNOSED_EV, CARD_EV)
        # 다시 세우기가 거절됐거나 이미 상한의 길로 갔다. 다시 세운 그 초에 또 진 것은 거절이 아니다
        if any(e["rid"] == rid and (e["at"] > row["updated"] or e["at"] == row["updated"] and e["kind"] != RELINED_EV) for e in evs):
            return
        inside = self.mq.branch_in_base(row)
        if inside is True or trouble and (inside is None or self._taken(row, row["updated"])):     # 도중의 탈은 들어갔는지 모를 수 있고, 시한을 넘긴 머지에는 이미 수리가 떴다
            return
        said = "도중의 탈로" if trouble else "경합으로"
        mine = {r["id"] for r in self.rows if _lane(r) == _lane(row)}      # 같은 이슈의 다른 브랜치가 쓴 한 번은 이 브랜치의 것이 아니다
        if any(e["kind"] == RELINED_EV and e["rid"] in mine for e in evs):
            if self.out["launched"] < LAUNCHES:
                self._event(RELINE_OUT_EV, row, str(rid))      # 넘기기보다 먼저다 — 알림만 가는 설정은 다른 자국이 없어 점검마다 되풀이한다
                how = self.mw._past_limit(self.conn, rid, row, self._verdict(row), row["detail"], "머지 경합 되풀이",
                                          f"다시 줄에 세운 뒤에도 {said} 또 내려갔다")
                self.out["launched"] += how == "diagnose"
            return
        self._event(RELINED_EV, row, str(rid))
        self.mq.handle_retry(rid, {}, said="자동 처리 대기")
        if tracker.merge_req(self.conn, rid)["state"] == "failed":
            why = self.mq._retry_absent_text(rid) or "머지 큐의 「재시도」가 거절됐다"
            self._log(row, "머지 다시 줄 세움", f"못 세웠다, 저절로는 다시 해 보지 않는다. {why}")
            return
        self.out["relined"] += 1
        self._log(row, "머지 다시 줄 세움", f"{said} 내려간 지 한 시간이 지나 한 번 다시 세웠다")

    # 카드 올리기

    def _card(self, row):
        rid = row["id"]
        stage = self.stage.get(rid)
        if not stage or self.mq.branch_in_base(row) is True:
            return
        last = events(self.conn, [rid], stage)[-1]
        if stage == DIAGNOSED_EV:
            if last["at"] > self._iso(self.now - CARD_AFTER) or self._taken(row, last["at"]):
                return
            ours = {e["did"] for e in self.ups}         # 같은 이슈의 다른 브랜치 카드는 이 진단 세션이 물은 것이 아니다
            if any(d["created"] >= last["at"] and d["id"] not in ours for d in tracker.decisions(self.conn, row["issue_id"], state="open")):
                return
            self._event(CARD_EV, row, str(rid))         # 진단 세션이 다시 올리지도 묻지도 않고 끝났다
        elif (up := _last(self.ups, rid)) and up["id"] > last["id"] or self._repairing(row):
            return
        self._post(row)

    def _post(self, row):
        rid, said = row["id"], ""
        d = _open_card(self.conn, row)          # 사건을 못 적은 카드이거나, 답하기 전에 다시 져서 같은 물음이 아직 열려 있다
        if d is None:
            text, hints = card(self.conn, row)
            code, said = _put(row["issue_id"], text) if text else (422, "\n".join(hints))
            d = _open_card(self.conn, row)
            if d is None and code != 422:
                raise RuntimeError(f"결정 카드가 안 남았다({code})")        # 다음 점검이 다시 올린다
        self._event(CARD_UP_EV, row, f"{rid} {d['id'] if d else 0}")
        if d is None:
            print(f"[redfollow] 큐 {rid} 의 결정 카드가 거절됐다: {said}", file=sys.stderr, flush=True)
            n = len(run(self.rows, row["issue_id"], repo_of(row)))
            self.mw._many_reds(self.conn, rid, row, "머지 연속 실패", f"마지막 머지 뒤로 {n}번 졌다")
            return
        self.out["carded"] += 1
        self._log(row, "머지 수리 미발사", f"더 시도할지 결정 {d['issue_id']}.{d['seq']} 로 물었다, 답대로 한다")

    # 아무도 안 맡은 실패

    def _orphan(self, row):
        rid, iid, begun = row["id"], row["issue_id"], row["updated"]
        detail = row["detail"] or ""
        if (begun < max(self.since, self._iso(self.now - ORPHAN_WITHIN)) or detail.startswith(self.mw.BRANCH_ABSENT_HEAD)
                or self.out["launched"] >= LAUNCHES):
            return
        if rid in self.stage:                   # 진단이나 카드의 차례다. 카드의 답으로 띄운 세션이 그냥 끝난 것만 여기로 온다
            up, done = _last(self.ups, rid), _last(self.dones, rid)
            if (not done or done["did"] != up["did"] or _meant(_decision(self.conn, done["did"])) != "go"
                    or events(self.conn, [rid], DIAGNOSED_EV, CARD_EV)[-1]["id"] > up["id"]):
                return
            begun = max(begun, done["at"])
        elif detail.startswith(("경합:", *self.mw.TROUBLE_HEADS)):      # 고칠 것이 없다(이슈 #551). 다시 줄 세우기의 몫이다
            return
        if begun > self._iso(self.now - ORPHAN_AFTER) or any(e["at"] >= begun for e in events(self.conn, [rid], ORPHAN_EV)):
            return
        head = f"[머지 수리 미발사] {row['branch']} (큐 {rid})"
        if any(x["at"] >= begun and (x["text"] or "").startswith(head) for x in tracker.logs(self.conn, iid)):
            return                              # 이미 사람을 불렀다
        if tracker.decisions(self.conn, iid, state="open") or self._taken(row, begun) or self.mq.branch_in_base(row) is not False:
            return
        self._event(ORPHAN_EV, row, str(rid))   # 띄우기보다 먼저다 — 실패마다, 카드의 답마다 한 번이다
        self.out["launched"] += 1
        self.out["orphans"] += 1
        if rid in self.stage:                   # 카드의 답으로 뜬 세션이 그냥 끝났다. 경합으로 온 것은 진 수가 적어 `_too_many` 로는 상한인 줄 모른다
            n = len(run(self.rows, iid, repo_of(row)))
            self.mw._past_limit(self.conn, rid, row, self._verdict(row), detail, "머지 연속 실패", f"마지막 머지 뒤로 {n}번 졌다")
        else:
            self.mw._repair_or_call(self.conn, rid, row, self._verdict(row), detail)


def sweep(conn, now=None):
    """진 머지 요청의 뒤를 보는 5분 점검 → 한 일의 수와 못 한 까닭(`reasons`). 답대로 하기, 풀린 카드 거두기, 경합으로 내려간 요청 다시 줄 세우기, 카드 올리기, 아무도 안
    맡은 실패에 수리 띄우기의 차례다."""
    return _Sweep(conn, now or dt.datetime.now()).go()
