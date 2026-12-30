"""팀원 요청 사본 표(`team_ask`) 읽기(이슈 #20494 판 2) — 요청인지는 이슈 출처 글이 아니라 이 표의 행으로 안다(M-4).

서버 일지의 `ask` 줄이 `teamapply.apply_ask` 로 이 표를 채운다. 합류하지 않은 DB 와 옛 사본에는 표가 없어 모든 읽기가 「요청 아님」으로
떨어진다. 표준 라이브러리만 쓰고 `tracker` 를 싣지 않는다(tracker 가 이 모듈을 싣는다)."""
import datetime
import json

import onelook

JSON_COLS = ("items", "viewers", "files")


def has_table(conn):
    """이 DB 에 `team_ask` 표가 있나 — 합류하지 않았거나 옛 사본이면 거짓."""
    return onelook.once("has_team_ask", lambda: conn.execute(          # 상세 화면 하나가 열네 번 묻는다(이슈 #20862)
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='team_ask'").fetchone() is not None)


def _loads(text):
    try:
        got = json.loads(text or "[]")
    except ValueError:
        return []
    return got if isinstance(got, list) else []


def row(conn, iid):
    """이슈 `iid` 의 요청 사본 한 줄을 dict 로(JSON 칸 `items`·`viewers`·`files` 는 풀어서), 요청이 아니면 None."""
    if not has_table(conn):
        return None
    cur = conn.execute("SELECT * FROM team_ask WHERE issue_id=?", (int(iid),))
    r = cur.fetchone()
    if r is None:
        return None
    out = dict(zip([d[0] for d in cur.description], tuple(r)))     # row_factory 가 무엇이든 같은 꼴
    for col in JSON_COLS:
        out[col] = _loads(out.get(col))
    return out


def me(conn):
    """이 콘솔 사람의 팀 로그인(`team.login`) — 합류하지 않았으면 빈 글."""
    r = conn.execute("SELECT value FROM setting WHERE key='team.login'").fetchone()
    return (r[0] or "") if r is not None else ""


def other_writer(row, me):
    """로그 행 `row` 를 쓴 **다른** 팀원의 로그인 — 내(`me`) 줄이거나 쓴 사람을 모르는 줄(개인 이슈, 아직 서버에 안 간 내 줄)이면 빈 글.
    쓴 사람은 글이 아니라 서버가 준 칸(`issue_log.by_login`)에서 읽는다(이슈 #20519)."""
    by = row["by_login"] or ""
    return by if by.casefold() != (me or "").casefold() else ""


# ── 알림·기한·열린 결정 셈(이슈 #20494 판 2 Task 3) ─────────────────────────────

SOON_S = 3600          # 받은 사람에게 「곧 기한」을 알리는 남은 시간(초) — 안전 막이라 설정이 아니라 코드 상수다
_TS = "%Y-%m-%dT%H:%M:%S"


def not_to_answer(conn, iids=None):
    """요청 이슈 가운데 「받은 사람이 나이고 `waiting`」이 아닌 것의 번호 — 이 번호의 열린 결정은 내가 답할 물음이 아니다(물은 사람, 볼 수만 있는
    사람, 되물음·답 옴 뒤). 열린 결정 숫자를 세는 자리가 모두 이 한 함수로 뺀다(M-3). `iids` 를 주면 그 가운데서만 가린다. 표가 없으면 빈 집합."""
    if not has_table(conn):
        return frozenset()
    mine = me(conn)
    sql = "SELECT issue_id FROM team_ask WHERE NOT (to_login=? AND state='waiting')"
    args = [mine]
    if iids is not None:
        ids = [int(i) for i in iids if i is not None]
        if not ids:
            return frozenset()
        sql += f" AND issue_id IN ({','.join('?' * len(ids))})"
        args += ids
    return frozenset(r[0] for r in conn.execute(sql, args))


def ask_ids(conn, iids):
    """주어진 이슈 번호 가운데 요청인 것(`team_ask` 행이 있는 것). 알림 막기(`teamapply.run_after`)가 한 번 부른다."""
    ids = sorted({int(i) for i in iids if i is not None})
    if not ids or not has_table(conn):
        return frozenset()
    return frozenset(r[0] for r in conn.execute(
        f"SELECT issue_id FROM team_ask WHERE issue_id IN ({','.join('?' * len(ids))})", ids))


def person_name(conn, login):
    """팀 사람 목록의 이름, 없으면 로그인 그대로."""
    r = conn.execute("SELECT name FROM team_person WHERE login=?", (login,)).fetchone()
    return (r[0] if r is not None and r[0] else "") or login


def _last_round_count(items):
    """마지막 차수(`round`)의 물음 수 — 차수가 없는 물음은 1차다."""
    rounds = [int(i.get("round") or 1) for i in items if isinstance(i, dict)]
    return rounds.count(max(rounds)) if rounds else 0


def _due_text(due_at, today=None):
    """`HH:MM까지`(오늘) · `MM-DD HH:MM까지`(다른 날) · 기한 없음이면 빈 글."""
    if not due_at or len(due_at) < 16:
        return ""
    today = today or datetime.date.today().isoformat()
    return f"{due_at[11:16]}까지" if due_at[:10] == today else f"{due_at[5:10]} {due_at[11:16]}까지"


def turn_notice(conn, iid, before, after):
    """공이 넘어온 요청 하나의 알림 `(제목, 본문, dedup 키)` — 알릴 것이 없으면 None. `before`·`after` 는 앞뒤 상태(새 요청은 `before=None`).
    받은 사람(`waiting` 이 되었다): 새 요청 `<이름> 님이 물었다 · 물음 N개 · HH:MM까지`, 다시 보냄·다시 물음 `… 다시 물었다 …`.
    알림 제목은 내는 쪽(`teamapply.run_after`)이 앞에 `#<번호> ` 를 붙인다 — 이 글은 이슈별 묶음 안 제목 줄(gist)로 그대로 쓴다.
    물은 사람(`answered`·`asked_back`·`declined`): `<이름> 님이 답했다 · 답 N개`·`되물었다`·`답하지 못한다고 했다`. 볼 수만 있는 사람에게는 없다.
    dedup 키는 `ask:<번호>:<turned_at>` — 같은 차례를 다시 받아도 한 번이다."""
    r = row(conn, iid)
    mine = me(conn)
    if r is None or not mine:
        return None
    n = _last_round_count(r["items"])
    title = ""
    if r["to_login"] == mine and after == "waiting":
        if before is not None and before not in ("asked_back", "answered"):
            return None
        due = _due_text(r["due_at"])
        title = " · ".join(p for p in (f"{person_name(conn, r['from_login'])} 님이 {'물었다' if before is None else '다시 물었다'}",
                                       f"물음 {n}개", due) if p)
    elif r["from_login"] == mine and after in ("answered", "asked_back", "declined"):
        who = f"{person_name(conn, r['to_login'])} 님이"
        title = {"answered": f"{who} 답했다 · 답 {n}개", "asked_back": f"{who} 되물었다",
                 "declined": f"{who} 답하지 못한다고 했다"}[after]
    if not title:
        return None
    issue = conn.execute("SELECT title FROM issue WHERE id=?", (int(iid),)).fetchone()
    return title, (issue[0] if issue is not None else "") or "", f"ask:{int(iid)}:{r['turned_at']}"


def deadline_tick(conn, now):
    """기한 알림 — 물은 사람에게 `waiting` 이고 기한이 지난 요청을 한 번(`overdue`), 받은 사람에게 남은 시간이 `SOON_S` 이하인 요청을 한 번(`soon`).
    알린 것은 `ask_notice(이슈, 갈래, 기한)` 에 적어 두므로 기한이 바뀌면 다시 한 번 알린다. 낸 알림 수를 돌려준다. 답이 저절로 정해지는 일은 없다."""
    if not has_table(conn):
        return 0
    mine = me(conn)
    if not mine:
        return 0
    import config
    import notify
    now_dt = datetime.datetime.strptime(now[:19], _TS)
    soon = (now_dt + datetime.timedelta(seconds=SOON_S)).strftime(_TS)
    n = 0
    for r in conn.execute("SELECT issue_id, from_login, to_login, due_at FROM team_ask"
                          " WHERE state='waiting' AND due_at<>'' AND (from_login=? OR to_login=?)", (mine, mine)).fetchall():
        iid, due = r[0], r[3]
        if r[1] == mine and due < now[:19]:
            kind, title = "overdue", f"{person_name(conn, r[2])} 님의 답 기한이 지났다 · {_due_text(due)}"
        elif r[2] == mine and now[:19] < due <= soon:
            kind, title = "soon", f"{person_name(conn, r[1])} 님이 물은 것의 기한이 곧이다 · {_due_text(due)}"
        else:
            continue
        if conn.execute("SELECT 1 FROM ask_notice WHERE issue_id=? AND kind=? AND due_at=?", (iid, kind, due)).fetchone():
            continue
        issue = conn.execute("SELECT title FROM issue WHERE id=?", (iid,)).fetchone()
        notify.emit_detail("team", f"#{int(iid)} {title}", body=(issue[0] if issue is not None else "") or "",   # 번호 — turn_notice 를 내는 자리와 같은 까닭
                           url=f"{config.OPS_SVC_BASE}/issues/{iid}", issue_id=iid, lane="ask" if kind == "soon" else "result",
                           about="", gist=title, dedup=f"askdue:{iid}:{kind}:{due}")
        conn.execute("INSERT OR IGNORE INTO ask_notice(issue_id, kind, due_at, at) VALUES(?,?,?,?)", (iid, kind, due, now[:19]))
        conn.commit()
        n += 1
    return n


# ── 이어 가기 기다림 줄과 답 글(이슈 #20494 판 2 Task 4, 설계서 7.2) ─────────────────────

NOTE_HEADS = ("[되묻기]", "[답하지 못함]")       # 받은 사람이 공을 돌려주며 남긴 글의 머리(`server/asks.NOTE_HEADS` 가운데 받은 사람 몫)


def _has_wait(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ask_wait'").fetchone() is not None


def has_wait(conn):
    """기다림 표(`ask_wait`)가 있나 — 합류한 콘솔에만 선다. `team-ask new` 가 초안을 올리기 전에 본다."""
    return _has_wait(conn)


def wait_add(conn, *, issue_id, draft_id=None, ask_id=None):
    """이 콘솔 이슈 `issue_id` 가 요청(보낸 뒤 `ask_id`, 보내기 전 `draft_id`)의 답을 기다린다고 적는다 → 그 줄의 rowid. 같은 줄이
    이미 있으면 새로 넣지 않고 그 줄을 낸다(보낸 줄은 UNIQUE(ask_id, issue_id), 초안 줄은 (draft_id, issue_id) 를 따로 막는다). 커밋한다."""
    if ask_id is None and draft_id is None:
        raise ValueError("ask_id 나 draft_id 가 있어야 한다")
    if ask_id is not None:
        where, key = "ask_id=? AND issue_id=?", (int(ask_id), int(issue_id))
    else:
        where, key = "ask_id IS NULL AND draft_id=? AND issue_id=?", (int(draft_id), int(issue_id))
    now = datetime.datetime.now().strftime(_TS)
    conn.execute("INSERT OR IGNORE INTO ask_wait(ask_id, draft_id, issue_id, created)"
                 f" SELECT ?, ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM ask_wait WHERE {where})",
                 (None if ask_id is None else int(ask_id), None if draft_id is None else int(draft_id), int(issue_id), now, *key))
    got = conn.execute(f"SELECT rowid FROM ask_wait WHERE {where}", key).fetchone()
    conn.commit()
    return got[0]


def wait_bind(conn, draft_id, ask_id):
    """초안 `draft_id` 를 기다리던 줄에 보낸 요청 번호 `ask_id` 를 채운다 → 채운 줄 수. 같은 (요청, 이슈) 줄이 이미 있어 못 채운 초안 줄은
    지운다 — 기다림은 그 줄 하나로 족하다. 커밋한다."""
    n = conn.execute("UPDATE OR IGNORE ask_wait SET ask_id=? WHERE draft_id=? AND ask_id IS NULL",
                     (int(ask_id), int(draft_id))).rowcount
    conn.execute("DELETE FROM ask_wait WHERE draft_id=? AND ask_id IS NULL", (int(draft_id),))
    conn.commit()
    return n


def take_waits(conn, ask_id):
    """요청 `ask_id` 를 기다리던 줄을 지우며 그 이슈 번호를 낸다(중복은 한 번, 적은 차례로). 지우기와 읽기가 한 문장(`DELETE … RETURNING`)
    이라 둘이 함께 불러도 줄마다 한쪽만 받는다 — 지운 쪽만 이어 간다. 이어 가기가 실패하면 부른 쪽이 `wait_add` 로 되살린다. 커밋한다."""
    if not _has_wait(conn):
        return []
    rows = conn.execute("DELETE FROM ask_wait WHERE ask_id=? RETURNING issue_id, rowid", (int(ask_id),)).fetchall()
    conn.commit()
    return list(dict.fromkeys(r[0] for r in sorted(rows, key=lambda r: r[1])))


def wait_drop(conn, ask_id, issue_id):
    """요청 `ask_id` 를 이슈 `issue_id` 가 기다리던 줄을 지운다 → 지운 줄 수. 세션이 이미 와 있던 답을 스스로 읽은 때(`team-ask wait`)
    콘솔이 같은 답으로 다시 이어 가지 않게 한다. 다른 이슈의 줄은 남긴다. 표가 없으면 0. 커밋한다."""
    if not _has_wait(conn):
        return 0
    n = conn.execute("DELETE FROM ask_wait WHERE ask_id=? AND issue_id=?", (int(ask_id), int(issue_id))).rowcount
    conn.commit()
    return n


def wait_move(conn, old, new):
    """팀으로 올려 번호가 바뀐 이슈(`teampromote.rebind_after_promote`)의 기다림 줄을 새 번호로 옮긴다. 새 번호에 같은 줄이 이미 있으면
    옛 줄은 지운다(멱등). 표가 없으면(합류 안 함) 아무것도 안 한다. 커밋은 부른 쪽 몫이다."""
    if not _has_wait(conn):
        return
    conn.execute("UPDATE OR IGNORE ask_wait SET issue_id=? WHERE issue_id=?", (int(new), int(old)))
    conn.execute("DELETE FROM ask_wait WHERE issue_id=?", (int(old),))


def answer_text(conn, iid):
    """요청 `iid` 의 사본에서 세션에 넘길 글 — 물음마다 `물음 N. 제목` 과 `답: …` 한 줄씩, 그 뒤에 받은 사람이 남긴 `[되묻기]`·`[답하지 못함]`
    줄을 쓴 차례로. 요청이 아니면 빈 글. 감싸기(`tooltoken.wrap_teammate`)는 부른 쪽이 한다."""
    if row(conn, iid) is None:
        return ""
    lines = []
    for d in conn.execute("SELECT seq, title, state, answer FROM issue_decision WHERE issue_id=? ORDER BY seq", (int(iid),)):
        seq, title, state, answer = d[0], d[1] or "", d[2] or "", d[3] or ""
        lines.append(f"물음 {seq}. {title}")
        lines.append(f"답: {answer}" if state == "answered" else ("답: (아직 없음)" if state == "open" else f"답: (없음 — {state})"))
    for (text,) in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (int(iid),)):
        if (text or "").startswith(NOTE_HEADS):
            lines.append(text)
    return "\n".join(lines)
