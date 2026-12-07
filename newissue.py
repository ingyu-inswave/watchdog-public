"""newissue — 이슈 화면 「새 이슈 판」(이슈 #2344 판 3, spec `specs/2026-12-04-issues-find-design.md`).

사람이 첫 말과 파일을 넣고 이슈를 만들며 바로 세션 대화를 시작하는 자리다(판단 22~30·45). 차례별·만든 순·상태별 세 보기가
같은 판 하나를 쓴다 — 보기마다의 오른쪽 판(차례별 패널·만든 순 판)에 끼우지 않고 스스로 선다(1180px 이상 오른쪽 440px 판,
그 아래 아래 시트 92%). 판의 폼은 **서버가 그린다**: JS 가 없으면 `#new`(`:target`)가 판을 세우고 같은 폼이 302 로 간다
(r1 점검 문항 7 끝 문장). JS(`web/newissue.js`)는 그 폼을 덧입힌다 — 첨부 줄·끌어 놓기·붙여넣기·차례 줄·실패 이어 하기·쓰던 글.

- `button()` — 도구줄 오른쪽 「새 이슈」(`data-wd-new`, 1180px 아래 숨김 — 폰·좁은 창은 FAB 「새 이슈」, 문항 28).
- `block(token, back)` — 판 폼 한 벌 + 스크립트. 띄우기 기본값 한 줄은 설정 `launch.*` 에서 읽는다(판단 25).
- `preset(judged, key, want)` — 저장소 화면에서 여는 판에 채울 글과 저장소(이슈 #20028 판 4). `block(…, preset)` 이 같은 폼에 저장소 줄을
  더하고 글을 채운다. 주소에는 이름만 있고 글은 지금 판정에서 다시 만든다. 마치거나 닫으면 저장소 화면으로 돌아간다(폼 칸 `home`).
- `handle_post(fields, files)` — `POST /issues/new` 의 multipart 한 번 길: 담기 → 첨부 올리기 → (모두 올랐을 때만) 띄우기·다듬기.
  urlencoded(빠른등록 폼·CLI `bin/issue-new`)는 종전 `issues.handle_create` 가 그대로 받는다(`console._post_issue_new` 가 가른다).
- `upfail_alert(log_entries)` — JS 없는 길에서 첨부가 실패했을 때 상세 첨부 카드 위에 서는 알림(`?upfail=1#files`).

글 칸은 `textarea name=text` 하나다 — 첫 줄 제목·나머지 본문(`inbox._split`, 판단 23). `input[name=title]` 을 쓰지 않는다: 키 층
`focusTitle`(web/keys.js)이 지금 화면의 빠른등록 칸을 찾는 이름이다. CSS 는 `web/shell.css` 「새 이슈 판」 절."""
import sqlite3

import defaults
import inbox
import issue_file
import issues
import repo_pick
import repos
import tracker
import ui

PATH = "/issues/new"
NEW_HREF = "/issues#new"
SRC_DETAIL = "새 이슈 판"
FAIL_HEAD = "[첨부 실패]"
NO_LAUNCH_TAIL = " — 세션은 띄우지 않았다"
TITLE_MISSING = "첫 줄(제목)을 적어야 담을 수 있다"
NEW_TIP = "새 이슈 — 첫 말과 파일을 넣고 바로 세션을 띄운다 (n)"
CLOSE_TIP = "닫기 — 쓰던 글과 첨부는 남는다"
REPOS_PATH = "/repos"                               # `repos_page.PATH` 와 같은 값(그물 `tests/test_newissue_2344.py`)
PC_NOTE = "세션이 대신할 수 없는 일이다. 담아 두면 PC 에서 이 이슈를 열어 적힌 대로 하면 된다."
PRESET_CLOSE_TIP = "닫기 — 쓰던 글은 남는다"           # 쪽이 바뀌어 첨부는 안 남는다
# 선언 파일이 없는 폴더 — 아직 등록되지 않아 어느 저장소의 손볼 것도 아니다. 폴더는 사람이 적는다
MANIFEST_TODO = {"id": "manifest", "title": "저장소 선언 파일 올리기", "pc": True, "body": (
    f"폴더: \n아래를 {repos.DEFAULT_MANIFEST} 로 기본 브랜치에 올린다. base 는 기본 브랜치 이름, cmd 는 머지 전에 돌릴 시험 명령이다.\n\n"
    + repos.MIN_MANIFEST.strip())}
REFINE_NOTE = ("다듬어 담기는 담은 뒤 AI 세션이 명확한 이슈로 다시 써 계보에 올리고 원 이슈를 닫는다. 클로드에게는 처리 주체를 "
               "클로드로 정한다. 둘 다 첨부는 이 이슈에 붙고 작업 세션은 띄우지 않는다.")


def _mb(n):
    """한도 글자 — 상수가 MB 배수라 정수 MB 로 적는다(「200MB」). `issue_file._size_label` 은 「200.0MB」다."""
    mb = n / (1024 * 1024)
    return f"{int(mb)}MB" if mb == int(mb) else f"{mb:.1f}MB"


def limits_text():
    """첨부 칸 안내 줄의 한도 — 값은 `issue_file` 상수(r1 점검 문항 25: 지금 서버 한도 그대로)."""
    return f"한 파일 {_mb(issue_file.MAX_FILE_BYTES)}, 한 번에 {_mb(issue_file.MAX_UPLOAD_BYTES)}까지"


def button():
    """도구줄 오른쪽 「새 이슈」 — 테두리 단추(판단 22). 링크라 JS 가 없어도 `#new` 로 판이 선다. 같은 쪽에서는
    `newissue.js` 가 이동을 막고 판을 연다."""
    return (f'<a class="ni-new" href="{ui.esc(ui.addr(NEW_HREF))}" data-wd-new{ui.tip(NEW_TIP)}>'
            f'{ui.icon("note_add")} 새 이슈</a>')


def _launch_line(launch):
    """판 바닥 띄우기 기본값 한 줄(판단 25) — 「지금 <model> · <effort>」. effort 가 '-'(지정 안 함)면 모델만."""
    model = launch.get("launch.model") or "opus"
    effort = launch.get("launch.effort") or "-"
    now = model if effort in ("", "-") else f"{model} · {effort}"
    if launch.get("launch.skip_perms") and not (launch.get("launch.perm_mode") or "").strip("-"):
        now += " · 권한 확인 생략"   # 판 단추는 이 값을 곧바로 쓴다(상세 폼은 초기 체크만) — 켜져 있으면 말한다(리뷰 Minor)
    return (f"세션은 설정의 띄우기 기본값(지금 {now})으로 뜨고, 뜨면 대화 면으로 간다. "
            "옵션을 바꾸려면 「담기만」 뒤 상세에서 띄운다.")


def _launch_defaults():
    """설정 `launch.*` — 못 읽으면 공장값(판 하나가 쪽을 막지 않는다)."""
    try:
        conn = tracker.connect()
        try:
            return defaults.load(conn, "launch")
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return defaults.factory("launch")


def project_field(conn):
    """판의 「프로젝트」 접이(이슈 #2294 판 C 3.6·3.10) — **합류한 콘솔에만** 선다(합류하지 않았으면 빈 글 — 판 모양 그대로).
    「팀」 묶음(팀 프로젝트, `project.team=1`)이 맨 위이고 그 아래 「개인」 묶음이다. 칸 이름은 `project`(값은 id) —
    `issues.create_core` 가 읽어 만들 때 팀 판정을 한 번에 세운다. 팀 프로젝트를 고르면 팀 이슈로(서버 번호) 생긴다."""
    if tracker._teamsync(conn) is None:
        return ""
    projs = tracker.project_list(conn)
    if not projs:
        return ""

    def group(key, label, rows):
        if not rows:
            return ""
        boxes = "".join(f'<label class="ni-pick"><input type="checkbox" name="project" value="{int(p["id"])}"> '
                        f'{ui.esc(p["name"])}</label>' for p in rows)
        return f'<div class="ni-pg" data-ni-pgroup="{key}"><h3 class="ni-sh">{label}</h3>{boxes}</div>'
    team = [p for p in projs if p.get("team")]
    own = [p for p in projs if not p.get("team")]
    return (f'<details class="ni-fold" data-ni-projects><summary>{ui.icon("expand_more")}프로젝트</summary>'
            '<div class="ni-fb ni-proj">' + group("team", "팀", team) + group("own", "개인", own) + '</div>'
            '<p class="ni-hint">팀 프로젝트를 고르면 팀 이슈로 만든다 — 팀 서버가 번호를 준다.</p></details>')


def _project_field():
    """`project_field` — 연결을 스스로 열고 닫는다. 못 읽으면 칸 없이 판이 선다."""
    try:
        conn = tracker.connect()
        try:
            return project_field(conn)
        finally:
            conn.close()
    except sqlite3.Error:
        return ""


# ── 저장소 화면에서 여는 판(이슈 #20028 판 4) ────────────────────────────────

def preset(judged, key, want):
    """저장소 화면이 여는 판에 채울 것, 없으면 None(모르는 키나 이름, 그새 풀린 손볼 것). `judged` 는 `repo_state.judge_all` 의 값.

    `want` 가 빈 글이면 「이 저장소에 새 이슈 맡기기」(세션이 뜨는 저장소만, 글은 비었고 저장소를 바꿀 수 있다), 손볼 것의 `todo["id"]` 면 그
    글, `key` 가 빈 글이고 `manifest` 면 선언 없는 폴더의 할 일이다. 돌려주는 사전: `key`·`want`·`judged`, `repo` 그 판정(등록 전이면 None),
    `text` 채울 글, `pc` 담기만 되나."""
    j = next((x for x in judged if x["key"] == key), None) if key else None
    if j and not want:
        todo = {"title": "", "body": "", "pc": False} if j["can_launch"] else None
    elif j:
        todo = next((f["todo"] for f in j["fixes"] if f["todo"] and f["todo"]["id"] == want), None)
    else:
        todo = MANIFEST_TODO if not key and want == MANIFEST_TODO["id"] else None
    return todo and {"key": key, "want": want, "judged": judged, "repo": j, "pc": todo["pc"],
                     "text": f"{todo['title']}\n{todo['body']}".strip()}


def _tails(judged):
    """고르기 목록의 팀 꼬리 — 못 읽으면 꼬리 없이 판이 선다."""
    try:
        conn = tracker.connect()
        try:
            return repo_pick.team_tails(conn, judged)
        finally:
            conn.close()
    except sqlite3.Error:
        return {}


def _repo_row(p, tails):
    """판의 저장소 줄 — 맡기기는 바꿀 수 있는 접이, 손볼 것은 글과 숨은 칸이다(글이 그 저장소 이야기라 바꾸면 어긋난다)."""
    j = p["repo"]
    if j and not p["want"]:
        return repo_pick.fold({"key": p["key"], "repo": j, "picked": p["key"]}, p["judged"], tails)
    if j is None:
        name, tail, field = "<b>안 고름</b>", "아직 등록하지 않은 저장소다", ""
    else:
        name = f'<b>{ui.esc(j["name"])}</b><span class="rk-key">{ui.esc(p["key"])}</span>'
        tail, field = " · ".join(x for x in (j["path"], tails.get(p["key"])) if x), ui.hidden("repo", p["key"])
    return (f'<div class="rk-card rk-at ni-repo"><span class="rk-tail">저장소</span><span class="rk-nm">{name}</span>'
            f'<span class="rk-tail">{ui.esc(tail)}</span>{field}</div>')


def _home(conn, fields, iid):
    """마치고 돌아갈 저장소 화면 — 사람이 바꾼 저장소가 아니라 판을 연 저장소의 판이다."""
    key = _f(fields, "home_key")
    return f"{REPOS_PATH}?added={int(iid)}" + (f"#repo-{key}" if key and repos.get(conn, key) else "")


def sheet(token, back, launch, projects="", preset=None, tails=None):
    """판 폼 한 벌(시안 `composePane` 그대로). `launch` 는 `defaults.load(conn, "launch")` 꼴이다. `projects` 는
    `project_field` 의 접이(합류 안 했으면 빈 글)다. `preset` 은 같은 이름 함수의 값, `tails` 는 그때의 팀 꼬리다 — 안 주면 저장소 줄이
    없고 HTML 이 종전과 바이트까지 같다.

    폼 하나가 세 단추를 다 싣는다 — 「담기만」은 이름 없는 제출, 「담고 세션 시작」은 `launch=1`, 접이의 둘은 `refine=1`·
    `to_claude=1`. JS 가 없으면 그 값이 그대로 가고 서버가 302 로 답한다. JS 는 같은 칸을 `FormData` 로 모아 `fmt=json` 을 싣는다.
    닫기는 `#` 링크(JS 없으면 `:target` 이 풀린다). 데이터 속성의 한도는 `issue_file` 상수 — 넣는 순간 재는 화면과 서버가 같은
    값을 본다."""
    ic = ui.icon
    attrs = hidden = filled = repo = ""
    close, tip, rows, hint, lead = "#", CLOSE_TIP, 6, TITLE_MISSING, "세션이 처음 읽을 말"
    if preset:
        close = REPOS_PATH + (f"#repo-{preset['key']}" if preset["key"] else "")
        attrs = (f' data-ni-preset="{ui.esc(preset["key"])}/{ui.esc(preset["want"])}" data-ni-home="{ui.esc(ui.addr(close))}"'
                 + (" data-ni-pc" if preset["pc"] else ""))
        hidden = ui.hidden("home", "repos") + ui.hidden("home_key", preset["key"])
        filled, repo, tip = ui.esc(preset["text"]), _repo_row(preset, tails or {}), PRESET_CLOSE_TIP
        if preset["text"]:
            lines = preset["text"].split("\n")
            rows, hint = max(6, min(len(lines) + 1, 14)), f"제목: {ui.esc(lines[0][:60])}"
        if preset["pc"]:
            lead = "할 말"
    if preset and preset["pc"]:
        other, meta = "", PC_NOTE
        buttons = '<button class="ni-btn pri" type="submit" data-ni-act="save">담기만</button>'
    else:
        other = (f'<details class="ni-fold"><summary>{ic("expand_more")}다른 방식으로 담기</summary><div class="ni-fb">'
                 '<button class="ni-btn" type="submit" name="refine" value="1" data-ni-act="refine">다듬어 담기</button>'
                 '<button class="ni-btn" type="submit" name="to_claude" value="1" data-ni-act="toclaude">클로드에게 맡기고 담기</button>'
                 f'</div><p class="ni-hint">{REFINE_NOTE}</p></details>')
        meta = _launch_line(launch)
        buttons = ('<button class="ni-btn" type="submit" data-ni-act="save">담기만</button>'
                   f'<button class="ni-btn pri" type="submit" name="launch" value="1" data-ni-act="launch">{ic("play_arrow")}'
                   '담고 세션 시작</button>')
    return (
        f'<form id="new" class="ni" action="{ui.base()}{PATH}" method="post" enctype="multipart/form-data"'
        f' aria-label="새 이슈" data-max-file="{issue_file.MAX_FILE_BYTES}"'
        f' data-max-total="{issue_file.MAX_UPLOAD_BYTES}" data-max-n="{issue_file.MAX_UPLOAD_FILES}"'
        f' data-note-max="{tracker.FILE_NOTE_MAX}"{attrs}>'
        + ui.hidden("token", token) + ui.hidden("back", back) + hidden
        + '<div class="ni-h"><div class="ni-hx"><h2>새 이슈</h2>'
          f'<div class="ni-t2">첫 줄은 제목, 둘째 줄부터는 {lead}</div></div>'
          f'<a class="ni-ib" href="{ui.esc(ui.addr(close))}" data-ni-close aria-label="새 이슈 {tip}" title="{tip}">{ic("close")}</a></div>'
          '<div class="ni-b">'
          '<label class="ni-vh" for="ni-text">새 이슈 글</label>'
          f'<textarea id="ni-text" name="text" rows="{rows}" data-wd-compose autocomplete="off"'
          f' placeholder="첫 줄 — 할 일 한 줄&#10;둘째 줄부터 — 세션에게 할 말">{filled}</textarea>'
          f'<p class="ni-hint" data-ni-title>{hint}</p>{repo}'
          '<div class="ni-drop" data-ni-drop>'
          '<div class="ni-dh"><h3 class="ni-sh">첨부 <span class="ni-c" data-ni-n>0</span></h3>'
          f'<label class="ni-btn">{ic("attach_file")}파일 넣기'
          '<input class="ni-file" type="file" name="files" multiple data-ni-pick></label></div>'
          '<div class="ni-files" data-ni-files></div>'
          '<p class="ni-hint ni-lost" data-ni-lost hidden></p>'
          '<p class="ni-dt"><span class="ni-fine">여기로 끌어 놓거나, 글 칸에서 붙여넣기(Ctrl+V)로도 넣는다</span>'
          '<span class="ni-coarse">사진을 찍거나 고른다 · 여러 장을 한 번에</span>'
          f' · {limits_text()}</p></div>'
          + projects + other
          + '<ul class="ni-steps" data-ni-steps hidden></ul>'
          '</div>'
          '<div class="ni-f">'
          '<div class="ni-alert" data-ni-alert role="alert" hidden></div>'
          f'<p class="ni-meta">{ui.esc(meta)}</p>'
          f'<div class="ni-bt" data-ni-bt>{buttons}</div></div></form>'
          f'<a class="ni-scrim" href="{ui.esc(ui.addr(close))}" data-ni-close tabindex="-1" aria-hidden="true"></a>')


def block(token, back, preset=None):
    """판 폼 + 스크립트 — 세 보기(차례별·만든 순·상태별)가 도구줄 뒤에 함께 싣는다. 스크립트는 판을 여는 길(도구줄·`n`·FAB·
    `#new`·끌어 놓기)과 보내기를 맡는다(`window.WdNewIssue`). 저장소 화면은 `preset` 을 주고, 저장소 줄의 스타일(`ui.REPOPICK_CSS`)은 그 화면이 싣는다."""
    form = (sheet(token, back, _launch_defaults(), _project_field(), preset, _tails(preset["judged"]))
            if preset else sheet(token, back, _launch_defaults(), _project_field()))
    return form + f"<script>{ui.NEWISSUE_JS}</script>"


# ── 한 번 길(POST /issues/new, multipart) ────────────────────────────────────

def _f(form, key, default=""):
    return (form.get(key) or [default])[0]


def fail_line(failed, *, wanted_session):
    """올리기 실패 로그 한 줄(계획 태스크 1) — `[첨부 실패] n개 — <이름>: <사유>; …`. 세션(띄우기·다듬기)을 바랐는데 안 띄웠으면
    꼬리 「— 세션은 띄우지 않았다」. 담기만은 처음부터 세션이 없으니 꼬리를 달지 않는다."""
    body = "; ".join(f"{f['name']}: {f['why']}" for f in failed)
    return f"{FAIL_HEAD} {len(failed)}개 — {body}" + (NO_LAUNCH_TAIL if wanted_session else "")


def upfail_alert(log_entries):
    """JS 없는 길의 첨부 실패 알림(문항 7 끝) — 가장 최근 `[첨부 실패]` 로그 줄을 「올리지 못한 파일 n개 — <이름>: <사유>」로.
    로그가 없으면 빈 글이다(쿼리만 남은 옛 주소)."""
    for e in log_entries or ():
        text = e.get("text") or ""
        if text.startswith(FAIL_HEAD):
            rest = text[len(FAIL_HEAD):].strip()
            if rest.endswith(NO_LAUNCH_TAIL):
                rest = rest[:-len(NO_LAUNCH_TAIL)]
            return ui.alert("올리지 못한 파일 " + rest.split(" — ", 1)[0],
                            rest.split(" — ", 1)[1] if " — " in rest else rest,
                            "파일을 다시 골라 아래 첨부 카드로 올린다 — 이슈는 담겼다")
    return ""


def _refused(js, why, code=400):
    if js:
        return code, {"ok": False, "why": why}, ""
    return code, ui.page("이슈", ui.alert("만들지 않았다", why), active="/issues"), ""


def _repo_tags(conn, key, *, launches):
    """고른 저장소를 단 새 이슈의 태그 — 등록 기본 태그의 `repo:` 는 고른 것으로 바뀐다(첫 것이 이긴다). 모르는 키이거나, 세션을 띄울
    (`launches`) 것인데 거기서 못 뜨면 `repos.PickRefused`. 담기만이면 못 띄우는 저장소여도 된다."""
    if launches:
        repos.check_pick(conn, key)
    elif repos.get(conn, key) is None:
        raise repos.PickRefused(400, key, key, repos.UNKNOWN)
    return repos.swap_tag(defaults.load(conn, "issue")["issue.tags"], key)


def handle_post(fields, files):
    """`POST /issues/new` multipart → (code, 답, loc). 답은 `fmt=json` 이면 사전(콘솔이 JSON 으로 낸다), 아니면 HTML 이고
    `loc` 이 있으면 302 다.

    차례(r1 점검 문항 7·22·23): ① 담기(`issues.create_core` — 같은 제목 10초 가드도 그대로라, 두 번 누름은 같은 번호를 돌려받고
    첨부는 그 이슈에 붙는다) ② 첨부 올리기(`issue_file.store_files` — 첨부 카드와 같은 상한·0 바이트·개수 규칙) ③ 첨부가
    **모두** 올랐을 때만 띄우기(`launch=1` → `issues.launch_new`) 또는 다듬기(`refine=1` → 재해석 세션, 첨부 줄이 프롬프트에
    실린다). 하나라도 못 올리면 이슈는 남기고 세션은 띄우지 않으며 로그에 `[첨부 실패]` 한 줄을 남긴다(판단 28).

    JSON 답 `{ok, issue, title, uploaded, failed, launched, talk, loc, why}` — `ok` 는 요청한 일이 다 됐나(담기만이면 첨부까지,
    띄우기면 세션까지). 제목이 비면 400 `{ok:false, why}` 이고 아무것도 안 만든다. JS 없는 답: 띄우기 성공 302 대화 면, 담기만
    성공 302 `back?added=N`(빠른등록과 같다), 첨부 실패 302 상세 `?upfail=1#files`, 띄우기 거절·실패 302 그 이슈 머리 줄(`look=`).

    칸 `repo`(저장소 화면에서 연 판)는 그 이슈의 `repo:` 태그가 된다. 못 고르는 저장소면 **만들기 전에** 거절한다. `home=repos` 면 JSON 답에
    `home`(저장소 화면 주소)이 들고 JS 없는 담기만의 302 도 그리로 간다. 그때 `repo` 와 `home_key` 가 다 비었으면 등록 전인 폴더의 할 일이라
    등록 기본 태그의 `repo:` 도 뗀다."""
    js = _f(fields, "fmt") == "json"
    back = issues.safe_back(_f(fields, "back"))
    if "text" in fields:
        title, body = inbox._split(_f(fields, "text"))
    else:
        title, body = _f(fields, "title").strip(), issues._norm_text(_f(fields, "body")).strip()
    if not title:
        return _refused(js, TITLE_MISSING)
    want_launch = _f(fields, "launch") == "1"
    want_refine = _f(fields, "refine") == "1" and not want_launch
    form = {"title": [title], "body": [body or ""], "back": [back],
            "to_claude": ["1" if _f(fields, "to_claude") == "1" else ""],
            "project": fields.get("project") or []}      # 판의 「프로젝트」 접이(합류한 콘솔, 이슈 #2294 판 C)
    out = {"ok": False, "issue": None, "title": title, "uploaded": [], "failed": [], "launched": False,
           "talk": "", "loc": "", "why": ""}
    repo, home = _f(fields, "repo").strip() or None, ""
    if not repo and _f(fields, "home") == "repos" and not _f(fields, "home_key"):
        repo = ""                                  # 선언 없는 폴더의 할 일 — 어느 저장소에도 안 단다
    try:
        conn = tracker.connect()
        try:
            if repo:
                try:
                    form["tags"] = [_repo_tags(conn, repo, launches=want_launch or want_refine)]
                except repos.PickRefused as e:
                    return _refused(js, repo_pick.refusal_text(e, "아무것도 만들지 않았다"), e.code)
            elif repo is not None:
                form["tags"] = [repos.swap_tag(defaults.load(conn, "issue")["issue.tags"], "")]
            iid, why, _hint = issues.create_core(conn, form, src_detail=SRC_DETAIL, repo=repo)
            if why:
                return _refused(js, why)
            if not iid:
                return _refused(js, "이슈를 만들지 못했다 — 등록 기본값(크기)을 확인해라", 500)
            out["issue"] = iid
            out["loc"] = issues.detail_loc(iid, back)
            if _f(fields, "home") == "repos":
                out["home"] = home = _home(conn, fields, iid)
            if files:
                notes = issue_file.upload_notes(fields, len(files))
                results, _saved = issue_file.store_files(conn, iid, files, notes)
                out.update(issue_file.upload_answer(results))
                out.pop("ok")
            if out["failed"]:
                try:
                    tracker.add_log(conn, iid, fail_line(out["failed"], wanted_session=want_launch or want_refine))
                except sqlite3.Error:
                    pass                 # 로그 한 줄이 답을 막지 않는다 — 판 바닥 알림이 같은 말을 한다
                out.update(ok=False, why=f"파일 {len(out['failed'])}개를 올리지 못했다")
            elif want_launch:
                got = issues.launch_new(conn, iid, back=back)
                out.update(ok=got.launched, launched=got.launched, why=got.why, loc=got.loc,
                           talk=got.loc if got.launched else "")
            else:
                if want_refine:
                    row = tracker.get(conn, iid)
                    if row is not None:
                        # 발사 실패는 담기를 무르지 않는다 — 상세의 재해석 단추가 복구 수단이다(빠른등록과 같은 논거)
                        issues._launch_reinterpret(conn, row)
                out["ok"] = True
        finally:
            conn.close()
    except sqlite3.Error as e:
        if js:
            return 500, {**out, "ok": False, "why": f"저장소 오류 — {str(e) or e.__class__.__name__}"}, ""
        return issues._db_fail(e)
    out.setdefault("ok", False)
    if js:
        return 200, out, ""
    iid = out["issue"]
    if out["failed"]:
        return 200, "", f"/issues/{int(iid)}?upfail=1#files"
    if want_launch:
        return 200, "", out["loc"]
    return 200, "", home or f'{back}{"&" if "?" in back else "?"}added={iid}'
