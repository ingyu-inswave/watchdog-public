"""팀원 요청(이슈 #20494) — 요청 행 읽기와 「누가 보나」(설계서 5.4)의 거르는 함수 하나.

요청은 팀 이슈 하나와 `ask` 행 하나다. 못 보는 요청은 번호로 읽고 쓰는 모든 길(`server/api.py` 의 문, 일지 받기
`journal.changes_after`, 포털)에서 **없는 번호와 똑같이** 보여야 하므로 판정을 이 모듈 하나에 두고 셋이 같이 쓴다.

- `all` 은 등록된 사람 모두, `pair` 는 물은 사람과 받은 사람, `picked` 는 둘과 고른 사람(`viewers`)이다.
- 아이디 비교는 늘 대소문자를 안 가린다(GitHub 아이디는 대소문자를 구별하지 않고 서버가 쓴 글과 사람 행의 꼴이 다를 수 있다).
- 모르는 `visible` 값은 `pair` 로 친다(fail-closed).
- 요청이 아닌 번호는 늘 볼 수 있다 — 있는지 없는지는 부르는 쪽(`api._issue_or_404`)이 따로 잰다."""
import json

import tracker

from server import askfile, conf, db, journal
from server.app import ApiError

VISIBLE = ("all", "pair", "picked")
KINDS = ("request", "answer")
BY = ("agent", "person")
ITEM_KINDS = ("fact", "person")
MAX_ITEMS = 8              # 한 요청의 물음 수(코드 상수)
MAX_BACK = 3               # 되묻기와 다시 묻기를 합친 횟수(코드 상수)
MAX_DRAFTS = 30            # 한 사람이 쌓아 둘 수 있는 요청 초안 수(코드 상수, 답 초안은 요청마다 하나라 따로 센다) — 서버 디스크를 안 채우려는 상한
REQUEST_KEYS = ("to", "title", "body", "repo", "due_at", "visible", "viewers", "items")
ITEM_KEYS = ("kind", "title", "options")
ANSWER_KEYS = ("seq", "answer", "opt", "unsure", "basis")
AI = "ai"                  # 답 초안의 줄에만 붙는 칸(참일 때만) — Claude 가 쓰고 사람이 아직 안 고친 줄. 서버가 정하고 온 값은 안 쓴다(`draft_save`)
# 공 넘기기(설계서 3절의 상태 표) — 동작: (누가, 앞 상태들, 뒤 상태, 되묻기로 세나). `close` 만 끝점이 따로다(요청 토큰으로도 된다)
TURNS = {"answer": ("to", ("waiting",), "answered", False),
         "ask_back": ("to", ("waiting",), "asked_back", True),
         "resend": ("from", ("asked_back",), "waiting", False),
         "ask_more": ("from", ("answered",), "waiting", True),
         "decline": ("to", ("waiting",), "declined", False),
         "withdraw": ("from", ("waiting", "asked_back"), "closed", False),
         "close": ("from", ("answered", "declined"), "closed", False)}
END_KIND = {"withdraw": "절단", "close": "완료"}      # 끝으로 가는 두 동작의 이슈 종료 유형
NOTE_HEADS = {"ask_back": "[되묻기]", "resend": "[보탬]", "decline": "[답하지 못함]", "withdraw": "[거둠]"}      # 계획 결정 2
ANSWER_HERE = "답은 팀 서버 화면에서 한다"        # 물음 결정의 본문 머리 — 옛 콘솔의 결정 카드가 어디서 답할지 보인다(읽는 쪽에는 안 보인다)
UNSURE = "확인 못 함 — "                               # 계획 결정 3


def _list(raw):
    try:
        out = json.loads(raw or "[]")
    except ValueError:
        return []
    return out if isinstance(out, list) else []


def ask_of(conn, iid):
    """`ask` 행 하나(`items`·`viewers` 는 목록으로 푼다) — 요청이 아니면 None."""
    r = conn.execute("SELECT * FROM ask WHERE issue_id=?", (iid,)).fetchone()
    if r is None:
        return None
    out = dict(r)
    out["items"], out["viewers"] = _list(r["items"]), _list(r["viewers"])
    return out


def _sees(visible, from_login, to_login, viewers, login):
    me = (login or "").lower()
    if visible == "all":
        return True
    who = {(from_login or "").lower(), (to_login or "").lower()}
    if visible == "picked":
        who |= {str(v).lower() for v in _list(viewers)}
    return me in who


def can_see(conn, login, iid):
    """`login` 이 이 번호를 볼 수 있나 — 요청이 아니면 참, 요청이면 5.4 의 값대로."""
    r = conn.execute("SELECT visible, from_login, to_login, viewers FROM ask WHERE issue_id=?", (iid,)).fetchone()
    return r is None or _sees(r["visible"], r["from_login"], r["to_login"], r["viewers"], login)


def hidden_ids(conn, login):
    """`login` 이 못 보는 요청의 이슈 번호들 — 일지 받기가 이 번호의 줄을 뺀다."""
    return frozenset(r["issue_id"] for r in conn.execute("SELECT issue_id, visible, from_login, to_login, viewers FROM ask"
                                                         " WHERE visible<>'all'")
                     if not _sees(r["visible"], r["from_login"], r["to_login"], r["viewers"], login))


def private_ids(conn):
    """전체가 안 보는(`all` 이 아닌) 요청의 번호들 — 선행·부모·이월 칸에 이 번호를 넣게 두면 그 칸을 읽는 모두에게 번호가 샌다."""
    return frozenset(r[0] for r in conn.execute("SELECT issue_id FROM ask WHERE visible<>'all'"))


# ── 초안(설계서 5.1·5.2) ──────────────────────────────────────────────

def _bad(message, *fields):
    return ApiError(400, "bad_request", message, fields=list(fields))


def _not_found(what):
    return ApiError(404, "not_found", f"없는 {what}다")


def _draft(conn, r):
    return {"id": r["id"], "kind": r["kind"], "issue_id": r["issue_id"], "body": json.loads(r["body"] or "{}"),
            "by": r["by"], "rev": r["rev"], "updated": r["updated"], "files": askfile.draft_files(conn, r["id"])}


def _own_row(conn, owner_id, draft_id):
    r = conn.execute("SELECT * FROM ask_draft WHERE id=? AND owner_id=?", (draft_id, owner_id)).fetchone()
    if r is None:
        raise _not_found("초안이")
    return r


def draft_get(conn, owner_id, draft_id):
    """내 초안 하나 — 남의 것·없는 것은 404 (같은 글)."""
    return _draft(conn, _own_row(conn, owner_id, draft_id))


def draft_list(conn, owner_id):
    return [_draft(conn, r) for r in conn.execute("SELECT * FROM ask_draft WHERE owner_id=? ORDER BY id", (owner_id,))]


def draft_drop(conn, owner_id, draft_id, *, after):
    """내 초안을 버린다 → 버린 초안. `tx` 안에서 부른다 — 파일 본문은 커밋 뒤에 지우도록 `after` 목록에 얹는다."""
    out = draft_get(conn, owner_id, draft_id)
    askfile.drop_draft_files(conn, draft_id, after=after)
    conn.execute("DELETE FROM ask_draft WHERE id=?", (draft_id,))
    return out


def _str(value, key):
    if not isinstance(value, str):
        raise _bad(f"{key} 는 글이다", key)
    return value


def _str_list(value, key):
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _bad(f"{key} 는 글의 목록이다", key)
    return list(value)


def _unknown(obj, allowed, where):
    extra = sorted(set(obj) - set(allowed))
    if extra:
        raise ApiError(400, "bad_request", f"{where}에 모르는 칸이 있다", fields=extra)


def request_body(given, current=None):
    """요청 초안 본문 검사 → 저장할 꼴. 칸이 빠져도 받는다(보내기가 422 로 짚는다). 모르는 칸은 400 — 물음의 기본값(`default_opt`)을
    이렇게 거절한다. 물음이 8개를 넘으면 422 `too_many_items`. 온 칸만 덮고(물음 목록은 통째로) 나머지는 지금 값을 둔다."""
    if not isinstance(given, dict):
        raise _bad("본문은 객체여야 한다")
    _unknown(given, REQUEST_KEYS, "요청 초안")
    out = dict(current) if current else {"to": "", "title": "", "body": "", "repo": "", "due_at": "",
                                         "visible": "all", "viewers": [], "items": []}
    for key in ("to", "title", "body", "repo", "due_at"):
        if key in given:
            out[key] = _str(given[key], key)
    if "visible" in given:
        if given["visible"] not in VISIBLE:
            raise _bad(f"visible 은 {'·'.join(VISIBLE)} 가운데 하나다", "visible")
        out["visible"] = given["visible"]
    if "viewers" in given:
        out["viewers"] = _str_list(given["viewers"], "viewers")
    if "items" in given:
        items = given["items"]
        if not isinstance(items, list):
            raise _bad("items 는 목록이다", "items")
        if len(items) > MAX_ITEMS:
            raise ApiError(422, "too_many_items", f"물음은 {MAX_ITEMS}개까지다", limit=MAX_ITEMS)
        fixed = []
        for it in items:
            if not isinstance(it, dict):
                raise _bad("items 의 원소는 객체다", "items")
            _unknown(it, ITEM_KEYS, "물음")
            kind = it.get("kind", "")
            if kind not in ("",) + ITEM_KINDS:
                raise _bad(f"물음의 kind 는 {'·'.join(ITEM_KINDS)} 가운데 하나다", "kind")
            fixed.append({"kind": kind, "title": _str(it.get("title", ""), "title"),
                          "options": _str_list(it.get("options", []), "options")})
        out["items"] = fixed
    return out


def _answer_rows(given, ask):
    """답 초안 본문 검사 → 답 목록. 칸은 `seq`(필수)·`answer`·`opt`(1부터 센 보기 번호거나 null)·`unsure`·`basis`. 읽은 초안을 그대로
    되올릴 수 있게 `ai` 도 모르는 칸으로 치지 않지만 값은 버린다 — 누가 쓴 글인지는 올린 쪽이 말하는 것이 아니다."""
    if not isinstance(given, dict):
        raise _bad("본문은 객체여야 한다")
    _unknown(given, ("answers",), "답 초안")
    raw = given.get("answers", [])
    if not isinstance(raw, list):
        raise _bad("answers 는 목록이다", "answers")
    if len(raw) > MAX_ITEMS:
        raise ApiError(422, "too_many_items", f"물음은 {MAX_ITEMS}개까지다", limit=MAX_ITEMS)
    kinds = {i.get("seq"): i.get("kind") for i in ask["items"]}
    out, seen = [], set()
    for a in raw:
        if not isinstance(a, dict):
            raise _bad("answers 의 원소는 객체다", "answers")
        _unknown(a, (*ANSWER_KEYS, AI), "답")
        seq = a.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int):
            raise _bad("seq 는 정수다(필수)", "seq")
        if seq in seen:
            raise _bad("같은 seq 가 두 번 있다", "seq")
        seen.add(seq)
        if seq not in kinds:
            raise ApiError(422, "unknown_seq", f"이 요청에 없는 물음이다: {seq}", seq=seq)
        opt = a.get("opt")
        if opt is not None and (isinstance(opt, bool) or not isinstance(opt, int) or opt < 1):
            raise _bad("opt 는 1부터 센 보기 번호거나 null 이다", "opt")
        unsure = a.get("unsure", False)
        if not isinstance(unsure, bool):
            raise _bad("unsure 는 참·거짓이다", "unsure")
        out.append({"seq": seq, "answer": _str(a.get("answer", ""), "answer"), "opt": opt, "unsure": unsure,
                    "basis": _str(a.get("basis", ""), "basis")})
    return out, kinds


def answer_words(row, options):
    """답 한 줄의 속 — 두 줄이 같은 글인지 견줄 때 쓴다. 폼을 거치면 달라지는 것(줄바꿈 꼴, 앞뒤 빈칸, 물음에 없는 보기 번호)은 글이
    바뀐 것으로 안 친다: 사람이 안 만진 Claude 의 글이 사람 글로 바뀌어 보이면 안 된다."""
    def text(key):
        return row[key].replace("\r\n", "\n").replace("\r", "\n").strip()
    opt = row["opt"] if row["opt"] is not None and row["opt"] <= len(options) else None
    return [text("answer"), opt, row["unsure"], text("basis")]


def _keep_ai(conn, ask, rows, have, untouched):
    """사람이 저장한 줄들 — 저장돼 있던 Claude 의 줄과 글이 같은 줄과, 화면이 Claude 의 글이라고 보인 뒤 안 바뀐 줄(`untouched`)만
    표를 이어받는다(설계서 6.1 「물음마다」)."""
    options = {q["seq"]: q["options"] for q in questions(conn, ask)}
    for r in rows:
        old, opts = have.get(r["seq"], {}), options.get(r["seq"], ())
        if r["seq"] in untouched or old.get(AI) and answer_words(old, opts) == answer_words(r, opts):
            r[AI] = True
    return rows


def draft_save(conn, owner_id, kind, body, *, by, draft_id=None, issue_id=None, rev=None, untouched=()):
    """초안을 넣거나 고친다 → 초안(칸 `id`·`kind`·`issue_id`·`body`·`by`·`rev`·`updated`·`files`). `tx` 안에서 부른다.

    `by` 는 쓴 주체다 — 요청 토큰·연결 토큰은 `agent`, 포털(Task 4)이 직접 부를 때만 `person`. `rev` 가 지금 것과 다르면 409
    `rev_changed`(지금 초안을 `draft` 로 싣는다). 요청 초안을 고치는데 `rev` 가 없으면 400 — 에이전트가 사람이 고친 글을 덮는
    것을 막는다. 답 초안은 (사람, 요청)마다 하나이고 첫 저장만 `rev` 없이 된다 — 이미 있는데 `rev` 가 없으면 같은 409(사람이 포털에서 고친 글을 덮지 않는다). 에이전트가 올리면 사실 물음의 답만 바뀌고
    사람이 쓴 사람 물음의 답은 남는다(결정 6) — 에이전트의 답에 사람 물음이 끼면 422 `person_item` 이고 아무것도 안 쓴다.
    답 줄의 `ai` 는 여기서만 정한다: 에이전트가 올린 줄은 참이고, 사람이 저장하면 글이 안 바뀐 줄만 이어받는다. 보낸 답에는 안 싣는다.
    `untouched` 는 포털만 주는 물음 번호들이다 — 충돌 화면에 남은 앞 Claude 글은 저장된 글(새 초안)과 달라 견주어서는 모른다.
    답 초안은 받은 사람만, 답을 기다리는(`waiting`) 동안만 쓴다: 못 보면 404, 보이지만 받은 사람이 아니면 403, 아니면 409."""
    if kind not in KINDS or by not in BY:
        raise ValueError(f"모르는 초안 갈래·주체다: {kind!r}/{by!r}")
    cur = None
    if draft_id is not None:
        cur = _own_row(conn, owner_id, draft_id)
        if cur["kind"] != kind:
            raise _not_found("초안이")
    if kind == "answer":
        issue_id = cur["issue_id"] if cur is not None else issue_id
        ask = ask_of(conn, issue_id) if isinstance(issue_id, int) else None
        me = conn.execute("SELECT github_login FROM user WHERE id=?", (owner_id,)).fetchone()
        login = me["github_login"] if me else ""
        if ask is None or not can_see(conn, login, issue_id):
            raise _not_found("요청이")
        if (ask["to_login"] or "").lower() != login.lower():
            raise ApiError(403, "not_recipient", "답 초안은 요청을 받은 사람만 쓴다")
        if ask["state"] != "waiting":
            raise ApiError(409, "not_waiting", "답을 기다리는 요청이 아니다", state=ask["state"])
        if cur is None:
            cur = conn.execute("SELECT * FROM ask_draft WHERE owner_id=? AND kind='answer' AND issue_id=?",
                               (owner_id, issue_id)).fetchone()
    elif issue_id is not None:
        raise _bad("요청 초안에는 issue_id 가 없다", "issue_id")
    if cur is not None:
        if rev is not None and rev != cur["rev"]:
            raise ApiError(409, "rev_changed", "그사이 초안이 바뀌었다 — 지금 초안을 보고 다시 올려라", draft=_draft(conn, cur))
        if rev is None and kind == "request":
            raise _bad("초안을 고칠 때는 읽은 rev 를 함께 낸다", "rev")
        if rev is None:      # 답 초안은 첫 저장만 rev 없이 — 이미 있으면 읽은 것을 보게 하고 덮지 않는다(설계서 5.2)
            raise ApiError(409, "rev_changed", "이미 답 초안이 있다 — 지금 초안을 읽고 그 rev 로 올려라", draft=_draft(conn, cur))
    if kind == "request":
        stored = request_body(body, json.loads(cur["body"]) if cur is not None else None)
    else:
        rows, kinds = _answer_rows(body, ask)
        have = {a["seq"]: a for a in json.loads(cur["body"]).get("answers", [])} if cur is not None else {}
        if by == "agent":
            people = sorted(r["seq"] for r in rows if kinds.get(r["seq"]) == "person")
            if people:
                raise ApiError(422, "person_item", "사람에게 묻는 물음의 답은 에이전트가 쓰지 않는다", seqs=people)
            have.update({r["seq"]: {**r, AI: True} for r in rows})
            rows = [have[k] for k in sorted(have)]
        else:
            rows = _keep_ai(conn, ask, rows, have, untouched)
        stored = {"answers": rows}
    now = tracker._now()
    text = json.dumps(stored, ensure_ascii=False)
    if cur is None:
        if kind == "request" and conn.execute("SELECT COUNT(*) FROM ask_draft WHERE owner_id=? AND kind='request'",
                                              (owner_id,)).fetchone()[0] >= MAX_DRAFTS:
            raise ApiError(422, "too_many_drafts", f"초안은 {MAX_DRAFTS}개까지 둔다 — 안 쓰는 것을 버려라", limit=MAX_DRAFTS)
        draft_id = conn.execute("INSERT INTO ask_draft(owner_id, kind, issue_id, body, by, rev, updated)"
                                " VALUES (?, ?, ?, ?, ?, 1, ?)", (owner_id, kind, issue_id, text, by, now)).lastrowid
    else:
        draft_id = cur["id"]
        conn.execute("UPDATE ask_draft SET body=?, by=?, rev=rev+1, updated=? WHERE id=?", (text, by, now, draft_id))
    return draft_get(conn, owner_id, draft_id)


# ── 읽기 ──────────────────────────────────────────────────────────────

def overdue(due_at, state):
    """답 기한이 서버의 지금(서버 시계, `tracker._now()`)보다 앞이고 아직 답을 기다리는가 — 응답을 지을 때마다 잰다. 일지(`journal.ask_row`)에는
    싣지 않는다: 사본에 실리면 시간이 가도 안 바뀌어 낡는다."""
    return bool(due_at) and state == "waiting" and due_at < tracker._now()


def box_rows(conn, login, box):
    """내가 받은(`in`) 것·보낸(`out`) 것 — 요청 한 줄씩(본문은 안 싣는다)."""
    col = "to_login" if box == "in" else "from_login"
    rows = conn.execute(f"SELECT a.*, i.title FROM ask a JOIN issue i ON i.id=a.issue_id"
                        f" WHERE a.{col}=? COLLATE NOCASE ORDER BY a.issue_id", (login,))
    return [{"issue_id": r["issue_id"], "title": r["title"], "from": r["from_login"], "to": r["to_login"],
             "state": r["state"], "due_at": r["due_at"], "back_count": r["back_count"], "visible": r["visible"],
             "sent_at": r["sent_at"], "turned_at": r["turned_at"], "overdue": overdue(r["due_at"], r["state"])} for r in rows]


def questions(conn, ask):
    """요청의 물음과 답 — 이슈의 결정을 번호 차례로. 「현 상태 유지」 보기는 물음의 답으로 뜻이 없어 뺀다."""
    meta = {i.get("seq"): i for i in ask["items"]}
    out = []
    for r in conn.execute("SELECT * FROM issue_decision WHERE issue_id=? ORDER BY seq", (ask["issue_id"],)):
        item = meta.get(r["seq"], {})
        opts = [o for o in tracker.decision_options(r) if not o.startswith(tracker.STATUS_QUO_PREFIX)]
        out.append({"seq": r["seq"], "kind": item.get("kind", ""), "round": item.get("round", 1), "title": r["title"],
                    "body": "" if r["body"].startswith(ANSWER_HERE) else r["body"], "options": opts, "state": r["state"], "answer": r["answer"],
                    "answer_opt": r["answer_opt"], "answered_login": r["answered_login"], "answered_at": r["answered_at"]})
    return out


def notes(conn, iid):
    """되묻는 글, 보탠 설명, 답하지 못하는 까닭, 거둔 까닭 — 머리(`NOTE_HEADS`)가 붙은 이슈 로그를 쓴 차례로. `kind` 는 그 동작 이름이다."""
    rows = conn.execute("SELECT id, at, text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,)).fetchall()
    by = journal.log_authors(conn, [r["id"] for r in rows])
    out = []
    for r in rows:
        for kind, head in NOTE_HEADS.items():
            if r["text"].startswith(head):
                out.append({"at": r["at"], "by": by.get(r["id"], ""), "kind": kind, "text": r["text"][len(head):].strip()})
    return out


def view(conn, iid):
    """요청 하나 전부 — 일지의 `ask` 칸(`journal.ask_row`)에 `title`·`body`·`repo`(레포 키)·`questions`·`notes` 를 더한다. 요청이 아니면 None.
    읽기·보내기·공 넘기기·끝내기의 응답과 409 `bad_state` 가 모두 이 꼴이다."""
    ask = ask_of(conn, iid)
    if ask is None:
        return None
    issue = conn.execute("SELECT title, body, tags FROM issue WHERE id=?", (iid,)).fetchone()
    repo = next((t[len("repo:"):] for t in (issue["tags"] or "").split(",") if t.startswith("repo:")), "")
    row = journal.ask_row(conn, iid)
    return {**row, "title": issue["title"], "body": issue["body"], "repo": repo, "overdue": overdue(row["due_at"], row["state"]),
            "questions": questions(conn, ask), "notes": notes(conn, iid)}


# ── 보내기와 공 넘기기(설계서 3·5.2) ──────────────────────────────────
# 아래 쓰기는 모두 부르는 쪽의 `tx` 하나 안에서 돈다(`api.run_write`). 일지는 물음 → 로그 → 이슈 → `ask` 차례다: 담당이 바뀌기
# 전의 사본에 물음이 먼저 닿아, 옛 관제소가 물음마다 「결정 필요」를 울리거나 답마다 결정 재개를 부르지 않는다(보내기만 이슈가 먼저 있어야 한다).

def clean_items(items):
    """물음 목록 → (보낼 꼴, 갈래나 제목이 빈 물음의 차례들, 「현 상태 유지」 보기가 든 물음의 차례들). 빈 보기 줄은 뺀다.
    「현 상태 유지」로 시작하는 보기는 `tracker.add_decision` 이 끝에 다는 것과 겹쳐 화면에서 빠지고 보기 번호가 밀린다 — 부르는 쪽이 막는다."""
    out, empty, quo = [], [], []
    for n, it in enumerate(items, 1):
        opts = [o.strip() for o in it["options"] if o.strip()]
        out.append({"kind": it["kind"], "title": it["title"].strip(), "options": opts})
        if not it["kind"] or not it["title"].strip():
            empty.append(n)
        if any(o.startswith(tracker.STATUS_QUO_PREFIX) for o in opts):
            quo.append(n)
    return out, empty, quo


def _is_off(conn, login):
    """그 사람이 꺼진 사람인가 — 사람 행이 없으면 꺼졌다고 보지 않는다."""
    r = conn.execute("SELECT disabled FROM user WHERE kind='person' AND lower(github_login)=lower(?)", (login or "",)).fetchone()
    return bool(r and r["disabled"])


def check_turn(conn, ask, login, action):
    """이 사람이 지금 이 동작을 할 수 있나 — 403 `not_yours`(그 사람 몫이 아니다), 409 `bad_state`(`ask` 에 지금 모습), 409 `back_limit`.
    잠금 밖에서 미리 한 번, 쓰기 트랜잭션 안에서 다시 한 번 부른다 — 둘이 함께 누르면 안에서 잰 쪽이 진다."""
    role, states, _, back = TURNS[action]
    if action == "close" and _is_off(conn, ask["from_login"]):      # 물은 사람이 꺼졌으면 남은 사람이 끝낸다 — 담당이 꺼진 사람 몫으로 남지 않게
        role = "to"
    if (ask[f"{role}_login"] or "").lower() != login.lower():
        raise ApiError(403, "not_yours", f"이 동작은 요청을 {'받은' if role == 'to' else '보낸'} 사람만 한다")
    if ask["state"] not in states:
        raise ApiError(409, "bad_state", "그사이 요청의 상태가 바뀌었다 — 지금 모습을 보고 다시 한다", ask=view(conn, ask["issue_id"]))
    if back and ask["back_count"] >= MAX_BACK:
        raise ApiError(409, "back_limit", f"되묻기와 다시 묻기는 합쳐 {MAX_BACK}번까지다", limit=MAX_BACK)


def _open(conn, iid):
    return conn.execute("SELECT * FROM issue_decision WHERE issue_id=? AND state='open' ORDER BY seq", (iid,)).fetchall()


def answer_plan(conn, ask, answers):
    """답 목록(초안과 같은 꼴) → `[(결정 id, 답 글, 보기 번호)]`. 열린 물음 모두에 답이 있어야 하고(422 `incomplete`, `seqs`), 이미 닫힌
    물음은 다시 못 답한다(422 `closed_item`). 보기를 고르면 번호와 보기 글을 함께 둔다. 번호가 보기 밖이거나 「현 상태 유지」면 422
    `bad_answer`, 「확인 못 함」을 사람 물음이나 고른 보기에 붙여도 그렇다."""
    rows, kinds = _answer_rows({"answers": answers}, ask)
    given, todo = {r["seq"]: r for r in rows}, _open(conn, ask["issue_id"])
    closed = sorted(set(given) - {d["seq"] for d in todo})
    if closed:
        raise ApiError(422, "closed_item", "이미 답한 물음은 다시 답하지 않는다", seqs=closed)
    out, empty, bad = [], [], []
    for d in todo:
        a = given.get(d["seq"], {"answer": "", "opt": None, "unsure": False, "basis": ""})
        text, basis, opt = a["answer"].strip(), a["basis"].strip(), a["opt"]
        if a["unsure"]:
            if opt is not None or kinds.get(d["seq"]) != "fact":
                bad.append(d["seq"])
                continue
            if not text:
                text, basis = basis, ""
            text = text and UNSURE + text
        elif opt is not None:
            opts = tracker.decision_options(d)
            if opt > len(opts) or opts[opt - 1].startswith(tracker.STATUS_QUO_PREFIX):
                bad.append(d["seq"])
                continue
            text = f"{opts[opt - 1]} — {text}" if text else opts[opt - 1]
        if not text:
            empty.append(d["seq"])
            continue
        out.append((d["id"], f"{text}\n근거: {basis}" if basis else text, opt))
    if bad:
        raise ApiError(422, "bad_answer", "고른 보기가 이 물음의 것이 아니거나, 「확인 못 함」을 붙일 수 없는 답이다", seqs=bad)
    if empty:
        raise ApiError(422, "incomplete", "답이 빈 물음이 있다 — 확인 못 했으면 까닭을 적는다", fields=["answers"], seqs=empty)
    return out


def _add_questions(conn, j, iid, items, first_round):
    """물음마다 결정 하나(기본값 없음) → `ask.items` 에 더할 원소들."""
    db.check_ceiling(conn, "issue_decision", len(items))
    out = []
    # 팀 서버 화면을 모르는 옛 콘솔은 결정 카드에 이 글을 보여 준다 — 어디서 답하는지 알도록. 주소를 적어 둔 사이트만 링크를 단다
    body = f"{ANSWER_HERE} — {conf.public_url()}/ask/{iid}" if conf.public_url_set() else ANSWER_HERE
    for it in items:
        did = tracker.add_decision(conn, iid, title=it["title"], body=body, options=it["options"], default_opt=None)
        j.add("decision", "create", did, issue_id=iid, data=lambda: journal.decision_row(conn, did))
        out.append({"seq": journal.decision_row(conn, did)["seq"], "kind": it["kind"], "round": first_round})
    return out


def send(conn, j, login, draft_id, fields, now):
    """요청 초안 → 팀 이슈 하나와 `ask` 행 → 이슈 번호. `fields` 는 다 검사한 보낼 값(`to`·`title`·`body`·`repo`·`due_at`·`visible`·
    `viewers`·`items`), `now` 는 보낸 때(초) — 파일 기한은 이때부터 센다. 초안 행은 지우고 파일 줄은 요청으로 옮긴다."""
    db.check_ceiling(conn, "issue")
    iid = db.need(tracker.create(conn, fields["title"], body=fields["body"], kind="normal", size="S", owner="me",
                                 tags=f"repo:{fields['repo']}", src=(*tracker.ASK_SRC, "")), "요청 이슈 만들기")
    db.need(tracker.update(conn, iid, assignee=fields["to"]), "담당 쓰기")
    conn.execute("UPDATE issue SET created_login=? WHERE id=?", (login, iid))
    j.add("issue", "create", iid, issue_id=iid, fields=["assignee", "body", "kind", "owner", "size", "tags", "title"],
          data=lambda: journal.issue_row(conn, iid))
    items = _add_questions(conn, j, iid, fields["items"], 1)
    at = tracker._now()
    conn.execute("INSERT INTO ask(issue_id, from_login, to_login, state, due_at, items, visible, viewers, sent_at, turned_at)"
                 " VALUES (?, ?, ?, 'waiting', ?, ?, ?, ?, ?, ?)",
                 (iid, login, fields["to"], fields["due_at"], json.dumps(items), fields["visible"],
                  json.dumps(fields["viewers"], ensure_ascii=False), at, at))
    conn.execute("UPDATE ask_file SET draft_id=NULL, issue_id=?, expires=? + days * 86400 WHERE draft_id=?", (iid, now, draft_id))
    conn.execute("DELETE FROM ask_draft WHERE id=?", (draft_id,))
    j.add("ask", "create", iid, issue_id=iid, data=lambda: journal.ask_row(conn, iid))
    return iid


def turn(conn, j, login, ask, action, *, text="", items=(), answers=()):
    """공을 넘긴다 — 물음(답·새 물음·닫기), 글 한 줄, 이슈의 담당과 끝, `ask` 행을 한꺼번에. `check_turn` 을 지난 뒤에 부른다.
    `answers` 는 `answer_plan` 의 결과, `items` 는 `clean_items` 의 결과다. 담당은 공을 받는 사람이고, 꺼진 사람이어도 그대로 적는다
    (남은 사람이 끝낼 수 있게)."""
    iid, (_, _, state, back) = ask["issue_id"], TURNS[action]
    want = {"state": state, "turned_at": tracker._now()}
    for did, answer, opt in answers:
        db.need(tracker.answer_decision(conn, did, answer=answer, answer_opt=opt, by="user", expect_state="open"), "답 쓰기")
        conn.execute("UPDATE issue_decision SET answered_login=? WHERE id=?", (login, did))
        j.add("decision", "answer", did, issue_id=iid,
              fields=["state", "answer", "answer_opt", "answered_at", "answered_by", "answered_login"],
              data=lambda: journal.decision_row(conn, did))
    if items:
        rnd = max((i.get("round", 1) for i in ask["items"]), default=0) + 1
        want["items"] = json.dumps(ask["items"] + _add_questions(conn, j, iid, items, rnd))
    if state in ("declined", "closed"):      # 열어 두면 관제소가 기한 뒤 만료시키려다 409 에 걸린다(설계서 3)
        for d in _open(conn, iid):
            db.need(tracker.set_decision_state(conn, d["id"], "dropped", expect_state="open"), "물음 닫기")
            j.add("decision", "update", d["id"], issue_id=iid, fields=["state"],
                  data=lambda: journal.decision_row(conn, d["id"]))
    if action in ("decline", "withdraw", "close"):      # 끝난 요청에 받은 사람의 쓰다 만 답이 남지 않게 같은 트랜잭션에서 지운다
        conn.execute("DELETE FROM ask_draft WHERE kind='answer' AND issue_id=?", (iid,))
    if action in NOTE_HEADS:
        db.check_ceiling(conn, "issue_log")
        lid = db.need(tracker.add_log(conn, iid, f"{NOTE_HEADS[action]} {text}", src=(*tracker.ASK_SRC, "")), "글 쓰기")
        j.add("log", "append", lid, issue_id=iid, data=lambda: journal.log_row(conn, lid, by=login))
    if back:
        want["back_count"] = ask["back_count"] + 1
    _move_issue(conn, j, login, iid, ask["to_login"] if state == "waiting" else ask["from_login"], END_KIND.get(action))
    conn.execute(f"UPDATE ask SET {', '.join(f'{k}=?' for k in want)} WHERE issue_id=?", (*want.values(), iid))
    j.add("ask", "update", iid, issue_id=iid, fields=sorted(want), data=lambda: journal.ask_row(conn, iid))


def _move_issue(conn, j, login, iid, assignee, end_kind):
    """담당을 옮기고, `end_kind` 가 있으면 이슈를 끝낸다 — 바뀐 칸이 있을 때만 일지에 싣는다."""
    before = journal.issue_row(conn, iid)
    want = {"assignee": assignee}
    if end_kind:
        want |= {"state": "done", "end_kind": end_kind}
    db.need(tracker.update(conn, iid, **want), "이슈 쓰기")
    if end_kind:
        conn.execute("UPDATE issue SET closed_login=? WHERE id=?", (login, iid))
    after = journal.issue_row(conn, iid)
    changed = [k for k in (*want, "closed_login") if before[k] != after[k]]
    if changed:
        j.add("issue", "update", iid, issue_id=iid, fields=changed, data=lambda: journal.issue_row(conn, iid))
