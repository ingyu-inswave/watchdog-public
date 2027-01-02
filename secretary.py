"""secretary — 조수(이슈 #20111)의 발사문과 시작.

조수는 저장소마다 닫지 않는 이슈 하나(태그 `secretary_ledger.TAG` + `repo:<키>`, 제목 `title_for`)에 묶인 세션이고 세대만
바뀐다(이슈 #20243 — 열쇠는 태그 한 쌍이고 제목은 보지 않는다). 지침은 이슈 본문에
박지 않고 띄울 때마다 `prompts/secretary.md` 에서 읽는다 — 닫히지 않는 이슈라 본문에 박으면 고친 지침이 새 세대에 닿지 않는다.

어느 길로 떠도 같은 글을 받는다: `issues.session_prompt` 가 조수 이슈면 맨 앞에서 여기로 갈리고, 두 발사 알맹이
(`issues._launch_core`·`_auto_launch`)가 조수용 꼬리(`followup_block(mode=MODE)`)를 붙이고 살려 둠을 켠다
(`issues.keep_if_secretary`).

시작하는 길은 셋이다 — 화면 `/secretary/start`(폼 토큰), API `POST /api/secretary/start`(헤더 토큰), CLI `bin/secretary-start`
(API 를 부른다). 셋 다 `start` 하나를 지나고 저장소 키(`repo`)를 받는다 — 조수 이슈와 산 세션은 저장소마다 하나뿐이다.

넘기는 길은 하나다 — 조수가 부르는 `handoff-relay --ledger <이슈>`. 허가(`issues.handle_relay_api`)가 원장이 최신인지 재고
(`ledger_stale`) 다음 세대의 발사문(`handover_prompt`)을 준다.

새벽마다 배치 잡 `secretary-renew` 가 조수에게 교체를 시킨다(`run_batch` → `renew`). 꺼져 있으면 원장으로 새 세대를 띄운다."""
import contextlib
import datetime
import fcntl
import json
import math
import os
import sqlite3
import sys
import time
import urllib.parse

import bgtasks
import config
import defaults
import dispatch
import issues
import launchgate
import movedrow
import peersock
import prompt_pieces
import repo_pick
import repos
import secretary_ledger
import sessguard
import sessionchat
import sessionctl
import sessionwake
import tracker
import transcript
import ui
import work

NAME = secretary_ledger.NAME       # 화면·알림의 이름 — 글마다 조사는 손으로 맞춘다(임시 쪽은 `tempsec.NAME`)
TITLE_HEAD = "[조수] "
MODE = "secretary"
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "secretary.md")
PAGE_PATH = "/secretary/start"
API_PATH = "/api/secretary/start"
LOG_HEAD = "[조수 시작]"
RESULT_HEAD = f"[임시 {NAME} 결과]"
REPO = "watchdog"                   # 기본 조수(저장소를 밝히지 않은 시작·찾기)의 저장소 키 — 없거나 거기서 못 띄우면 「저장소 없음」이다
LAUNCH_OPTS = {"model": "opus", "effort": "high", "ctx_max": 90, "notify": 1, "skip_perms": 1, "perm_mode": "", "mode": MODE}
CUT_PCT = 25                        # 조수의 끊을 선(%) — 지침(`prompts/secretary.md` 「교체」)의 250K 와 같은 값이다. 발사 옵션의 `ctx_max` 나 설정
                                    # 기본값을 따르면 맥락 안내가 그만큼 늦어 세대를 바꾸는 때가 바뀐다(이슈 #20692)
START_TITLE = f"{NAME} 시작"
START_LEAD = f"{NAME}는 늘 떠 있는 세션 하나다. 조회와 진단은 바로 하고, 고칠 일은 이슈로 띄운다."    # 시안 10절 「화면 글」
INTRO = "관제소의 조수가 사는 이슈다. 닫지 않는다 — 세션만 세대를 바꿔 이어 간다. 시킬 일은 이 이슈의 대화로 보낸다."
UNDECIDED_LOCK = "-"                # 저장소를 안 정한 조수의 시작 잠금 이름 — 저장소 키 꼴이 아니라 어느 키와도 안 겹친다
RENEW_HEAD = "[새벽 교체]"
RENEW_KIND = "secretary_renew"
RENEW_MAX_SEC = 6 * 3600            # 조수의 턴이 끝나기를 이만큼 기다린다(대화의 「끝난 뒤 보내기」와 같다)
SWAP_HEAD = "[낮 교체]"             # 낮 교체 글의 머리이자 이슈 로그의 머리 — 세대마다 한 번·하루 상한을 이 로그로 센다
UNSURE_NOTE = "글이 들어갔는지 모른다"     # 다른 PC 의 조수 — 기록이 「못 했다」로 안 적는다
SWAP_PER_DAY = 6                    # 조수마다 하루 — 되풀이 막이라 설정으로 빼지 않는다(모의에서 12일에 16번이었다)
SWAP_DAWN_SEC = 30 * 60             # 새벽 교체 앞뒤 이만큼은 시키지 않는다 — 낮 교체가 먼저 넘기면 하루 접기(`[조수 하루]`)가 빠진다
SWAP_GROWTH = 1.3                   # 첫 요청의 이만큼을 넘어야 한다 — 갓 뜬 세대를 비슷한 크기로 되풀이해 바꾸지 않는다


@contextlib.contextmanager
def _start_lock(key):
    """찾기부터 살려 둠까지를 한 줄로 세운다. 산 세션 가드는 세션 행을 보는데 그 행은 발사(최대 수십 초)가 돌아온 뒤에 서므로, 그
    사이의 둘째 시작이 이슈를 또 만들거나 세션을 또 띄운다. 새벽 배치는 콘솔 밖 프로세스(timer)라 파일로 잠근다. 잠금은 열쇠(저장소
    키)마다다 — 한 저장소의 느린 발사가 다른 저장소의 시작을 세우지 않는다. `key` 는 `start` 가 키 꼴을 잰 뒤에 온다(파일 이름이다)."""
    with open(f"{tracker.DB_PATH}.secretary.{key}.lock", "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


class Refused(Exception):
    """시작할 수 없다 — 아무것도 만들지 않았다. 글은 사람에게 그대로 보인다. `code` 는 HTTP 상태."""

    def __init__(self, text, code=409):
        super().__init__(text)
        self.code = code


def generation(conn, iid):
    """지금 띄우면 몇 세대인가 — 그 이슈의 세션 행 수 + 1(세션 이름의 회차와 같은 셈)."""
    return len(tracker.sessions_for(conn, iid)) + 1


def build_prompt(conn, row, *, gen, handed=""):
    """조수 발사문(꼬리 앞) — 머리 줄, 교체 줄(`handed` 는 넘겨준 옛 세대 bg id, 비면 새로 띄운 것), 지침, 원장, 최근 이슈 기록.

    제목·원장·기록은 사람 글이라 `protect` 로 감싼다. 원장은 `row` 가 아니라 지금 본문에서 읽는다 — 앞 세대가 교체 직전에
    고치므로 부른 쪽이 읽어 둔 행은 낡았을 수 있다."""
    protect, iid = prompt_pieces.protect, int(row["id"])
    with open(TEMPLATE, encoding="utf-8") as f:
        guide = f.read().replace("{{issue}}", str(iid))
    table = secretary_ledger.section((tracker.get(conn, iid) or row)["body"]) or secretary_ledger.EMPTY
    swap = (f"교체는 앞 세대({handed})가 이미 했다 — 다시 넘기지 말고 아래 「첫 턴」부터 한다.\n" if handed else "")
    return (f"관제소 이슈 #{iid} 「{protect(row['title'])}」 — 조수 {gen}세대.\n{swap}\n{guide.strip()}\n\n"
            f"{secretary_ledger.HEAD}\n\n{protect(table)}\n" + protect(issues._logs_block(iid))
            + issues._said_block(iid))


# ── 교체 ────────────────────────────────────────────────────────────────


def _texts(conn, iid, caller):
    """세션 `caller`(bg id)가 이 이슈에서 받은 사람 글 → (아직 안 읽은 글 수, 읽은 글마다 닿은 로컬 시각).

    - 관제소가 들고 있는 글: `after` 는 일 표에 있어 늘 센다. `held`·`waking` 은 넘기는 일이 콘솔 메모리에 있을 때만 센다 — 콘솔이
      다시 뜨면 그 행은 그 상태로 영영 남는다. 임시 조수에게 준 글(`temp`·`given`·`unsure`, 이슈 #20111 판 3)은 이 세션 몫이 아니라
      안 센다 — 셈은 상태 이름을 하나씩 고르므로 따로 빼지 않아도 안 든다(`tests/test_tempsec_send.py` 가 잰다).
    - 닿은 글(`sent`)의 시각은 `updated` 다. `sent` 뒤에 바뀌는 것은 `failed` 뿐이고 그것은 안 센다. 일하는 세션에 닿은 글은
      큐에 섰다가 도구 사이에 읽히므로, 세션 기록에 읽은 때가 있으면 더 늦은 쪽이다 — 원장을 쓰는 동안 들어온 글은 원장에 없다.
      큐에 서고 읽은 자국이 없으면 안 읽은 글이다. 세션이 지금 프로세스에 서기 전에 큐에 선 글은 빼고 본다 — 강제로 죽은
      프로세스의 큐는 다시 오지 않는데, 이어 띄운 세션의 기록에는 남는다. 기록에 흔적이 없는 글은 DB 시각만 본다(기록은 꼬리만
      읽는다)."""
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM issue_session_chat WHERE issue_id=? AND (substr(sid,1,8)=? OR sid IN"
        " (SELECT claude_sid FROM issue_session WHERE issue_id=? AND bg_id=? AND claude_sid<>'')) ORDER BY id",
        (int(iid), caller, int(iid), caller))]
    unread = sum(r["state"] in ("after", "hold") or (r["state"] in ("held", "waking") and sessionwake.running(r["sid"])) for r in rows)
    sent = [r for r in rows if r["state"] == "sent"]
    read, queued = {}, set()
    try:
        born = {r["sid"]: (r.get("started_at") or 0) / 1000 for r in sessguard.registry_rows()} if sent else {}
    except sessguard.RegistryError:
        born = {}                       # 모르면 큐를 다 본다 — 거절 쪽으로 틀린다
    for sid in {r["sid"] for r in sent}:
        tail = transcript.tail_rows(transcript.path_sure(sid) or "")
        queued |= {q["mid"] for q in transcript.unread_queue(
            [r for r in tail if (transcript._epoch(r.get("timestamp")) or math.inf) >= born.get(sid, 0)])}
        for turn in transcript.turns(tail):
            for e in turn["entries"]:
                if e["t"] == "mine":
                    read.setdefault(e["mid"], transcript._epoch(e["ts"]))
    reached = []
    for r in sent:
        if r["mid"] in queued and r["mid"] not in read:
            unread += 1
            continue
        seen = read.get(r["mid"])
        reached.append(max(r["updated"] or r["created"],
                           "" if seen is None else time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(seen))))
    return unread, reached


def ledger_stale(conn, iid, caller):
    """세션 `caller`(bg id)가 조수 이슈 `iid` 를 넘기기에 원장이 낡았나 → 사유 글(조수가 읽고 스스로 고친다), 최신이면 "".

    마지막 `[조수 원장]` 로그보다 새롭거나 같은 초인 사람 말·결정 답·`[임시 조수 결과]` 가 있으면 낡았다 — 시각이 초 단위라 같은 초는
    어느 쪽이 먼저인지 모른다. 사람 말은 부른 세션이 받은 것만 본다(`_texts`). 세션이 스스로 정한 것(`session-decided`)은 결정 답이
    아니다(이슈 #20836)."""
    unread, reached = _texts(conn, iid, caller)
    if unread:
        return f"아직 안 읽은 사람 말이 있다({unread}건) — 턴을 끝내면 들어온다. 읽고 원장에 옮긴 뒤 다시 넘겨라"
    at = tracker.log_last_at(conn, iid, secretary_ledger.LOG_HEAD)
    if not at:
        return "원장부터 갱신하라 — 갱신한 기록이 없다"
    answered = conn.execute("SELECT MAX(answered_at) FROM issue_decision WHERE issue_id=? AND COALESCE(answered_by,'')<>'session-decided'",
                            (int(iid),)).fetchone()[0]
    newer = [f"{name}({t[11:19]})" for name, t in (("사람 말", max(reached, default="")), ("결정 답", answered),
                                                   (RESULT_HEAD, tracker.log_last_at(conn, iid, RESULT_HEAD)))
             if t and t[:19] >= at[:19]]
    return f"원장부터 갱신하라 — 원장({at[11:19]})에 없는 것: {', '.join(newer)}" if newer else ""


def texts_after_ledger(conn, iid, caller):
    """세션 `caller`(bg id)에 온 사람 글 가운데 원장에 없는 것의 수 — 허가 때는 0 이었으므로, 새 세대를 기록할 때 세면 그 사이에
    옛 세대에 온 글이다(`issues._relay_left`)."""
    unread, reached = _texts(conn, iid, caller)
    at = tracker.log_last_at(conn, iid, secretary_ledger.LOG_HEAD) or ""
    return unread + sum(t[:19] >= at[:19] for t in reached)


def handover_prompt(conn, row, old):
    """옛 세대 `old`(bg id)가 넘기는 다음 세대의 발사문 전문. 발사 길과 같은 글이고, handoff-relay 는 실행기를 안 지나므로 기계
    자리표시를 여기서 채운다."""
    return prompt_pieces.fill_machine(
        build_prompt(conn, row, gen=generation(conn, row["id"]), handed=old)
        + issues.followup_block(row["id"], LAUNCH_OPTS["ctx_max"], 0, mode=MODE))


# ── 시작 ────────────────────────────────────────────────────────────────


def key_of(row):
    """조수 열쇠의 저장소 몫 — 태그의 `repo:<키>`, 없으면 ""(저장소를 안 단 옛 조수)."""
    return repos.tag_repo(row["tags"]) or ""


def default_key(conn):
    """저장소를 밝히지 않은 조수의 열쇠 — `REPO` 를 고를 수 있으면 `REPO`, 아니면 「저장소 없음」(`repos.NO_REPO`, 중립 작업
    폴더), 그것도 못 띄우면 `Refused`. 대체가 꼬리표 없음이 아닌 까닭은 꼬리표가 없으면 「안 정함」이라 새 세대 발사가 저장소를 묻는
    결정 카드에 걸려 서기 때문이다(이슈 #20179) — 표지를 달아야 사람 없이 새 세대가 중립 작업 폴더에서 뜬다."""
    try:
        repos.check_pick(conn, REPO, LAUNCH_OPTS["model"])
        return REPO
    except repos.PickRefused:
        pass
    try:
        repos.check_pick(conn, repos.NO_REPO, LAUNCH_OPTS["model"])
    except repos.PickRefused as e:
        raise Refused(repo_pick.refusal_text(e, "아무것도 만들지 않았다")) from None
    return repos.NO_REPO


def title_for(conn, key):
    """새로 만드는 조수 이슈의 제목 — `[조수] <저장소 이름>`. 찾기에는 쓰지 않는다(이름은 바뀐다, 판단 42)."""
    return TITLE_HEAD + (repos.NO_REPO_NAME if key == repos.NO_REPO else repos.names(conn).get(key, key))


def _open_rows(conn):
    """열린 조수 이슈 전부(태그 `조수`, `done` 아님) — 새것부터. 상태를 묻는 꼴은 `tempsec.open_rows` 와 같은 까닭이다."""
    return [r for r in conn.execute("SELECT id, tags FROM issue_task WHERE (state<'done' OR state>'done') AND instr(tags, ?) ORDER BY +id DESC",
                                    (secretary_ledger.TAG,)) if secretary_ledger.is_secretary(r)]


def _default_open(conn):
    """저장소를 밝히지 않은 찾기·시작의 열쇠 → `(열쇠, 열린 REPO 조수 행 또는 None)`. `find_open(conn, None)` 과 `start(repo=None)`
    가 이 한 곳을 지난다 — 둘이 갈라지면 찾기가 못 본 조수 옆에 시작이 둘째 조수를 세운다.

    `REPO` 열쇠의 열린 조수가 있으면 지금 고를 수 있는지와 상관없이 `REPO` 다(폴더 신뢰를 잠깐 잃어도 그 조수를 찾고, 띄워야 하면
    발사가 같은 까닭으로 거절한다 — 옆에 「저장소 없음」 조수를 새로 만들지 않는다). 신뢰 검사(`~/.claude.json` 읽기)도 이 흔한
    길에서는 하지 않는다. 그런 조수가 없을 때만 `default_key` 의 대체(`REPO` → 「저장소 없음」 → `Refused`)를 쓴다 — 대체는 만들 때의
    규칙이다."""
    for r in _open_rows(conn):
        if key_of(r) == REPO:
            return REPO, tracker.get(conn, r["id"])
    return default_key(conn), None


def find_open(conn, repo=None):
    """열린 조수 이슈 — 태그 `조수` 이고 열쇠(`key_of`)가 `repo` 이고 `done` 이 아닌 가장 새것 한 행, 없으면 None. 제목은 보지
    않는다. `repo` 가 None 이면 기본 열쇠(`_default_open`)다 — 만들 자리도 없으면 「저장소 없음」 열쇠로 찾는다(찾기는 거절하지 않는다).
    `repo:` 없이 `조수` 만 단 옛 조수(열쇠 "")는 기본 찾기에 잡히지 않는다(갈림길 F1) — `open_all` 의 끝 줄로만 선다."""
    if repo is None:
        try:
            repo, row = _default_open(conn)
        except Refused:
            repo, row = repos.NO_REPO, None
        if row is not None:
            return row
    for r in _open_rows(conn):
        if key_of(r) == repo:
            return tracker.get(conn, r["id"])
    return None


def open_all(conn):
    """열린 조수를 열쇠마다 가장 새것 하나씩 → 행 목록. 차례는 `config.MERGE_REPOS` 의 키 차례, 그 밖의 키는 이름 차례, 그 뒤
    「저장소 없음」, 그 뒤 빈 열쇠(저장소를 안 단 옛 조수)."""
    order = {k: n for n, k in enumerate(config.MERGE_REPOS)}
    seen = {}
    for r in _open_rows(conn):
        seen.setdefault(key_of(r), r["id"])

    def rank(key):
        return (2, "") if key == repos.NO_REPO else (3, "") if not key else (0, order[key]) if key in order else (1, key)
    return [tracker.get(conn, seen[k]) for k in sorted(seen, key=rank)]


def _generations(conn, iid, live):
    """산 세션(`sessguard.live_bound` 의 행) 가운데 조수 세대의 bg id — 새것부터. 이슈에 붙기만 한 세션은 뺀다. 잣대는
    `issues._secretary_generation` 과 같고 태그는 안 본다 — 태그를 뗀 이슈의 조수도 살아 있다. 넘겨받아 살려 둠이 켜진 행도 세대로
    친다 — 교체 때 발사 원장에 올리는 것만 실패했어도 조수다(`issues.schedule_prior_stop` 과 같다)."""
    ours = _ours(conn, iid)
    return [s["bg"] for s in live if s["bg"] in ours]


def _ours(conn, iid):
    """이슈의 세션 행 가운데 조수 세대의 bg id 모음 — 잣대는 `_generations` 의 설명이다."""
    return {s["bg_id"] for s in tracker.sessions_for(conn, iid)
            if sessionchat._forwardable(conn, s, True) or (s["origin"] == "inherit" and s["keep"])}


def _hidden(conn, rows, key):
    """`find_open(conn, key)` 가 못 찾는 그 열쇠의 조수 이슈(닫혔거나 조수 태그를 뗀 것 — 제목만 바꾼 열린 조수는 `find_open` 이
    찾는다)에 아직 산 조수가 있나 → 사유
    또는 "". 화면에서 닫아도 세션은 멈추지 않고 살려 둠도 그대로다. `rows` 는 등록부의 산 세션이다.

    보는 행은 같은 열쇠(`key_of`)의 행이고, 태그 `조수` 를 달았거나 제목이 `title_for(conn, key)` 인 것이다(갈림길 F2). `repo:` 태그까지
    바뀐 이슈의 산 조수는 다른 열쇠의 조수라 이 열쇠의 시작을 막지 않는다.

    지금 일을 시킬 수 없는 PC 의 조수(이슈 #20676)는 거기서 멈추라고 한다. 닿지 않는 PC 면 마지막 값에 그 세션이 없어도 막는데(`sessguard.lost_hold` 와 같다),
    가장 새 행 하나만 그렇게 묻는다 — 뒤의 조수는 만들 때 앞 조수를 묻고 났고, 옛 행마다 물으면 꺼 둔 PC 하나가 조수를 영영 못 만들게 한다. 다른 PC 로 옮겨 간 조수는 안 묻는다."""
    title = title_for(conn, key)
    newest = True
    for r in conn.execute("SELECT id, title, tags, state FROM issue_task WHERE title=? OR instr(tags, ?) ORDER BY +id DESC",
                          (title, secretary_ledger.TAG)).fetchall():
        if key_of(r) != key or (r["title"] != title and not secretary_ledger.is_secretary(r)):
            continue
        live = sessguard.live_bound(conn, r["id"], rows)
        bgs = _generations(conn, r["id"], live)
        if bgs:
            who = f"#{r['id']} 의 조수(세션 {', '.join(bgs)})"
            pc = next((s["pc"] for s in live if s["bg"] in bgs and s.get("pc")), "")
            if pc and (lost := sessguard.lost_why(pc)):
                return f"{who}가 아직 살아 있을 수 있다 — {lost}"
            if pc and sessguard.away_why(pc):
                return f"{who}가 {pc} 에 아직 살아 있다 — 여기서는 볼 수만 있다. {pc} 에서 그 세션을 멈춰라"
            how = "이슈를 다시 열거나" if r["state"] == "done" else "제목과 태그를 되돌리거나"
            return f"{who}가 {pc and pc + ' 에 '}아직 살아 있다 — {how} 그 세션을 멈춰라"
        if newest:
            newest = False
            ours = _ours(conn, r["id"])
            bound = [s for s in movedrow.stay(tracker.sessions_for(conn, r["id"])) if s["bg_id"] and s["bg_id"] in ours]
            if why := sessguard.lost_hold(conn, r["id"], rows, bound):
                return f"#{r['id']} 의 조수가 아직 도는지 모른다 — {why}"
    return ""


def _guard(conn, iid, key):
    """산 세션 가드의 답. 아직 이슈가 없으면(`iid` None) 세션 등록부를 읽어 그 열쇠의 다른 이슈에 산 조수가 있는지 본다(`_hidden`)."""
    if iid is not None:
        return sessguard.check_start(conn, iid, there=None)
    try:
        why = _hidden(conn, sessguard.registry_rows(), key)
    except sessguard.RegistryError as e:
        return sessguard.Verdict(False, f"세션 레지스트리를 못 읽었다 — {e}", error=str(e))
    return sessguard.Verdict(not why, why)


def _current(conn, iid, v):
    """가드가 막은 답 `v` 에서 지금 조수 세대의 bg id, 없으면 "". 인계 중이면 산 새 세대다 — 옛 세대를 답하면 살려 둠이 켜져 예약된
    정지가 취소된다."""
    if not v.lease:
        return next(iter(_generations(conn, iid, v.live)), "")
    new = v.lease["new_bg"]
    try:
        return new if new and any(r["bg"] == new for r in sessguard.registry_rows()) else ""
    except sessguard.RegistryError:
        return ""


def _tags_for(key):
    """새로 만드는 조수 이슈의 태그 — `조수` + `repo:<키>`. 팀 판정은 보지 않는다 — `teamsync.judge` 가 조수·임시 조수 태그를 팀
    판정에서 빼므로(#20243 작업 1) 팀 저장소의 키를 달아도 이 관제소의 이슈로 남는다."""
    return repos.with_tag(secretary_ledger.TAG, key)


def _create(conn, key):
    """조수 이슈를 만든다 → 행. 본문은 안내 한 줄과 빈 원장, 담당은 `me`(담당이 비면 이슈 정리자가 「처리」로 띄운다)."""
    body = issues._apply_marked(INTRO, secretary_ledger.BEGIN, secretary_ledger.END, secretary_ledger.HEAD, secretary_ledger.EMPTY)
    iid = tracker.create(conn, title_for(conn, key), body=body, tags=_tags_for(key), owner="me", size="S")
    if iid is None:
        raise Refused("이슈를 만들지 못했다", 500)
    tracker.set_launch_preset(conn, iid, model=LAUNCH_OPTS["model"], effort=LAUNCH_OPTS["effort"])
    return tracker.get(conn, iid)


def _keep(conn, iid, bg):
    """살려 둠을 켠다(멱등) → 답의 `kept`·`note` 칸."""
    try:
        if issues._keep_session(conn, iid, bg)[0]:
            return {"kept": True, "note": ""}
        why = f"세션 {bg} 행이 없다"
    except sqlite3.Error as e:
        why = str(e) or e.__class__.__name__
    return {"kept": False, "note": f"살려 둠을 켜지 못했다 — {why}"}


def _unknown(repo):
    return Refused(f"모르는 저장소다: {repo} — 아무것도 만들지 않았다", 400)


def start(conn, *, repo=None, launch=None, guard=None, before=None):
    """조수 시작 한 번 → 결과 사전. 그 저장소(`repo`, None 이면 `_default_open`)의 조수 이슈가 없으면 만들고, 산 세션이 없으면
    띄운다. 이슈가 없는데 시작할 수 없으면 `Refused` 를 올린다(아무것도 안 만들었다). 있는 이슈의 저장소는 바꾸지 않는다.

    밝힌 `repo` 를 못 고르면(`repos.check_pick`) 「저장소 없음」으로 대체하지 않고 `Refused` 다 — 그 열쇠의 열린 조수가 이미 있어도
    그렇다(갈림길 F3). 키 꼴(`repos.KEY_RE`)이 아니거나 등록에 없으면 400 이다.

    칸: `issue`·`created`(이번에 만들었나)·`launched`·`existing`(산 세션이 있어 안 띄웠다)·`bg`·`kept`(살려 둠이 켜졌나)·`note`.
    띄우지 못했으면 `refused`(아무것도 안 떴다) 또는 `failed`(시도했는데 실패)가 서고 `reason`·`maybe`(떠 있을 수도 있다)가
    실린다 — 이슈는 남고 다시 부르면 같은 이슈에 띄운다.

    `before(conn, 이슈)` 는 산 세션이 없음을 잠금 안에서 본 뒤, 발사문을 짓기 전에 돈다(새벽 교체의 하루 접기).
    `launch`·`guard` 는 시험이 갈아 끼우는 자리다(기본 `issues._launch_core`·`_guard` — 가드는 `(conn, 이슈, 열쇠)` 를 받는다).
    `sqlite3.Error` 는 올린다."""
    launch, guard = launch or issues._launch_core, guard or _guard
    if repo is None:
        key = _default_open(conn)[0]          # 열린 `REPO` 조수가 있으면 신뢰를 잃었어도 `REPO` — 「저장소 없음」 둘째 조수를 안 만든다
    elif not isinstance(repo, str) or not repos.KEY_RE.fullmatch(repo):
        raise _unknown(repo)                 # 잠금 파일 이름이 되기 전에 막는다
    else:
        key = repo
    with _start_lock(key), tracker.manual_launch():   # 사람 발사 — 팀 번호 이슈의 담당을 넘겨받는다(세션이 부른 CLI 는 빼고)
        if repo is not None:
            _check_pick(conn, key)
        return _start_locked(conn, key, launch, guard, before)


def _check_pick(conn, key):
    if _goes_far(conn, key):
        return
    try:
        repos.check_pick(conn, key, LAUNCH_OPTS["model"])
    except repos.PickRefused as e:
        raise Refused(repo_pick.refusal_text(e, "아무것도 만들지 않았다"), e.code) from None


def start_issue(conn, iid, *, launch=None, guard=None):
    """그 조수 이슈에 새 세션을 띄운다 → `start` 와 같은 사전(이슈 #20914, 꺼진 조수 대화의 「조수 시작」). `start` 는 이슈를 열쇠로 골라, 저장소를
    안 정한 옛 조수(빈 열쇠)를 부르면 기본 조수가 대신 뜬다. 여기는 늘 이 이슈다. 열린 조수가 아니거나 같은 열쇠의 더 새 조수가 있으면 `Refused` 다 —
    한 저장소에 조수가 둘 뜨지 않는다. 빈 열쇠는 중립 작업 폴더에서 뜨고 꼬리표는 그대로다."""
    row = _open_secretary(conn, iid)
    if row is None:
        raise Refused(f"#{iid} 은 열린 조수가 아니다 — 아무것도 띄우지 않았다")
    key = key_of(row)
    if key and not repos.KEY_RE.fullmatch(key):
        raise _unknown(key)
    with _start_lock(key or UNDECIDED_LOCK), tracker.manual_launch():
        now = find_open(conn, key)
        if now is None or now["id"] != row["id"]:
            raise Refused(f"지금 조수는 #{now['id']} 이다 — 아무것도 띄우지 않았다" if now else f"#{iid} 은 열린 조수가 아니다 — 아무것도 띄우지 않았다")
        if key:
            _check_pick(conn, key)
        return _start_locked(conn, key, launch or issues._launch_core, guard or _guard, None)


def _goes_far(conn, key):
    """그 열쇠의 열린 조수가 다른 PC 에서 뜰 차례인가(이슈 #20676, `sessguard.launch_pc`) — 그러면 이 PC 의 폴더로 거절하지 않는다. 그 PC 의 폴더는
    발사 알맹이(`issues._place`)가 본다. 다른 PC 가 없으면 SQL 이 없고, 못 읽었으면 거짓이다: 바로 뒤의 가드가 까닭을 말한다."""
    try:
        row = find_open(conn, key) if sessguard.has_far() else None
        return row is not None and bool(sessguard.launch_pc(conn, row["id"]))
    except sessguard.RegistryError:
        return False


def _start_locked(conn, key, launch, guard, before):
    row = find_open(conn, key)
    out = {"issue": row["id"] if row else None, "created": row is None, "launched": False, "existing": False, "bg": "",
           "kept": False, "note": ""}
    v = guard(conn, out["issue"], key)
    if not v.ok:
        if row is None:
            raise Refused(f"{v.reason}. 아무것도 만들지 않았다")
        bg = _current(conn, row["id"], v)
        if bg:                   # 살려 둠은 다시 켠다 — 안 켜진 채 「살아 있다」고 답하면 배치 정리가 멈춘다
            return {**out, "existing": True, "bg": bg, **_keep(conn, row["id"], bg)}
        guest = ". 이슈에 붙기만 한 세션이라 조수가 아니다 — 그 세션을 멈추고 다시 시작한다" if v.live else ""
        return {**out, "refused": True, "reason": v.reason + guest, "maybe": False}
    if row is None:
        row = _create(conn, key)
        out["issue"] = row["id"]
    iid = row["id"]
    if before:
        before(conn, iid)
    res = launch(conn, iid, row, {**LAUNCH_OPTS, **({} if key else {"place": "neutral"})}, build_prompt(conn, row, gen=generation(conn, iid)))
    if res.kind != "ok":
        issues._log_launch_fail(conn, iid, res.reason, res.maybe, res.unsure)
        # 떠 있을 수도 있으면 세션 id 를 싣는다 — 기록이 없어 가드가 못 보니, 다시 누르면 중복이다
        return {**out, "refused" if res.kind == "refuse" else "failed": True, "reason": res.reason, "maybe": res.maybe,
                "bg": res.bg or ""}
    # 진짜 발사 알맹이는 이미 켰다(`issues.keep_if_secretary`). 답이 실제 상태를 말하게 한 번 더 켠다
    out.update(launched=True, bg=res.bg, **_keep(conn, iid, res.bg))
    try:
        tracker.add_log(conn, iid, f"{LOG_HEAD} 세션 {res.bg} — {'살려 둠 켬' if out['kept'] else out['note']}")
    except sqlite3.Error as e:   # 세션은 떴다 — 올리면 부른 쪽이 발사 실패로 읽는다
        print(f"[secretary] 시작 기록을 못 남겼다(#{iid}): {e}", file=sys.stderr, flush=True)
    return out


# ── 새벽 교체 ───────────────────────────────────────────────────────────


def renew_text(iid, bg, *, day=True):
    """조수에게 교체를 시키는 글. 걸음을 다 적는다 — 지금 세대는 새 지침이 나오기 전에 떴을 수 있다. `day` 거짓이 낮 교체다 —
    머리가 `SWAP_HEAD` 이고 `--day` 를 시키지 않는다(낮에 「끝」 행을 지우면 그날 끝난 일을 못 센다 — 새벽 교체가 센다)."""
    head = RENEW_HEAD if day else SWAP_HEAD
    if day:
        step1 = (f"1. 원장을 갱신한다. 끝난 일은 지우지 말고 「끝」 행으로 둔 채 `{{wd_bin}}/secretary-ledger {iid} --file <원장.md> --day` 로 "
                 f"보낸다. 관제소가 세어 `{secretary_ledger.DAY_HEAD}` 줄을 남기고 「끝」 행을 지운다. 그 뒤에 원장을 또 고치면 세어진 「끝」 행을 다시 넣지 "
                 "말고 `--day` 없이 보낸다.\n")
    else:
        step1 = (f"1. 원장을 갱신한다. 끝난 일은 지우지 말고 「끝」 행으로 둔 채 `{{wd_bin}}/secretary-ledger {iid} --file <원장.md>` 로 보낸다. "
                 "`--day` 는 붙이지 않는다 — 낮에 「끝」 행을 지우면 그날 끝난 일을 못 센다. 새벽 교체가 하루 몫으로 센다.\n")
    return (f"{head} 관제소 배치가 세션 {bg} 에 보낸 글이다. 사람 말이 아니니 원장에 적지 말고, 세대를 넘긴 뒤에 보여도 새 세대에 "
            "전하지 마라. 하던 일이 있으면 그것부터 원장에 옮긴다.\n" + step1 +
            f"2. 그 결과를 본 다음, 따로 `handoff-relay --ledger {iid}` 를 부른다. 거절하면 적힌 까닭대로 고치고 다시 부른다.\n"
            "그 사이에 사람 글이 왔으면 넘기기 전에 처리하고, 답 내용을 대화 글로 쓴다. 원장 행에만 적은 답은 사람이 못 본다.\n"
            "사람에게 알림을 보내지 않는다.")


def _fold_day(conn, iid):
    """꺼진 조수의 원장을 대신 접는다 — `secretary-ledger --day` 와 같은 일이다. 표가 깨졌으면 손대지 않는다. `[조수 원장]` 줄은 남기지
    않는다 — 조수가 갱신한 것이 아니라서, 남기면 그 앞에 온 결정 답이 원장에 있는 것으로 보인다."""
    body = tracker.get(conn, iid)["body"]
    table = secretary_ledger.section(body)
    rows, errs = secretary_ledger.validate(table)
    if errs:
        return
    folded = secretary_ledger.without_done(table)
    if folded == table or tracker.update(conn, iid, body=issues._apply_marked(
            body, secretary_ledger.BEGIN, secretary_ledger.END, secretary_ledger.HEAD, folded)):
        issues.log_secretary_day(conn, iid, rows)


def _human_first(conn, sid):
    """이 세션에 사람 글이 걸려 있나 — 「끝난 뒤 보내기」로 들고 있거나 방금 넣었다. 등록부는 글을 넣은 직후에도 잠깐 「쉬는 중」이라
    이것을 안 보면 사람 부탁과 새벽 글이 한 턴에 겹쳐, 부탁이 원장의 행으로만 남고 그 세대가 끝난다. 임시 조수에게 준 글(`temp`·
    `given`·`unsure`, 이슈 #20111 판 3)은 이 세션에 가지 않으므로 세지 않는다 — 조수 차례로 돌아오면 `after` 로 선다. 임시저장과 예약
    (이슈 #20289), 받아쓰는 중인 음성(이슈 #20346)도 아직 안 걸렸으니 세지 않는다. 몇 초 들고 있는 글(`hold`, 이슈 #20705)은 곧 이 세션에
    가니 센다."""
    return conn.execute("SELECT 1 FROM issue_session_chat WHERE sid=? AND (state IN ('after','hold')"
                        f" OR (updated>=? AND {tracker.CHAT_NOT_PRE} AND state NOT IN ('temp','given','unsure'))) LIMIT 1",
                        (sid, work._now(-dispatch.IDLE_POLL_SEC))).fetchone() is not None


def _open_secretary(conn, iid):
    """`iid` 가 열린 조수 이슈면 그 행, 아니면 None."""
    row = tracker.get(conn, iid)
    return row if row is not None and row["state"] != "done" and secretary_ledger.is_secretary(row) else None


def renew(conn, *, iid=None, only="", launch=None, post=None):
    """새벽 교체 한 번 → (결과, 한 줄, bg). 결과는 `ok`(시켰거나 띄웠거나 할 일이 없다)·`busy`(조수가 일하는 중이거나 사람
    글이 먼저이거나 그 PC 에 닿지 않아 아무것도 안 했다)·`fail` 이다. 교체는 조수가 자기 턴에서 한다 — 여기는 글을 넣고 돌아온다.

    글은 사람이 보낸 글 표(`issue_session_chat`)에 남기지 않는다. 그 표는 알림과 내 글 찾기가 사람 말로 센다.

    `iid` 가 None 이면 기본 열쇠의 조수(`find_open(conn)`), 있으면 그 이슈만 본다(열린 조수가 아니면 할 일이 없다). 꺼진 조수는
    그 조수의 열쇠(`key_of`)로 `start` 해 띄운다 — 빈 열쇠 옛 조수(갈림길 F1)는 `start` 가 거절해 「띄우지 못했다」가 된다.

    `only` 는 앞서 본 세대다(`run_renew`). 그 사이 다른 세대가 떴으면 이미 바뀐 것이라 시키지 않는다. 조수 이슈가 없으면 만들지
    않는다 — 이 잡은 조수를 안 쓰는 관제소에도 켜져 있다. `launch`·`post` 는 시험이 갈아 끼우는 자리다."""
    if iid is None:
        row = find_open(conn)
        if row is None:
            return "ok", "열린 조수 이슈가 없다 — 할 일이 없다", ""
    else:
        row = _open_secretary(conn, iid)
        if row is None:
            return "ok", f"#{iid} 은 열린 조수가 아니다 — 할 일이 없다", ""
    iid = row["id"]
    v = sessguard.check_start(conn, iid, there=None)
    if v.ok:
        why = launchgate.block(conn, row, by="daily")
        if why:
            return "ok", f"#{iid} 조수가 꺼져 있고 띄우지 않는다 — {why}", ""
        # 새 세대가 뜰 PC 가 폴더를 아직 안 알렸다 — `start` 가 거절하면 다시 볼 때마다 실패 줄이 남는다
        refused = issues._place(conn, iid)[2] if sessguard.has_far() else None
        if refused is not None and launchgate.is_far(refused.reason):
            return "busy", f"#{iid} 조수를 아직 못 띄운다 — {refused.reason}", ""
        try:                        # 올리면 `run_batch` 가 다른 조수를 못 돈다
            got = start(conn, repo=key_of(row), launch=launch, before=_fold_day)
        except Refused as e:
            return "fail", f"#{iid} 조수를 띄우지 못했다 — {e}", ""
        if got["existing"]:         # 그 사이 사람이 띄웠거나 앞의 조회가 놓쳤다 — 산 조수로 다시 본다
            return "busy", f"#{iid} 조수(세션 {got['bg']})가 살아 있다 — 다시 본다", got["bg"]
        if got["launched"]:
            return "ok", f"#{iid} 조수가 꺼져 있어 원장으로 새 세대를 띄웠다 — 세션 {got['bg']}", got["bg"]
        if not got["maybe"] and launchgate.is_far(got["reason"]):          # 띄우는 순간에 길이 닫혔다
            return "busy", f"#{iid} 조수를 아직 못 띄운다 — {got['reason']}", ""
        maybe = " (떠 있을 수도 있다 — /sessions 에서 본다)" if got["maybe"] else ""
        return "fail", f"#{iid} 조수를 띄우지 못했다 — {got['reason']}{maybe}", ""
    if v.lease:
        return "ok", f"#{iid} 이미 세대를 바꾸는 중이다", ""
    if launchgate.is_far(v.reason):           # 그 PC 에 닿을 때까지 기다린다(이슈 #20676)
        why = v.reason
        if sessguard.UNLISTED_TAIL in why:          # 돌아올 PC 가 아니다
            return "ok", f"#{iid} 조수를 저절로 못 바꾼다 — {why}", ""
        return "busy", f"#{iid} 조수를 아직 못 바꾼다 — {why}", next((s["bg"] for s in v.live), "")
    gens = _generations(conn, iid, v.live)
    if not gens:
        return "fail", f"#{iid} 산 조수를 못 찾았다 — {v.reason}", ""
    if only and only not in gens:
        return "ok", f"#{iid} 이미 다음 세대로 바뀌었다 — 세션 {gens[0]}", gens[0]
    s = next(x for x in v.live if x["bg"] == gens[0])
    if sessionchat.turn_busy(s["status"]):
        return "busy", f"#{iid} 조수(세션 {s['bg']})가 일하는 중이다 — 턴이 끝나면 시킨다", s["bg"]
    if _human_first(conn, s["sid"]):
        return "busy", f"#{iid} 조수(세션 {s['bg']})에 사람이 보낸 글이 먼저다 — 그 턴이 끝나면 시킨다", s["bg"]
    how, line, _ = _tell(conn, iid, s, head=RENEW_HEAD, text=renew_text(iid, s["bg"]), post=post)
    return how, f"#{iid} {line}", s["bg"]


def _tell(conn, iid, s, *, head, text, post=None, note=""):
    """산 조수 `s` 에 교체 글 `text` 를 넣고 로그를 남긴다 → (결과, 한 줄, bg) — 새벽 교체(`renew`)와 낮 교체(`swap_pass`)가 같이 쓴다.
    한 줄은 `#이슈 ` 머리가 없다(부르는 쪽이 붙인다). 결과는 `ok`(시켰다)·`busy`(넣는 순간에 그 PC 의 길이 닫혔다)·`fail`(글을 못 넣었거나 승인 창에 걸렸다)이고 `busy` 와 `fail` 은 로그를
    남기지 않는다 — 부르는 쪽이 제 머리로 적는다. `note` 는 성공 로그 끝에 붙는 말(낮 교체가 시킨 까닭)이다."""
    try:
        if not s["sock"]:
            raise peersock.PeerError("수신 소켓이 없다")
        try:
            sessionctl.release(conn, s["sid"])     # 사람이 멈춘 채 둔 세션이면 멈춤 표식이 이 턴의 첫 도구를 막는다
        except sessionctl.Stuck as e:
            shut = sessionchat.shut_why(s["sid"])
            return "busy" if shut else "fail", f"조수(세션 {s['bg']})에 교체를 안 시켰다 — {shut or e}", s["bg"]
        mark = transcript.delivery_mark(s["sid"])
        (post or dispatch.post_chat)(s["sock"], text)
    except peersock.PeerError as e:
        if s.get("pc") and isinstance(e, peersock.Unsure):
            return "fail", f"조수(세션 {s['bg']})에 {UNSURE_NOTE} — {e}", s["bg"]
        shut = sessionchat.put_off(e)
        return "busy" if shut else "fail", f"조수(세션 {s['bg']})에 글을 못 넣었다 — {shut and sessionchat.shut_why(s['sid']) or e}", s["bg"]
    sessionchat._after_mark(s["sid"], time.monotonic())
    # 다른 PC 의 기록에는 그 PC 의 자리로 채운 글이 선다 — 안 채운 글이면 자리표시 앞까지로 찾는다
    if transcript.watch_delivery(mark, text if s.get("pc") else prompt_pieces.fill_machine(text)) == "held":
        word = head.strip("[]").split()[0]
        return "fail", f"{word} 글이 조수(세션 {s['bg']})의 승인 창에 걸렸다 — 그 세션에서 승인하면 넘긴다", s["bg"]
    tracker.add_log(conn, iid, f"{head} 세션 {s['bg']} 에 원장 갱신과 교체를 시켰다" + (f" — {note}" if note else ""))
    return "ok", f"조수(세션 {s['bg']})에 교체를 시켰다", s["bg"]


def _queue_renew(conn, iid, bg):
    """일하는 조수 하나의 몫 대기 일 — 같은 조수 몫이 이미 서 있으면 넣지 않는다."""
    if conn.execute("SELECT 1 FROM work WHERE kind=? AND issue_id=? AND state IN ('queued','leased','started')",
                    (RENEW_KIND, iid)).fetchone() is None:
        work.enqueue(conn, RENEW_KIND, {"bg": bg, "iid": iid, "give_up": work._now(RENEW_MAX_SEC)},
                     executor_id=work.LOCAL_EXECUTOR, issue_id=iid, not_before=work._now())


def run_batch():
    """배치 명령 잡 `secretary-renew` 의 몸 → (ok, 한 줄). 열린 조수(`open_all`, 저장소마다 하나)를 차례로 교체한다 — 잡은 하나다.
    일하는 조수는 그 조수 몫 콘솔 대기 일로 넘기고 다음 조수로 간다. 한 조수에서 예외가 나도 그 조수만 실패로 적고 다음 조수로
    간다. 줄은 조수마다 `; ` 로 잇고, 하나라도 못 했으면 ok 거짓."""
    conn = tracker.connect()
    try:
        rows = open_all(conn)
        if not rows:
            return True, "열린 조수 이슈가 없다 — 할 일이 없다"
        ok, lines = True, []
        for row in rows:
            try:
                how, line, bg = renew(conn, iid=row["id"])
                if how == "busy":
                    _queue_renew(conn, row["id"], bg)
            except Exception as e:           # DB 잠김 같은 조수 하나의 탈이 뒤 조수의 교체를 막지 않는다
                try:                         # 커밋 안 된 반쪽 쓰기가 다음 조수의 커밋에 실려 나가지 않게
                    conn.rollback()
                except sqlite3.Error:
                    pass
                how, line = "fail", f"#{row['id']} 새벽 교체 오류 — {str(e) or e.__class__.__name__}"
            ok = ok and how != "fail"
            lines.append(line)
        return ok, "; ".join(lines)
    finally:
        conn.close()


def _renew_target(conn, p):
    """대기 일이 볼 조수 이슈 번호, 없으면 None. 판 1 앞의 옛 대기 일은 `iid` 가 없다 — 세대 `bg` 가 그 조수의 세션인 열린 조수,
    그것도 없으면 기본 조수다."""
    if p.get("iid"):
        return p["iid"]
    for row in _open_rows(conn):
        if any(s["bg_id"] == p["bg"] for s in tracker.sessions_for(conn, row["id"])):
            return row["id"]
    row = find_open(conn)
    return row["id"] if row else None


def run_renew(p):
    """대기 일 `secretary_renew` 하나 → `(값, 끝 상태, 결과)`(`work.register` 꼴). 조수의 턴이 끝날 때까지 다시 보고, 끝나면 시킨다.
    배치 이력은 이미 닫혔으므로 못 하면 그 조수 이슈에 까닭을 남긴다. 뜻밖의 DB 오류도 기한까지 다시 본다."""
    conn = tracker.connect()
    try:
        iid = None
        try:
            iid = _renew_target(conn, p)
            how, line, _bg = renew(conn, iid=iid, only=p["bg"])
        except sqlite3.Error as e:
            how, line = "busy", f"DB 오류 — {e}"
        if how == "busy":
            if work._now() < p["give_up"]:
                return (False, line), "held", {"retry_sec": dispatch.IDLE_POLL_SEC, "reason": line}
            how, line = "fail", line if launchgate.is_far(line) else sessionchat.AFTER_TIMEOUT
        if how == "fail":
            row = _open_secretary(conn, iid) if iid is not None else find_open(conn)
            if row is not None:
                tracker.add_log(conn, row["id"], f"{RENEW_HEAD} {'됐는지 모른다' if UNSURE_NOTE in line else '못 했다'} — {line}")
        return (how == "ok", line), "done" if how == "ok" else "failed", {"reason": line}
    finally:
        conn.close()


work.register(RENEW_KIND, lambda p: run_renew(p))


# ── 낮 교체 ─────────────────────────────────────────────────────────────
# 쉬는 조수는 60분이면 데몬이 끈다 — 그래서 낮 교체가 볼 수 있는 때는 조용한 지 30분에서 60분 사이뿐이고, 꺼진 조수는 새벽 교체가
# 원장으로 새로 띄운다. 켜고 끄기와 이력은 잡 `secretary-swap`(`batch.secretary_swap_tick`)이 들고, 이 아래는 무엇을 시킬지의 판정이다.


def _dawn_near(conn, now):
    """새벽 교체 잡이 `SWAP_DAWN_SEC` 안에 도나. 잡이 꺼졌거나 켜진 스케줄이 없으면 아니다. 방금 지난 슬롯도 10분(배치 tick 하나)은 센다 —
    그 슬롯을 집을 tick 이 아직 안 왔을 수 있다."""
    import batch            # 함수 안 — batch 가 이 모듈을 싣는다
    slot = batch.catalog_next_run(conn, "secretary-renew", datetime.datetime.fromtimestamp(now - 600))
    return slot is not None and slot.timestamp() - now <= SWAP_DAWN_SEC


def _swap_why(conn, row, *, at, idle_min, now):
    """낮 교체로 이 조수에게 시킬까 → `(산 세션 행, "맥락 148k · 34분 조용")`, 시키지 않으면 `(None, 까닭)`. 까닭은 「지금 실행」이
    조수마다 한 줄로 답하는 글이다. 싼 것부터 차례로 본다 — 앞의 것이 서면 기록은 읽지 않는다. `now` 는 epoch 초다."""
    iid = row["id"]
    why = launchgate.block(conn, row, by="daily")
    if why:
        return None, why
    v = sessguard.check_start(conn, iid, there=None)
    if v.ok:
        return None, "꺼져 있다 — 새벽 교체가 맡는다"
    if v.lease:
        return None, "세대를 바꾸는 중이다"
    gens = _generations(conn, iid, v.live)
    if not gens:
        return None, v.reason
    s = next(x for x in v.live if x["bg"] == gens[0])
    if why := sessguard.away_why(s.get("pc") or ""):
        return None, why
    if sessguard.in_terminal(s):
        return None, "사람 터미널에 켜져 있다"
    if sessionchat.turn_busy(s["status"]):
        return None, "일하는 중이다"
    if _dawn_near(conn, now):
        return None, "곧 새벽 교체다"
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - SWAP_DAWN_SEC))
    if conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND instr(text, ?)=1 AND at>? LIMIT 1",
                    (iid, f"{RENEW_HEAD} 세션 {s['bg']} ", since)).fetchone():
        return None, "방금 새벽 교체를 시켰다"                    # 한참 뒤에도 그 세대면 새벽에 못 넘긴 것이라 다시 시킨다
    try:                                # `live_bound` 행에는 상태가 된 때와 세션이 선 때가 없다
        reg = next((r for r in sessguard.registry_rows() if r["sid"] == s["sid"]), None)
    except sessguard.RegistryError as e:
        return None, f"세션 레지스트리를 못 읽었다 — {e}"
    if reg is None or not reg["status_at"]:
        return None, "쉰 때를 모른다"
    quiet = int((now - reg["status_at"] / 1000) // 60)
    if now - reg["status_at"] / 1000 < idle_min * 60:
        return None, f"{max(quiet, 0)}분 조용하다({idle_min}분부터)"
    path = transcript.path_sure(s["sid"])
    rows = transcript.tail_rows(path) if path else []
    ctx = next((c for c in (transcript.ctx_of(r) for r in reversed(rows) if r.get("type") == "assistant") if c is not None), None)
    if ctx is None:
        return None, "맥락을 못 읽었다"
    if ctx < at:
        return None, f"맥락 {ctx // 1000}k(문턱 {at // 1000}k)"
    first = transcript.first_ctx(path)
    if first is not None and ctx < first * SWAP_GROWTH:         # 갓 뜬 세대는 첫 요청이 이미 6만~8만이라 문턱을 넘기 쉽다
        return None, f"갓 뜬 세대다(첫 요청 {first // 1000}k, 지금 {ctx // 1000}k)"
    if transcript.limit_case(rows):
        return None, "한도나 로그인 끊김으로 서 있다"
    run = bgtasks.running(path, reg["started_at"])
    if run is None:
        return None, "배경 작업을 못 읽었다"
    if run["items"] or run["subs"]:
        return None, "배경 작업이 돈다"
    if _human_first(conn, s["sid"]):
        return None, "사람이 보낸 글이 먼저다"
    if conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND instr(text, ?)=1 LIMIT 1",
                    (iid, f"{SWAP_HEAD} 세션 {s['bg']} ")).fetchone():
        return None, "이 세대엔 이미 시켰다"                      # 못 시켰다는 줄도 센다 — 넘기기가 거절되는 조수에게 10분마다 시키지 않는다
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    n = conn.execute("SELECT COUNT(*) FROM issue_log WHERE issue_id=? AND instr(text, ?)=1 AND substr(at, 1, 10)=?",
                     (iid, SWAP_HEAD, today)).fetchone()[0]
    if n >= SWAP_PER_DAY:
        return None, f"오늘 상한({SWAP_PER_DAY}번)"
    return s, f"맥락 {ctx // 1000}k · {quiet}분 조용"


@contextlib.contextmanager
def _swap_lock():
    """낮 교체의 한 조수 몫을 한 줄로 세운다 — 10분 tick 과 「지금 실행」이 겹쳐 같은 세대에 두 번 시키지 않게. 잡았으면 True, 다른 회차가
    쥐고 있으면 기다리지 않고 False 를 낸다(콘솔 밖 프로세스끼리라 파일로 잠근다)."""
    with open(f"{tracker.DB_PATH}.secretary-swap.lock", "a", encoding="utf-8") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def swap_pass(conn, *, now=None, post=None, quiet=False):
    """낮 교체 한 번 → (시킨 수, 못 한 수, 줄 목록). 열린 조수(`open_all`)마다 `_swap_why` 로 보고, 시킬 조수에게 글을 넣는다. 글을 못 넣었으면
    그 세대의 `[낮 교체] … 못 시켰다` 로그를 남긴다 — 그 줄이 다시 시키는 것을 막는다. 한 조수의 예외는 그 조수만 실패로 적고 다음으로 간다.
    `now` 는 epoch 초, `quiet` 면 시키지 않은 조수의 줄을 뺀다 — 10분 tick 이 이력에 시켰거나 못 한 줄만 싣는다. `post` 는 시험이 갈아 끼운다."""
    now = time.time() if now is None else float(now)
    at = int(defaults.get(conn, "secretary.swap_at"))
    if not at:
        return 0, 0, ["설정에서 낮 교체를 껐다"]
    idle = defaults.get(conn, "secretary.swap_idle")
    rows = open_all(conn)
    if not rows:
        return 0, 0, ["열린 조수 이슈가 없다 — 할 일이 없다"]
    sent = failed = 0
    lines = []
    for row in rows:
        iid = row["id"]
        try:
            with _swap_lock() as got:
                if not got:
                    lines.append("다른 회차가 보는 중이다")
                    break
                s, why = _swap_why(conn, row, at=at, idle_min=idle, now=now)
                if s is None:
                    if not quiet:
                        lines.append(f"#{iid} 시키지 않는다 — {why}")
                    continue
                how, line, bg = _tell(conn, iid, s, head=SWAP_HEAD, text=renew_text(iid, s["bg"], day=False), post=post, note=why)
                if how == "ok":
                    sent += 1
                    lines.append(f"#{iid} {line} — {why}")
                elif how == "busy":                 # 길이 닫혔다 — 다음 차례에 다시 본다
                    lines += [] if quiet else [f"#{iid} {line}"]
                else:
                    failed += 1
                    told = "시켰는지 모른다" if UNSURE_NOTE in line else "못 시켰다"
                    tracker.add_log(conn, iid, f"{SWAP_HEAD} 세션 {bg} 에 {told} — {line}")
                    lines.append(f"#{iid} {line}")
        except Exception as e:                  # DB 잠김 같은 조수 하나의 탈이 뒤 조수를 막지 않는다 — 로그를 못 남겼으니 다음 tick 이 다시 본다
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            failed += 1
            lines.append(f"#{iid} 낮 교체 오류 — {str(e) or e.__class__.__name__}")
    return sent, failed, lines


def run_swap(now=None):
    """배치 명령 잡 `secretary-swap` 의 몸 → (ok, 한 줄). 「지금 실행」과 스케줄 실행이 부른다(10분 tick 은 `batch.secretary_swap_tick`). 줄은 조수마다
    `; ` 로 잇고, 하나라도 못 했으면 ok 거짓. 조수가 없으면 `run_batch` 와 같은 글이다."""
    conn = tracker.connect()
    try:
        _sent, failed, lines = swap_pass(conn, now=now)
        return failed == 0, "; ".join(lines) or "열린 조수 이슈가 없다 — 할 일이 없다"
    finally:
        conn.close()


# ── API·화면 손잡이 ───────────────────────────────────────────────────────

_ANSWER = ("issue", "created", "launched", "existing", "bg", "kept", "note")


def handle_api(repo=None, *, iid=None):
    """POST /api/secretary/start → (코드, 응답 사전). `repo` 는 저장소 키(None 이면 기본 조수), `iid` 를 주면 그 조수 이슈다(`start_issue`). 칸은 `ok`·`url` 과 `start` 의
    칸이고 실패면 `error`(이슈가 있으면 나머지 칸도)다. 떴거나 산 세션이 있으면 200, 거절 409(모르는 저장소 400), 발사 실패 502,
    떠 있을 수도 있으면(`maybe`) 500, DB 오류 500."""
    try:
        conn = tracker.connect()
        try:
            got = start(conn, repo=repo) if iid is None else start_issue(conn, iid)
        finally:
            conn.close()
    except Refused as e:
        return e.code, {"ok": False, "error": str(e)}
    except sqlite3.Error as e:
        return 500, {"ok": False, "error": f"DB 오류 — {e}"}
    obj = {"ok": True, "url": f"{config.OPS_SVC_BASE.rstrip('/')}/issues/{got['issue']}", **{k: got[k] for k in _ANSWER}}
    if got["launched"] or got["existing"]:
        return 200, obj
    code = 409 if got.get("refused") else 500 if got["maybe"] else 502
    return code, {**obj, "ok": False, "error": got["reason"], "maybe": got["maybe"]}


def handle_form(repo=None, *, iid=None, want_json=False):
    """POST /secretary/start(화면 폼, 토큰은 라우트가 쟀다) → (코드, 본문, 302 목적지). 떴거나 산 세션이 있으면 조수 대화
    (`/secretary/<번호>`, 이슈 #20111 판 3)로, 그 밖은 알림 화면이다. `want_json`(요청 머리 `Accept: application/json`)이면
    `handle_api` 의 답을 JSON 글로 그대로 낸다(목적지 ""). `iid` 는 꺼진 조수 대화의 「조수 시작」이 싣는 이슈 번호다(이슈 #20914)."""
    code, obj = handle_api(repo, iid=iid)
    if want_json:
        return code, json.dumps(obj, ensure_ascii=False), ""
    if obj["ok"]:
        return 302, "", f"/secretary/{obj['issue']}"
    iid, why, back = obj.get("issue"), "", ""
    if obj.get("maybe"):
        why = (f"세션 {obj['bg'] or '(id 모름)'} 이 떠 있을 수도 있다 — /sessions?view=rounds 에서 확인해라. "
               "기록이 없어 다시 누르면 중복 세션이 뜬다")
    elif iid:
        why = "사유를 풀고 다시 눌러라 — 같은 이슈에 띄운다"
    if iid:
        back = f'<p class="meta"><a href="{ui.url(f"/issues/{iid}")}">이슈 #{iid} 열기</a> — 이슈는 남아 있다.</p>'
    again = PAGE_PATH + (f"?repo={urllib.parse.quote(repo)}" if repo else "")
    body = (ui.alert(f"{NAME}를 띄우지 못했다", obj["error"], why) + back
            + f'<p class="meta"><a href="{ui.url(again)}">{START_TITLE}으로 돌아가기</a></p>')
    return code, ui.page(START_TITLE, body, active="/issues"), ""


def _is_live(conn, repo=None):
    """그 저장소의 조수 이슈에 산 세션이 있나 — 읽기만 한다(`sessguard.check_start` 는 묵은 인계 잠금을 정리한다). 등록부를 못
    읽으면 거짓이고 까닭은 누른 뒤 `start` 가 말한다."""
    row = find_open(conn, repo)
    try:
        return row is not None and bool(sessguard.live_bound(conn, row["id"], sessguard.registry_rows()))
    except sessguard.RegistryError:
        return False


def render_page(token, repo=None):
    """GET /secretary/start — 한 줄 설명과 단추 하나(「조수 시작」, 산 세션이 있으면 「조수 열기」). 여는 길은 DB 에 쓰지
    않는다. 둘 다 같은 제출이다 — 「열기」로 그린 뒤 세션이 끝났으면 띄우고 연다. `repo`(주소 `?repo=<키>`)를 밝히면 숨은 칸
    `repo` 로 싣고 제목과 설명에 그 저장소 이름을 쓴다. 키 꼴이 아니면 밝히지 않은 것으로 본다."""
    if repo is not None and not (isinstance(repo, str) and repos.KEY_RE.fullmatch(repo)):
        repo = None
    try:
        conn = tracker.connect()
        try:
            conn.execute("PRAGMA query_only=1")
            live = _is_live(conn, repo)
            where = "" if repo is None else title_for(conn, repo)[len(TITLE_HEAD):]
        finally:
            conn.close()
    except sqlite3.Error as e:
        return ui.page(START_TITLE, ui.alert("이슈를 읽지 못했다", str(e), "잠시 뒤 새로 고친다"), active="/issues")
    title = f"{START_TITLE} — {where}" if where else START_TITLE
    name, icon = (f"{NAME} 열기", "forum") if live else (START_TITLE, "play_circle")
    lead = f"{where}의 {START_LEAD}" if where else START_LEAD
    # `data-launch` 는 누른 단추를 「띄우는 중」으로 바꾼다(`submit_guard.js`) — 열기에는 달지 않는다. 잠금은 둘 다 걸린다
    body = (f"<style>{ui.FIELD_CSS}</style>"
            f'<div><form class="card fd" action="{ui.base()}{PAGE_PATH}" method="post"{"" if live else " data-launch"}>'
            + ui.hidden("token", token) + (ui.hidden("repo", repo) if repo is not None else "")
            + f'<p class="fd-lead">{ui.esc(lead)}</p>'
            f'<div><button type="submit" class="fd-go">{ui.icon(icon)}<span>{name}</span></button></div></form></div>')
    return ui.page(title, body, active="/issues")
