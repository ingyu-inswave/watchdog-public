"""newissue — 이슈 화면 「새 이슈 판」(이슈 #2344 판 3, spec `specs/2026-12-04-issues-find-design.md`).

사람이 첫 말과 파일을 넣고 이슈를 만들며 바로 세션 대화를 시작하는 자리다(판단 22~30·45). 차례별·만든 순·상태별 세 보기가
같은 판 하나를 쓴다 — 보기마다의 오른쪽 판(차례별 패널·만든 순 판)에 끼우지 않고 스스로 선다(1180px 이상 오른쪽 440px 판,
그 아래 아래 시트 92%). 판의 폼은 **서버가 그린다**: JS 가 없으면 `#new`(`:target`)가 판을 세우고 같은 폼이 302 로 간다
(r1 점검 문항 7 끝 문장). JS(`web/newissue.js`)는 그 폼을 덧입힌다 — 첨부 줄·끌어 놓기·붙여넣기·차례 줄·실패 이어 하기·쓰던 글.

- `button()` — 도구줄 오른쪽 「새 이슈」(`data-wd-new`, 1180px 아래 숨김 — 폰·좁은 창은 FAB 「새 이슈」, 문항 28).
- `block(token, back)` — 판 폼 한 벌 + 스크립트. 띄우기 기본값 한 줄은 설정 `launch.*` 에서 읽는다(판단 25).
- `preset(judged, key, want)` — 저장소 화면에서 여는 판에 채울 글과 저장소(이슈 #20028 판 4). `block(…, preset)` 이 같은 폼에 저장소 줄을
  더하고 글을 채운다. 주소에는 이름만 있고 글은 지금 판정에서 다시 만든다. 마치거나 닫으면 저장소 화면으로 돌아간다(폼 칸 `home`).
- `factory_preset(conn, judged)` — 담은 공장값을 올리는 채운 조각(`frag` 의 `factory=1`, 이슈 #20509). 글은 `factory_issue.text` 가
  담긴 바구니에서 짓고, 폼에는 숨은 칸 `factory`(올리는 항목 JSON)가 선다. `handle_post` 는 그 칸을 믿지 않는 입력으로 꼴을 재고,
  이슈를 만든 바로 뒤에 무엇을 올렸는지만 적는다(`factory_basket.file`) — 그 칸에서 글을 짓지 않는다. 모두 이미 열린 이슈로 올린 것이면
  만들지 않고 그 번호를 말한다. 다듬어 담기는 이 창에 없고 서버도 거절한다(다듬는 세션이 원 이슈를 닫아 올린 벌이 번호를 잃는다).
- 셋째 채운 조각은 `frag` 의 `seed=<ref>`(이슈 #20856) — 글은 플러그인의 제공자 `issue_seed` 가 지금 자료에서 만들고 주소에는 고른
  것의 이름만 있다. `then`(따로 만들기의 남은 것)과 `of`(처음의 건수)는 믿지 않는 입력이라 꼴을 잰다. 저장소 줄은 여느 새 이슈처럼
  고르고, 다듬어 담기와 보던 화면 줄은 없다. `handle_post` 는 숨은 칸 `seed` 를 만들기와 같은 잠금 안에서 다시 물어, 이미 간 것이면
  409 와 그 번호를 주고 만들지 않는다. 본문은 `text` 칸에서만 온다. 만든 바로 뒤에 제공자가 적는다(실패하면 `warn`). 같은 제목 10초
  가드는 안 쓴다.
- `handle_post(fields, files)` — `POST /issues/new` 의 multipart 한 번 길: 담기 → 첨부 올리기 → (모두 올랐을 때만) 띄우기·다듬기.
  urlencoded(빠른등록 폼·CLI `bin/issue-new`)는 종전 `issues.handle_create` 가 그대로 받는다(`console._post_issue_new` 가 가른다).
- 같은 길의 `to=keeper` 는 화면 보내기 창이 관제소 담당자에게 보낸 요청이다(이슈 #20110, `_to_keeper`) — 담당자에게 맡긴 팀 이슈만 만들고 아무것도 안 띄운다.
- `upfail_alert(log_entries)` — JS 없는 길에서 첨부가 실패했을 때 상세 첨부 카드 위에 서는 알림(`?upfail=1#files`).

글 칸은 `textarea name=text` 하나다 — 첫 줄 제목·나머지 본문(`inbox._split`, 판단 23). `input[name=title]` 을 쓰지 않는다: 키 층
`focusTitle`(web/keys.js)이 옛 「지금」 화면의 빠른등록 칸을 찾던 이름이다. CSS 는 `web/shell.css` 「새 이슈 판」 절."""
import contextlib
import json
import os
import re
import sqlite3
import sys
import threading
import time
from typing import NamedTuple

import customer
import defaults
import driver
import factory_basket
import factory_issue
import inbox
import issue_file
import issues
import launchmode
import pcgoes
import plugin_registry
import repo_pick
import repos
import screensend
import teamrange
import teamsync
import tracker
import ui
import updateinfo

PATH = "/issues/new"
NEW_HREF = "/issues#new"
SRC_DETAIL = "새 이슈 판"
FAIL_HEAD = "[첨부 실패]"
NO_LAUNCH_TAIL = " — 세션은 띄우지 않았다"
TITLE_MISSING = "첫 줄(제목)을 적어야 담을 수 있다"
NEW_NAME = "새 이슈"                                  # 뜻 사전의 글 이름(`iconwords.py`) — 아이콘만 단추의 `aria-label`
NEW_TIP = "새 이슈 — 지금 화면 옆에 창을 여닫는다 (n)"   # 끝 「(n)」은 툴팁 글쇠 상자(`data-kbd`)가 있으면 `tip.js` 가 뗀다
CLOSE_TIP = "닫기 — 쓰던 글과 첨부는 남는다"
REPOS_PATH = "/repos"                               # `repos_page.PATH` 와 같은 값(그물 `tests/test_newissue_2344.py`)
PC_NOTE = "세션이 대신할 수 없는 일이다. 담아 두면 PC 에서 이 이슈를 열어 적힌 대로 하면 된다."
PRESET_CLOSE_TIP = "닫기 — 쓰던 글은 남는다"           # 쪽이 바뀌어 첨부는 안 남는다
# 선언 파일이 없는 폴더 — 아직 등록되지 않아 어느 저장소의 손볼 것도 아니다. 폴더는 사람이 적는다
MANIFEST_TODO = {"id": "manifest", "title": "저장소 선언 파일 올리기", "pc": True, "body": (
    f"폴더: \n아래를 {repos.DEFAULT_MANIFEST} 로 기본 브랜치에 올린다. base 는 기본 브랜치 이름, cmd 는 머지 전에 돌릴 시험 명령이다.\n\n"
    + repos.MIN_MANIFEST.strip())}
# 새 이슈 창(이슈 #20485 판 2 3-1) — 보던 화면 줄 칸 한도(외부 입력 막이, 설계서 16절)와 창 조각의 글
WHERE_PATH_MAX = 300
WHERE_TITLE_MAX = 120
WHERE_LABEL = "보던 화면 함께 적기"
WHERE_HEAD = "보던 화면: "
SETTINGS_LAUNCH = "/settings#sec-g-launch"
FRAG_MISSING = "채울 글을 찾지 못했다 — 저장소 화면에서 다시 연다"
# 공장값 바꾸기 채운 조각(이슈 #20509) — `factory` 칸 한도는 외부 입력 막이
FACTORY_EMPTY = "올릴 것이 없다 — 설정 화면에서 다시 연다"
FACTORY_BROKEN = "채운 글의 항목을 읽지 못했다 — 설정 화면에서 다시 연다"
FACTORY_REFINE = "공장값을 올리는 이슈는 다듬어 담지 못한다 — 「담기만」으로 올린다"
FACTORY_FILED = "이미 이슈로 올렸다"
FACTORY_CLOSE = "/settings"
FACTORY_RAW_MAX = 100_000
FACTORY_SIZE = "S"
SEED_MISSING = "채울 글을 찾지 못했다 — 아이디어 화면에서 다시 연다"
SEED_UNREAD = "채울 글을 읽지 못했다 — 아이디어 화면에서 다시 연다"
SEED_REFINE = "정리한 것에서 만드는 이슈는 다듬어 담지 못한다 — 「담기만」으로 만든다"
SEED_OTHER = "정리한 것에서 만드는 창에 없는 칸이 함께 왔다 — 아무것도 만들지 않았다"
SEED_WARN = "이슈는 만들었고 아이디어 쪽 표시만 못 했다"
SEED_NOTE = "클로드에게는 처리 주체를 클로드로 정한다."
SEED_NOTE_SESSION = "세션에 맡기면 처리 주체를 세션으로 정한다."
SEED_MAX = 50
_SEED_REF = re.compile(rf"[A-Za-z0-9_-]{{1,120}}(?:,[A-Za-z0-9_-]{{1,120}}){{0,{SEED_MAX - 1}}}")
REFINE_NOTE = ("다듬어 담기는 담은 뒤 AI 세션이 명확한 이슈로 다시 써 계보에 올리고 원 이슈를 닫는다. 클로드에게는 처리 주체를 "
               "클로드로 정한다. 둘 다 첨부는 이 이슈에 붙고 작업 세션은 띄우지 않는다.")
FACTORY_NOTE = "클로드에게는 처리 주체를 클로드로 정한다. 첨부는 이 이슈에 붙고 작업 세션은 띄우지 않는다."
REFINE_NOTE_SESSION = ("다듬어 담기는 담은 뒤 AI 세션이 명확한 이슈로 다시 써 계보에 올리고 원 이슈를 닫는다. 세션에 맡기면 처리 주체를 "
                       "세션으로 정한다. 둘 다 첨부는 이 이슈에 붙고 작업 세션은 띄우지 않는다.")
FACTORY_NOTE_SESSION = "세션에 맡기면 처리 주체를 세션으로 정한다. 첨부는 이 이슈에 붙고 작업 세션은 띄우지 않는다."


def _mb(n):
    """한도 글자 — 상수가 MB 배수라 정수 MB 로 적는다(「200MB」). `issue_file._size_label` 은 「200.0MB」다."""
    mb = n / (1024 * 1024)
    return f"{int(mb)}MB" if mb == int(mb) else f"{mb:.1f}MB"


def limits_text():
    """첨부 칸 안내 줄의 한도 — 값은 `issue_file` 상수(r1 점검 문항 25: 지금 서버 한도 그대로)."""
    return f"한 파일 {_mb(issue_file.MAX_FILE_BYTES)}, 한 번에 {_mb(issue_file.MAX_UPLOAD_BYTES)}까지"


def button(empty=False):
    """도구줄 오른쪽 「새 이슈」 — 테두리 단추(판단 22). 링크라 JS 가 없어도 `#new` 로 판이 선다. 같은 쪽에서는
    `newissue.js` 가 이동을 막고 판을 연다.

    도구줄 것은 아이콘만이다(단추 규칙 #20253 어긋남 39) — 이름은 `aria-label`, 툴팁 끝 글쇠 `n` 은 `data-kbd`.
    `empty` 는 빈 목록 자리의 다음 동작(1-8)이라 아이콘+글자를 그대로 두고 `data-keep-label="next"` 를 단다."""
    if empty:
        return (f'<a class="ni-new" href="{ui.esc(ui.addr(NEW_HREF))}" data-wd-new data-keep-label="next"{ui.tip(NEW_TIP)}>'
                f'{ui.icon("note_add")} 새 이슈</a>')
    return (f'<a class="ni-new ni-ic" href="{ui.esc(ui.addr(NEW_HREF))}" data-wd-new data-kbd="n" aria-label="{NEW_NAME}"'
            f'{ui.tip(NEW_TIP)}>{ui.icon("note_add")}</a>')


def _launch_line(launch, stay=False):
    """판 바닥 띄우기 기본값 한 줄(판단 25) — 「지금 <model> · <effort> · <방향>」. effort 가 '-'(지정 안 함)거나 방향이 「처리」면 그 낱말은 없다.
    `stay` 는 새 이슈 창(이슈 #20485 판 2)에서 띄운 뒤 보던 화면에 머무는 갈래다 — 거짓이면 JS 없는 길의 쪽 폼 글 그대로."""
    model = launch.get("launch.model") or "opus"
    effort = launch.get("launch.effort") or "-"
    now = model if effort in ("", "-") else f"{model} · {effort}"
    perm = (launch.get("launch.perm_mode") or "").strip("-")
    word = defaults.SESSION_MODE_WORD.get(launchmode.with_perm(launch.get("launch.mode") or "", perm))
    if word:
        now += f" · {word}"
    if launch.get("launch.skip_perms") and not perm:
        now += " · 권한 확인 생략"   # 판 단추는 이 값을 곧바로 쓴다(상세 폼은 초기 체크만) — 켜져 있으면 말한다(리뷰 Minor)
    if stay:
        return (f"세션은 설정의 띄우기 기본값(지금 {now})으로 뜨고, 띄워도 이 화면에 머문다. "
                "이번만 다르게 띄우려면 「담기만」 뒤 이슈에서 띄운다.")
    return (f"세션은 설정의 띄우기 기본값(지금 {now})으로 뜨고, 뜨면 대화 면으로 간다. "
            "옵션을 바꾸려면 「담기만」 뒤 상세에서 띄운다.")


def _launch_defaults():
    """설정 `launch.*` — 모델·effort 는 실제로 뜰 값이다(`screensend.launch_now`). 못 읽으면 공장값(판 하나가 쪽을 막지 않는다)."""
    try:
        conn = tracker.connect()
        try:
            d = defaults.load(conn, "launch")
            d["launch.model"], d["launch.effort"] = screensend.launch_now(conn)
            return d
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return defaults.factory("launch")


def project_field(conn, chosen=0):
    """판의 「프로젝트」 접이(이슈 #2294 판 C 3.6·3.10) — **합류한 콘솔에만** 선다(합류하지 않았으면 빈 글 — 판 모양 그대로).
    「팀」 묶음(팀 프로젝트, `project.team=1`)이 맨 위이고 그 아래 「개인」 묶음이다. 칸 이름은 `project`(값은 id) —
    `issues.create_core` 가 읽어 만들 때 팀 판정을 한 번에 세운다. 팀 프로젝트를 고르면 팀 이슈로(서버 번호) 생긴다.
    `chosen` 은 미리 고른 프로젝트다(고객 화면에서 연 창, 이슈 #20796) — 접이가 펴져 있고, 합류하지 않은 콘솔이면 그 하나만 선다."""
    team_on = tracker._teamsync(conn) is not None
    projs = [p for p in tracker.project_list(conn) if team_on or p["id"] == chosen]
    if not projs:
        return ""

    def group(key, label, rows):
        if not rows:
            return ""
        boxes = "".join(f'<label class="ni-pick"><input type="checkbox" name="project" value="{int(p["id"])}"{" checked" if p["id"] == chosen else ""}> '
                        f'{ui.esc(p["name"])}</label>' for p in rows)
        return f'<div class="ni-pg" data-ni-pgroup="{key}"><h3 class="ni-sh">{label}</h3>{boxes}</div>'
    team = [p for p in projs if p.get("team")]
    own = [p for p in projs if not p.get("team")]
    return (f'<details class="ni-fold" data-ni-projects{" open" if any(p["id"] == chosen for p in projs) else ""}><summary>{ui.icon("expand_more")}프로젝트</summary>'
            '<div class="ni-fb ni-proj">' + group("team", "팀", team) + group("own", "개인", own) + '</div>'
            + ('<p class="ni-hint">팀 프로젝트를 고르면 팀 이슈로 만든다 — 팀 서버가 번호를 준다.</p>' if team_on else "") + '</details>')


def _project_field(chosen=0):
    """`project_field` — 연결을 스스로 열고 닫는다. 못 읽으면 칸 없이 판이 선다."""
    try:
        conn = tracker.connect()
        try:
            return project_field(conn, chosen)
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
    elif j and want == pcgoes.TODO_ID:              # PC 로 보낼 일을 정하는 이슈(이슈 #20730) — 손볼 것이 아니라 PC 화면의 단추가 연다
        todo = {**pcgoes.todo(j["name"]), "pc": not j["can_launch"]}
    elif j:
        todo = next((f["todo"] for f in j["fixes"] if f["todo"] and f["todo"]["id"] == want), None)
    else:
        todo = MANIFEST_TODO if not key and want == MANIFEST_TODO["id"] else None
    return todo and {"key": key, "want": want, "judged": judged, "repo": j, "pc": todo["pc"],
                     "text": f"{todo['title']}\n{todo['body']}".strip()}


def factory_preset(conn, judged):
    """담은 공장값을 올리는 판에 채울 것, 올릴 것이 없으면 None(이슈 #20509). `preset` 과 같은 열쇠에 `factory`
    (`[[kind, key, new], …]`)를 더한 사전이다. 저장소는 관제소 자신(`updateinfo.repo_key()`)이다."""
    items = factory_basket.ready(conn)
    if not items:
        return None
    key = updateinfo.repo_key()
    return {"key": key, "want": "factory", "judged": judged, "repo": next((x for x in judged if x["key"] == key), None),
            "pc": False, "text": factory_issue.text(conn, items),
            "factory": [[i["kind"], i["key"], i["new"]] for i in items]}


def _factory_items(raw):
    """폼 칸 `factory` → `[[kind, key, new], …]`, 꼴이 깨졌으면 None."""
    if not raw or len(raw) > FACTORY_RAW_MAX:
        return None
    try:
        items = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(items, list) or not items:
        return None
    for e in items:
        if not (isinstance(e, list) and len(e) == 3 and all(isinstance(v, str) for v in e)
                and e[0] in factory_basket.KINDS and e[1]):
            return None
    return items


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


UNDECIDED_LINE = "고르지 않으면 담기만 된다 — 세션은 저장소를 고른 뒤 띄운다"


TEAM_NOTE = "팀 이슈로 만든다 — 팀 서버 기록은 지우지 못한다. 혼자 보는 메모면 저장소 없음"


def scope_pick(judged, scope):
    """보는 저장소(`ui.shown_scope()`)로 미리 고를 줄 — 저장소는 그 줄, 「저장소 없음」은 그 줄, 「전체」·「안 정함」은 빈 글(「안 정함」, 판단 28).
    세션이 못 뜨는(잠긴) 줄이거나 등록 표에 없는 키면 「안 정함」이다 — 잠긴 줄은 폼이 보내지 않는다."""
    if scope == repos.NO_REPO:
        return scope
    return scope if scope and any(j["key"] == scope and j["can_launch"] for j in judged) else ""


def pick_row(judged, tails, scope=None):
    """저장소 화면 밖에서 연 판의 저장소 접이(이슈 #20179 판 2 갈림길 5) — 처음은 보는 저장소 `scope` 가 정한 줄이고(`scope_pick`, 판 5 작업 5),
    「전체」·「안 정함」이면 「안 정함」이라 고르지 않으면 칸이 빈 값이라 이슈는 저장소 없이 담긴다(「담고 세션 시작」은 발사 자리가 「저장소를
    먼저 고른다」로 거절한다). `judged` 는 `repo_pick.light_judged`(또는 `repo_state.judge_all`) 꼴이다.

    접이 아래에 팀 안내 한 줄(`TEAM_NOTE`)이 따른다 — 팀에 합류한 콘솔에서 `tails` 에 든 줄(그 저장소 이슈는 만들 때 팀 서버에 먼저 생긴다,
    `teamsync.judge`)이 골라져 있을 때만 보이고 그 줄 키는 `data-ni-team` 에 든다(스크립트가 고를 때마다 켜고 끈다). 접이 밖이라 접혀도 보인다."""
    key = scope_pick(judged, scope)
    st = {"key": key, "repo": repo_pick.neutral() if key == repos.NO_REPO else next((j for j in judged if j["key"] == key), None), "picked": key}
    fold = repo_pick.fold(st, judged, tails, undecided=UNDECIDED_LINE)
    keys = [j["key"] for j in judged if j["key"] in tails]
    if not keys:
        return fold
    return fold + (f'<p class="ni-hint" data-ni-team="{ui.esc(" ".join(keys))}"{"" if key in keys else " hidden"}>{ui.esc(TEAM_NOTE)}</p>')


PICK_TTL_S = 30.0                    # 접이 재료를 다시 짓는 간격 — 등록·묶음·신뢰 파일이 바뀌면 그 전에도 다시 짓는다
_PICK_MEMO = {"key": None, "at": 0.0, "val": None}
_PICK_LOCK = threading.Lock()


def _model(conn):
    """새 이슈를 바로 띄울 때의 모델."""
    import issues
    return issues.launch_opts_default(conn)["model"]


def _pick_key(conn):
    """접이 재료의 지문 — 이 DB 파일, 등록과 묶음(켜짐·팀·경로·선언), `.claude.json` 의 시각과 크기, 그 신뢰를 묻나(새 이슈가 뜰 구동기), 팀 합류 여부. 폴더가 생기고 없어지는 것은 TTL 이 맡는다."""
    db = tuple(r[2] for r in conn.execute("PRAGMA database_list"))
    regs = tuple((r["key"], r["enabled"], r.get("team"), r.get("label"), (er or {}).get("local_path"), (er or {}).get("manifest_sha"))
                 for r, er in repos.pairs(conn))
    try:
        st = os.stat(repos._default_claude_json())
        trust = (st.st_mtime_ns, st.st_size)
    except OSError:
        trust = None
    return db, regs, trust, driver.launches_claude(conn, model=lambda: _model(conn)), teamrange.joined(conn)         # 합류하면 팀 꼬리(와 안내 줄)가 선다


def _pick_parts():
    """`(판정, 팀 꼬리)` — 이슈 목록 세 보기가 늘 싣는 판이라 가벼운 판정(`repo_pick.light_judged` — 등록·묶음·켜짐·신뢰만)을 쓰고
    지문(`_pick_key`)이 같으면 `PICK_TTL_S` 동안 다시 쓴다. 무엇이 터지든 None(접이 없이 판이 선다) — 이 접이 때문에 이슈 목록이 쓰러지면
    안 된다(이슈 #20179 판 2 리뷰)."""
    try:
        conn = tracker.connect()
        try:
            key, now = _pick_key(conn), time.monotonic()
            with _PICK_LOCK:
                if _PICK_MEMO["key"] == key and now - _PICK_MEMO["at"] < PICK_TTL_S:
                    return _PICK_MEMO["val"]
            judged = repo_pick.light_judged(conn)
            val = (judged, repo_pick.team_tails(conn, judged))
            with _PICK_LOCK:
                _PICK_MEMO.update(key=key, at=now, val=val)
            return val
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 접이는 판의 부가 칸이다
        print(f"[newissue] 저장소 접이를 못 지었다 — {type(e).__name__}: {e}", file=sys.stderr)
        return None


def _home(conn, fields, iid):
    """마치고 돌아갈 저장소 화면 — 사람이 바꾼 저장소가 아니라 판을 연 저장소의 판이다."""
    key = _f(fields, "home_key")
    return f"{REPOS_PATH}?added={int(iid)}" + (f"#repo-{key}" if key and repos.get(conn, key) else "")


def _fit(text):
    """채운 글에 맞춘 글 칸의 줄 수와 제목 귀띔."""
    lines = text.split("\n")
    return max(6, min(len(lines) + 1, 14)), f"제목: {ui.esc(lines[0][:60])}"


def sheet(token, back, launch, projects="", preset=None, tails=None, pick="", *, win=False, primary="launch", after="talk", where=None,
          seed=None, name=""):
    """판 폼 한 벌(시안 `composePane` 그대로). `launch` 는 `defaults.load(conn, "launch")` 꼴이다. `projects` 는
    `project_field` 의 접이(합류 안 했으면 빈 글)다. `preset` 은 같은 이름 함수의 값, `tails` 는 그때의 팀 꼬리다. `pick` 은 `preset`
    없는 판의 저장소 접이(`pick_row`)다 — 둘 다 안 주면 저장소 줄이 없고 HTML 이 종전과 바이트까지 같다.

    폼 하나가 세 단추를 다 싣는다 — 「담기만」은 이름 없는 제출, 「담고 세션 시작」은 `launch=1`, 접이의 둘은 `refine=1`·
    `to_claude=1`. JS 가 없으면 그 값이 그대로 가고 서버가 302 로 답한다. JS 는 같은 칸을 `FormData` 로 모아 `fmt=json` 을 싣는다.
    닫기는 `#` 링크(JS 없으면 `:target` 이 풀린다). 데이터 속성의 한도는 `issue_file` 상수 — 넣는 순간 재는 화면과 서버가 같은
    값을 본다.

    `win` 이 참이면 새 이슈 창의 조각이다(이슈 #20485 판 2 3-1, `frag`) — 폼 머리(`.ni-h`)와 가림막이 없고(창 머리가 대신한다), 채운
    단추 갈래 `primary`(`save`·`launch`)와 띄운 뒤 갈래 `after`(`stay`·`talk`)를 폼 데이터 속성에 싣는다. `where` 가 `{"on": bool}` 이면
    「보던 화면 함께 적기」 체크 줄이 선다. `win` 이 거짓이면 HTML 이 종전과 바이트까지 같다.

    `seed` 는 정리한 글로 채운 창이다(이슈 #20856, `frag`) — `ref`·`text`·`line`·`n`·`then`(남은 것)·`queue`(하나씩 만드는 차례의 글).
    글 칸 위에 한 줄이 서고, 여럿이면 「따로 만들기」가 붙는다. 다듬어 담기는 없다. 안 주면 HTML 이 종전과 같다.

    `name` 은 글 칸에 먼저 넣을 고객 이름이고 쓰던 글이 있으면 그것이 이긴다(`data-ni-seed`, 이슈 #20796)."""
    ic = ui.icon
    attrs = hidden = filled = seed_row = ""
    repo = pick
    close, tip, rows, hint, lead = "#", CLOSE_TIP, 6, TITLE_MISSING, "세션이 처음 읽을 말"
    if name:
        attrs, filled = " data-ni-seed", ui.esc(name) + " "
    if preset:
        if preset.get("factory") is None:
            close = REPOS_PATH + (f"#repo-{preset['key']}" if preset["key"] else "")
            attrs = (f' data-ni-preset="{ui.esc(preset["key"])}/{ui.esc(preset["want"])}" data-ni-home="{ui.esc(ui.addr(close))}"'
                     + (" data-ni-pc" if preset["pc"] else ""))
            hidden = ui.hidden("home", "repos") + ui.hidden("home_key", preset["key"])
            repo = _repo_row(preset, tails or {})
        else:                      # 공장값 바꾸기(이슈 #20509) — 저장소 화면이 아니라 설정에서 연다. 쓰던 글의 열쇠가 갈린다
            close, attrs = FACTORY_CLOSE, ' data-ni-preset="factory/"'
            hidden = ui.hidden("factory", json.dumps(preset["factory"], ensure_ascii=False))
            repo = (_repo_row(preset, tails or {}) if preset["repo"]
                    else pick_row(preset["judged"], tails or {}))          # 관제소가 등록 전이면 고르게 한다
        filled, tip = ui.esc(preset["text"]), PRESET_CLOSE_TIP
        if preset["text"]:
            rows, hint = _fit(preset["text"])
        if preset["pc"]:
            lead = "할 말"
    then = seed["then"] if seed else ""
    if seed:
        attrs = f' data-ni-preset="seed/{ui.esc(seed["ref"])}"' + (f' data-ni-then="{ui.esc(then)}"' if then else "")
        hidden = ui.hidden("seed", seed["ref"])
        filled, tip = ui.esc(seed["text"]), PRESET_CLOSE_TIP
        rows, hint = _fit(seed["text"])
        each = (' <button class="ni-btn" type="button" data-ni-each>따로 만들기</button>'
                if seed["n"] >= 2 and not seed["queue"] else "")
        seed_row = f'<p class="ni-seed" data-ni-from>{ui.esc(seed["queue"] or seed["line"])}{each}</p>'
    ks = ' aria-keyshortcuts="Control+Enter"' if win else ""
    fac = bool(preset) and preset.get("factory") is not None
    claude = driver.uses_claude()
    give_word = "클로드에게 맡기고 담기" if claude else "세션에 맡기고 담기"
    note = ((FACTORY_NOTE if fac else SEED_NOTE if seed else REFINE_NOTE) if claude
            else (FACTORY_NOTE_SESSION if fac else SEED_NOTE_SESSION if seed else REFINE_NOTE_SESSION))
    no_refine = fac or bool(seed)
    refine = "" if no_refine else '<button class="ni-btn" type="submit" name="refine" value="1" data-ni-act="refine">다듬어 담기</button>'
    fold_head = (f'<span class="ni-fl">다른 방식으로 담기<span class="ni-fh"> — {"" if no_refine else "다듬어 담기 · "}{give_word}</span></span>'
                 if win else "다른 방식으로 담기")
    if preset and preset["pc"]:
        other, meta = "", PC_NOTE
        buttons = f'<button class="ni-btn pri" type="submit" data-ni-act="save"{ks}>담기만</button>'
    else:
        other = (f'<details class="ni-fold"><summary>{ic("expand_more")}{fold_head}</summary><div class="ni-fb">'
                 f'{refine}<button class="ni-btn" type="submit" name="to_claude" value="1" data-ni-act="toclaude">{give_word}</button>'
                 f'</div><p class="ni-hint">{note}</p></details>')
        meta = _launch_line(launch, stay=win and (after != "talk" or bool(then)))   # 남은 것이 있으면 대화로 안 간다
        if not win:
            buttons = ('<button class="ni-btn" type="submit" data-ni-act="save">담기만</button>'
                       f'<button class="ni-btn pri" type="submit" name="launch" value="1" data-ni-act="launch">{ic("play_arrow")}'
                       '담고 세션 시작</button>')
        else:
            save_pri = primary != "launch"
            save = f'<button class="ni-btn{" pri" if save_pri else ""}" type="submit" data-ni-act="save"{ks if save_pri else ""}>담기만</button>'
            go = (f'<button class="ni-btn{"" if save_pri else " pri"}" type="submit" name="launch" value="1" data-ni-act="launch"'
                  f'{"" if save_pri else ks}>{ic("play_circle")}담고 세션 시작</button>')
            buttons = go + save if save_pri else save + go     # 채운 것이 끝(오른쪽)에 선다
    if not claude:
        attrs += ' data-ni-agent="세션"'
    if not win:
        head = ('<div class="ni-h"><div class="ni-hx"><h2>새 이슈</h2>'
                f'<div class="ni-t2">첫 줄은 제목, 둘째 줄부터는 {lead}</div></div>'
                f'<a class="ni-ib" href="{ui.esc(ui.addr(close))}" data-ni-close aria-label="새 이슈 {tip}" title="{tip}">{ic("close")}</a></div>')
        scrim = f'<a class="ni-scrim" href="{ui.esc(ui.addr(close))}" data-ni-close tabindex="-1" aria-hidden="true"></a>'
        where_row = set_link = ""
    else:
        head = scrim = ""
        attrs += f' data-ni-win data-ni-primary="{ui.esc(primary)}" data-ni-after="{ui.esc(after)}"'
        where_row = ("" if where is None else
                     f'<label class="ni-where"><input type="checkbox" data-ni-where{" checked" if where.get("on") else ""}> {WHERE_LABEL}</label>'
                     '<p class="ni-hint" data-ni-where-line></p>' + ui.hidden("where_path", "") + ui.hidden("where_title", ""))
        set_link = ("" if preset and preset["pc"] else
                    f'<a class="ni-set" href="{ui.esc(ui.addr(SETTINGS_LAUNCH))}" data-ni-set>띄우기 기본값 바꾸기</a>')
    return (
        f'<form id="new" class="ni" action="{ui.base()}{PATH}" method="post" enctype="multipart/form-data"'
        f' aria-label="새 이슈" data-max-file="{issue_file.MAX_FILE_BYTES}"'
        f' data-max-total="{issue_file.MAX_UPLOAD_BYTES}" data-max-n="{issue_file.MAX_UPLOAD_FILES}"'
        f' data-note-max="{tracker.FILE_NOTE_MAX}"{attrs}>'
        + ui.hidden("token", token) + ui.hidden("back", back) + hidden
        + head
        + '<div class="ni-b">' + seed_row
        + '<label class="ni-vh" for="ni-text">새 이슈 글</label>'
          f'<textarea id="ni-text" name="text" rows="{rows}" data-wd-compose autocomplete="off"'
          f' placeholder="첫 줄 — 할 일 한 줄&#10;둘째 줄부터 — 세션에게 할 말">{filled}</textarea>'
          f'<p class="ni-hint" data-ni-title>{hint}</p>{where_row}{repo}'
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
          f'<p class="ni-meta">{ui.esc(meta)}</p>{set_link}'
          f'<div class="ni-bt" data-ni-bt>{buttons}</div></div></form>' + scrim)


def block(token, back, preset=None):
    """판 폼 + 스크립트 — 세 보기(차례별·만든 순·상태별)가 도구줄 뒤에 함께 싣는다. 스크립트는 판을 여는 길(도구줄·`n`·FAB·
    `#new`·끌어 놓기)과 보내기를 맡는다(`window.WdNewIssue`). 저장소 화면은 `preset` 을 주고, 저장소 줄의 스타일(`ui.REPOPICK_CSS`)은 그 화면이 싣는다.
    그 밖의 화면은 「안 정함」 저장소 접이(`pick_row`, 이슈 #20179 판 2 갈림길 5)를 늘 세우고 그 스타일을 자산 링크(`ui.REPOPICK_CSS_URL`)로
    잇는다 — 판정을 못 읽으면 접이 없이 선다."""
    hook = f"<script>{ui.NEWISSUE_HOOK_JS}</script>"   # 새 이슈 창 갈고리(이슈 #20485 판 2) — JS 가 돌면 쪽 폼을 걷고 창을 부른다
    if preset:
        form = sheet(token, back, _launch_defaults(), _project_field(), preset, _tails(preset["judged"]))
        return form + hook
    parts = _pick_parts()
    form = sheet(token, back, _launch_defaults(), _project_field(), pick=pick_row(*parts, ui.shown_scope()) if parts else "")
    css = f'<link rel="stylesheet" href="{ui.addr(ui.REPOPICK_CSS_URL)}">' if parts else ""
    return css + form + hook


def _person_settings():
    """새 이슈 창 설정 셋(`newissue.*`, 보는 사람 값) — 못 읽으면 공장값(창 하나가 조각을 막지 않는다)."""
    keys = ("newissue.primary", "newissue.after_launch", "newissue.where")
    try:
        import auth                  # 늦은 import — 순환 막이(`flow_view.open_in` 꼴)
        conn = tracker.connect()
        try:
            return {k: defaults.get(conn, k, auth.acting_user()) for k in keys}
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        f = defaults.factory("ui")
        return {k: f.get(k) for k in keys}


def _customer_seed(cid):
    """고객 화면에서 연 창의 `(제목에 넣을 고객 이름, 고를 프로젝트 id)`(이슈 #20796). 프로젝트가 꼭 하나이고 팀 것이 아닐 때만
    고른다 — 고객 이름이 든 제목이 고르지도 않았는데 팀 서버로 가지 않게. 모르는 번호거나 못 읽으면 `("", 0)` —
    여느 새 창이 선다."""
    if not re.fullmatch("[0-9]{1,18}", cid):
        return "", 0
    try:
        with contextlib.closing(tracker.connect()) as conn:
            book = customer.book(conn)
            name = book.name(int(cid))
            own = [p for p in tracker.project_list(conn) if customer.project_of(book, p).customer_id == int(cid)] if name else []
            return name, own[0]["id"] if len(own) == 1 and not own[0]["team"] else 0
    except sqlite3.Error:
        return "", 0


def _no_where(seen):
    """보던 화면 줄이 서지 않는 화면 — 이슈 목록(`/issues`, 쿼리 무엇이든)."""
    return (seen or "").split("?")[0].split("#")[0] == "/issues"


def _seed_fill(ref):
    """제공자의 `fill` — 제공자가 없으면 None, 제공자가 죽으면 `broke` 를 든 까닭 한 줄이다."""
    fill = plugin_registry.provider_method("issue_seed", "fill")
    if fill is None:
        return None
    try:
        got = fill(ref)
        return got if "why" in got else {"text": str(got["text"]), "line": str(got["line"]), "n": int(got["n"])}
    except Exception as e:  # noqa: BLE001 — 예외 글에 녹음 글이 섞일 수 있어 갈래 이름만 남긴다
        print(f"[newissue] 채울 글을 읽지 못했다 — {type(e).__name__}", file=sys.stderr)
        return {"why": SEED_UNREAD, "issue": None, "broke": True}


def _seed_queue(then, of):
    """「따로 만들기」의 남은 것과 차례 글 — 주소에서 온 값이라 꼴이 틀리면 버린다."""
    then = then if _SEED_REF.fullmatch(then) else ""
    total = int(of) if re.fullmatch(r"[1-9][0-9]?", of) else 0
    nth = total - (len(then.split(",")) if then else 0)
    queue = f"{total}건을 하나씩 만든다 · {nth}번째" if total <= SEED_MAX and nth >= 1 else ""
    return {"then": then, "queue": queue}


def frag(token, q):
    """`GET /issues/new?frag=1` — 새 이슈 창 속 폼 조각 `(code, html)`(이슈 #20485 판 2 3-1, 설계서 6절). `q` 는 `parse_qs` 꼴이다.
    `back` 은 보던 화면 경로 — 폼 칸에는 `issues.safe_back` 로 접은 값이 가고, 보던 화면 줄을 세울지는 접기 전 값으로 가른다.
    `new`·`for` 가 있으면 저장소 화면의 채운 조각이고 모르는 이름이면 404 와 까닭 한 줄이다. `factory=1` 은 담은 공장값을
    올리는 채운 조각이고(발행하는 관제소만) 올릴 것이 없으면 404 다(이슈 #20509). `customer=<번호>` 는 제목을 그 고객 이름으로 시작해 연다. `seed` 는 정리한 글로 채운 조각이다(이슈 #20856) —
    못 채우면 까닭 한 줄과 404, 이미 이슈로 간 것이면 409(번호는 `data-filed`, 여럿 가운데 어느 것인지는 `data-gone`), 제공자가 죽었으면 500 이다. 404 도 없어진 것을 `data-gone` 으로 말한다."""
    def one(k):
        return (q.get(k) or [""])[0]
    seen = one("back")
    back = issues.safe_back(seen)
    key, want = one("new"), one("for")
    factory = one("factory") == "1"
    p = tails = seed = None
    if one("seed") and not (factory or key or want):
        ref = one("seed")
        got = _seed_fill(ref)
        if got is None or "why" in got:
            got = got or {"why": SEED_MISSING}
            code = 409 if got.get("issue") else 500 if got.get("broke") else 404
            went = f' data-filed="{int(got["issue"])}"' if code == 409 else ""       # 창 속이 그 이슈로 가는 길을 세운다
            if got.get("gone"):
                went += f' data-gone="{ui.esc(",".join(got["gone"]))}"'
            return code, f'<p class="ni-hint" role="alert"{went}>{ui.esc(got["why"])}</p>'
        seed = {"ref": ref, **got, **_seed_queue(one("then"), one("of"))}
    if factory or key or want:
        import repos_page            # 늦은 import — repos_page 가 newissue 를 늦게 싣는다
        if factory:
            p = None
            if factory_basket.publisher():
                judged = repos_page.judged()[0]
                conn = tracker.connect()
                try:
                    p = factory_preset(conn, judged)
                finally:
                    conn.close()
        else:
            p = preset(repos_page.judged()[0], key, want)
        if p is None:
            return 404, f'<p class="ni-hint" role="alert">{ui.esc(FACTORY_EMPTY if factory else FRAG_MISSING)}</p>'
        tails = _tails(p["judged"])
    st = _person_settings()
    primary = st.get("newissue.primary") if st.get("newissue.primary") in ("save", "launch") else "save"
    after = st.get("newissue.after_launch") if st.get("newissue.after_launch") in ("stay", "talk") else "stay"
    if factory:
        where = {"on": False}        # 줄은 서되 꺼진 채 — 올리는 글에 설정 화면 주소가 저절로 붙지 않게
    else:
        where = None if p or seed or _no_where(seen) else {"on": st.get("newissue.where") in (True, 1, "1")}
    kw = {"win": True, "primary": primary, "after": after, "where": where}
    if p:
        form = sheet(token, back, _launch_defaults(), _project_field(), p, tails, **kw)
        return 200, f"<style>{ui.REPOPICK_CSS}</style>" + form
    parts = _pick_parts()
    name, project = _customer_seed(one("customer")) if not seed else ("", "")
    form = sheet(token, back, _launch_defaults(), _project_field(project), pick=pick_row(*parts, ui.shown_scope()) if parts else "",
                 seed=seed, name=name, **kw)
    css = f'<link rel="stylesheet" href="{ui.addr(ui.REPOPICK_CSS_URL)}">' if parts else ""
    return 200, css + form


def where_line(path, title):
    """보던 화면 한 줄(설계서 12절) — 「보던 화면: <제목> — <주소>」, 꼴이 틀리면 빈 글(그 줄만 안 붙이고 담기는 한다).
    주소는 `/` 로 시작하고 `WHERE_PATH_MAX` 자 안, 줄바꿈이 없어야 한다. 제목은 `WHERE_TITLE_MAX` 자 안이고 줄바꿈이 없어야 한다."""
    path, title = path or "", (title or "").strip()
    if not path.startswith("/") or len(path) > WHERE_PATH_MAX or len(title) > WHERE_TITLE_MAX:
        return ""
    if any(c in path + title for c in "\r\n"):
        return ""
    return f"{WHERE_HEAD}{title or path} — {path}"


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


def _refused(js, why, code=400, **more):
    if js:
        return code, {"ok": False, "why": why, **more}, ""
    return code, ui.page("이슈", ui.alert("만들지 않았다", why), active="/issues"), ""


def _repo_tags(conn, key, *, launches):
    """고른 저장소를 단 새 이슈의 태그 — 등록 기본 태그의 `repo:` 는 고른 것으로 바뀐다(첫 것이 이긴다). 모르는 키이거나, 세션을 띄울
    (`launches`) 것인데 거기서 못 뜨면 `repos.PickRefused`. 담기만이면 못 띄우는 저장소여도 된다."""
    if launches:
        repos.check_pick(conn, key, lambda: _model(conn))
    elif key != repos.NO_REPO and repos.get(conn, key) is None:       # 「저장소 없음」은 등록 행이 없어도 모르는 키가 아니다
        raise repos.PickRefused(400, key, key, repos.UNKNOWN)
    return repos.swap_tag(defaults.load(conn, "issue")["issue.tags"], key)


# 담당자에게 보내기는 한 번에 하나 — 팀 서버가 답하는 동안(`teamsync.JSON_TIMEOUT`) 들어온 둘째 누름이 첫째의 이슈를 보게
_KEEPER_LOCK = threading.Lock()


SAME_SEC = 600                                       # 같은 요청이 이 안에 또 오면 다시 보낸 것이다 — 본문에 화면 주소와 찍은 시각이 든다
NOT_SENT_HEAD = "[화면 보내기] 담당자에게 가지 않았다 — "
# 못 닿은 것이 아니라 서버가 이 콘솔을 안 받는다(`team.state`) — 사람이 고쳐야 간다
_FIX_FIRST = {"refused": "팀 서버가 연결 토큰을 받지 않는다. 포털에서 토큰을 다시 받아 두면 저절로 간다.",
              "upgrade": "팀 서버가 이 콘솔의 버전을 받지 않는다. 관제소를 새 버전으로 갱신하면 저절로 간다."}


def _not_sent_why(conn, iid):
    """담당자에게 보내다 서버가 안 받은 이슈면 그때 남긴 까닭, 아니면 빈 글."""
    r = conn.execute("SELECT text FROM issue_log WHERE issue_id=? AND substr(text, 1, ?)=? ORDER BY id LIMIT 1",
                     (iid, len(NOT_SENT_HEAD), NOT_SENT_HEAD)).fetchone()
    return r["text"][len(NOT_SENT_HEAD):] if r is not None else ""


def _sent_before(conn, title, body, src=tracker.SCREEN_SEND_SRC, since=None):
    """`SAME_SEC` 안에 내가 담당자에게 보낸 같은 요청(제목·본문·출처가 다 같다)의 이슈 번호, 없으면 None. 첫 줄만 같은 다른 요청은 다른 일이다.
    같은 출처라도 이 창의 「새 이슈」로 만든 것은 담당자에게 간 것이 아니다 — 담당이 남인 팀 이슈, 올라갈 차례인 것, 서버가 안 받은 것만 본다.
    올라가며 안내 행이 된 옛 번호는 셋 다 아니라 새 번호가 잡힌다. `since`(시각 글)를 주면 그때부터 본다 — 화면 마킹의 되보내기는 콘솔이 오래
    꺼졌다 켜진 뒤에도 앞서 만든 이슈를 찾는다. 그 출처는 담당자에게 보내는 길만 쓰므로 까닭을 적기 전에 죽은 개인 이슈도 보낸 것으로 본다."""
    me = teamsync.login(conn)
    for r in conn.execute("SELECT id, assignee, state FROM issue_task WHERE title=? AND body=? AND src_kind=? AND src_detail=? AND created>=?"
                          " AND (created_login='' OR created_login=? COLLATE NOCASE) ORDER BY id DESC",
                          (title, body, *src, since or teamsync.plus(None, -SAME_SEC), me)).fetchall():
        if teamrange.is_team_id(conn, "issue", r["id"]):
            if r["assignee"] and r["assignee"].lower() != me.lower():
                return r["id"]
        elif (_pending(conn, r["id"]) or _not_sent_why(conn, r["id"])
              or (src == tracker.MARK_SEND_SRC and r["state"] != "done")):
            return r["id"]
    return None


def _pending(conn, iid):
    return conn.execute("SELECT state, error FROM team_pending WHERE issue_id=?", (iid,)).fetchone()


def _refusal_text(no, login):
    """팀 서버의 거절(`teamsync.NotTeam`) → 보낸 사람이 읽을 까닭. 담당자가 GitHub 아이디를 바꾸면 팀 설정에는 옛 아이디가 남는다."""
    if no.error == "unknown_person":
        return f"팀 서버에 담당자 {login} 이 없다(아이디가 바뀌었을 수 있다). 관리자가 팀 설정의 「관제소 담당자」를 다시 고른 뒤 새로 보낸다."
    return no.message


def _to_keeper(title, body, files, src=tracker.SCREEN_SEND_SRC, since=None):
    """화면 보내기 창이 관제소 담당자에게 보낸 요청(`to=keeper`, 이슈 #20110 판단 43~47) → (code, JSON 답, ""). `src` 는 만들 이슈의 출처 —
    화면 마킹 보내기(이슈 #20442)는 `tracker.MARK_SEND_SRC` 를 싣는다. 같은 요청 알아보기(`_sent_before`)도 그 출처와 `since` 로 본다.

    담당자(`screensend.keeper`)와 프로젝트(`screensend.PROJECT`)는 이 콘솔이 정한다. 폼에서 읽는 것은 글과 그림뿐이다 — 받는 사람·저장소·
    띄우기·다듬기 칸은 실려 와도 보지 않는다. 세션은 띄우지 않고 등록 기본값(태그·처리 주체)도 안 쓴다: 처리 주체가 「클로드」인 팀 이슈는 담당자의
    콘솔이 저절로 띄운다(`tracker.launch_queue`). 그래서 `issues.create_core` 를 지나지 않는다.

    두 콘솔 어디서도 사람이 누를 때만 시작한다 — 정리자처럼 스스로 이슈를 고르는 일은 `tracker.by_hand_clause` 로 뺀다.

    답의 `team` — `sent` 팀 서버가 받았다(팀 번호), `piclate` 글은 갔고 그림은 보낼 칸에 남아 저절로 간다, `picrefused` 글은 갔고 그림은
    서버가 안 받았다(저절로 안 간다), `queued` 못 보내 개인 번호로 담았고 저절로 올라간다(`team_pending`, 사람이 먼저 고칠 것이 있으면 `why`),
    `refused` 서버가 받지 않아 개인 이슈로 남았다. `picrefused`·`refused` 는 `why` 가 까닭이고 `ok` 가 거짓이다. 그림을 못 담았으면 `failed` 가
    차고 `ok` 가 거짓이다. 안 받은 이슈는 팀 프로젝트에 묶지 않는다 — 「팀으로 올리기」로 올리면 담당이 보낸 사람이 된다.
    담당자나 팀 프로젝트가 없으면 400 이고 아무것도 안 만든다. 500 은 팀 서버에 이미 생겼을 수 있다."""
    out = {"ok": False, "issue": None, "title": title, "uploaded": [], "failed": [], "launched": False, "talk": "", "loc": "", "why": "",
           "team": "", "keeper": ""}
    try:
        with _KEEPER_LOCK:
            conn = tracker.connect()
            try:
                login = screensend.keeper(conn)
                if not login:
                    return _refused(True, "지금은 관제소 담당자가 없다. 보낼 곳을 다시 고른다. 아무것도 만들지 않았다.")
                proj = tracker.project_get(conn, screensend.PROJECT)
                if proj is None or not proj["team"]:
                    return _refused(True, f"팀에 관제소 프로젝트({screensend.PROJECT})가 없어 담당자에게 보낼 수 없다. 관리자가 팀 프로젝트로 만든 뒤 "
                                          "다시 보낸다. 아무것도 만들지 않았다.")
                body, no = body or "", []
                iid = _sent_before(conn, title, body, src, since)
                if iid is None:
                    iid = tracker.create(conn, title, body=body, size=defaults.factory("issue")["issue.size"], projects=[proj["id"]],
                                         assignee=login, src=src, refused=no)
                if not iid:
                    return 500, {**out, "why": "이슈를 적지 못했다"}, ""
                if no:
                    tracker.add_log(conn, iid, NOT_SENT_HEAD + _refusal_text(no[0], login))
                got, wait = teamrange.is_team_id(conn, "issue", iid), _pending(conn, iid)
                if src == tracker.MARK_SEND_SRC and not got and not wait and not _not_sent_why(conn, iid):
                    # 거절된 뒤 까닭을 적기 전에 끊긴 이슈를 다시 만났다
                    tracker.add_log(conn, iid, NOT_SENT_HEAD + "팀 서버가 받지 않았다(까닭은 적히지 않았다).")
                out.update(issue=iid, loc=issues.detail_loc(iid, "/issues"), keeper=got and tracker.get(conn, iid)["assignee"] or login)
                if got:
                    out["team"] = "sent"
                elif wait and wait["state"] != "held":
                    out.update(team="queued", why=_FIX_FIRST.get(teamsync.setting(conn, "team.state"), ""))
                else:
                    out.update(team="refused", why=wait["error"] if wait else _not_sent_why(conn, iid))
                _keep_pictures(conn, iid, files, out)
                if got:
                    _late_pictures(conn, iid, out)
            finally:
                conn.close()
    except sqlite3.Error as e:
        return 500, {**out, "why": f"저장소 오류 — {str(e) or e.__class__.__name__}"}, ""
    out["ok"] = out["team"] not in ("refused", "picrefused") and not out["failed"]
    return 200, out, ""


def _keep_pictures(conn, iid, files, out):
    """그림을 이슈에 붙이고 답(`uploaded`·`failed`)을 채운다. 둘째 누름이 또 실어 온 같은 이름은 다시 안 붙인다."""
    have = {f["name"] for f in tracker.files_for(conn, iid)}
    new = [f for f in files if f["filename"] not in have]
    results, _saved = issue_file.store_files(conn, iid, new, [""] * len(new))
    out.update(issue_file.upload_answer(results + [(f["filename"], True, "") for f in files if f["filename"] in have]))
    if out["failed"]:
        try:
            tracker.add_log(conn, iid, fail_line(out["failed"], wanted_session=False))
        except sqlite3.Error:
            pass                         # 글은 이미 갔다 — 로그 한 줄이 그 답을 막지 않는다


def _late_pictures(conn, iid, out):
    """팀 이슈에 글은 갔는데 서버에 없는 그림이 있으면 답의 `team` 을 바꾼다 — 보낼 칸이 막혔으면(서버가 안 받았다) `picrefused` 와 까닭.
    그때는 이슈 로그에도 한 줄 남긴다 — 로그는 팀 서버로 가서 담당자가 그림이 안 온다는 것을 안다. 다시 눌러도 한 줄이다."""
    here = {f["id"]: f["name"] for f in tracker.files_for(conn, iid) if not teamrange.is_team_id(conn, "issue_file", f["id"])}
    if not here:
        return
    held = conn.execute("SELECT row_id, error FROM sync_outbox WHERE issue_id=? AND entity='file' AND state='held'"
                        f" AND row_id IN ({','.join('?' * len(here))})", (iid, *here)).fetchone()
    out["team"] = "picrefused" if held else "piclate"
    if not held:
        return
    out["why"] = held["error"]
    line = fail_line([{"name": here[held["row_id"]], "why": f"팀 서버가 받지 않았다({held['error']})"}], wanted_session=False)
    if conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND text=?", (iid, line)).fetchone() is None:
        try:
            tracker.add_log(conn, iid, line)
        except sqlite3.Error:
            pass                         # 글은 이미 갔다 — 로그 한 줄이 그 답을 막지 않는다


_FACTORY_LOCK = threading.Lock()      # 이미 올렸나 보기·이슈 만들기·올린 벌 적기가 한 덩이다. 팀 이슈면 서버를 기다리므로 담기의 자물쇠와 따로 둔다
_SEED_LOCK = threading.Lock()         # 같은 덩이의 씨앗 것 — 창 둘에서 담아도 이슈가 둘 생기지 않게(이슈 #20856)


def _filed(js, why, no, gone=()):
    """이미 이슈로 간 것이라는 409 — 그 이슈로 가는 길을 준다. `gone` 은 여럿 가운데 이미 간 씨앗 것이다."""
    if js:
        return 409, {"ok": False, "why": why, "filed": no, **({"gone": list(gone)} if gone else {})}, ""
    go = f'<a class="btn sm" href="{ui.base()}/issues/{int(no)}">이슈 열기</a>'
    return 409, ui.page("이슈", ui.alert("만들지 않았다", why, act=go), active="/issues"), ""


def _seed_refused(js, got):
    """담을 때 씨앗을 못 채우면 — 이미 간 것은 409, 제공자가 죽었으면 500, 그 밖은 400."""
    got = got or {"why": SEED_MISSING}
    if got.get("issue"):
        return _filed(js, got["why"], got["issue"], got.get("gone") or ())
    more = {"gone": list(got["gone"])} if got.get("gone") else {}
    return _refused(js, got["why"], 500 if got.get("broke") else 400, **more)


def _seed_source(ref):
    """이슈의 출처 칸에 적을 제공자의 열쇠, 없으면 빈 글."""
    source = plugin_registry.provider_method("issue_seed", "source")
    return source(ref) if source else ""


def _seed_made(ref, iid):
    """생긴 이슈를 제공자에 적는다. 못 적었으면 거짓 — 이슈는 이미 있으니 만들기의 답은 그대로다."""
    made = plugin_registry.provider_method("issue_seed", "made")
    try:
        made(ref, iid)
        return True
    except Exception as e:  # noqa: BLE001 — 예외 글에 녹음 글이 섞일 수 있어 갈래 이름만 남긴다
        print(f"[newissue] #{iid} 가 온 곳을 적지 못했다 — {type(e).__name__}", file=sys.stderr)
        return False


def _factory_filed(js, nos):
    """모두 이미 올린 공장값이라는 409 — 여럿이면 새 이슈로 가는 길을 준다."""
    return _filed(js, f"{FACTORY_FILED} #" + ", #".join(str(n) for n in nos), nos[0])


def _file_factory(conn, iid, items):
    """올린 공장값을 적는다. 실패해도 이슈는 이미 있으니 표준 오류에 한 줄만 남긴다."""
    try:
        factory_basket.file(conn, iid, items)
    except Exception as e:  # noqa: BLE001 — 적기가 이슈 만들기의 답을 막지 않는다
        print(f"[newissue] #{iid} 의 올린 공장값을 적지 못했다 — {type(e).__name__}: {e}", file=sys.stderr)


class Filed(NamedTuple):
    """`file` 의 답 — `iid` 가 없으면 아무것도 안 만들었고 `why` 가 까닭, `code` 가 그 상태 코드다. `got` 은 `before` 가 거절하며 준 사전,
    `warned` 는 이슈는 생겼는데 `after` 가 제 기록을 못 적었다는 뜻이다."""
    iid: int | None
    why: str = ""
    code: int = 200
    got: dict | None = None
    warned: bool = False


def file(conn, *, title, body, repo, launches, src_detail, before=None, after=None, dedup=True, source="", form=None, lock=None):
    """이슈 하나를 만든다 → `Filed`. 새 이슈 창(`handle_post`)과 아이디어 여럿을 뒤에서 만드는 쪽(이슈 #20897)이 함께 쓴다 — 저장소를 다는 법과
    둘이 안 되게 하는 법을 두 벌로 두지 않는다.

    `repo` 는 저장소 키나 `repos.NO_REPO`, 빈 글은 「안 정함」, None 은 등록 기본값이다. `launches` 는 이어서 세션을 띄울 것인가다 — 못 띄우는
    저장소면 만들기 전에 거절한다. `form` 은 `issues.create_core` 에 더 넘길 칸이다.

    `before()` 는 만들기 바로 앞에서 다시 보는 자리라 사전을 주면 안 만들고 그것을 `got` 에 담는다. `after(iid)` 는 부른 쪽이 이음을 적는 자리다 —
    참을 안 주거나 예외면 `warned` 이고 이슈는 남는다. 둘과 만들기가 한 덩이여야 창 둘에서 눌러도 하나만 생기므로 `lock`(없으면 `_SEED_LOCK`)
    안에서 돈다. 셋 다 없는 보통 만들기는 잠그지 않는다 — 팀 서버를 기다리는 남의 만들기에 막힐 까닭이 없다.

    출처가 사람이려면 부르는 스레드에 `web` 이 심겨 있어야 한다(`tracker.set_src`)."""
    form = {**(form or {}), "title": [title], "body": [body or ""]}
    if repo:
        try:
            form["tags"] = [_repo_tags(conn, repo, launches=launches)]
        except repos.PickRefused as e:
            return Filed(None, repo_pick.refusal_text(e, "아무것도 만들지 않았다"), e.code)
    elif repo is not None:
        form["tags"] = [repos.swap_tag(defaults.load(conn, "issue")["issue.tags"], "")]
    if lock is None:
        lock = _SEED_LOCK if before or after or source else contextlib.nullcontext()
    with lock:
        got = before() if before else None
        if got is not None:
            return Filed(None, got.get("why") or "", 409, got)
        iid, why, _hint = issues.create_core(conn, form, src_detail=src_detail, repo=repo, dedup=dedup, source=source)
        if why:
            return Filed(None, why, 400)
        if not iid:
            return Filed(None, "이슈를 만들지 못했다 — 등록 기본값(크기)을 확인해라", 500)
        warned = False
        if after:
            try:
                warned = not after(iid)
            except Exception as e:  # noqa: BLE001 — 예외 글에 녹음 글이 섞일 수 있어 갈래 이름만 남긴다
                print(f"[newissue] #{iid} 를 만든 뒤의 기록을 적지 못했다 — {type(e).__name__}", file=sys.stderr)
                warned = True
        return Filed(iid, warned=warned)


def handle_post(fields, files):
    """`POST /issues/new` multipart → (code, 답, loc). 답은 `fmt=json` 이면 사전(콘솔이 JSON 으로 낸다), 아니면 HTML 이고
    `loc` 이 있으면 302 다.

    차례(r1 점검 문항 7·22·23): ① 담기(`issues.create_core` — 같은 제목 10초 가드도 그대로라, 두 번 누름은 같은 번호를 돌려받고
    첨부는 그 이슈에 붙는다) ② 첨부 올리기(`issue_file.store_files` — 첨부 카드와 같은 상한·0 바이트·개수 규칙) ③ 첨부가
    **모두** 올랐을 때만 띄우기(`launch=1` → `issues.launch_new`) 또는 다듬기(`refine=1` → 재해석 세션, 첨부 줄이 프롬프트에
    실린다). 하나라도 못 올리면 이슈는 남기고 세션은 띄우지 않으며 로그에 `[첨부 실패]` 한 줄을 남긴다(판단 28).

    JSON 답 `{ok, issue, title, uploaded, failed, launched, talk, loc, why}`(API 자리를 기다리면 `waiting` 도) — `ok` 는 요청한 일이 다 됐나(담기만이면 첨부까지,
    띄우기면 세션까지). 제목이 비면 400 `{ok:false, why}` 이고 아무것도 안 만든다. JS 없는 답: 띄우기 성공 302 대화 면, 담기만
    성공 302 `back?added=N`(빠른등록과 같다), 첨부 실패 302 상세 `?upfail=1#files`, 띄우기 거절·실패 302 그 이슈 머리 줄(`look=`).

    칸 `repo`(판의 저장소 접이 — 저장소 화면에서 연 판, 이슈 #20179 판 2 부터는 모든 판. 「안 정함」은 빈 값이다)는 그 이슈의 `repo:` 태그가 된다. 못 고르는 저장소면 **만들기 전에** 거절한다. `home=repos` 면 JSON 답에
    `home`(저장소 화면 주소)이 들고 JS 없는 담기만의 302 도 그리로 간다. 그때 `repo` 와 `home_key` 가 다 비었으면 등록 전인 폴더의 할 일이라
    등록 기본 태그의 `repo:` 도 뗀다.

    칸 `to` 는 화면 보내기 창이 싣는다(이슈 #20110) — `keeper` 는 관제소 담당자에게 보내는 팀 이슈라 `_to_keeper` 가 따로 맡고, `new` 는 출처만
    「화면 보내기」다. 모르는 값이면 만들지 않는다.

    칸 `factory` 는 공장값 바꾸기 채운 조각이 싣는다(이슈 #20509). 꼴이 깨졌으면 아무것도 안 만든다. 성하면 크기 S 로 만들고 번호를
    받은 바로 뒤에 올린 항목을 적는다 — 적기가 실패해도 이슈는 남는다. 글은 이 칸이 아니라 `text` 에서만 온다. 항목이 모두 열린 이슈에 같은
    값으로 올라 있으면 만들지 않고 409 `{ok:false, why, filed:N}` 이다(창 둘에서 보냈거나, 답이 끊겨 다시 보냈다). `refine=1` 과 함께 오면
    거절한다.

    칸 `seed` 는 정리한 글로 채운 창이 싣는다(이슈 #20856). 만들기와 같은 잠금 안에서 제공자에게 다시 물어 못 채우면 만들지 않는다 —
    이미 간 것은 409 `{ok:false, why, filed:N, gone:[이미 간 것]}`, 그 밖은 400 이다(없어진 것이 있으면 `gone:[없어진 것]`). 글은 `text` 에서만 오고 보던 화면 줄은 안 붙인다. 번호를 받은 바로
    뒤에 제공자가 적고, 못 적으면 JSON 답에 `warn` 이 선다(이슈는 남는다). `refine=1`·`factory`·`to=keeper` 와 함께 오면 거절한다."""
    js = _f(fields, "fmt") == "json"
    back = issues.safe_back(_f(fields, "back"))
    if "text" in fields:
        title, body = inbox._split(_f(fields, "text"))
    else:
        title, body = _f(fields, "title").strip(), issues._norm_text(_f(fields, "body")).strip()
    if not title:
        return _refused(js, TITLE_MISSING)
    seeded, seed = "seed" in fields, _f(fields, "seed")
    if seeded:
        if _f(fields, "refine") == "1":
            return _refused(js, SEED_REFINE)
        if "factory" in fields or _f(fields, "to") == "keeper":
            return _refused(js, SEED_OTHER)
        if not seed or plugin_registry.provider_method("issue_seed", "fill") is None:
            return _refused(js, SEED_MISSING)
    # 새 이슈 창의 보던 화면(#20485 판 2) — 씨앗 창에는 그 줄이 없다
    line = "" if seeded else where_line(_f(fields, "where_path"), _f(fields, "where_title"))
    if line:
        body = (body + "\n\n" if body else "") + line
    factory = None
    if "factory" in fields:
        factory = _factory_items(_f(fields, "factory"))
        if factory is None:
            return _refused(js, FACTORY_BROKEN)
        if _f(fields, "refine") == "1":
            return _refused(js, FACTORY_REFINE)
    to = _f(fields, "to")
    if to == "keeper":
        return _to_keeper(title, body, files)
    if to not in ("", "new"):
        return _refused(js, "모르는 보낼 곳이다 — 아무것도 만들지 않았다")
    want_launch = _f(fields, "launch") == "1"
    want_refine = _f(fields, "refine") == "1" and not want_launch
    form = {"back": [back],
            "to_claude": ["1" if _f(fields, "to_claude") == "1" else ""],
            "project": fields.get("project") or []}      # 판의 「프로젝트」 접이(합류한 콘솔, 이슈 #2294 판 C)
    if factory:
        form["size"] = [FACTORY_SIZE]
    out = {"ok": False, "issue": None, "title": title, "uploaded": [], "failed": [], "launched": False,
           "talk": "", "loc": "", "why": ""}
    repo, home = _f(fields, "repo").strip() or None, ""
    if not repo and _f(fields, "home") == "repos" and not _f(fields, "home_key"):
        repo = ""                                  # 선언 없는 폴더의 할 일 — 어느 저장소에도 안 단다
    try:
        conn = tracker.connect()
        try:
            before = after = None
            if factory:
                def before():
                    had = factory_basket.filed_open(conn, factory)
                    return {"filed": had} if had else None

                def after(iid):
                    _file_factory(conn, iid, factory)
                    return True
            elif seeded:
                def before():
                    got = _seed_fill(seed) or {"why": SEED_MISSING}
                    return got if "why" in got else None

                def after(iid):
                    return _seed_made(seed, iid)
            filed = file(conn, title=title, body=body, repo=repo, launches=want_launch or want_refine, form=form,
                         src_detail=tracker.SCREEN_SEND_SRC[1] if to else SRC_DETAIL, before=before, after=after,
                         dedup=not seeded, source=_seed_source(seed) if seeded else "", lock=_FACTORY_LOCK if factory else None)
            if filed.got is not None:
                return _factory_filed(js, filed.got["filed"]) if factory else _seed_refused(js, filed.got)
            if not filed.iid:
                return _refused(js, filed.why, filed.code)
            iid = filed.iid
            if filed.warned:
                out["warn"] = SEED_WARN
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
                out.update(ok=got.launched or got.waiting, launched=got.launched, why=got.why, loc=got.loc,
                           talk=got.loc if got.launched else "", **({"waiting": True} if got.waiting else {}))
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
