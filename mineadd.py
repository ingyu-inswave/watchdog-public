"""「내가 할 일」 한 줄 담기 쓰기 길(이슈 #20152 판 2) — `POST /issues/mine-add`(console 의 `/issues/` POST 사슬이 부른다).

한 줄을 이슈 하나로 담는다 — 담당 「직접」(`owner="me"`)·크기 S·`kind="normal"`, 출처 `("web", "할 일 한 줄")`. 풀기 규칙은
`mineline.parse` 하나다(화면의 `web/mineline.js` 앞 절이 같은 규칙). 화면이 「이렇게 담긴다」로 보인 값(`seen=1` 과 `title`·`due`·
`proj`·`proj_new`·`tag`·`rec`·`gal`)이 오면 그것을 쓰고(값 꼴은 다시 잰다), 원문을 다시 읽은 값과 다르면 답에 `reread: true` 를 싣는다
(1회차 구현자 몫 3 — 그새 프로젝트가 생겼거나 자정을 넘겨도 사람이 본 것이 이긴다). `seen` 이 없으면(JS 없는 폼) 읽은 값을 쓴다.

쓰는 것: 이슈 한 건, 모르는 프로젝트면 프로젝트 한 건(열린 프로젝트에서 빈칸 뗀 이름이 같으면 그것), 갈래 태그(`mine:decide`·
`mine:wait`), 「기다리는 것」이면 기록 한 줄 `WAIT_LINE`(「n일째」가 담은 날부터 센다 — `mine.wait_from`), `~매주` 가
걸렸으면 반복 줄(`tracker.repeat_put`, 판 3 — 팀 이슈엔 안 건다). 등록 기본값 가운데
`prio`·`channel` 만 따르고 `issue.tags`·`issue.owner` 는 **안 쓴다** — 한 줄은 「내가 할 일」의 문이라 담당이 정해져 있고(판단 24),
기본 태그의 `repo:` 는 이 일을 팀 판정(`teamsync.judge`)과 세션 저장소로 데려간다(계획이 정한 것 4).

팀 프로젝트로 담으면 갈래 태그와 기다림 줄을 쓰지 않고(판 1 결정 26 — 내 정리는 남에게 새지 않는다) 되돌리기가 없다
(`tracker.delete` 가 팀 이슈를 거절한다). 되돌리기(`undo=1`)는 그 담기가 만든 것만, 그새 아무것도 붙지 않았을 때만 지운다
(계획이 정한 것 9). `UNDO_MAX_SEC`·같은 제목 10초는 안전 막이라 설정이 아니다.

답은 `fmt=json` 이면 JSON 이다(`mineact` 와 같은 결 — 토큰은 console 라우팅 몫). JS 없는 폼은 성공이면 302
`/issues?t=mine&added=<번호>`(이미 있는 「담김」 알림), 실패면 경고 한 장과 돌아가는 링크."""
import json
import re
import sqlite3
import time
import traceback
from datetime import date

import mine
import mineline
import mineweek
import tracker

PATH = "/issues/mine-add"
SRC_DETAIL = "할 일 한 줄"
SIZE = "S"
UNDO_MAX_SEC = 120            # 되돌리기 창(안전 막이) — 화면의 되돌리기는 10초지만 느린 망에서 늦게 와도 받는다
WAIT_LINE = "[담음] 기다리는 것 · 기다림 시작"
BACK = "/issues?t=mine"

NO_TITLE = "제목이 아직 없다"
PICK = "「{x}」에 맞는 프로젝트가 여럿이다. 고르면 담을 수 있다"
BAD_DUE = "기한 꼴이 틀렸다 — 아무것도 안 담았다"
BAD_PROJ = "프로젝트 이름 꼴이 틀렸다 — 아무것도 안 담았다"
BAD_TAG = "태그 꼴이 틀렸다 — 아무것도 안 담았다"
BAD_GAL = "모르는 갈래다 — 아무것도 안 담았다"
LONG_TITLE = f"제목이 {mineline.TEXT_MAX}자를 넘는다 — 아무것도 안 담았다"
FAIL = "담지 못했다. 친 글은 그대로 있다"
DUP = "방금 담은 것과 같다 — 다시 담지 않았다"
ADDED = "「{sec}」에 담았다"
MADE = ". 프로젝트 「{name}」도 만들었다"
TEAM_NO_UNDO = ". 팀 이슈라 되돌리기가 없다 — 정보에서 닫는다"
WEEK = ". {word}"                                   # 「. 매주 월·목」(판 3 계획이 정한 것 12)
TEAM_NO_WEEK = ". 팀 이슈라 매주는 걸지 않았다"

UNDONE = "되돌렸다 — 이슈를 지웠다"
UNDONE_PROJ = "되돌렸다 — 이슈와 프로젝트 「{name}」를 지웠다"
UNDO_LOG = "그새 기록이 붙어 지우지 않았다. 정보에서 닫는다"
UNDO_SESSION = "그새 세션이 붙어 지우지 않았다. 정보에서 닫는다"
UNDO_TEAM = "팀 이슈라 지우지 않는다. 정보에서 닫는다"
UNDO_OLD = "담은 지 오래돼 되돌리지 않는다. 정보에서 닫는다"
UNDO_GONE = "이미 없다"
UNDO_BAD = "되돌릴 값이 맞지 않다. 아무것도 바꾸지 않았다"
UNDO_FAIL = "되돌리지 못했다. 아무것도 바뀌지 않았다"

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TAG = re.compile(r"^[^\s,:]{1,40}$")
_GAL_TAG = {"decide": mine.TAG_DECIDE, "wait": mine.TAG_WAIT}
# 프로젝트가 그 담기 뒤 무엇이든 얻었으면 되돌리기가 지우지 않는다(`project_delete` 가 지우는 표 — 연결은 이 이슈 것을 먼저 걷는다)
_PROJECT_TABLES = ("issue_project", "project_rev", "project_file", "project_person", "project_milestone")


class _Refuse(Exception):
    def __init__(self, said, code=400):
        super().__init__(said)
        self.said, self.code = said, code


def _f(form, key):
    return (form.get(key) or [""])[0]


def _json(code, **body):
    return code, json.dumps(body, ensure_ascii=False), ""


def _today():
    return date.fromisoformat(tracker.today_str())


def _ago(sec):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - sec))


def project_names(conn, order=None):
    """열린 프로젝트(`state='active'`) 이름 — 한 줄 담기 아래 프로젝트 단추와 풀기(`mineline.parse`)가 쓰는 차례.

    `order` 가 None 이면 사람 설정 `mine.proj_order`. `recent` 은 담당 「직접」 이슈가 그 프로젝트에 마지막으로 생긴 때 늦은 순,
    그런 이슈가 없는 프로젝트는 뒤(최근 고친 순) — 계획이 정한 것 11. `name` 은 가나다 순."""
    if order is None:
        import auth
        import defaults
        order = defaults.get(conn, "mine.proj_order", auth.acting_user())
    rows = conn.execute(
        "SELECT p.id, p.name, MAX(i.created) AS last FROM project p"
        "  LEFT JOIN issue_project ip ON ip.project_id = p.id"
        "  LEFT JOIN issue_task i ON i.id = ip.issue_id AND i.owner = 'me'"
        " WHERE p.state = 'active' GROUP BY p.id"
        " ORDER BY last IS NULL, last DESC, p.updated DESC, p.id").fetchall()
    names = [r["name"] for r in rows]
    return sorted(names) if order == "name" else names


def _values(form, names, today):
    """담을 값 dict(`title`·`due`·`proj`·`tag`·`rec`·`gal`·`reread`) — 꼴이 틀리면 `_Refuse`. `rec` 은 매주 요일 글자(판 3)다 —
    빈 값이거나 `mineweek.valid` 꼴이고, 있으면 기한(첫 차례)이 있어야 한다."""
    lit = [x for x in _f(form, "lit").split("\n") if x]
    text = _f(form, "text")[:mineline.TEXT_MAX * 2]
    r = mineline.parse(text, names, today, lit)
    read = {"title": r["title"], "due": r["due"], "proj": "" if r["pick"] else r["proj"], "tag": r["tag"],
            "rec": r["rec"]}
    if _f(form, "seen") == "1":
        v = {"title": " ".join(_f(form, "title").split()), "due": _f(form, "due").strip(),
             "proj": _f(form, "proj").strip(), "tag": _f(form, "tag").strip(), "rec": _f(form, "rec").strip()}
    else:
        if r["pick"]:
            raise _Refuse(PICK.format(x=r["raw"].get("proj", "")))
        v = dict(read)
    gal = _f(form, "gal") or "todo"
    if gal not in mine.GAL_WORD:
        raise _Refuse(BAD_GAL)
    if not v["title"]:
        raise _Refuse(NO_TITLE)
    if len(v["title"]) > mineline.TEXT_MAX:
        raise _Refuse(LONG_TITLE)
    if v["due"]:
        try:
            ok = bool(_DATE.match(v["due"])) and date.fromisoformat(v["due"]) is not None
        except ValueError:
            ok = False
        if not ok:
            raise _Refuse(BAD_DUE)
    if v["rec"] and (not mineweek.valid(v["rec"]) or not v["due"]):
        raise _Refuse(BAD_DUE)
    if v["proj"]:
        b = mineline.bare(v["proj"])
        if not b or re.fullmatch(r"[0-9]+", b) or len(b) > mineline.NAME_MAX:   # 숫자만은 ASCII 로 잰다(풀기의 `#숫자` 와 같게)
            raise _Refuse(BAD_PROJ)
    if v["tag"] and not _TAG.match(v["tag"]):
        raise _Refuse(BAD_TAG)
    v["gal"] = gal
    v["reread"] = any(v[k] != read[k] for k in ("title", "due", "proj", "tag", "rec"))
    return v


def _key_for(conn, name):
    """새 프로젝트 키 — 이름(소문자)이 `PROJECT_KEY_RE` 에 맞고 비었으면 그것, 아니면 `p-<가장 큰 id + 1>`(쓰였으면 하나씩 올린다)."""
    low = name.lower()
    if tracker.PROJECT_KEY_RE.fullmatch(low) and tracker.project_get(conn, low) is None:
        return low
    n = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM project").fetchone()["n"]
    while tracker.project_get(conn, f"p-{n}") is not None:
        n += 1
    return f"p-{n}"


def _project(conn, name):
    """(프로젝트 id, 이번에 만들었나). 쓰기 잠금을 쥐고 열린 프로젝트에서 빈칸 뗀 이름이 같은 것을 찾고 없으면 만든다 — 같은
    이름을 동시에 담아도 뒤에 온 쪽은 앞이 만든 것을 찾는다(계획이 정한 것 5)."""
    b = mineline.bare(name)
    conn.execute("BEGIN IMMEDIATE")
    try:
        for r in conn.execute("SELECT id, name FROM project WHERE state='active' ORDER BY id"):
            if mineline.bare(r["name"]) == b:
                return r["id"], False
        pid = tracker.project_create(conn, _key_for(conn, name), " ".join(name.split()))   # 커밋하며 잠금을 푼다
        if pid is None:
            raise sqlite3.IntegrityError("프로젝트를 만들지 못했다")
        return pid, True
    finally:
        if conn.in_transaction:
            conn.rollback()


def _is_team(conn, pids):
    """고른 프로젝트가 팀 프로젝트인가 — 합류하지 않은 콘솔은 늘 거짓(`teamsync.judge`)."""
    if not pids:
        return False
    import teamsync  # 늦은 import — 팀 판정만 쓴다
    return bool(teamsync.judge(conn, "", list(pids), None))


def _sec(gal, due, today, *, rec="", lead=None):
    """담은 뒤 설 구획 — 매주가 걸렸으면(`rec`) 문턱이 `lead`(설정 `mine.week_lead`)다(판 3)."""
    return mine.section_of({"gal": gal, "pin": False, "due": due or None, "rc": False, "closed": False,
                            "rec": rec, "lead": lead}, today)


def _fail(form, code, said):
    if _f(form, "fmt") == "json":
        return _json(code, ok=False, said=said)
    import ui
    body = ui.alert("담지 못했다", said, "") + f'<p><a href="{ui.addr(BACK)}">「내가 할 일」로 돌아가기</a></p>'
    return code, ui.page("내가 할 일", body, active="/issues"), ""


def handle_add(form):
    """POST /issues/mine-add — 폼 `text`·`lit`(글로 둔 조각, 줄바꿈으로 이음)·`gal`(`todo|decide|wait`)·`seen` 과 본 값·`fmt`.
    `undo=1` 이면 되돌리기(`_undo`).

    답(json): 성공 200 `{"ok": true, "iid", "sec", "said", "reread", "undo": {"undo","iid","pid","lid"} | null}`, 같은 제목
    10초 안 200 `{"ok": true, "iid", "dup": true, "said", "undo": null, "sec"}`, 거절 400·DB 오류 500 `{"ok": false, "said"}`."""
    if _f(form, "undo") == "1":
        return _undo(form)
    today = _today()
    json_out = _f(form, "fmt") == "json"
    try:
        conn = tracker.connect()
        try:
            names = project_names(conn)
            import mineweekact
            lead = mineweekact.lead(conn)
            try:
                v = _values(form, names, today)
            except _Refuse as e:
                return _fail(form, e.code, e.said)
            dup = tracker.recent_by_title(conn, v["title"])
            if dup is not None:
                row = tracker.get(conn, dup)
                rep = tracker.repeat_get(conn, dup) if row else None
                sec = _sec(mine.gallery(row["tags"] or "") if row else "todo", row["due"] if row else None, today,
                           rec=(rep or {}).get("days") or "", lead=lead)
                if not json_out:
                    return 200, "", f"{BACK}&added={dup}"
                return _json(200, ok=True, iid=dup, dup=True, said=DUP, undo=None, sec=sec)
            pid, made = (None, False)
            if v["proj"]:
                pid, made = _project(conn, v["proj"])
            team = _is_team(conn, [pid] if pid else [])
            gal = "todo" if team else v["gal"]
            import defaults
            d = defaults.load(conn, "issue")
            tags = tracker.norm_tags(",".join(x for x in (v["tag"], _GAL_TAG.get(gal, "")) if x))
            src = None if tracker.src_kind_now() == "cli" else ("web", SRC_DETAIL)
            iid = None
            try:
                iid = tracker.create(conn, v["title"], due=v["due"] or None, tags=tags, prio=d["issue.prio"], kind="normal",
                                     channel=d["issue.channel"], size=SIZE, owner="me", src=src,
                                     projects=[pid] if pid else ())
            except Exception:  # noqa: BLE001 — 무엇으로 터지든 막 만든 프로젝트를 남기지 않는다(리뷰 Minor 4)
                traceback.print_exc()
                iid = None
            if iid is None:
                if made:
                    if conn.in_transaction:
                        conn.rollback()
                    tracker.project_delete(conn, pid)
                return _fail(form, 500, FAIL)
            # 여기부터 이슈는 이미 커밋됐다 — 뒤의 일이 터져도 「담지 못했다」로 답하지 않는다. 그러면 사람이 다시 담아(10초가
            # 지나면) 두 벌이 생긴다. 그 이슈로 답하고 되돌리기만 내놓지 않는다(무엇이 남았는지 확실하지 않다, 리뷰 Minor 3)
            pname = " ".join(v["proj"].split())
            lid, sure, weekly = 0, True, False
            try:
                pname = tracker.project_get(conn, pid)["name"] if pid else ""
                if gal == "wait":
                    tracker.add_log(conn, iid, WAIT_LINE)
                lid = conn.execute("SELECT COALESCE(MAX(id), 0) AS n FROM issue_log WHERE issue_id=?", (iid,)).fetchone()["n"]
                import teamrange
                team = team or teamrange.is_team_id(conn, "issue", iid)
                if v["rec"] and not team:
                    # 매주 반복 줄(판 3) — 팀 이슈엔 안 건다(판단 48, `issue_repeat` 은 개인 이슈만). 이슈 커밋 뒤라 이 꼬리에 둔다
                    tracker.repeat_put(conn, iid, days=v["rec"])
                    weekly = True
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                sure = False
        finally:
            if conn.in_transaction:
                conn.rollback()
            conn.close()
    except sqlite3.Error:
        return _fail(form, 500, FAIL)
    if not json_out:
        return 200, "", f"{BACK}&added={iid}"
    sec = _sec(gal, v["due"], today, rec=v["rec"] if weekly else "", lead=lead)
    week = (TEAM_NO_WEEK if team else WEEK.format(word=mineweek.word(v["rec"])) if weekly else "") if v["rec"] else ""
    said = (ADDED.format(sec=mine.SEC_NAME[sec]) + (MADE.format(name=pname) if made else "") + week
            + (TEAM_NO_UNDO if team else ""))
    undo = None if team or not sure else {"undo": "1", "iid": iid, "pid": pid if made else "", "lid": lid}
    # `proj` 는 담은 프로젝트 이름 — 화면이 새로 생긴 이름을 쪽 안 목록(`data-mol-proj`)에 더한다(리뷰 Minor 5)
    return _json(200, ok=True, iid=iid, sec=sec, said=said, reread=v["reread"], undo=undo, proj=pname)


def _has(conn, sql, *args):
    return conn.execute(sql, args).fetchone() is not None


def _undo(form):
    """한 줄 담기 되돌리기 — 계획이 정한 것 9. 쓰기 잠금을 쥐고 잰다: 출처가 한 줄이고 `UNDO_MAX_SEC` 안이고, 담은 뒤 기록 줄
    (`id > lid`)·세션·리포트·첨부·결정·후속이 없을 때만 `issue_project` 줄을 걷고 `tracker.delete`. 프로젝트는 그 담기가 만들었고
    (`pid`, `UNDO_MAX_SEC` 안에 생긴 것) 다른 연결·판본·첨부·담당자·일정이 없을 때만 `tracker.project_delete`.

    답: 200 `{"ok": true, "said"}`, 안 지움 409, 없음 404, 꼴이 틀림 400, DB 오류 500 — 모두 `{"ok", "said"}`."""
    iid_s, pid_s, lid_s = _f(form, "iid"), _f(form, "pid"), _f(form, "lid") or "0"
    if (not re.fullmatch(r"[0-9]{1,12}", iid_s) or not re.fullmatch(r"[0-9]{0,12}", pid_s)
            or not re.fullmatch(r"[0-9]{1,12}", lid_s)):
        return _json(400, ok=False, said=UNDO_BAD)
    iid, lid = int(iid_s), int(lid_s)
    pid = int(pid_s) if pid_s else None
    pname = ""
    try:
        conn = tracker.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT id, src_detail, created FROM issue WHERE id=?", (iid,)).fetchone()
            if row is None:
                return _json(404, ok=False, said=UNDO_GONE)
            import teamrange
            if teamrange.is_team_id(conn, "issue", iid):
                return _json(409, ok=False, said=UNDO_TEAM)
            if row["src_detail"] != SRC_DETAIL or (row["created"] or "") < _ago(UNDO_MAX_SEC):
                return _json(409, ok=False, said=UNDO_OLD)
            if _has(conn, "SELECT 1 FROM issue_session WHERE issue_id=?", iid):
                return _json(409, ok=False, said=UNDO_SESSION)
            if (_has(conn, "SELECT 1 FROM issue_log WHERE issue_id=? AND id>?", iid, lid)
                    or _has(conn, "SELECT 1 FROM issue_report WHERE issue_id=?", iid)
                    or _has(conn, "SELECT 1 FROM issue_file WHERE issue_id=?", iid)
                    or _has(conn, "SELECT 1 FROM issue_decision WHERE issue_id=?", iid)
                    or _has(conn, "SELECT 1 FROM issue WHERE parent_id=?", iid)):
                return _json(409, ok=False, said=UNDO_LOG)
            conn.execute("DELETE FROM issue_project WHERE issue_id=?", (iid,))
            try:
                tracker.delete(conn, iid)                        # 커밋한다
            except tracker.TeamRecordLocked:
                return _json(409, ok=False, said=UNDO_TEAM)
            if pid is not None:
                p = conn.execute("SELECT name, created FROM project WHERE id=?", (pid,)).fetchone()
                if (p is not None and (p["created"] or "") >= _ago(UNDO_MAX_SEC)
                        and not any(_has(conn, f"SELECT 1 FROM {t} WHERE project_id=?", pid) for t in _PROJECT_TABLES)):
                    tracker.project_delete(conn, pid)            # 커밋한다
                    pname = p["name"]
        finally:
            if conn.in_transaction:
                conn.rollback()
            conn.close()
    except sqlite3.Error:
        return _json(500, ok=False, said=UNDO_FAIL)
    return _json(200, ok=True, said=UNDONE_PROJ.format(name=pname) if pname else UNDONE)
