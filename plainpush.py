"""plainpush — 대화(이슈 #20544)의 폰 알림. 판단 39, 설계서 3절 「폰 알림」.

나가는 것은 셋이고 모두 `notify.emit_detail` 의 갈래(`lane=`)로 간다 — 새 설정 키는 없다(끄기는 `notify.lane.*`, 결과만 끄는 것은 `chat.answer_push`).

- **답 필요**(`ask`): 물음이나 질문 카드로 턴이 끝나 사람을 기다린다(`plain_chat.turn='wait'`).
- **이상**(`alert`): 세션을 못 띄웠다(`fail_kind`).
- **결과**(`result`): 답이 왔는데 아무 기기에서도 그 대화를 안 보고 있다(`viewing.seen`, 읽은 표시와 보관도 본다).

한 대화는 한 장이다 — 셋 모두 표지가 `wd.chat.<번호>` 라 새 알림이 앞 알림을 폰에서 바꿔 쓴다(`notify.emit_detail(slot=)`). 세션 목록은 최대 75초
낡을 수 있어(`plainlist.AGENT_LAG_S`) 물음으로 끝난 턴이 먼저 「새 답」으로 보일 수 있다. 그래서 결과는 답이 끝난 지 `AGENT_LAG_S` 가 지나고
세션 목록이 그보다 새로워질 때까지(길어야 `HOLD_MAX_S`) 기다리고, 그래도 물음이 뒤따르면 같은 표지라 뒤의 알림이 바꾼다. 세션 목록을 아예 모르면
(`agents=None`) 결과는 한도 없이 기다린다 — 물음인지 모르고 보내면 소리 없는 「결과」가 물음보다 먼저 간다. 그래서 보낼 결과가 있고 목록이 없거나
그 턴이 끝난 때보다 낡았을 때만 부른 쪽이 준 `fetch` 로 새 목록을 묻는다(보낼 것이 없으면 아무것도 안 묻는다).

**같은 일은 한 번만.** `plain_chat.pushed_at` 에 알린 사건(`done@<턴 끝>`·`wait@<턴 끝>`·`fail:<종류>`)을 적는다. 알리기 전에 그 칸을 사건으로
바꿔 쥐고(`UPDATE … WHERE pushed_at=<옛 값>`) 쥔 쪽만 보낸다 — 콘솔 고리와 감시 점검이 함께 돌아도 한 번이다. 결과를 보고 있어서, 읽어서,
결과를 껐어서 안 보낸 것도 알린 것으로 적는다 — 나중에 떠나거나 설정을 켜도 지난 답이 뒤늦게 울리지 않는다. 물음은 다르다 — 보는 동안 온 물음은
쥐지 않고 기다려, 답 없이 떠난 뒤 한 번 간다(물어 놓고 떠난 사람에게, 판단 39). 발송이 실패하면 쥔 열쇠를 돌려놓아 다음 회차에 다시 보내되
`RETRY_MAX` 번까지만이고, 30분 지난 결과는 포기한다(발송처가 없는 자리에서 15초마다 원장 행과 로그가 쌓이지 않게).

보내지 않는 것: 이슈가 된 대화(이슈 목록이 센다 — 판단 42), 사람이 멈춘 턴, 일하는 중, 「여유가 돌아오면 보내기」 기다림(그 글이 시작한 일의 답은 결과로 간다).
열린 결정과 권한 요청이 있는 물음은 그 알림이 따로 가므로 안 보낸다(`permask`·`batch.push_new_decision`).
사람 터미널에 켜져 있는 세션의 답과 물음도 안 보낸다 — 사람이 그 앞에 앉아 있다(판 2, `_at_terminal`). 마지막 사람 글이 관제소에서 간 것이면
보낸다. 안 보낸 것은 알린 것으로 적는다 — 나중에 터미널을 닫아도 지난 답이 뒤늦게 울리지 않는다."""
import datetime as dt
import sys

import config
import notify
import plainchat
import plainlist
import plainoutside
import sessguard
import tracker
import transcript
import viewing

RETRY_MAX = 3                # 발송이 안 될 때 한 사건을 두드리는 가장 많은 횟수(원장 행과 로그가 끝없이 쌓이지 않게)
RESULT_RETRY_S = 1800        # 결과는 끝난 지 이 초가 지나면 발송이 실패해도 다시 안 보낸다 — 낡은 답이 뒤늦게 울리는 쪽이 더 나쁘다
HOLD_MAX_S = 120             # 답이 끝난 뒤 세션 목록이 새로워지기를 기다리는 가장 긴 시간(목록이 늦는 한도 75초에 여유)
LANE_PRIO = {"ask": 4, "alert": 3, "result": 3}
LANE_TAG = {"ask": "speech_balloon", "alert": "warning", "result": "white_check_mark"}
WHAT = {"ask": "답을 기다린다", "alert": "세션을 못 띄웠다", "result": "답이 왔다"}
FAIL_WORD = {"trust": "폴더를 바꿔야 뜬다", "glitch": "세션이 제때 안 떴다"}
SECRET_WHAT = {"ask": "물음이 있다", "alert": "세션을 못 띄웠다", "result": "답이 왔다"}   # 본문에 비밀값이 걸리면 글 없이 이것만 싣는다
# 세션 목록을 못 읽으면 이 시간 동안 다시 묻지 않는다. 묻는 길(`claude agents`)이 죽어 있으면 한 번에 길게는 15초를 먹는데, 이 고리는 15초마다
# 돌고 다른 일(`work.run_queued`·`tempsec.sweep`)과 한 스레드라 매 회차 물으면 그 일들이 늦는다. 막이라 설정으로 빼지 않는다.
ROSTER_RETRY_S = 300
_tries = {}                  # (대화 번호, 사건 열쇠) → 발송이 실패한 횟수. 이 프로세스 안에서만 센다
_roster = {"failed_at": None, "logged": False}   # 세션 목록을 마지막으로 못 읽은 때(`now` 꼴), 이 실패가 이어지는 동안 로그를 적었나


def slot(iid):
    """한 대화의 폰 알림 표지 — 결과·물음·이상이 같은 장이다."""
    return f"wd.chat.{int(iid)}"


def url(iid):
    return f"{config.OPS_SVC_BASE.rstrip('/')}{plainchat.PATH}/{int(iid)}"


def _event(row):
    """`(갈래, 사건 열쇠)` 또는 None — 이 대화가 지금 알릴 일."""
    if row["fail_kind"]:
        return "alert", f"fail:{row['fail_kind']}"
    if row["turn"] == "wait":
        return "ask", f"wait@{row['turn_at']}"
    if row["turn"] == "done":
        return "result", f"done@{row['turn_at']}"
    return None


def _held(row, now, agents, agents_at):
    """결과를 더 기다릴까 — 물음으로 끝난 턴이 아직 「새 답」으로 보일 수 있는 동안이다. 세션 목록의 「막힘」은 기록이 `plainlist.AGENT_LAG_S`
    조용해진 뒤에야 믿고(그 전 목록은 앞 턴의 말이다), 목록이 답이 끝난 때보다 낡았어도 모른다. 둘 중 하나여도 끝난 지 `HOLD_MAX_S` 가 지나면
    더 안 기다린다. `agents_at`(목록을 모은 epoch 초)이 None 이면 방금 모은 목록이다. 목록을 아예 모르면(`agents` None) 끝난 지 얼마든
    기다린다 — 물음인지 가를 길이 없다."""
    if agents is None:
        return True
    end = plainchat._parse(row["turn_at"])
    if end is None:
        return False
    waited = (now - end).total_seconds()
    if waited >= HOLD_MAX_S:
        return False
    return waited < plainlist.AGENT_LAG_S or (agents_at is not None and agents_at < end.timestamp())


TYPED_BYTES = 4 * 1024 * 1024    # 「터미널에서 친 마지막 글」을 찾으려고 읽는 꼬리 — 도구 줄이 길면 목록이 읽는 256KB 밖에 있다


def _at_terminal(conn, iid):
    """사람이 터미널에 앉아 보고 있는 대화인가 — 마지막 세션이 사람 터미널에 켜져 있고 마지막 사람 글도 거기서 친 것이다. 등록부를 못
    읽으면 아니라고 한다(알림이 한 번 더 가는 쪽이 덜 나쁘다)."""
    s = conn.execute("SELECT claude_sid FROM issue_session WHERE issue_id=? AND origin<>'commit' ORDER BY created DESC, id DESC LIMIT 1",
                     (int(iid),)).fetchone()
    sid = s[0] if s else ""
    try:
        if not sid or not any(r["sid"] == sid and sessguard.in_terminal(r) for r in sessguard.registry_rows()):
            return False
    except sessguard.RegistryError:
        return False
    sent = conn.execute(f"SELECT MAX(created) FROM issue_session_chat WHERE issue_id=? AND sid=? AND {tracker.CHAT_NOT_PRE}",
                        (int(iid), sid)).fetchone()[0]
    if not sent:
        return True
    path = transcript.path_sure(sid)
    rows = transcript.tail_rows(path, TYPED_BYTES) if path else []
    typed = next((r.get("timestamp") for r in reversed(rows) if plainoutside._human(r)), None)
    if typed is None:                    # 그 꼬리에 친 글이 없다 — 꼬리가 시작한 뒤에 보낸 글이면 그것이 마지막이다
        typed = next((r.get("timestamp") for r in rows if r.get("timestamp")), None)
    at, put = transcript._epoch(typed), transcript._local_epoch(sent)
    return at is not None and put is not None and at > put


def _claim(conn, iid, old, new):
    """`pushed_at` 을 `old` → `new` 로 바꾼 쪽이 이 일을 알린다."""
    cur = conn.execute("UPDATE plain_chat SET pushed_at=? WHERE issue_id=? AND pushed_at=?", (new, iid, old))
    conn.commit()
    return cur.rowcount == 1


def _has_secret(text):
    """글에 비밀값이 걸리나 — 대화 이름과 같은 규칙(`plainchat._rules`)이다. 규칙을 못 읽으면 걸린 것으로 친다(글을 싣지 않는 쪽이 안전하다)."""
    try:
        return any(rx.search(text) for _name, rx in plainchat._rules())
    except Exception as e:  # noqa: BLE001
        print(f"[plainpush] 비밀값 규칙을 못 읽어 알림에 글을 싣지 않는다: {type(e).__name__}", file=sys.stderr)
        return True


def _text(row, lane):
    """(본문, 요지) — 요지는 답의 첫 줄이거나 못 띄운 까닭이다. 비밀값이 걸린 글은 싣지 않고 한마디로만 알린다."""
    if lane == "alert":
        gist = row["fail_text"] or FAIL_WORD.get(row["fail_kind"], WHAT[lane])
        text, body = gist, gist
    else:
        text = " ".join(str(row["last_text"] or "").split())
        body, gist = text[:300], text or WHAT[lane]
    if text and _has_secret(text):
        return SECRET_WHAT[lane], SECRET_WHAT[lane]
    return body, gist


def _send(conn, row, lane, key, now):
    iid = row["issue_id"]
    body, gist = _text(row, lane)
    return notify.emit_detail(
        "other", row["title"], body=body, url=url(iid), prio=LANE_PRIO[lane], issue_id=iid, tags=[LANE_TAG[lane]],
        lane=lane, about=row["title"], gist=gist, slot=slot(iid), dedup=f"plainchat:{iid}:{key}", dedup_sent_only=True,
        burst=False, backoff=False, now=now.isoformat(timespec="seconds"), conn=conn)


def _one(conn, row, asks, now, agents, agents_at, answer_on, blind=False):
    """한 대화 → 알림을 보냈나. 안 보내는 까닭이 이 사건을 지나간 것으로 칠 만하면 적어 두고(`_claim`), 기다릴 일이면 적지 않는다."""
    ev = _event(row)
    old = row["pushed_at"]
    if ev is None:
        if old.startswith("fail:"):      # 못 띄움이 풀렸다 — 다음에 또 막히면 새 일이다
            _claim(conn, row["issue_id"], old, "")
        return False
    lane, key = ev
    if old == key:
        return False
    iid = row["issue_id"]
    if lane == "ask" and iid in asks:                       # 결정·권한 요청의 알림이 따로 간다
        return False
    if _dropped(row, now, blind):                           # 목록을 모르는 채로 너무 오래 못 나갔다 — 지나간 것으로 쥐고 안 보낸다
        _claim(conn, iid, old, key)
        return False
    if lane == "result" and _held(row, now, agents, agents_at):
        return False
    if lane != "alert" and _at_terminal(conn, iid):
        _claim(conn, iid, old, key)
        return False
    viewed = viewing.seen(iid, now=now.timestamp())
    if viewed and lane == "ask":                            # 보는 동안 온 물음은 쓴 것이 아니다 — 답 없이 떠나면 한 번 간다
        return False
    if not _claim(conn, iid, old, key):
        return False
    if viewed or (lane == "result" and (row["archived_at"] or row["read_at"] >= row["turn_at"] or not answer_on)):
        return False
    sent, why = _send(conn, row, lane, key, now)
    if sent:
        _tries.pop((iid, key), None)
        return True
    if why:                                                 # 일부러 안 보냈다(꺼짐·조용·같은 일) — 쓴 것으로 둔다
        _tries.pop((iid, key), None)
        return False
    n = _tries[(iid, key)] = _tries.get((iid, key), 0) + 1
    if n == 1:
        print(f"[plainpush] 대화 {iid} {lane} 알림 발송 실패", file=sys.stderr)
    end = plainchat._parse(row["turn_at"])
    old_result = lane == "result" and end is not None and (now - end).total_seconds() > RESULT_RETRY_S
    if n < RETRY_MAX and not old_result:
        _claim(conn, iid, key, old)                         # 열쇠를 돌려놓아 다음 회차에 다시 보낸다
    else:
        _tries.pop((iid, key), None)                        # 포기했다 — 센 값을 남기지 않는다
    return False


def _dropped(row, now, blind):
    """목록을 모르는 채로(`blind`) 끝난 지 `RESULT_RETRY_S` 가 넘도록 못 나간 결과인가 — 버린다. 낡은 답이 몇 시간 뒤 목록이 돌아온 때
    울리는 쪽이 더 나쁘다(발송 실패의 포기와 같은 한도)."""
    ev = _event(row)
    if not blind or ev is None or ev[0] != "result":
        return False
    end = plainchat._parse(row["turn_at"])
    return end is not None and (now - end).total_seconds() > RESULT_RETRY_S


def _roster_cooling(now):
    """세션 목록을 못 읽은 지 `ROSTER_RETRY_S` 가 안 지났나 — 아직이면 다시 묻지 않는다."""
    at = _roster["failed_at"]
    return at is not None and 0 <= (now - at).total_seconds() < ROSTER_RETRY_S


def _wants_roster(row, agents, agents_at):
    """이 대화의 결과가 세션 목록을 기다리나 — 보낼 결과가 있고 목록이 없거나 그 턴이 끝난 때보다 낡았다. 묵은 결과도 물어 본다 —
    물음이었다면 「답 필요」로 가야 하고, 그래도 결과면 `_one` 이 버린다."""
    ev = _event(row)
    if ev is None or ev[0] != "result" or row["pushed_at"] == ev[1]:
        return False
    if agents is None:
        return True
    end = plainchat._parse(row["turn_at"])
    return end is not None and agents_at is not None and agents_at < end.timestamp()


def _load(conn):
    rows = [r for r in plainlist._rows(conn, 0) if r["kind"] == tracker.CHAT_KIND]
    # 머지 실패는 뺀다 — 목록엔 「나를 기다림」이어도 그 알림은 따로 안 가므로, 물음으로 끝난 턴은 「답 필요」가 나가야 한다
    asks = plainlist._asks(conn, plainlist._sessions(conn), merge=False) if any(r["turn"] == "wait" for r in rows) else {}
    return rows, asks


def check(conn, *, agents, agents_at=None, now=None, fetch=None):
    """기록이 새로워진 대화를 다시 읽고(`plainlist.refresh`) 알릴 일을 알린다 → 알린 대화 번호들. `agents` 는 산 세션 목록(못 읽었으면 None),
    `agents_at` 은 그 목록을 모은 epoch 초(방금 모았으면 None). `fetch` 는 새 목록을 묻는 길(없으면 못 묻는다) — 보낼 결과가 목록을 기다릴 때만
    한 번 부르고, 목록으로 다시 읽는다(물음이면 결과가 아니라 「답 필요」로 간다). 못 물으면 목록 없이 간다(그때 결과는 안 나간다).
    대화 하나가 터져도 나머지와 부른 쪽은 계속 간다."""
    now = now or dt.datetime.now()
    try:
        plainlist.refresh(conn, agents=agents, now=now)
    except Exception as e:  # noqa: BLE001 — 다시 읽기가 깨져도 담아 둔 턴으로 알릴 수 있다
        print(f"[plainpush] 대화 기록을 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr)
    out = []
    blind = agents is None                  # 처음부터 목록을 몰랐다 — 이 고리가 새로 물어 알게 돼도 묵은 결과는 버린다
    try:
        rows, asks = _load(conn)
        if fetch is not None and not _roster_cooling(now) and any(_wants_roster(r, agents, agents_at) for r in rows):
            try:
                got = fetch()
            except Exception as e:  # noqa: BLE001 — 목록을 못 물어도 물음·못 띄움은 간다
                _roster["failed_at"] = now
                if not _roster["logged"]:                   # 실패가 이어지는 동안 한 줄만 — 15초 고리가 하루 수천 줄을 쌓지 않게
                    _roster["logged"] = True
                    print(f"[plainpush] 세션 목록을 못 물었다: {type(e).__name__}: {e}", file=sys.stderr)
            else:
                _roster.update(failed_at=None, logged=False)
                agents, agents_at = got, None
                try:
                    plainlist.refresh(conn, agents=agents, now=now)
                    rows, asks = _load(conn)
                except Exception as e:  # noqa: BLE001
                    print(f"[plainpush] 목록으로 대화를 다시 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr)
        answer_on = plainchat.answer_push(conn)
    except Exception as e:  # noqa: BLE001
        print(f"[plainpush] 대화 목록을 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr)
        return out
    for row in rows:
        try:
            if _one(conn, row, asks, now, agents, agents_at, answer_on, blind):
                out.append(row["issue_id"])
        except Exception as e:  # noqa: BLE001
            print(f"[plainpush] 대화 {row['issue_id']} 알림 실패: {type(e).__name__}: {e}", file=sys.stderr)
    return out
