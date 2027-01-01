"""알림 싱크들이 함께 쓰는 규칙(이슈 #20594) — 웹 푸시 플러그인(`plugins/webpush`)과 폰 앱 싱크(`apppush`)가 같은 판정을 쓰도록 핵심으로 옮겼다.

- 결정 장·답 카드를 언제 거두나(`dec_open`·`talk_over`), 같은 대상의 앞 장은 무엇인가(`target`·`same_target`),
  울림 간격(`RING_GAP_MIN`), 앱에서 치운 알림(`app_dismissed`).
- 플러그인을 import 하지 않고 웹 푸시의 상태 파일·표도 읽지 않는다 — 읽는 표는 핵심 원장(`notification`·`issue_decision`·
  `issue_session_chat`·`issue_seen`·`app_seen`)뿐이다. `retract`·`notify` 는 싱크가 그쪽에서 불리는 길이 있어 함수 안에서 읽는다(순환 막이).
"""
import datetime
import re
import sys

import notifshape
import tracker

RING_GAP_MIN = 15               # 결정 장이 울리는 최소 간격(분) — 그 안에 온 장은 조용히 갈아 끼운다(이슈 #20415)
SAME_TARGET_MAX = 20            # 같은 대상의 앞 장을 한 번에 이만큼까지 돌려준다
TALK_TAG = re.compile(r"wd\.(?:talk|chat)\.(\d{1,18})")     # 이슈의 답 카드 `wd.talk.<이슈>` 와 대화(이슈 #20544)의 `wd.chat.<번호>`
SEQ_RE = re.compile(r"n(\d{1,18})")                          # 원장 행 표지
DEC_RE = re.compile(r"wd\.dec\.(\d{1,18})")                  # 결정 장 표지

_LOGIN_HEADS = ("claude-deadline:", "claude-relogin:")
_PERM_DEDUP = re.compile(r"perm_ask(?:_again|_expired)?:(\d+)\Z")
_ASCII_NAME = re.compile(r"[a-z0-9_.-]+\Z")
WATCH_PREFIX = "감시 실패: "


def now_dt(now=None):
    """`now`(datetime·시각 글·None) → 시간대 없는 로컬 datetime(초 단위)."""
    if isinstance(now, str):
        now = datetime.datetime.fromisoformat(now)
    now = now or datetime.datetime.now()
    if now.tzinfo is not None:
        now = now.astimezone().replace(tzinfo=None)
    return now.replace(microsecond=0)


def row_kinds():
    """바꿔 끼는 할 일 종류 — 결정과 챙길 차례는 원장 행이 아니라 이슈에서 센다."""
    import notify
    return tuple(k for k in notify.TODO_KINDS if k not in ("decision", "recheck"))


def strip_glyphs(title, kind):
    """판단 8 — 제목 맨 앞의 기호(`S*`)·서식(`Cf`)·결합(`Mn`)·공백(`Zs`) 글자를 뗀다. 앞 글자 떼기는 코어 `notifshape.strip_lead` 가 맡는다(손질된 알림이 같은 규칙을 쓴다). 그 뒤 감시 실패이고 남은 제목이 점검
    이름 꼴(`^[a-z0-9_.-]+$`)이면 「감시 실패: 」를 붙인다. 고정 글자 목록은 두지 않는다."""
    s = notifshape.strip_lead(title)
    if kind == "watch_fail" and _ASCII_NAME.match(s):
        s = WATCH_PREFIX + s
    return s


def target(row):
    """원장 할 일 행 → (갈래, 열쇠, 이슈) — 판단 13. 같은 대상의 앞 장을 찾는 싱크도 쓴다(결정 행은 이 열쇠로 세지 않는다)."""
    kind, rid, iid = row["kind"], row["id"], row["issue_id"]
    dedup, title = row["dedup"] or "", row["title"] or ""
    if kind == "perm_ask":
        m = _PERM_DEDUP.match(dedup)
        return kind, f"perm_ask:{m.group(1)}" if m else f"perm_ask:n{rid}", iid
    if kind == "merge_fail":
        import retract
        m = retract._MERGE_TITLE.match(title)
        if m:
            return kind, f"merge_fail:#{m.group(2)}:{m.group(3)}", iid if iid is not None else int(m.group(2))
        return kind, f"merge_fail:n{rid}", iid
    if kind == "watch_fail":
        head, sep, rest = dedup.partition(":")
        acct = rest.split(":", 1)[0] if sep and head + ":" in _LOGIN_HEADS else ""
        if acct:
            return "login", f"login:{acct}", None
        if head == "pc_busy":                       # 한 PC 의 과부하 장은 하나다 — 「n시간째」와 메모리 글은 제목이 달라도 바꿔 낀다(이슈 #20886)
            return kind, f"watch_fail:pc_busy:{rest.split(':', 1)[0]}", None
        return kind, f"watch_fail:{strip_glyphs(title, kind)}", None
    if iid is not None:
        return kind, f"{kind}:#{iid}", iid
    return kind, f"{kind}:{dedup}" if dedup else f"{kind}:n{rid}", None


def dec_open(conn, issue_id):
    """그 이슈에 열린 결정(밀어 두지 않은 것)이 하나라도 있나 — 결정 카드·`wd.dec.<이슈>` 장이 서 있을 까닭이다."""
    return conn.execute("SELECT 1 FROM issue_decision WHERE issue_id=? AND state='open' AND deferred_at IS NULL LIMIT 1",
                        (int(issue_id),)).fetchone() is not None


def talk_over(conn, tag, at):
    """떠 있는 답 카드(`wd.talk.<이슈>`·`wd.chat.<번호>`, `at` 에 보냄)를 닫을 때인가 — 그 이슈에 사람이 글을 보냈거나(`issue_session_chat`
    sent, 예약대로 관제소가 보낸 글 `via='sched'` 는 뺀다 — 이슈 #20289) 그 이슈(대화 화면 포함)를 연(`issue_seen`) 때가 `at` 뒤면 참.
    표지 꼴이 틀리면 거짓이다. 읽다 실패하면 예외를 그대로 낸다(부르는 쪽이 다음 쓸기에 다시 본다)."""
    m = TALK_TAG.fullmatch(tag) if isinstance(tag, str) else None
    if not m:
        return False
    iid = int(m.group(1))
    chat = conn.execute("SELECT MAX(created) FROM issue_session_chat WHERE issue_id=? AND state='sent' AND via<>'sched'",
                        (iid,)).fetchone()[0]
    seen = conn.execute("SELECT MAX(seen_at) FROM issue_seen WHERE issue_id=?", (iid,)).fetchone()[0]
    return bool((chat and chat > at) or (seen and seen > at))


def same_target(seq):
    """할 일 행 `n<id>` 와 같은 대상(`target`, 판단 13)의 앞 장 — 나갔고 아직 안 거둔 앞 행 표지, 늦은 것이 앞(`SAME_TARGET_MAX` 개까지). 결정은
    결정마다 답 단추가 달라 바꿔 끼지 않는다. 못 읽으면 빈 목록이다(발송은 막지 않는다)."""
    import retract
    m = SEQ_RE.fullmatch(seq) if isinstance(seq, str) else None
    if not m:
        return []
    try:
        conn = tracker.connect()
        try:
            cols = "SELECT id, at, kind, title, issue_id, dedup FROM notification"
            row = conn.execute(f"{cols} WHERE id=?", (int(m.group(1)),)).fetchone()
            if row is None or row["kind"] not in row_kinds():
                return []
            since = (now_dt(row["at"]) - datetime.timedelta(days=retract.WINDOW_DAYS)).isoformat(timespec="seconds")
            key = target(row)[1]
            rows = conn.execute(f"{cols} WHERE kind=? AND sent=1 AND cleared_at IS NULL AND id<? AND at>=?"
                                " ORDER BY id DESC", (row["kind"], row["id"], since)).fetchall()
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[pushrules] 같은 대상 앞 장을 못 찾았다: {type(e).__name__}: {e}", file=sys.stderr)
        return []
    return [f"n{r['id']}" for r in rows if target(r)[1] == key][:SAME_TARGET_MAX]


def app_dismissed(conn, since):
    """앱에서 누르거나 밀어 치운 알림 표지 → 때(`app_seen`, 이슈 #20594) — `since`(시각 글, `YYYY-MM-DDTHH:MM:SS`) 이후만.
    `app_seen` 은 14일(`applink.SEEN_KEEP_DAYS`)만 두니, 이 판정은 `since` 가 그 안일 때만 믿을 수 있다(웹 푸시의 창은
    `retract.WINDOW_DAYS`=7일). 표지는 `n<id>`·`wd.dec.<이슈>` 만 받는다. 때가 글이 아닌 행은 건너뛰고, 못 읽으면 빈 dict."""
    out = {}
    try:
        for tag, at in conn.execute("SELECT tag, at FROM app_seen WHERE at>=?", (str(since),)).fetchall():
            if (isinstance(tag, str) and isinstance(at, str) and (SEQ_RE.fullmatch(tag) or DEC_RE.fullmatch(tag))
                    and at > out.get(tag, "")):
                out[tag] = at
        return out
    except Exception as e:  # noqa: BLE001 — 표가 없거나 잠겼다
        print(f"[pushrules] 앱에서 치운 기록을 못 읽었다: {type(e).__name__}", file=sys.stderr)
        return {}
