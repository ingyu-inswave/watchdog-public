"""plainchat — 일반 대화(이슈 #20544)의 값과 동작. 화면에서는 「대화」다(결정 20544.3).

일반 대화는 `issue` 표의 `kind='chat'` 행이다. 뷰 `issue_task` 가 이슈 화면에서 가리고(`tracker.HIDDEN_KINDS`), 대화만의 값
(보관·고정·읽음·이슈로 바꾼 때·못 띄움·기다리는 글·목록이 쓰는 마지막 답과 상태)은 표 `plain_chat` 이 든다. 세션을 띄우는 것은
`start` 하나이고 사람이 보낸 요청에서만 부른다.

- 만들기(`create`): 화면이 만든 열쇠(`nonce`) 하나에 대화 하나. 두 번 눌러도, 두 프로세스가 함께 만들어도 이슈 행과 이 표의 행은 하나다.
- 보관(`archive`): 일하는 중이거나, 답할 결정·권한 요청이 있거나, 기다리는 글이 있으면 못 한다. 글로 물은 채 쉬는 대화는 된다(이슈 #20618).
  글을 보내면(`tracker.add_session_chat`) 풀린다.
- 지우기(`delete`, 이슈 #20618): 보관한 대화만, 화면의 확인 판을 거쳐서 한다. 되돌릴 수 없다. 떠 있는 제 세션을 끄고 글·첨부·알림을 지운다.
  세션 연결 행(`issue_session`)은 남긴다 — 지우면 그 세션이 「밖에서 연 세션」으로 목록에 다시 선다. Claude 의 기록 파일은 건드리지 않는다.
- 이슈로 바꾸기(`promote`): 같은 번호의 `kind` 를 `normal` 로 바꾼다. `tracker.promote` 를 안 부르고 제 UPDATE 를 쓴다 — 거기서
  부르는 `teamsync.on_idea_promoted` 가 팀에 올리기 때문이다(설계서 4.5: 혼자 한 대화가 팀에 보이면 되돌릴 수 없다). 10초(`UNDO_SEC`)
  안에는 `unpromote` 로 되돌린다. 세션에 이슈 글을 넣는 것은 10초가 지난 뒤이고(`tell` — 콘솔 타이머와 5분 점검), 멈춘 세션이면
  깨울 때 실린다(`wake_note`). 넣었다고 적으면(`promote_mark_told`) 더는 되돌릴 수 없다. 세션이 `bin/talk-to-issue` 로 바꾸면
  그 명령의 출력이 이슈 글이다(`to_issue`).
- 팀에 올리기: 대화 때의 글은 팀 서버로 가지 않는다. `teampromote` 가 올리기 앞에서 `team_refusal`(제목·본문이 대화 글인가)을, 보낼
  기록마다 `team_kept`(이슈로 바꾼 때보다 늦은 것만)를 지난다. 사람의 첫 글은 `plain_chat.first_text` 가 들고, `get` 의 `body` 가 그것이다.
- 띄우기(`handle_new` → `start`, 설계서 4.2): 지금 발사 길(`issues._launch_core`)을 탄다. 발사문은 사람의 첫 글 그대로에 짧은 꼬리
  (`tail`)다. 꼬리와 세션 이름(`session_name`)은 `issues` 의 공용 자리(`followup_block`·`_session_display`)가 부르므로 사건이 깨우는
  길(`issues._auto_launch`, 발사문은 `wake_prompt`)에도 같은 것이 실린다. 못 띄우면 행과 글을 남기고 까닭을 `fail_*` 에 적는다.
- 계정 여유를 기다리기(`hold_at`): 여유가 없을 때 사람이 「여유가 돌아오면 보내기」로 보낸 글은 띄우지 않고 둔다. 배치 10분 점검이
  `start_held` 로 띄운다 — 사람이 안 누른 발사는 이것뿐이다. 기다리는 동안 고치고(`edit`) 보태고(`add`) 거두고(`recall`) 지금 시작한다.
- 시작하지 못한 대화에 할 일은 `start_card` 하나가 정한다(못 띄움·기다림·거둠·기록이 지워짐).
"""
import contextlib
import datetime as dt
import fcntl
import re
import sqlite3
import sys
import threading
import zlib

import claude_run
import defaults
import driver
import issue_file
import launchgate
import movedrow
import prompt_pieces
import repos
import resvtime
import sessionchat
import teamrange
import tracker
import transcript

NAME = "대화"                 # 화면 이름(결정 20544.3)
NEW = "새 대화"               # 시작하는 동작
PATH = "/talk"
NEW_PATH = PATH + "/new"
TAIL_HEAD = "## 관제소 안내 (대화)"      # 발사문 꼬리의 고정 머리 줄 — 대화 면은 첫 사람 글에서 이 줄부터를 감춘다
UNDO_SEC = 10                 # 이슈로 바꾼 뒤 되돌릴 수 있는 시간, 보관을 되돌리는 줄이 서 있는 시간 — 막이라 코드 상수다

# 첫 글의 상한(UTF-8 바이트). 발사문은 base64 로 인자 하나에 실려 커널 상한 128KB(MAX_ARG_STRLEN)에 걸린다 — 풀면 96KB 이고 꼬리와
# 첨부 경로 몫을 뺀다. 넘는 글을 그냥 두면 발사가 「떴는지 모른다」로 진다.
TEXT_MAX = 80 * 1024
WAKE_TEXT_MAX = 10_000        # 이어 받는 새 세션의 발사문에 싣는 첫 글 글자 수 — 기록 절과 함께 위 상한 안에 들게
NONCE_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
ASKING_TEXT = "답할 결정이나 권한 요청이 있는 대화는 {what} 수 없다. 답한 뒤에 한다"
UNSURE_TEXT = "세션 목록을 읽지 못해 띄우지 않았다 — 앞서 띄운 세션이 살아 있을 수 있다. 잠시 뒤 다시 띄운다"
AMBIG_TEXT = ("같은 이름으로 막 뜬 세션이 있는데 이 대화의 것인지 가릴 수 없어 건드리지 않았다 — 같은 이름의 다른 대화가 있거나 "
              "그런 세션이 둘 이상이다. 세션 화면에서 그 세션을 직접 정리한 뒤 다시 띄운다")
LOST_TEXT = "앞서 띄운 세션이 기록 없이 떠 있다 — 이름만으로는 끄지 않는다. 폴더를 바꾸기 전에 「다시 띄우기」로 그 세션을 이어 받는다"
_LOCKS = 16                   # 잠금 파일 수 — 열쇠를 이만큼으로 접는다

TITLE_MIN = 8                 # 첫 문장이 이보다 짧으면 다음 문장까지 잇는다
TITLE_MAX = 40                # 이름 길이 상한(자르면 「…」 하나가 더 붙는다)
NAME_MAX = 80                 # 사람이 고치는 이름의 상한(글자) — 이름 칸의 `maxlength` 도 이 값이다
HELD_MAX = 3                  # 한 번의 점검이 띄우는 기다리던 대화 수 — 발사 하나가 수십 초라 배치 점검을 오래 붙들지 않게
_PHOTO_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".heif", ".bmp")
_SENTENCE_END = re.compile(r"(?<=[.!?。！？])\s+|\n+")
_FMT = "%Y-%m-%dT%H:%M:%S"


class Refused(Exception):
    """안 된다 — 아무것도 바꾸지 않았다. 글(`str(e)`)은 사람에게 그대로 보인다. `code` 는 HTTP 상태."""

    def __init__(self, text, code=409):
        super().__init__(text)
        self.code = code


def _rules():
    """비밀값 규칙 — 팀 올리기가 훑는 것과 같다(`teampromote._secret_rules`). 시험이 이 자리를 갈아 끼운다."""
    import teampromote          # 올리기 모듈은 이름을 지을 때만 싣는다
    return teampromote._secret_rules()


def _ts(now=None):
    """이 표에 적는 시각. 때를 받지 않으면 `tracker._now` 의 시계로 적는다 — 첨부와 세션 행이 그 시계를 쓰고(`time.strftime` 은 초가 바뀐
    직후 1ms 안쪽 동안 앞 초를 준다), 두 시계로 적은 시각을 견주면 대화보다 먼저 생긴 첨부가 나와 말없이 빠진다."""
    return now.strftime(_FMT) if now else tracker._now()


def _parse(text):
    try:
        return dt.datetime.strptime(text, _FMT)
    except (TypeError, ValueError):
        return None


def name_of(text, files, now, *, rules=None):
    """첫 글 → 대화 이름. 첫 문장이고(8자 미만이면 다음 문장까지), 40자를 넘으면 낱말 끝에서 자르고 「…」를 붙인다.
    글이 비면 파일로(「사진 1장 · 12-18 18:20」·「파일 1개 · …」), 비밀값이 걸린 글은 이름에 싣지 않고 「새 대화 12-18 18:20」.
    규칙을 못 읽으면 걸렸는지 모르니 같은 이름으로 떨어진다 — 이름 하나 때문에 대화가 안 만들어지면 안 된다."""
    stamp = now.strftime("%m-%d %H:%M")
    text = (text or "").strip()
    if text:
        try:
            rs = _rules() if rules is None else rules
        except Exception as e:  # noqa: BLE001 — 비밀 값 파일·훑기 스크립트를 못 읽는 꼴은 여럿이다
            print(f"[plainchat] 비밀값 규칙을 못 읽어 이름에 글을 싣지 않는다: {type(e).__name__}", file=sys.stderr, flush=True)
            return f"{NEW} {stamp}"
        if any(rx.search(text) for _name, rx in rs):
            return f"{NEW} {stamp}"
        parts = [p.strip() for p in _SENTENCE_END.split(text) if p and p.strip()]
        cur, i = parts[0], 1
        while len(cur) < TITLE_MIN and i < len(parts):
            cur, i = f"{cur} {parts[i]}", i + 1
        if len(cur) <= TITLE_MAX:
            return cur
        cut = cur[:TITLE_MAX]
        if not cur[TITLE_MAX].isspace() and " " in cut:        # 낱말 한가운데면 앞 낱말 끝까지
            cut = cut[:cut.rindex(" ")]
        return cut.rstrip() + "…"
    files = list(files or ())
    if files:
        if all(str(f).lower().endswith(_PHOTO_EXT) for f in files):
            return f"사진 {len(files)}장 · {stamp}"
        return f"파일 {len(files)}개 · {stamp}"
    return f"{NEW} {stamp}"


def _by_nonce(conn, nonce):
    r = conn.execute("SELECT issue_id FROM plain_chat WHERE nonce=?", (nonce,)).fetchone()
    return r["issue_id"] if r else None


def create(conn, text, *, repo, nonce, files=(), now=None, rules=None):
    """새 대화 하나 → `(번호, 새로 만들었나)`. `repo` 는 저장소 키나 `"none"`(저장소 없이, 태그 `repo:none`). 첫 글 원문은
    `issue.body` 에 둔다. 같은 `nonce` 로 다시 부르면 만들지 않고 처음 번호를 `False` 와 함께 돌려준다.

    열쇠는 표의 고유 색인이 지킨다 — 이슈 행(`tracker.create`)이 먼저 커밋되므로 부딪힌 쪽은 제 이슈 행을 지우고 이긴 쪽의 번호를
    돌려준다(고아 행을 남기지 않는다). 글도 파일도 없으면, 또는 저장소 키 꼴이 아니면 `Refused`."""
    text = (text or "").strip()
    files = list(files or ())
    if not text and not files:
        raise Refused("보낼 글이나 파일이 없다 — 대화를 만들지 않았다", 400)
    if not isinstance(repo, str) or not repos.KEY_RE.fullmatch(repo):
        raise Refused(f"모르는 저장소다: {repo} — 아무것도 만들지 않았다", 400)
    nonce = nonce or ""
    if nonce:
        old = _by_nonce(conn, nonce)
        if old is not None:
            return old, False
    made = _ts(now)                            # 첨부보다 먼저, 첨부와 같은 시계로
    iid = tracker.create(conn, name_of(text, files, now or dt.datetime.now(), rules=rules), body=text, tags=f"repo:{repo}",
                         kind=tracker.CHAT_KIND, owner="me")
    if iid is None:
        raise Refused("대화를 만들지 못했다", 500)
    try:
        conn.execute("INSERT INTO plain_chat(issue_id, nonce, created, first_text) VALUES(?,?,?,?)", (iid, nonce, made, text))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        won = _by_nonce(conn, nonce) if nonce else None
        tracker.delete(conn, iid)              # 진 쪽의 이슈 행 — 이 번호를 아는 데가 아직 없다
        if won is None:
            raise
        return won, False
    return iid, True


def get(conn, iid):
    """대화 한 줄 → `plain_chat` 칸에 `issue` 의 `title`·`kind`·`tags`·`status`(= `state`)를 합친 사전. 대화 표에 없는 번호면 None.
    `body` 는 사람의 첫 글이고(이슈가 되어 본문을 새로 쓴 뒤에도), 지금 이슈 본문은 `issue_body` 다. `kind` 는 이슈가 된 대화를
    가른다(`chat` → `normal` 등)."""
    r = conn.execute(
        "SELECT p.*, i.title AS title, i.kind AS kind, i.tags AS tags, COALESCE(p.first_text, i.body) AS body,"
        " i.body AS issue_body, i.state AS status"
        " FROM plain_chat p JOIN issue i ON i.id = p.issue_id WHERE i.id=?", (_num(iid),)).fetchone()
    return dict(r) if r else None


def _num(iid):
    try:
        return int(iid)
    except (TypeError, ValueError):
        return -1


def _need(conn, iid):
    row = get(conn, iid)
    if row is None:
        raise Refused("없는 대화다", 404)
    return row


def _set(conn, iid, **cols):
    conn.execute(f"UPDATE plain_chat SET {', '.join(k + '=?' for k in cols)} WHERE issue_id=?", (*cols.values(), int(iid)))
    conn.commit()


def rename(conn, iid, title):
    """이름을 고친다. 빈 이름이나 이슈가 된 대화는 `Refused`(이슈가 된 뒤의 제목은 이슈 화면이 고친다)."""
    row = _need(conn, iid)
    title = (title or "").strip()
    if not title:
        raise Refused("이름이 비었다", 400)
    if len(title) > NAME_MAX:
        raise Refused(f"이름이 너무 길다({len(title)}자, 상한 {NAME_MAX}자)", 400)
    if row["kind"] != tracker.CHAT_KIND:
        raise Refused("이슈가 된 대화는 이슈 화면에서 이름을 고친다")
    tracker.update(conn, int(iid), title=title)


def archive_refusal(conn, row, what="보관할"):
    """대화 한 줄(`get` 의 칸)을 보관할(`what`) 수 없는 까닭, 할 수 있으면 빈 글 — 일하는 중(`work`)이거나 열린 결정이 있거나 「여유가
    돌아오면 보내기」·예약 발송·막 보내 들고 있는 글·받아쓰는 중인 음성 글이 남아 있다. 글로 묻고 쉬는 것(`wait`)은 막지 않는다 — 볼일이 끝난 대화를 답 없이 치울 길이 없었다."""
    if row["turn"] == "work":
        return f"지금 일하는 중인 대화는 {what} 수 없다"
    if any(not d["deferred_at"] for d in tracker.decisions(conn, row["issue_id"], state="open")):
        return ASKING_TEXT.format(what=what)
    if row["hold_at"] or conn.execute(
            "SELECT 1 FROM issue_session_chat WHERE issue_id=? AND state IN ('sched','hold','held','after','stt')",
            (row["issue_id"],)).fetchone():
        return f"보내려고 기다리는 글이 있는 대화는 {what} 수 없다"
    # 방금 보낸 글이 멈춘 세션을 깨우는 중 — 기록이 자라기 전이라 턴은 아직 「마침」이다. 행(`waking`)이 아니라 도는 일을 본다: 묵은 행이 영영 막지 않게
    import sessionwake
    if any(s["claude_sid"] and sessionwake.running(s["claude_sid"]) for s in tracker.sessions_for(conn, row["issue_id"])):
        return f"보낸 글로 세션을 깨우는 중인 대화는 {what} 수 없다. 잠시 뒤 다시 누른다"
    return ""


def delete_refusal(conn, row):
    """대화 한 줄을 지울 수 없는 까닭, 지울 수 있으면 빈 글. 머지 큐에 있는 대화는 결과를 받을 자리가 없어지므로 끝날 때까지 못 지운다."""
    if row["kind"] != tracker.CHAT_KIND:
        return "이슈가 된 대화는 이슈 화면에서 지운다"
    if not row["archived_at"]:
        return "보관한 대화만 지울 수 있다"
    if conn.execute("SELECT 1 FROM merge_request WHERE issue_id=? AND state IN ('running','approved','waiting')", (row["issue_id"],)).fetchone():
        return "머지 큐에 있는 대화는 지울 수 없다. 머지가 끝난 뒤에 지운다"
    return archive_refusal(conn, row, "지울")


def _own_live(conn, row, agents):
    """이 대화를 지울 때 끌 산 세션의 bg id 들. 다른 이슈에도 붙은 세션, 사람 터미널에 켜져 있는 세션, 관제소 밖에서 연 뒤 관제소가 이어
    띄운 적 없는 세션은 이 대화만의 것이 아니라 뺀다. 터미널인지 못 읽으면 `Refused`."""
    import sessguard
    if (row["nonce"] or "").startswith("out:") and not conn.execute(               # `plainoutside.KEY_HEAD`
            "SELECT 1 FROM issue_session_chat WHERE issue_id=? AND mode='resume'", (row["issue_id"],)).fetchone():
        return []
    mine = {s["claude_sid"] or s["bg_id"]: s for s in tracker.sessions_for(conn, row["issue_id"]) if s["origin"] != "commit"}
    out = []
    for a in agents.values():
        ours = a["id"] == row["fail_bg"] or any(a["id"] == s["bg_id"] or (a.get("sid") and a["sid"] == s["claude_sid"]) for s in mine.values())
        if ours and a.get("pid") and not conn.execute(
                "SELECT 1 FROM issue_session s JOIN issue_live i ON i.id=s.issue_id WHERE s.issue_id<>? AND s.origin<>'commit'"
                " AND (s.bg_id=? OR (s.claude_sid<>'' AND s.claude_sid=?))", (row["issue_id"], a["id"], a.get("sid") or "")).fetchone():
            try:
                if not sessguard.terminal_bg(a["id"]):
                    out.append(a["id"])
            except sessguard.RegistryError as e:
                raise Refused("세션이 터미널에 켜져 있는지 읽지 못해 지우지 않았다. 잠시 뒤 다시 누른다") from e
    return out


def delete(conn, iid, agents):
    """보관한 대화를 지운다 — 되돌릴 수 없다. `agents` 는 세션 목록(`issues._launch_agents()`)이고 못 읽었으면(None) 지우지 않는다: 산 세션이
    남으면 대화 없이 홀로 돈다. 세션을 끄지 못해도 지우지 않는다. 끄는 사이 글이 와서 보관이 풀렸으면 쓰기 잠금 안에서 다시 재어 멈춘다."""
    import dispatch
    import issue_report
    with _lock("s", iid):
        row = _need(conn, iid)
        why = delete_refusal(conn, row)
        if why:
            raise Refused(why)
        if agents is None:
            raise Refused("세션 목록을 읽지 못해 지우지 않았다. 잠시 뒤 다시 누른다")
        import sessguard
        unseen = sessguard._broken_driver_hold(conn, iid, set())      # 못 실은 구동기의 산 세션은 `agents` 에 없다(이슈 #20632)
        if unseen:
            raise Refused(unseen)
        bgs = _own_live(conn, row, agents)
        try:                    # 하나라도 끄기 전에 — 다른 PC 의 세션은 여기서 못 끄고, 대화만 지우면 그 세션이 홀로 돈다(이슈 #20676)
            rows = sessguard.registry_rows() if sessguard.has_far() else None
            away = "" if rows is None else sessguard.stop_elsewhere(
                conn, iid, rows, [r for r in rows if r["bg"] in bgs])[1]
        except sessguard.RegistryError as e:
            raise Refused(f"세션이 어느 PC 의 것인지 읽지 못해 지우지 않았다 — {e}") from e
        if away:
            raise Refused(f"{away}. 지우지 않았다")
        for bg in bgs:
            try:
                ok, out = dispatch.stop_session(bg)
            except Exception as e:  # noqa: BLE001 — 끄는 길의 탈은 여럿이고 모두 「못 껐다」다(`_stop_old` 와 같다)
                ok, out = False, type(e).__name__
            if not ok:
                raise Refused(f"세션을 끄지 못해 지우지 않았다 — {out or bg}")
        _begin(conn)
        try:
            row = _need(conn, iid)
            why = delete_refusal(conn, row)
            if why:
                raise Refused(why)
            for table in ("issue_session_chat", "issue_log", "notification"):
                conn.execute(f"DELETE FROM {table} WHERE issue_id=?", (int(iid),))
            tracker.delete(conn, int(iid))                    # 커밋한다
        except BaseException:
            conn.rollback()
            raise
    issue_file.delete_all_files(int(iid))
    issue_report.delete_all_files(int(iid))


def archive(conn, iid):
    """보관한다. 보관할 수 없는 때면(`archive_refusal`) `Refused`, 이미 보관했으면 그대로다."""
    row = _need(conn, iid)
    if row["archived_at"]:
        return
    why = archive_refusal(conn, row)
    if why:
        raise Refused(why)
    _set(conn, iid, archived_at=_ts())


def unarchive(conn, iid):
    _need(conn, iid)
    _set(conn, iid, archived_at="")


def pin(conn, iid, on):
    """고정하거나(`on`) 푼다."""
    _need(conn, iid)
    _set(conn, iid, pinned_at=_ts() if on else "")


def seen(conn, iid, now=None):
    """읽었다 — 목록의 「새 답」 표시가 걷힌다."""
    _need(conn, iid)
    _set(conn, iid, read_at=_ts(now))


def _begin(conn):
    """읽고 고치는 한 덩어리를 쓰기 잠금 안에서 한다 — 그새 남이 바꾼 값을 보고 판단하지 않게."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")


def promote(conn, iid, title, now=None, *, body="", told=False):
    """대화 → 이슈. 같은 번호의 `kind` 를 `normal` 로, 크기를 M 으로(이미 있으면 그대로) 바꾸고 제목을 확인한 값으로 한다(빈 값이면 그대로).
    옛 제목은 되돌릴 때를 위해 적어 둔다. `body` 를 주면 이슈 본문이 그것이 된다(첫 글은 `first_text` 에 남는다). `told` 는 부른 쪽이
    세션에 이슈 글을 이미 건넸다는 뜻이다. 팀에 올리는 길(`teamsync.on_idea_promoted`)은 타지 않는다 → `team_pending` 줄 0.
    이미 이슈이거나 대화가 아니면 `Refused`."""
    title = (title or "").strip()
    _need(conn, iid)
    _begin(conn)
    try:
        row = get(conn, iid)
        if row["kind"] != tracker.CHAT_KIND:
            raise Refused("이미 이슈가 된 대화다")
        if row["hold_at"]:                     # 이슈가 되면 `start_held` 가 안 띄운다 — 글이 안 간 채 남는다
            raise Refused("보내려고 기다리는 글이 있다 — 지금 시작하거나 거둔 뒤에 이슈로 바꾼다")
        conn.execute("UPDATE issue SET kind='normal', size=COALESCE(NULLIF(size,''), 'M'), title=?, body=?, updated=? WHERE id=?",
                     (title or row["title"], body or row["issue_body"], tracker._now(), int(iid)))
        conn.execute("UPDATE plain_chat SET promoted_at=?, promoted_told=?, old_title=?, first_text=? WHERE issue_id=?",
                     (_ts(now), 1 if told else 0, row["title"], row["body"], int(iid)))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _going_to_team(conn, iid):
    """팀으로 올리는 중이거나 이미 올렸나 — 그때 대화로 되돌리면 대화 이름이 팀 이슈에 실린다."""
    import teampromote
    if teampromote._sealed_id(conn, iid) is not None:
        return True
    try:
        return conn.execute("SELECT 1 FROM team_pending WHERE issue_id=?", (int(iid),)).fetchone() is not None
    except sqlite3.OperationalError:            # 합류하지 않은 DB 에는 표가 없다
        return False


def unpromote(conn, iid, now=None):
    """10초(`UNDO_SEC`) 안에 이슈 바꾸기를 거둔다 — 종류와 제목, 본문을 되돌리고 크기도 처음의 NULL 로 돌린다. 10초가 지났거나 세션에
    이미 알렸거나 팀으로 올리는 중이거나 바꾼 적이 없으면 `Refused`."""
    _need(conn, iid)
    _begin(conn)
    try:
        row = get(conn, iid)
        at = _parse(row["promoted_at"])
        if at is None or row["kind"] == tracker.CHAT_KIND:
            raise Refused("이슈로 바꾼 적이 없는 대화다")
        if row["promoted_told"]:
            raise Refused("세션이 이미 이슈로 일하고 있어 되돌릴 수 없다")
        if ((now or dt.datetime.now()) - at).total_seconds() >= UNDO_SEC:
            raise Refused(f"이슈로 바꾼 지 {UNDO_SEC}초가 지나 되돌릴 수 없다")
        if _going_to_team(conn, iid):
            raise Refused("팀으로 올리는 이슈라 되돌릴 수 없다")
        conn.execute("UPDATE issue SET kind=?, size=NULL, title=?, body=?, updated=? WHERE id=?",
                     (tracker.CHAT_KIND, row["old_title"] or row["title"], row["body"], tracker._now(), int(iid)))
        conn.execute("UPDATE plain_chat SET promoted_at='', promoted_told=0, old_title='' WHERE issue_id=?", (int(iid),))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def promote_due(conn, now=None):
    """이슈로 바꾼 지 10초가 지났고 아직 세션에 알리지 않은 번호들. 알렸다고 적기(`promote_mark_told`) 전에는 부를 때마다 준다."""
    now = now or dt.datetime.now()
    out = []
    # 창 `issue_task` 를 읽는다 — 이슈가 된 대화만 걸리고, 아직 대화인 행은 창이 가려 저절로 빠진다
    for r in conn.execute("SELECT issue_id, promoted_at FROM plain_chat p JOIN issue_task i ON i.id=p.issue_id"
                          " WHERE p.promoted_at<>'' AND p.promoted_told=0 ORDER BY p.issue_id").fetchall():
        at = _parse(r["promoted_at"])
        if at is not None and (now - at).total_seconds() >= UNDO_SEC:
            out.append(r["issue_id"])
    return out


def promote_mark_told(conn, iid):
    """세션에 이슈 글을 넣었다 — 이 뒤로는 되돌릴 수 없고 `promote_due` 가 이 번호를 주지 않는다."""
    _need(conn, iid)
    _set(conn, iid, promoted_told=1)


def launched(conn, iid):
    """이 번호에 이슈 발사문으로 새 세션이 떴다(`issues` 의 발사 자리 둘이 부른다) — 이슈가 된 대화면 이슈 글을 이미 건넨 것이다.
    팀으로 올린 뒤의 새 번호면 옛 번호의 대화 행에 적는다. 기록에 실패해도 발사 결과는 그대로다(같은 글이 한 번 더 갈 뿐이다)."""
    import teampromote
    try:
        conn.execute("UPDATE plain_chat SET promoted_told=1 WHERE issue_id IN (?, ?) AND promoted_at<>''",
                     (_num(iid), teampromote.promoted_from(conn, _num(iid))))
        conn.commit()
    except sqlite3.Error as e:
        print(f"[plainchat] #{iid} 이슈 글을 건넸다고 적지 못했다: {e}", file=sys.stderr, flush=True)


def to_issue(conn, iid, title, body="", *, told=False):
    """`bin/talk-to-issue` 의 몸통 — 대화면 이슈로 바꾸고, 이미 이슈가 된 대화면 제목과 본문만 고친다(사람이 먼저 단추를 눌렀어도 세션이
    막히지 않는다). `told` 면 부른 세션이 답으로 이슈 글을 받는다. 본문을 바꿔도 기록해 둔 합격선 구획은 남긴다. 팀으로 올린 뒤면
    `Refused` — 그때는 팀 번호의 제목과 본문을 고친다. 읽기부터 고치기까지 쓰기 잠금 하나다 — 그 사이 사람의 되돌리기가 끼면 대화인 채
    제목과 본문이 바뀐다."""
    import issues       # 함수 안 — issues 가 이 모듈을 부른다
    import teampromote
    title, body = (title or "").strip(), (body or "").strip()
    if not title:
        raise Refused("이슈 제목이 비었다 — 아무것도 바꾸지 않았다", 400)
    if _need(conn, iid)["kind"] == tracker.CHAT_KIND:
        promote(conn, iid, title, body=body, told=told)
        return
    _begin(conn)
    try:
        row = get(conn, iid)
        if row["kind"] == tracker.CHAT_KIND:
            raise Refused("그새 사람이 대화로 되돌렸다 — 아무것도 바꾸지 않았다. 이슈로 바꿀지 사람에게 다시 묻는다")
        new = teampromote._sealed_id(conn, iid)
        if new is not None:
            raise Refused(f"이미 팀 이슈 #{new} 로 올렸다 — 제목과 본문은 그 번호에서 고친다")
        cols = {"title": title}
        if body:
            old = row["issue_body"] or ""
            cols["body"] = (issues.apply_scope(body, issues.scope_section(old))
                            if issues.has_scope(old) and not issues.has_scope(body) else body)
        # 다른 길로 종류가 바뀐 행은 바꾼 때가 비어 있다 — 지금부터가 이슈다
        conn.execute("UPDATE plain_chat SET first_text=?, promoted_at=?, promoted_told=? WHERE issue_id=?",
                     (row["body"], row["promoted_at"] or _ts(), 1 if told else row["promoted_told"], int(iid)))
        if not tracker.update(conn, int(iid), commit=False, **cols):
            raise Refused("제목과 본문을 고치지 못했다", 500)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


# ── 이슈가 된 뒤 세션에 알리기 ──────────────────────────────────────────────


def _team_repo(conn, iid):
    """이 대화의 폴더가 팀 저장소인가 — 판정은 머지 등록 문턱(`teamsync.merge_refusal`) 그대로다(설계서 4.6)."""
    import teamsync     # 함수 안 — 화면만 여는 길에서 싣지 않는다
    return bool(teamsync.merge_refusal(conn, int(iid), repos.repo_key_for(conn, int(iid))))


TOLD_HEAD = "[관제소] 이 대화는 이제 이슈 #{n} 다."


def issue_text(conn, iid, *, write=True, fill=True):
    """이슈가 된 대화의 세션이 읽을 글 — 합격선, 리포트, 머지, 닫기. 명령 자리까지 채운 글이고, `fill` 이 거짓이면 자리표시 그대로다. `write` 면 제목과 본문을 새로 쓰는 줄이
    앞에 선다(세션이 이미 썼으면 뺀다). 대화 글이나 이름은 싣지 않는다."""
    n, bin_ = int(iid), "{wd_bin}"
    if _team_repo(conn, n):
        merge = (f"이 저장소는 팀 저장소다. 머지할 때가 되면 묻지 말고 `{bin_}/issue-promote-ask {n}` 로 팀에 올린 뒤, "
                 f"`{bin_}/commit-renumber {n} <새 번호>` 로 커밋 접두를 고쳐 "
                 f'`{bin_}/merge-request <새 번호> <브랜치> --green "<검증 증적>"` 으로 올린다. 대화 때의 기록과 붙인 파일은 팀에 안 올라간다.')
    else:
        merge = f'`{bin_}/merge-request {n} <브랜치> --green "<검증 증적>"` 으로 머지 큐에 올린다. 커밋 제목은 `[#{n}] ` 로 시작한다.'
    steps = [f'제목과 본문: `{bin_}/talk-to-issue {n} "<제목>" --body-file <본문.md>` 로 새로 쓴다. 무엇을 왜 고치는지 적고, 대화 이름이나 '
             "대화 글을 옮기지 않는다. 사람의 첫 글은 대화에 그대로 남는다."] if write else []
    steps += [
        f'합격선: 이번에 닫을 것과 안 할 것을 한 줄로 제안해 승인받고 `{bin_}/issue-scope {n} "<합격선>" --out "<~는 밖>"` 로 적는다.',
        f"물음: 사람에게 물을 것은 `{bin_}/issue-ask {n} --title … --wait`(칸은 `--help`)로 결정 카드를 올린다.",
        f'리포트: 끝내기 전에 결과 리포트(HTML)를 만들어 `{bin_}/issue-report {n} <리포트.html> "<회차 제목>"` 로 붙인다. 절차는 '
        "watchdog:session-report 스킬에 있다.",
        "머지: " + merge,
        f'닫기: 다 끝냈으면 `{bin_}/issue-close {n} "<한 줄 요약>" --end <완료|절단|인계>` 로 닫는다. 중간에 막혔거나 답을 기다리면 닫지 않는다.']
    text = (TOLD_HEAD.format(n=n) + " 대화 때의 안내 대신 아래를 따른다. 하던 일은 이어서 한다.\n"
            + "\n".join(f"{i}. {x}" for i, x in enumerate(steps, 1)))
    return prompt_pieces.fill_machine(text) if fill else text


def _has_issue_body(row):
    return bool((row["issue_body"] or "").strip()) and not _same_text(row["issue_body"], row["body"])


@contextlib.contextmanager
def _telling(iid):
    """이슈 글을 건네는 동안의 잠금 — 콘솔 타이머, 5분 점검, 깨우기가 겹쳐도 한 번만 간다. 남이 쥐고 있으면 거짓을 준다(그쪽이 건넨다).
    프로세스가 죽으면 풀리므로 건네다 만 글은 다음 점검이 다시 건넨다."""
    with open(f"{tracker.DB_PATH}.talk.t{int(iid) % _LOCKS}.lock", "a", encoding="utf-8") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def tell(conn, iid, *, now=None):
    """이슈가 된 지 10초가 지난 대화의 산 세션에 이슈 글을 한 번 넣는다 → 넣었나. 사람이 누른 「이슈로 바꾸기」의 뒷일이다. 산 세션이 없거나
    못 넣었으면 적지 않는다(들어갔는지 모르면 적는다 — 두 번 넣지 않게 사람에게 알리고 끝낸다) — 다음 점검이 다시 보고, 멈춘 세션은 깨울 때 받는다(`wake_note`). 닫힌 이슈에는 넣지 않는다. 그새 팀으로
    올렸으면 새 번호로 말한다."""
    import batch        # 함수 안 — 무거운 모듈이고 순환을 피한다
    import peersock
    import teampromote
    with _telling(iid) as mine:
        if not mine or int(iid) not in promote_due(conn, now):
            return False
        row = get(conn, iid)
        n = teampromote.promoted_to(conn, iid) or int(iid)
        issue = tracker.get(conn, n)
        if issue is None or issue["state"] == "done":
            return False
        live = batch._decision_live_session(conn, n)
        if not live:
            return False
        try:
            note = issue_text(conn, n, write=n == int(iid) and not _has_issue_body(row), fill=False)
            # 다른 PC 의 세션에는 채우지 않고 넣는다 — 그 PC 가 제 자리로 채운다(이슈 #20676)
            held = batch._post_live(live, note if peersock.split(live["sock"])[0] else prompt_pieces.fill_machine(note))
        except (peersock.PeerError, LookupError) as e:
            print(f"[plainchat] #{iid} 세션 {live['bg']} 에 이슈 글을 못 넣었다: {e}", file=sys.stderr, flush=True)
            return False
        promote_mark_told(conn, iid)
    if n == int(iid):
        line = f"[이슈로 바꿈] 세션 {live['bg']} 에 합격선과 리포트 절차를 " + (
            f"보냈지만 {batch.UNSURE_NOTE}" if held == batch.UNSURE else "알렸다" + (" — 받는 세션의 승인을 기다린다" if held else ""))
        tracker.add_log(conn, iid, line)
        if held:
            batch._held_notify(conn, iid, line)
    return True


def tell_all(conn, now=None):
    """5분 점검 몫 — 아직 알리지 않은 것 모두 → 알린 번호들. 하나가 깨져도 다음으로 간다."""
    out = []
    for iid in promote_due(conn, now):
        try:
            if tell(conn, iid, now=now):
                out.append(iid)
        except Exception as e:  # noqa: BLE001
            print(f"[plainchat] #{iid} 이슈 글 알리기가 깨졌다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    return out


def tell_soon(iid):
    """되돌릴 수 있는 시간이 지나자마자 알린다 — 5분 점검을 기다리지 않게 콘솔이 단추 뒤에 건다. 콘솔이 그 전에 죽으면 점검이 알린다."""
    def go():
        try:
            conn = tracker.connect()
            try:
                tell(conn, iid)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 5분 점검이 다시 본다
            print(f"[plainchat] #{iid} 이슈 글 알리기가 깨졌다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    t = threading.Timer(UNDO_SEC + 1, go)
    t.daemon = True
    t.start()


@contextlib.contextmanager
def wake_note(conn, iid):
    """멈춘 세션을 깨우는 글 뒤에 붙일 이슈 글 → `(붙일 글, 건넸다고 적는 함수)`. 알릴 것이 없으면 빈 글이다. 깨우기가 된 뒤에만 적는다 —
    실패하면 다음에 깨울 때 다시 실린다. 이 안에 있는 동안 `tell` 은 비켜선다."""
    row = get(conn, iid)
    if row is None or not row["promoted_at"] or row["promoted_told"] or row["status"] == "done":
        yield "", lambda: None
        return
    with _telling(iid) as mine:
        if not mine or int(iid) not in promote_due(conn):
            yield "", lambda: None
            return
        # 채우기는 이어 띄우기 처리기가 세션이 있는 PC 의 자리로 한다(이슈 #20676)
        yield ("\n\n" + issue_text(conn, iid, write=not _has_issue_body(get(conn, iid)), fill=False),
               lambda: promote_mark_told(conn, iid))


# ── 팀에 올릴 때 대화 글 빼기 ───────────────────────────────────────────────
# 혼자 한 대화가 팀에 보이면 되돌릴 수 없다(설계서 4.5·4.6). 아래 둘은 모르면 막고, 모르면 뺀다.

_COPY_MIN = 20          # 이만큼 긴 글이 통째로 들어 있으면 옮겨 적은 것이다
_NEEDLE_MIN = 8         # 로그에서 찾을 대화 글의 가장 짧은 길이 — 더 짧으면 우연히 맞는다
_RELAY_RE = re.compile(r"\[잔여 본문\] # #\d+ 강제 이어달리기 ")     # `forcerelay.build_brief` 의 머리가 든 로그 줄


def team_since(conn, iid):
    """팀 번호 `iid` 의 기록에 관제소가 모아 싣는 옛 세션 글을 거를 기준 — `None` 이면 거를 것 없다(대화였던 적 없는 이슈, 팀 번호가
    아닌 개인 번호). 대화를 이슈로 바꿔 올린 번호면 바꾼 때(지역 시각 글)이고, 그보다 뒤의 글만 싣는다. 올린 뒤에도 대화 행은 옛 번호에
    남으므로 `promoted_from` 으로 거슬러 읽는다. 바꾼 때를 모르면 빈 글 — 하나도 싣지 않는다."""
    import teampromote
    if not teamrange.is_team_id(conn, "issue", int(iid)):
        return None
    rows = conn.execute("SELECT promoted_at FROM plain_chat WHERE issue_id IN (?, ?)",
                        (int(iid), teampromote.promoted_from(conn, int(iid)))).fetchall()
    if not rows:
        return None
    return max((r["promoted_at"] for r in rows if _parse(r["promoted_at"])), default="")


def after_ts(ts, since):
    """전사 `timestamp`(UTC, `Z`)가 `team_since` 의 시각보다 뒤인가 — 둘 중 하나라도 읽지 못하면 거짓."""
    at = _parse(since)
    try:
        t = dt.datetime.fromisoformat(ts)
    except (TypeError, ValueError):
        return False
    # `promoted_at` 은 초로 잘려 적힌다 — 전사 시각도 초로 잘라 재야 바꾼 같은 초의 글이 대화로 남는다
    return at is not None and t.tzinfo is not None and t.astimezone().replace(tzinfo=None, microsecond=0) > at


def _same_text(a, b):
    """한쪽이 다른 쪽을 옮겨 적은 글인가 — 같거나, `_COPY_MIN` 자 넘는 쪽이 통째로 들어 있다. 공백과 끝의 「…」는 보지 않는다."""
    a, b = (" ".join((x or "").split()).rstrip("…").strip() for x in (a, b))
    short, long_ = sorted((a, b), key=len)
    return a == b or (len(short) >= _COPY_MIN and short in long_)


def from_talk(conn, dec):
    """결정 행이 대화로 있던 동안 올린 것인가 — 그 결정의 이슈가 아직 대화면 전부, 이슈가 됐으면 바꾼 때까지(같은 초도)다. 넘겨받은
    결정은 처음 올린 자리까지 거슬러 본다. 바꾼 때를 모르면 대화로 친다."""
    seen = set()
    while dec is not None and dec["id"] not in seen:
        seen.add(dec["id"])
        row = get(conn, dec["issue_id"])
        if row is not None and (row["kind"] == tracker.CHAT_KIND or not _parse(row["promoted_at"])
                                or (dec["created"] or "") <= row["promoted_at"]):
            return True
        dec = tracker.get_decision(conn, dec["carried_from"]) if dec["carried_from"] else None
    return False


def kept_from(conn, kid, decs):
    """열린 결정 행들 가운데 이슈 `kid` 로 넘기면 안 되는 것 — `kid` 가 팀 이슈이거나 곧 올라갈 이슈일 때 대화 때의 결정이다."""
    if not (teamrange.is_team_id(conn, "issue", int(kid)) or _going_to_team(conn, kid)):
        return []
    return [d for d in decs if from_talk(conn, d)]


def _open_talk_refusal(conn, iid):
    """답을 기다리는 대화 때의 결정이 있으면 올릴 수 없는 까닭 — 팀에는 안 올라가므로 옛 번호에 남고, 그 답은 새 번호의 세션에 안 간다."""
    n = int(iid)
    addrs = [f"{n}.{d['seq']}" for d in tracker.unanswered_decisions(conn, n) if from_talk(conn, d)]
    if not addrs:
        return ""
    return (f"대화 때의 결정 {', '.join(addrs[:3])}{f' 외 {len(addrs) - 3}건' if len(addrs) > 3 else ''}의 답을 기다린다 — "
            f"`issue-wait-decision {n}` 로 답을 받은 뒤 올린다. 필요 없어진 물음이면 사람에게 확인하고 "
            f'`issue-answer {addrs[0]} "거둔다" --via-session "<사용자 원문>"` 로 거둔다')


def team_refusal(conn, iid):
    """대화였던 이슈를 팀에 올릴 수 없는 까닭, 올려도 되면 빈 글. 제목이 대화 이름이거나 본문이 첫 글 그대로면(첫 글 뒤에 덧붙인 것도)
    막고, 대화 때의 결정이 답을 기다려도 막는다 — 그것만은 대화에서 결정을 넘겨받은 보통 이슈도 본다."""
    row = get(conn, iid)
    if row is None:
        return _open_talk_refusal(conn, iid)
    cmd = f'`talk-to-issue {int(iid)} "<제목>" --body-file <본문.md>`'
    if row["kind"] == tracker.CHAT_KIND:
        return f"아직 대화다 — {cmd} 로 이슈로 바꾼 뒤 올린다"
    if not _parse(row["promoted_at"]):
        return f"언제 이슈가 됐는지 몰라 대화 때의 기록을 가를 수 없다 — {cmd} 로 제목과 본문을 새로 쓴 뒤 올린다"
    first, body = " ".join((row["body"] or "").split()), " ".join((row["issue_body"] or "").split())
    if not body or _same_text(body, first) or (first and body.startswith(first)):
        return f"본문이 대화의 첫 글 그대로다 — {cmd} 로 무엇을 왜 고쳤는지 새로 쓴 뒤 올린다"
    if _named_like_talk(row):
        return f"제목이 대화 이름 그대로다 — {cmd} 로 새로 쓴 뒤 올린다"
    return _open_talk_refusal(conn, iid)


def _named_like_talk(row):
    """대화 행의 제목이 대화 이름(바꾸기 전 제목·첫 글·첫 글에서 지은 이름) 그대로인가."""
    first = " ".join((row["body"] or "").split())
    names = [row["old_title"], first, name_of(row["body"], [], dt.datetime.now(), rules=[])]
    return any(n and _same_text(row["title"], n) for n in names)


def merge_title(conn, ids):
    """진단 탭 중복 병합의 새 이슈 제목 → `(제목, 거절문)`. 앞 번호 이슈의 제목을 잇되, 병합 이슈가 팀 이슈가 되는데 그 제목이 대화
    이름이면(`team_refusal` 과 같은 판정) 대화가 아니었던 쪽의 제목을 쓰고, 모두 대화 이름이면 거절한다 — 팀 이슈를 만들 때 제목이 서버로
    가서 되돌릴 수 없다. 대화가 낀 팀 병합이 아니면 앞 번호 제목 그대로다."""
    import teamsync
    rows = [tracker.get(conn, int(i)) for i in ids]
    if not rows or None in rows:
        return (rows[0]["title"] if rows and rows[0] else ""), ""       # 없는 이슈는 `merge_register` 가 거절한다
    tags = ",".join(t for r in rows for t in (r["tags"] or "").split(",") if t)
    if not teamsync.judge(conn, tags, [p["id"] for r in rows for p in tracker.projects_of_issue(conn, r["id"])], None):
        return rows[0]["title"], ""
    for r in rows:
        talk = get(conn, r["id"])
        if talk is None or not (talk["kind"] == tracker.CHAT_KIND or _named_like_talk(talk)):
            return r["title"], ""
    return "", ("합칠 이슈의 제목이 모두 대화 이름 그대로다 — 병합 이슈는 팀 이슈가 되어 제목이 팀에 보인다. "
                "먼저 이슈 화면에서 제목을 새로 쓰고 다시 병합해라")


def team_kept(conn, iid, kids):
    """팀에 보낼 기록 `[(표, 행들)]`(`teampromote._children`) 가운데 이슈로 바꾼 **뒤**의 것만. 같은 초는 대화로 친다. 커밋은 남긴다 —
    머지할 코드다. 바꾼 뒤에 적힌 로그라도 대화 때의 결정이나 파일, 첫 글을 옮긴 줄은 뺀다(늦게 온 답이 대화 때의 물음을 되적는다).
    강제 이어달리기의 인계문도 뺀다 — 관제소가 대화 글과 옛 기록을 모아 지은 줄이다. 대화였던 적이 없는 이슈는 대화에서 넘겨받은
    결정과 그것을 되적은 줄만 빼고, 그런 결정이 없으면 받은 그대로다."""
    row, have = get(conn, iid), dict(kids)
    talk = [r for r in have["decision"] if from_talk(conn, r)]
    if row is None and not talk:
        return kids
    at = row["promoted_at"] if row else ""

    def late(r, col):
        return row is None or bool(_parse(at)) and (r[col] or "") > at
    decs = [r for r in have["decision"] if r not in talk]
    files = [r for r in have["file"] if late(r, "created")]
    reports = [r for r in have["report"] if late(r, "created")]
    free, names = [row["old_title"], row["body"]] if row else [], []
    for r in talk:
        free += [r["title"], r["body"], r["answer"]]
        names.append(f"{int(iid)}.{r['seq']}")
    names += [r["name"] for r in have["file"] if r not in files]
    marks = [m for m in names if m] + [m.strip() for m in free if len((m or "").strip()) >= _NEEDLE_MIN]
    marks += [r["title"].strip() for r in talk if (r["title"] or "").strip()]
    own = {r["log_id"] for r in talk}           # 그 결정을 올린 줄 — 넘겨받은 것은 넘겨받은 때에 적혀 시각으로는 안 걸린다
    logs = [r for r in have["log"] if late(r, "at") and r["id"] not in own and not any(m in r["text"] for m in marks)
            and not (row and _RELAY_RE.match(r["text"]))]
    ids, rids = {r["id"] for r in logs}, {r["id"] for r in reports}
    # 결정은 제 로그 줄의 글을 함께 싣고 간다(`teampush.build_request`) — 줄을 뺐으면 결정도 뺀다
    decs = [r for r in decs if r["log_id"] is None or r["log_id"] in ids]
    todos = [r for r in have["todo"] if r["report_id"] in rids]
    kept = {"log": logs, "decision": decs, "report": reports, "file": files, "todo": todos}
    return [(t, kept.get(t, rows)) for t, rows in kids]


# ── 설정 읽기 ───────────────────────────────────────────────────────────────


def promote_hint(conn):
    """설정 「코드를 고치기 시작하면 이슈로 바꾸기 권하기」 — 켜졌나."""
    return defaults.get(conn, "chat.promote_hint") == "1"


def answer_push(conn):
    """설정 「안 보고 있을 때 온 답의 폰 알림」 — 켜졌나."""
    return defaults.get(conn, "chat.answer_push") == "1"


def _usable(conn, key, issue=None):
    """거기서 지금 `issue`(안 주면 새 대화)의 세션을 띄울 수 있나 — 등록·켜짐·폴더·폴더 신뢰를 잰다. 「저장소 없음」은 늘 고를 수 있다(폴더는 띄울 때 만든다)."""
    if key == repos.NO_REPO:
        return True
    try:
        with driver.choosing(None, lambda: _model(conn, issue)):
            repos.launchable(conn, key, make=False)
    except repos.NoLaunchRepo:
        return False
    return True


def pick_repo(conn, scope):
    """새 대화 칸이 처음 고를 폴더(저장소 키나 `"none"`). `scope` 는 지금 보는 범위(`ui.shown_scope()` — 전체면 None). 설정
    `chat.start_dir` 이 `scope` 면 보는 저장소, `last` 거나 보는 저장소가 없거나 못 쓰면 마지막에 대화를 연 폴더, 그것도 없으면
    `"none"`. 꺼졌거나 지워졌거나 신뢰가 없는 저장소는 건너뛴다."""
    mode = defaults.get(conn, "chat.start_dir")
    if mode == "none":
        return repos.NO_REPO
    if mode == "scope" and scope and _usable(conn, scope):
        return scope
    seen = set()
    for r in conn.execute("SELECT issue_id FROM plain_chat ORDER BY created DESC, issue_id DESC LIMIT 50").fetchall():
        key = repos.issue_tag_repo(conn, r["issue_id"])
        if key and key not in seen and _usable(conn, key):
            return key
        seen.add(key)
    return repos.NO_REPO


# ── 발사문 ──────────────────────────────────────────────────────────────────


def session_name(title):
    """대화 이름 → 세션 이름(`claude --name`). 번호와 회차를 붙이지 않는다. 앞의 `#` 은 뗀다 — 「#123 …」 꼴의 이름은 그 번호의 이슈
    세션으로 읽힌다(`claude_run._ISSUE_TAG`, 이어달리기의 이름 짓기)."""
    return claude_run.cut_words(" ".join((title or "").split()).lstrip("# "), claude_run.DISPLAY_LIMIT) or NAME


def tail(iid):
    """발사문 꼬리 — 설계서 4.2 의 넷. `issues.followup_block(mode="chat")` 이 부른다. 머지 글은 대화 번호로 머지를 올릴 수 있는 저장소인지로
    가른다(`_team_repo`). 명령 자리는 실행기가 채운다."""
    iid = int(iid)
    conn = tracker.connect()
    try:
        team = _team_repo(conn, iid)
        hint = promote_hint(conn)
    finally:
        conn.close()
    bin_ = "{wd_bin}"
    to_issue = f'`{bin_}/talk-to-issue {iid} "<제목>"`'
    if team:
        merge = ("이 저장소는 팀 저장소라 대화 번호로는 머지하지 못한다. 머지할 때가 되면 묻지 말고 "
                 f'`{bin_}/talk-to-issue {iid} "<제목>" --body-file <본문.md>` 로 이 대화를 이슈로 바꾸고, '
                 f"`{bin_}/issue-promote-ask {iid}` 로 팀에 올린 뒤, `{bin_}/commit-renumber {iid} <새 번호>` 로 커밋 접두를 고쳐 "
                 f'`{bin_}/merge-request <새 번호> <브랜치> --green "<검증 증적>"` 으로 올린다. 제목과 본문은 팀원이 읽는다. 대화 이름이나 '
                 "대화 글을 옮기지 말고 무엇을 왜 고쳤는지 새로 쓴다.")
    else:
        merge = f'`{bin_}/merge-request {iid} <브랜치> --green "<검증 증적>"` 으로 올린다. 커밋 제목은 `[#{iid}] ` 로 시작한다.'
    grow = (f"일이 커지면 「이슈로 바꾸기」를 한 번 권한다. 사람이 그러자고 하면 {to_issue} 를 부른다." if hint else
            f"「이슈로 바꾸기」를 먼저 권하지 않는다. 사람이 바꾸자고 하면 {to_issue} 를 부른다.")
    return (f"\n\n{TAIL_HEAD}\n"
            "1. 이것은 이슈가 아니라 대화다. 합격선, 리포트, 닫기가 없다. 코드를 고치기 전에는 무엇을 고칠지 한 문장을 먼저 쓴다.\n"
            "2. 코드를 고치려면 워크트리를 만들어 작업 브랜치에서 하고, 검증까지 끝나면 머지 큐에 올린다. 기준 브랜치에 바로 커밋하지 "
            f"않고 손으로 머지하지 않는다. {merge}\n"
            "3. 사람에게 물을 것은 대화에서 바로 묻는다. 사람이 앞에 있는 창이다. 다만 되돌리기 어려운 실행(배포, 지우기, 밖으로 보내기)의 "
            f"승인은 `{bin_}/issue-ask {iid} --title … --wait`(칸은 `--help`)로 결정 카드를 올리고, `{bin_}/issue-wait-decision {iid}` 를 "
            "부른 뒤 턴을 끝낸다.\n"
            f"4. {grow}\n")


def _first_prompt(conn, row):
    """새 대화의 발사문 머리 — 사람의 첫 글, 그 뒤에 첨부의 저장 경로. 저장된 행에서 짓는다(다시 띄워도 같은 글이다). 글이 「-」로
    시작하면 앞에 줄바꿈 하나를 둔다 — 발사문은 `claude` 의 위치 인자라 옵션으로 읽힌다. 새로 시작한 대화(`restart`)는 그 뒤의 첨부만이다."""
    iid, images, others = row["id"], [], []
    since = (get(conn, iid) or {}).get("created") or ""
    for f in tracker.files_for(conn, iid):
        if f["created"] < since:
            continue
        path = issue_file.path_for(iid, f["id"])
        try:
            with open(path, "rb") as fp:
                raster = sessionchat.raster_type(fp.read(16))
        except OSError:
            raster = None
        (images if raster else others).append((f["name"], path))
    text = "\n\n".join(x for x in (row["body"] or "", sessionchat.images_block(images), sessionchat.files_block(others)) if x)
    return prompt_pieces.protect(("\n" if text.startswith("-") else "") + text)


WAKE_HEAD = "관제소가 이 대화를 새 세션으로 잇는다."     # 깨우는 발사문의 첫 문장 — 사람 글이 아니다
# 첫 글 뒤에 붙인 첨부 목록(`sessionchat.images_block`·`files_block`) — 경로 끝이 첨부 번호다
_FILES_RE = re.compile(r"(?:^|\n\n)첨부 (?:이미지|파일) \d+(?:장|개) — [^\n]*:\n- .*\Z", re.S)
_FID_RE = re.compile(r" → \S*/(\d+)$", re.M)


def read_prompt(text):
    """세션 기록에 남은 이 대화의 발사문 → `(글, 첨부 번호들, 사람 글인가)`, 이 대화의 발사문이 아니면 None. 꼬리(`TAIL_HEAD` 부터)와 첨부
    경로 목록은 뺀다 — 대화 면은 사람이 쓴 글만 보인다(계획 D4). 깨우는 발사문(`wake_prompt`)은 사람 글이 아니다."""
    head, sep, _tail = ("\n" + (text or "")).rpartition(f"\n{TAIL_HEAD}\n")      # 꼬리는 맨 끝에 붙는다 — 사람 글 속의 같은 줄은 글이다
    if not sep:
        return None
    head = head.strip()
    if head.startswith(WAKE_HEAD):
        return head, [], False
    m = _FILES_RE.search(head)
    return (head[:m.start()].rstrip(), [int(x) for x in _FID_RE.findall(m[0])], True) if m else (head, [], True)


def wake_prompt(row, coming=False):
    """앞 세션을 잇는 새 세션의 발사문 머리(`issues.session_prompt` 의 대화 갈래) — 기다리던 머지·결정·계정 여유가 풀려 관제소가 깨우는
    길과 새 세션으로 넘어가는 길이 탄다. 첫 글과 관제소 기록, 앞 대화를 읽는 명령을 싣는다. `coming` 은 쉬다가 다른 PC 로 옮겨 간 대화를 사람의 새 글이 띄운
    것이다(`movedrow.CAME_WHY`, 이슈 #20676) — 글은 따로 가니 하던 일을 시작하지 않는다."""
    import issues       # 함수 안 — issues 가 이 모듈을 부른다
    iid, body = row["id"], row["body"] or ""
    if len(body) > WAKE_TEXT_MAX:
        body = body[:WAKE_TEXT_MAX] + f"\n(뒤 {len(body) - WAKE_TEXT_MAX:,}자를 줄였다 — 전문은 앞 대화에 있다)"
    conn = tracker.connect()
    try:
        sid = next((s["claude_sid"] for s in tracker.sessions_for(conn, iid) if s.get("claude_sid")), "")
    finally:
        conn.close()
    P = prompt_pieces.protect
    back = f"앞 대화는 `{{wd_bin}}/session-tail {sid}` 로 읽는다. " if sid else ""
    if coming:
        return (f"{WAKE_HEAD} 이 글은 사람이 보낸 것이 아니다. {back}사람이 새로 보낸 글은 이 턴이 끝나면 따로 온다. 앞 대화만 읽고 턴을 끝내 그 글을 "
                "기다린다. 다른 일은 시작하지 않는다.\n\n" + P(f"사람의 첫 글:\n{body}\n") + issues._files_block(iid) + P(issues._logs_block(iid)))
    return (f"{WAKE_HEAD} 사람이 새로 보낸 글이 아니다. "
            f"{back}기다리던 일의 결과는 아래 기록에 있다(전부는 `{{wd_bin}}/issue show {iid}`). 하던 일을 이어서 한다.\n\n"
            + P(f"사람의 첫 글:\n{body}\n") + issues._files_block(iid) + P(issues._logs_block(iid)))


# ── 띄우기 ──────────────────────────────────────────────────────────────────


@contextlib.contextmanager
def _lock(kind, key):
    """같은 열쇠의 만들기(`new`)나 같은 대화의 띄우기(`start`)를 한 줄로 세운다 — 세션 행은 발사(최대 수십 초)가 돌아온 뒤에 서서, 그 사이의
    둘째 요청이 세션을 또 띄운다. 파일 수를 묶으려고 열쇠를 접으므로 드물게 남의 발사를 기다린다. 두 종류는 파일이 달라
    `new` 안에서 `start` 를 잡아도 서로 막지 않는다."""
    n = zlib.crc32(str(key).encode()) % _LOCKS
    with open(f"{tracker.DB_PATH}.talk.{kind}{n}.lock", "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _result(iid, kind="", text=""):
    return {"ok": not kind, "id": int(iid), "fail_kind": kind, "error": text}


def _fail_kind(res):
    """못 띄운 까닭의 갈래 — 다른 폴더를 고르면 풀리면 `trust`(관제소가 폴더를 거절했거나 CLI 가 믿지 않는 폴더라고 했다), 아니면
    다시 띄워 볼 `glitch`."""
    return "trust" if res.kind == "refuse" and not res.pc or "not trusted" in res.reason.lower() else "glitch"


def setting_value(conn, key):
    """설정 `chat.model`·`chat.effort` 의 값 — 켜지 않은 구동기의 것이면 빈 글이라 세션 발사 기본값을 쓴다."""
    import issues
    value = defaults.get(conn, key)
    return value if issues._launch_ok(key.rpartition(".")[2], value, conn) else ""


def _opts(conn, issue):
    """발사 옵션 — 모델과 effort 는 새 대화 칸에서 고른 값(이슈 행의 판에 정한 값), 설정 `chat.*`, 세션 발사 기본값 차례이고 나머지는
    세션 발사 기본값 그대로다."""
    import issues
    opts = issues.launch_opts_default(conn)
    for key, setting in (("model", "chat.model"), ("effort", "chat.effort")):
        opts[key] = issue[f"launch_{key}"] or setting_value(conn, setting) or opts[key]
    return opts


def _model(conn, issue=None):
    """대화가 뜰 모델, `issue` 가 없으면 아무것도 안 고른 새 대화의 것 — 발사 앞의 물음이 `driver.pick` 에 준다."""
    return _opts(conn, issue or {"launch_model": "", "launch_effort": ""})["model"]


def _record(conn, issue, bg, opts):
    """떴지만 기록하지 못한 세션 `bg` 를 대화에 적는다 → `LaunchResult`. 칸은 `issues._launch_core` 가 적는 것과 같다. 모델과
    effort 는 그 세션의 구동기가 받았을 값이다(`driver.fit` — 원장의 빈 값은 Claude)."""
    import dispatch
    import errand
    import issues
    import sessguard
    name, blank = tracker.driver_of_bg(conn, bg) or driver.CLAUDE, ("", "-")
    asked = tuple(None if opts[k] in blank else opts[k] for k in ("model", "effort"))
    note = ""
    try:
        used, note = dispatch.swapped(name, asked, driver.fit(name, *asked))
        opts = {**opts, **used}
    except (driver.DriverError, driver.Refused):
        pass            # 목록을 못 물으면 고른 값을 적는다 — 세션은 이미 떠 있다
    try:
        tracker.add_session(conn, issue["id"], session_name(issue["title"]), issues._resolve_sid(bg), bg, auto_next=0, once=errand.used(),
                            **{k: opts[k] for k in ("ctx_max", "model", "effort", "skip_perms", "perm_mode", "notify")},
                            pc=sessguard.row_pc(bg=bg))
    except sqlite3.Error as e:
        return issues.LaunchResult("fail", bg=bg, maybe=True, reason=f"세션 {bg} 은 떴는데 기록하지 못했다 — {e}")
    issues._log_swap(conn, issue["id"], note)
    return issues.LaunchResult("ok", bg=bg)


def _owners(conn, me, name, at_ms, bg):
    """이름이 `name` 인 기록 없는 세션 `bg`(`at_ms` 에 시작)를 띄웠을 수 있는 **다른** 대화 번호들 → `(번호들, 남의 것인가)`. 띄웠을 수 있다
    함은 이름이 같고, 그때 이미 있었고, 띄우는 중이거나 띄우다 졌는데 그 발사에 붙은 세션 행이 아직 없다는 것이다. 다른 대화의 발사 기록
    (`fail_bg`)이 이 세션을 가리키면 그 대화의 것이다(둘째 값이 참)."""
    out, theirs = [], False
    for r in conn.execute(
            "SELECT p.issue_id, p.created, p.fail_bg, i.title FROM plain_chat p JOIN issue_live i ON i.id=p.issue_id"
            " WHERE i.kind=? AND p.issue_id<>? AND (p.turn='work' OR p.fail_kind<>'' OR p.fail_bg<>'')", (tracker.CHAT_KIND, me)).fetchall():
        if r["fail_bg"] == bg:
            theirs = True
        made = _parse(r["created"])
        if session_name(r["title"]) != name or not made or made.timestamp() * 1000 > at_ms:
            continue
        if conn.execute("SELECT 1 FROM issue_session WHERE issue_id=? AND origin<>'commit' AND created>=?", (r["issue_id"], r["created"])).fetchone():
            continue                    # 지금 일하는 세션이 이미 붙었다 — 그 발사는 끝났다(다시 시작은 `created` 가 새로 서서 이 줄을 피한다)
        out.append(r["issue_id"])
    return out, theirs


def _elsewhere(conn, iid, every=False):
    """다른 PC 때문에 이 대화를 지금 새로 띄우면 안 되는 까닭, 아니면 빈 글(이슈 #20676) — 이슈의 발사 문과 같은 판정이다(`sessguard.far_block`). 앞
    세션이 돈 PC 가 닿지 않거나, 앞의 띄우기가 됐는지 모르거나, 어느 PC 의 것인지 못 읽은 것이다. 닿는 PC 의 대화는 그 PC 에서 다시 시작한다
    (`sessguard.launch_spot`) — 백그라운드로 산 세션이 있나는 `_running` 이 그 PC 의 것까지 본다. 그 목록에는 **터미널에 열린 세션**이 없어 여기서
    산 목록으로 본다: 기록이 거울에 없어도 거기 살아 있으면 하나 더 띄우지 않는다. `every` 면 백그라운드의 것도 본다(`_running` 을 안 부르는 길).
    모르는 것도 거절이고, 그 PC 가 돌아오거나 사람이 등록에서 지우면 풀린다. 다른 PC 가 없으면 SQL 이 없다."""
    import sessguard
    try:
        with tracker.hand_press(preview=True):
            pc, why = sessguard.far_at(conn, int(iid))
        if why:
            return f"{why}. {FAR_WAY}" if pc and sessguard.away_why(pc) else why
        if not sessguard.has_far():
            return ""
        # 등록에서 지운 PC 의 것은 거울에 남은 마지막 값이라 안 센다(`sessguard._kept`)
        s = next((s for s in sessguard.live_bound(conn, int(iid), sessguard.registry_rows()) if s.get("pc") and (every or s["kind"] != "bg")
                  and not (s["lost"] and sessguard.unlisted(conn, s["pc"]))), None)
    except sessguard.RegistryError as e:
        return f"세션이 어느 PC 의 것인지 못 읽었다 — {e}. 잠시 뒤 다시 누른다"
    if s is None:
        return ""
    where = " 의 터미널에 열려 있다 — 거기서 끝낸 뒤" if s["kind"] != "bg" else " 에서 돌고 있다 — 끝난 뒤"
    return f"이 대화의 세션이 {s['pc']}{where} 다시 누른다"


FAR_WAY = "다시 이어지면 누르고, 안 쓰는 PC 면 「PC」 화면에서 등록을 지운 뒤 누른다"


def _running(conn, issue, skip=()):
    """다시 띄우기 전에 앞서 띄운 세션을 찾는다 → `("on", "")` 붙은 세션이 살아 있거나 기록을 남겼다, `("lost", bg)` 떴는데 기록되지
    못한 세션이 살아 있다, `("", "")` 없다, `("?", "")` 세션 목록을 못 읽어 모른다, `("amb", "")` 기록 없는 산 세션이 있는데 이 대화의 것인지
    가릴 수 없다.

    기록되지 못한 세션은 번호를 남기지 않아 이름으로 찾는다 — 대화를 만든 뒤 시작했고, 이 대화의 세션 이름이고, 어느 이슈에도 붙지 않았고,
    다른 대화의 발사 기록(`fail_bg`)도 아닌 것. 일반 대화의 세션 이름에는 번호가 없어 같은 첫 글의 대화 둘은 이름이 같다 — 그래서 이름이
    같은 다른 대화가 그 세션을 띄웠을 수 있으면(`_owners`), 또는 그런 세션이 둘 이상이면 이 대화의 것이라 하지 않고 `amb` 다(붙이지도
    끄지도 않는다). `skip` 의 세션은 세지 않는다(폴더를 바꾸며 끈 옛 폴더의 세션). 다른 PC 로 옮겨 간 회차(이슈 #20676)도 안 센다 — 이 대화를 잇는 것은 새 회차다."""
    import issues
    mine = [(s["claude_sid"] or "", s["bg_id"] or "") for s in movedrow.stay(tracker.sessions_for(conn, issue["id"])) if s["origin"] != "commit"]

    def ours(sid):
        return any(sid == m or (bg and sid.startswith(bg + "-")) for m, bg in mine)
    if mine and any(ours(n) for n in transcript.sid_names(ttl=0)):
        return "on", ""
    agents = issues._launch_agents()
    if agents is None:
        return "?", ""
    live = [a for a in agents.values() if a.get("pid")]
    # 이름으로 찾을 때 다른 PC 의 세션은 뺀다 — 여기서 띄운 것이 아니다
    if any(ours(a["sid"]) or a["id"] in {bg for _m, bg in mine} for a in live):
        return "on", ""
    made, name = _parse(issue["created"]), session_name(issue["title"])
    found = []
    for a in live:
        at = str(a.get("startedAt") or "")
        if (a["id"] not in skip and not a.get("pc") and a.get("name") == name and made and at.isdecimal() and int(at) >= made.timestamp() * 1000
                and not conn.execute("SELECT 1 FROM issue_session WHERE bg_id=? OR claude_sid=?", (a["id"], a["sid"] or a["id"])).fetchone()):
            others, theirs = _owners(conn, issue["id"], name, int(at), a["id"])
            if not theirs:
                found.append((a["id"], others))
    if not found:
        return "", ""
    return ("amb", "") if len(found) > 1 or found[0][1] else ("lost", found[0][0])


def start(conn, iid, *, launch=None, held=False):
    """대화의 첫 세션을 띄운다 → `{"ok", "id", "fail_kind", "error"}`. 사람이 누른 것이라 동시 세션 상한과 계정 여유를 묻지 않는다.

    세션이 이미 붙은 대화면 띄우지 않고 `ok` 다 — 두 번 불러도 하나만 뜬다(이어 말하기는 보내기가 깨운다). 붙은 세션이 기록도 못 쓰고
    죽은 대화(`plainlist.refresh` 가 `glitch` 로 적는다)는 새로 띄운다. 앞서 못 띄웠거나 띄우다 만 대화는 먼저 그 세션이 정말 없는지
    다시 본다(`_running`) — 늦게 살아났으면 그 세션을 쓰고, 세션 목록을 못 읽었으면 띄우지 않는다. 못 띄우면 `fail_kind`
    (`trust`·`glitch`)와 `fail_text` 를 행에 적고, 글과 첨부가 행에 남아 있어 다시 부르면 같은 발사문으로 뜬다. 띄우는 동안에도 `turn`
    은 `work` 다(그 사이 보관을 막는다). 세션은 떴는데 기록하지 못했으면 그 id 를 `fail_bg` 에 두고, 다시 부르면 새로 띄우지 않고 그
    세션을 적는다. 없는 대화·이슈가 된 대화는 `Refused`. `launch` 는 시험이 갈아 끼우는 자리다.

    여유를 기다리던 글(`hold_at`)도 여기서 띄우고 띄우기 전에 그 표시를 뗀다. `held` 는 `start_held` 가 부른 것이다 — 잠금 안에서 다시
    보아 더는 기다리지 않으면(그새 띄웠거나, 띄우다 졌거나, 거뒀다) 아무것도 안 하고 None 을 돌려준다."""
    with _lock("s", iid):
        return _start(conn, iid, launch=launch, held=held)


def _start(conn, iid, *, launch=None, held=False, fresh=False, skip=()):
    """`start` 의 몸통 — 부르는 쪽이 이 대화의 잠금(`_lock("s", …)`)을 쥔다. `fresh` 는 세션이 붙어 있어도 새로 띄운다(`restart`),
    `skip` 은 붙이지 않을 세션이다(`place`)."""
    import issues
    row = _need(conn, iid)
    if held and (not row["hold_at"] or row["kind"] != tracker.CHAT_KIND):
        return None
    if row["kind"] != tracker.CHAT_KIND:
        raise Refused("이슈가 된 대화는 이슈 화면에서 띄운다")
    had = tracker.sessions_for(conn, int(iid))
    if had and not (row["fail_kind"] or row["hold_at"] or fresh):
        return _result(iid)
    if (had or row["fail_kind"] or row["turn"] == "work") and (
            away := _elsewhere(conn, iid, every=not (row["fail_kind"] or row["turn"] == "work"))):        # 처음 띄우는 것이면 못 뜬 까닭이 행에 남는다
        raise Refused(away)
    _set(conn, iid, turn="work", turn_at=_ts(), fail_kind="", fail_text="", hold_at="", recalled_at="", archived_at="")
    try:
        issue = tracker.get(conn, int(iid))
        opts, bg, seen = _opts(conn, issue), row["fail_bg"], ""
        if not bg and (row["fail_kind"] or row["turn"] == "work"):
            seen, bg = _running(conn, issue, skip)
        if seen == "on":
            return _result(iid)
        if seen in ("?", "amb"):
            res = issues.LaunchResult("fail", reason=UNSURE_TEXT if seen == "?" else AMBIG_TEXT)
        elif bg:
            res = _record(conn, issue, bg, opts)
        else:
            with tracker.hand_press(preview=True):      # 자리가 다 찼어도 띄운다 — 세우면 다시 띄우는 쪽이 없다
                res = (launch or issues._launch_core)(conn, int(iid), issue, opts, _first_prompt(conn, issue))
    except Exception as e:  # noqa: BLE001 — 무엇이 던졌든 「일하는 중」으로 굳은 행을 남기지 않는다
        res = issues.LaunchResult("fail", reason=f"띄우기 전에 멈췄다 — {issues._launch_exc(e)}")
    if res.kind == "ok":
        if row["fail_bg"]:
            _set(conn, iid, fail_bg="")
        return _result(iid)
    kind, text = _fail_kind(res), res.reason + (issues.LAUNCH_MAYBE_TAIL if res.maybe else "")
    _set(conn, iid, turn="", turn_at="", fail_kind=kind, fail_text=text, fail_bg=res.bg or row["fail_bg"])
    issues._log_launch_fail(conn, int(iid), res.reason, res.maybe, res.unsure)
    return _result(iid, kind, text)


def new(conn, text, files, *, repo, nonce, model="", effort="", later=False, again=0, keep=None):
    """새 대화를 만들고 띄운다 → `start` 의 답. `files` 는 `[(저장 이름, 바이트)]` 다. 첨부는 발사 전에 저장한다 — 못 띄워도 글과 파일이
    남는다. 첨부를 저장하지 못하면 대화를 지우고 `Refused`. `later` 는 「여유가 돌아오면 보내기」다 — 지금 여유가 없으면 띄우지 않고
    기다리게 하고(답에 `held`), 그새 여유가 돌아왔으면 바로 띄운다. `again` 은 거둔 대화(`recall`)의 번호다 — 새로 만들지 않고 그 대화를
    다시 쓰며, 그 첨부는 `keep` 의 것만 남긴다(`keep` 이 None 이면 모두 남긴다 — 칸이 없는 요청이 첨부를 지우지 않게).

    같은 열쇠로 다시 부르면 앞 요청이 끝나기를 기다렸다가 그 대화의 답을 준다 — 세션이 붙었으면 됐다, 못 띄웠으면 그 까닭이다(다시
    띄우는 것은 사람이 「다시 띄우기」를 누를 때다). 행만 서고 콘솔이 죽어 아무 답도 없는 대화만 이어서 띄운다."""
    with _lock("n", nonce):
        reuse = bool(again) and _by_nonce(conn, nonce) is None
        if reuse:
            iid, made = _take_recalled(conn, again, text, files, repo=repo, nonce=nonce, keep=keep), True
        else:
            iid, made = create(conn, text, repo=repo, nonce=nonce, files=[n for n, _d in files])
        if not made:
            row = get(conn, iid)
            if row["fail_kind"]:
                return _result(iid, row["fail_kind"], row["fail_text"])
            if row["hold_at"]:
                return {**_result(iid), "held": True}
            if row["kind"] != tracker.CHAT_KIND or tracker.sessions_for(conn, iid):
                return _result(iid)
        try:
            if files and (reuse or not tracker.files_for(conn, iid)):
                sessionchat._save_all(conn, iid, files)
        except (OSError, sqlite3.Error, issue_file.PartialSave, LookupError) as e:
            why = str(e) or e.__class__.__name__
            if reuse:                          # 거둔 글이 든 행이다 — 지우지 않는다
                raise Refused(f"파일을 저장하지 못했다({why}) — 보내지 않았다", 500) from e
            tracker.delete(conn, iid)
            raise Refused(f"파일을 저장하지 못했다({why}) — 대화를 만들지 않았다", 500) from e
        picked = {f"launch_{k}": v for k, v in (("model", model), ("effort", effort)) if v or reuse}
        if picked:
            tracker.update(conn, iid, **picked)
        if later and not room(conn, iid=iid)["ok"]:
            hold(conn, iid)
            return {**_result(iid), "held": True}
        return start(conn, iid)


# ── 계정 여유를 기다리는 대화 ───────────────────────────────────────────────


def _local(iso):
    """초기화 시각 글 → 이 PC 의 시각(시간대 없음), 못 읽으면 None."""
    try:
        d = dt.datetime.fromisoformat(iso or "")
    except ValueError:
        return None
    return d.astimezone().replace(tzinfo=None) if d.tzinfo else d


def _next_tick(d):
    """`d` 뒤(같은 때 포함) 첫 배치 점검 — 여유는 그때야 본다. 초기화 시각을 그대로 「늦어도」라고 하면 몇 분 거짓이 된다."""
    base = d.replace(minute=0, second=0, microsecond=0)
    step = dt.timedelta(minutes=resvtime.TICK_MIN)
    return base + step * -(-(d - base) // step)


def _when(d, now):
    """「오늘 16:00」·「내일 08:00」·「12-20(일) 08:00」."""
    day = {0: "오늘", 1: "내일"}.get((d.date() - now.date()).days)
    return f"{day} {d:%H:%M}" if day else resvtime.text(d.date().isoformat(), f"{d:%H:%M}")


def _wake_off(conn):
    """기다리는 글을 띄우는 배치 잡(「판 깨우기」)이 꺼져 있나 — 꺼져 있으면 여유가 돌아와도 저절로는 시작하지 않는다(`batch.start_held_chats`)."""
    import batch                # 늦은 import — batch 가 plainchat 을 늦게 가져온다
    return bool(batch.catalog_off(conn, "pan-wake"))


def _woken_model(conn, iid):
    """멈춘 대화 `iid` 에 글을 보내면 깨어날 세션의 구동기를 말하는 모델 — 그 구동기의 아무 모델이다(깨우기는 앞 세션의 구동기로 간다,
    `driver.for_resume`). 앞 세션이 없으면 새로 시작할 모델이다."""
    last = next((s for s in tracker.sessions_for(conn, iid) if s["origin"] != "commit"), None)
    if last is None:
        return _model(conn, tracker.get(conn, iid))
    return next(iter(driver.get(driver.name_of(conn, last["claude_sid"] or last["bg_id"])).models().names), "-")


def room(conn, now=None, iid=0, of=0, wakes=False):
    """계정 여유와 화면에 적을 글. 잣대는 자동 발사와 같다(`launchgate.room_state`) — 여유가 없다는 것은 쓴 양이 기준 이상일 때뿐이고, 쓴
    양을 못 읽거나 기준을 껐으면 막을 근거가 없어 `ok` 다. `iid` 를 주면 그 대화의 세션이 뜰 PC 의 계정이다. Claude 로 뜨는지는 `iid` 나 `of` 의
    대화가 뜰 모델로 보고, 둘 다 없으면 새 대화의 것이다. `wakes` 면 새로 시작하지 않고 멈춘 세션을 깨우는 것이다.

    `state`(`room`·`full`·`unknown`·`off`) · `at` 늦어도 시작하는 때, `reset` 새로 채워지는 때(둘 다 「오늘 16:00」 꼴, 여유가 있거나
    모르면 빈 글) · `strange` 는 쓴 양이 읽힐 날이 없는 계정이라 안 기다리나(`acctroom.strange`) · `at_ts` 그 epoch 초 · `name`·`used`·`floor` 계정 이름·쓴 %·기준 % · `wake_off` 기다리는 글을 띄우는 배치가 꺼졌나 · `head`·`new`·`send` 글 칸 위의 말(새 대화/멈춘
    대화에 보내기) · `fact` 「계정」 줄 · `label` 보내기 단추."""
    now = now or dt.datetime.now()
    who = int(iid or of) or None
    with driver.choosing(who, lambda: _woken_model(conn, who) if wakes and who else _model(conn, tracker.get(conn, who) if who else None)):
        pc = launchgate.acct_pc(conn, iid) if iid else ""
        st = launchgate.room_state(conn, now=now.timestamp(), pc=pc, iid=who)
    out = {"ok": st.state != "full", "state": st.state, "strange": st.state == "unknown" and launchgate.acctroom.strange(pc), "wake_off": _wake_off(conn), "at": "", "reset": "", "at_ts": 0, "name": st.name, "used": st.pct or 0,
           "floor": st.floor, "head": "", "new": "", "send": "", "fact": "", "label": "보내기"}
    if out["ok"]:
        return out
    reset = _local(st.resets_at)
    if reset:
        at = _next_tick(reset)
        out.update(at=_when(at, now), reset=_when(reset, now), at_ts=int(at.timestamp()))
    starts = f"늦어도 {out['at']} 에" if reset else f"쓴 양이 {st.floor}% 밑이 될 때"
    out.update(head="계정 여유 없음", new=f"지금 보내면 {starts} 시작한다", send=f"지금 보내면 {starts} 읽는다", label="여유가 돌아오면 보내기",
               fact=f"{st.name} {st.pct}% 씀, 기준 {st.floor}%" + (f" · {out['reset']} 에 새로 채워진다" if reset else ""))
    if out["wake_off"]:                         # 멈춘 대화에 보내는 글은 예약 발송이 들고 있어 이 잡과 무관하다 — `send` 는 그대로다
        out["new"] = "배치가 꺼져 있어 보내도 저절로는 시작하지 않는다"
    return out


def _far_wait(conn, iid):
    """맡긴 글이 기다리는 다른 PC 와 그 까닭, 없으면 ("", "") — 앞 세션이 돈 PC 가 닿지 않으면 여유가 있어도 시작하지 않는다(`_start`). 처음 시작하는
    대화는 안 기다린다. 다른 PC 가 없으면 SQL 이 없다."""
    import sessguard
    try:
        if not sessguard.has_far() or not tracker.sessions_for(conn, int(iid)):
            return "", ""
        with tracker.hand_press(preview=True):
            pc = sessguard.far_at(conn, int(iid))[0]
        return (pc, why) if pc and (why := sessguard.away_why(pc)) else ("", "")
    except sessguard.RegistryError:
        return "", ""


def _josa(pc):
    import repo_state           # 함수 안 — 조사 도우미만 쓴다
    return repo_state.josa(pc, "이", "가")


def _wait_facts(r, far=("", "")):
    """기다리는 글의 `(제목, 설명)` — `r` 은 `room` 의 답이고 `far` 는 `_far_wait` 의 답이다."""
    soon = f"{resvtime.TICK_MIN}분 안에 시작한다"
    if far[0] and not r.get("wake_off"):
        return f"{_josa(far[0])} 돌아오면 시작한다", (f"{far[1]}. 앞 세션이 거기 있던 대화라 다른 PC 에서 시작하지 않는다. 다시 이어지고 계정 여유가 있으면 {soon}. "
                                              "안 쓰는 PC 면 「PC」 화면에서 등록을 지운 뒤 「지금 시작하기」를 누른다.")
    if r.get("wake_off"):
        return "배치가 꺼져 있어 저절로는 시작하지 않는다", "배치 「판 깨우기」가 꺼져 있다. 켜거나, 「지금 시작하기」를 누르면 바로 시작한다."
    if r["state"] == "full":
        used = f"{r['name']} 계정이 이번 주 몫의 {r['used']}%를 썼다(기준 {r['floor']}%). "
        if r["at"]:
            return f"늦어도 {r['at']} 에 시작한다", f"{used}{r['reset']} 에 새로 채워지고, 그 전에 여유가 생기면 더 일찍 시작한다."
        return "여유가 돌아오면 시작한다", f"{used}{r['floor']}% 밑이 되면 {soon}."
    if r.get("strange"):
        return soon, "그 PC 의 계정은 관제소가 쓴 양을 모르는 것이라 여유를 기다리지 않는다."
    if r["state"] == "unknown":
        return "쓴 양이 읽히면 시작한다", f"지금 계정이 쓴 양을 못 읽는다. 읽히고 {r['floor']}% 밑이면 {soon}."
    return soon, "계정 여유가 돌아왔다." if r["state"] == "room" else "계정 여유 기준이 꺼져 있어 여유를 보지 않는다."


def wait_word(conn, starts=True, ss=()):
    """목록의 둘째 줄 — 「늦어도 16:00 에 시작」. `starts` 가 거짓이면 멈춘 대화에 보낸 글이라 「… 에 읽는다」. `ss` 는 목록이 이미 읽은 그
    대화의 세션 행(새것부터)이다 — 앞 세션의 PC 가 닿지 않으면 그 PC 를 말한다. 대화마다 SQL 을 더 쓰지 않는다."""
    import sessguard
    r, verb = room(conn), "시작" if starts else "읽는다"
    if r["wake_off"] and starts:
        return "배치가 꺼져 있어 시작하지 않는다"
    pc = movedrow.home(ss[0]) if ss and starts else ""
    if pc and sessguard.away_why(pc):
        return f"{_josa(pc)} 돌아오면 시작"
    if r["at"]:
        return f"늦어도 {r['at'].removeprefix('오늘 ')} 에 {verb}"
    return {"full": "여유가 돌아오면", "unknown": "쓴 양이 읽히면"}.get(r["state"], f"{resvtime.TICK_MIN}분 안에") + f" {verb}"


def hold(conn, iid):
    """시작하지 않은 대화를 여유가 돌아올 때까지 기다리게 한다 — 사람이 「여유가 돌아오면 보내기」를 눌렀다. 이미 시작했으면 `Refused`."""
    row = _need(conn, iid)
    if row["kind"] != tracker.CHAT_KIND or tracker.sessions_for(conn, int(iid)):
        raise Refused("이미 시작한 대화다")
    _set(conn, iid, hold_at=_ts(), turn="", turn_at="", fail_kind="", fail_text="", recalled_at="", archived_at="")


def start_held(conn, on_start=None):
    """여유가 돌아왔으면 기다리는 대화를 오래된 것부터 `HELD_MAX` 개까지 띄운다 → 띄운 수. 배치 10분 점검이 부른다.

    두 프로세스가 함께 불러도 하나만 띄운다(`start` 의 `held`). 못 띄운 것은 보통의 못 띄움으로 남고 다음 점검이 다시 띄우지 않는다.
    쓴 양을 못 읽으면 여유가 돌아왔다고 하지 않는다(읽힐 날이 없는 계정은 안 기다린다) — 예약 「계정 여유가 돌아오면」과 같다(`batch.resume_on_acct`).
    `on_start` 는 띄우려 한 대화마다 `(번호, 답)` 으로 불린다 — 배치가 발사마다 이력 한 줄을 남기는 자리다(`batch.start_held_chats`)."""
    tried = done = 0
    for r in conn.execute("SELECT issue_id FROM plain_chat WHERE hold_at<>'' ORDER BY hold_at, issue_id").fetchall():
        if tried >= HELD_MAX:
            break
        with driver.choosing(r["issue_id"], lambda: _model(conn, tracker.get(conn, r["issue_id"]))):
            pc = launchgate.acct_pc(conn, r["issue_id"])
            state = launchgate.room_state(conn, pc=pc, iid=r["issue_id"]).state
        if state == "full" or state == "unknown" and not launchgate.acctroom.strange(pc):
            continue
        try:
            res = start(conn, r["issue_id"], held=True)
        except (Refused, sqlite3.Error, OSError) as e:      # 띄우기 전에 멈췄다 — 기다리는 채로 남고 나머지는 띄운다
            if conn.in_transaction:
                conn.rollback()
            print(f"[plainchat] 기다리던 대화를 못 띄웠다: {type(e).__name__}", file=sys.stderr, flush=True)
            continue
        if res is not None:
            tried, done = tried + 1, done + bool(res["ok"])
            if on_start:
                on_start(r["issue_id"], res)
    return done


def room_wait(conn, iid, alive, now):
    """「계정 여유가 생기면」으로 보낸 글(`chatsched.ROOM`)을 더 기다리게 할 초, 지금 보내도 되면 0. 멈춘 대화만 기다린다 — 깨우는 데
    드는 것이 여유라, 세션이 떠 있으면(`alive`) 바로 들어간다(판단 38). 이슈의 글은 이 막이를 안 탄다."""
    if alive or not tracker.is_chat(tracker.get(conn, iid)):
        return 0
    r = room(conn, dt.datetime.fromtimestamp(now), iid, wakes=True)
    if r["state"] not in ("full", "unknown") or r.get("strange"):
        return 0
    most = resvtime.TICK_MIN * 60
    return int(min(most, max(30, r["at_ts"] - now))) if r["at_ts"] else most


def _fit(text):
    size = len(text.encode("utf-8", "replace"))
    if size > TEXT_MAX:
        raise Refused(f"글이 너무 길다({size // 1024}KB, 상한 {TEXT_MAX // 1024}KB) — 긴 글은 파일로 붙인다", 413)


def _write_text(conn, iid, row, text, *, names=None, retitle=True, **cols):
    """첫 글을 `text` 로 바꾼다. 이름이 글에서 지은 그대로면 새 글로 다시 짓고(`retitle`), 사람이 고친 이름은 둔다. `names` 는 바꾼 뒤의 첨부
    이름들(없으면 지금 첨부), `cols` 는 함께 적을 `plain_chat` 칸이다."""
    now_names = [f["name"] for f in tracker.files_for(conn, iid)]
    at = _parse(row["created"]) or dt.datetime.now()
    title = row["title"]
    if retitle and title == name_of(row["body"], now_names, at):
        title = name_of(text, now_names if names is None else names, at)
    conn.execute("UPDATE issue SET body=?, title=?, updated=? WHERE id=?", (text, title, tracker._now(), int(iid)))
    _set(conn, iid, first_text=text, **cols)


def _waiting(conn, iid):
    row = _need(conn, iid)
    if not row["hold_at"] or row["kind"] != tracker.CHAT_KIND:
        raise Refused("기다리는 글이 없다 — 이미 시작했거나 거뒀다")
    return row


def edit(conn, iid, text):
    """기다리는 첫 글을 고친다. 빈 글은 첨부가 있을 때만 된다."""
    text = (text or "").strip()
    _fit(text)
    with _lock("s", iid):
        row = _waiting(conn, iid)
        if not text and not tracker.files_for(conn, iid):
            raise Refused("보낼 글이 비었다", 400)
        _write_text(conn, iid, row, text)


def add(conn, iid, text, files=()):
    """기다리는 글에 보탠다 — 첫 글 뒤에 빈 줄을 두고 잇고, 시작할 때 함께 간다."""
    text = (text or "").strip()
    if not text and not files:
        raise Refused("보낼 글이나 파일이 없다", 400)
    with _lock("s", iid):
        row = _waiting(conn, iid)
        both = "\n\n".join(x for x in (row["body"], text) if x)
        _fit(both)
        _save_files(conn, iid, files, sum(f["created"] >= row["created"] for f in tracker.files_for(conn, iid)))         # 시작 전 옛 첨부(`restart` 가 가린 것)는 세지 않는다
        if text:
            _write_text(conn, iid, row, both)


def _save_files(conn, iid, files, have=0):
    if have + len(files) > issue_file.MAX_UPLOAD_FILES:
        raise Refused(f"파일은 한 번에 {issue_file.MAX_UPLOAD_FILES}개까지다", 400)
    try:
        return sessionchat._save_all(conn, iid, files)
    except (OSError, sqlite3.Error, issue_file.PartialSave, LookupError) as e:
        raise Refused(f"파일을 저장하지 못했다({str(e) or e.__class__.__name__}) — 보내지 않았다", 500) from e


def _files(conn, iid, since=""):
    fs = [f for f in reversed(tracker.files_for(conn, iid)) if f["created"] >= since]
    info = sessionchat.chat_files(conn, iid, [{"fids": ",".join(str(f["id"]) for f in fs)}])
    return [{"id": f["id"], "name": f["name"], "img": bool(info.get(f["id"], ("", False))[1])} for f in fs]


def recall(conn, iid):
    """기다리는 글을 거둔다 → `{"text", "files": [{"id", "name", "img"}], "repo", "model", "effort"}` — 글 칸으로 돌려줄 것이다. 행은
    목록에서 빠진다(보관한 대화에 남는다 — 쓴 글을 지우지 않는다). 기록이 지워져 새로 시작하려던 대화는 앞 대화의 줄이라 남는다.
    `UNDO_SEC` 안에는 `unrecall` 로 되돌리고, 고쳐서 다시 보내면(`new` 의 `again`) 같은 번호를 쓴다."""
    with _lock("s", iid):
        row, now = _waiting(conn, iid), _ts()
        _set(conn, iid, hold_at="", recalled_at=now, archived_at="" if tracker.sessions_for(conn, int(iid)) else now)
        issue = tracker.get(conn, int(iid))
        return {"text": row["body"], "files": _files(conn, iid, row["created"]), "repo": repos.tag_repo(row["tags"]) or repos.NO_REPO,
                "model": issue["launch_model"] or "", "effort": issue["launch_effort"] or ""}


def unrecall(conn, iid, now=None):
    """거두기를 되돌린다 — 다시 여유를 기다린다. `UNDO_SEC` 가 지났거나 그새 다시 보냈으면 `Refused`."""
    with _lock("s", iid):
        row = _need(conn, iid)
        at = _parse(row["recalled_at"])
        if at is None or row["kind"] != tracker.CHAT_KIND:
            raise Refused("거둔 글이 아니다 — 이미 다시 보냈다")
        if ((now or dt.datetime.now()) - at).total_seconds() >= UNDO_SEC:
            raise Refused(f"거둔 지 {UNDO_SEC}초가 지나 되돌릴 수 없다. 글은 글 칸과 보관한 대화에 있다")
        _set(conn, iid, hold_at=_ts(), recalled_at="", archived_at="")


def _take_recalled(conn, iid, text, files, *, repo, nonce, keep):
    """거둔 대화를 고친 글로 다시 쓸 준비 → 번호. `recalled_at` 은 띄우거나 기다리게 할 때 걷힌다."""
    text = (text or "").strip()
    with _lock("s", iid):
        row = get(conn, iid)
        if row is None or not row["recalled_at"] or row["kind"] != tracker.CHAT_KIND or tracker.sessions_for(conn, int(iid)):
            raise Refused("거둔 글을 찾지 못했다 — 이미 다시 보냈거나 되돌렸다. 아무것도 보내지 않았다")
        olds = tracker.files_for(conn, iid)
        kept = olds if keep is None else [f for f in olds if str(f["id"]) in {str(k) for k in keep}]
        if not text and not kept and not files:
            raise Refused("보낼 글이나 파일이 없다 — 아무것도 보내지 않았다", 400)
        if not repos.KEY_RE.fullmatch(repo or ""):
            raise Refused(f"모르는 저장소다: {repo} — 아무것도 보내지 않았다", 400)
        if len(kept) + len(files) > issue_file.MAX_UPLOAD_FILES:
            raise Refused(f"파일은 한 번에 {issue_file.MAX_UPLOAD_FILES}개까지다 — 아무것도 보내지 않았다", 400)
        _write_text(conn, iid, row, text, names=[f["name"] for f in kept] + [n for n, _d in files], nonce=nonce)
        _retag(conn, iid, row, repo)
        sessionchat._drop(conn, iid, [f["id"] for f in olds if f not in kept])
    return int(iid)


# ── 다시 시작 — 폴더 바꾸기와 기록이 지워진 대화 ────────────────────────────


def _retag(conn, iid, row, repo):
    rest = [t for t in (row["tags"] or "").split(",") if t.strip() and not t.strip().startswith(repos.REPO_TAG_PREFIX)]
    tracker.update(conn, int(iid), tags=repos.with_tag(",".join(rest), repo))


def place(conn, iid, repo):
    """시작하지 못한 대화의 폴더를 바꾼다 → `start` 의 답에 `repo`. 못 띄운 대화는 바로 그 폴더에서 띄우고, 여유를 기다리거나 거둔 대화는
    폴더만 바뀐다(기다리는 중이면 답에 `held`). 지금 세션을 못 띄우는 폴더와 이미 시작한 대화는 `Refused`.

    옛 폴더에서 떴는데 기록하지 못한 세션이 살아 있으면 끄고 간다 — 붙이면 옛 폴더에서 이어지고, 그냥 두면 같은 글로 두 세션이 일한다."""
    if not repos.KEY_RE.fullmatch(repo or ""):
        raise Refused(f"모르는 저장소다: {repo}", 400)
    with _lock("s", iid):
        row = _need(conn, iid)
        if row["kind"] != tracker.CHAT_KIND or row["turn"] == "work" or (tracker.sessions_for(conn, int(iid)) and not row["fail_kind"]):
            raise Refused("시작한 대화의 폴더는 바꿀 수 없다")
        if not _usable(conn, repo, tracker.get(conn, int(iid))):
            raise Refused("그 폴더에서는 지금 세션이 안 뜬다 — 다른 폴더를 고른다")
        if row["fail_kind"] and (why := driver.refusal(conn, iid, lambda: _model(conn, tracker.get(conn, int(iid))))):      # 끄기 앞이다 — 뒤에서 거절하면 그 세션만 잃는다
            raise Refused(f"{why} — 폴더는 그대로다")
        olds = _stop_old(conn, iid, row) if row["fail_kind"] else []
        _retag(conn, iid, row, repo)
        if not row["fail_kind"]:
            return {**_result(iid), "repo": repo, **({"held": True} if row["hold_at"] else {})}
        _set(conn, iid, fail_bg="")
        return {**_start(conn, iid, skip=olds), "repo": repo}


def _stop_old(conn, iid, row):
    """폴더를 바꾸기 전에 앞서 띄운 세션을 정리한다 → 이제 붙이지 않을 세션들. **끄는 것은 이 대화의 발사 기록(`fail_bg`)이 가리키는 세션
    하나뿐이다** — 이름으로만 찾은 세션은 이 대화의 것인지 알 수 없어 끄지 않는다. 대화에 붙은 세션이 늦게 살아났거나, 이름으로만 찾은
    세션이 떠 있거나, 세션 목록을 못 읽었거나, 끄지 못했으면 `Refused`(폴더는 그대로다)."""
    import dispatch
    import issues
    if away := _elsewhere(conn, iid):
        raise Refused(f"{away}. 폴더는 그대로다")
    issue, agents, olds = tracker.get(conn, int(iid)), issues._launch_agents(), []
    if agents is None:
        raise Refused(UNSURE_TEXT)
    if row["fail_bg"] and any(a["id"] == row["fail_bg"] and a.get("pid") for a in agents.values()):
        olds.append(row["fail_bg"])
    seen = _running(conn, issue, olds)[0]
    if seen == "?":
        raise Refused(UNSURE_TEXT)
    if seen == "on":
        _set(conn, iid, fail_kind="", fail_text="")
        raise Refused("앞서 띄운 세션이 늦게 떴다 — 폴더는 그대로이고 이 대화에서 이어 간다")
    if seen in ("lost", "amb"):
        raise Refused(LOST_TEXT if seen == "lost" else AMBIG_TEXT)
    for bg in olds:
        try:
            ok = dispatch.stop_session(bg)[0]
        except Exception as e:  # noqa: BLE001 — 끄는 길의 탈은 여럿이고 모두 「못 껐다」다
            print(f"[plainchat] 옛 폴더의 세션 {bg} 를 못 껐다: {type(e).__name__}", file=sys.stderr, flush=True)
            ok = False
        if not ok:
            raise Refused("옛 폴더에서 떠 있는 세션을 끄지 못했다 — 잠시 뒤 다시 바꾼다")
    return olds


def restart(conn, iid, text, files=(), *, later=False):
    """기록이 지워진 대화를 같은 번호, 같은 폴더에서 새 글로 다시 시작한다(판단 46) → `start` 의 답(`later` 는 `new` 와 같다). 새 세션은 앞
    대화를 모른다(`restarted`). 기록이 남았거나 세션이 살아 있으면 `Refused` — 거기에는 이어서 보낸다."""
    text = (text or "").strip()
    if not text and not files:
        raise Refused("보낼 글이나 파일이 없다", 400)
    _fit(text)
    with _lock("s", iid):
        row = _need(conn, iid)
        if row["kind"] != tracker.CHAT_KIND:
            raise Refused("이슈가 된 대화는 이슈 화면에서 띄운다")
        if row["hold_at"] or row["fail_kind"] or row["turn"] == "work" or not tracker.sessions_for(conn, int(iid)):
            raise Refused("새로 시작할 대화가 아니다 — 이미 시작했거나 기다리는 글이 있다")
        if away := _elsewhere(conn, iid):
            raise Refused(away)
        if any(s["pc"] and s["origin"] != "commit" and _young(s) for s in tracker.sessions_for(conn, int(iid))) and _expired(conn, iid, row):
            raise Refused("다른 PC 에서 갓 시작한 대화라 기록이 아직 안 왔을 수 있다 — 잠시 뒤 다시 누른다")
        if not _expired(conn, iid, row):
            raise Refused("앞 대화가 남아 있다 — 여기서 이어 보낸다")        # 기록을 새로 봐도 있으면 새로 시작하지 않는다(갓 뜬 대화를 지워졌다고 오인하지 않게)
        seen = _running(conn, tracker.get(conn, int(iid)))[0]
        if seen:
            raise Refused({"?": UNSURE_TEXT, "amb": AMBIG_TEXT}.get(seen, "앞 대화가 남아 있다 — 여기서 이어 보낸다"))
        at = _ts()                              # 첨부보다 먼저 — 발사문은 이때부터의 첨부만 싣는다
        _save_files(conn, iid, files)
        _write_text(conn, iid, row, text, retitle=False, created=at, last_at="", last_who="", last_text="", src_mtime=0)
        if later and not room(conn, iid=iid)["ok"]:
            _set(conn, iid, hold_at=_ts(), turn="", turn_at="", recalled_at="", archived_at="")
            return {**_result(iid), "held": True}
        return _start(conn, iid, fresh=True)


def restarted(conn, iid):
    """기록이 지워진 뒤 새로 시작한 대화인가 — 대화 첫 줄에 「앞 대화는 지워져 세션이 모른다」가 선다."""
    return conn.execute("SELECT 1 FROM plain_chat p JOIN issue_session s ON s.issue_id=p.issue_id AND s.origin<>'commit'"
                        " WHERE p.issue_id=? AND s.created<p.created", (_num(iid),)).fetchone() is not None


def _expired(conn, iid, row):
    """세션이 붙었던 대화인데 남은 기록이 없나 — 목록의 `gone` 과 같은 자다. 세션 목록은 묻지 않는다."""
    mine = [(s["claude_sid"] or "", s["bg_id"] or "", _young(s)) for s in tracker.sessions_for(conn, int(iid)) if s["origin"] != "commit"]
    if not mine or row["turn"] == "work":
        return False
    names = transcript.sid_names()
    # 이름 기억(60초)에 없어도 디스크를 그 세션 하나만 새로 보고서야 「지워졌다」고 한다 — 갓 뜬 세션의 기록은 기억이 데워진 뒤에 생긴다
    return not any(any(n == sid or (bg and n.startswith(bg + "-")) for n in names) or transcript.look_fresh(sid, bg, young)
                   for sid, bg, young in mine)


RECENT_S = 600


def _young(s, now=None):
    """갓 뜬 세션인가(`RECENT_S` 초 안) — 기록 파일이 아직 안 보일 수 있어 「없음」을 기억하지 않고 늘 새로 본다."""
    at = _parse(s["created"])
    return at is None or ((now or dt.datetime.now()) - at).total_seconds() < RECENT_S


_FOOT = "이 대화는 아직 시작하지 않았다. 시작되면 여기서 이어 쓴다"
_ACTS = {"place": ("폴더 바꾸기", "source"), "retry": ("다시 띄우기", "restart_alt"), "edit": ("글 고치기", "edit"), "recall": ("거두기", "undo"),
         "startnow": ("지금 시작하기", "play_circle"), "restart": ("같은 폴더에서 새로 시작", "restart_alt")}


def start_card(conn, iid):
    """세션이 없는 대화의 화면 재료, 이어 쓸 수 있는 대화(와 지금 띄우는 중)면 None. 읽기만 하고 세션 목록을 묻지 않는다.

    `kind` 는 `trust`·`glitch`(못 띄움) · `hold`(여유를 기다림) · `recalled`(거뒀다) · `gone`(기록이 지워졌다). `text`·`files`·`at` 은 쓴 글,
    그 첨부, 쓴 때. `title`·`body`·`help` 는 안내이고 `why` 는 못 띄운 까닭 원문이다(글과 명령줄은 안 들었다). `actions` 는 단추
    `{"op", "label", "icon", "pri"}` 를 놓을 차례로, `pri` 가 채운 단추다. `foot` 은 글 칸 자리의 한 줄(빈 글이면 글 칸을 둔다)."""
    row = get(conn, iid)
    if row is None or row["kind"] != tracker.CHAT_KIND:
        return None
    key = repos.tag_repo(row["tags"]) or repos.NO_REPO
    why = help_ = ""
    foot = _FOOT
    if row["hold_at"]:
        kind, ops, foot = "hold", ("edit", "recall", "startnow"), ""
        title, body = _wait_facts(room(conn, of=iid), _far_wait(conn, iid))
    elif row["fail_kind"] == "trust":
        kind, ops, why = "trust", ("place", "retry"), row["fail_text"]
        title, body = "이 폴더에서는 아직 세션이 안 뜬다", "쓴 글은 위에 그대로 있으니 폴더만 바꾸면 바로 간다."
        if "not trusted" in why.lower():
            where = "저장소 없이 여는" if key == repos.NO_REPO else repos.names(conn).get(key, key)          # 머리의 이름과 같다(`talkview.plain_place`)
            body = f"Claude 가 {where} 폴더를 처음 본다. {body}"
            help_ = "꼭 이 폴더여야 하면 PC 터미널에서 이 폴더로 claude 를 한 번 열어 폴더를 믿는다고 답한 뒤에 다시 띄운다. 그 전에는 또 막힌다."
    elif row["fail_kind"]:
        kind, ops, why = "glitch", ("retry", "place"), row["fail_text"]
        title, body = "세션이 제때 안 떴다", "쓴 글은 위에 그대로 있고, 다시 띄워도 두 번 가지 않는다."
    elif _expired(conn, iid, row):
        import plainlist
        kind, ops, foot = "gone", ("restart",), ""
        title, body = plainlist.GONE, ""
    elif row["recalled_at"]:
        kind, ops = "recalled", ("startnow", "place")
        title, body = "보내지 않고 거둔 글이다", "지금 시작하면 이 글로 시작한다."
    else:
        return None
    return {"kind": kind, "text": row["body"] or "", "files": _files(conn, iid, row["created"]), "at": row["created"], "repo": key, "title": title,
            "body": body, "help": help_, "why": why, "foot": foot,
            "actions": [{"op": op, "label": _ACTS[op][0], "icon": _ACTS[op][1], "pri": kind != "hold" and i == 0} for i, op in enumerate(ops)]}


def _reply(res):
    """`start` 의 답 → 화면에 줄 답 — 띄웠으면 `{"ok": true, "id", "loc"}`, 기다리게 했으면 `held`, 못 띄웠으면 `ok` 가 거짓이고
    `fail_kind`·`error` 가 실린다."""
    out = {"ok": res["ok"], "id": res["id"], "loc": f"{PATH}/{res['id']}", **{k: res[k] for k in ("repo", "held") if k in res}}
    return out if res["ok"] else {**out, "fail_kind": res["fail_kind"], "error": res["error"]}


def _uploads(files):
    """올린 파일 → `[(저장 이름, 바이트)]`. 못 받는 파일이 하나라도 있으면 `Refused`."""
    images, others, bad = sessionchat.prepare_files([f for f in files if f["name"] == "files"])
    if bad:
        raise Refused("파일을 받지 못했다 — " + ", ".join(f"{n or '이름 없음'}: {why}" for n, why in bad) + ". 아무것도 만들지 않았다", 400)
    if len(images) + len(others) > issue_file.MAX_UPLOAD_FILES:
        raise Refused(f"파일은 한 번에 {issue_file.MAX_UPLOAD_FILES}개까지다 — 아무것도 만들지 않았다", 400)
    return images + others


def handle_new(fields, files):
    """`POST /talk/new` 의 몸통(토큰은 콘솔이 쟀다) → (code, 답). 칸은 `text`·`files`·`repo`·`model`·`effort`·`nonce`,
    「여유가 돌아오면 보내기」면 `hold=1`, 거둔 글을 다시 보내면 `from`(그 번호)과 `fids`(남길 첨부 번호들, 쉼표).

    띄웠으면 200 `{"ok": true, "id", "loc"}`, 여유를 기다리면 거기에 `"held": true`. 만들었지만 못 띄웠으면 200 `{"ok": false, "id", "loc", "fail_kind", "error"}` — 글은 그 대화에
    남아 있다. 받을 수 없는 요청은 4xx·5xx `{"ok": false, "error"}` 이고 아무것도 만들지 않았다. 저장소 키는 꼴만 본다 — 꺼졌거나
    등록에 없는 저장소는 만든 뒤 `fail_kind="trust"` 로 남겨, 쓴 글을 지닌 채 폴더를 바꾸게 한다."""
    one = sessionchat._one
    text = sessionchat._text_field(fields, "text")
    nonce, model, effort = one(fields, "nonce"), one(fields, "model"), one(fields, "effort")
    try:
        if not NONCE_RE.fullmatch(nonce):
            raise Refused("보내기 열쇠가 없거나 꼴이 틀리다 — 화면을 다시 받는다. 아무것도 만들지 않았다", 400)
        if model and not driver.model_ok(model):
            raise Refused(f"모르는 모델이다: {model} — 아무것도 만들지 않았다", 400)
        if effort and not driver.effort_ok(effort):
            raise Refused(f"모르는 effort 다: {effort} — 아무것도 만들지 않았다", 400)
        size = len(text.encode("utf-8", "replace"))
        if size > TEXT_MAX:
            raise Refused(f"글이 너무 길다({size // 1024}KB, 상한 {TEXT_MAX // 1024}KB) — 긴 글은 파일로 붙인다. 아무것도 만들지 않았다", 413)
        ups, again = _uploads(files), one(fields, "from")
        if again and not again.isdecimal():
            raise Refused("거둔 대화의 번호 꼴이 아니다 — 아무것도 보내지 않았다", 400)
        conn = tracker.connect()
        try:
            res = new(conn, text, ups, repo=one(fields, "repo") or repos.NO_REPO, nonce=nonce, model=model, effort=effort,
                      later=one(fields, "hold") == "1", again=int(again or 0), keep=one(fields, "fids").split(",") if "fids" in fields else None)
        finally:
            conn.close()
    except Refused as e:
        return e.code, {"ok": False, "error": str(e)}
    except (sqlite3.Error, OSError) as e:
        return 500, {"ok": False, "error": f"저장소 오류 — {str(e) or e.__class__.__name__}"}
    return 200, _reply(res)


# ── 한 대화의 동작 `POST /talk/<번호>/<동작>` ───────────────────────────────


def promote_facts(conn, iid):
    """「이슈로 바꾸기」 확인 판의 재료 → `{"title", "undo_sec", "team", "sentence", "points"}`. `title` 은 제목 칸에 미리 설 이름,
    `sentence` 는 팀원에게 보이나 한 줄, `points` 는 판에 적을 세 줄(`sentence` 가 마지막)이다."""
    row = _need(conn, iid)
    team = _team_repo(conn, iid)
    sentence = ("팀 저장소라 코드를 머지할 때 제목, 고친 내용, 커밋, 리포트가 팀에 올라간다. 이 대화의 글과 붙인 파일은 팀에 안 올라간다." if team else
                "팀원에게는 보이지 않는다.")
    return {"title": row["title"], "undo_sec": UNDO_SEC, "team": team, "sentence": sentence, "points": [
        "이슈 목록에 서고, 이 목록에도 같은 자리에 「이슈」로 남는다.",
        f"{UNDO_SEC}초 안에 되돌릴 수 있다. 그 뒤에는 이슈로 남고, 필요 없으면 이슈 화면에서 닫는다.", sentence]}


def _from_own_session(conn, iid):
    """이 요청을 이 대화의 세션이 보냈나 — 그러면 답이 곧 세션이 읽는 글이다."""
    sid = tracker._src_now()[2]
    return bool(sid) and any((s["claude_sid"] or "").startswith(sid) or s["bg_id"] == sid for s in tracker.sessions_for(conn, int(iid)))


def _op_promote(conn, iid, fields):
    """칸 `title`(빈 값이면 지금 이름)·`body`. `cli=1`(`bin/talk-to-issue`)이면 이미 이슈가 된 대화의 제목과 본문을 고치고, 답에 세션이
    읽을 글 `text` 를 싣는다. 이 대화의 세션이 부른 것이 아니면 세션에는 10초 뒤에 따로 알린다(`tell`). `raw=1`(작업자 PC 의 명령, 이슈 #20676)이면
    `text` 의 명령 자리를 안 채운다 — 부른 쪽이 제 자리로 채운다."""
    title, body = sessionchat._one(fields, "title"), sessionchat._text_field(fields, "body")
    told = False
    if sessionchat._one(fields, "cli") == "1":
        told = _from_own_session(conn, iid)
        to_issue(conn, iid, title, body, told=told)
    else:
        promote(conn, iid, title, body=body)
    if not told:
        tell_soon(iid)
    row = get(conn, iid)
    out = {"title": row["title"], "loc": f"/issues/{int(iid)}", "undo_sec": 0 if told else UNDO_SEC}
    if sessionchat._one(fields, "cli") == "1":
        out["text"] = issue_text(conn, iid, write=not _has_issue_body(row), fill=sessionchat._one(fields, "raw") != "1")
    return out


def _op_unpromote(conn, iid, _fields):
    unpromote(conn, iid)
    return {"title": get(conn, iid)["title"]}


def _op_rename(conn, iid, fields):
    rename(conn, iid, sessionchat._one(fields, "title"))
    return {"title": get(conn, iid)["title"]}


def _op_archive(conn, iid, _fields):
    """담아 둔 턴은 늦을 수 있어(답을 막 마쳤거나 막 일하기 시작했다) 기록부터 다시 읽고 잰다."""
    if not get(conn, iid)["archived_at"]:
        import issues           # 늦은 import — 두 모듈이 이 모듈을 싣는다
        import plainlist
        plainlist.refresh(conn, agents=issues._launch_agents())
        if plainlist.asked(conn, iid):
            raise Refused(ASKING_TEXT.format(what="보관할"))
        archive(conn, iid)
    return {"undo_sec": UNDO_SEC}


def _op_delete(conn, iid, _fields):
    """보관과 같이 기록부터 다시 읽는다 — 보관한 대화도 머지 결과 같은 사건에 깨어 일하고 있을 수 있다."""
    import issues
    import plainlist
    agents = issues._launch_agents()
    plainlist.refresh(conn, agents=agents)
    delete(conn, iid, agents)


def _op_start(conn, iid, _fields):
    """「다시 띄우기」와 「지금 시작하기」 — 사람이 누른 발사라 계정 여유를 안 본다."""
    return _reply(start(conn, iid))


def _op_place(conn, iid, fields):
    """답의 `place` 는 바뀐 폴더의 글이다 — 열려 있는 대화 면이 새로 읽지 않고 머리를 고친다(`web/plainops.js` `placed`)."""
    import talkview
    return {**_reply(place(conn, iid, sessionchat._one(fields, "repo"))), "place": talkview.plain_place(conn, tracker.get(conn, int(iid)))}


def _op_recall(conn, iid, _fields):
    return {**recall(conn, iid), "undo_sec": UNDO_SEC}


def _op_edit(conn, iid, fields):
    edit(conn, iid, sessionchat._text_field(fields, "text"))
    row = get(conn, iid)
    return {"title": row["title"], "text": row["body"]}


def _op_add(conn, iid, fields):
    add(conn, iid, sessionchat._text_field(fields, "text"), _uploads(fields["files"]))
    return {"text": get(conn, iid)["body"]}


def _op_restart(conn, iid, fields):
    return _reply(restart(conn, iid, sessionchat._text_field(fields, "text"), _uploads(fields["files"]),
                          later=sessionchat._one(fields, "hold") == "1"))


# 파일을 함께 받는 동작 — 본문이 multipart 이고 올린 파일이 `fields["files"]` 에 실린다. 나머지는 urlencoded 폼이다.
FILE_OPS = ("add", "restart")
LAUNCH_OPS = ("retry", "startnow", "place", "restart")      # 세션을 띄울 수 있는 동작 — 콘솔이 세션 목록 캐시를 비운다
# 동작 이름 → `함수(conn, 번호, 칸들)`. 안 되면 `Refused` 를 던지고, 답에 실을 칸의 사전이나 None 을 돌려준다.
OPS = {"promote": _op_promote, "unpromote": _op_unpromote, "rename": _op_rename, "archive": _op_archive, "delete": _op_delete,
       "unarchive": lambda conn, iid, _f: unarchive(conn, iid), "pin": lambda conn, iid, _f: pin(conn, iid, True),
       "unpin": lambda conn, iid, _f: pin(conn, iid, False), "seen": lambda conn, iid, _f: seen(conn, iid),
       "retry": _op_start, "startnow": _op_start, "place": _op_place, "recall": _op_recall, "unrecall": lambda conn, iid, _f: unrecall(conn, iid),
       "edit": _op_edit, "add": _op_add, "restart": _op_restart}
_OP_RE = re.compile(re.escape(PATH) + r"/([0-9]{1,12})/([a-z]+)")


def op_path(path):
    """`/talk/<번호>/<동작>` → `(번호, 동작)`, 아니거나 모르는 동작이면 None."""
    m = _OP_RE.fullmatch(path or "")
    return (int(m[1]), m[2]) if m and m[2] in OPS else None


def is_op_path(path):
    """폼으로 받는 동작의 주소인가 — 파일을 받는 것(`FILE_OPS`)은 `is_file_op_path` 다."""
    got = op_path(path)
    return got is not None and got[1] not in FILE_OPS


def is_file_op_path(path):
    got = op_path(path)
    return got is not None and got[1] in FILE_OPS


_OP_SEEN = {}                                  # (번호, 동작, 열쇠) → 됐던 답. 콘솔 프로세스 하나의 짧은 기억이다
_OP_SEEN_MAX = 256


def _once(conn, iid, op, fields):
    """`add`·`restart` 는 화면이 보낸 열쇠(`nonce`)가 있으면 같은 열쇠의 두 번째부터는 다시 하지 않고 됐던 답을 준다 — 답이 유실돼 사람이
    다시 누르면 글과 파일이 두 번 붙거나 세션이 또 뜨는 것을 막는다. 거절된 요청은 기억하지 않는다. 열쇠가 없거나 꼴이 틀리면(옛 화면) 막지 않는다."""
    nonce = sessionchat._one(fields, "nonce") if op in FILE_OPS else ""
    if not NONCE_RE.fullmatch(nonce):
        return OPS[op](conn, int(iid), fields)
    key = (int(iid), op, nonce)
    with _lock("n", "%d/%s/%s" % key):
        if key in _OP_SEEN:
            return _OP_SEEN[key]
        got = OPS[op](conn, int(iid), fields)
        while len(_OP_SEEN) >= _OP_SEEN_MAX:
            _OP_SEEN.pop(next(iter(_OP_SEEN)))
        _OP_SEEN[key] = got
        return got


def handle_op(iid, op, fields, files=()):
    """`POST /talk/<번호>/<동작>` 의 몸통(토큰은 콘솔이 쟀다) → (code, 답). 됐으면 200 `{"ok": true, "id", …}`, 대화였던 적이 없는 번호는
    404, 안 되는 상태는 409 와 까닭 `{"ok": false, "error"}` 다. 세션을 띄우는 동작(`LAUNCH_OPS`)이 못 띄우면 200 `{"ok": false, "id", "loc",
    "fail_kind", "error"}` 다 — `POST /talk/new` 와 같다."""
    try:
        conn = tracker.connect()
        try:
            _need(conn, iid)
            got = _once(conn, iid, op, {**fields, "files": list(files)} if op in FILE_OPS else fields)
        finally:
            conn.close()
    except Refused as e:
        return e.code, {"ok": False, "error": str(e)}
    except (sqlite3.Error, OSError) as e:
        return 500, {"ok": False, "error": f"저장소 오류 — {str(e) or e.__class__.__name__}"}
    return 200, {"ok": True, "id": int(iid), **(got or {})}
