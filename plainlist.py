"""plainlist — 일반 대화(이슈 #20544) 목록의 자료. 화면에서는 「대화」다. 그리기는 `plainpage` 가 한다.

- 다시 적기(`refresh`): 목록이 쓰는 마지막 답(`last_*`)과 턴 상태(`turn`·`turn_at`)는 `plain_chat` 에 담아 둔다. 기록 파일의 수정
  시각이 담아 둔 값(`src_mtime`)과 다른 대화만 꼬리(`TAIL_BYTES`)를 다시 읽는다. 목록을 받을 때(`build`)와 10초 점검이 부르고,
  여러 스레드가 함께 불러도 된다 — 읽는 사이 남이 바꾼 행은 건드리지 않는다(`_write`).
- 상태(`_state`): 저장한 턴 위에 지금 열린 권한 요청·질문 카드·결정(`asks`)을 얹어 정한다. 세션이 떠 있는지로 정하지 않는다 —
  정리자가 멈춘 대화도 마지막 턴의 상태 그대로다(설계서 4.3). 열린 카드와 요청은 기록만 보고 정하고 세션 목록을 묻지 않는다.
- 목록(`build`): 나를 기다림 → 고정 → 날짜. 메뉴 수(`waiting_count`)는 첫 묶음과 같은 행을 센다.
- 찾기: 이름·폴더·내 글·마지막 답은 DB 에서, 그 앞의 글은 대화 색인에서 찾는다(`textindex.talk_in`). 색인은 10분마다 서므로 방금
  주고받은 글은 빠질 수 있다. 여기서 색인을 짓거나 갱신하지 않는다.
- 밖에서 연 세션(이슈 #20544 판 2): 번호가 아직 없는 세션(`plainoutside.found`)은 날짜 묶음에 시각순으로 섞인다. 행의 `id` 는 0 이고
  `sid` 가 열쇠다. 눌러야 번호가 생긴다(`plainoutside.adopt`). 번호를 준 세션(`nonce` 가 `out:`)은 보통 행이고 표지만 단다.
  보관한 대화 보기에는 서지 않는다. 거르기는 이름·폴더·마지막 답을 DB 밖에서 재고 본문은 그 기록 경로를 색인에 묻는다.
"""
import collections
import datetime as dt
import os
import re
import sqlite3
import sys
from typing import NamedTuple

import commits
import machinewait
import permask
import plainchat
import plainoutside
import repos
import scope as scopes
import screensend
import sessguard
import sessionctl
import stuck
import talk
import textindex
import tracker
import transcript

PAGE = 30                      # 날짜 묶음 한 쪽의 행 수(나를 기다림과 고정은 모두 싣는다)
TAIL_BYTES = 256 * 1024        # 기록 하나에서 다시 읽는 꼬리
LAST_MAX = 2000                # 담아 두는 마지막 답의 글자 수
SUB_MAX = 120                  # 둘째 줄에 싣는 글자 수
HEAD_MAX = 400                 # 목록이 읽는 첫 글의 글자 수 — 전문은 거를 때만 읽는다

# 아래 셋은 막이라 코드 상수다(초).
STUCK_S = 120                  # 세션도 기록도 없이 「작업 중」인 채 이만큼 지나면 못 띄운 것이다(발사 시한은 20초)
DEAD_S = 120                   # 턴이 열린 채 세션이 사라지고 기록이 이만큼 조용하면 끊긴 턴이다
AGENT_LAG_S = 75               # 화면은 60초 지난 세션 목록도 준다(`console.PANEL_AGENTS_AGE`) — 기록이 이보다 새것이면 기록을 믿는다

# 상태 → (낱말, 아이콘). 답을 마친 대화는 낱말이 없다(판단 11). 작업 중의 아이콘은 상태 점이라 이름이 없다.
STATES = {"wait": ("나를 기다림", "contact_support"), "work": ("작업 중", ""), "new": ("새 답", "chat_bubble"),
          "fail": ("못 띄움", "warning"), "hold": ("계정 여유 기다림", "token"), "": ("", "chat_bubble")}
OUT_WORDS = {"out": "밖에서 시작", "live": "터미널에도 켜져 있음"}      # `live` 는 등록부에 사람 터미널(`interactive`)로 살아 있다
OUT_ICON = "terminal"
_REG_STATE = {"busy": "working", "waiting": "blocked", "idle": "done"}      # 등록부 상태 → 세션 목록의 낱말(`plainoutside._fill` 과 같다)
MINE = ("wait", "fail")        # 「나를 기다림」 묶음에 서는 상태
WAIT_GROUP, PIN_GROUP = "나를 기다림", "고정"
# 사람 글 가운데 관제소가 글을 덧댄 것의 표지 — 색인에서는 뺀다. 덧댄 글(발사문 꼬리, 보낸 글의 머리)에 걸리면 낱말 하나로 모든 대화가
# 맞는다. 원래 글은 `issue.body` 와 `issue_session_chat` 에서 찾는다.
_WRAPPED = (plainchat.TAIL_HEAD, "[관제소 이슈 #")
GONE = "보관 기간이 지나 대화가 없다"
FAIL_SUB = {"trust": "폴더를 바꿔야 뜬다", "glitch": "세션이 제때 안 떴다"}
STUCK_TEXT = "세션을 띄우는 도중에 멈췄다 — 다시 띄우면 같은 글로 시작한다"


class Row(NamedTuple):
    id: int
    title: str
    icon: str            # 폰트 이름, 빈 글이면 상태 점
    state: str           # `STATES` 의 키
    state_word: str
    repo: str            # 저장소 이름 — 범위가 「전체」일 때만
    sub: str             # 할 일, 맞은 토막, 마지막 답의 첫 문장, 「나: 마지막 내 글」 가운데 하나
    at: str              # 마지막 움직임
    pinned: bool
    archived: bool
    issue_no: int        # 이슈가 된 대화면 그 번호(팀으로 올렸으면 팀 번호), 아니면 0
    issue_closed: bool
    gone: bool           # 기록이 지워졌다
    fresh: bool          # 아직 안 본 새 답
    can_archive: bool
    arch_note: str = ""  # 보관할 수 없을 때 메뉴에 적을 까닭
    can_place: bool = False      # 폴더를 바꿀 수 있다 — 못 띄웠거나 여유를 기다리는 대화
    sid: str = ""                # 번호가 아직 없는 밖의 세션이면 그 세션 번호(`id` 는 0)
    outside: str = ""            # 관제소 밖에서 연 세션의 표지 — `OUT_WORDS` 의 키(`out`·`live`), 아니면 빈 글


class Page(NamedTuple):
    groups: list         # [(묶음 이름, [Row])] — 빈 묶음은 없다
    more: str            # 다음 쪽의 `before`, 더 없으면 ""
    zero: dict | None    # 행이 없을 때 {"q", "arch", "archived"(이 범위에서 보관한 대화 수)}, 있으면 None
    elsewhere: int       # 이 범위에 0건일 때 다른 저장소에 맞는 대화 수


# ── 읽기 ────────────────────────────────────────────────────────────────────


def _rows(conn, body=HEAD_MAX):
    """대화 전부(보관한 것과 이슈가 된 것까지) — `plain_chat` 칸에 이슈 행의 이름·종류·태그·상태와 첫 글 앞 `body` 글자(`body` 칸 — 이슈가
    되어 본문을 새로 쓴 뒤에도 사람의 첫 글이다). `later` 는 계정 여유가 생기면 보낼 글이 있다(`chatsched.LIMIT`)는 뜻이다."""
    return [dict(r) for r in conn.execute(
        "SELECT p.*, i.title, i.kind, i.tags, i.state AS status, substr(COALESCE(p.first_text,i.body),1,?) AS body,"
        " EXISTS(SELECT 1 FROM issue_session_chat c WHERE c.issue_id=i.id AND c.state='sched' AND c.reason='limit') AS later"
        " FROM plain_chat p JOIN issue_live i ON i.id=p.issue_id", (body,))]


def _sessions(conn):
    """{대화 번호: 세션 행(새것부터)}. 커밋 제목으로 우연히 붙은 세션은 이 대화를 한 세션이 아니라서 뺀다."""
    out = {}
    for r in conn.execute("SELECT issue_id, claude_sid, bg_id, created, pc, moved_at, moved_to FROM issue_session"
                          " WHERE origin<>'commit' AND issue_id IN (SELECT issue_id FROM plain_chat) ORDER BY created DESC, id DESC"):
        out.setdefault(r["issue_id"], []).append(dict(r))
    return out


def _my_last(conn):
    """{대화 번호: (보낸 때, 글)} — 관제소에서 세션에 보낸 마지막 글."""
    return {r["issue_id"]: (r["created"], screensend.bare(r["text"])) for r in conn.execute(
        "SELECT issue_id, created, text FROM issue_session_chat WHERE id IN (SELECT MAX(id) FROM issue_session_chat"
        f" WHERE {tracker.CHAT_MINE} AND issue_id IN (SELECT issue_id FROM plain_chat) GROUP BY issue_id)")}


def _asks(conn, sess, merge=True):
    """{대화 번호: 물음 한 줄} — 지금 사람 답을 기다리는 권한 요청, 질문 카드, 결정. `merge` 면 풀리지 않은 머지 실패도 싣는다(목록의
    「나를 기다림」과 메뉴 수) — 보관 막이와 폰 알림의 「물음」은 싣지 않는다(머지 실패에는 따로 가는 물음 알림이 없고, 실패만으로는
    보관을 막지 않는다). 기록 파일에 안 남거나 답해도 파일이 바로 안 바뀌어서 저장하지 않고 읽을 때마다 잰다. 열렸는지는 `permask.pending_sids` 가 정본이다(정리자와 같다). 질문 카드와 맥박이 끊긴 요청은 글이
    비고, 그때 둘째 줄은 담아 둔 마지막 글이다(카드면 그 질문 — `_last`)."""
    out = {}
    open_sids = permask.pending_sids(conn)
    if open_sids:
        perms = permask.open_by_sid(conn)
        for iid, ss in sess.items():
            hits = [sid for s in ss for sid in open_sids if sid == s["claude_sid"] or (s["bg_id"] and sid.startswith(s["bg_id"]))]
            if hits:
                out[iid] = next((permask.one_line(perms[sid]) for sid in hits if sid in perms), "")
    for iid in tracker.open_decision_counts(conn, pending_only=True):
        if iid in sess and iid not in out:
            out[iid] = next((d["title"] for d in tracker.decisions(conn, iid, state="open") if not d["deferred_at"]), "")
    return _plus_merge(conn, out) if merge else out


def asked(conn, iid):
    """이 대화에 답할 권한 요청·질문 카드·결정이 열려 있나 — 보관을 막는 물음이다(머지 실패는 아니다)."""
    return int(iid) in _asks(conn, _sessions(conn), merge=False)


def _plus_merge(conn, asks):
    """`asks`(`merge=False`)에 풀리지 않은 머지 실패를 더한다 — 이미 있는 물음이 앞선다."""
    return {**{iid: why for iid, (why, _at) in _merge_failures(conn).items()}, **asks}


def _merge_failures(conn):
    """{대화 번호: (「머지 실패 — 까닭」, 실패한 때)} — 사람이 다시 올려야 할 실패한 머지 요청이 있는 대화. 머지 요청 표를 목록 전체에
    한 번만 읽는다. 걸러내는 규칙은 「다음 할 일」과 같다(`merge_queue.open_failures` — 뒤 요청이 있거나 브랜치가 base 에 들었으면
    풀린 것). `open_failures` 는 **전체 행**이어야 뒤 요청을 보므로, 대화의 요청과 같은 (저장소·브랜치·base) 를 가진 다른 이슈의 요청까지
    읽고 나서 대화의 것만 남긴다 — 같은 브랜치를 다른 번호로 올려 머지한 것도 풀린 것이다. 이슈가 된 대화는 뺀다(이슈 목록이 센다).
    이미 권한·결정 물음이 있는 대화는 그 물음이 앞선다(`_asks`). 까닭은 `detail` 첫 줄이다."""
    import merge_queue                                    # 늦은 import — 이 모듈은 머지 큐 없이도 읽힌다
    mine = ("SELECT p.issue_id FROM plain_chat p JOIN issue_live i ON i.id=p.issue_id WHERE i.kind=?")
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM merge_request WHERE (repo, branch, base) IN"
        f" (SELECT repo, branch, base FROM merge_request WHERE issue_id IN ({mine})) ORDER BY id", (tracker.CHAT_KIND,))]
    chats = {r[0] for r in conn.execute(mine, (tracker.CHAT_KIND,))}
    out = {}
    for r in merge_queue.open_failures(rows):
        if r["issue_id"] not in chats:
            continue
        why = _cut((r.get("detail") or "").strip().split("\n")[0])
        out[r["issue_id"]] = (f"머지 실패 — {why}" if why else "머지 실패", r["updated"])   # 이슈마다 가장 늦은 것(번호순이라 뒤가 덮는다)
    return out


def _path(s, sid, names, now, turn):
    """세션의 기록 파일 자리, 없으면 None. 목록(`names`, 60초 기억)에 없는 세션은 갓 뜬 것만 찾아본다 — 지워진 기록을 부를 때마다
    찾으면 프로젝트 폴더를 통째로 훑는다."""
    if not sid:
        return None
    at = plainchat._parse(s["created"])
    young = at is None or (now - at).total_seconds() < STUCK_S
    if sid in names or turn == "work" or young:
        return transcript.path_for(sid)
    # 이름 기억(60초)에 없어도 그 세션 하나는 디스크를 새로 본다 — 기억이 데워진 뒤에 지어진 기록을 「지워졌다」로 읽지 않게. 없던 것은 잠시 기억한다
    return transcript.path_for(sid) if transcript.look_fresh(sid, "", plainchat._young(s, now)) else None


def _sid(s, agents, names):
    bg = s["bg_id"] or ""
    return (s["claude_sid"] or ((agents or {}).get(bg) or {}).get("sid")
            or (next((n for n in names if n.startswith(bg + "-")), "") or transcript.look_fresh("", bg, plainchat._young(s)) if bg else ""))


def _by_id(agents):
    if agents is None or isinstance(agents, dict):
        return agents
    return {a["id"]: a for a in agents}


# ── 다시 적기 ───────────────────────────────────────────────────────────────


def _local(ts):
    """기록의 UTC 시각 → 이 표의 시각 꼴, 못 읽으면 빈 글."""
    e = transcript._epoch(ts)
    return dt.datetime.fromtimestamp(e).strftime(plainchat._FMT) if e is not None else ""


class _Live(NamedTuple):
    """한 대화의 세션 사정. `known` 은 세션 목록을 읽었나, `on` 은 산 세션이 있나, `state` 는 지금 세션의 상태(산 것만), `age` 는 기록이
    조용한 초."""
    known: bool
    on: bool
    state: str
    age: float

    @property
    def dead(self):
        return self.known and not self.on and self.age >= DEAD_S

    # 아래 둘은 목록의 말이 기록보다 낡지 않았을 때만 참이다 — 낡은 목록은 앞 턴의 상태를 말한다
    @property
    def done(self):
        return self.state == "done" and self.age >= AGENT_LAG_S

    @property
    def blocked(self):
        return self.state == "blocked" and self.age >= AGENT_LAG_S


def _asked(conn, iid, got):
    """막혔다는 세션이 사람 답을 기다리나 — 글로 물었거나, 기계 일을 기다리지 않으면서 바란 것이 있다(못 읽었으면 있는 것으로 친다)."""
    return stuck.asks(got) or got.want != "" and machinewait.peek(conn, iid) is None


def _judge(conn, rows, row, live):
    """기록 꼬리 → `(turn, turn_at)`. 마지막 턴 하나로 정하고, 세션 목록은 기록이 말하지 않는 것(물음으로 마쳤나, 턴 끝 줄 없이
    끝났나)에만 쓴다. 정할 것이 없으면 담아 둔 값 그대로다."""
    tn = (transcript.turns(rows) or [None])[-1]
    last = _local(transcript._last_ts(rows, transcript._wanted))
    if tn is None:
        return ("stopped", last or row["turn_at"]) if row["turn"] == "work" and live.dead else (row["turn"], row["turn_at"])
    end, stop = tn["end"], tn["hook_stop"]
    if end and (end.get("why") == "interrupt" or (stop and stop["msg"].startswith(sessionctl.STOP_HEAD))):
        return "stopped", _local(end["ts"])
    # 질문 카드는 기록만으로 정한다 — 카드가 열린 동안 세션 목록은 `working` 이나 앞 턴의 `done` 을 말하고, 마감된 카드는 세션이 죽어도
    # 사람 답을 기다린다. 끝난 프로세스가 남긴 열린 카드는 받을 쪽이 없다.
    if transcript.late_card(rows) or (not end and not tn["proc_end"] and transcript.card_tool(rows)):
        return "wait", last
    # 머지·push 를 기다리거나 마지막 글이 묻지 않았으면(이슈 #20698) 물음이 아니다
    blocked = live.blocked and _asked(conn, row["issue_id"], stuck.read(rows))
    if end:
        at = _local(end["ts"])
        # 정리자가 세션을 멈추면 기록이 바뀌고 상태는 사라진다 — 같은 턴이면 앞서 본 물음을 지킨다
        asked = row["turn"] == "wait" and row["turn_at"] == at and not live.done
        return ("wait" if blocked or asked else "done"), at
    if blocked:
        return "wait", last
    if tn["proc_end"] or live.dead or live.done or live.blocked:
        return ("done" if transcript._ends_with_say(rows) else "stopped"), last
    return "work", (_local(tn["start"]) if tn["key"] != "tail" else "") or row["turn_at"] or last


def _last(rows, row):
    """`(last_at, last_who, last_text)` — 마지막 움직임의 때와 세션의 마지막 글. 꼬리에 세션 글이 없으면 앞서 담아 둔 글을 둔다."""
    at, who, text = "", row["last_who"], row["last_text"]
    for tn in transcript.turns(rows):
        for e in tn["entries"]:
            at = max(at, _local(e["ts"]))
            if e["t"] == "say":
                who, text = "ai", e["text"]
        if tn["end"]:
            at = max(at, _local(tn["end"]["ts"]))
    ask = transcript.card_question(rows)
    if ask:
        who, text = "ai", ask
    return at or row["last_at"], who, text[:LAST_MAX]


def _stuck(row, sess, live, now):
    """세션도 기록도 없이 멈춘 행인가 — 띄우는 도중 콘솔이 다시 켜졌거나 세션이 기록을 쓰기 전에 죽었다."""
    if row["turn"] not in ("work", "") or row["fail_kind"] or row["hold_at"] or row["archived_at"] or row["recalled_at"]:
        return False
    if sess and (row["turn"] != "work" or not live.known or live.on):
        return False
    at = plainchat._parse(row["turn_at"]) or plainchat._parse(row["created"])
    return at is not None and (now - at).total_seconds() >= STUCK_S


def _reread(row, live):
    """기록이 그대로여도 꼬리를 다시 읽나 — 세션 목록이 담아 둔 턴과 어긋난다. 「나를 기다림」은 물음이 아니었던 것과 마감된 카드(세션이
    턴을 마쳐도 답을 기다린다)를 기록으로 갈라야 한다."""
    return (row["turn"] == "work" and (live.done or live.blocked or live.dead)) or (row["turn"] == "wait" and live.done)


_COMMIT_RE = re.compile(r"\bgit\b[^\n;&|]*\bcommit\b")
_committed = {}                     # {대화 번호: 마지막으로 본 커밋 부름의 도구 id} — 같은 커밋을 두 번 훑지 않게. 콘솔 메모리에만 둔다


def _look_commit(row, tail):
    """기록 꼬리에 아직 안 본 커밋이 끝나 있으면 그 저장소를 배경에서 다시 훑는다(`commits.rescan`) — 대화 흐름에 커밋 줄이 서게."""
    uses, done = transcript._tool_uses(tail, False)
    tid = next((u["id"] for u in reversed(uses) if u["id"] in done and u["name"] == "Bash" and isinstance(u["input"], dict)
                and _COMMIT_RE.search(str(u["input"].get("command") or ""))), None)
    if tid and _committed.get(row["issue_id"]) != tid:
        _committed[row["issue_id"]] = tid
        commits.rescan(row["issue_id"], repos.tag_repo(row["tags"]))


def _once(read):
    """등록부를 읽는 함수 → 한 번만 읽고 그 답(예외도)을 되풀이하는 함수. 한 번의 목록 짓기가 등록부를 두 번 읽지 않게 한다."""
    box = []

    def get():
        if not box:
            try:
                box.append((True, (read or sessguard.registry_rows)()))
            except sessguard.RegistryError as e:
                box.append((False, e))
        ok, v = box[0]
        if ok:
            return v
        raise v
    return get


def _interactive(read):
    """{세션 번호: 세션 목록 꼴 행} — 등록부에 사람 터미널(`interactive`)로 살아 있는 세션. 못 읽으면 빈 사전이다."""
    live = plainoutside._registry(read)[0] or {}
    return {sid: {"sid": sid, "state": _REG_STATE.get(r.get("status"), "")} for sid, r in live.items() if r.get("kind") == "interactive"}


def _is_out(row):
    return (row["nonce"] or "").startswith(plainoutside.KEY_HEAD)


def refresh(conn, *, agents, now=None, registry=None):
    """기록이 새로워진 대화의 마지막 답과 턴 상태를 다시 적는다 → 기록을 다시 읽은 대화 수. `agents` 는 산 세션(`{bg id: 행}`이나 행
    목록), 못 읽었으면 None — 그때는 세션이 사라졌다고 판단하지 않는다. `registry` 는 등록부를 읽는 함수다(`plainoutside.found` 와 같다).

    기록이 그대로여도 세션 목록이 담아 둔 턴과 어긋나면 고친다(턴 끝 줄 없이 끝난 세션, 일하다 사라진 세션). 띄우다 만 행은 못
    띄움(`glitch`)으로 바꿔 사람이 다시 띄울 수 있게 한다. 보관한 대화가 깨어나 사람에게 물으면 보관을 푼다 — 보관한 채로는 그 물음이
    목록에도 메뉴 수에도 안 선다."""
    now = now or dt.datetime.now()
    agents = _by_id(agents)
    rows, sess, names = _rows(conn, 0), _sessions(conn), transcript.sid_names()
    live_sids = {a.get("sid"): a for a in (agents or {}).values() if a.get("pid")}
    if any(_is_out(r) for r in rows):                  # 터미널에 켜진 세션은 세션 목록(`claude agents`)에 없다 — 도구가 2분 넘게 돌아도 「멈춤」이 아니다
        for sid, a in _interactive(registry).items():
            live_sids.setdefault(sid, a)
    asks, fails = {}, {}
    if any(r["archived_at"] for r in rows):
        asks, fails = _asks(conn, sess, merge=False), _merge_failures(conn)
    writes, read = [], 0
    for row in rows:
        iid, chat = row["issue_id"], row["kind"] == tracker.CHAT_KIND
        # 권한 요청과 결정은 턴을 바꾸지 않는다. 머지 실패는 보관한 뒤에 새로 난 것만 깨운다(실패만으로는 보관할 수 있다)
        if chat and row["archived_at"] and (iid in asks or (iid in fails and (fails[iid][1] or "") > row["archived_at"])):
            writes.append((row, {"archived_at": ""}, None))
        mine = [(s, _sid(s, agents, names)) for s in sess.get(iid, ())]
        ags = [live_sids.get(sid) for _s, sid in mine if sid in live_sids]
        path, agent = None, None
        for s, sid in mine:                          # 기록이 있는 가장 새 세션 하나
            path = _path(s, sid, names, now, row["turn"])
            if path:
                agent = live_sids.get(sid)
                break
        try:
            mtime = os.stat(path).st_mtime if path else None
        except OSError:
            mtime = None
        live = _Live(agents is not None, bool(ags), str((agent or {}).get("state") or ""),
                     now.timestamp() - mtime if mtime is not None else 0.0)
        if mtime is None:
            if _stuck(row, mine, live, now):
                fail = {"fail_kind": "glitch", "fail_text": STUCK_TEXT} if chat else {}
                if fail or row["turn"]:
                    writes.append((row, {"turn": "", "turn_at": "", **fail}, len(mine)))
            continue
        if mtime == row["src_mtime"] and not _reread(row, live):
            # 세션은 턴이 끝난 뒤에야 「막힘」이 된다 — 기록은 그대로다
            if row["turn"] == "done" and live.blocked and _asked(conn, iid, stuck.of_path(path)):
                writes.append((row, {"turn": "wait", **({ASKED_AT: row["turn_at"]} if chat else {})}, None))
            continue
        tail = transcript.tail_rows(path, TAIL_BYTES)
        read += 1
        _look_commit(row, tail)
        turn, turn_at = _judge(conn, tail, row, live)
        last_at, who, text = _last(tail, row)
        writes.append((row, {"turn": turn, "turn_at": turn_at, "last_at": last_at, "last_who": who, "last_text": text,
                             "src_mtime": mtime, "fail_kind": "", "fail_text": "", **({ASKED_AT: turn_at} if chat and turn == "wait" else {})}, None))
    _write(conn, writes)
    return read


# 물음의 때 — 보관한 뒤에 온 물음만 보관을 푼다(이슈 #20618). 보관하기 전의 물음은 사람이 보고 치운 것이다: 턴이 끝나고 `AGENT_LAG_S` 가 지나야
# 물음으로 읽히므로, 그 사이 보관한 대화가 같은 물음으로 되돌아오지 않게 턴이 아니라 시각으로 가른다. 적는 때의 값과 견줘야 읽는 사이 보관한 것도 맞다
ASKED_AT = "asked_at"
_ASKED_SQL = "archived_at=CASE WHEN ?>=archived_at THEN '' ELSE archived_at END"


def _write(conn, writes):
    """모은 것을 한 번에 적는다. 읽는 사이 턴이나 읽은 자리가 바뀐 행(띄우기가 방금 「작업 중」을 적었거나 다른 스레드가 먼저 적었다)은
    건너뛴다. `n` 이 있으면 붙은 세션 수도 그대로여야 한다 — 늦게 돌아온 발사가 세션을 붙였으면 못 띄운 것이 아니다."""
    if not writes:
        return
    try:
        for row, cols, n in writes:
            sql = (f"UPDATE plain_chat SET {', '.join(_ASKED_SQL if k == ASKED_AT else k + '=?' for k in cols)}"
                   " WHERE issue_id=? AND turn=? AND turn_at=? AND src_mtime=? AND fail_kind=?")
            args = [*cols.values(), row["issue_id"], row["turn"], row["turn_at"], row["src_mtime"], row["fail_kind"]]
            if n is not None:
                sql += " AND (SELECT COUNT(*) FROM issue_session s WHERE s.issue_id=plain_chat.issue_id AND s.origin<>'commit')=?"
                args.append(n)
            conn.execute(sql, args)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


# ── 상태와 범위 ─────────────────────────────────────────────────────────────


def _fresh(row):
    return row["kind"] == tracker.CHAT_KIND and row["turn"] == "done" and row["turn_at"] > row["read_at"]


def _state(row, asks):
    """`STATES` 의 키. 이슈가 된 대화는 「작업 중」만 말한다 — 물음과 새 답은 이슈 목록이 센다(판단 42)."""
    if row["kind"] != tracker.CHAT_KIND:
        return "work" if row["turn"] == "work" and row["issue_id"] not in asks else ""
    if row["fail_kind"]:
        return "fail"
    if row["turn"] == "wait" or row["issue_id"] in asks:
        return "wait"
    if row["hold_at"] or (row["later"] and row["turn"] != "work"):
        return "hold"
    return "work" if row["turn"] == "work" else "new" if _fresh(row) else ""


def _scope(conn, row):
    return repos.tag_repo(row["tags"]) or repos.scope_of(conn, row["issue_id"])


def marks(conn):
    """(「나를 기다림」 묶음에 서는 대화들의 범위 키, 안 본 새 답이 선 대화들의 범위 키) — 대화마다 하나. 메뉴 수와 채움의 재료다."""
    asks, wait, fresh = _asks(conn, _sessions(conn)), [], []
    for r in _rows(conn, 0):
        st = "" if r["archived_at"] else _state(r, asks)
        if st in MINE:
            wait.append(_scope(conn, r))
        elif st == "new":
            fresh.append(_scope(conn, r))
    return wait, fresh


def waiting_count(conn, scope):
    """메뉴 수 — `build` 의 「나를 기다림」 묶음과 같은 행을 센다. `scope` 는 보는 범위(전체면 None)."""
    return sum(1 for k in marks(conn)[0] if scope is None or k == scope)


def has_fresh(conn, scope):
    """안 본 새 답이 있나 — 메뉴 아이콘의 채움."""
    return any(scope is None or k == scope for k in marks(conn)[1])


# ── 찾기 ────────────────────────────────────────────────────────────────────


def _find(conn, rows, sess, q, now):
    """거르기 글에 맞는 대화 → `{번호: 맞은 토막}`. 띄어 쓴 낱말이 모두 있어야 하고, 낱말마다 다른 글에 있어도 된다. 토막은 이름과 폴더에
    없는 낱말이 있을 때만 싣는다(판단 29)."""
    words = list(dict.fromkeys(q.split()))
    my_texts = collections.defaultdict(list)
    for r in conn.execute("SELECT issue_id, text FROM issue_session_chat WHERE issue_id IN (SELECT issue_id FROM plain_chat)"
                          f" AND {tracker.CHAT_MINE} AND state<>'withdrawn' ORDER BY id DESC"):
        my_texts[r["issue_id"]].append(r["text"] or "")
    names, rels = transcript.sid_names(), {}
    for iid, ss in sess.items():
        for s in ss:
            path = _path(s, _sid(s, None, names), names, now, "")
            rel = talk.cache_rel(path) if path else None
            if rel:
                rels[rel] = iid
    said = {}                                        # (번호, 낱말) → (역할, 글)
    for w in words:
        for rel, hit in textindex.talk_in(list(rels), w, skip=_WRAPPED).items():
            said.setdefault((rels[rel], w), hit)
    out = {}
    for row in rows:
        iid, snip = row["issue_id"], ""
        label = f"{row['title']}\n{scopes.name(_scope(conn, row))}".casefold()
        for w in words:
            cf = w.casefold()
            if cf in label:
                continue
            who, text = next((x for x in [("답", row["last_text"])] + [("나", t) for t in (*my_texts[iid], row["body"] or "")]
                              if cf in x[1].casefold()), None) or said.get((iid, w)) or ("", "")
            if not text:
                break
            snip = snip or f"{who}: {_around(text, w)}"
        else:
            out[iid] = snip
    return out


def _around(text, word):
    import widefind          # 함수 안 — 이슈 목록 쪽 모듈을 끌고 온다
    return widefind.sentence(text, [word])


# ── 목록 짓기 ───────────────────────────────────────────────────────────────


def _first(text):
    """마크다운 글 → 첫 문장 한 줄. 코드 블록, 글자 없는 줄(가로줄, 표 줄), 머리글은 건너뛴다 — 머리글뿐이면 그 머리글이다."""
    import search            # 함수 안 — 검색 화면 모듈을 끌고 온다
    code, head = False, ""
    for line in (text or "").splitlines():
        if line.lstrip().startswith("```"):
            code = not code
            continue
        s = "" if code else " ".join(search._md_plain(line).split())
        if not any(c.isalnum() for c in s):
            continue
        if line.lstrip().startswith("#"):
            head = head or s
            continue
        return _cut(plainchat._SENTENCE_END.split(s)[0])
    return _cut(head)


def _cut(s):
    s = " ".join((s or "").split())
    return s if len(s) <= SUB_MAX else s[:SUB_MAX].rstrip() + "…"


def _at(row, mine):
    """마지막 움직임 — 기록, 내가 보낸 글, 만든 때 가운데 가장 늦은 것."""
    return max(row["last_at"], row["created"], mine.get(row["issue_id"], ("", ""))[0])


_BKEY_RE = re.compile(r"[0-9a-f-]{1,40}")


def _day(at, now):
    d = plainchat._parse(at)
    if d is None:
        return ""
    gap = (now.date() - d.date()).days
    return {0: "오늘", 1: "어제"}.get(gap) or d.strftime("%m-%d" if d.year == now.year else "%Y-%m-%d")


def _key(iid):
    """줄 맞춤 열쇠 — 번호는 자리를 채워 글로 견줘도 숫자 차례다. 번호 없는 밖의 세션은 세션 번호 글이다."""
    return f"{iid:012d}" if isinstance(iid, int) else iid


def _cursor(at, key):
    """다음 쪽의 `before` — `<시각>.<열쇠>`. 번호는 옛 꼴(`<시각>.<번호>`)과 같은 글이다."""
    return f"{at}.{int(key) if key.isdecimal() else key}"


def _after(at, key, before):
    """`before` 쪽의 마지막 행보다 뒤(오래된 쪽)인가. 읽을 수 없는 값이면 거르지 않는다(첫 쪽부터)."""
    bat, _dot, bkey = before.rpartition(".")
    if not bat or not _BKEY_RE.fullmatch(bkey):
        return True
    return (at, key) < (bat, _key(int(bkey)) if bkey.isdecimal() else bkey)


def _out_scope(fn, o):
    """밖의 세션의 범위 키 — 번호를 줄 때(`plainoutside.adopt`)와 같은 규칙이라 누르기 전후로 범위가 같다."""
    key = fn(o.cwd)
    return key if repos.KEY_RE.fullmatch(key) else repos.NO_REPO


def _find_out(outs, keys, q):
    """거르기 글에 맞는 밖의 세션 → `{세션 번호: 맞은 토막}`. 규칙은 `_find` 와 같고 글은 DB 가 아니라 기록에서 읽는다 — 이름·폴더, 마지막 답,
    첫 글, 그 앞의 글(색인)."""
    words = list(dict.fromkeys(q.split()))
    rels = {}
    for o in outs:
        rel = talk.cache_rel(o.path)
        if rel:
            rels[rel] = o.sid
    said = {}
    for w in words:
        for rel, hit in textindex.talk_in(list(rels), w, skip=_WRAPPED).items():
            said.setdefault((rels[rel], w), hit)
    out = {}
    for o in outs:
        label, snip, answer = f"{o.title}\n{scopes.name(keys[o.sid])}".casefold(), "", []
        for w in words:
            cf = w.casefold()
            if cf in label:
                continue
            answer = answer or [plainoutside.last(o)]          # 기록 꼬리는 이름에 안 맞는 낱말이 있을 때만 읽는다
            who, text = next((x for x in [("답", answer[0]), ("나", o.text)] if cf in x[1].casefold()), None) or said.get((o.sid, w)) or ("", "")
            if not text:
                break
            snip = snip or f"{who}: {_around(text, w)}"
        else:
            out[o.sid] = snip
    return out


def build(conn, *, scope, q="", before="", arch=False, agents, now=None, registry=None):
    """목록 한 쪽 → `Page`. `scope` 는 보는 범위(`ui.shown_scope()` — 전체면 None), `q` 는 거르기 글, `arch` 는 보관한 대화 보기,
    `agents` 는 `refresh` 와 같다, `registry` 는 등록부를 읽는 함수다. 먼저 기록이 새로워진 대화를 다시 적는다.

    묶음은 「나를 기다림」·「고정」·날짜(오늘·어제·`MM-DD`)이고 안은 최근 순이다. 앞의 둘은 첫 쪽에 모두 싣고, 나머지는 `PAGE` 개씩
    `before`(앞 쪽의 `more`)로 잇는다 — 다음 쪽의 첫 날짜 묶음은 앞 쪽의 마지막 묶음과 이름이 같을 수 있다. 거르기는 보관한 것까지 찾아
    묶음 하나로 낸다. 보관한 대화 보기는 날짜 묶음만이다. 밖에서 연 세션(번호가 아직 없는 것)은 날짜 묶음과 거르기 묶음에 시각순으로 섞이고
    보관한 대화 보기에는 서지 않는다."""
    now = now or dt.datetime.now()
    reg = _once(registry)
    try:
        refresh(conn, agents=agents, now=now, registry=reg)
    except sqlite3.OperationalError as e:            # 쓰기 잠금이 길다 — 담아 둔 값으로 목록은 낸다
        print(f"[plainlist] 다시 적지 못했다: {e}", file=sys.stderr, flush=True)
    q = " ".join((q or "").split())
    rows, sess, mine = _rows(conn, plainchat.TEXT_MAX if q else HEAD_MAX), _sessions(conn), _my_last(conn)
    held, names = _asks(conn, sess, merge=False), transcript.sid_names()      # `held` 는 보관을 막는 물음 — 머지 실패는 막지 않는다
    asks = _plus_merge(conn, held)
    rows.sort(key=lambda r: (_at(r, mine), r["issue_id"]), reverse=True)
    inside = {r["issue_id"] for r in rows if scope is None or _scope(conn, r) == scope}
    outs = [] if arch else plainoutside.found(conn, reg, now)
    keys = {o.sid: _out_scope(repos.dir_scope_fn(conn), o) for o in outs} if outs else {}
    if q:
        snips, out_snips = _find(conn, rows, sess, q, now), _find_out(outs, keys, q)
        rows = [r for r in rows if r["issue_id"] in snips]
        outs = [o for o in outs if o.sid in out_snips]
    else:
        snips, out_snips = {}, {}
        archived = sum(1 for r in rows if r["archived_at"] and r["issue_id"] in inside)
        rows = [r for r in rows if bool(r["archived_at"]) == bool(arch)]
    here = [r for r in rows if r["issue_id"] in inside]
    here_out = [o for o in outs if scope is None or keys[o.sid] == scope]
    if not here and not here_out:
        return Page([], "", {"q": q, "arch": bool(arch), "archived": 0 if q else archived}, len(rows) + len(outs))
    live = set(_interactive(reg)) if any(_is_out(r) for r in here) else set()

    def cell(r):
        return _cell(conn, r, scope=scope, asks=asks, held=held, mine=mine, sess=sess, names=names, snip=snips.get(r["issue_id"], ""), now=now,
                     live=live)

    groups, rest = [], here
    if not q and not arch:
        wait = [r for r in here if _state(r, asks) in MINE]
        pins = [r for r in here if r["pinned_at"] and r not in wait]
        rest = [r for r in here if not r["pinned_at"] and r not in wait]
        if not before:
            groups = [(name, [cell(r) for r in rs]) for name, rs in ((WAIT_GROUP, wait), (PIN_GROUP, pins)) if rs]
    # 번호가 있는 행과 없는 행을 한 줄로 세운다 — 열쇠는 번호(자리 채움)나 세션 번호라 시각이 같아도 차례가 정해진다
    items = sorted([(_at(r, mine), _key(r["issue_id"]), r) for r in rest] + [(o.at, o.sid, o) for o in here_out], key=lambda t: t[:2], reverse=True)
    left = [t for t in items if _after(t[0], t[1], before)] if before else items
    shown, more = left[:PAGE], _cursor(*left[PAGE - 1][:2]) if len(left) > PAGE else ""

    def made(t):
        o = t[2]
        return _out_cell(o, keys[o.sid], scope=scope, snip=out_snips.get(o.sid, "")) if isinstance(o, plainoutside.Out) else cell(o)
    if q:
        n = sum(1 for r in here if r["archived_at"])
        groups = [(f"맞는 대화 {len(here) + len(here_out)}" + (f" · 보관 {n} 포함" if n else ""), [made(t) for t in shown])]
    else:
        days = {}
        for t in shown:
            days.setdefault(_day(t[0], now), []).append(made(t))
        groups += days.items()
    return Page(groups, more, None, 0)


def _out_cell(o, key, *, scope, snip):
    """번호가 아직 없는 밖의 세션의 행. 둘째 줄은 거른 토막, 없으면 마지막 답의 첫 문장이나 「나: 첫 글」이다."""
    last = "" if snip else plainoutside.last(o)
    sub = snip or (_first(last) if last else "") or f"나: {_cut(o.text)}"
    word, icon = STATES["work" if o.busy else ""]
    return Row(id=0, title=o.title, icon=OUT_ICON if not word else icon, state="work" if o.busy else "", state_word=word,
               repo=scopes.name(key) if scope is None else "", sub=sub, at=o.at, pinned=False, archived=False, issue_no=0,
               issue_closed=False, gone=False, fresh=False, can_archive=False, sid=o.sid, outside="live" if o.live else "out")


def _cell(conn, row, *, scope, asks, held, mine, sess, names, snip, now, live=frozenset()):
    iid, st = row["issue_id"], _state(row, asks)
    issue = row["kind"] != tracker.CHAT_KIND
    no, closed = iid, row["status"] == "done"
    if issue and closed:                                  # 팀으로 올렸으면 옛 번호는 닫힌 안내 행이다 — 새 번호와 그 상태를 말한다
        import teampromote                                # 늦은 import — 팀 모듈 없이도 목록은 읽힌다
        new = teampromote.promoted_to(conn, iid)
        to = tracker.get(conn, new) if new else None
        if to is not None:
            no, closed = new, to["state"] == "done"
    ss = sess.get(iid, ())
    gone = bool(ss) and not row["fail_kind"] and row["turn"] != "work" and not any(
        _path(s, _sid(s, None, names), names, now, "") for s in ss)
    word, icon = STATES[st]
    out = _is_out(row)
    if out and not st:
        icon = OUT_ICON                                   # 밖에서 연 대화는 상태가 없을 때 말풍선 대신 터미널이다(시안 term)
    can = not row["archived_at"] and iid not in held and not plainchat.archive_refusal(conn, row)
    if snip:
        sub = snip
    elif st == "fail":
        sub = FAIL_SUB.get(row["fail_kind"], "")
    elif st == "wait" and asks.get(iid):
        sub = _cut(asks[iid])
    elif st == "hold":
        sub = plainchat.wait_word(conn, starts=bool(row["hold_at"]), ss=ss)
    elif gone:
        sub = GONE
    else:
        sub = _first(row["last_text"]) if row["last_who"] == "ai" else ""
        my = "" if sub else _cut(mine.get(iid, ("", ""))[1] or row["body"])
        sub = sub or (f"나: {my}" if my else "")
    return Row(id=iid, title=row["title"], icon="inventory_2" if row["archived_at"] else icon, state=st, state_word=word,
               repo=scopes.name(_scope(conn, row)) if scope is None else "", sub=sub, at=_at(row, mine),
               pinned=bool(row["pinned_at"]), archived=bool(row["archived_at"]), issue_no=no if issue else 0,
               issue_closed=issue and closed, gone=gone, fresh=st == "new",
               can_archive=can, arch_note="" if can or row["archived_at"] else "답한 뒤에" if iid in held else "답을 마친 뒤에" if row["turn"] == "work" else "글을 거둔 뒤에",
               can_place=not issue and bool(row["fail_kind"] or (row["hold_at"] and not ss)),
               outside=("live" if row["nonce"][len(plainoutside.KEY_HEAD):] in live else "out") if out else "")
