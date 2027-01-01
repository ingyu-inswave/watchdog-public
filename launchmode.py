"""이슈의 방향(이슈 #20611) — 그 이슈의 세션이 어디까지 하고 멈추나.

방향은 이슈 행의 `launch_mode` 에 적혀 다음 회차로 이어진다. 이 모듈은 값을 읽고 적는 일과 「이번 회차는 어느 방향인가」를 고르는
규칙을 든다. 승인을 묻고(`ask`) 사람의 답을 적고(`approve_on_answer`) 머지 등록을 막는(`refusal`) 일, 거둔 승인의 머지 요청을
큐에서 내리는(`_pull`) 일, 녹음을 지워도 된다는 승인(이슈 #20838), 승인을 받는 방향의 「멈추는 자리」 절 글도 여기 있다. 승인 표 `launch_ok` 에 쓰는 곳은 이 모듈뿐이다
(지우기와 결정 번호 바꾸기는 `tracker`·`teamsync`·`teampush`). 보기와 공장값은 `defaults`, 발사와 발사문의 나머지는 `issues` 몫이다. `issues` 가 이 모듈을 부르므로 여기서
`issues` 를 싣지 않는다.
"""
import os
import re
import shlex
import sqlite3
import sys

import config
import defaults
import merge_predict
import secretary_ledger
import teamrange
import tracker

GATED = ("approve", "review")      # 사람 승인을 받아야 머지까지 가는 방향
STOPS = ("probe", "design")        # 보고하고 멈추는 방향 — 만드는 회차는 사람이 따로 띄운다

# 처음 뜨는 자동 회차가 먼저 보는 설정 칸
_FIRST_KEYS = {"auto": "launch.auto_mode", "spawn": "launch.spawn_mode"}


def clean(value):
    """보기 다섯 안의 값이면 그대로, 아니면 ''."""
    return value if value in defaults.SESSION_MODES else ""


def recorded(row):
    """이슈 행에 적힌 방향 — 적힌 적이 없거나 행에 그 칸이 없으면 ''."""
    try:
        return clean(row["launch_mode"])
    except (TypeError, KeyError, IndexError):
        return ""


def takes_mode(row):
    """방향을 적는 이슈인가 — 조수, 임시 조수, 일반 대화, 조정 이슈는 저마다의 발사문으로 떠서 방향이 없다."""
    return (bool(row) and row["kind"] != tracker.CHAT_KIND and not secretary_ledger.is_any(row)
            and not tracker.has_coord_tag(row["tags"]))


def record(conn, iid, mode):
    """이번 회차의 방향을 이슈에 적는다. 목록 밖 값은 버린다 — 이미 적힌 방향을 지우면 승인 막이가 풀린다.

    `tracker.update` 를 안 거친다: 세션이 뜰 때마다 `updated` 가 바뀌면 묵은 이슈를 고르는 셈이 틀린다. 부르는 쪽이 이미 거래
    안이면 그 거래에 얹고 커밋은 그쪽에 맡긴다."""
    mode = clean(mode)
    if not mode or not takes_mode(tracker.get(conn, iid)):
        return
    own = not conn.in_transaction
    conn.execute("UPDATE issue SET launch_mode=? WHERE id=?", (mode, iid))
    if own:
        conn.commit()


def setting(conn):
    """설정 「방향」 — 저장값이 목록 밖이면 공장값."""
    return defaults.get(conn, "launch.mode")


def auto(conn, row, *, first=""):
    """자동으로 뜨는 회차의 방향. 위에서 처음 맞는 줄이 이긴다.

    1. 이 이슈에 적힌 방향
    2. 처음 뜨는 회차면(`first`: `auto` 승인 대기열과 부탁받은 일, `spawn` 세션이 찾아 띄운 일) 그 설정 칸 — 「위 방향과 같게」면
       넘어간다. 후속과 다음 판은 `first` 를 비워 부른다
    3. 이 이슈를 낳은 이슈의 방향이 승인을 받는 것(`GATED`)이면 그 방향
    4. 설정 「방향」

    2~4 가 「설계 확인」을 골랐는데 이 이슈에 쓸 머지 승인이 이미 있으면 「머지 전 확인」이다 — 방향이 빈 채로 만들고 머지 승인까지
    받은 이슈(`_gate`)의 수리 회차나 답 재개가 설계 승인을 새로 묻지 않게 한다."""
    mode = recorded(row)
    if mode:
        return mode
    mode = _fresh(conn, row, first)
    try:
        return "review" if mode == "approve" and open_merge_ok(conn, row["id"]) else mode
    except sqlite3.Error:
        return mode


def _fresh(conn, row, first):
    """적힌 방향이 없는 이슈의 자동 방향(`auto` 의 2~4)."""
    if first in _FIRST_KEYS:
        mode = clean(defaults.get(conn, _FIRST_KEYS[first]))
        if mode:
            return mode
    try:
        mode = recorded(_origin(conn, row))
    except sqlite3.Error:
        mode = ""
    return mode if mode in GATED else setting(conn)


def _origin(conn, row):
    """이 이슈를 낳은 이슈의 행 — 부모, 부모가 없으면 이 이슈를 연 세션의 이슈, 둘 다 없으면 None.

    연 세션의 이슈는 그 세션이 발사된 이슈가 먼저다. 커밋 제목 따위로 나중에 붙은 이슈는 발사 행이 없을 때만 본다."""
    if row["parent_id"]:
        return tracker.get(conn, _live(conn, row["parent_id"]))
    sid = (row["src_session"] or "")[:8]
    if not sid:
        return None
    r = conn.execute("SELECT issue_id FROM issue_session WHERE substr(bg_id,1,8)=? AND issue_id<>?"
                     " ORDER BY origin='launch' DESC, id DESC LIMIT 1", (sid, row["id"])).fetchone()
    return tracker.get(conn, _live(conn, r["issue_id"])) if r else None


def manual(conn, row, *, sessions):
    """사람이 누르는 발사 폼의 처음 값. `sessions` 는 이 이슈가 띄운 세션 수다 — 멈추는 방향으로 이미 한 번 떴으면 사람이 누르는
    띄우기는 다음 단계라 설정값으로 돌아간다."""
    mode = recorded(row)
    return mode if mode and (mode not in STOPS or sessions == 0) else setting(conn)


def carried(conn, row):
    """같은 일을 잇는 회차(새 세션으로 넘어가기, 다시 띄우기)의 방향 — 적힌 그대로다. 적힌 것이 없으면 후속과 같은
    차례라, 승인을 받는 이슈에서 나온 이슈가 이 길로 떠도 승인을 건너뛰지 않는다."""
    return auto(conn, row)


def with_perm(mode, perm_mode):
    """권한 모드 plan 은 코드를 못 고치므로 방향도 「설계까지」로 내린다. 이미 멈추는 방향이면 그대로다."""
    return "design" if perm_mode == "plan" and mode not in STOPS else mode


def design_ok(conn, iid):
    """이 이슈의 설계 승인(가장 최근 것) — 없으면 None."""
    return conn.execute("SELECT * FROM launch_ok WHERE issue_id=? AND kind='design' ORDER BY id DESC LIMIT 1",
                        (iid,)).fetchone()


def _numbers(conn, iid):
    """이 이슈의 번호들 — 팀으로 올라온 이슈면 옛 개인 번호까지. 옛 번호로 등록한 머지 요청은 옛 번호에 남는다."""
    import migrate  # 함수 안 — 승인을 읽을 때만 쓴다
    try:
        old = conn.execute("SELECT old_id FROM migrate_map WHERE kind=? AND new_id=?", (migrate.SEAL_KIND, iid)).fetchall()
    except sqlite3.OperationalError:      # 대응표가 아직 없다
        old = []
    return [iid, *(r["old_id"] for r in old if r["old_id"] != iid)]


def open_merge_ok(conn, iid):
    """착지하지 않은 머지 승인 — 저장소·브랜치·그 브랜치가 있는 PC(`_ok_pc`)마다 가장 최근 것 하나. 승인한 뒤에 그 브랜치가 착지했으면(`merge_request` 의
    merged 행이 승인 `at` 과 같거나 늦다) 다 쓴 승인이라, 같은 이름을 다시 올리면 새로 묻는다. 착지 전 실패는 승인을 닫지 않는다."""
    rows = conn.execute("SELECT * FROM launch_ok WHERE issue_id=? AND kind='merge' ORDER BY id", (iid,)).fetchall()
    return list({(r["repo"], r["branch"], _ok_pc(conn, r)): r for r in rows if not _spent(conn, r)}.values())


def _ok_pc(conn, ok):
    """그 승인이 본 브랜치가 있는 PC, 관제소 PC 면 ''(이슈 #20676). 이름이 같아도 PC 가 다르면 사람이 안 본 브랜치라 승인도 따로다. 카드의
    행(`launch_ask`)이 든다."""
    r = conn.execute("SELECT pc FROM launch_ask WHERE did=?", (ok["did"],)).fetchone()
    return r["pc"] if r else ""


def _of(pc):
    """글에서 브랜치 앞에 붙일 말 — 다른 PC 의 것이면 「<PC> 의 」."""
    return f"{pc} 의 " if pc else ""


def _spent(conn, ok):
    """다 쓴 머지 승인인가 — 승인한 뒤에 그 PC 의 그 브랜치가 착지했다."""
    ids = _numbers(conn, ok["issue_id"])
    return conn.execute(
        f"SELECT 1 FROM merge_request WHERE issue_id IN ({','.join('?' * len(ids))}) AND repo=? AND branch=? AND pc=?"
        " AND state='merged' AND updated>=? LIMIT 1", (*ids, ok["repo"], ok["branch"], _ok_pc(conn, ok), ok["at"])).fetchone() is not None


# ── 승인을 묻고 적는다 ────────────────────────────────────────────────

YES = 1                     # 「승인한다」 — 답의 보기 번호(1부터). 보기 글은 `decisions.APPROVE_CARDS`
KIND_TAG = {"design": "[설계 승인]", "merge": "[머지 승인]", "launch": "[띄우기 승인]", "thoughts": "[녹음 지우기 승인]"}


def _current(conn, did):
    """결정 `did` 의 지금 번호 — 팀 서버에 못 닿아 임시로 단 번호가 그새 서버 번호로 바뀌었으면 그 번호."""
    if tracker.get_decision(conn, did) is not None:
        return did
    try:
        r = conn.execute("SELECT new_id FROM migrate_map WHERE kind='decision' AND old_id=?", (did,)).fetchone()
    except sqlite3.OperationalError:
        return did
    return r["new_id"] if r and r["new_id"] is not None else did


def card_text(conn, text, kind, repo, branch, pc=""):
    """머지 승인 카드의 글에 「합칠 것」 줄을, 띄우기 승인 카드에 「띄울 것」 줄을, 녹음 지우기 승인 카드에 「지울 것」 줄을 넣는다(설계 승인이면
    그대로). 녹음 가운데 지금 못 지우는 것이 있으면 `NoThoughts` 다. 승인이 적히는 것을
    관제소가 적는 줄이라 세션이 쓴 배경과 어긋나면 사람이 알아본다. 다른 PC 의 브랜치면 그 PC 의 이름(`pc`)도 적는다."""
    if not branch:
        return text
    import decisions  # 함수 안 — decisions 가 이 모듈을 함수 안에서 부른다
    if kind == "launch":
        rows = [(n, tracker.get(conn, n)) for n in launch_numbers(branch)]
        return decisions.with_launch_targets(text, [(n, r["title"] if r else "") for n, r in rows])
    if kind == "thoughts":
        return decisions.with_thought_targets(text, [(c["id"], c["at"], bool(c.get("call"))) for c in thought_cards(branch.split(","))])
    label = (config.merge_repo(repo) or {}).get("label") or repo
    return decisions.with_merge_target(text, label, branch, pc)


def ask(conn, iid, text, *, kind, repo="", branch="", pc=""):
    """승인 카드 `text`(`decisions.compose_approve`)를 로그와 결정으로 남기고 무엇을 묻나를 `launch_ask` 에 적는다 → 결정 번호.
    글 검사와 저장소·브랜치 확인은 부르는 쪽(`issues.handle_approve_ask`) 몫이다. `pc` 는 그 브랜치가 있는 다른 PC 다(이슈 #20676). 보기는 둘뿐이라 「현 상태 유지」를 안 붙인다.
    커밋한다."""
    text = card_text(conn, text, kind, repo, branch, pc)
    lid = tracker.add_log(conn, iid, text, src_mid=tracker.src_mid_now())
    d = tracker.parse_decision(text)
    did = tracker.add_decision(conn, iid, log_id=lid, title=d["title"], body=d["body"], options=d["options"],
                               default_opt=d["default_opt"], default_note=d["default_note"])
    with conn:
        conn.execute("INSERT OR REPLACE INTO launch_ask(did, issue_id, kind, repo, branch, at, pc) VALUES(?, ?, ?, ?, ?, ?, ?)",
                     (did, iid, kind, repo, branch, tracker._now(), pc))
    now = _current(conn, did)             # 만들기와 적기 사이에 동기화가 번호를 바꿨을 수 있다
    if now != did:
        with conn:
            conn.execute("UPDATE OR REPLACE launch_ask SET did=? WHERE did=?", (now, did))
    return now


def approve_on_answer(conn, did, opt, by):
    """결정 `did` 에 답이 저장된 바로 뒤, 그 요청 안에서 부른다 → 승인으로 적었으면 True.

    승인은 승인 카드의 첫 보기를 사람이 관제소 화면에서 고른 것뿐이다. `answered_by` 는 보지 않는다 — 세션이 `issue-answer` 를
    플래그 없이 쳐도 `user` 로 남는다. 사람이 첫 보기가 아닌 답을 하면 같은 것(이슈·종류·저장소·브랜치·그 PC)에 먼저 받은 승인도 거둔다:
    카드가 「그때까지 아무것도 합치지 않는다」고 말했으니 머지 큐에 선 요청도 내린다(`_pull`). 세션의 답은 승인을 주지도 거두지도
    않고 머지 큐도 안 건드린다. 사람의 승인이 적히지 않거나 거둬지면 이슈 로그에 한 줄을 남긴다. 커밋한다."""
    hand = by == "user" and tracker.by_hand_now()
    did = _current(conn, did)
    d = tracker.get_decision(conn, did)
    addr = f"{d['issue_id']}.{d['seq']}" if d else str(did)
    a = conn.execute("SELECT * FROM launch_ask WHERE did=?", (did,)).fetchone()
    if a is None:
        tag = next((t for t in KIND_TAG.values() if d and d["title"].startswith(t)), "")
        if hand and opt == YES and tag:
            tracker.add_log(conn, d["issue_id"], f"{tag} 결정 {addr} 의 답을 승인으로 적지 못했다 — 무엇을 승인받는 카드인지 기록이 "
                                                 "없다. issue-ask --approve 로 다시 청한다")
        return False
    tag, key = KIND_TAG[a["kind"]], (a["issue_id"], a["kind"], a["repo"], a["branch"])
    if a["kind"] == "launch" and hand:
        _answer_launch(conn, a, opt == YES, addr)
        return opt == YES
    if a["kind"] == "thoughts" and hand:
        # 되돌릴 수 없는 지우기라 덧붙인 글(「하나는 남겨 둬」)이나 파일이 있으면 승인으로 치지 않는다 — 세션이 읽고 다시 청한다
        bare = opt == YES and d["answer"].strip() == f"{YES}) {tracker.decision_options(d)[YES - 1]}".strip()
        _answer_thoughts(conn, a, bare, addr)
        if opt == YES and not bare:
            tracker.add_log(conn, a["issue_id"], f"{tag} 결정 {addr} 의 답에 글이 붙어 승인으로 치지 않았다 — 글을 읽고 지울 것을 고쳐 다시 청한다")
        return bare
    if opt != YES:
        if hand:
            with conn:
                oks = [r for r in conn.execute("SELECT * FROM launch_ok WHERE issue_id=? AND kind=? AND repo=? AND branch=?", key)
                       if _ok_pc(conn, r) == a["pc"]]
                conn.executemany("DELETE FROM launch_ok WHERE id=?", [(r["id"],) for r in oks])
            _pull(conn, key, oks, addr, "의 답으로", a["pc"])
        return False
    if not hand:
        tracker.add_log(conn, a["issue_id"], f"{tag} 결정 {addr} 의 답은 사람이 관제소 화면에서 고른 것이 아니라 승인으로 치지 않았다")
        return False
    with conn:
        conn.execute("INSERT INTO launch_ok(issue_id, kind, repo, branch, did, tip, at) VALUES(?, ?, ?, ?, ?, ?, ?)",
                     (*key, a["did"], _tip(a["repo"], a["branch"], a["pc"]), tracker._now()))
    return True


def reopened(conn, did, oks):
    """결정 `did` 를 다시 열어 그 답의 승인 `oks`(`launch_ok` 에서 방금 지운 행)가 거둬졌다 — 그 승인으로 머지 큐에 선 요청도
    내린다. 다 쓴 승인이거나 같은 것을 승인한 다른 결정이 남았으면 거둔 것이 없는 셈이라 두고 줄도 안 남긴다. 세션이 열었어도(`issue-answer
    --reopen`) 같다: 승인이 사라졌는데 요청만 남으면 승인 없이 합쳐진다. 커밋한다."""
    d = tracker.get_decision(conn, did)
    if d and (ns := [ok["issue_id"] for ok in oks if ok["kind"] == "launch"]):
        tracker.add_log(conn, d["issue_id"], f"{KIND_TAG['launch']} 결정 {d['issue_id']}.{d['seq']} 의 답을 다시 열어 {_named(ns)} 의 승인을 거뒀다")
    if d and any(ok["kind"] == "thoughts" for ok in oks):
        tracker.add_log(conn, d["issue_id"], f"{KIND_TAG['thoughts']} 결정 {d['issue_id']}.{d['seq']} 의 답을 다시 열어 녹음을 지우는 승인을 거뒀다")
    for ok in oks:
        if ok["kind"] in ("launch", "thoughts"):   # 쓰면 행이 지워진다 — 남은 행은 아직 안 쓴 승인이고 머지 큐와 상관없다
            continue
        iid, kind, repo, branch = key = (ok["issue_id"], ok["kind"], ok["repo"], ok["branch"])
        pc = _ok_pc(conn, ok)
        left = design_ok(conn, iid) if kind == "design" else ok if _spent(conn, ok) else _merge_ok(conn, iid, repo, branch, pc)
        if left is None:
            _pull(conn, key, [ok], f"{d['issue_id']}.{d['seq']}" if d else str(did), "의 답을 다시 열어", pc)


_PRESSED = ("사람이 승인", "사람이 재시도")      # 머지 화면의 단추로 막이를 지난 행의 detail(`merge_queue._transition`)


def _pull(conn, key, oks, addr, how, pc=""):
    """승인 `oks` 를 거둔 뒤 머지 큐를 맞추고 이슈 로그에 한 줄(거둔 것도 내린 것도 없으면 안 남긴다).

    머지 승인이면 그 저장소와 브랜치(`pc` 의 것)의 요청을 내린다. 설계 승인이면 그것으로 막이를 지난 요청만이다: 지금도 승인을 받는 방향이고,
    승인한 뒤에 등록했거나 단추를 눌렀고, 따로 받은 머지 승인이 없는 것. 나머지는 두고 로그에 이름을 댄다. 쓰기는 사람의 취소와
    같은 조건부 전이라(`tracker.merge_req_cancel`) 워커가 이미 집은 요청은 안 건드린다. 커밋한다."""
    iid, kind, repo, branch = key
    mode, ids = recorded(tracker.get(conn, iid)), _numbers(conn, iid)
    reqs = conn.execute(
        f"SELECT * FROM merge_request WHERE issue_id IN ({','.join('?' * len(ids))})"
        f" AND state IN ({','.join('?' * len(tracker.MERGE_OPEN_STATES))}) ORDER BY id", (*ids, *tracker.MERGE_OPEN_STATES)).fetchall()
    if kind == "merge":
        hit, kept = [r for r in reqs if (r["repo"], r["branch"], r["pc"]) == (repo, branch, pc)], []
    else:
        since = min((o["at"] for o in oks), default=None)
        hit = [r for r in reqs if since and mode not in ("", "do")
               and (r["updated"] if r["detail"] in _PRESSED else r["created"]) >= since
               and _merge_ok(conn, iid, r["repo"], r["branch"], r["pc"]) is None]
        kept = [r for r in reqs if r not in hit] if oks else []
    out, busy = [], []
    for r in hit:
        (out if tracker.merge_req_cancel(conn, r["id"], f"승인을 거둬 내림 — 결정 {addr}") else busy).append(r)
    said = []
    if oks:
        again = mode == "approve" if kind == "design" else mode not in ("do", "approve")
        said.append("먼저 받은 승인을 거뒀다" + (" — 다시 승인받아야 합친다" if again else ""))
    for head, rows in (("머지 큐에서 내렸다", out), ("이미 합치기 시작해 내리지 못했다", busy),
                       ("이 승인 없이도 합칠 수 있는 요청이라 그대로 간다", kept)):
        if rows:
            said.append(f"{head}: " + ", ".join(f"큐 {r['id']}({r['repo']} {_of(r['pc'])}{r['branch']})" for r in rows))
    if said:
        tracker.add_log(conn, iid, f"{KIND_TAG[kind]} 결정 {addr} {how} " + ". ".join(said))


def _repo_path(repo):
    spec = config.merge_repo(repo) if repo else None
    return os.path.expanduser((spec or {}).get("path") or "")


def _tip(repo, branch, pc=""):
    """지금 브랜치 끝 sha — 설계 승인이거나 못 재면 ''. `pc` 가 있으면 거기서 받아 둔 끝이다(이슈 #20676)."""
    return merge_predict.branch_state(_repo_path(repo), branch, **({"pc": pc} if pc else {}))[1] if branch else ""


def move(conn, old, new, did_map):
    """팀으로 올라간 이슈의 방향과 승인을 새 번호로 옮긴다(`did_map` 은 옛 결정 번호 → 새 번호). 여러 번 불러도 같다. 새 번호에
    이미 적힌 방향은 덮지 않는다. 옮긴 뒤 옛 행의 방향은 비운다 — 남겨 두면 사람이 새 번호에서 지운 방향을 다음 부름이 되살린다.
    새 번호를 아직 모르는 승인 카드는 두었다가 다음 부름이 옮긴다. 이미 거래 안이면 커밋은 부르는
    쪽 몫이다."""
    own = not conn.in_transaction
    row = tracker.get(conn, old)
    conn.execute("UPDATE issue SET launch_mode=? WHERE id=? AND launch_mode=''", (recorded(row), new))
    conn.execute("UPDATE issue SET launch_mode='' WHERE id=? AND EXISTS(SELECT 1 FROM issue WHERE id=?)", (old, new))
    for r in conn.execute("SELECT did FROM launch_ask WHERE issue_id=?", (old,)).fetchall():
        if r["did"] in did_map:
            conn.execute("UPDATE OR REPLACE launch_ask SET did=?, issue_id=? WHERE did=?", (did_map[r["did"]], new, r["did"]))
            # 띄우기 승인의 행은 띄울 이슈에 있어 아래 고리에 안 걸린다
            conn.execute("UPDATE launch_ok SET did=? WHERE did=? AND kind='launch'", (did_map[r["did"]], r["did"]))
    for r in conn.execute("SELECT id, did FROM launch_ok WHERE issue_id=?", (old,)).fetchall():
        conn.execute("UPDATE launch_ok SET did=?, issue_id=? WHERE id=?", (did_map.get(r["did"], r["did"]), new, r["id"]))
    if own:
        conn.commit()


def carry(conn, did, to_did, kid):
    """열린 결정 `did` 가 후속 이슈 `kid` 의 `to_did` 로 이월됐다 — 승인 카드면 새 카드의 답도 승인으로 서게 잇는다. 커밋한다."""
    with conn:
        conn.execute("INSERT OR REPLACE INTO launch_ask(did, issue_id, kind, repo, branch, at, pc)"
                     " SELECT ?, ?, kind, repo, branch, at, pc FROM launch_ask WHERE did=?", (to_did, kid, did))


# ── 「위임대기」 이슈의 띄우기 승인(이슈 #20693) ─────────────────────────

LAUNCH_MAX = 10                       # 카드 하나에 적는 번호 수 — 폰의 답 판이 배경을 다섯 줄에서 자르니 번호가 두 줄 안에 드는 만큼


def launch_numbers(text):
    """`20666,#20667 20668` → `[20666, 20667, 20668]`(겹친 것은 하나). 번호 아닌 것이 섞였거나 비었으면 ValueError(열두 자리를 넘는 것도 — SQLite 정수에 안 든다)."""
    parts = [p.lstrip("#") for p in (text or "").replace(",", " ").split()]
    if not parts or not all(p.isascii() and p.isdigit() and len(p) <= 12 for p in parts):
        raise ValueError(text)
    return list(dict.fromkeys(int(p) for p in parts))


def launch_ask_refusal(conn, numbers):
    """띄우기 승인을 청할 수 없는 까닭, 청해도 되면 "". 막힌 이슈만 받는다 — 안 막힌 이슈의 승인은 쓰일 자리가 없어 사람이 헛답한다."""
    import disposition  # 함수 안 — disposition 이 이 모듈을 부른다
    if len(numbers) > LAUNCH_MAX:
        return f"한 카드에 이슈 {LAUNCH_MAX}개까지다(받은 {len(numbers)}개) — 나눠 올린다"
    rows = {n: tracker.get(conn, n) for n in numbers}
    if gone := [n for n, r in rows.items() if r is None]:
        return f"없는 이슈다: {_named(gone)}"
    if shut := [n for n, r in rows.items() if r["state"] == "done"]:
        return f"닫힌 이슈다: {_named(shut)}"
    if free := [n for n, r in rows.items() if not disposition.is_held(r)]:
        return f"{_named(free)} 은 {disposition.HOLD_TAG} 이슈가 아니라 이 승인이 필요 없다 — --issues 에서 빼고 issue-launch 로 띄운다"
    return ""


def _named(numbers):
    return ", ".join(f"#{n}" for n in numbers)


def _answer_launch(conn, a, yes, addr):
    """띄우기 승인 카드에 사람이 답했다 — 카드에 적힌 번호의 묵은 승인을 걷고, 승인이면 번호마다 한 행을 새로 적는다(여러 카드가 같은
    번호를 승인해도 한 번이다). 다른 답이 걷은 승인은 물은 이슈의 로그에 남긴다. 커밋한다."""
    numbers = [_live(conn, n) for n in launch_numbers(a["branch"])]
    with conn:
        cut = [n for n in numbers if conn.execute("DELETE FROM launch_ok WHERE issue_id=? AND kind='launch'", (n,)).rowcount]
        if yes:
            conn.executemany("INSERT INTO launch_ok(issue_id, kind, repo, branch, did, tip, at) VALUES(?, 'launch', '', '', ?, '', ?)",
                             [(n, a["did"], tracker._now()) for n in numbers])
    if cut and not yes:
        tracker.add_log(conn, a["issue_id"], f"{KIND_TAG['launch']} 결정 {addr} 의 답으로 먼저 받은 {_named(cut)} 의 승인을 거뒀다")


def launch_ok(conn, iid):
    """사람이 이 이슈를 세션이 띄워도 된다고 승인했고 아직 안 썼나. 결정 답으로 연 행(`open_answer`)은 연 요청만의 것이라 안 센다 —
    발사 도중 콘솔이 죽어 남았거나 그 사이 온 다른 발사가 결정을 안 대고 지나가면 안 된다."""
    return conn.execute("SELECT 1 FROM launch_ok WHERE issue_id=? AND kind='launch' AND branch<>?", (iid, ANSWER)).fetchone() is not None


ANSWER = "answer"                      # `launch_ok.branch` 표식 — 승인 카드가 아니라 보통 결정의 답으로 연 행


def open_answer(conn, iid, did, note):
    """보통 결정 `did` 의 답으로 이번 발사를 연다(이슈 #20724, 확인은 `launch_answer.check`) → 행 번호. 승인 카드와 달리 이 요청에서만
    산다: 부른 쪽이 끝에 `close_answer` 를 부른다. `note` 는 뜬 이슈에 남길 답 글이다. 커밋한다."""
    with conn:
        conn.execute("DELETE FROM launch_ok WHERE issue_id=? AND branch=?", (iid, ANSWER))    # 발사 도중 콘솔이 죽어 남은 행
        return conn.execute("INSERT INTO launch_ok(issue_id, kind, repo, branch, did, tip, at) VALUES(?, 'launch', '', ?, ?, ?, ?)",
                            (iid, ANSWER, did, note, tracker._now())).lastrowid


def close_answer(conn, rid):
    """`open_answer` 의 행을 거둔다 — 떴으면 이미 없다. 남기면 결정을 대지 않은 다음 발사가 지나간다. 세션이 이미 떴을 수 있어 던지지 않는다."""
    try:
        with conn:
            conn.execute("DELETE FROM launch_ok WHERE id=? AND branch=?", (rid, ANSWER))
    except sqlite3.Error as e:
        print(f"[launchmode] 띄우기에 댄 결정 {rid} 을 못 거뒀다: {e}", file=sys.stderr, flush=True)


def spend_launch(conn, iid, *, commit=True):
    """이 이슈의 띄우기 승인을 쓴다(지운다) → 어느 결정의 어떤 답으로 떴는지 한 줄, 승인이 없었으면 None."""
    r = conn.execute("SELECT did, branch, tip FROM launch_ok WHERE issue_id=? AND kind='launch' ORDER BY id DESC LIMIT 1", (iid,)).fetchone()
    if r is None:
        return None
    conn.execute("DELETE FROM launch_ok WHERE issue_id=? AND kind='launch'", (iid,))
    if commit:
        conn.commit()
    cite = _cite(conn, r["did"])
    if r["branch"] == ANSWER:
        return f"{KIND_TAG['launch']} {cite}세션이 띄웠다 — {r['tip']}"
    return f"{KIND_TAG['launch']} {cite}사람이 승인해 세션이 띄웠다"


# ── 녹음을 지워도 된다는 승인(이슈 #20838) ─────────────────────────────

THOUGHTS_MAX = 20                     # 카드 하나에 적는 녹음 수 — 때를 빠짐없이 적어도 사람이 훑을 만큼
_RID_RE = re.compile(r"[0-9a-f]{32}")
_CARD_ADDR_RE = re.compile(r"#?([0-9]{1,12})\.([0-9]{1,6})")


class NoThoughts(ValueError):
    """그 녹음으로는 카드를 못 올린다 — 글은 사람이 읽을 까닭이다. 녹음의 글은 싣지 않는다."""


def thoughts_door():
    """녹음 저장소의 제공자 — 그것을 넣는 플러그인이 꺼졌으면 None."""
    import plugin_registry  # 함수 안 — 녹음 카드를 올릴 때만 쓴다
    return plugin_registry.PROVIDERS.get("thoughts")


def thought_ids(text):
    """`<id>,<id> <id>` → id 목록(겹친 것은 하나). 비었거나, 꼴이 다르거나, 너무 많으면 `NoThoughts`."""
    ids = list(dict.fromkeys((text or "").replace(",", " ").split()))
    if not ids:
        raise NoThoughts("지울 녹음의 id 가 없다 — --ids <id>,<id>")
    if bad := [i for i in ids if not _RID_RE.fullmatch(i)]:
        raise NoThoughts(f"녹음 id 가 아니다: {', '.join(i[:40] for i in bad[:THOUGHTS_MAX])} — `watchdog thoughts` 가 찍는 서른두 자리다")
    if len(ids) > THOUGHTS_MAX:
        raise NoThoughts(f"한 카드에 녹음 {THOUGHTS_MAX}건까지다(받은 {len(ids)}건) — 나눠 올린다")
    return ids


def thought_cards(ids):
    """그 녹음들의 `{"id", "at", "getting"}`(통화면 `"call"` 도) — 녹음한 때의 오래된 것부터. 없거나 아직 받는 것이 섞였으면 `NoThoughts`."""
    door = thoughts_door()
    if door is None:
        raise NoThoughts("녹음을 드는 플러그인이 꺼져 있다")
    rows = {c["id"]: c for c in door.cards(ids)}
    if gone := [i for i in ids if i not in rows]:
        raise NoThoughts(f"없는 녹음이다: {', '.join(gone)}")
    if getting := [i for i in ids if rows[i]["getting"]]:
        raise NoThoughts(f"아직 폰에서 받고 있는 녹음이다: {', '.join(getting)} — 다 받은 뒤에 청한다")
    return sorted((rows[i] for i in ids), key=lambda c: (c["at"], c["id"]))


def _answer_thoughts(conn, a, yes, addr):
    """녹음 지우기 승인 카드에 사람이 답했다. 승인이면 한 행을 적는다. 다른 답이면 이 카드의 녹음이 하나라도 든 안 쓴 승인을 모두 거둔다 —
    지우면 되돌릴 수 없으니 딴 카드로 먼저 승인한 것도 남기지 않는다. 거둔 것은 물은 이슈의 로그에 남긴다. 커밋한다."""
    if yes:
        with conn:
            conn.execute("DELETE FROM launch_ok WHERE did=? AND kind='thoughts'", (a["did"],))
            conn.execute("INSERT INTO launch_ok(issue_id, kind, repo, branch, did, tip, at) VALUES(?, 'thoughts', '', ?, ?, '', ?)",
                         (a["issue_id"], a["branch"], a["did"], tracker._now()))
        return
    mine = set(a["branch"].split(","))
    with conn:
        cut = [r for r in conn.execute("SELECT * FROM launch_ok WHERE kind='thoughts'").fetchall() if mine & set(r["branch"].split(","))]
        conn.executemany("DELETE FROM launch_ok WHERE id=?", [(r["id"],) for r in cut])
    if cut:
        tracker.add_log(conn, a["issue_id"], f"{KIND_TAG['thoughts']} 결정 {addr} 의 답으로 먼저 받은 승인을 거뒀다: "
                                             + ", ".join(_dec(conn, r["did"]) for r in cut))


def thoughts_card(conn, addr):
    """지우기에 댄 결정 `<이슈>.<순번>` → `(launch_ask 의 행, "")`, 안 쓴 승인이 없으면 `(None, 까닭)`. 지울 id 는 그 행의 것뿐이다."""
    m = _CARD_ADDR_RE.fullmatch((addr or "").strip())
    if not m:
        return None, "승인받은 결정을 <이슈>.<순번> 으로 댄다"
    iid = _live(conn, int(m[1]))
    how = (f"녹음은 사람이 카드에서 승인한 것만 지운다. 승인을 청한다:\n{config.CLI_BIN}/issue-ask {iid} --approve thoughts --ids <id>,<id> "
           '--goal "<이 이슈가 하려는 것>" --bg "<왜 지워도 되나>"')
    d = next((d for d in tracker.decisions(conn, iid) if d["seq"] == int(m[2])), None)
    if d is None:
        return None, f"없는 결정이다: {m[1]}.{m[2]}. {how}"
    a = conn.execute("SELECT * FROM launch_ask WHERE did=? AND kind='thoughts'", (d["id"],)).fetchone()
    if a is None:
        return None, f"결정 {iid}.{d['seq']} 은 {KIND_TAG['thoughts']} 카드가 아니다. {how}"
    if conn.execute("SELECT 1 FROM launch_ok WHERE did=? AND kind='thoughts'", (d["id"],)).fetchone():
        return a, ""
    if d["state"] == "open":
        return None, f"결정 {iid}.{d['seq']} 에 사람이 아직 답하지 않았다 — 답을 기다린다"
    if d["answer_opt"] == YES:
        return None, f"결정 {iid}.{d['seq']} 의 승인은 이미 썼거나 거둬졌거나 사람이 화면에서 고른 것이 아니다. {how}"
    return None, f"결정 {iid}.{d['seq']} 에서 사람이 승인하지 않았다. {how}"


def _dec(conn, did):
    return _cite(conn, did).removesuffix(" 로 ") or f"결정 {did}"


def spend_thoughts(conn, card, n, gone, calls=0):
    """승인 `card`(`thoughts_card` 의 행)를 쓰고 지운 수를 이슈 로그에 적는다 → 그 줄. `n` 은 지운 것(그 가운데 `calls` 는 통화), `gone` 은 이미 없던 것이다. 커밋한다."""
    import decisions  # 함수 안 — decisions 가 이 모듈을 함수 안에서 부른다
    with conn:
        conn.execute("DELETE FROM launch_ok WHERE did=? AND kind='thoughts'", (card["did"],))
    line = (f"{KIND_TAG['thoughts']} {_dec(conn, card['did'])} 사람이 승인해 {decisions.thoughts_count(n - calls, calls)}을 지웠다"
            + (f"(이미 없던 것 {gone}건)" if gone else ""))
    tracker.add_log(conn, card["issue_id"], line)
    return line


def thoughts_stopped(conn, card, n, left, why, calls=0):
    """지우다 멈췄다 — 승인은 두어 다시 부르면 이어 지운다 → 부른 쪽에 줄 글. 지운 것이 있으면 이슈 로그에도 적는다. 커밋한다."""
    import decisions  # 함수 안 — decisions 가 이 모듈을 함수 안에서 부른다
    line = (f"{KIND_TAG['thoughts']} {_dec(conn, card['did'])} {decisions.thoughts_count(n - calls, calls)}을 지우고 멈췄다({why}). {left}건이 남았고 "
            "승인은 그대로다")
    if n:
        tracker.add_log(conn, card["issue_id"], line)
    return line


# ── 머지 등록의 막이 ──────────────────────────────────────────────────

def _merge_ok(conn, iid, repo, branch, pc):
    return next((r for r in open_merge_ok(conn, iid) if (r["repo"], r["branch"], _ok_pc(conn, r)) == (repo, branch, pc)), None)


def _live(conn, iid):
    """팀으로 올라간 옛 번호면 새 번호 — 옛 번호로 등록한 머지 요청 행은 옛 번호를 들지만 방향과 승인은 새 번호에 있다."""
    if not teamrange.joined(conn):
        return iid
    import teampromote  # 함수 안 — 합류한 콘솔만 팀 모듈을 싣는다
    new = teampromote.promoted_to(conn, iid)
    return new if new is not None and tracker.get(conn, new) is not None else iid


def _caller_issue(conn):
    """지금 요청을 보낸 세션이 발사된 이슈의 번호(여러 번이면 가장 최근) — 사람이거나 발사 행이 없는 세션이면 None."""
    sid = tracker.src_planted()[2]
    if not sid:
        return None
    r = conn.execute("SELECT issue_id FROM issue_session WHERE origin='launch' AND (substr(bg_id,1,8)=?1 OR"
                     " substr(claude_sid,1,8)=?1) ORDER BY id DESC LIMIT 1", (sid,)).fetchone()
    return _live(conn, r["issue_id"]) if r else None


def _gate(conn, iid):
    """`(받아야 할 승인, 그 방향, 방향을 빌린 이슈)` — 막이가 없으면 `("", "", None)`. 이슈에 적힌 방향이 늘 먼저다(「처리」 포함).

    방향이 빈 이슈를 세션이 합치려 하면 그 세션이 발사된 이슈의 방향을 본다. 승인을 받는 이슈의 세션이 새 이슈를 만들어 제 손으로
    등록하면 막이를 돌아가기 때문이다. `GATED` 만 빌리고, 받아야 할 것은 늘 이 이슈의 머지 승인이다."""
    mode = recorded(tracker.get(conn, iid))
    if mode:
        return ("" if mode == "do" else "design" if mode == "approve" else "merge"), mode, None
    src = _caller_issue(conn)
    mode = recorded(tracker.get(conn, src)) if src else ""
    return ("merge", mode, src) if mode in GATED else ("", "", None)


def lacking(conn, iid, repo, branch, pc=""):
    """이 이슈가 사람 승인을 받아야 하는데 없으면 `(까닭, 승인을 청할 명령)`, 합쳐도 되면 None. 방향이 「처리」거나, 비었고 빌릴
    방향도 없으면(`_gate`) 승인 표를 읽지 않는다. 「설계까지」·「조사만」은 원래 머지까지 가지 않는 방향이라 머지 승인을 요구한다.
    `pc` 는 그 브랜치가 있는 다른 PC 다: 딴 PC 의 같은 이름에 받은 승인은 안 친다(이슈 #20676)."""
    iid, branch = _live(conn, iid), (branch or "").strip()
    kind, mode, src = _gate(conn, iid)
    if not kind:
        return None
    if (design_ok(conn, iid) if kind == "design" else _merge_ok(conn, iid, repo, branch, pc)) is not None:
        return None
    name = defaults.SESSION_MODE_WORD[mode]
    head = f"이 이슈의 방향은 「{name}」 인데 " if src is None else (
        f"이 이슈에는 방향이 없지만 이 세션이 뜬 이슈 #{src} 의 방향이 「{name}」 인데 ")
    cmd = f"{config.CLI_BIN}/issue-ask {iid} --approve {kind} "
    if kind == "design":
        return (head + f"사람의 {KIND_TAG[kind]} 이 없다",
                cmd + '--goal "<이 이슈가 하려는 것>" --bg "<무엇을 어떻게 바꾸나>" --see "설계서 => <절대경로>"')
    return (head + f"저장소 {repo} {_of(pc)}브랜치 {branch} 에 사람의 {KIND_TAG[kind]} 이 없다",
            cmd + f'--branch {shlex.quote(branch)} --repo {repo} --goal "<이 이슈가 하려는 것>" --bg "<무엇이 바뀌나>"'
              ' --see "결과 리포트 => <주소>"'
            + (f"\n답은 #{iid} 로 온다 — {config.CLI_BIN}/issue-attach {iid} 로 이 세션을 붙이고 {config.CLI_BIN}/issue-wait-decision {iid} "
               "을 부른 뒤 턴을 끝낸다" if src else ""))


def hand_hint(conn, iid):
    """화면의 사람이 막이에 걸렸을 때 덧붙일 한 줄 — 카드 없이 합치는 길. 세션은 방향을 못 바꾸고 비켜 갈 길을 찾아서도 안 되니
    사람의 화면 조작이 아니면 빈 글이다."""
    if not tracker.by_hand_now():
        return ""
    return f"카드 없이 합치려면 이슈 #{_live(conn, iid)} 의 「편집」에서 「방향」을 「처리」로 바꾼 뒤 다시 누른다."


def refusal(conn, iid, repo, branch, pc=""):
    """머지 등록의 거절 글(409 본문 — 까닭과 칠 명령), 등록해도 되면 ""(`lacking`). CLI 가 세션에 찍는 글이라 방향을 바꾸는 길
    (`hand_hint`)은 안 적는다."""
    miss = lacking(conn, iid, repo, branch, pc)
    return f"등록하지 않았다 — {miss[0]}. 승인을 청하고 답을 기다린다:\n{miss[1]}" if miss else ""


def tip_note(conn, iid, repo, branch, head, pc=""):
    """승인할 때 본 브랜치 끝과 등록하는 끝 `head` 가 다르면 이슈 로그에 남길 한 줄, 같거나 모르면 ""."""
    iid = _live(conn, iid)
    if _gate(conn, iid)[0] != "merge":
        return ""
    ok = _merge_ok(conn, iid, repo, (branch or "").strip(), pc)
    if ok is None or not ok["tip"] or not head or ok["tip"] == head:
        return ""
    n = merge_predict.commits_after(_repo_path(repo), ok["tip"], head)
    return f"{KIND_TAG['merge']} " + (f"승인 뒤 커밋 {n}개가 더 붙었다" if n else "브랜치 끝이 바뀌었다")


def _cite(conn, did):
    """「결정 <이슈>.<번호> 로 」 — 그 결정 행이 없으면 빈 글(승인 기록은 있으니 승인됨은 그대로 말한다)."""
    r = conn.execute("SELECT issue_id, seq FROM issue_decision WHERE id=?", (did,)).fetchone()
    return f"결정 {r['issue_id']}.{r['seq']} 로 " if r else ""


def stop_section(conn, iid, mode, *, bin_="{wd_bin}"):
    """승인을 받는 방향의 「멈추는 자리」 절 — `GATED` 밖이면 "". 받은 승인이 있으면 다시 묻지 말라는 글이고, 없으면 승인을 청하는
    명령이다. `conn` 이 None(기록을 못 읽음)이면 승인 전 글이다."""
    if mode not in GATED:
        return ""
    wait = f"이어서 `{bin_}/issue-wait-decision {iid}` 을 부르고 턴을 끝낸다. 답이 오기 전에는 "
    wait += "만들지 않는다." if mode == "approve" else "등록하지 않는다."
    human = ("승인은 사람이 관제소 화면에서 고른 답뿐이다. 스스로 답하지 말고 대화의 말을 승인으로 치지 마라 — 승인 없는 "
             "merge-request 는 관제소가 거절한다.")
    if mode == "approve":
        name = "설계 확인"
        ok = design_ok(conn, iid) if conn is not None else None
        if ok:
            lines = [f"설계는 {_cite(conn, ok['did'])}승인됐다. 다시 묻지 말고 이어서 만들어라."]
        else:
            lines = [f'코드를 고치기 전에 방법을 설계서로 적고 `{bin_}/issue-ask {iid} --approve design '
                     '--goal "<이 이슈가 하려는 것>" --bg "<무엇을 어떻게 바꾸나>" --see "설계서 => <절대경로>"` 로 승인을 청한다.',
                     wait,
                     "「승인한다」가 오면 이 이슈에서 이어서 만들고 아래대로 닫는다. 고칠 곳이 오면 설계를 고쳐 다시 청한다.",
                     human]
    else:
        name = "머지 전 확인"
        oks = open_merge_ok(conn, iid) if conn is not None else []
        if oks:
            lines = [f"{_of(_ok_pc(conn, o))}브랜치 {o['branch']} 의 머지는 {_cite(conn, o['did'])}승인됐다. 다시 묻지 말고 merge-request 로 "
                     "등록하고 아래대로 닫는다." for o in oks]
            far = any(_ok_pc(conn, o) for o in oks)
            lines.append("다른 브랜치" + ("와 다른 PC 의 같은 이름은" if far else "는") + " 새로 승인을 청한다.")
        else:
            lines = ["만들고 시험하고 결과 리포트(issue-report)를 붙인 뒤, merge-request 를 부르기 전에 "
                     f'`{bin_}/issue-ask {iid} --approve merge --branch <브랜치> --goal "<이 이슈가 하려는 것>" '
                     '--bg "<무엇이 바뀌나>" --see "결과 리포트 => <주소>"` 로 승인을 청한다.',
                     wait,
                     "「승인한다」가 오면 merge-request 로 등록하고 아래대로 닫는다. 고칠 곳이 오면 고쳐 다시 청한다.",
                     human,
                     "합칠 브랜치가 없으면 승인 없이 닫는다."]
    return (f"## 멈추는 자리 (방향 「{name}」 — 아래 끝내는 법보다 먼저)\n"
            + "".join(f"- {line}\n" for line in lines))
