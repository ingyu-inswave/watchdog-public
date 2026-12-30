"""secretary_board — 조수 판(이슈 #20111 판 3, 시안 6·7절과 결정 10·19·20·22·23·37·57).

조수와 임시 조수의 상태 낱말(`word`), 한 번에 짓는 목록과 「볼 것」 수(`board`), `/secretary` 가 갈 곳(`dest`)을 한 자리에서 짓는다.
그 값을 `/secretary/state`(단추·고르기), `/statusbar` 의 `sec` 칸, 스크립트 없는 고르기 화면(`render_pick`)이 같이 쓴다.

조수는 저장소마다 하나다(이슈 #20243) — 판은 열린 조수를 다 싣고(`secs`), 단추가 여는 하나는 `choose` 가 고른다. 「전체」(보는
저장소 없음)면 관제소(`secretary.REPO`) 조수다. 화면 보내기는 볼 것을 세지 않는 `home_row` 를 쓴다.

읽기만 한다 — 상태 표시줄은 읽기 전용 연결로 부른다. 등록부(`sessguard.registry_rows()` 의 행)는 부르는 쪽이 읽어 넘기고,
못 읽었으면 None 이다. 그때 낱말은 모두 「상태 모름」이다(시안 6절 둘째 표).

이름은 `secretary_ledger.NAME`·`TEMP_NAME` 에서 읽는다 — 화면 글의 조사는 글마다 손으로 맞춘다(조수·임시 조수 모두 받침 없음)."""
import re
import secrets
import time
import urllib.parse

import permask
import repos
import secretary
import secretary_ledger
import sessguard
import sessionchat
import tempsec
import tracker
import transcript
import ui

NAME = secretary_ledger.NAME
TEMP_NAME = secretary_ledger.TEMP_NAME
PATH = "/secretary"
STATE_PATH = "/secretary/state"
PICK_TITLE = "대화 고르기"
VOICE_HINT = "고르면 그 대화에서 녹음을 시작한다"
REFRESH_S = 30                       # 고르기 화면이 스스로 새로 그리는 간격(결정 37)
TAIL_MAX = 40                        # 꼬리(마지막으로 읽은 사람 글) 글자 수

# 시안 6절 둘째 표의 여섯 낱말 — 대화 머리의 `sessionchat.STATUS_WORD` 와 따로 둔다(「나를 기다림」이 아니라 「답 기다림」이다).
BUSY, WAIT, IDLE, GONE, UNKNOWN, LAUNCHING = "작업 중", "답 기다림", "쉬는 중", "종료됨", "상태 모름", "띄우는 중"
WORDS = (BUSY, WAIT, IDLE, GONE, UNKNOWN, LAUNCHING)
# 낱말 → 상태 점(`web/shell.css` `.mk`). 초록 찬 점은 일하는 중뿐이다 — 대화 머리와 같은 점이다.
DOT = {BUSY: "mk ok", WAIT: "mk warn", IDLE: "mk", GONE: "mk open", UNKNOWN: "mk open", LAUNCHING: "mk ok open"}

# 「볼 것」으로 세는 조수 이슈의 줄 — 결과·접음·끊김(시안 7절). 늦은 세션 끔은 사람이 볼 일이 아니라 안 센다.
_SEE_HEADS = (tempsec.RESULT_HEAD, tempsec.FOLD_HEAD, tempsec.LOST_HEAD)
_CHILD_RE = re.compile(r"#(\d+)")
# 「볼 것」으로 세는 조수 대화 행 — 임시 조수를 못 띄워 차례로 넘긴 글(`after` + `temp_*`), 떴는지 모르는 글, 전달 안 된 글.
_SEE_CHATS = "((state='after' AND reason LIKE 'temp\\_%' ESCAPE '\\') OR state IN ('unsure','failed'))"
_TS = "%Y-%m-%dT%H:%M:%S"


def _epoch(stamp):
    """우리 시각 글(`YYYY-MM-DDTHH:MM:SS`, 로컬) → epoch 초, 못 읽으면 None."""
    try:
        return time.mktime(time.strptime(str(stamp)[:19], _TS))
    except (TypeError, ValueError):
        return None


def _ms(v):
    """등록부의 epoch 밀리초 → 초, 0 이면 None."""
    return v / 1000 if v else None


def _tail_rows(sid):
    """그 세션 기록의 꼬리 — 쉬는 세션이 승인 창에 걸렸나·계정 한도에 섰나를 본다(시험이 갈아 끼운다)."""
    path = transcript.path_for(sid) if sid else None
    return transcript.tail_rows(path) if path else []


class _Ctx:
    """한 번의 판이 여러 이슈에 같이 쓰는 값 — 질문 카드가 기다리는 이슈, 열린 권한 요청의 세션. 처음 쓸 때 한 번 읽는다."""

    def __init__(self, conn, registry):
        self.conn, self.registry = conn, registry
        self._cards = self._perms = None

    def cards(self):
        """질문 카드가 답을 기다리는 이슈 번호 → 그 카드 세션 — 산 세션 것만(`decisions.waiting_cards` 와 같은 셈)."""
        if self._cards is None:
            live = None if self.registry is None else {r["sid"] for r in self.registry}
            try:
                self._cards = {c["iid"] for c in permask.card_waits(self.conn, live=live)}
            except Exception:  # noqa: BLE001 — 카드를 못 읽어도 낱말은 선다(등록부가 말하는 것으로)
                self._cards = set()
        return self._cards

    def perms(self):
        """열린 권한 요청 → {세션 id: 만든 때(epoch 초 | None)}."""
        if self._perms is None:
            try:
                self._perms = {r["session_id"]: _epoch(r["created_at"]) for r in permask.open_rows(self.conn) if r["session_id"]}
            except Exception:  # noqa: BLE001
                self._perms = {}
        return self._perms


def _unsure(conn, row):
    """이 임시 조수에 떴는지 모르는 글(`unsure`)이 걸려 있나 — 부모(조수) 대화의 행이다."""
    return bool(row["parent_id"]) and conn.execute(
        "SELECT 1 FROM issue_session_chat WHERE issue_id=? AND state='unsure' AND child_id=? LIMIT 1",
        (int(row["parent_id"]), int(row["id"]))).fetchone() is not None


def _waits(conn, row, sessions, live, ctx):
    """답을 기다리는 근거의 시각들(epoch 초 | None) — 열린 결정, 질문 카드, 권한 요청, 등록부의 「기다림」. 없으면 빈 목록."""
    iid = int(row["id"])
    out = [_epoch(d["created"]) for d in tracker.unanswered_decisions(conn, iid) if d["deferred_at"] is None]   # 메뉴 숫자처럼 밀어 둔 결정은 뺀다
    if iid in ctx.cards():
        out.append(None)
    sids = {s["claude_sid"] for s in sessions if s.get("claude_sid")} | {s["sid"] for s in live if s["sid"]}
    out += [at for sid, at in ctx.perms().items() if sid in sids]
    out += [_ms(r["status_at"]) for r in _regs(ctx.registry, live) if r["status"] == "waiting"]
    return out


def _regs(registry, live):
    """산 묶인 세션(`live`)의 등록부 행들."""
    bgs = {s["bg"] for s in live}
    return [r for r in registry if r["bg"] in bgs]


def _held(live, ctx):
    """쉬는 산 세션 가운데 승인 창에 걸렸거나 계정 한도에 선 것이 있나 → 그 세션의 등록부 행, 없으면 None. 기록 꼬리만 본다
    (`transcript.block` 의 파일 근거 갈래)."""
    for r in _regs(ctx.registry, live):
        rows = _tail_rows(r["sid"])
        if rows and transcript.block(rows, live=True, status=r["status"], state="", asked=False) in ("held", "limit"):
            return r
    return None


def _state(conn, row, ctx):
    """그 이슈(조수나 임시 조수)의 (낱말, 그 낱말이 시작된 epoch 초 | None). 위에서부터 먼저 맞는 것이 이긴다 — 답 기다림이
    작업 중보다 앞이다(단추에서 「볼 것」이 「작업 중」을 이기는 것과 같다, 결정 7)."""
    if ctx.registry is None:
        return UNKNOWN, None
    temp = secretary_ledger.is_temp(row)
    if temp and _unsure(conn, row):
        return UNKNOWN, None
    iid = int(row["id"])
    sessions = tracker.sessions_for(conn, iid)
    live = sessguard.live_bound(conn, iid, ctx.registry)
    waits = _waits(conn, row, sessions, live, ctx)
    if waits:
        known = [w for w in waits if w is not None]
        return WAIT, min(known) if known else None
    regs = _regs(ctx.registry, live)
    busy = [r for r in regs if r["status"] != "idle"]
    if busy:
        return BUSY, _ms(min(r["status_at"] for r in busy)) if all(r["status_at"] for r in busy) else None
    if any(s.get("claude_sid") and sessionchat.waking(s["claude_sid"]) for s in sessions):
        return BUSY, None
    lease = tracker.leases_open(conn, iid)
    if lease:
        return BUSY, _epoch(lease[0]["started"])
    if regs:
        held = _held(live, ctx)
        if held is not None:
            return WAIT, _ms(held["status_at"])
        return IDLE, _ms(max(r["status_at"] for r in regs)) if all(r["status_at"] for r in regs) else None
    if temp and not any(s.get("bg_id") for s in sessions):
        return LAUNCHING, _epoch(row["created"])
    return GONE, None


def word(conn, iid, registry):
    """조수나 임시 조수 이슈 `iid` 의 상태 낱말 — 시안 6절 둘째 표의 여섯 가운데 하나. `registry` 는 등록부의 산 세션 행
    (`sessguard.registry_rows()`), 못 읽었으면 None(→ 「상태 모름」)."""
    row = tracker.get(conn, int(iid))
    if row is None:
        return UNKNOWN
    return _state(conn, row, _Ctx(conn, registry))[0]


def _first_line(text):
    line = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    return line if len(line) <= TAIL_MAX else line[:TAIL_MAX] + "…"


def _tail(conn, iid, since):
    """조수가 작업 중일 때 마지막으로 읽은 사람 글의 첫 줄(결정 20) — 이 일을 시작한 뒤(`since`, 10초 여유) 조수에게 닿은 글
    (`sent`) 가운데 가장 늦은 것. 사람 글로 시작하지 않았거나 언제 시작했는지 모르면 빈 글이다."""
    if since is None:
        return ""
    import screensend                  # 늦은 import — `screensend` 가 이 모듈을 부른다
    r = conn.execute(f"SELECT text FROM issue_session_chat WHERE issue_id=? AND state='sent' AND updated>=? AND {tracker.CHAT_MINE}"
                     " ORDER BY updated DESC, id DESC LIMIT 1",
                     (int(iid), time.strftime(_TS, time.localtime(since - 10)))).fetchone()
    return _first_line(screensend.bare(r["text"])) if r else ""


def _ask(row):
    """임시 조수가 맡은 말 — 제목에서 머리(`[임시 조수] `)를 뗀 요지."""
    title = row["title"] or ""
    return title[len(tempsec.TITLE_HEAD):] if title.startswith(tempsec.TITLE_HEAD) else title


def _seen(conn, iid, user_id):
    return tracker.seen_get(conn, iid, user_id) if user_id is not None else None


def _see(conn, sec_ids, rows, user_id, *, replies=True):
    """「볼 것」(시안 7절) → `(수, 그 가운데 가장 늦은 epoch 초 | None, 마지막 조수 답 첫 줄 | "")`. 세는 것 — ① 조수 이슈 줄
    (결과·접음·끊김) 가운데 그 조수와 그 임시 조수를 본 때 둘 다보다 뒤인 것 ② 조수 대화의 못 띄움·떴는지 모름·전달 안 됨 행
    가운데 조수를 본 때 뒤에 바뀐 것 ③ 「답 기다림」인 조수·임시 조수 수 ④ 조수가 턴 끝에 낸 답 알림(`notification`,
    `kind='other'`, `issue_id`=조수) 가운데 조수를 본 때 뒤의 것(판단 54 — 창을 닫아 둔 동안 온 답, `replies`). 본 때는
    사람마다(`issue_seen`)이고 모르는 사람이면 아무것도 안 본 것으로 센다. ④ 를 세면 `tracker._secretary_news` 도 같은 행을
    봐야 한다 — 안 그러면 창을 열어도 열람이 안 적혀 수가 안 걷힌다."""
    n, ats, last = 0, [], (None, "")
    for r in rows:
        if r["word"] == WAIT:
            n += 1
            ats.append(r["since"])
    child_seen = {}
    for sec in sec_ids:
        cut = _seen(conn, sec, user_id) or ""
        for lg in conn.execute("SELECT at, text FROM issue_log WHERE issue_id=? AND at>? ORDER BY id", (sec, cut)):
            text = lg["text"] or ""
            head = next((h for h in _SEE_HEADS if text.startswith(h + " ")), None)
            m = head and _CHILD_RE.match(text, len(head) + 1)
            if not m:
                continue
            child = int(m[1])
            if child not in child_seen:
                child_seen[child] = _seen(conn, child, user_id) or ""
            if lg["at"] > child_seen[child]:
                n += 1
                ats.append(_epoch(lg["at"]))
        for c in conn.execute(f"SELECT updated FROM issue_session_chat WHERE issue_id=? AND updated>? AND {_SEE_CHATS}",
                              (sec, cut)):
            n += 1
            ats.append(_epoch(c["updated"]))
        if not replies:
            continue
        for nt in conn.execute("SELECT at, title FROM notification WHERE kind='other' AND issue_id=? AND at>?"
                               " ORDER BY at, id", (sec, cut)):
            n += 1
            at = _epoch(nt["at"])
            ats.append(at)
            if last[0] is None or (at is not None and at >= last[0]):
                last = (at, nt["title"])
    known = [a for a in ats if a is not None]
    return n, max(known) if known else None, _first_line(last[1])


def _chat_at(conn, iid):
    """그 조수 대화의 가장 늦은 사람 글(`issue_session_chat.created`) epoch 초 — 없으면 None."""
    r = conn.execute(f"SELECT MAX(created) FROM issue_session_chat WHERE issue_id=? AND {tracker.CHAT_NOT_PRE}",
                     (int(iid),)).fetchone()
    return _epoch(r[0]) if r and r[0] else None


def _label(names, key):
    """조수 열쇠의 화면 이름 — 등록 이름, 「저장소 없음」, 빈 열쇠(저장소를 안 단 옛 조수)는 「안 정함」."""
    if key == repos.NO_REPO:
        return repos.NO_REPO_NAME
    return names.get(key, key) if key else repos.UNDECIDED_NAME


def _quiet(secs, view, home):
    """`choose` 의 2~5줄(볼 것을 안 보는 차례) — 보는 저장소의 조수, 「전체」면 `home` 조수, 최근 사람 글이 있는 조수, 첫 조수."""
    if not secs:
        return None
    want = view if view else home
    hit = next((s for s in secs if s["repo"] == want), None)
    if hit is not None:
        return hit
    chatted = [s for s in secs if s["chat_at"] is not None]
    return max(chatted, key=lambda s: s["chat_at"]) if chatted else secs[0]


def choose(secs, *, view=None, home=secretary.REPO):
    """단추·창이 여는 조수 하나(결정 20243.2 기본값) — 순수 함수. `secs` 는 `board` 의 `secs` 꼴(`repo`·`see`·`see_at`·`chat_at`).

    1. 볼 것이 있는 조수가 있으면 볼 것이 가장 늦게 생긴 조수(판단 45). 2. 보는 저장소(`view`)가 있으면 그 저장소의 조수 —
    지금은 늘 None 이다(#20179 판 4 의 쿠키 자리). 3. 「전체」(`view` 없음)면 관제소(`home`) 조수. 4. 그 조수가 없으면 최근 사람
    글이 있는 조수(판단 46 ③). 5. 그래도 없으면 첫 조수, 조수가 하나도 없으면 None."""
    seeing = [s for s in secs if s["see"]]
    if seeing:
        return max(seeing, key=lambda s: s["see_at"] if s["see_at"] is not None else float("-inf"))
    return _quiet(secs, view, home)


def home_row(conn, rows, *, view=None):
    """볼 것을 세지 않고 고르는 조수 행 — `rows`(`secretary.open_all`) 에 `choose` 의 2~5줄을 쓴다. 없으면 None. 화면 보내기
    (`screensend`)와 `/secretary` 입구가 쓴다 — 볼 것 셈(`board`)은 무겁다."""
    secs = [{"repo": secretary.key_of(r), "chat_at": _chat_at(conn, r["id"]), "row": r} for r in rows]
    got = _quiet(secs, view, secretary.REPO)
    return got["row"] if got else None


def board(conn, user_id, registry, now, *, view=None):
    """조수 판 한 벌 → `{"at", "name", "sec", "temps", "see", "full", "busy", "secs", "repos"}`.

    `secs` 는 열린 조수(`secretary.open_all` — 저장소마다 하나)의 `{id, repo, label, word, since, tail, url, see, see_at, chat_at,
    temps_n, last, kids}` 이다 — `repo` 는 열쇠, `label` 은 저장소 이름, `see` 는 그 조수 몫 볼 것, `see_at` 은 그 가운데 가장 늦은 epoch
    초(없으면 None), `chat_at` 은 그 조수 대화의 가장 늦은 사람 글 epoch 초, `temps_n` 은 안 끝난 자식 임시 조수 수, `last` 는 본 때
    뒤 마지막 조수 답 첫 줄(`TAIL_MAX` 자), `kids` 는 그 조수의 안 끝난 자식 임시 조수 `{id, ask, url}`(창이 판의 `sec` 가 아닌 조수를 골라도
    임시 조수 줄을 펼친다 — 이슈 #20243 작업 8). `repos` 는 고를 저장소 줄 `{key, name, sec}`(`repos.names` 차례, 그 뒤 「저장소 없음」
    조수가 있을 때만 그 줄)이다. `sec` 는 `choose(secs, view=view)` 가 고른 줄(없으면 None), `temps` 는 그 조수의 안 끝난 임시
    조수와 부모 조수가 닫힌 임시 조수(`tempsec.open_rows` 차례, 먼저 맡긴 것이 위)의 `{id, ask, word, since, given, url}` 이다.
    `since` 는 지금 낱말이 시작된 epoch 초(모르면 None), `given` 은 맡긴 때 「HH:MM」. `see` 는 `secs` 의 `see` 합(부모가 닫힌
    임시 조수 몫을 더한다), `busy` 는 고른 조수 낱말이 「작업 중」, `full` 은 조수와 상관없이 안 끝난 임시 조수 전부가 상한
    (`tempsec.CAP`)에 찼다 — 상한은 관제소 전체에 하나다(판단 44). `now` 는 epoch 초이고 그대로 `at` 이다. `user_id` 는 「볼 것」을
    셀 사람(`next_action.reader`), None 이면 아무것도 안 본 사람이다. `view` 는 보는 저장소 — 지금은 늘 None 이다."""
    ctx = _Ctx(conn, registry)
    names = repos.names(conn)
    temps = tempsec.open_rows(conn)
    kids = []                                 # (부모 번호, 줄)
    for t in temps:
        w, since = _state(conn, t, ctx)
        at = _epoch(t["created"])
        kids.append((int(t["parent_id"] or 0), {"id": int(t["id"]), "ask": _ask(t), "word": w, "since": since,
                                                "given": time.strftime("%H:%M", time.localtime(at)) if at is not None else "",
                                                "url": f"{PATH}/{int(t['id'])}"}))
    secs = []
    for row in secretary.open_all(conn):
        iid, key = int(row["id"]), secretary.key_of(row)
        w, since = _state(conn, row, ctx)
        mine = [k for p, k in kids if p == iid]
        s = {"id": iid, "repo": key, "label": _label(names, key), "word": w, "since": since,
             "tail": _tail(conn, iid, since) if w == BUSY else "", "url": f"{PATH}/{iid}"}
        n, see_at, last = _see(conn, [iid], [s] + mine, user_id)
        s.update(see=n, see_at=see_at, chat_at=_chat_at(conn, iid), temps_n=len(mine), last=last,
                 kids=[{"id": k["id"], "ask": k["ask"], "url": k["url"]} for k in mine])
        secs.append(s)
    sec = choose(secs, view=view)
    open_ids = {s["id"] for s in secs}
    lost = [(p, k) for p, k in kids if p not in open_ids]          # 부모 조수가 닫힌 임시 조수 — 어느 조수 줄에도 안 선다
    out = [k for p, k in kids if (sec is not None and p == sec["id"]) or p not in open_ids]
    lost_see = _see(conn, sorted({p for p, _ in lost if p}), [k for _, k in lost], user_id, replies=False)[0] if lost else 0
    by_key = {s["repo"]: s["id"] for s in secs}
    rows = [{"key": k, "name": nm, "sec": by_key.get(k)} for k, nm in names.items() if k != repos.NO_REPO]
    if repos.NO_REPO in by_key:
        rows.append({"key": repos.NO_REPO, "name": repos.NO_REPO_NAME, "sec": by_key[repos.NO_REPO]})
    return {"at": now, "name": NAME, "sec": sec, "temps": out, "see": sum(s["see"] for s in secs) + lost_see,
            "full": len(temps) >= tempsec.CAP, "busy": bool(sec and sec["word"] == BUSY), "secs": secs, "repos": rows}


def dest(conn, *, repo=None, view=None, board=None):
    """`/secretary` 가 갈 곳(결정 10·37, 판단 46) → `("pick"|"go", 주소)`. `repo` 가 있으면(`?repo=`) 그 저장소 조수의 대화
    `("go", "/secretary/<번호>")`, 그 조수가 없으면 `("go", "/secretary/start?repo=<키>")`. `repo` 가 없으면 고를 조수의 안 끝난
    임시 조수나 부모가 닫힌 임시 조수가 있으면 `("pick", None)`(고르기 화면), 아니면 그 조수의 대화(꺼져 있어도, 상태를 못 읽어도),
    열린 조수가 없으면 `("go", secretary.PAGE_PATH)`.

    고를 조수는 `board`(이 함수의 `board` 값)를 주면 그 `sec` — `choose` 의 1줄(볼 것이 가장 늦게 생긴 조수)까지 써서 단추
    (`web/secretary.js`)와 같은 답이고, 임시 조수도 그 판의 `temps` 다. 안 주면 `home_row`(2~5줄, 볼 것은 안 센다)다."""
    if repo:
        row = secretary.find_open(conn, repo)
        if row is not None:
            return "go", f"{PATH}/{int(row['id'])}"
        return "go", f"{secretary.PAGE_PATH}?repo={urllib.parse.quote(repo, safe='')}"
    if board is not None:
        if board["temps"]:
            return "pick", None
        return "go", board["sec"]["url"] if board["sec"] is not None else secretary.PAGE_PATH
    rows = secretary.open_all(conn)
    row = home_row(conn, rows, view=view)
    open_ids = {int(r["id"]) for r in rows}
    mine = int(row["id"]) if row is not None else None
    if any(int(t["parent_id"] or 0) == mine or int(t["parent_id"] or 0) not in open_ids for t in tempsec.open_rows(conn)):
        return "pick", None
    return ("go", f"{PATH}/{mine}") if row is not None else ("go", secretary.PAGE_PATH)


def is_chat(row):
    """`/secretary/<번호>` 로 여는 대화인가 — 조수나 임시 조수 이슈."""
    return secretary_ledger.is_any(row)


# ── 스크립트 없는 고르기 화면(결정 37) ─────────────────────────────────────────────────────────────

def _ago(since, now):
    """도는 시간 「24분째」 — 모르면 빈 글."""
    if since is None:
        return ""
    import sessionlist      # 함수 안 — 화면 한 장만 쓴다
    return sessionlist.run_text(max(0, now - since) // 60, True)


def _row_html(href, dot, first, second):
    return (f'<a class="sec-row" href="{ui.esc(ui.url(href))}"><i class="{dot}" aria-hidden="true"></i>'
            f'<span class="sec-t"><b>{ui.esc(first)}</b><span class="meta">{ui.esc(second)}</span></span></a>')


def _rows(b, voice=False):
    """조수와 임시 조수 줄. `voice` 면 대화 주소에 `voice=1` 을 잇는다(시작 화면에는 녹음할 대화가 없다)."""
    now, q = b["at"], "?voice=1" if voice else ""
    out = []
    if not b["secs"]:
        out.append(_row_html(secretary.PAGE_PATH, "mk open", f"{NAME} · 시작 전", "누르면 시작 화면"))
    for sec in b["secs"]:                       # 조수마다 한 줄, 저장소 이름이 첫 낱말(이슈 #20243)
        second = " · ".join(x for x in (sec["word"], _ago(sec["since"], now), sec["tail"]) if x)
        out.append(_row_html(sec["url"] + q, DOT[sec["word"]], f"{sec['label']} {NAME}", second))
    for t in b["temps"]:
        second = " · ".join(x for x in (t["word"], _ago(t["since"], now), f"{TEMP_NAME}, {t['given']} 맡김") if x)
        out.append(_row_html(t["url"] + q, DOT[t["word"]], t["ask"], second))
    return "".join(out)


def _give_form(token, b):
    """「임시 조수에게 바로 맡기기」 칸(결정 22·23) — 조수가 작업 중일 때만. 셋이 찼으면 칸 대신 까닭 한 줄이다. 맡기기 열쇠
    (`once`)는 그릴 때마다 새로 — 같은 칸을 두 번 내도 임시 조수는 하나다."""
    sec = b["sec"]
    if sec is None or not b["busy"]:
        return ""
    head = f'<h2 class="sec-h">{ui.esc(TEMP_NAME)}에게 바로 맡기기</h2>'
    if b["full"]:
        return f'<div class="card sec-give">{head}<p class="meta">{ui.esc(tempsec.FULL_TEXT)}</p></div>'
    iid = int(sec["id"])
    return (f'<form class="card fd sec-give" action="{ui.esc(ui.url(f"/issues/{iid}/sessionchat"))}" method="post"'
            f' enctype="multipart/form-data" data-draft="temp:{iid}">' + head
            + ui.hidden("token", token) + ui.hidden("when", "temp") + ui.hidden("once", secrets.token_hex(10))
            + f'<textarea name="text" rows="3" required placeholder="{ui.esc(TEMP_NAME)}에게 맡길 일"></textarea>'
            '<input type="file" name="img" multiple>'
            f'<div><button type="submit" class="fd-go">{ui.icon("room_service")}<span>{ui.esc(TEMP_NAME)}에게 보내기</span></button></div>'
            '</form>')


_PICK_CSS = (".sec-pick{display:flex;flex-direction:column;gap:0;padding:0}"
             ".sec-row{display:flex;align-items:center;gap:12px;min-height:56px;padding:8px 16px;color:inherit;text-decoration:none;"
             "border-top:1px solid var(--border)}"
             ".sec-row:first-child{border-top:0}"
             ".sec-row:hover{background:var(--hover,rgba(127,127,127,.08))}"
             ".sec-t{display:flex;flex-direction:column;min-width:0}"
             ".sec-t b,.sec-t .meta{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}"
             ".sec-voice{margin:0 0 12px}"
             ".sec-give{margin-top:12px}.sec-h{font-size:calc(14px * var(--uz, 1));margin:0 0 8px}"
             ".sec-give textarea{width:100%;box-sizing:border-box}")


def render_pick(token, b, voice=False):
    """GET /secretary 의 고르기 화면(결정 37) — 제목 「대화 고르기」, 결정 19·20 의 줄과 결정 22·23 의 맡기는 칸, 보통 화면
    머리와 하단 줄, 30초마다 새로 그린다. `b` 는 `board` 의 값이다. `voice` 는 바로가기 「음성 메시지 — 조수」로 온 것이다(이슈 #20347) —
    고른 대화가 녹음을 시작한다."""
    hint = f'<p class="meta sec-voice">{ui.esc(VOICE_HINT)}</p>' if voice else ""
    body = (f"<style>{ui.FIELD_CSS}{_PICK_CSS}</style>{hint}"
            f'<div class="card sec-pick" role="list">{_rows(b, voice)}</div>{_give_form(token, b)}')
    return ui.page(PICK_TITLE, body, active="/issues", refresh=REFRESH_S)
