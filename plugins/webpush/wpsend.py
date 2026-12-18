"""발송처 `webpush`(이슈 #2406 W3) — 핵심 note 한 건을 팀 웹 푸시 서버 `send` 한 번으로 보낸다. 주인의 모든 기기에 간다.

note(`title`·`body`·`url`·`prio`·`tags`·`seq`·선택 `actions`)를 서버 몸통 `{notification, closeTags, ttl, urgency}` 로 바꾸며
서버 규칙에 미리 맞춘다 — 제목 1~200자·본문 1~2000자(공백만·제어 문자 U+0000~001F 불가), `tag` `[A-Za-z0-9._:-]` 1~64자,
`url`·단추 `url` 은 http(s) 절대 주소 1024자 이하, 단추 2개·`action` `[A-Za-z0-9_-]` 1~32자·단추 제목 1~64자, `closeTags` 20개.
그리고 서비스 워커가 받는 평문이 3993바이트를 넘으면 413 이라(한글 2000자는 6000바이트) 본문을 바이트 예산 안으로 줄인다.

단추는 note 의 `view` 단추만 웹 단추로 옮긴다. note 주소와 같은 단추는 뺀다(몸통 탭이 같은 일을 한다). `http` 단추(토큰 머리를 싣는
POST)와 절대 주소가 아닌 단추는 싣지 않는다 — 토큰을 푸시에 싣지 않는다.

반환은 bool 이다(`notify._dispatch` 계약). 200 만 참이고 그 밖(4xx·5xx·연결 실패·설정·토큰 없음)은 거짓 — 발송처는 원장 실패
사유 칸에 글을 못 넣으므로(`notify.ERR_KEY` 는 `_dispatch` 만 쓴다) `HTTP <상태> <코드>` 는 stderr(journal) 한 줄로 남긴다.

울림은 note 의 받는 방식 `mode`(이슈 #20415 판 2, 갈래가 정한다)가 먼저 정한다(`send_note`) — `quiet` 는 조용히, `sound`·`banner` 는
높은 긴급도로 울린다. 그 위에 판 1 의 폰 알림 갈래 `cls`(`notify.phone_class`, 이슈 #20072)가 표지와 제목 머리를 정한다 — 할 일은
제목 머리「할 일 · 」·표지 `n<id>`이고 같은 대상의 앞 장을 `closeTags` 로 바꿔 낀다(판단 13), 내 글에 온 답은 표지
`wd.talk.<이슈>`, 크게(`loud`)는 제 낱장 `i<id>`. 모든 알림은 제 낱장이고 맨 위 카드에 접히지 않는다. `mode` 가 없는 옛 note 만
`cls` 로 울림을 가른다(확인할 것·소식은 `wds=0` 을 단 조용한 낱장). 제목 머리 그림 글자는 뗀다(판단 8). `cls` 도 없는 note(시험
알림)는 옛 꼴에 표지만 할 일이 아닌 `i<id>` 다.

맨 위 카드(표지 `wd.status`, `push_card`)는 구독한 기기에 늘 선다(판단 11) — 글은 `wpcard` 가 짓고, 쓸기 끝의 `flush`(tick)가
글이 바뀌었거나 낮에 `CARD_REFRESH_MIN` 분이 지났을 때 다시 쓴다. 조용시간에는 글이 바뀔 때만 쓰고, 그 앞 마지막 tick 은
「조용시간 — HH:MM 에 다시 센다」를 단다. 카드의 상태·본 때·답 카드 표지는 `~/.watchdog/webpush-card.json` 에 둔다.

거두기(W4, `clear`)는 대기열 `~/.watchdog/webpush-close.json` 에 표지를 두고, 다음에 나가는 알림이나 카드가 `closeTags` 로
싣는다(이슈 #2428). 알림 없는 푸시는 서버가 받지 않아 카드가 그 자리를 채운다 — 대기열이 있으면 카드는 바로 다시 쓴다.

관측 로그(`record_event`)는 서비스 워커가 알리는 수신·탭·밀어 치움을 `~/.watchdog/webpush-events.log` 에 JSON 한 줄씩
붙인다(W7 실측 재료). 탭·밀어 치움(`dismissed`)은 카드가 그 할 일을 「봤다」로 세는 재료다(판단 9).

상태 파일 셋(카드·대기열·관측)은 트래커 DB 가 운영 자리일 때만 `~/.watchdog` 에 둔다. 사본 DB 면 그 DB 옆이다(`_state_path`, 이슈 #20140).
"""
import contextlib
import datetime
import fcntl
import json
import os
import re
import sys
import urllib.parse

import teamapi
import tracker
import wdhome
import wpapi
import wpcard
from wpcard import strip_glyphs  # noqa: F401 — 판단 8 의 자리는 wpcard 다(카드와 낱장이 같은 규칙)

TITLE_MAX = 200
BODY_MAX = 2000
URL_MAX = 1024
ACTION_TITLE_MAX = 64
MAX_ACTIONS = 2
MAX_CLOSE = 20
TTL = 86400
PAYLOAD_MAX = 3993              # 서버가 재는 평문 상한(바이트) — eventId 자리에 19자리를 넣어 센다
PAYLOAD_MARGIN = 160            # 서버 평문의 키 이름·순서 차이에 대한 여유
DEFAULT_TITLE = "관제소"
# 상태 카드의 고정 표지(`web/sw.js`·`web/webpush.js` 와 같은 값). 점이 든 까닭: 서버는 `[A-Za-z0-9_-]` 만인 표지를 푸시 서비스의
# `Topic` 으로도 싣고, 그러면 폰이 꺼진 사이 앞 카드가 뒤 카드로 바뀌어 앞 카드의 `closeTags` 가 사라진다.
STATUS_TAG = "wd.status"
ACCT_TAG = "wd.acct"            # 한도 알림 카드(이슈 #20290) — `notify.ACCT_TAG` 와 같은 값, `web/sw.js` 의 ACCT
ACCT_SOUND_KIND = "acct_limit"  # 그 카드의 소리 차례 종류 — 소리 표지(`ACCT_SOUND_TAG`)가 실렸을 때만 울린다
ACCT_SOUND_TAG = "wd.sound"     # `notify.ACCT_SOUND_TAG` 와 같은 값 — 없으면 울린 판의 조용한 고쳐 쓰기다(리뷰 I4)
ACCT_ALWAYS_RING = ("acct_switch_fail",)   # 판 없이 플러그인이 낸 자동 전환 실패 — 요구라 늘 울린다
TAG_RE = re.compile(r"[A-Za-z0-9._:-]{1,64}")
_CTRL = re.compile(r"[\x00-\x1f]")

EVENTS_PATH = wdhome.path("webpush-events.log")    # env `WATCHDOG_WEBPUSH_EVENTS` 가 이긴다(부를 때 읽는다)
EVENTS_MAX = 1024 * 1024        # 넘으면 앞 절반을 버린다
EVENT_FIELDS = ("type", "eventId", "tag", "action", "closed", "maxActions")
EVENT_TYPES = ("push", "click", "close", "open")   # close — 밀어 치움(sw.js), open — 화면을 열 때 떠 있던 알림과 닫은 알림(webpush.js)
DISMISS_TYPES = ("click", "close")          # 이 둘은 그 할 일을 「봤다」로 센다(판단 9)
EVENT_TEXT_MAX = 100
EVENT_QUERY_MAX = 4096


def _state_path(key, live):
    """상태 파일 자리 — env `WATCHDOG_WEBPUSH_<key>` 가 이긴다. 없고 트래커 DB 가 운영 자리가 아니면 **DB 옆** `<DB>.<파일 이름>` 이다(캐시
    폴더와 같은 길, `cache.resolve_dir`). 사본이 운영 자리 파일을 쓰면 산 콘솔의 카드가 「벌써 봤다·벌써 보냈다」로 어긋난다."""
    env = os.environ.get("WATCHDOG_WEBPUSH_" + key)
    if env:
        return env
    return live if teamapi.is_live_db(tracker.DB_PATH) else f"{tracker.DB_PATH}.{os.path.basename(live)}"


def _clean(text):
    """제어 문자(줄바꿈 포함)를 공백으로 — 서버가 사람 글의 U+0000~001F 를 거절한다."""
    return _CTRL.sub(" ", str(text or ""))


# 서버가 주소를 `java.net.URI` 로 재서 거절하는 글자 — 하나라도 있으면 알림 전체가 400 이다. 퍼센트 꼴로 바꿔 싣는다.
_URI_BAD = re.compile(r'[ "<>\\^`{|}]|%(?![0-9A-Fa-f]{2})')


def _abs_url(url):
    """http(s) 절대 주소이고 1024자 이하면 그 주소(URI 에 못 쓰는 글자는 퍼센트 꼴), 아니면 빈 글. 사용자 정보가 든 주소는 뺀다."""
    if not isinstance(url, str) or not url or _CTRL.search(url):
        return ""
    url = _URI_BAD.sub(lambda m: "%%%02X" % ord(m.group()), url)
    if len(url) > URL_MAX:
        return ""
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return ""
    return url if u.scheme in ("http", "https") and u.netloc and "@" not in u.netloc else ""


def _actions(note, url):
    """note `view` 단추 → 웹 단추 `{action: a<순번>, title, url}` 최대 2개. note 주소와 같은 단추·`http` 단추·상대 주소는 뺀다."""
    out = []
    for a in note.get("actions") or ():
        if len(out) >= MAX_ACTIONS:
            break
        if not isinstance(a, dict) or a.get("action") != "view":
            continue
        au = _abs_url(a.get("url"))
        if not au or au == url:
            continue
        title = _clean(a.get("label")).strip()[:ACTION_TITLE_MAX] or "열기"
        out.append({"action": f"a{len(out) + 1}", "title": title, "url": au})
    return out


def _urgency(prio):
    try:
        p = int(prio)
    except (TypeError, ValueError):
        p = 3
    return "high" if p >= 4 else "normal" if p == 3 else "low"


def _plain_bytes(notification, close_tags):
    """서비스 워커가 받을 평문의 바이트 수 어림(`{v, eventId, title, body, tag?, url?, actions?, closeTags?}`)."""
    doc = dict(v=1, eventId="9" * 19, **notification)
    if close_tags:
        doc["closeTags"] = close_tags
    return len(json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def build(note, close_tags=()):
    """note → 서버 `send` 몸통(업무 칸 `edgeAppId`·`webAppId` 는 `wpapi.send` 가 붙인다). 순수 함수."""
    title = _clean(note.get("title")).strip()[:TITLE_MAX] or DEFAULT_TITLE
    body = _clean(note.get("body")).strip()[:BODY_MAX] or title
    notification = {"title": title, "body": body}
    tag = note.get("seq")
    if isinstance(tag, str) and TAG_RE.fullmatch(tag):
        notification["tag"] = tag
    url = _abs_url(note.get("url"))
    if url:
        notification["url"] = url
    acts = _actions(note, url)
    if acts:
        notification["actions"] = acts
    close = [t for t in close_tags if isinstance(t, str) and TAG_RE.fullmatch(t)][:MAX_CLOSE]
    limit = PAYLOAD_MAX - PAYLOAD_MARGIN
    # 카드 본문 조각(`wpcard.render` 의 `parts`) — 넘으면 뒤 조각부터 통째로 뗀다(판단 19: 확인 시각 → 본 할 일).
    # 안 본 할 일 조각은 남긴다(이미 「그 밖 N건」으로 줄였다).
    parts = list(note.get("parts") or ())
    raw = _clean(note.get("body")).strip()
    while (len(parts) > 1 and parts[-1][0] != "todo"
           and (len(raw) > BODY_MAX or _plain_bytes(notification, close) > limit)):
        parts.pop()
        raw = _clean(" — ".join(t for _, t in parts)).strip()
        body = raw[:BODY_MAX] or title
        notification["body"] = body
    # 바이트 예산 — 넘으면 본문을 줄인다(코드 포인트 단위 이분 탐색, 끝에 「…」)
    if _plain_bytes(notification, close) > limit:
        lo, hi = 0, len(body)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            notification["body"] = body[:mid].rstrip() + "…"
            if _plain_bytes(notification, close) <= limit:
                lo = mid
            else:
                hi = mid - 1
        notification["body"] = (body[:lo].rstrip() + "…") if lo else title[:40]
    urgency = note.get("urgency")
    out = {"notification": notification, "ttl": TTL,
           "urgency": urgency if urgency in ("high", "normal", "low") else _urgency(note.get("prio", 3))}
    if close:
        out["closeTags"] = close
    return out


# ── 거두기 대기열(이슈 #2406 W4) ──────────────────────────────────────────────
# 웹 푸시는 알림 없는 푸시를 받지 않는다(서버 계약) — 그래서 해소된 알림의 표지를 대기열에 두었다가 쓸기 끝의 맨 위 카드나
# 그보다 먼저 나가는 알림의 `closeTags` 로 싣는다. 콘솔·tick·배치가 다 이 파일을 만지므로 `fcntl.flock` 아래에서만 읽고 쓴다.
QUEUE_PATH = wdhome.path("webpush-close.json")     # env `WATCHDOG_WEBPUSH_QUEUE` 가 이긴다(부를 때 읽는다)
QUEUE_MAX = 100


@contextlib.contextmanager
def _queue(path=None):
    """잠근 대기열 `{"items": [표지…]}`(오래된 것이 앞). 블록 안에서 `items` 를 바꾸면 나갈 때 쓴다."""
    path = path or _state_path("QUEUE", QUEUE_PATH)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            f.seek(0)
            raw = f.read()
            try:
                items = json.loads(raw) if raw.strip() else []
            except ValueError:
                items = []
            items = [t for t in items if isinstance(t, str) and TAG_RE.fullmatch(t)] if isinstance(items, list) else []
            box = {"items": list(items)}
            yield box
            if box["items"] != items:
                f.seek(0)
                f.truncate()
                f.write(json.dumps(box["items"]))
                f.flush()
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def queued(path=None):
    with _queue(path) as q:
        return list(q["items"])


def clear(seq, path=None):
    """거두기 함수(`retract.sweep` 이 부른다) — 표지 `seq` 를 대기열에 더하고 True. 같은 표지는 한 번만, 100개를 넘으면 오래된
    것부터 버린다. True 가 「거둠 접수」다 — 쓸기 끝의 `flush` 나 다음 발송이 실어 간다. 설정·토큰이 없거나 사본 DB 면 이 발송처로 나간 알림도 없으니
    거둘 것이 없어 대기열을 안 만지고 True 다 — `sweep` 은 켠 거두기 함수가 모두 참이어야 `cleared_at` 을 적어, 여기서 False 를
    주면 이미 거둔 행을 tick 마다 다시 쏜다.
    결정 행 `n<id>` 는 이슈마다 한 장(`wd.dec.<이슈>`)에 실렸으니, 그 이슈에 열린 결정이 하나도 안 남았으면 장도 함께 거둔다
    (그 `n<id>` 는 옛 낱장이라 그대로 더한다). 원장을 못 읽으면 `n<id>` 만 더한다 — 쓸기를 막지 않는다."""
    if not isinstance(seq, str) or not TAG_RE.fullmatch(seq):
        return False
    if not _configured():
        return True
    tags = [seq]
    sheet = _decision_sheet_tag(seq)
    if sheet:
        tags.insert(0, sheet)
    with _queue(path) as q:
        items = q["items"]
        for t in tags:
            if t not in items:
                items = items + [t]
        q["items"] = items[-QUEUE_MAX:]
    return True


def dec_open(conn, issue_id):
    """그 이슈에 열린 결정(밀어 두지 않은 것)이 하나라도 있나 — 결정 카드·`wd.dec.<이슈>` 장이 서 있을 까닭이다."""
    return conn.execute("SELECT 1 FROM issue_decision WHERE issue_id=? AND state='open' AND deferred_at IS NULL LIMIT 1",
                        (int(issue_id),)).fetchone() is not None


def _decision_sheet_tag(seq):
    """원장 결정 행 `n<id>` 의 이슈에 열린 결정이 없으면 그 이슈의 장 표지 `wd.dec.<이슈>`, 아니면 빈 글. 못 읽으면 빈 글."""
    m = _SEQ_RE.fullmatch(seq)
    if not m:
        return ""
    try:
        conn = tracker.connect()
        try:
            row = conn.execute("SELECT kind, issue_id FROM notification WHERE id=?", (int(m.group(1)),)).fetchone()
            if row is None or row["kind"] != "decision" or row["issue_id"] is None or dec_open(conn, row["issue_id"]):
                return ""
            return f"{_notify_dec_prefix()}{row['issue_id']}"
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[webpush] 결정 장을 거둘지 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr)
        return ""


def _notify_dec_prefix():
    import notify
    return notify.DEC_TAG_PREFIX


def _close_tags():
    """이번 발송에 실을 거둘 표지 — 대기열 앞에서 최대 20개."""
    try:
        return queued()[:MAX_CLOSE]
    except OSError as e:
        print(f"[webpush] 거두기 대기열을 못 읽었다: {type(e).__name__}", file=sys.stderr)
        return []


def _close_done(tags):
    """발송이 성공해 실린 표지를 대기열에서 지운다(그사이 더해진 표지는 남는다)."""
    try:
        with _queue() as q:
            sent = set(tags)
            q["items"] = [t for t in q["items"] if t not in sent]
    except OSError as e:
        print(f"[webpush] 거두기 대기열을 못 고쳤다: {type(e).__name__}", file=sys.stderr)


def _configured(c=None):
    """보낼 수 있나 — 설정과 토큰이 있고 사본 DB 가 아니다(`wpapi.is_copy`)."""
    c = c or wpapi.conf()
    return not c.missing() and not wpapi.is_copy(c) and bool(wpapi.read_token(c.token_file))


def _wd_base():
    import config
    return config.OPS_SVC_BASE.rstrip("/")


def _now_dt(now=None):
    """`now`(datetime·시각 글·None) → 시간대 없는 로컬 datetime(초 단위)."""
    if isinstance(now, str):
        now = datetime.datetime.fromisoformat(now)
    now = now or datetime.datetime.now()
    if now.tzinfo is not None:
        now = now.astimezone().replace(tzinfo=None)
    return now.replace(microsecond=0)


# ── 맨 위 카드 상태(이슈 #20072) ───────────────────────────────────────────────
# `seen_at` 본 때(판단 9), `last_text`·`last_sent`·`last_state` 마지막으로 보낸 카드, `last_quiet` 그 카드가 조용시간 꼬리를
# 달았나("1"/""), `last_counted` 마지막으로 센 때(못 셈 카드의 본문), `talk` 떠 있는 답 카드 표지 → 보낸 때(판단 22). 콘솔·tick 이 다 만지므로 대기열과 같이 `fcntl.flock` 아래에서만 읽고 쓴다.
CARD_PATH = wdhome.path("webpush-card.json")       # env `WATCHDOG_WEBPUSH_CARD` 가 이긴다(부를 때 읽는다)
CARD_REFRESH_MIN = 60           # 바뀐 것이 없어도 낮에 이 분마다 다시 쓴다(판단 11·27)
TICK_MIN = 5                    # 쓸기(tick) 주기 — `systemd/watchdog.timer.in` 의 `OnUnitActiveSec`
TODO_HEAD = "할 일 · "
TALK_TAG = re.compile(r"wd\.(?:talk|chat)\.(\d{1,18})")     # 이슈의 답 카드 `wd.talk.<이슈>` 와 대화(이슈 #20544)의 `wd.chat.<번호>`
_CARD_TEXT_KEYS = ("seen_at", "last_text", "last_sent", "last_state", "last_counted", "last_quiet", "last_ring")
# 맨 위 카드는 울리지 않는다(이슈 #20415) — 모든 알림은 제 낱장이다. 결정 장(`wd.dec.<이슈>`)은 이슈마다 한 장이라 장마다 울리면
# 시끄럽다: 마지막으로 울린 때(`last_ring`)에서 `RING_GAP_MIN` 분이 지났을 때만 울리고, 그 안에 온 장은 조용히 갈아 끼운다.
RING_GAP_MIN = 15


@contextlib.contextmanager
def _card(path=None):
    """잠근 카드 상태 dict. 블록 안에서 바꾸면 나갈 때 쓴다."""
    path = path or _state_path("CARD", CARD_PATH)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            f.seek(0)
            raw = f.read()
            try:
                doc = json.loads(raw) if raw.strip() else {}
            except ValueError:
                doc = {}
            doc = doc if isinstance(doc, dict) else {}
            st = {k: doc[k] if isinstance(doc.get(k), str) else "" for k in _CARD_TEXT_KEYS}
            talk = doc.get("talk") if isinstance(doc.get("talk"), dict) else {}
            st["talk"] = {t: a for t, a in talk.items() if TALK_TAG.fullmatch(str(t)) and isinstance(a, str)}
            sheets = doc.get("dec_sheets") if isinstance(doc.get("dec_sheets"), dict) else {}
            st["dec_sheets"] = {str(i): a for i, a in sheets.items() if re.fullmatch(r"\d{1,18}", str(i)) and isinstance(a, str)}
            before = json.dumps(st, sort_keys=True)
            yield st
            if json.dumps(st, sort_keys=True) != before:
                f.seek(0)
                f.truncate()
                f.write(json.dumps(st, ensure_ascii=False))
                f.flush()
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _card_read():
    with _card() as st:
        return dict(st, talk=dict(st["talk"]), dec_sheets=dict(st["dec_sheets"]))


def _quiet(now):
    """(지금 조용시간인가, 다음 tick 이 조용시간인가, 끝 시각 「HH:MM」). 설정을 못 읽으면 조용시간 없음으로 친다."""
    import notify
    try:
        conn = tracker.connect()
        try:
            pref = notify.load_pref(conn)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 카드 쓰기를 막지 않는다
        print(f"[webpush] 조용시간 설정을 못 읽었다: {type(e).__name__}", file=sys.stderr)
        return False, False, ""
    start = notify._hm(pref.get("quiet_from"), notify._hm(notify.DEFAULTS["quiet_from"], 0))
    end = notify._hm(pref.get("quiet_to"), notify._hm(notify.DEFAULTS["quiet_to"], 0))

    def minutes(dt):
        return dt.hour * 60 + dt.minute
    now_q = notify.in_quiet(minutes(now), start, end)
    soon = not now_q and notify.in_quiet(minutes(now + datetime.timedelta(minutes=TICK_MIN)), start, end)
    return now_q, soon, f"{end // 60:02d}:{end % 60:02d}"


def _card_text(card):
    """견줄 카드 글 — 제목과 본문에서 확인 시각 조각(`time`)을 뺀 것. 시각만 바뀐 카드는 같은 카드다."""
    return card["title"] + "\n" + " — ".join(t for lane, t in card["parts"] if lane != "time")


def _since(stamp, now):
    """`stamp` 부터 `now` 까지 흐른 분 — 비었거나 못 읽으면 무한대."""
    try:
        return (now - _now_dt(stamp)).total_seconds() / 60
    except ValueError:
        return float("inf")


def push_card(*, force=False, now=None, extra_close=()):
    """맨 위 카드(`wd.status`)를 세어 지어 보낸다 — 나갔으면(받을 기기가 있으면) True. 설정·토큰이 없으면 세지도 않고 False.

    보낼 때: `force`, 글이 마지막 카드와 다름, 거둘 표지가 대기열에 있음, 다음 tick 이 조용시간(이 카드가 「조용시간 — HH:MM 에
    다시 센다」를 단다), 조용시간 안인데 셌고 마지막 카드에 그 꼬리가 없음(타이머가 밀려 앞 창을 건너뛴 밤 — 못 셈 카드는 꼬리를
    안 달아 이 조건에서 빠진다, 안 그러면 밤새 tick 마다 다시 나간다), 조용시간 밖이고 마지막
    카드가 `CARD_REFRESH_MIN` 분보다 오래됨. 조용시간 안 카드도 같은 꼬리를 단다. 주소는 사외 링크 모드면 사외 주소다.
    카드는 울리지 않는다 — 긴급도 normal, 주소에 `wds` 를 안 단다. `extra_close` 는 더 거둘 표지다."""
    c = wpapi.conf()
    if not _configured(c):
        return False
    now = _now_dt(now)
    stamp = now.isoformat(timespec="seconds")
    st = _card_read()
    model = wpcard.count(stamp, seen_at=st["seen_at"], dismissed=dismissed(now))
    in_q, soon, until = _quiet(now)
    tail = in_q or soon
    card = wpcard.render(model, quiet_until=until if tail else "", last_at=st["last_counted"])
    text = _card_text(card)
    if model is not None:
        with _card() as s:
            s["last_counted"] = stamp
    try:
        stale = now - _now_dt(st["last_sent"]) >= datetime.timedelta(minutes=CARD_REFRESH_MIN)
    except ValueError:
        stale = True
    if not (force or text != st["last_text"] or _close_tags() or soon or (in_q and model is not None and not st["last_quiet"])
            or (not in_q and stale)):
        return False
    base = _wd_base()

    def abs_(u):
        return f"{base}{u}" if u.startswith("/") else u
    note = {"title": card["title"], "body": card["body"], "parts": card["parts"], "prio": 3, "urgency": "normal",
            "url": with_query(abs_(card["url_path"]), wdc=card["state"], wdn=str(card["n"])),
            "seq": STATUS_TAG, "tags": []}
    if card["actions"]:
        note["actions"] = [{"action": "view", "label": name, "url": abs_(u)} for name, u in card["actions"]]
    import notify
    r = send(notify.outside_links(note), c, extra_close=extra_close)     # 낱장이 `_dispatch` 에서 받는 사외 주소 바꾸기와 같게
    if r["ok"]:
        with _card() as s:
            s.update(last_text=text, last_sent=stamp, last_state=card["state"], last_quiet="1" if tail and model is not None else "")   # 못 셈 카드는 꼬리를 안 단다
    return bool(r["ok"]) and r["candidateCount"] != 0


def _close_talk(now):
    """판단 22 — 떠 있는 답 카드 가운데 그 이슈에 사람이 글을 보냈거나(`issue_session_chat` sent, 예약대로 관제소가 보낸
    글 `via='sched'` 는 빼고 — 이슈 #20289) 그 이슈(대화 화면 포함)를 연(`issue_seen`) 때가 답을 보낸 때 뒤인 것을 거둘 표지로
    넣는다. `retract.WINDOW_DAYS` 보다 오래된 표지는 잊는다."""
    import retract
    talk = _card_read()["talk"]
    if not talk:
        return
    old = (now - datetime.timedelta(days=retract.WINDOW_DAYS)).isoformat(timespec="seconds")
    done = [t for t, at in talk.items() if at < old]
    try:
        conn = tracker.connect()
        try:
            for tag, at in talk.items():
                if tag in done:
                    continue
                iid = int(TALK_TAG.fullmatch(tag).group(1))
                chat = conn.execute("SELECT MAX(created) FROM issue_session_chat WHERE issue_id=? AND state='sent'"
                                    " AND via<>'sched'",
                                    (iid,)).fetchone()[0]
                seen = conn.execute("SELECT MAX(seen_at) FROM issue_seen WHERE issue_id=?", (iid,)).fetchone()[0]
                if (chat and chat > at) or (seen and seen > at):
                    done.append(tag)
                    clear(tag)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 다음 쓸기가 다시 본다
        print(f"[webpush] 답 카드 닫기 판정 실패: {type(e).__name__}: {e}", file=sys.stderr)
    if done:
        with _card() as s:
            for tag in done:
                s["talk"].pop(tag, None)


def _close_dec_sheets(now):
    """보낸 결정 장(`wd.dec.<이슈>`, 카드 상태 `dec_sheets`) 가운데 그 이슈에 열린 결정(`dec_open`)이 없는 것을 거둘 표지로 넣고 기록에서
    뺀다. 결정 행의 거두기(`clear`)를 기다리지 않는다 — 시스템이 막은(sent=0) 행이나 밀어 둔 결정으로 끝나면 `clear` 가 안 불린다.
    `retract.WINDOW_DAYS` 보다 오래된 기록은 잊는다. 원장을 못 읽으면 기록을 그대로 두고 다음 쓸기가 다시 본다."""
    import retract
    sheets = _card_read()["dec_sheets"]
    if not sheets:
        return
    old = (now - datetime.timedelta(days=retract.WINDOW_DAYS)).isoformat(timespec="seconds")
    done = [i for i, at in sheets.items() if at < old]
    try:
        conn = tracker.connect()
        try:
            for iid, at in sheets.items():
                if iid not in done and not dec_open(conn, iid):
                    clear(f"{_notify_dec_prefix()}{iid}")       # 거둘 표지를 넣은 뒤에야 기록을 지운다 — 넣다 실패하면 다음 쓸기가 다시 본다
                    done.append(iid)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 다음 쓸기가 다시 본다
        print(f"[webpush] 결정 장 거두기 판정 실패: {type(e).__name__}: {e}", file=sys.stderr)
    if done:
        with _card() as s:
            for iid in done:
                if s["dec_sheets"].get(iid) == sheets[iid]:      # 판정과 지우기 사이에 새 결정 장이 나갔으면(적힌 시각이 달라졌다) 그 기록은 남긴다
                    s["dec_sheets"].pop(iid, None)


def flush():
    """쓸기 끝(`retract.sweep`, tick)에 한 번 — 답 카드·결정 장을 닫을 것은 대기열에 넣고(판단 22) 맨 위 카드를 쓴다(`push_card`). 카드가
    대기열의 거둘 표지를 20개까지 싣고, 남은 것은 다음 쓸기가 싣는다. 실패하면 대기열이 남는다."""
    if not _configured():
        return
    now = _now_dt()
    _close_talk(now)
    _close_dec_sheets(now)
    push_card(now=now)


clear.flush = flush


def mark_seen(*, talk="", now=None):
    """본 때(`POST /webpush/seen`, 판단 9) — 카드 상태의 `seen_at` 을 지금으로. `talk` 가 이슈 번호이고 그 답 카드가 떠 있으면
    닫는다(판단 22). 안 본 할 일이 있던 카드면 바로 다시 써 회색으로 바꾼다. 설정·토큰이 없으면 아무것도 안 한다."""
    if not _configured():
        return
    now = _now_dt(now)
    tags = [f"wd.{k}.{talk}" for k in ("talk", "chat")] if str(talk).isdigit() else []
    shut = []
    with _card() as s:
        had_new = s["last_state"] == "new"
        s["seen_at"] = now.isoformat(timespec="seconds")
        shut = [t for t in tags if s["talk"].pop(t, None) is not None]
    closed = bool(shut)
    for t in shut:
        clear(t)
    if had_new or closed:
        push_card(force=had_new, now=now)


RESOLVED_MAX = 100
_SEQ_RE = re.compile(r"n(\d{1,18})")
_DEC_RE = re.compile(r"wd\.dec\.(\d{1,18})")


def resolved_tags(tags):
    """떠 있는 알림 표지 가운데 원장에서 이미 거둔 것 — 앱을 열 때 화면이 닫는다. 원장만 읽는다. `n<id>` 는 `notification.cleared_at` 이
    찬 것, `wd.dec.<이슈>` 는 그 이슈에 열린 결정이 없는 것이다. 맨 위 카드(`wd.status`)는 늘 서고, `i<id>`·`wd.talk.<이슈>` 는
    원장 거둠 대상이 아니다."""
    ids, decs = [], []
    for t in tags[:RESOLVED_MAX]:
        if not isinstance(t, str):
            continue
        m = _SEQ_RE.fullmatch(t)
        if m:
            ids.append(int(m.group(1)))
            continue
        m = _DEC_RE.fullmatch(t)
        if m:
            decs.append(int(m.group(1)))
    if not ids and not decs:
        return []
    conn = tracker.connect()
    try:
        got = set()
        if ids:
            marks = ",".join("?" * len(ids))
            got = {r[0] for r in conn.execute(
                f"SELECT id FROM notification WHERE cleared_at IS NOT NULL AND id IN ({marks})", ids)}
        shut = {i for i in decs if not dec_open(conn, i)}
    finally:
        conn.close()
    return [f"n{i}" for i in ids if i in got] + [f"{_notify_dec_prefix()}{i}" for i in decs if i in shut]


def _same_target(seq):
    """할 일 행 `n<id>` 와 같은 대상(`wpcard.target`, 판단 13)의 앞 장 — 나갔고 아직 안 거둔 앞 행 표지, 늦은 것이 앞. 결정은
    결정마다 답 단추가 달라 바꿔 끼지 않는다. 못 읽으면 빈 목록이다(발송은 막지 않는다)."""
    import retract
    m = _SEQ_RE.fullmatch(seq) if isinstance(seq, str) else None
    if not m:
        return []
    try:
        conn = tracker.connect()
        try:
            cols = "SELECT id, at, kind, title, issue_id, dedup FROM notification"
            row = conn.execute(f"{cols} WHERE id=?", (int(m.group(1)),)).fetchone()
            if row is None or row["kind"] not in _replace_kinds():
                return []
            since = (_now_dt(row["at"]) - datetime.timedelta(days=retract.WINDOW_DAYS)).isoformat(timespec="seconds")
            key = wpcard.target(row)[1]
            rows = conn.execute(f"{cols} WHERE kind=? AND sent=1 AND cleared_at IS NULL AND id<? AND at>=?"
                                " ORDER BY id DESC", (row["kind"], row["id"], since)).fetchall()
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[webpush] 같은 대상 앞 장을 못 찾았다: {type(e).__name__}: {e}", file=sys.stderr)
        return []
    return [f"n{r['id']}" for r in rows if wpcard.target(r)[1] == key][:MAX_CLOSE]


def _replace_kinds():
    """바꿔 끼는 할 일 종류 — `wpcard` 가 원장 행으로 세는 것과 같다(결정과 챙길 차례는 이슈에서 센다)."""
    return wpcard._ROW_KINDS


def send(note, c=None, extra_close=()):
    """note 한 건 발송 → `{ok, status, code, eventId, candidateCount}`. 성공일 때만 실은 거둘 표지를 대기열에서 지운다.
    `extra_close` 는 대기열 앞에 더 실을 거둘 표지(같은 대상의 앞 장)다."""
    c = c or wpapi.conf()
    queue = [] if c.missing() or wpapi.is_copy(c) else _close_tags()      # 설정이 없거나 사본 DB 면 대기열 파일도 안 만진다
    tags = list(dict.fromkeys(list(extra_close) + queue))[:MAX_CLOSE]
    r = wpapi.send(c, build(note, tags))
    out = {"ok": r.ok, "status": r["status"], "code": r["code"],
           "eventId": str(r["data"].get("eventId") or ""), "candidateCount": r["data"].get("candidateCount")}
    if r.ok:
        if tags:
            _close_done(tags)
        print(f"[webpush] 발송 eventId={out['eventId']} 대상 {out['candidateCount']}"
              + (f" 거둠 {len(tags)}" if tags else ""), file=sys.stderr)
    else:
        print(f"[webpush] 발송 실패 HTTP {r['status']} {r['code'] or '-'}", file=sys.stderr)
    return out


def _sheet(note, cls):
    """갈래 낱장 note — 제목 그림 글자를 떼고(할 일은 머리 「할 일 · 」, 손질된 note `shaped` 는 제목 그대로), 표지는 `slot`, 긴급도는 할 일·답 high·크게 normal. 답은
    핵심이 채운 기본 주소(`url_auto`, `…/issues/<이슈>`)면 그 이슈의 대화 화면을 연다(판단 23) — 뒤에 잇기만 하므로 접두와 이미
    바뀐 사외 주소에서도 맞다. 부른 쪽이 준 주소는 안 건드린다."""
    shaped = bool(note.get("shaped"))      # 꼴이 손질된 제목은 갈래 머리가 이미 있다(`notifshape`) — 그림 글자도 「할 일 · 」도 안 건드린다
    title = str(note.get("title") or "") if shaped else strip_glyphs(note.get("title"), note.get("kind", ""))
    url = note.get("url")
    if cls == "reply" and note.get("url_auto") and url:
        url += "/talk"
    return dict(note, title=(TODO_HEAD + title) if cls == "todo" and not shaped else title, url=url,
                seq=note.get("slot") or note.get("seq"), urgency="high" if cls in ("todo", "reply") else "normal")


def with_query(url, **q):
    """주소 쿼리 끝에 `q` 를 `&` 로 잇는다 — 조각(`#…`) 앞이다. 빈 주소·빈 `q` 는 그대로."""
    if not url or not q:
        return url
    u = urllib.parse.urlsplit(url)
    query = (u.query + "&" if u.query else "") + urllib.parse.urlencode(q)
    return urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, query, u.fragment))


def _wds(url):
    """주소 쿼리에 `wds=1`(울리는 카드 표시)을 끼운다 — 한도 알림 카드가 쓴다. 빈 주소는 그대로."""
    return with_query(url, wds="1")


def _acct_sheet(note, cls):
    """한도 알림 카드(이슈 #20290, 시안 판단 29·30) — 갈래가 확인할 것·소식이어도 맨 위 카드에 접지 않고 표지 `wd.acct` 낱장 하나를
    고쳐 쓴다. 소리 차례(`acct_limit` + 소리 표지 `wd.sound`)와 자동 전환 실패(`acct_switch_fail`)만 주소에 `wds=1` 을 단다 —
    서비스 워커는 표지와 주소만 받는다(종류를 모른다). 표지 없는 `acct_limit` 은 울린 판의 조용한 고쳐 쓰기라 조용히 갈아 끼운다."""
    sheet = _sheet(note, cls if cls in ("todo", "reply") else "")
    kind = note.get("kind")
    if kind in ACCT_ALWAYS_RING or (kind == ACCT_SOUND_KIND and ACCT_SOUND_TAG in (note.get("tags") or ())):
        sheet["url"] = _wds(sheet.get("url") or "")
    r = send(sheet)
    return bool(r["ok"]) and r["candidateCount"] != 0


def _decision_sheet(note):
    """결정 장(표지 `wd.dec.<이슈>`, 이슈 #20415) — 이슈마다 한 장을 고쳐 쓴다. 마지막으로 울린 때(`last_ring`)에서 `RING_GAP_MIN` 분이
    지났을 때만 울린다(주소 그대로, 긴급도 high). 아니면 주소에 `wds=0`, 긴급도 normal 로 조용히 갈아 끼운다. 답 필요 갈래가
    조용히(note `mode` 가 `quiet`)면 간격과 상관없이 늘 조용하고 울린 때도 안 바꾼다. 울린 때와 보낸 장
    (`dec_sheets`, `_close_dec_sheets` 가 거둔다)은 받은 기기가 있을 때만 적는다."""
    now = _now_dt()
    sheet = _sheet(note, "todo")
    ring = note.get("mode") != "quiet" and _since(_card_read()["last_ring"], now) >= RING_GAP_MIN
    if not ring:
        sheet.update(url=with_query(sheet.get("url") or "", wds="0"), urgency="normal")
    r = send(sheet)
    ok = bool(r["ok"]) and r["candidateCount"] != 0
    if ok:
        m = _DEC_RE.fullmatch(str(note.get("slot") or ""))
        with _card() as s:
            if ring:
                s["last_ring"] = now.isoformat(timespec="seconds")
            if m:      # 보낸 장을 적어 둔다 — `flush` 가 열린 결정이 다 닫히면 스스로 거둔다
                s["dec_sheets"][str(int(m.group(1)))] = now.isoformat(timespec="seconds")
    return ok


def send_note(note):
    """알림 발송처 `webpush` — `notify._dispatch` 가 부른다. 서버가 받았고 받을 기기가 있으면 True(그 행이 원장 sent=1 이 된다).

    서버는 산 구독이 없어도 200 과 `candidateCount` 0 을 준다. 그것을 「보냈다」로 치면 푸시 길이 죽었을 때 아무도 못 본 결정에
    알림 시각이 찍혀 기본값으로 확정된다 — 그래서 0대는 False 다.

    모든 알림은 제 낱장이고 맨 위 카드(`wd.status`)에 접히지 않는다(이슈 #20415). 표지 `wd.acct`(한도 알림 카드)는 `_acct_sheet`,
    결정은 이슈마다 한 장 `wd.dec.<이슈>`(`_decision_sheet`)다. 그 밖은 울림을 note 의 받는 방식 `mode`(갈래가 정한다)가 정한다 —
    `quiet` 는 주소에 `wds=0`·긴급도 normal 로 조용히(표지와 할 일 머리는 갈래 그대로), `sound`·`banner` 는 갈래와 상관없이 긴급도
    high 로 울린다. `mode` 가 없는 옛 note·시험 알림만 판 1 의 갈래 분기다 — 할 일·답·크게는 바로 울리는 낱장 `n<id>`, 확인할 것·소식은
    `wds=0` 을 단 조용한 낱장 `i<id>`, 갈래도 없으면 옛 꼴에 표지만 `i<id>`."""
    import notify
    cls = note.get("cls")
    mode = note.get("mode")
    slot = note.get("slot") or ""
    if slot == ACCT_TAG:
        return _acct_sheet(note, cls)
    if slot.startswith(notify.DEC_TAG_PREFIX):
        return _decision_sheet(note)
    extra = ()
    if mode in ("quiet", "sound", "banner"):
        if cls == "todo":
            extra = _same_target(note.get("seq"))
        if not cls and re.fullmatch(r"n\d+", str(note.get("seq") or "")):      # 갈래 없는 note 의 `n<id>` 는 `i<id>` 로 — 아래 시험 알림 갈래와 같다(실경로는 없다)
            note = dict(note, seq="i" + note["seq"][1:])
        if mode == "quiet":
            note = _sheet(note, cls or "")
            note.update(url=with_query(note.get("url") or "", wds="0"), urgency="normal")
        else:
            note = dict(_sheet(note, cls or ""), urgency="high")
    elif cls in ("todo", "reply", "loud"):
        extra = _same_target(note.get("seq")) if cls == "todo" else ()
        note = _sheet(note, cls)
    elif cls in ("check", "info"):
        note = _sheet(note, cls)
        note["url"] = with_query(note.get("url") or "", wds="0")
    elif re.fullmatch(r"n\d+", str(note.get("seq") or "")):
        # 갈래 없는 시험 알림 — `n<id>` 로 보내면 서비스 워커가 안 본 할 일로 보고 점 붙은 아이콘을 쓴다(이슈 #20139)
        note = dict(note, seq="i" + note["seq"][1:])
    r = send(note, extra_close=extra)
    if cls == "reply" and r["ok"] and TALK_TAG.fullmatch(note.get("seq") or ""):
        try:
            with _card() as s:
                s["talk"][note["seq"]] = _now_dt().isoformat(timespec="seconds")
        except OSError as e:
            print(f"[webpush] 답 카드 표지를 못 적었다: {type(e).__name__}", file=sys.stderr)
    return bool(r["ok"]) and r["candidateCount"] != 0


def _event_line(params, now=None):
    """관측 칸만 골라 자른 dict, 또는 None(모르는 종류)."""
    def one(k):
        v = params.get(k)
        v = v[0] if isinstance(v, list) and v else v
        return v if isinstance(v, str) else ""
    if one("type") not in EVENT_TYPES:
        return None
    entry = {"at": (now or datetime.datetime.now()).isoformat(timespec="seconds")}
    for k in EVENT_FIELDS:
        v = _clean(one(k))[:EVENT_TEXT_MAX]
        if k in ("closed", "maxActions"):
            entry[k] = int(v) if re.fullmatch(r"-?\d{1,4}", v) else None
        else:
            entry[k] = v
    t = one("t")                      # 폰이 겪은 때(ms) — 기록이 밀렸다가 오면 `at`(받은 때)과 벌어진다
    if re.fullmatch(r"\d{13}", t):
        entry["phoneAt"] = datetime.datetime.fromtimestamp(int(t) / 1000).isoformat(timespec="seconds")
    return entry


def record_event(params, path=None, now=None):
    """관측 한 줄을 붙인다. 모르는 종류면 False. 파일이 상한을 넘으면 앞 절반을 버린다(잠금 아래)."""
    entry = _event_line(params, now)
    if entry is None:
        return False
    path = path or _state_path("EVENTS", EVENTS_PATH)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    line = (json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8")
    with open(path, "a+b") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            f.seek(0, os.SEEK_END)
            if f.tell() + len(line) > EVENTS_MAX:
                f.seek(0)
                data = f.read()
                keep = data[len(data) // 2:]
                nl = keep.find(b"\n")
                keep = keep[nl + 1:] if nl >= 0 else b""
                f.seek(0)
                f.truncate()
                f.write(keep)
            f.write(line)
            f.flush()
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
    return True


def dismissed(now=None, path=None):
    """관측 기록에서 알림(`n<id>`·`wd.dec.<이슈>`)을 누르거나 밀어 치운 표지 → 그 가장 늦은 `at` — `retract.WINDOW_DAYS` 안(판단 9).
    못 읽으면 빈 dict. `in` 판정만 쓰는 호출부는 집합일 때와 같다."""
    import retract
    now = _now_dt(now)
    since = (now - datetime.timedelta(days=retract.WINDOW_DAYS)).isoformat(timespec="seconds")
    path = path or _state_path("EVENTS", EVENTS_PATH)
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return out
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not (isinstance(e, dict) and e.get("type") in DISMISS_TYPES and isinstance(e.get("tag"), str)
                and (_SEQ_RE.fullmatch(e["tag"]) or _DEC_RE.fullmatch(e["tag"]))):
            continue
        at = str(e.get("phoneAt") or e.get("at") or "")      # 폰이 겪은 때가 있으면 그것 — 받은 때는 기록이 밀리면 늦다
        if at >= since and at > out.get(e["tag"], ""):
            out[e["tag"]] = at
    return out
