"""발송처 `webpush`(이슈 #2406 W3) — 핵심 note 한 건을 팀 웹 푸시 서버 `send` 한 번으로 보낸다. 주인의 모든 기기에 간다.

note(`title`·`body`·`url`·`prio`·`tags`·`seq`·선택 `actions`)를 서버 몸통 `{notification, closeTags, ttl, urgency}` 로 바꾸며
서버 규칙에 미리 맞춘다 — 제목 1~200자·본문 1~2000자(공백만·제어 문자 U+0000~001F 불가), `tag` `[A-Za-z0-9._:-]` 1~64자,
`url`·단추 `url` 은 http(s) 절대 주소 1024자 이하, 단추 2개·`action` `[A-Za-z0-9_-]` 1~32자·단추 제목 1~64자, `closeTags` 20개.
그리고 서비스 워커가 받는 평문이 3993바이트를 넘으면 413 이라(한글 2000자는 6000바이트) 본문을 바이트 예산 안으로 줄인다.

단추는 ntfy `view` 단추만 웹 단추로 옮긴다. note 주소와 같은 단추는 뺀다(몸통 탭이 같은 일을 한다). `http` 단추(ntfy 복구
POST — 토큰 머리를 싣는다)와 절대 주소가 아닌 단추는 싣지 않는다 — 토큰을 푸시에 싣지 않는다.

반환은 bool 이다(`notify._dispatch` 계약). 200 만 참이고 그 밖(4xx·5xx·연결 실패·설정·토큰 없음)은 거짓 — 발송처는 원장 실패
사유 칸에 글을 못 넣으므로(`notify.ERR_KEY` 는 `_dispatch` 만 쓴다) `HTTP <상태> <코드>` 는 stderr(journal) 한 줄로 남긴다.

거두기(W4, `clear`)는 대기열 `~/.watchdog/webpush-close.json` 에 표지를 두고, 쓸기 끝의 `flush` 가 상태 카드(표지 `wd.status`,
「답할 결정 N건」) 한 장을 보내며 `closeTags` 로 싣는다(이슈 #2428). 알림 없는 푸시는 서버가 받지 않아 카드가 그 자리를 채운다.
그 전에 나가는 다른 알림도 대기열을 함께 싣는다.

관측 로그(`record_event`)는 서비스 워커가 알리는 수신·탭을 `~/.watchdog/webpush-events.log` 에 JSON 한 줄씩 붙인다(W7 실측 재료).
"""
import contextlib
import datetime
import fcntl
import json
import os
import re
import sys
import urllib.parse

import wpapi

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
TAG_RE = re.compile(r"[A-Za-z0-9._:-]{1,64}")
_CTRL = re.compile(r"[\x00-\x1f]")

EVENTS_PATH = os.path.expanduser("~/.watchdog/webpush-events.log")    # env `WATCHDOG_WEBPUSH_EVENTS` 가 이긴다(부를 때 읽는다)
EVENTS_MAX = 1024 * 1024        # 넘으면 앞 절반을 버린다
EVENT_FIELDS = ("type", "eventId", "tag", "action", "closed", "maxActions")
EVENT_TYPES = ("push", "click", "open")      # open — 화면을 열 때 떠 있던 알림과 닫은 알림(webpush.js)
EVENT_TEXT_MAX = 100
EVENT_QUERY_MAX = 4096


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
    """ntfy `view` 단추 → 웹 단추 `{action: a<순번>, title, url}` 최대 2개. note 주소와 같은 단추·`http` 단추·상대 주소는 뺀다."""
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
    # 바이트 예산 — 넘으면 본문을 줄인다(코드 포인트 단위 이분 탐색, 끝에 「…」)
    limit = PAYLOAD_MAX - PAYLOAD_MARGIN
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
    out = {"notification": notification, "ttl": TTL, "urgency": _urgency(note.get("prio", 3))}
    if close:
        out["closeTags"] = close
    return out


# ── 거두기 대기열(이슈 #2406 W4) ──────────────────────────────────────────────
# 웹 푸시는 알림 없는 푸시를 받지 않는다(서버 계약) — 그래서 해소된 알림의 표지를 대기열에 두었다가 쓸기 끝의 상태 카드나
# 그보다 먼저 나가는 알림의 `closeTags` 로 싣는다. 콘솔·tick·배치가 다 이 파일을 만지므로 `fcntl.flock` 아래에서만 읽고 쓴다.
QUEUE_PATH = os.path.expanduser("~/.watchdog/webpush-close.json")     # env `WATCHDOG_WEBPUSH_QUEUE` 가 이긴다(부를 때 읽는다)
QUEUE_MAX = 100


@contextlib.contextmanager
def _queue(path=None):
    """잠근 대기열 `{"items": [표지…]}`(오래된 것이 앞). 블록 안에서 `items` 를 바꾸면 나갈 때 쓴다."""
    path = path or os.environ.get("WATCHDOG_WEBPUSH_QUEUE") or QUEUE_PATH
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
    것부터 버린다. True 가 「거둠 접수」다 — 쓸기 끝의 `flush` 나 다음 발송이 실어 간다. 설정·토큰이 없으면 이 발송처로 나간 알림도 없으니
    거둘 것이 없어 대기열을 안 만지고 True 다 — `sweep` 은 켠 거두기 함수가 모두 참이어야 `cleared_at` 을 적어, 여기서 False 를
    주면 ntfy 가 이미 거둔 행을 tick 마다 다시 쏜다."""
    if not isinstance(seq, str) or not TAG_RE.fullmatch(seq):
        return False
    c = wpapi.conf()
    if c.missing() or not wpapi.read_token(c.token_file):
        return True
    with _queue(path) as q:
        if seq not in q["items"]:
            q["items"] = (q["items"] + [seq])[-QUEUE_MAX:]
    return True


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


def _pending():
    """밀어 두지 않은 열린 결정 수 — 첫 화면 타일과 같은 수."""
    import tracker
    conn = tracker.connect()
    try:
        return tracker.pending_decision_total(conn)
    finally:
        conn.close()


def flush():
    """대기열에 거둘 표지가 있으면 상태 카드 한 장을 보내 지금 거둔다(이슈 #2428) — `retract.sweep` 이 끝에 한 번 부른다.

    카드는 고정 표지라 다시 보내면 앞 카드를 바꾼다(소리 없음 — `web/sw.js`). 한 번에 20개까지 싣고 남은 것은 다음 쓸기가
    싣는다. 실패하면 대기열이 남는다."""
    c = wpapi.conf()
    if c.missing() or not wpapi.read_token(c.token_file) or not _close_tags():
        return
    import config
    n = _pending()
    send({"title": f"답할 결정 {n}건" if n else "답할 결정 없음", "body": "처리된 알림을 치웠습니다",
          "url": f"{config.OPS_SVC_BASE.rstrip('/')}/decisions", "prio": 3, "seq": STATUS_TAG}, c)


clear.flush = flush


RESOLVED_MAX = 100
_SEQ_RE = re.compile(r"n(\d{1,18})")


def resolved_tags(tags):
    """떠 있는 알림 표지 가운데 원장에서 이미 거둔(`notification.cleared_at` 이 찬) 것 — 앱을 열 때 화면이 닫는다. 원장만 읽는다.
    상태 카드는 답할 결정이 없을 때만 돌려준다."""
    import tracker
    status = [STATUS_TAG] if STATUS_TAG in tags and not _pending() else []
    ids = []
    for t in tags[:RESOLVED_MAX]:
        m = _SEQ_RE.fullmatch(t) if isinstance(t, str) else None
        if m:
            ids.append(int(m.group(1)))
    if not ids:
        return status
    conn = tracker.connect()
    try:
        marks = ",".join("?" * len(ids))
        got = {r[0] for r in conn.execute(
            f"SELECT id FROM notification WHERE cleared_at IS NOT NULL AND id IN ({marks})", ids)}
    finally:
        conn.close()
    return [f"n{i}" for i in ids if i in got] + status


def send(note, c=None):
    """note 한 건 발송 → `{ok, status, code, eventId, candidateCount}`. 성공일 때만 실은 거둘 표지를 지운다.
    새 결정 알림은 떠 있는 상태 카드도 닫는다 — 카드의 건수가 그 순간 낡는다."""
    c = c or wpapi.conf()
    tags = [] if c.missing() else _close_tags()      # 설정이 없으면 대기열 파일도 안 만진다
    if note.get("kind") == "decision":
        tags = [STATUS_TAG] + tags[:MAX_CLOSE - 1]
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


def send_note(note):
    """알림 발송처 `webpush` — `notify._dispatch` 가 부른다. 서버가 받았고 받을 기기가 있으면 True.

    서버는 산 구독이 없어도 200 과 `candidateCount` 0 을 준다. 그것을 「보냈다」로 치면 ntfy 가 죽었을 때 아무도 못 본 결정에
    알림 시각이 찍혀 기본값으로 확정된다 — 그래서 0대는 False 다."""
    r = send(note)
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
    path = path or os.environ.get("WATCHDOG_WEBPUSH_EVENTS") or EVENTS_PATH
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
