"""connectstart — 「내 도구 이어 붙이기」 세션 한 번에 띄우기(이슈 #20434 판 4).

사람이 이미 쓰는 도구 폴더를 주면 관제소가 `[내 도구 잇기] <폴더 경로>` 이슈를 만들고(같은 제목의 열린 이슈가 있으면 그
이슈) 본문에 지침을 싣고 세션을 띄운다. 세션은 `watchdog:connect` 스킬로 폴더를 읽어 겹침 표를 만들고, 잇는 단계를 결정 카드로
묻고, 승인한 것만 잇는다. 길은 셋이다 — 화면 설정 「내 도구 잇기」 카드(폼 토큰), API `POST /api/connect/start`(헤더 토큰),
CLI `bin/connect`(API 를 부른다). 셋 다 `start` 하나를 지난다.

기술지원 시작(`fieldstart`)을 줄인 꼴이다 — 저장소는 고르지 않고(사이트 기본 저장소), 살려 둠은 켜지 않고, 모드는 보통(처리)이다.
조사 전용 모드(`probe`)는 닫기와 행동을 막아 맞지 않는다. 도구 폴더는 읽기만 하고, 본문 지시가 저장소 코드 변경과
merge-request 를 막는다. 발사는 사람 발사의 알맹이(`issues._launch_core`)를 그대로 쓰고 산 세션 가드 뒤다 — 사람이 누른
단추·명령 자체가 확인이다.
"""
import json
import os
import sqlite3
import threading
import urllib.parse

import config
import fieldstart
import issues
import launchmode
import repo_pick
import repos
import tracker
import ui
import wdhome

TAG = "도구잇기"
TITLE_HEAD = "[내 도구 잇기]"
PATH = "/settings/connect"
API_PATH = "/api/connect/start"
LOG_HEAD = "[내 도구 잇기 시작]"
BACK = "/settings#sec-connect"
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "connect-tools.md")
FOLDER_MAX = 400
NAME_MAX = 60
# 발사 칸 — 기술지원 시작과 같은 고정 꼴이고, 방향(`mode`)만 띄울 때 자동 차례(`launchmode.auto`)로 채운다. 설정 항목이 아니다(사람 단추가 곧 확인).
LAUNCH_OPTS = {"model": "opus", "effort": "high", "ctx_max": 90, "notify": 1,
               "skip_perms": 1, "perm_mode": "", "mode": ""}
# 「찾기 → 만들기 → 가드 → 발사」를 한 줄로 세운다 — 이유는 `fieldstart._START_LOCK` 과 같다(세션 행은 발사가 돌아온 뒤에 기록된다).
_START_LOCK = threading.Lock()


class Refused(Exception):
    """입력이 틀렸거나 시작할 수 없다 — 아무것도 만들거나 바꾸지 않았다. 글은 사람에게 그대로 보인다. `code` 는 HTTP 상태."""

    def __init__(self, text, code=400):
        super().__init__(text)
        self.code = code


def clean_folder(raw, home=None):
    """도구 폴더 — 앞뒤 공백을 걷고 `~` 를 펼쳐 실경로로 → 글. 틀리면 `Refused`.

    절대경로여야 하고(`~` 는 펼친다) 읽을 수 있는 폴더여야 한다. 관제소 상태 자리(`wdhome`)와 그 안, 그리고 그 자리를 품은
    윗 폴더(`~`·`/`)는 도구 폴더가 아니다 — 토큰·DB 가 든 곳을 세션이 훑게 하지 않는다. 중괄호는 발사문 자리표시(`{wd_…}`)와 섞이므로 막는다."""
    raw = (raw or "").strip()
    if not raw:
        raise Refused("도구 폴더가 비었다")
    if len(raw) > FOLDER_MAX:
        raise Refused(f"도구 폴더 경로가 {FOLDER_MAX}자를 넘는다({len(raw)}자)")
    if any(ord(c) < 0x20 or ord(c) == 0x7f for c in raw):
        raise Refused("도구 폴더 경로에 줄바꿈·제어 문자가 있다")
    if "{" in raw or "}" in raw:
        raise Refused("도구 폴더 경로에 중괄호를 쓸 수 없다")
    path = raw
    if raw == "~" or raw.startswith("~/"):
        path = (home or os.path.expanduser("~")).rstrip("/") + raw[1:]
    if not os.path.isabs(path):
        raise Refused(f"절대경로로 적는다: {raw}")
    real = os.path.realpath(path)
    if not os.path.isdir(real):
        raise Refused(f"폴더가 없다: {real}")
    if not os.access(real, os.R_OK | os.X_OK):
        raise Refused(f"폴더를 읽을 수 없다: {real}")
    state = os.path.realpath(wdhome.root())
    if real == state or real.startswith(state.rstrip("/") + "/"):
        raise Refused("관제소 상태 자리는 도구 폴더가 아니다")
    if real == "/" or state.startswith(real.rstrip("/") + "/"):
        raise Refused(f"관제소 상태 자리(토큰·DB)를 품은 폴더는 도구 폴더가 아니다: {real} — 도구가 든 폴더를 직접 적는다")
    return real


def title_for(folder, home=None):
    """제목은 폴더 경로다(홈은 `~` 로) — 이름만 쓰면 부모가 다른 같은 이름 폴더 둘이 한 이슈로 묶인다. 길면 앞을 자른다."""
    home = (home or os.path.expanduser("~")).rstrip("/")
    path = folder.rstrip("/") or folder
    if home and (path == home or path.startswith(home + "/")):
        path = "~" + path[len(home):]
    return f"{TITLE_HEAD} {path if len(path) <= NAME_MAX else '…' + path[-(NAME_MAX - 1):]}"


def render_body(folder, iid, template=None):
    """지침 틀의 `{{issue}}`·`{{folder}}` 를 채운다. 폴더(사람 글)는 맨 뒤에 채운다 — 폴더 글 속 자리표시가 다시 채워지지 않게."""
    if template is None:
        with open(TEMPLATE, encoding="utf-8") as f:
            template = f.read()
    return template.replace("{{issue}}", str(int(iid))).replace("{{folder}}", folder)


def folder_mark(folder):
    """본문이 도구 폴더를 적은 꼴(`render_body` 가 쓰는 틀의 그 줄) — 제목은 긴 경로를 앞에서 자르니 같은 이슈인지는 이 줄로 가른다."""
    return f"도구 폴더는 `{folder}` 다."


def find_open(conn, title, folder):
    """같은 제목이고 `done` 이 아니고 본문이 같은 폴더(`folder_mark`)를 적은 도구잇기 이슈 — 가장 새것 한 행, 없으면 None.
    제목은 길면 잘려 꼬리가 같은 두 경로가 같아질 수 있어 본문 줄까지 맞아야 같은 이슈다."""
    mark = folder_mark(folder)
    for r in conn.execute("SELECT id, tags, body FROM issue_task WHERE title=? AND state<>'done' ORDER BY id DESC", (title,)):
        if TAG in (r["tags"] or "").split(",") and mark in (r["body"] or ""):
            return tracker.get(conn, r["id"])
    return None


def _create(conn, folder, title):
    """이슈를 만들고 번호로 본문을 채운다 → 행. 담당은 `me`. 저장소는 「저장소 없음」(`repo:none`)이다 — 이 세션은 저장소 코드를
    고치지 않고 도구 폴더를 읽기만 하니 중립 작업 폴더에서 뜬다. 표지가 없으면 저장소를 안 정한 이슈라 발사가 409 로 거절한다(사본 콘솔 실측)."""
    iid = tracker.create(conn, title, tags=f"{TAG},repo:{repos.NO_REPO}", owner="me", size="S", inherit_req=False)
    if iid is None:
        raise Refused("이슈를 만들지 못했다")
    tracker.update(conn, iid, body=render_body(folder, iid))
    tracker.set_launch_preset(conn, iid, model=LAUNCH_OPTS["model"], effort=LAUNCH_OPTS["effort"])
    return tracker.get(conn, iid)


def start(conn, folder, *, launch=None, guard=None):
    """이어 붙이기 세션 시작 한 번 → 결과 사전. 시작할 수 없으면 `Refused` 를 올린다(아무것도 안 만들고 안 바꿨다).

    칸: `issue`·`created`·`launched`·`existing`(산 세션이 있어 안 띄웠다)·`bg`·`folder`·`note`. 띄우지 못했으면 `refused`(가드·자리
    거절 — 아무것도 안 떴다) 또는 `failed`(시도했는데 실패)가 서고 `reason`·`maybe`(떠 있을 수도 있다)가 실린다 — 이슈는
    남는다(다시 부르면 같은 이슈에 띄운다). `launch`·`guard` 는 시험이 갈아 끼우는 자리다. `sqlite3.Error` 는 올린다."""
    folder = clean_folder(folder)
    launch = launch or issues._launch_core
    guard = guard or fieldstart._guard
    with _START_LOCK, tracker.manual_launch():   # 사람 발사 — 세션이 부른 CLI 는 빼고
        return _start_locked(conn, folder, launch, guard)


def _start_locked(conn, folder, launch, guard):
    title = title_for(folder)
    row = find_open(conn, title, folder)
    created = row is None
    out = {"issue": None if created else row["id"], "created": created, "launched": False, "existing": False,
           "bg": "", "folder": folder, "note": ""}
    if created:
        try:
            repos.check_pick(conn, repos.NO_REPO, LAUNCH_OPTS["model"])   # 중립 작업 폴더에서 못 뜨면 이슈를 만들기 전에 거절한다
        except repos.PickRefused as e:
            raise Refused(repo_pick.refusal_text(e, "아무것도 만들지 않았다"), e.code) from None
    v = guard(conn, out["issue"])
    if not v.ok and not v.live:
        if created:
            raise Refused(f"{v.reason}. 아무것도 만들지 않았다", 409)
        return {**out, "refused": True, "reason": v.reason}
    if created:
        row = _create(conn, folder, title)
        out["issue"] = row["id"]
    iid = row["id"]
    if v.live:
        out.update(existing=True, bg=v.live[0]["bg"])
        return out
    opts = dict(LAUNCH_OPTS, mode=launchmode.auto(conn, row))
    res = launch(conn, iid, row, opts, issues.session_prompt(row, opts["mode"]))
    if res.kind != "ok":
        issues._log_launch_fail(conn, iid, res.reason, res.maybe, res.unsure)
        key = "refused" if res.kind == "refuse" else "failed"
        return {**out, key: True, "reason": res.reason, "maybe": res.maybe, "bg": res.bg or ""}
    out.update(launched=True, bg=res.bg)
    tracker.add_log(conn, iid, f"{LOG_HEAD} 세션 {res.bg} · 폴더 {folder}")
    return out


def issue_url(iid):
    return f"{config.OPS_SVC_BASE.rstrip('/')}/issues/{int(iid)}"


# ── API·화면 손잡이 ───────────────────────────────────────────────────────


_ANSWER = ("issue", "launched", "existing", "bg", "folder")


def _run(folder):
    """(코드, 결과 사전) — 입력 오류 400, 거절 409, 발사 실패 502(떠 있을 수도 있으면 500), DB 오류 500."""
    try:
        conn = tracker.connect()
        try:
            got = start(conn, folder)
        finally:
            conn.close()
    except Refused as e:
        return e.code, {"ok": False, "error": str(e)}
    except sqlite3.Error as e:
        return 500, {"ok": False, "error": f"DB 오류 — {e}"}
    obj = {"ok": True, "url": issue_url(got["issue"]), **{k: got[k] for k in _ANSWER}}
    if got.get("refused"):
        return 409, {**obj, "ok": False, "error": got["reason"]}
    if got.get("failed"):
        return (500 if got.get("maybe") else 502), {**obj, "ok": False, "error": got["reason"], "maybe": bool(got.get("maybe"))}
    return 200, obj


def parse_body(raw, content_type=""):
    """API 본문 → 폴더 글. JSON(`application/json`) 또는 폼 인코딩. JSON 이 깨졌으면 `Refused`."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else (raw or "")
    if "json" in (content_type or "").lower():
        try:
            obj = json.loads(text or "{}")
        except ValueError:
            raise Refused("JSON 본문을 못 읽었다") from None
        if not isinstance(obj, dict):
            raise Refused("JSON 본문은 객체여야 한다")
        return str(obj.get("folder") or "")
    return (urllib.parse.parse_qs(text, keep_blank_values=True).get("folder") or [""])[0]


def handle_api(raw, content_type=""):
    """POST /api/connect/start → (코드, 응답 사전). 응답 칸 `{ok, issue, url, launched, existing, bg, folder}`, 실패면 `error`
    (이슈가 있으면 나머지 칸도)."""
    try:
        folder = parse_body(raw, content_type)
    except Refused as e:
        return 400, {"ok": False, "error": str(e)}
    return _run(folder)


def handle_form(form):
    """POST /settings/connect(화면 폼, 토큰은 라우트가 쟀다) → (코드, 본문, 302 목적지). 띄웠거나 이미 있으면 그 이슈 상세로,
    그 밖은 알림 화면이다."""
    code, obj = _run((form.get("folder") or [""])[0])
    if obj.get("ok"):
        return 302, "", f"/issues/{int(obj['issue'])}"
    back = (f'<p class="meta"><a href="{ui.addr("/issues/%d" % int(obj["issue"]))}">이슈 #{int(obj["issue"])} 열기</a>'
            " — 이슈는 남아 있다.</p>" if obj.get("issue") else "")
    if obj.get("maybe"):
        why = (f"세션 {obj.get('bg') or '(id 모름)'} 이 떠 있을 수도 있다 — /sessions?view=rounds 에서 확인해라. "
               "기록이 없어 다시 누르면 중복 세션이 뜬다")
    elif obj.get("issue"):
        why = "고친 뒤 다시 누르면 같은 이슈에 띄운다"
    else:
        why = ""
    body = (ui.alert("이어 붙이기 세션을 띄우지 못했다", obj.get("error") or f"HTTP {code}", why) + back
            + f'<p class="meta"><a href="{ui.addr(BACK)}">설정으로 돌아가기</a></p>')
    return code, ui.page("내 도구 잇기", body, active="/settings"), ""
