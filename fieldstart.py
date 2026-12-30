"""fieldstart — 기술지원 세션 한 번에 띄우기(이슈 #2022).

외근 아침에 사람이 하던 다섯 손(이슈 만들기, 지침 붙이기, 발사 폼 고르기, 살려 둠 켜기, 담당 지정)을 한 번으로
접는다. 길은 셋이다 — 화면 `/field`(폼 토큰), API `POST /api/field/start`(헤더 토큰), CLI `bin/field-start`(API 를
부른다). 셋 다 `start` 하나를 지난다.

- 이슈 제목은 `[기술지원] <날짜> <사이트>` 이고 태그 `기술지원`(+ 사이트 설정 `[field] tags`)이 붙는다. 같은 제목의
  열린 기술지원 이슈가 있으면 새로 만들지 않는다 — 산 세션까지 있으면 띄우지도 않고 그 세션을 알려 준다.
- 저장소는 고른 것이 이긴다(이슈 #20028 결정 68~75, `specs/2026-12-07-repos-screen-mockups/pan2/decisions.md`). 새 이슈는 그 저장소로
  만들고, 있는 이슈는 `repo:` 만 갈아 끼운다(`repos.pick`). 화면은 반드시 고르고, 안 보낸 API·CLI 는 있는 이슈의 값이나 설정 값을
  쓴다. 화면은 값이 다를 때만 누르기 전에 무엇이 바뀌는지 말한다 — 글은 `notice` 가 짓고 쪽에 실어 `web/field.js` 가 고른다.
- 본문은 `prompts/field-support.md` 를 채운 것이다(정본은 이슈 #1896 본문).
- 발사는 사람 발사의 알맹이(`issues._launch_core`)를 그대로 쓴다 — 조사만·opus·high·상한 90·알림·권한 생략.
  산 세션 가드(`sessguard.check_start`)를 지난 뒤다. 프리플라이트 확인 화면은
  건너뛴다 — 사람이 누른 단추·명령 자체가 확인이다.
- 뜨면 관제소가 살려 둠을 켠다(`issues._keep_session`) — 세션이 첫 턴에 스스로 켜던 단계를 걷었다.

산 세션에 기록·첨부를 넘기는 길(`sessionchat.forward`)은 이 태그(`FIELD_TAG`)를 본다.
"""
import datetime
import json
import os
import re
import sqlite3
import sys
import threading
import urllib.parse

import config
import issues
import repo_pick
import repo_state
import repos
import sessguard
import sitecfg
import tracker
import ui

FIELD_TAG = "기술지원"
TITLE_HEAD = f"[{FIELD_TAG}]"
PATH = "/field"
START_PATH = "/field/start"
API_PATH = "/api/field/start"
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "field-support.md")
SITE_MAX = 40
LOG_HEAD = "[기술지원 시작]"
# 기술지원 창 목록의 빈 꼴 한 줄과 「새 창」 줄 — 이슈 화면 기술지원 탭(이슈 #20145 판단 34·35)에서 옮겨 왔다(이슈 #20243 판 3 작업 13).
# `/field` 창 목록(작업 16)이 다시 쓴다 — 「새 창」 줄의 글은 판단 40 의 낱말이다
FIELD_EMPTY = "열린 기술지원 창이 없다"
FIELD_NEW = "새 기술지원 창"
# 발사 칸 — 화면 발사 폼에서 고르던 값(이슈 #1896 「발사 방법」). `issues.handle_session_launch` 가 검증한 꼴 그대로다.
LAUNCH_OPTS = {"model": "opus", "effort": "high", "ctx_max": 90, "notify": 1,
               "skip_perms": 1, "perm_mode": "", "mode": "probe"}
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_TITLE_RE = re.compile(r"\[" + FIELD_TAG + r"\] \d{4}-\d{2}-\d{2} (.+)")
RECENT_SITES = 10
# 「찾기 → 만들기 → 가드 → 발사 → 살려 둠」을 한 줄로 세운다(머지 전 리뷰 Important). 산 세션 가드는 세션 행이 있어야
# 서는데 그 행은 발사(최대 수십 초)가 돌아온 뒤에 기록된다 — 그 사이 두 번째 누름·두 번째 터미널이 가드를 지나
# 같은 이슈에 살려 둠 켠 세션이 둘 뜬다. 콘솔은 한 프로세스라 모듈 잠금이면 닫힌다.
_START_LOCK = threading.Lock()
# 빠른 명령(이슈 #2395) — 기술지원 이슈의 대화 입력칸에 뜨는 목록의 정본이다. (명령 낱말, 목록에 보일 설명, 입력칸에 넣을 글).
# 지침 본문의 「빠른 명령」 절(`{{quick}}`)도 이 표로 채운다 — 화면이 넣는 글과 세션이 알아듣는 글이 한 자리에서 나온다.
# 「마무리」 글은 지침 「마무리」 절의 트리거와 같아야 한다(그물 `tests/test_fieldstart.py`).
QUICK = (
    ("마무리", "현장 마무리 이슈 띄우기", "마무리"),
    ("고쳐", "고쳐 줘 — 코드 수정·패치", "고쳐 줘"),
    ("패치", "패치 만들어 줘", "패치 만들어 줘"),
    ("답장", "고객에게 보낼 답변 초안", "고객에게 보낼 답변 초안을 만들어 줘"),
    ("메모", "현장 메모로 남기기", "이걸 [현장 메모]로 남겨 줘: "),
)


# 저장소를 안 골랐는데 설정 `[field] tags` 에 `repo:` 가 없을 때의 거절 글(이슈 #20179).
NO_FIELD_REPO = "기술지원 창의 저장소 꼬리표가 없다 — site.toml [field] tags 에 repo:<키> 를 둔다"


class Refused(Exception):
    """입력이 틀렸거나 시작할 수 없다 — 아무것도 만들거나 바꾸지 않았다. 글은 사람에게 그대로 보인다. `code` 는 HTTP 상태."""

    def __init__(self, text, code=400):
        super().__init__(text)
        self.code = code


def title_for(site, date):
    return f"{TITLE_HEAD} {date} {site}"


def clean_site(raw):
    """사이트 이름 — 앞뒤 공백을 걷고 1~40자, 제어 문자·줄바꿈·중괄호 없음. 틀리면 `Refused`.

    중괄호를 막는 까닭: 사이트는 지침 본문에 그대로 실리고 발사문 채우기(`prompt_pieces.fill_machine`)가 `{wd_…}`
    꼴을 자리표시로 읽는다 — 채우지 못한 자리표시가 남으면 실행기가 발사를 거절한다."""
    site = (raw or "").strip()
    if any(ord(c) < 0x20 or ord(c) == 0x7f for c in site):
        raise Refused("사이트 이름에 줄바꿈·제어 문자가 있다")
    site = " ".join(site.split())   # 안쪽 공백도 하나로 — 「한빛  은행」과 「한빛 은행」은 같은 제목이다
    if not site:
        raise Refused("사이트 이름이 비었다")
    if len(site) > SITE_MAX:
        raise Refused(f"사이트 이름이 {SITE_MAX}자를 넘는다({len(site)}자)")
    if "{" in site or "}" in site:
        raise Refused("사이트 이름에 중괄호를 쓸 수 없다")
    return site


def clean_date(raw, today=None):
    """`YYYY-MM-DD` 이고 실제 날짜. 비면 오늘(로컬). 틀리면 `Refused`."""
    raw = (raw or "").strip()
    if not raw:
        return (today or datetime.date.today()).isoformat()
    if not _DATE_RE.fullmatch(raw):
        raise Refused(f"날짜는 YYYY-MM-DD 꼴이다: {raw}")
    try:
        datetime.date.fromisoformat(raw)
    except ValueError:
        raise Refused(f"없는 날짜다: {raw}") from None
    return raw


def extra_tags():
    """사이트 설정 `[field] tags` — 기술지원 이슈에 더 붙일 태그(예 `repo:…` 로 발사 자리를 고른다)."""
    v = sitecfg.get("field.tags", "")
    return v if isinstance(v, str) else ""


def is_field(row):
    """기술지원 이슈인가 — 태그 목록에 `FIELD_TAG` 가 있다(`find_open`·`sessionchat.forward` 와 같은 잣대)."""
    try:
        tags = row["tags"] if row is not None else ""
    except (KeyError, IndexError, TypeError):
        tags = ""
    return FIELD_TAG in (tags or "").split(",")


def quick_commands(issue_row):
    """기술지원 이슈의 빠른 명령 → `[{"cmd", "desc", "text"}]`(`QUICK` 차례), 기술지원 이슈가 아니면 `[]`. 대화 면이 입력칸
    목록으로 그린다 — 읽기만 한다."""
    if not is_field(issue_row):
        return []
    return [{"cmd": cmd, "desc": desc, "text": text} for cmd, desc, text in QUICK]


def quick_block():
    """지침 「빠른 명령」 절의 목록 줄 — `QUICK` 에서 짓는다(입력칸에 들어오는 글 그대로)."""
    return "\n".join(f"- 「{text.strip()}」 — {desc}" for _cmd, desc, text in QUICK)


def render_body(site, date, iid, template=None):
    """지침 템플릿의 `{{issue}}`·`{{date}}`·`{{quick}}`·`{{site}}` 를 채운다. 사이트(사람 글)는 맨 뒤에 채운다 — 사이트 글
    속의 자리표시가 다시 채워지지 않게."""
    if template is None:
        with open(TEMPLATE, encoding="utf-8") as f:
            template = f.read()
    return (template.replace("{{issue}}", str(int(iid))).replace("{{date}}", date)
            .replace("{{quick}}", quick_block()).replace("{{site}}", site))


def find_open(conn, title):
    """같은 제목이고 `done` 이 아닌 기술지원 이슈 — 가장 새것 한 행, 없으면 None."""
    for r in conn.execute("SELECT id, tags FROM issue_task WHERE title=? AND state<>'done' ORDER BY id DESC",
                          (title,)):
        if FIELD_TAG in (r["tags"] or "").split(","):
            return tracker.get(conn, r["id"])
    return None


def recent_sites(conn, limit=RECENT_SITES):
    """최근 기술지원 이슈 제목에서 뽑은 사이트 이름(새것부터, 겹침 없이) — 화면 입력칸의 보기 목록."""
    out = []
    for (title,) in conn.execute("SELECT title FROM issue_task WHERE title LIKE ? ORDER BY id DESC LIMIT 200",
                                 (TITLE_HEAD + " %",)):
        m = _TITLE_RE.fullmatch(title or "")
        if m and m.group(1) not in out:
            out.append(m.group(1))
            if len(out) >= limit:
                break
    return out


def _guard(conn, iid):
    """산 세션 가드(`sessguard.check_start`)의 답. 아직 이슈가 없으면(`iid` None) 세션 등록부를 읽을 수 있는지만 본다."""
    if iid is not None:
        return sessguard.check_start(conn, iid, there=None)      # 발사(`issues._launch_core`)가 앞 회차가 돈 PC 를 고른다(이슈 #20676)
    try:
        sessguard.registry_rows()
    except sessguard.RegistryError as e:
        return sessguard.Verdict(False, f"세션 레지스트리를 못 읽었다 — {e}", error=str(e))
    return sessguard.Verdict(True)


def _check_repo(conn, repo, row):
    """띄울 수 있는 저장소인가 — 아니면 `Refused`. `repo` 가 비면 새 이슈가 쓸 설정 값(`[field] tags` 의 `repo:`)을 본다(있는
    이슈의 값은 발사 자리가 본다). 설정에 꼬리표가 없으면 사이트 기본 저장소로 떨어지지 않고 거절한다(이슈 #20179)."""
    key = repo
    if not key:
        if row is not None:
            return
        key = repos.tag_repo(extra_tags())
        if not key:
            raise Refused(NO_FIELD_REPO, 409)
    try:
        repos.check_pick(conn, key, LAUNCH_OPTS["model"])
    except repos.PickRefused as e:
        kept = row is not None and e.code == 409
        raise Refused(repo_pick.refusal_text(e, "아무것도 바꾸지 않았다" if kept else "아무것도 만들지 않았다"), e.code) from None


def _create(conn, site, date, title, repo=""):
    """이슈를 만들고 번호로 본문을 채운다 → 행. 담당은 `me`(담당이 비면 이슈 정리자가 「처리」로 띄운다)."""
    tags = ",".join(t for t in (FIELD_TAG, extra_tags()) if t)
    iid = tracker.create(conn, title, tags=repos.swap_tag(tags, repo) if repo else tags, owner="me", size="S", inherit_req=False)
    if iid is None:
        raise Refused("이슈를 만들지 못했다")
    tracker.update(conn, iid, body=render_body(site, date, iid))
    tracker.set_launch_preset(conn, iid, model=LAUNCH_OPTS["model"], effort=LAUNCH_OPTS["effort"])
    return tracker.get(conn, iid)


def start(conn, site, date="", *, repo="", open_only=False, launch=None, guard=None, today=None):
    """기술지원 시작 한 번 → 결과 사전. 시작할 수 없으면 `Refused` 를 올린다(아무것도 안 만들고 안 바꿨다).

    `repo` 는 고른 저장소 키이고 비면 안 고른 것이다(있는 이슈의 값, 새 이슈면 설정 값). `open_only` 는 화면이 「열기」라고 말한
    제출이다 — 그새 세션이 끝났어도 띄우지 않고, 이슈가 닫혔으면 새로 만들지 않는다. 차례는 저장소 검사, 산 세션 가드, 저장소
    갈아 끼우기, 발사다. 가드가 산 세션 없이 거절하면 저장소도 그대로다.

    칸: `issue`·`created`(이번에 만들었나)·`launched`·`existing`(산 세션이 있어 안 띄웠다)·`bg`·`kept`(살려 둠을
    켰나)·`note`. 저장소 칸은 `repo`(키)·`repo_name`·`repo_at`(「관제소에서」)·`repo_note`(왜 그 저장소인가)·`live_at`(산 세션이 도는
    자리, 못 읽었으면 빈 글)·`prev`(바꾸기 전 태그 키, 태그가 없었으면 빈 글, 풀리는 저장소가 안 바뀌었으면 None)다. 띄우지
    못했으면 `refused`(가드·자리 거절 — 아무것도 안 떴다) 또는 `failed`(시도했는데 실패)가 서고 `reason`·`maybe`(떠 있을 수도
    있다)가 실린다 — 이슈와 바꾼 저장소는 남는다(다시 부르면 같은 이슈에 띄운다).

    `launch`·`guard` 는 시험이 갈아 끼우는 자리다(기본 `issues._launch_core`·`_guard`). `sqlite3.Error` 는 올린다."""
    site = clean_site(site)
    date = clean_date(date, today)
    launch = launch or issues._launch_core
    guard = guard or _guard
    with _START_LOCK, tracker.manual_launch():   # 사람 발사 — 팀 번호 이슈의 담당을 넘겨받는다(세션이 부른 CLI 는 빼고)
        return _start_locked(conn, site, date, (repo or "").strip(), open_only, launch, guard)


def _keep(conn, iid, bg, out):
    """살려 둠을 켜고(멱등) 결과를 `out` 에 싣는다 → 켰나."""
    try:
        kept, _cancelled = issues._keep_session(conn, iid, bg)
    except sqlite3.Error as e:
        kept, out["note"] = False, f"살려 둠을 켜지 못했다 — {e}"
    out["kept"] = kept
    if not kept:
        out["note"] = out["note"] or f"살려 둠을 켜지 못했다 — 세션 {bg} 행이 없다"
    return kept


def _at(name):
    return repo_state.josa(name, "에서", "에서")


def _to(name):
    return repo_state.josa(name, "으로", "로")


def _live_name(live):
    """산 세션이 도는 자리의 이름(`repo_pick.state` 의 `live`) — 저장소, 어느 것도 아니면 경로, 못 읽었으면 빈 글."""
    return live["repo"]["name"] if live["repo"] else live["path"]


def _settle_repo(conn, row, repo, created, live, out):
    """있는 이슈면 저장소를 갈아 끼우고 저장소 칸을 채운다 → 이슈 행. 「바뀌었나」는 태그가 아니라 풀리는 저장소로 잰다."""
    iid, named = row["id"], repos.names(conn)
    was = repos.repo_key_for(conn, iid)
    if live:
        at = _live_name(repo_pick.state(conn, row, repo_state.judge_all(conn), live)["live"])
        out["live_at"] = _at(at) if at else ""
    if repo and not created:
        got = repos.pick(conn, iid, repo, where=repo_pick.WHERE_FIELD)
        if got["changed"]:
            import sessionlist  # 함수 안 — 순환 회피(`drop_list_cache` 머리말)
            sessionlist.drop_list_cache()
            row = tracker.get(conn, iid)
        if was != repo:
            out["prev"] = got["prev"]
    key = repos.repo_key_for(conn, iid)
    name = named.get(key, key)
    note = (f"{_at(named.get(was, was))} 바꿈" if out["prev"] is not None and was else "고른 값" if repo
            else "이슈에 정해진 값" if not created and repos.tag_repo(row["tags"]) else "설정 기본값")
    out.update(repo=key, repo_name=name, repo_at=_at(name) if name else "", repo_note=note)
    return row


def _start_locked(conn, site, date, repo, open_only, launch, guard):
    title = title_for(site, date)
    row = find_open(conn, title)
    _check_repo(conn, repo, row)
    created = row is None
    out = {"issue": None if created else row["id"], "created": created, "launched": False, "existing": False, "bg": "",
           "kept": False, "note": "", "repo": "", "repo_name": "", "repo_at": "", "repo_note": "", "live_at": "", "prev": None}
    if created and open_only:
        raise Refused("열려던 기술지원 이슈가 그새 닫혔다. 아무것도 만들지 않았다", 409)
    v = guard(conn, out["issue"])
    if not v.ok and not v.live:
        if created:
            raise Refused(f"{v.reason}. 아무것도 만들지 않았다", 409)
        return {**out, "refused": True, "reason": v.reason}
    if created:
        row = _create(conn, site, date, title, repo)
        out["issue"] = row["id"]
    iid = row["id"]
    try:
        row = _settle_repo(conn, row, repo, created, v.live, out)
    except repos.PickRefused as e:               # 검사와 갈아 끼우기 사이에 저장소가 꺼졌다
        raise Refused(repo_pick.refusal_text(e, "아무것도 바꾸지 않았다"), e.code) from None
    if v.live:
        # 산 세션이 있다 — 띄우지 않되 살려 둠은 다시 켠다(멱등). 첫 발사 때 못 켰거나 손으로 띄운 세션이면
        # 「살아 있다」고 답한 뒤 배치 정리가 멈춘다(머지 전 리뷰 Minor).
        out.update(existing=True, bg=v.live[0]["bg"])
        _keep(conn, iid, out["bg"], out)
        return out
    if open_only:
        return out
    res = launch(conn, iid, row, dict(LAUNCH_OPTS), issues.session_prompt(row, LAUNCH_OPTS["mode"]))
    if res.kind != "ok":
        issues._log_launch_fail(conn, iid, res.reason, res.maybe, res.unsure)
        key = "refused" if res.kind == "refuse" else "failed"
        # 떠 있을 수도 있으면 세션 id 를 싣는다 — 기록이 없어 가드가 못 보니, 다시 누르면 중복이다.
        return {**out, key: True, "reason": res.reason, "maybe": res.maybe, "bg": res.bg or ""}
    out.update(launched=True, bg=res.bg)
    if _keep(conn, iid, res.bg, out):
        tracker.add_log(conn, iid, f"{LOG_HEAD} 세션 {res.bg} — 살려 둠 켬")
    else:
        tracker.add_log(conn, iid, f"{LOG_HEAD} 세션 {res.bg} — {out['note']}")
    return out


def issue_url(iid):
    return f"{config.OPS_SVC_BASE.rstrip('/')}/issues/{int(iid)}"


# ── API·화면 손잡이 ───────────────────────────────────────────────────────


_ANSWER = ("issue", "launched", "existing", "bg", "kept", "note", "repo", "repo_name", "repo_at", "repo_note", "live_at")


def _run(site, date, repo="", *, open_only=False):
    """(코드, 결과 사전, 바꾸기 전 태그 키 또는 None) — 입력 오류 400, 거절 409, 발사 실패 502(떠 있을 수도 있으면 500), DB 오류 500."""
    try:
        conn = tracker.connect()
        try:
            got = start(conn, site, date, repo=repo, open_only=open_only)
        finally:
            conn.close()
    except Refused as e:
        return e.code, {"ok": False, "error": str(e)}, None
    except sqlite3.Error as e:
        return 500, {"ok": False, "error": f"DB 오류 — {e}"}, None
    prev = got["prev"]
    obj = {"ok": True, "url": issue_url(got["issue"]), "repoed": prev is not None, **{k: got[k] for k in _ANSWER}}
    if got.get("refused"):
        return 409, {**obj, "ok": False, "error": got["reason"]}, prev
    if got.get("failed"):
        return (500 if got.get("maybe") else 502), {**obj, "ok": False, "error": got["reason"],
                                                    "maybe": bool(got.get("maybe"))}, prev
    return 200, obj, prev


def parse_body(raw, content_type=""):
    """API 본문 → (site, date, repo). JSON(`application/json`) 또는 폼 인코딩. JSON 이 깨졌으면 `Refused`."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else (raw or "")
    if "json" in (content_type or "").lower():
        try:
            obj = json.loads(text or "{}")
        except ValueError:
            raise Refused("JSON 본문을 못 읽었다") from None
        if not isinstance(obj, dict):
            raise Refused("JSON 본문은 객체여야 한다")
        return tuple(str(obj.get(k) or "") for k in ("site", "date", "repo"))
    form = urllib.parse.parse_qs(text, keep_blank_values=True)
    return tuple((form.get(k) or [""])[0] for k in ("site", "date", "repo"))


def handle_api(raw, content_type=""):
    """POST /api/field/start → (코드, 응답 사전). 응답 칸 `{ok, issue, url, launched, existing, bg, kept, note}` 와 저장소 칸
    `{repo, repo_name, repo_at, repo_note, live_at, repoed}`(뜻은 `start`, `repoed` 는 풀리는 저장소가 바뀌었나), 실패면
    `error`(이슈가 있으면 나머지 칸도)."""
    try:
        site, date, repo = parse_body(raw, content_type)
    except Refused as e:
        return 400, {"ok": False, "error": str(e)}
    return _run(site, date, repo)[:2]


def handle_form(form):
    """POST /field/start(화면 폼, 토큰은 라우트가 쟀다) → (코드, 본문, 302 목적지). 띄웠거나 이슈를 열면 그 이슈 상세로, 그 밖은 알림
    화면이다. 저장소를 바꿨으면 `repoed=<바꾸기 전 태그 키>&repoed_kind=open|launched` 를 싣는다 — 이슈 상세가 알림을 낸다."""
    site, date, repo, opens = ((form.get(k) or [""])[0] for k in ("site", "date", "repo", "open"))
    if repo.strip():
        code, obj, prev = _run(site, date, repo, open_only=opens == "1")
    else:
        code, obj, prev = 400, {"ok": False, "error": "어느 저장소 일인지 고른다"}, None
    if obj.get("ok"):
        kind = "launched" if obj["launched"] else "open"
        tail = "" if prev is None else "?" + urllib.parse.urlencode({"repoed": prev, "repoed_kind": kind})
        return 302, "", f"/issues/{int(obj['issue'])}{tail}"
    back = (f'<p class="meta"><a href="{ui.addr("/issues/%d" % int(obj["issue"]))}">이슈 #{int(obj["issue"])} 열기</a>'
            " — 이슈는 남아 있다.</p>" if obj.get("issue") else "")
    changed = f"저장소는 {_to(obj['repo_name'])} 바뀌어 있다. " if prev is not None else ""
    if obj.get("maybe"):
        why = (f"{changed}세션 {obj.get('bg') or '(id 모름)'} 이 떠 있을 수도 있다 — /sessions?view=rounds 에서 확인해라. "
               "기록이 없어 다시 누르면 중복 세션이 뜬다")
    elif changed:
        why = changed + "고친 뒤 다시 누르면 같은 이슈에 거기서 띄운다."
    elif not obj.get("issue"):
        why = ""
    elif code == 409:
        why = "거절 사유를 풀고 다시 눌러라 — 같은 이슈에 띄운다"
    else:
        why = "고친 뒤 다시 눌러라 — 같은 이슈에 띄운다"
    body = (ui.alert("기술지원 세션을 띄우지 못했다", obj.get("error") or f"HTTP {code}", why) + back
            + f'<p class="meta"><a href="{ui.addr(PATH)}">기술지원 시작으로 돌아가기</a></p>')
    return code, ui.page("기술지원", body, active="/field"), ""


def notice(st, ran, j):
    """안내 칸의 본문(pan2 3.1절) — 이슈의 저장소를 판정 `j` 의 저장소로 바꾸면 무엇이 되나. `st` 는 `repo_pick.state` 의 값, `ran` 은
    세션을 띄운 적이 있나."""
    to, now = _to(j["name"]), st["repo"]
    left = " 앞 세션이 만든 파일은 옛 폴더에 남는다." if ran else ""
    if st["live"]:
        at = _live_name(st["live"])
        out = ((f"{_at(at)} 계속 돈다." if at else "지금 세션 폴더를 못 읽었다.")
               + f" 여기서는 새로 띄우지 않고 이슈의 저장소만 {to} 바꾼다. 새로 띄우는 세션부터 새 폴더에서 돈다.")
    elif now is None:
        out = (f"등록되지 않은 저장소({st['key']})로 정해져 있다." if st["key"] else f"{repos.UNDECIDED}.") + f" 시작하면 {to} 바꿔 띄운다."
    elif not now["can_launch"]:
        out = f"{_to(now['name'])} 정해져 있는데 지금은 거기서 세션을 못 띄운다. 시작하면 {to} 바꿔 새로 띄운다.{left}"
    elif ran:
        out = f"{_at(now['name'])} 돌던 세션은 끝났다. 시작하면 {to} 바꿔 새로 띄운다.{left}"
    else:
        out = f"{_to(now['name'])} 정해져 있고 아직 띄운 세션이 없다. 시작하면 {to} 바꿔 띄운다."
    if st["team_issue"]:
        return out + " 팀 이슈라 바꾼 값이 팀 서버로도 간다."
    if st["loses_team"] and not j["team"]:
        return out + " 개인 저장소로 바꾸면 이 이슈의 「팀으로 올리기」가 사라진다. 팀 서버로 가는 것은 없다."
    return out


def _open_issues(conn, judged):
    """열린 기술지원 이슈마다 화면이 쓸 것 `{"<날짜> <사이트>": {id, key, live, href, head, say}}` — `say` 는 다른 저장소 키마다의
    `notice` 다. 같은 제목이면 `find_open` 처럼 새것이다. 세션 등록부를 못 읽으면 빈 사전이다 — 산 세션이 있는지 모르는 채 말하지 않는다."""
    try:
        rows = sessguard.registry_rows()
    except sessguard.RegistryError:
        return {}
    out = {}
    for iid, title in conn.execute("SELECT id, title FROM issue_task WHERE title LIKE ? AND state<>'done' ORDER BY id DESC",
                                   (TITLE_HEAD + " %",)).fetchall():
        row, name = tracker.get(conn, iid), title[len(TITLE_HEAD) + 1:]
        if name in out or not _TITLE_RE.fullmatch(title) or not is_field(row):
            continue
        st = repo_pick.state(conn, row, judged, sessguard.live_bound(conn, iid, rows))
        ran = any(x.get("origin") in sessguard.BOUND_ORIGINS for x in tracker.sessions_for(conn, iid))
        out[name] = {"id": iid, "key": st["key"], "live": bool(st["live"]), "href": ui.url(f"/issues/{iid}"),
                     "head": f"#{iid} 세션이 살아 있다" if st["live"] else repo_state.josa(f"#{iid}", "이", "가") + " 이미 있다",
                     "say": {j["key"]: notice(st, ran, j) for j in judged if j["can_launch"] and j["key"] != st["key"]}}
    return out


def _data_script(obj):
    """쪽에 싣는 JSON — `<` 를 이스케이프해 이름 속 `</script>` 가 빠져나가지 못한다."""
    return ('<script type="application/json" data-fd-data>'
            + json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c") + "</script>")


# 폰 「이 화면」 칸(`ui.page(acts=…)`, 판단 40) — 숨은 단추 `[data-pact="fw-open"]` 를 대신 누른다. 그 단추는 폼을 늘 펴고 사이트 칸에
# 초점을 준다 — 목록 맨 위 「새 기술지원 창」 줄은 펴고 접는 단추라 그것을 누르면 연 폼이 도로 접힌다(리뷰 M1)
FIELD_ACTS = (("new", FIELD_NEW, "add", "fw-open"),)


def _windows(now):
    """창 목록 HTML(이슈 #20243 판 3 작업 16) — 흐름 행은 이슈 화면과 같은 재료(`flow.collect(branches=False, pins=True)`, 세션 목록 10초
    캐시)에서 기술지원 행만 쓴다. 읽기만 한다. 못 모으면 목록 자리에 경고 상자 하나 — 시작 폼은 산다."""
    import flow       # 함수 안 — flow → merge_queue → batch → issues 순환(`issues.handle_pin` 과 같은 까닭)
    import flow_view
    import fieldwin
    try:
        conn = tracker.connect()
        try:
            conn.execute("PRAGMA query_only=1")
            got = flow.collect(conn, branches=False, pins=True)
            got.pop("notes", None)
            got.pop("stale", None)
            frows = {int(r["iid"]): r for r in flow.rows(**got) if r.get("iid") is not None and flow_view.tab_of(r) == "field"}
            wins = fieldwin.order(fieldwin.collect(conn, frows, now=now))
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 목록만 접는다
        print(f"[field] 창 목록을 모으지 못했다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return ui.alert("기술지원 창 목록을 모으지 못했다", f"{type(e).__name__}: {e}", "시작 폼은 쓸 수 있다. 잠시 뒤 새로 고친다")
    return wins


def render_page(token, *, today=None, now=None):
    """GET /field — 맨 위 시작 폼(사이트·날짜·저장소·안내 칸·시작 단추), 그 아래 정리 띠와 기술지원 창 목록(`fieldwin.render`, 판단 31). 여는
    길은 DB 에 쓰지 않고 git 을 부르지 않는다. 스크립트가 없으면 안내 칸 없이 같은 폼이 같은 서버 규칙을 지난다. 폰은 목록 맨 위 「새 기술지원 창」
    줄을 누르면 폼이 그 자리에 펴진다(판단 40, 스크립트가 없으면 늘 펴져 있다). `now` 는 시험이 주는 지금(datetime, 기본 지금)이다."""
    try:
        conn = tracker.connect()
        try:
            conn.execute("PRAGMA query_only=1")
            sites, judged = recent_sites(conn), repo_state.judge_all(conn)
            tails, opened = repo_pick.team_tails(conn, judged), _open_issues(conn, judged)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 못 읽은 것은 화면이 말한다
        print(f"[field] 저장소를 읽지 못했다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return ui.page("기술지원", ui.alert("저장소를 읽지 못했다", f"{type(e).__name__}: {e}", "잠시 뒤 새로 고친다"), active="/field")
    now = now or datetime.datetime.now()
    today = today or now.date()
    day = today.isoformat()
    import fieldwin
    wins = _windows(now)
    listing = wins if isinstance(wins, str) else fieldwin.render(wins, token=token, today=today)
    opts = "".join(f'<option value="{ui.esc(s)}"></option>' for s in sites)
    names = {j["key"]: {"at": f"{j['name']}에서 시작", "to": _to(j["name"])} for j in judged if j["can_launch"]}
    picks = (repo_pick.options(judged, None, tails=tails, name="repo", box=True, no_repo=False) if judged else
             f'<p class="rk-tail">등록된 저장소가 없다. <a href="{ui.url("/repos")}">저장소 화면 열기</a></p>')
    body = (f"<style>{ui.REPOPICK_CSS}{ui.FIELD_CSS}</style>"
            f'<button type="button" class="fw-new" aria-expanded="false" aria-controls="fd-wrap">{ui.icon("add")}'
            f'<span><b>{ui.esc(FIELD_NEW)}</b><small>{ui.esc(_new_hint())}</small></span></button>'
            '<button type="button" data-pact="fw-open" hidden tabindex="-1">새 기술지원 창 열기</button>'
            # 누른 단추를 「띄우는 중」으로 잠그는 것은 셸의 `submit_guard.js` 다(`data-launch`). 정본은 서버 잠금 `_START_LOCK`
            f'<div class="fd-wrap" id="fd-wrap"><form class="card fd" action="{ui.base()}{START_PATH}" method="post" data-field data-launch data-draft="field">'
            + ui.hidden("token", token) + ui.hidden("open", "")
            + '<p class="fd-lead">오늘 나가는 고객사 이름과 저장소를 고르고 누르면 기술지원 이슈를 만들고(있으면 그 이슈) 조사만 세션을 '
            '띄운 뒤 살려 둠을 켠다. 그 이슈의 세션 대화로 사진·파일을 보내면 된다. 이미 산 세션이 있으면 새로 띄우지 '
            '않고 그 이슈로 간다.</p>'
            '<div class="fd-two"><label class="fd-f"><span>사이트</span>'
            f'<input type="text" name="site" required maxlength="{SITE_MAX}" list="field-sites" '
            # 실패 화면에서 돌아오면 적은 것이 다시 선다 — 폼의 `data-draft`(web/keep.js)가 되살린다
            'placeholder="고객사 이름"></label>'
            f'<label class="fd-f"><span>날짜</span><input type="date" name="date" value="{ui.esc(day)}"></label></div>'
            f'<datalist id="field-sites">{opts}</datalist>'
            f'<div class="fd-f"><span>어느 저장소 일인가</span>{picks}</div>'
            f'<div><div role="status"><div class="rk-note" data-fd-note hidden><h3>{ui.icon("info")}<span></span></h3><p></p>'
            '<a class="rk-btn" href="" hidden></a></div></div>'
            f'<button type="submit" class="fd-go">{ui.icon("support_agent")}<span>기술지원 시작</span></button></div></form></div>'
            + listing + _data_script({"repos": names, "issues": opened}) + f"<script>{ui.FIELD_JS}</script>")
    return ui.page("기술지원", body, active="/field", acts=FIELD_ACTS)


def _new_hint():
    import fieldwin
    return fieldwin.NEW_HINT
