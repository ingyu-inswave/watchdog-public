"""사람 말 목록과 그 처리(이슈 #20836) — 사람이 보낸 말마다 세션이 어떻게 받았는지를 표 `said_mark` 에 남긴다.

목록은 세션이 적지 않고 여기(`asks`)가 기록에서 뽑는다. 갈래는 넷이다(설계 4절).

- `chat` — 이 이슈의 세션에 닿은 글(`issue_session_chat`)
- `answer` — 이 이슈의 결정에 사람이 글로 적은 답. 그림이나 파일만 보낸 답도 든다. 보기만 고른 답은 결정 기록이 이미 말해 뺀다
- `relay` — 다른 대화의 글을 옮긴 기록(`issue_log.src_mid`). 조수가 전한 말이 여기 든다
- `flip` — 「시킨 말과 다르게」(종류 `said`)를 사람이 뒤집은 결정. 보기만 눌러도 새 사람 말이다

턴이 끝날 때마다, 닫을 때마다, 발사문을 지을 때마다 돌므로 이슈 번호의 색인으로만 읽는다. 사람 글 원문은 표에 베끼지 않고 대화 번호(`c…`,
`dec-<결정 번호>`)로 가리킨다. 표는 이 PC 에만 있고 팀 서버로 보내지 않는다.

`decisions`·`issues`·`sessionchat`·`teampromote`·`timeline` 은 함수 안에서만 import 한다 — 그쪽이 이 모듈을 부른다.

남기는 길은 `mark` 하나다(설계 3·5). 다르게 한 것(`OFF`)이면 세션 자체 결정과 종류 `said` 의 `settled` 줄을 함께 만들고 사람에게 알린다.
같은 「무엇을」을 다시 남겨 처리나 맡은 이슈가 바뀌면 결정을 새로 만들고, 앞 결정의 `settled` 줄은 `mode='asked'` 에 `flip_did` 가 새 결정인
꼴로 물러난다 — 종류는 `said` 그대로다."""
import contextlib
import datetime
import hashlib
import json
import re
import sys
import unicodedata
from typing import NamedTuple

import defaults
import prompt_pieces
import settle
import tracker
from settle import Refused

ACTS = ("그대로", "요청아님", "넘김", "일부", "미룸", "안함")
OFF = ACTS[2:]                      # 「다르게 한 것」 — 사람에게 알린다
KIND = "said"                       # `settled.kind` — 묻지 않고 정한 것이 아니라 `settle.KINDS` 에 없다
GATE = "said.gate"
SINCE = "said.since"                # 이때부터 온 말만 센다 — `tracker._migrate` 가 처음 찍는다
_LANDED = ("sent", "waking")        # 세션에 넘어간 글의 상태. 깨워서 넣은 글은 끝까지 `waking` 으로 남고, 못 깨우면 `failed` 가 된다
_TAKEN_BACK = ("drop", "swap", "move")     # 읽힌 뒤에 거둔 글 — 빼라고 했다, 아래 글로 바꿨다, 다른 대화로 옮겼다. 멈춤(`stop`)은 말을 거둔 것이 아니다
_GONE = "(지워진 글)"
NOTIFY_KIND = "said_off"            # 알림 종류 「시킨 말과 다르게」
TITLE_HEAD = "시킨 말과 다르게"
AS_SAID = "말한 대로 한다"          # 결정의 보기 2 — 보기 1 은 세션이 한 것이다
LATE_HOURS = 12                     # 받은 세션이 아직 돌아도 이만큼 지나면 「안 적힌 말」이다
LATE_DONE_DAYS = 7                  # 닫힌 이슈의 말은 이만큼 지나면 뺀다 — 적을 세션이 없어 목록이 늘기만 한다
_FRESH_MIN = 5                      # 이보다 새 말은 세션이 안 보여도 끝난 것으로 안 친다 — 막 띄우거나 깨우는 중일 수 있다
TITLE_MAX = 22                      # 폰 알림 제목 한 줄의 폭. 넘으면 뒤의 「어떻게」가 잘린다
RING_MAX = 8                        # 한 이슈에서 하루에 폰이 울리는 수 — 처리를 번갈아 바꾸는 세션은 결정이 새로 서 번번이 울린다
COPY_MIN = 20                       # 사람 글과 이만큼 이어 같으면 베낀 것이다 — 다르게 한 것의 글은 결정 본문이 되어 팀 서버, 알림, 리포트로 나간다
_NAME = re.compile(r"[!-~]{12,}")     # 빈칸 없는 긴 영문 토막 — 파일 경로, 주소
MISMATCH = ("보기와 함께 적은 글이 있다. 글이 고른 보기나 카드의 「밖」과 어긋나면 글을 따른다. "
            "따르지 않는 것이 있으면 issue-said 로 남긴다.")        # 보기를 고르며 글도 적은 답을 받은 세션에게(설계 6)
_LIST_MAX = 8                       # 거절하며 보이는 말의 수


class Ask(NamedTuple):
    """사람 말 하나. `text` 는 원문이고, 붙인 것만 보냈으면 「(그림 1장)」, 원문이 지워졌으면 빈 글이다."""
    mid: str
    at: str
    src: str            # chat·answer·relay·flip
    text: str
    did: int | None     # 그 말이 결정의 답이면 결정 번호


def on(conn, iid) -> bool:
    """이 이슈의 말에 처리를 받나. 일반 대화는 아니고 조수는 든다. 팀원 요청은 서버가 보통 쓰기를 거절해 결정도 뒤집기도 남길 수 없어
    뺀다. 팀으로 올라간 옛 번호의 말은 새 번호가 맡는다."""
    return _off_why(conn, iid) is None


def _off_why(conn, iid):
    """처리를 받지 않는 까닭 `(HTTP 코드, 글)`, 받으면 None."""
    import teampromote
    if not defaults.get(conn, GATE):
        return 409, "처리 남기기가 꺼져 있다 — 남기지 않고 이어 가라"
    row = tracker.get(conn, iid)
    if row is None:
        return 404, f"없는 이슈다: #{iid}"
    if tracker.is_chat(row):
        return 409, "일반 대화의 글에는 처리를 남기지 않는다"
    if tracker.is_ask(conn, iid):
        return 409, "팀원 요청에는 처리를 남기지 않는다"
    new = teampromote.promoted_to(conn, iid)
    return None if new is None else (409, f"팀으로 올라간 이슈다 — 새 번호 #{new} 로 남긴다")


def asks(conn, iid) -> list[Ask]:
    """이 이슈가 받은 사람 말 — 온 차례. 꺼져 있으면 빈 목록이다."""
    iid = int(iid)
    if not on(conn, iid):
        return []
    talk = tracker.talk_ids(conn, iid)          # 팀으로 올리면 글과 옮긴 기록의 번호는 옛 이슈에 남는다
    since = _since(conn, talk)
    if not since:
        return []
    out = {}
    for a in (*_chats(conn, talk, since), *_answers(conn, iid, since), *_relays(conn, talk, since)):
        out.setdefault(a.mid, a)
    return sorted(out.values(), key=lambda a: a.at)


def bare(conn, iid) -> list[Ask]:
    """처리가 하나도 없는 말."""
    got = asks(conn, iid)
    have = {m["mid"] for m in marks(conn, iid)} if got else set()
    return [a for a in got if a.mid not in have]


def marks(conn, iid, mid=""):
    """이 이슈의 처리 줄 — 남긴 차례. `mid` 를 주면 그 말의 것만."""
    if mid:
        return conn.execute("SELECT * FROM said_mark WHERE mid=? AND issue_id=? ORDER BY id", (mid, int(iid))).fetchall()
    return conn.execute("SELECT * FROM said_mark WHERE issue_id=? ORDER BY id", (int(iid),)).fetchall()


def head(ask, n=40) -> str:
    """그 말의 앞 `n` 자 한 줄."""
    text = " ".join(ask.text.split())
    if not text:
        return _GONE
    return text if len(text) <= n else text[:n].rstrip() + "…"


@contextlib.contextmanager
def gate_write(conn):
    """`said.gate` 의 값이 바뀔 수 있는 쓰기를 감싼다 — 꺼져 있던 것이 켜졌으면 켠 때를 `SINCE` 에 적는다. 안 적으면 꺼 둔 동안의 말이 한꺼번에
    닫기를 막는다. 견주는 것은 이긴 값이라(잠금, 내 값, 팀 값, 공장값) 켜진 것을 다시 저장하면 안 바뀐다. 커밋은 부른 쪽 몫이다."""
    was = defaults.get(conn, GATE)
    yield
    if not was and defaults.get(conn, GATE):
        now = tracker._now()
        conn.execute(tracker._SETTING_PUT, (SINCE, now, now))


# ---- 턴 끝 -----------------------------------------------------------------------

def unsaid(conn, bg):
    """세션 `bg` 가 받았는데 처리가 없는 말 → `(이슈 번호 또는 None, [(이슈 번호, Ask)])`. 멈춤 훅이 턴 끝마다 묻는다(설계 7.2).

    앞의 번호는 그 세션의 이슈(커밋 제목으로 우연히 붙은 것은 빼고, 열린 것 먼저)다. 일반 대화의 세션이면 None 이다. 이어달리기한 세션은 이슈를
    여럿 물어 말마다 제 이슈를 단다. 넘겨주고 멎는 세대(열린 인계 잠금의 옛 쪽, 정지가 큐에 선 세션)는 아무 말도 안 맡는다 — 새 세대가 맡는다."""
    import batch
    rows = {}
    for r in tracker.issues_of_session(conn, bg):
        if r["issue_id"] not in rows or rows[r["issue_id"]]["origin"] == "commit":
            rows[r["issue_id"]] = r
    main = min((r for r in rows.values() if r["origin"] != "commit"), key=lambda r: r["state"] == "done", default=None)
    if main is None or main["kind"] == tracker.CHAT_KIND:
        return None, []
    if any(l["old_bg"] == bg for i in rows for l in tracker.leases_open(conn, i)) or any(bg in batch._queued_stop_bgs(conn, i) for i in rows):
        return main["issue_id"], []
    return main["issue_id"], [(iid, a) for iid in rows for a in _charge(conn, iid, bg, bare(conn, iid))]


def _charge(conn, iid, bg, words):
    """그 이슈의 말 `words` 가운데 세션 `bg` 가 맡는 것.

    이슈의 말은 가장 새 세대 하나가 맡는다 — 띄운 세션과 그것을 이은 세션, 그런 세션이 없으면 마지막에 붙인 세션, 조정 이슈면 조정자 칸의
    세션이다. 다만 세대가 아닌 세션(머지 수리와 그것을 이은 세션, 곁에 붙은 세션, 커밋으로 붙은 세션)에 바로 보낸 글은 그 세션이 맡는다.
    나머지 세션은 제게 바로 온 글만, 앞 세대면 새 세대가 뜬 뒤에 온 것만 맡는다 — 그 전의 말은 새 세대의 발사문에 실렸다."""
    if not words:
        return []
    import coord
    rows = [r for r in tracker.sessions_for(conn, iid) if r["bg_id"]]          # 새것부터
    slot = tracker.coord_slot(conn) if coord.is_coord(tracker.get(conn, iid)) else None
    if slot:
        holder, since = slot["bg_id"], slot["since"]
        gens = {holder, *(r["bg_id"] for r in rows if r["origin"] not in ("repair", "commit"))}       # 조정자는 세대마다 붙이기로 묶인다
    else:
        repair = tracker.repair_line(conn, iid, rows)
        pool = [r for r in rows if r["origin"] in ("launch", "inherit", "promote") and r["bg_id"] not in repair] or \
            [r for r in rows if r["origin"] == "attach"][:1]
        gens, since, holder = {r["bg_id"] for r in pool}, pool[0]["created"] if pool else "", pool[0]["bg_id"] if pool else ""
        if since <= max((r["created"] for r in rows if r["bg_id"] == bg), default=""):
            since = ""
    talk = tracker.talk_ids(conn, iid)
    typed = {r["mid"]: (r["bg"], r["created"]) for r in conn.execute(
        f"SELECT mid, substr(sid, 1, 8) AS bg, created FROM issue_session_chat WHERE issue_id IN ({_marks(talk)})", talk)}
    aside = {r["bg_id"] for r in rows} - gens
    if holder == bg:
        return [a for a in words if typed.get(a.mid, ("",))[0] not in aside]
    return [a for a in words if a.mid in typed and typed[a.mid][0] == bg and typed[a.mid][1] >= since]


class Word(NamedTuple):
    """화면에 보일 사람 말 하나. `href` 는 대화에서 그 말풍선이나 답 줄이 선 자리이고, 말이 지워졌거나 거둔 것이면 빈 글이다."""
    mid: str
    at: str
    text: str
    href: str


def word(conn, mid) -> Word:
    """대화 번호가 가리키는 말. 처리를 받는지는 안 본다 — 기능을 껐거나 `SINCE` 앞의 말이어도 이미 남긴 줄은 원문을 보인다."""
    import decisions
    import timeline
    mid, home, text, did = _source(conn, mid)
    if did is not None:
        row = tracker.get_decision(conn, did)
        typed = decisions.typed_text(row, decisions.mine_login(conn))
        at, spot = row["answered_at"], f"{'m-dec' if typed else 'da'}-{did}"
        if not typed and row["answer_opt"] and text == _whole(row):
            text = tracker._answer_label(row)               # 고른 것만 남은 답 — 앞의 보기 번호를 뗀다
    else:
        row = conn.execute("SELECT created FROM issue_session_chat WHERE mid=? ORDER BY id DESC LIMIT 1", (mid,)).fetchone()
        at, spot = row["created"] if row else "", f"m-{mid}"
    gone = home is None or text is None
    return Word(mid, timeline.norm(at) if at else "", text or _GONE, "" if gone else f"/issues/{home}/talk#{spot}")


# ---- 안 적힌 말 ------------------------------------------------------------------

def late(conn, now=None, within=None):
    """처리가 없는 채 받은 세션이 끝났거나 `LATE_HOURS` 가 지난 말 → `[(이슈 번호, Ask)]`, 새것부터(설계 7의 4). `within` 을 주면 온 지 그 시간
    안의 것만이다."""
    return [(iid, a) for iid, a, _ended in late_rows(conn, now, within)]


def late_rows(conn, now=None, within=None):
    """`late` 에 받은 세션이 끝났나를 더한 것 → `[(이슈 번호, Ask, 끝났나)]`. 닫힌 이슈의 말은 온 지 `LATE_DONE_DAYS` 일까지만 든다. 세션에
    닿은 자취가 없는 말(`_received`)은 「끝남」이 아니라 `LATE_HOURS` 만 잰다.

    이슈마다 말을 뽑는 것은 비싸 처리가 빠졌을 만한 이슈만 먼저 고른다(`_unmarked`). 산 세션은 등록부를 한 번 읽어 한꺼번에 가린다. 답이 다음
    회차를 기다리는 이슈는 아직 받은 세션이 없어 끝난 것이 아니다."""
    since = tracker.setting_get(conn, SINCE)
    if not since or not defaults.get(conn, GATE):
        return []
    now = datetime.datetime.fromisoformat(now or tracker._now())

    def ago(**kw):
        return (now - datetime.timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%S")
    since = max(since, ago(hours=within)) if within else since
    got = [(iid, a) for iid in _unmarked(conn, since) for a in bare(conn, iid) if a.at >= since]
    if not got:
        return []
    ids = sorted({iid for iid, _a in got})
    done = {r["id"] for r in conn.execute(f"SELECT id FROM issue_task WHERE id IN ({_marks(ids)}) AND state='done'", ids)}
    stale = ago(days=LATE_DONE_DAYS)
    got = [(iid, a) for iid, a in got if iid not in done or a.at >= stale]
    waits = {r["id"] for r in conn.execute(f"SELECT id, tags FROM issue_task WHERE id IN ({_marks(ids)}) AND state<>'done'", ids)
             if tracker.WAIT_DECISION_TAG in (r["tags"] or "").split(",")}
    busy, fresh, old = _live_issues(conn, ids) | waits, ago(minutes=_FRESH_MIN), ago(hours=LATE_HOURS)
    rows = [(iid, a, iid not in busy and a.at <= fresh and _received(conn, iid, a)) for iid, a in got]
    return sorted((r for r in rows if r[2] or r[1].at <= old), key=lambda r: r[1].at, reverse=True)


def _received(conn, iid, ask):
    """그 말이 이 이슈의 세션에 닿은 자취가 있나 — 세션에 친 글, 그 말 뒤에 뜬 회차(발사문에 실렸다), 산 세션에 넣은 결정 답 셋이다. 옮겨 적기만
    한 말은 세션이 없던 이슈나 말보다 먼저 끝난 세션이 받은 적이 없다."""
    import timeline
    if ask.src == "chat":
        return True
    at, talk = timeline.norm(ask.at), tracker.talk_ids(conn, iid)
    if any(timeline.norm(r["created"]) >= at for i in talk for r in tracker.sessions_for(conn, i)):
        return True
    return ask.src != "relay" and any(      # 줄 머리는 `batch._inject_live` 의 것 — `settleflip._told` 와 같게 읽는다
        r["text"].startswith("[결정 재개] 답을") and "넣지 못했다" not in r["text"] and timeline.norm(r["at"]) >= at
        for i in talk for r in tracker.logs(conn, i))


def _live_issues(conn, ids):
    """산 세션이 묶인 이슈들 — 등록부를 못 읽었으면 모두 산 것으로 친다. 모르는 것을 끝났다고 말하지 않는다."""
    import sessguard
    try:
        reg = sessguard.shown_rows()
        return {i for i in ids if sessguard.live_bound(conn, i, reg)}
    except Exception as e:  # noqa: BLE001 — 세션을 못 읽는다고 화면과 저녁 알림이 서지 않으면 안 된다
        print(f"[said] 산 세션을 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return set(ids)


def _unmarked(conn, since):
    """`since` 뒤에 받은 말 가운데 처리 줄이 없는 것이 있을 만한 이슈들 — 넉넉히 고르고, 무엇이 말인지는 `asks` 가 정한다.

    세 표 모두 시각 색인으로 `since` 뒤만 읽는다(`tracker._migrate`). 보기만 고른 답은 처리가 안 남는 것이 맞아 여기서 뺀다 — 안 빼면 결정을 받은
    이슈가 다 걸린다. 시각의 꼴이 섞여 있어(`timeline.norm`) 하루 앞부터 본다."""
    import decisions
    import issues
    import teampromote
    floor = (datetime.datetime.fromisoformat(since) - datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
    no_mark = "NOT EXISTS (SELECT 1 FROM said_mark m WHERE m.mid={} AND m.issue_id={}.issue_id)"
    out = {r[0] for r in conn.execute(
        f"SELECT issue_id FROM issue_session_chat c WHERE created>=? AND {tracker.CHAT_MINE} AND state IN ({_marks(_LANDED)})"
        f" AND {no_mark.format('c.mid', 'c')}", (floor, *_LANDED))}
    out |= {r[0] for r in conn.execute(
        "SELECT issue_id FROM issue_log l WHERE at>=? AND src_mid<>'' AND substr(text, 1, ?)<>?"
        f" AND {no_mark.format('l.src_mid', 'l')}", (floor, len(issues.LAUNCH_REQ_HEAD), issues.LAUNCH_REQ_HEAD))}
    me = decisions.mine_login(conn)
    flips = {r[0] for r in conn.execute("SELECT flip_did FROM settled WHERE kind=? AND flip_did IS NOT NULL", (KIND,))}
    # 보기 글 그대로인 답(「2) 넓게」)은 SQL 이 먼저 거른다 — 답한 결정의 대부분이라, 본문까지 읽어 가르면 화면이 그만큼 늦는다
    picked = ("IFNULL(CASE WHEN d.answer_opt>0 AND json_valid(d.options) THEN"
              " d.answer = d.answer_opt || ') ' || json_extract(d.options, '$[' || (d.answer_opt - 1) || ']') END, 0)")
    for r in conn.execute(
            f"SELECT * FROM issue_decision d WHERE answered_at>=? AND answered_by='{decisions.TYPED_BY}' AND +state='answered'"
            f" AND ({picked}=0 OR id IN (SELECT flip_did FROM settled WHERE kind=? AND flip_did IS NOT NULL))"
            f" AND {no_mark.format(chr(39) + 'dec-' + chr(39) + ' || d.id', 'd')}", (floor, KIND)):
        if r["issue_id"] not in out and (r["id"] in flips or _answer_text(r, me)):
            out.add(r["issue_id"])
    # 동료가 맡은 이슈는 뺀다 — 거기 쓴 내 답은 그쪽 관제소가 「동료가 쓴 답」이라며 거절하고 여기에는 그 세션이 없어 처리가 영영 안 남는다
    return sorted(i for i in {teampromote.promoted_to(conn, i) or i for i in out} if tracker.is_mine(conn, i))


# ---- 갈래 ----------------------------------------------------------------------

def _since(conn, talk):
    """여기서부터 센다 — 기능이 켜진 때. 대화였던 이슈면 이슈로 바꾼 때가 더 늦을 수 있다(일반 대화의 글은 세지 않는다)."""
    since = tracker.setting_get(conn, SINCE)
    made = conn.execute(f"SELECT MAX(promoted_at) FROM plain_chat WHERE issue_id IN ({_marks(talk)})", talk).fetchone()[0]
    return since and max(since, made or "")


def _marks(vals):
    return ",".join("?" * len(vals))


def _chats(conn, talk, since):
    """세션에 닿은 글. 거르는 조건은 「내 요청」 필터(`widefind.load_asked`)의 보낸 글에 「닿음」과 「읽힌 뒤에도 안 거둠」을 더한 것이다."""
    rows = conn.execute(f"SELECT *, ({tracker.CHAT_MINE}) AS mine FROM issue_session_chat WHERE issue_id IN ({_marks(talk)})"
                        " AND created>=? ORDER BY id", (*talk, since)).fetchall()
    again = {r["resend_of"] for r in rows if r["resend_of"] is not None and r["state"] != "withdrawn"}    # 다시 보냈으면 새 글만
    for r in rows:
        if r["mine"] and r["state"] in _LANDED and r["fate"] not in _TAKEN_BACK and r["id"] not in again:
            text = _chat_text(conn, r)
            if text is not None and not _picked_only(conn, r):
                yield Ask(r["mid"], r["created"], "chat", text, None)


def _picked_only(conn, row):
    """마감 뒤 새 글로 간 질문 카드의 답(`sessionacts.card_text`)인데 보기만 골랐나 — 결정의 보기 답과 같이 목록에 안 넣는다. 카드 행이
    없으면(훅 없는 카드) 고른 것인지 쓴 것인지 몰라 거짓이다."""
    import permask
    import sentact
    import sessionacts
    if not sentact.is_card_answer(row["text"]):
        return False
    for r in conn.execute("SELECT tool_input, answers FROM perm_ask WHERE session_id=? AND tool_name=? AND answers<>'' ORDER BY id DESC",
                          (row["sid"], permask.ASK_TOOL)):
        try:
            qs, got = json.loads(r["tool_input"])["questions"], json.loads(r["answers"])
            if sessionacts.card_text(qs, got) == row["text"]:
                return all(_is_pick(got.get(q["question"], ""), sessionacts._labels(q), q.get("multiSelect") is True) for q in qs)
        except (ValueError, KeyError, TypeError, AttributeError):       # 잘린 카드 — 다음 행을 본다
            continue
    return False


def _is_pick(answer, labels, multi):
    """질문 하나의 답이 보기 이름뿐인가. 여러 개 고름은 이름을 「, 」로 이은 글이다(`sessionacts.card_answers`)."""
    if not multi:
        return answer in labels
    return not answer or any(answer == x or answer.startswith(x + ", ") and _is_pick(answer[len(x) + 2:], labels, True) for x in labels)


def _chat_text(conn, row):
    """글, 글이 없으면 붙인 것의 수, 붙인 파일이 지워졌으면 "", 처음부터 글도 붙인 것도 없으면 None."""
    text = (row["text"] or "").strip()
    if text or not row["fids"]:
        return text or None
    import sessionchat
    imgs = [f[1] for f in sessionchat.chat_files(conn, row["issue_id"], [dict(row)]).values()]
    return _count(sum(map(bool, imgs)), len(imgs) - sum(map(bool, imgs)))


def _count(n_img, n_file):
    bits = ([f"그림 {n_img}장"] if n_img else []) + ([f"파일 {n_file}개"] if n_file else [])
    return f"({', '.join(bits)})" if bits else ""


def _answers(conn, iid, since):
    """글로 적은 답과 뒤집기. 묶음은 결정 하나라 물음 몇에 글을 덧붙여도 한 줄이다."""
    import decisions
    import timeline
    me = decisions.mine_login(conn)
    # `+` 는 상태 색인을 못 쓰게 한다 — 답한 결정은 표의 대부분이라 그쪽으로 가면 다 읽는다
    rows = conn.execute("SELECT * FROM issue_decision WHERE issue_id=? AND +state='answered' AND answered_by=?"
                        " AND lower(trim(IFNULL(answered_login,''))) IN ('', lower(?)) ORDER BY seq",
                        (iid, decisions.TYPED_BY, me)).fetchall()
    of_issue = "(SELECT id FROM issue_decision WHERE issue_id=?)"
    flips = {r["flip_did"] for r in conn.execute(f"SELECT kind, mode, flip_did FROM settled WHERE kind=? AND flip_did IN {of_issue}",
                                                 (KIND, iid)) if not settle.replaced(r)}
    # 다시 뒤집어 물러난 결정(`settleflip._supersede`) — 글로 적은 것이어도 그 말은 새 뒤집기가 대신한다
    gone = {r[0] for r in conn.execute(f"SELECT did FROM settled WHERE q=0 AND flip_did IS NOT NULL AND did IN {of_issue}", (iid,))}
    for r in rows:
        at = timeline.norm(r["answered_at"])
        if r["id"] in gone or at < since:
            continue
        text = _answer_text(r, me)
        if r["id"] in flips:
            yield Ask(f"dec-{r['id']}", at, "flip", text or _whole(r), r["id"])
        elif text:
            yield Ask(f"dec-{r['id']}", at, "answer", text, r["id"])


def _answer_text(row, me):
    """결정의 답에서 사람이 적은 글, 붙인 것만 보냈으면 그 수, 보기만 골랐으면 ""."""
    import decisions
    text = decisions.typed_text(row, me)
    if not text and _whole(row) in decisions.ONLY_TEXTS:
        text = _count(*map(len, decisions.answer_attached(row["answer"])))
    return text


def _whole(row):
    """답 글 전부 — 붙인 것의 꼬리는 뗀다."""
    import decisions
    return decisions.split_answer_tail(row["answer"])[0].strip()


def _relays(conn, talk, since):
    """다른 대화의 글을 옮긴 기록. 이 이슈가 직접 받은 말의 번호를 단 줄은 옮긴 것이 아니고, 발사 기록 줄은 그 말이 이미 이슈 본문이다."""
    import issues
    import timeline
    for r in conn.execute(f"SELECT at, text, src_mid FROM issue_log WHERE issue_id IN ({_marks(talk)}) AND src_mid<>'' ORDER BY id",
                          talk).fetchall():
        at = timeline.norm(r["at"])
        if at < since or r["text"].startswith(issues.LAUNCH_REQ_HEAD):
            continue
        mid, home, text, did = _source(conn, r["src_mid"])
        if home not in talk and text is not None:
            yield Ask(mid, at, "relay", text, did)


def _source(conn, mid):
    """대화 번호 → (지금 번호, 그 말이 간 이슈, 원문, 결정 번호). 지워졌으면 이슈가 None 이고 원문이 "", 거뒀거나 빈 글이면 원문이 None 이다."""
    if mid.startswith("dec-"):
        import decisions
        row = decision(conn, int(mid[4:]))
        if row is None:
            return mid, None, "", None
        # 보기만 고른 답도 든다 — 옮긴 이슈에는 그 결정이 없어 고른 것이 기록에 안 남는다
        return f"dec-{row['id']}", row["issue_id"], _answer_text(row, decisions.mine_login(conn)) or _whole(row), row["id"]
    row = conn.execute("SELECT * FROM issue_session_chat WHERE mid=? ORDER BY id DESC LIMIT 1", (mid,)).fetchone()
    if row is None:
        return mid, None, "", None
    back = row["state"] == "withdrawn" or row["fate"] in _TAKEN_BACK
    return mid, row["issue_id"], None if back else _chat_text(conn, row), None


def decision(conn, did):
    """결정 번호 → 지금 행. 옮긴 기록의 `dec-<번호>` 는 그때 번호라, 팀으로 올라갔거나 서버가 번호를 새로 매겼으면 새 행을 찾는다."""
    import decisions
    row = decisions._moved(conn, did) or tracker.get_decision(conn, did)
    if row is None and tracker._has_table(conn, "migrate_map"):
        to = conn.execute("SELECT new_id FROM migrate_map WHERE kind='decision' AND old_id=?", (did,)).fetchone()
        row = tracker.get_decision(conn, to[0]) if to and to[0] is not None else None
    return row


# ---- 뒤집은 결과 ----------------------------------------------------------------

def result(conn, line) -> dict:
    """다르게 한 줄(`settled`, 종류 `said`)이 지금 어떻게 됐나 → `{"state", "text", "row"}`.

    `off` 는 그대로 있다(글이 빈다), `kept` 는 사람이 뒤집기 전에 세션이 말한 대로 했다, `sent` 는 뒤집은 것을 전했고 받은 세션이 아직 처리를
    안 남겼다, `started` 는 뒤집은 대로 했다(「세션이 한 대로 둔다」로 되돌린 것도 든다), `again` 은 또 다르게 했다. `row` 는 `again` 의 새 줄과,
    세션이 고쳐 남겨 물러난 줄을 이은 지금 줄의 결정 번호이고 그 밖은 None 이다."""
    import decisions
    if settle.replaced(line):
        return {"state": "off", "text": "", "row": settle.newest(conn, line)}
    new = decision(conn, line["flip_did"]) if line["flip_did"] else None
    if new is None:
        m = mark_of(conn, line)
        kept = m["kept"] if m else ""
        return {"state": "kept" if kept else "off", "text": f"그 뒤 말한 대로 함 — {kept}" if kept else "", "row": None}
    got = marks(conn, new["issue_id"], f"dec-{new['id']}")
    offs = [m for m in got if m["act"] in OFF]
    if left := [m for m in offs if not m["kept"]]:          # `그대로` 뒤에 다르게 했으면 두 줄이 다 있다 — 다르게 한 것이 먼저다
        return {"state": "again", "text": "또 다르게 함", "row": left[-1]["did"]}
    typed = decisions.typed_text(new, decisions.mine_login(conn))
    done = offs[-1]["kept"] if offs else next((m["line"] for m in got if m["act"] == "그대로"), "")
    if _takes_back(conn, new):
        if got:
            return {"state": "started", "text": "세션이 한 대로 둠", "row": None}
    elif done:
        return {"state": "started", "text": f"{'적은' if typed else '말한'} 대로 시작함 — {done}", "row": None}
    import settled_page
    return {"state": "sent", "text": settled_page.sent(line["flip_state"], new["issue_id"])[2], "row": None}


def _takes_back(conn, new):
    """뒤집은 결정이 「세션이 한 대로 둔다」로 되돌린 것인가 — 보기 1 을 고르고 글은 안 적었다. 보기 글을 그대로 적은 답은 번호가 없다."""
    import decisions
    return new["answer_opt"] == 1 and not decisions.typed_text(new, decisions.mine_login(conn))


def origin(conn, flip_did) -> str:
    """뒤집은 결정 → 처음 시킨 말의 대화 번호. 「시킨 말과 다르게」를 뒤집은 것이 아니거나 다시 뒤집어 물러났으면 ""."""
    return first_word(conn, _flipped_line(conn, flip_did))


def first_word(conn, line) -> str:
    """다르게 한 줄이 받은 말의 대화 번호 — 그 말이 뒤집기면 그것이 뒤집은 줄로, 맨 처음 시킨 말까지 거슬러 간다. 모르면 ""."""
    mid, seen = "", set()
    while line is not None and line["did"] not in seen and (m := mark_of(conn, line)) is not None:
        seen.add(line["did"])
        mid = m["mid"]
        line = _line_behind(conn, int(mid[4:])) if mid.startswith("dec-") else None
    return mid


def _flipped_line(conn, flip_did):
    """그 결정이 뒤집은 「시킨 말과 다르게」 줄, 없으면 None — 세션이 고쳐 남긴 결정은 뒤집은 것이 아니다."""
    r = conn.execute("SELECT * FROM settled WHERE flip_did=? AND kind=?", (flip_did, KIND)).fetchone()
    return None if r is None or settle.replaced(r) else r


def _line_behind(conn, flip_did):
    """`_flipped_line` 인데 그 뒤집기가 물러났어도 찾는다 — 사람이 원래 줄을 다시 뒤집었거나 다시 열었으면 물러난 줄의 `flip_did` 가 새로 뒤집은
    결정이나 원래 줄의 결정이다(`settleflip._supersede`)."""
    seen = set()
    while flip_did and flip_did not in seen:
        seen.add(flip_did)
        if (line := _flipped_line(conn, flip_did)) is not None:
            return line
        r = conn.execute("SELECT * FROM settled WHERE did=? AND q=0", (flip_did,)).fetchone()
        if r is None or r["kind"] == KIND and not settle.replaced(r):
            return r
        flip_did = r["flip_did"]
    return None


def mark_of(conn, line):
    """그 줄의 처리 줄, 없으면 None."""
    return conn.execute("SELECT * FROM said_mark WHERE issue_id=? AND did=?", (line["issue_id"], line["did"])).fetchone()


def note_taker(conn, line, new, home, keep):
    """넘긴 것을 뒤집었다고 맡은 이슈의 기록에 한 줄 남긴다. 이슈는 닫지도 멈추지도 않는다. 사람이 적은 글은 베끼지 않고 결정 번호로 가리킨다.
    `keep` 은 「세션이 한 대로 둔다」로 되돌린 것이다. 던지지 않는다 — 못 적어도 뒤집은 것은 간다."""
    import repo_state
    import settleflip
    m = mark_of(conn, line)
    if m is None or m["act"] != "넘김" or not m["to_issue"] or m["to_issue"] == home:
        return
    done = (f"그대로 두기로 했다(결정 {_addr(conn, new)})" if keep else
            f"뒤집었다 — 뒤집은 결정은 {_addr(conn, new)} 이고 {repo_state.josa(f'#{home}', '이', '가')} 받는다. 두 이슈를 어떻게 합칠지도 거기서 정한다")
    try:
        tracker.add_log(conn, m["to_issue"], f"{settleflip.TITLE_HEAD} #{line['issue_id']} 에서 사람이 「{m['what']}」 넘긴 것을 {done}")
    except Exception as e:  # noqa: BLE001
        if conn.in_transaction:
            conn.rollback()
        print(f"[said] #{m['to_issue']} 에 뒤집은 것을 못 적었다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def answer_note(conn, iid, rows) -> str:
    """방금 답한 결정들(`rows`) 가운데 사람 말인 것에 처리를 남기라는 글 — 앞에 한 칸 띄운 한 줄, 없으면 "". 명령의 경로는 자리표시자다."""
    import decisions
    words = {a.did for a in asks(conn, iid) if a.src in ("answer", "flip")}
    rows = [r for r in rows if r["id"] in words]
    if not rows:
        return ""
    out = f" {MISMATCH}" if _mixed(rows) else ""
    cmds = []
    for r in rows:
        mid = origin(conn, r["id"])
        cmds.append(f'`{{wd_bin}}/issue-said {iid} dec-{r["id"]} <처리> "<한 줄>"`' + (f"(처음 시킨 말 {mid})" if mid else ""))
    return (f"{out} 이 턴에 처리를 남긴다: {', '.join(cmds)}. 처리는 {', '.join(ACTS)} 중에서 고르고 쓰는 법은 "
            "`{wd_bin}/issue-said --help` 다.")


def _mixed(rows):
    """보기를 고르면서 글도 적은 답이 하나라도 있나 — `MISMATCH` 를 붙일 때."""
    import decisions
    picks = [decisions.prev_pick(r) for r in rows]
    return any(p["sel"] and p["text"] for p in picks)


def prompt_block(conn, iid) -> str:
    """새로 뜨는 회차의 발사문에 싣는 「처리를 남길 사람 말」 절, 처리 없는 말이 없거나 꺼져 있으면 ""(설계 7의 1). 새 회차는 사람 글의
    안내 줄과 결정 답 글을 못 받는다. 말의 앞 40자는 사람 글이라 `protect`, 명령의 경로는 자리표시자다."""
    got = bare(conn, iid)
    if not got:
        return ""
    dids = [a.did for a in got if a.src in ("answer", "flip")]
    rows = conn.execute(f"SELECT * FROM issue_decision WHERE id IN ({_marks(dids)})", dids).fetchall() if dids else []
    lines = ["## 처리를 남길 사람 말", *(f"- {a.mid} {prompt_pieces.protect(head(a))}" for a in got)]
    if _mixed(rows):
        lines.append(MISMATCH)
    lines.append(f'처리를 남긴다: `{{wd_bin}}/issue-said {int(iid)} <대화 번호> <처리> "<한 줄>"` — 처리는 {", ".join(ACTS)} 중에서 고르고 '
                 "쓰는 법은 `{wd_bin}/issue-said --help` 다.")
    return "\n" + "\n".join(lines) + "\n"


# ---- 남기기 --------------------------------------------------------------------

def width(s):
    """알림 제목의 폭 — 한글과 전각은 1, 그 밖은 0.5."""
    return sum(1 if unicodedata.east_asian_width(c) in "WF" else .5 for c in s)


def _tail(s):
    """끝소리에 받침이 있나 — 한글과 숫자만 안다. 모르면 None."""
    c = s[-1:]
    if "가" <= c <= "힣":
        return (ord(c) - 0xAC00) % 28 > 0
    return c in "013678" if c and c in "0123456789" else None


def moved_now(iid):
    """`넘김` 의 「어떻게」 — 「#2684 가 한다」."""
    return f"#{iid} {'이' if _tail(str(iid)) else '가'} 한다"


def title(what, now):
    """알림 제목 — 「<무엇을>은 <어떻게>」. 끝소리를 모르면 줄표로 잇는다."""
    t = _tail(what) if not what[-1:].isdigit() else None
    return f"{what} — {now}" if t is None else f"{what}{'은' if t else '는'} {now}"


def href(did, day):
    """그 결정의 줄이 펴진 「세션이 정한 것」 화면의 경로. `day` 는 그 줄이 서는 장의 날(`settled_page.day_of`)이다."""
    return f"/decisions?f=revert&day={day}&row={did}"


def mark(conn, iid, mid, act, *, line="", what="", now="", why="", to=None, for_="", not_moved=False, sid="", at=None) -> dict:
    """사람 말 하나의 처리를 남긴다 → `{"text": 세션에게 줄 한 줄, "did": 새 결정이나 None, "notified": 알림이 갔나}`. 못 남기면 `Refused`.

    `line` 은 `그대로` 의 어떻게 했나, `what`·`now`·`why`·`to` 는 다르게 한 것의 무엇을·지금 어떻게·까닭·맡은 이슈, `for_` 는 `그대로` 로 고칠 줄의
    결정 주소(`<이슈>.<순번>`), `not_moved` 는 한 줄의 다른 이슈 번호가 넘긴 것이 아니라는 표시다. 다르게 한 것이면 결정, `settled` 줄, 처리 줄이
    함께 서고 하나라도 지면 아무것도 안 남기고 던진다. 알림은 그 뒤라 져도 처리는 남는다. 커밋한다."""
    import settleflip
    iid = int(iid)
    line, what, now, why = (" ".join(s.split()) for s in (line, what, now, why))
    if act not in ACTS:
        raise Refused(400, f"모르는 처리다: {act[:20]!r} — {', '.join(ACTS)} 중 하나다")
    if off := _off_why(conn, iid):
        raise Refused(*off)
    if for_ and act != "그대로":
        raise Refused(400, "--for 는 `그대로` 에만 쓴다")
    ask = _own_ask(conn, iid, mid.strip())
    mid = ask.mid
    if act == "요청아님" and ask.src == "flip" and not _takes_back(conn, tracker.get_decision(conn, ask.did)):
        raise Refused(409, f"사람이 뒤집은 것은 시킨 말이다 — 뒤집은 대로 했으면 `그대로`, 다르게 했으면 {', '.join(OFF)} 가운데 하나로 남긴다")
    if act in OFF and (bit := copied(ask.text, what, now, why)):
        raise Refused(400, f"사람이 쓴 글을 그대로 옮기지 않는다: 「{bit}」 — 이 글은 팀 서버와 알림에도 나간다. 베끼지 말고 그 자리를 제 말로 새로 적는다")
    when = at or tracker._now()
    with settleflip.lock(iid):          # 사람이 같은 줄을 뒤집는 것과, 다시 보낸 같은 요청과 겹치지 않게
        if act not in OFF:
            return {"text": _plain(conn, iid, mid, act, line, for_, not_moved, sid, when), "did": None, "notified": False}
        if act == "넘김":
            to = _taker(conn, iid, to)
            now = moved_now(to)
        else:
            to = None
        did, head = _off(conn, iid, mid, act, what, now, why, to, sid, when)
    if did is None:
        return {"text": f"고쳤다: {head} — 처리와 맡은 이슈가 그대로라 다시 알리지 않는다", "did": None, "notified": False}
    sent, tell = _tell(conn, iid, did, head, why, at)
    return {"text": f"남겼다 {_addr(conn, did)}: {head} — {tell}. 이어 가라. 틀리면 사람이 뒤집는다", "did": did, "notified": sent}


def copied(text, *fields) -> str:
    """`fields` 가 사람 글 `text` 와 `COPY_MIN` 자 이상 이어 같은 첫 토막, 없으면 "". 빈칸과 줄바꿈의 차이는 같은 글로 본다. 사람이 적은 파일
    경로나 주소(`_NAME`)는 이름이라 옮겨도 된다."""
    text = _NAME.sub("\0", " ".join(text.split()))
    return next((f[i:i + COPY_MIN] for f in (" ".join(x.split()) for x in fields) for i in range(len(f) - COPY_MIN + 1)
                 if f[i:i + COPY_MIN] in text), "")


def close_gate(conn, iid, bin_):
    """처리가 없는 말이 있으면 `issue-close` 의 거절문, 없으면 "" (설계 7.3). 못 재면 막지 않는다 — 이 문 때문에 닫지 못하는 세션은 풀 길이 없다."""
    try:
        got = bare(conn, iid)
    except Exception as e:  # noqa: BLE001
        print(f"[said] #{iid} 를 닫는 문을 못 쟀다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return ""
    if not got:
        return ""
    lines = [f"  - {a.mid} {head(a)}" for a in got[:_LIST_MAX]]
    if len(got) > _LIST_MAX:
        lines.append(f"  - (외 {len(got) - _LIST_MAX}건)")
    return (f"어떻게 했는지 안 남긴 사람 말 {len(got)}건이 있다 — #{iid} 를 닫지 않았다.\n" + "\n".join(lines) + "\n말마다 처리를 남기고 다시 닫아라:\n"
            f'  {bin_}/issue-said {iid} <대화 번호> 그대로 "<어떻게 했나>"\n'
            f"  {bin_}/issue-said {iid} <대화 번호> 요청아님\n"
            f'  {bin_}/issue-said {iid} <대화 번호> 넘김 "<무엇을>" --to <이슈> --why "<까닭>"\n'
            f'  {bin_}/issue-said {iid} <대화 번호> <일부|미룸|안함> "<무엇을>" --now "<지금 어떻게 하나>" --why "<까닭>"')


def entrusted(conn, to):
    """`--src-mid` 를 단 등록, 띄우기, 기록이 이슈 `to` 에 닿은 뒤 부른다 — 조수의 말이면 「#N 에 맡김」을 남긴다. 던지지 않는다: 맡긴 것은 이미
    사실이라 처리를 못 남겨도 그 명령은 성공이다."""
    if not (mid := tracker.src_mid_now()):
        return
    try:
        mark_auto(conn, mid, f"#{to} 에 맡김", to)
    except Exception as e:  # noqa: BLE001
        print(f"[said] {mid} 을 #{to} 에 맡긴 것을 못 남겼다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def mark_auto(conn, src_mid, line, to=None):
    """조수가 말을 맡겼을 때 그 말에 저절로 남기는 `그대로` — 조수(임시 조수도)가 받은 말이고 처리가 아직 없을 때만이다. `to` 가 그 조수 이슈
    자신이면 맡긴 것이 아니다. 커밋한다."""
    import secretary_ledger
    if not (mid := tracker._mid_ok(src_mid)):
        return
    mid, home, _text, _did = _source(conn, mid)
    if home is not None and to not in tracker.talk_ids(conn, home) and secretary_ledger.is_any(tracker.get(conn, home)) and any(a.mid == mid for a in bare(conn, home)):
        with conn:
            _put(conn, home, mid, "그대로", line=" ".join(line.split()), at=tracker._now())


def _own_ask(conn, iid, mid):
    """대화 번호나 결정 주소(`<이슈>.<순번>`) → 이 이슈가 받은 말. 없으면 있는 번호를 알려 준다."""
    row, want = None, mid
    if mid.startswith("dec-") and mid[4:].isdecimal() and len(mid) < 20:
        row = decision(conn, int(mid[4:]))
    elif "." in mid:
        row = _by_addr(conn, mid)
    if row is not None:
        want = f"dec-{row['id']}"
    got = asks(conn, iid)
    if ask := next((a for a in got if a.mid == want), None):
        return ask
    if row is not None and row["issue_id"] == iid and _theirs(conn, row):
        raise Refused(409, f"동료가 쓴 답이다({mid}) — 이 관제소에서 보낸 말에만 처리를 남긴다")
    if row is not None and row["issue_id"] == iid and _needs_none(conn, row):
        raise Refused(409, f"처리를 안 남겨도 되는 답이다({mid}) — 보기만 골랐거나 사람이 쓴 답이 아니라 결정 기록으로 충분하다. 그대로 이어 가라")
    if not got:
        raise Refused(404, f"#{iid} 에는 처리를 남길 사람 말이 없다")
    have = {m["mid"] for m in marks(conn, iid)}
    show = sorted(got, key=lambda a: a.mid in have)[:_LIST_MAX]      # 처리가 없는 것부터
    raise Refused(404, f"이 이슈가 받은 말의 번호가 아니다: {mid[:20]} — 있는 번호: "
                  + ", ".join(f"{a.mid} 「{head(a)}」" for a in show) + (f" 외 {len(got) - len(show)}" if len(got) > len(show) else ""))


def _theirs(conn, row):
    """사람이 화면에서 쓴 답인데 이 관제소의 사람이 아닌가."""
    import decisions
    login = (row["answered_login"] or "").strip().casefold()
    return row["answered_by"] == decisions.TYPED_BY and login not in ("", decisions.mine_login(conn).strip().casefold())


def _needs_none(conn, row):
    """답했지만 사람이 적은 글이 없는 결정인가 — 「받은 말의 번호가 아니다」로 거절하면 세션이 맞는 번호를 찾아 헤맨다."""
    import decisions
    return row["state"] == "answered" and (row["answered_by"] != decisions.TYPED_BY or not _answer_text(row, decisions.mine_login(conn)))


def _by_addr(conn, addr):
    """결정 주소 `<이슈>.<순번>` → 지금 결정 행, 없으면 None."""
    issue, _dot, seq = addr.partition(".")
    if not (issue.isdecimal() and seq.isdecimal() and len(addr) < 20):
        return None
    r = conn.execute("SELECT id FROM issue_decision WHERE issue_id=? AND seq=?", (int(issue), int(seq))).fetchone()
    return decision(conn, r["id"]) if r else None


def _addr(conn, did):
    row = tracker.get_decision(conn, did)
    return f"{row['issue_id']}.{row['seq']}" if row is not None else f"dec-{did}"


def _taker(conn, iid, to):
    """맡은 이슈의 지금 번호."""
    import teampromote
    num = str(to or "").strip().lstrip("#")
    if not (num.isdecimal() and len(num) < 12):
        raise Refused(400, "맡은 이슈 번호가 없다 — --to <이슈> 를 준다")
    to = teampromote.promoted_to(conn, int(num)) or int(num)
    if to in tracker.talk_ids(conn, iid):
        raise Refused(400, "맡은 이슈가 자기 자신이다 — 여기서 하면 `그대로` 다")
    row = tracker.get(conn, to)
    if row is None or tracker.is_chat(row):
        raise Refused(400, f"맡은 이슈가 없는 번호다: #{num}")
    return to


def _put(conn, iid, mid, act, *, what="", line="", why="", to=None, did=None, sid="", at):
    """처리 줄 하나를 쓴다 — 같은 말의 같은 「무엇을」은 덮는다. 커밋은 부른 쪽 몫이다."""
    conn.execute("INSERT INTO said_mark(mid, issue_id, act, what, line, why, to_issue, did, sid, at) VALUES(?,?,?,?,?,?,?,?,?,?)"
                 " ON CONFLICT(mid, issue_id, what) DO UPDATE SET act=excluded.act, line=excluded.line, why=excluded.why,"
                 " to_issue=excluded.to_issue, did=excluded.did, kept='', sid=excluded.sid, at=excluded.at",
                 (mid, iid, act, what, line, why, to, did, sid, at))


def _refuse_flipped(conn, did):
    """사람이 이미 뒤집은 줄이면 거절한다 — 처리는 새 사람 말인 뒤집은 결정에 남긴다."""
    r = conn.execute("SELECT flip_did FROM settled WHERE did=? AND q=0", (did,)).fetchone()
    if r and r["flip_did"]:
        raise Refused(409, f"사람이 이미 뒤집은 줄이다 — 처리는 뒤집은 결정 dec-{r['flip_did']} 에 남긴다")


def _plain(conn, iid, mid, act, line, for_, not_moved, sid, at):
    """`그대로`·`요청아님` 을 남긴다 → 세션에게 줄 글. 다르게 한 줄이 있는 말의 `그대로` 는 그 줄이 「그 뒤 말한 대로 함」이 된다."""
    offs = [m for m in marks(conn, iid, mid) if m["act"] in OFF]
    if act == "그대로":
        if not line:
            raise Refused(400, "어떻게 했는지 한 줄이 비었다")
        if not not_moved and (n := _elsewhere(conn, iid, mid, line)):
            raise Refused(409, f"다른 이슈(#{n})가 하는 일이면 `넘김 \"<무엇을>\" --to {n} --why \"<까닭>\"` 으로 남긴다. "
                               "여기서 했고 번호가 곁말이거나 사람이 새 이슈를 만들라고 했으면 --not-moved 를 붙인다")
    elif offs:
        raise Refused(409, "다르게 했다고 남긴 말이다 — 그 뒤 말한 대로 했으면 `그대로` 로 남긴다")
    if not offs:
        if for_:
            raise Refused(409, "그 말에는 다르게 한 줄이 없다 — --for 를 빼라")
        with conn:
            _put(conn, iid, mid, act, line=line, sid=sid, at=at)
        return f"남겼다: {act}"
    if for_:
        row = _by_addr(conn, for_.strip())
        picked = [m for m in offs if row is not None and m["did"] == row["id"]]
        if not picked:
            raise Refused(409, f"그 말의 줄이 아니다: {for_[:20]} — " + _rows_text(conn, offs))
        offs = picked
    elif len(offs) > 1:
        raise Refused(409, "다르게 한 줄이 둘 이상이다. 어느 줄인지 --for 로 가리킨다 — " + _rows_text(conn, offs))
    (m,) = offs
    _refuse_flipped(conn, m["did"])
    with conn:
        conn.execute("UPDATE said_mark SET kept=? WHERE id=?", (line, m["id"]))
    return f"남겼다: 「{m['what']}」 — 그 뒤 말한 대로 함"


def _rows_text(conn, offs):
    return ", ".join(f"{_addr(conn, m['did'])} 「{m['what']}」" for m in offs)


def _elsewhere(conn, iid, mid, line):
    """`그대로` 가 사실은 넘긴 것으로 보이는 다른 이슈 번호, 없으면 None — 한 줄이 짚은 열린 이슈나 그 말로 만든 이슈다. 뜻은 읽지 않는다.
    조수는 맡기는 것이 일이라 보지 않는다."""
    import secretary_ledger
    import ui
    if secretary_ledger.is_any(tracker.get(conn, iid)):
        return None
    mine = tracker.talk_ids(conn, iid)
    for n in sorted(ui.issue_refs(line)):
        row = tracker.get(conn, n) if n not in mine else None
        if row is not None and row["state"] != "done":
            return n
    r = conn.execute(f"SELECT id FROM issue_task WHERE src_mid=? AND id NOT IN ({_marks(mine)}) ORDER BY id LIMIT 1",
                     (mid, *mine)).fetchone()
    return r["id"] if r else None


def _off(conn, iid, mid, act, what, now, why, to, sid, at):
    """다르게 한 것 하나를 남긴다 → `(새 결정 번호, 제목)`. 까닭이나 「어떻게」만 바뀌었으면 그 글만 고치고 번호가 None 이다."""
    import decisions
    for val, name in ((what, "무엇을 다르게 했는지가"), (now, "지금 어떻게 하는지(--now)가"), (why, "까닭(--why)이")):
        if not val:
            raise Refused(400, f"{name} 비었다")
    head = title(what, now)
    if width(head) > TITLE_MAX:
        raise Refused(422, f"알림 제목이 길다: 「{head}」 의 폭이 {width(head):g} 이고 상한은 {TITLE_MAX} 이다"
                           "(한글 1, 영문과 숫자와 빈칸 0.5) — 「무엇을」이나 「어떻게」를 줄인다")
    old = conn.execute("SELECT * FROM said_mark WHERE mid=? AND issue_id=? AND what=?", (mid, iid, what)).fetchone()
    if old is not None:
        _refuse_flipped(conn, old["did"])
        if (old["act"], old["to_issue"], old["kept"]) == (act, to, "") and tracker.get_decision(conn, old["did"] or 0) is not None:
            with conn:
                conn.execute("UPDATE said_mark SET line=?, why=? WHERE id=?", (now, why, old["id"]))
            return None, head
    did, _seq = decisions.record_self_decision(conn, iid, title=f"{TITLE_HEAD}: {what}", chose=now, over=(AS_SAID,), why=why)
    try:
        with conn:
            settle.put(conn, did, iid, KIND, 1, "settled", now=at)
            if old is not None:         # 앞 결정은 물러난다 — 새 결정이 그 줄을 잇는다
                conn.execute("UPDATE settled SET mode='asked', flip_did=? WHERE did=? AND q=0", (did, old["did"]))
            _put(conn, iid, mid, act, what=what, line=now, why=why, to=to, did=did, sid=sid, at=at)
    except BaseException:
        decisions._undo_decision(conn, did)     # 화면에도 표에도 안 이어진 결정은 남기지 않는다
        raise
    return did, head


def _tell(conn, iid, did, head, why, at):
    """사람에게 알린다 → `(갔나, 세션에게 줄 말)`. 던지지 않는다 — 처리는 이미 남았다. 이 이슈에서 오늘 `RING_MAX` 번 울렸으면 알림함에만
    남긴다(처리는 거절하지 않는다)."""
    import config
    import disposition
    import notify
    import settled_page
    try:
        day = settled_page.day_of(conn, tracker.get_decision(conn, did)["answered_at"])
        today = disposition._day(at or notify._now())     # 알림 행의 `at` 과 같은 시계다
        rang = conn.execute("SELECT COUNT(*) FROM notification WHERE at>=? AND substr(at,1,10)=? AND kind=? AND sent=1 AND issue_id=?",
                            (today, today, NOTIFY_KIND, iid)).fetchone()[0]
        sent, gate = notify.emit_detail(NOTIFY_KIND, head, body=f"{TITLE_HEAD} · #{iid}\n{why}", about=head, gist=why, prio=4,
                                        issue_id=iid, url=config.OPS_SVC_BASE.rstrip("/") + href(did, day),
                                        dedup=f"said:{did}", burst=False, now=at, conn=conn,
                                        suppress="many" if rang >= RING_MAX else "")
    except Exception as e:  # noqa: BLE001
        if conn.in_transaction:
            conn.rollback()
        print(f"[said] 알림 실패 {did}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        sent, gate = False, ""
    if sent:
        return True, "사람에게 알렸다"
    return False, "사람의 알림함에 남겼다" if gate else "알림은 못 보냈고 「세션이 정한 것」 화면에는 선다"


# ---- 화면이 읽는 것 --------------------------------------------------------------

FLIP_WORD = "뒤집기"                  # 안 뒤집은 줄 끝의 말 — 대화 면이 밑줄을 긋는다


def _line_href(conn, did, at=None):
    """다르게 한 줄의 「세션이 정한 것」 경로 — `at` 이 없으면 그 줄의 `settled.at` 을 읽는다."""
    import settled_page
    if at is None:
        r = conn.execute("SELECT at FROM settled WHERE did=? AND q=0", (did,)).fetchone()
        at = r["at"] if r else tracker._now()
    return href(did, settled_page.day_of(conn, at))


def _state_word(res):
    """`result` → 말풍선·리포트에 붙는 상태 말, 아직 안 뒤집었으면 "". 한 줄(「 — …」)은 판에서 본다 — 뒤집은 결정의 글 그대로라 길다."""
    state, text = res["state"], res["text"]
    if state == "sent":
        return f"뒤집음 — {text}"
    if state == "started":
        return text.partition(" — ")[0]
    return text


def lines(conn, mids) -> dict:
    """대화 번호들 → `{mid: [{"text", "href"}]}` — 말풍선 아래에 설 「다르게 한 것」 줄(설계 8.3). 옮긴 말은 받은 이슈가 처리를 남기니
    이슈로 좁히지 않고 번호로 한 번에 읽는다. 그 뒤 말한 대로 한 것(`kept`)과 세션이 고쳐 남겨 물러난 줄은 없다. 한 말에 둘 이상이면
    「<무엇을>: 」 가 앞에 붙는다."""
    mids = list(dict.fromkeys(m for m in mids if m))
    if not mids:
        return {}
    rows = conn.execute("SELECT s.*, m.mid AS mid, m.what AS what, m.line AS now, m.kept AS kept FROM said_mark m"
                        " JOIN settled s ON s.did=m.did AND s.q=0 AND s.kind=?"
                        f" WHERE m.mid IN ({_marks(mids)}) AND m.act IN ({_marks(OFF)}) ORDER BY m.id",
                        (KIND, *mids, *OFF)).fetchall()
    found = {}
    for r in rows:
        if settle.replaced(r):
            continue
        res = result(conn, r)
        if res["state"] == "kept":
            continue
        if res["state"] == "off":
            found.setdefault(r["mid"], []).append((r["what"], f"{r['now']} · {FLIP_WORD}", _line_href(conn, r["did"], r["at"])))
        else:
            link = _line_href(conn, res["row"]) if res["state"] == "again" else _line_href(conn, r["did"], r["at"])
            found.setdefault(r["mid"], []).append((r["what"], _state_word(res), link))
    return {mid: [{"text": f"{what}: {text}" if len(got) > 1 else text, "href": link} for what, text, link in got]
            for mid, got in found.items()}


def listed(conn, iid) -> list:
    """이 이슈가 다르게 한 것 — 리포트의 절이 읽는다(`GET /api/issues/<id>/said`, 설계 8.4). `{"title", "why", "state", "href"}` 이고
    `state` 는 아직 안 뒤집었으면 "" 이다."""
    ids = tracker.talk_ids(conn, iid)
    rows = conn.execute("SELECT s.*, m.what AS what, m.line AS now, m.why AS why FROM said_mark m"
                        " JOIN settled s ON s.did=m.did AND s.q=0 AND s.kind=?"
                        f" WHERE m.issue_id IN ({_marks(ids)}) AND m.act IN ({_marks(OFF)}) ORDER BY m.id",
                        (KIND, *ids, *OFF)).fetchall()
    return [{"title": title(r["what"], r["now"]), "why": r["why"], "state": _state_word(result(conn, r)),
             "href": _line_href(conn, r["did"], r["at"])} for r in rows if not settle.replaced(r)]


def stamp(conn):
    """말풍선 아래 줄이 바뀌었나를 재는 값(대화 면 도장) — 옮긴 말의 처리는 다른 이슈에 있어 이슈로 좁히지 않는다. 짧은 해시다."""
    seen = (tuple(conn.execute("SELECT COUNT(*), MAX(id), MAX(at), TOTAL(LENGTH(line || kept)) FROM said_mark").fetchone()),
            conn.execute("SELECT GROUP_CONCAT(line || kept, '|') FROM said_mark WHERE did IS NOT NULL").fetchone()[0],
            conn.execute("SELECT GROUP_CONCAT(did || ':' || COALESCE(flip_did, '') || ':' || flip_state) FROM settled WHERE kind=?",
                         (KIND,)).fetchone()[0])
    return hashlib.sha1(repr(seen).encode()).hexdigest()[:16]


# ---- 번호 바꿈 ------------------------------------------------------------------

def move(conn, old, new, did_map):
    """팀으로 올라간 이슈의 처리를 새 번호로 옮긴다(`did_map` 은 옛 결정 번호 → 새 번호). 다른 이슈의 처리가 이 이슈나 그 결정을 가리키는 칸도
    고친다. 여러 번 불러도 같다. 커밋한다."""
    with conn:
        conn.execute("UPDATE OR REPLACE said_mark SET issue_id=? WHERE issue_id=?", (new, old))
        conn.execute("UPDATE said_mark SET to_issue=? WHERE to_issue=?", (new, old))
        for o, n in did_map.items():
            renumber(conn, o, n)


def renumber(conn, old, new):
    """결정 번호 하나를 바꾼다 — 결정 칸과, 그 답을 가리키는 대화 번호 `dec-<번호>`. 커밋은 부른 쪽 몫이다."""
    conn.execute("UPDATE said_mark SET did=? WHERE did=?", (new, old))
    conn.execute("UPDATE OR REPLACE said_mark SET mid=? WHERE mid=?", (f"dec-{new}", f"dec-{old}"))
