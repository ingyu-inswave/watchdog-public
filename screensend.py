"""screensend — 「화면 보내기」 창이 보낼 곳을 고르려고 읽는 목록(이슈 #20110, 결정 14·15·17~20·22·43·51).

창(`web/screensend.js`)이 열릴 때 `GET /screensend/dests` 로 한 번 받는다. 보낼 곳은 넷이다 — 열린 기술지원 이슈의 세션
(`field:<번호>`), 지금 보는 이슈의 세션(`here:<번호>`), 새 이슈(`new`), 팀원이면 관제소 담당자(`keeper`). 열린 조수(이슈 #20111
결정 56)는 기술지원과 같은 열쇠(`field:<번호>`)에 `sec` 표식을 단 줄로 목록 첫 줄에 선다 — 보내는 길은 같은 세션 대화이고, 창은 표식으로
그 줄만 따로 그린다(이름은 `name` 의 `secretary_ledger.NAME`). 보내는 길은 새로 안 만든다. 창이 이미 있는 두 길
(`POST /issues/<번호>/sessionchat`, `POST /issues/new`)로 보내므로 **이 모듈은 DB 에 행을 쓰지 않는다** — 읽기만 한다.

세션 id 는 이슈 화면의 세션 대화와 같은 함수(`sessionchat.issue_sids`·`live_sid`)로 푼다. 보내기(`_check_sid`)가 같은
함수로 이 이슈의 세션인지 재므로, 여기서 고른 `sid` 를 보내기가 거절하는 일이 없다. 대화 행·세션 행은 이슈마다 따로 읽지
않고 한 번에 읽는다.

기본값은 ① 이 기능으로 마지막에 보낸 기술지원이나 조수 ② 열린 조수 ③ 관제소 저장소의 기술지원 가운데 마지막 글이 가장 새것 ④ 새 이슈다.
관제소 저장소를 등록하지 않은 콘솔(`config.SELF_REPO[0]` 이 빈 값, 팀원의 보통 꼴)에서는 ①·② 가 없으면 `None` 이다 — 새 이슈가 그 콘솔의 제품 저장소에 서고
세션까지 뜨므로 사람이 고른 때만 만든다.

팀 설정에 관제소 담당자가 있으면(`keeper`) 그 사람의 콘솔이 아닌 모든 팀 콘솔에서 기본값은 늘 `keeper` 다 — 관제소를 고칠 수 있는 사람에게
가고, 마지막에 보낸 곳을 기억하지 않는다(결정 43).

「마지막으로 보낸 곳」(기본값 ①)은 따로 저장하지 않는다 — 대화 행의 글머리 `HEAD` 가 기억이다(결정 15).
"""
import datetime

import config
import defaults
import fieldstart
import repos
import secretary_ledger
import sessionchat
import teamrange
import teamsync
import tracker

HEAD = "[화면 보내기]"
KEEPER_KEY = "team.srv.team.console_keeper"      # 팀 설정 `team.console_keeper` 의 사본(`teamapply.apply_setting`)
PROJECT = tracker.SCREEN_SEND_PROJECT      # 담당자에게 보낸 요청이 묶이는 팀 프로젝트(결정 47)
QUOTE_MIN = 10        # 이 글자 수 미만의 글(「1.」 같은 답)은 인용하지 않는다 — 경험값, 근거 없음(결정 17)
QUOTE_MAX = 80
_SPACE = " \t\r\n"


def _marks(n):
    return ",".join("?" * n)


def _int(v):
    """양의 정수 번호 또는 None — 문자열·음수·넘치는 수는 None."""
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if 0 < n < 2 ** 62 and not isinstance(v, bool) else None


def _at(raw, now):
    """대화 행 시각(`tracker._now()` 꼴) → 오늘은 `17:36`, 다른 날은 `12-07 17:31`, 못 읽으면 빈 글(결정 18)."""
    try:
        t = datetime.datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return ""
    return t.strftime("%H:%M") if t.date() == now.date() else t.strftime("%m-%d %H:%M")


def _own(text):
    """고쳐 쓴 글의 대신 줄(「… 대신 이 글을 따른다.」, 이슈 #20705)을 뗀 글 — 한 줄로 보일 때는 사람이 쓴 글이다. 말풍선에는 남는다."""
    import sentact                 # 늦은 import — 모듈 머리의 의존을 늘리지 않는다
    return sentact.split_swap(text or "")[1]


def _body(text):
    """대신 줄과 글머리 `HEAD` 를 뗀 글."""
    t = _own(text).strip(_SPACE)
    return t[len(HEAD):].strip(_SPACE) if t.startswith(HEAD) else t


def bare(text):
    """마지막 글 한 줄(「나: …」)에 보일 글 — 대신 줄과 화면 보내기·화면 마킹의 글머리를 뗀다. 그 자리는 좁고, 어느 길로 보냈는지는 대화
    면의 말풍선 머리가 말한다."""
    text = _own(text)
    t = text.strip(_SPACE)
    for head in (HEAD, sessionchat.MARK_HEAD):
        if t.startswith(head):
            return t[len(head):].strip(_SPACE)
    return text


def _quote(text):
    """인용 — 글머리를 뗀 글의 첫 줄 80자."""
    for line in _body(text).splitlines():
        if line.strip(_SPACE):
            return line.strip(_SPACE)[:QUOTE_MAX]
    return ""


def launch_now(conn):
    """새 이슈를 지금 띄우면 실제로 쓸 (model, effort) — 저장값이 아니라 발사가 거치는 길(`issues.launch_opts_default`,
    `driver.launch_values`)을 그대로 탄다. 켜지 않은 구동기의 저장값은 안 뜬다."""
    import driver
    import issues
    opts = issues.launch_opts_default(conn)
    return driver.launch_values(opts["model"], opts["effort"])


def _launch_text(conn):
    """새 이슈를 띄울 때의 모델·effort 한 줄(`opus · high`) — 설정의 띄우기 기본값."""
    model, effort = launch_now(conn)
    return model if effort in ("", "-") else f"{model} · {effort}"


def _field_rows(conn):
    """열린 기술지원 이슈 행(새것부터) — 태그 판정은 `fieldstart.is_field` 한 곳이다."""
    return [r for r in conn.execute(
        "SELECT id, title, tags FROM issue_task WHERE state<>'done' AND tags LIKE ? ORDER BY id DESC",
        ("%" + fieldstart.FIELD_TAG + "%",)) if fieldstart.is_field(r)]


def _secretary_row(conn):
    """받는 곳 첫 줄의 조수 이슈 행(결정 56), 없으면 None — 조수가 저장소마다 서면 「전체」의 조수(관제소 조수, 없으면 최근 사람 글이
    있는 조수)다. 고르기는 `secretary_board.home_row` 한 곳이다(볼 것은 세지 않는다, 이슈 #20243)."""
    import secretary  # 함수 안 — secretary 는 issues·ui 를 거쳐 이 모듈을 싣는 모듈들을 싣는다
    import secretary_board
    return secretary_board.home_row(conn, secretary.open_all(conn))


def _sessions(conn, ids):
    """{이슈 번호: 세션 행들(새것부터, `tracker.sessions_for` 와 같은 차례)} — 한 번에 읽는다."""
    out = {}
    for r in conn.execute(f"SELECT * FROM issue_session WHERE issue_id IN ({_marks(len(ids))})"
                          " ORDER BY created DESC, id DESC", ids):
        out.setdefault(r["issue_id"], []).append(dict(r))
    return out


def _chats(conn, ids):
    """→ ({번호: 마지막 보낸 글 시각}, {번호: 10자 이상인 마지막 글}). 못 간·거둔 행과 보내기 전 행(이슈 #20289)은 안 본다. 질의는 이슈 수와 무관하게 둘이다."""
    q = _marks(len(ids))
    live = f"issue_id IN ({q}) AND {tracker.CHAT_MINE} AND state NOT IN ('failed','withdrawn')"
    last = {i: c for i, c in conn.execute(
        f"SELECT issue_id, created FROM issue_session_chat WHERE id IN"
        f" (SELECT MAX(id) FROM issue_session_chat WHERE {live} GROUP BY issue_id)", ids)}
    n = len(HEAD)
    # 글머리를 뗀 글이 QUOTE_MIN 이상인 것만 — `_body` 와 같은 규칙을 SQL 로
    stripped = f"trim(CASE WHEN substr(text,1,{n})=? THEN substr(text,{n + 1}) ELSE text END, ' ' || char(9,10,13))"
    quote = {i: t for i, t in conn.execute(
        f"SELECT issue_id, text FROM issue_session_chat WHERE id IN"
        f" (SELECT MAX(id) FROM issue_session_chat WHERE {live} AND length({stripped})>=? GROUP BY issue_id)",
        [*ids, HEAD, QUOTE_MIN])}
    return last, quote


def _last_sent(conn, ids):
    """`ids`(지금 보낼 수 있는 기술지원) 가운데 글머리 달린 마지막 행의 이슈 번호, 없으면 None — 기본값 ①(결정 15).
    못 간·거둔 행과 보내기 전 행(이슈 #20289)은 기억에 안 든다."""
    n = len(HEAD)
    r = conn.execute(
        f"SELECT issue_id FROM issue_session_chat WHERE issue_id IN ({_marks(len(ids))})"
        f" AND {tracker.CHAT_NOT_PRE} AND state NOT IN ('failed','withdrawn') AND substr(text,1,{n})=? ORDER BY id DESC LIMIT 1",
        [*ids, HEAD]).fetchone()
    return r[0] if r else None


def _here(conn, here, agents):
    """지금 보는 이슈 줄 — 산 세션이 있는 기술지원 아닌 이슈일 때만, 아니면 None(결정 20·22)."""
    iid = _int(here)
    if iid is None:
        return None
    row = tracker.get(conn, iid)
    if row is None or fieldstart.is_field(row):
        return None
    sid = sessionchat.live_sid(tracker.sessions_for(conn, iid), agents)
    if not sid:
        return None
    return {"iid": iid, "title": row.get("title") or "", "sid": sid, "team": teamrange.is_team_id(conn, "issue", iid)}


def keeper(conn):
    """관제소 담당자의 아이디 — 팀원의 개선 요청을 맡는 사람. 정하지 않았거나(옛 서버는 키가 없다) 팀에 안 들어왔거나 떠난 콘솔이거나,
    지금 켜진 사람이 아니거나, 나 자신이면 빈 글(결정 51). 서버는 사람을 끄거나 지워도 설정을 안 비우므로 여기서 사람 사본과 대조한다.
    대소문자만 바뀐 아이디는 사본에 옛 꼴의 행이 남아 나중에 온 행을 본다."""
    login = tracker.setting_get(conn, KEEPER_KEY, "")
    me = teamsync.login(conn)
    if not login or not me or not teamrange.joined(conn) or teamsync.is_left(conn):
        return ""                                                # 내가 누군지 모르면 담당자 자신의 콘솔인지도 모른다
    r = conn.execute("SELECT login, disabled FROM team_person WHERE login=? COLLATE NOCASE"
                     " ORDER BY updated DESC, rowid DESC LIMIT 1", (login,)).fetchone()
    if r is None or r[1] or r[0].lower() == me.lower():
        return ""
    return r[0]


def dests(conn, *, agents, here=None, now=None):
    """보낼 곳 목록(JSON 으로 나가는 사전). `agents` 는 살아 있는 세션 `{bg id: 행}`, 못 물어봤으면 None — 그래도 세션 행에
    `claude_sid` 가 있는 이슈는 오른다. `here` 는 창이 열린 화면의 이슈 번호, `now` 는 시험용 지금(datetime 이나 초)."""
    if now is None:
        now = datetime.datetime.now()
    elif not isinstance(now, datetime.datetime):
        now = datetime.datetime.fromtimestamp(now)
    sec = _secretary_row(conn)
    sec_id = sec["id"] if sec else None
    rows = ([sec] if sec else []) + [r for r in _field_rows(conn) if r["id"] != sec_id]     # 조수 줄이 앞
    ids = [r["id"] for r in rows]
    fields, last, quote = [], {}, {}
    if ids:
        sess = _sessions(conn, ids)
        last, quote = _chats(conn, ids)
        for r in rows:
            iid = r["id"]
            mine = sess.get(iid, [])
            sids = sessionchat.issue_sids(mine, agents)
            if not sids:                       # 받는 세션 없이는 못 보낸다(결정 19) — `_check_sid` 와 같은 잣대
                continue
            m = fieldstart._TITLE_RE.fullmatch(r["title"] or "")
            name = secretary_ledger.NAME if iid == sec_id else m.group(1) if m else (r["title"] or "")
            fields.append({"iid": iid, "name": name,
                           "repo": repos.repo_key_for(conn, iid),
                           "sid": sessionchat.live_sid(mine, agents) or sids[0][0],
                           "last": _at(last.get(iid), now) if iid in last else "",
                           "quote": _quote(quote[iid]) if iid in quote else "",
                           "team": teamrange.is_team_id(conn, "issue", iid), "sec": iid == sec_id, "_at": last.get(iid) or ""})
        # 마지막으로 보낸 때가 새것부터, 보낸 글이 없는 것은 뒤(같으면 번호가 큰 것)
        fields.sort(key=lambda f: (f["iid"] == sec_id, f["_at"] != "", f["_at"], f["iid"]), reverse=True)   # 조수는 늘 첫 줄
    has_sec = bool(fields) and fields[0]["iid"] == sec_id
    own = config.SELF_REPO[0]
    default = "new" if own else None                             # ④ 관제소 저장소가 없으면 사람이 고른다
    # ① 마지막으로 이 기능으로 보낸 곳 — 지금 보낼 수 있는(`fields` 에 든) 것 가운데서만 고른다
    sent = _last_sent(conn, [f["iid"] for f in fields]) if fields else None
    if sent is not None:
        default = f"field:{sent}"
    elif has_sec:                                                # ② 열린 조수(결정 56) — 관제소 저장소가 없는 콘솔에서도
        default = f"field:{sec_id}"
    elif own:                                                    # ③ 관제소 저장소 기술지원 가운데 마지막 글이 가장 새것
        pick = next((f for f in fields if f["repo"] == own), None)
        if pick is not None:
            default = f"field:{pick['iid']}"
    to = keeper(conn)
    if to:                                                       # 담당자가 있으면 늘 담당자(결정 43)
        default = "keeper"
    repo = own or ""                                             # 관제소 저장소를 모르면 받은 요청은 「안 정함」(이슈 #20179 판 2)
    for f in fields:
        del f["_at"]
    on = _here(conn, here, agents)
    if on is not None and any(f["iid"] == on["iid"] for f in fields):
        on = None                                                # 목록에 이미 선 줄(조수)은 「지금 보는 이슈」로 또 세우지 않는다
    return {"fields": fields, "here": on, "default": default, "keeper": to, "repo": repo,
            "new_team": teamsync.judge(conn, f"{repos.REPO_TAG_PREFIX}{repo}" if repo else "", [], None),
            "launch": _launch_text(conn)}
