"""인박스 `/inbox` — 이슈 이전(以前)의 캡처 층(이슈 #354).

메모장이 아니라 **프롬프트의 원료를 쌓는 곳**이다. 던져둔 조각이 여물면
그대로 발사 프롬프트가 된다(Task 4). 그래서 제목 칸이 없다 — 첫 줄이 제목이고
나머지가 본문이다. 필드를 하나라도 요구하면 "아직 이슈로 만들 만큼 여물지
않은 것"이 다시 못 들어온다.

조각은 `issue.kind='idea'` 로 살고 이슈 화면에는 VIEW `issue_task` 가 가린다
(tracker Task 1). 사람 유래 텍스트는 전부 `ui.esc` — 이 페이지에 ops 토큰이
실린다.
"""
import json
import re
import sqlite3

import config
import defaults
import driver
import repo_pick
import repo_state
import repos
import issue_file
import issue_report
import prompt_pieces
import textlinks
import tracker
import ui

WHERE_INBOX = "인박스에서 골랐다"        # `[저장소]` 로그의 꼬리
THROW_ROWS = 6          # 던지기 상자 줄 수 — 한 줄이면 quick_form 과 같아진다


def _split(text):
    """첫 줄 = 제목, 나머지 = 본문. 빈 입력은 (None, None)."""
    t = (text or "").replace("\r\n", "\n").strip()
    if not t:
        return None, None
    head, _, rest = t.partition("\n")
    return head.strip(), rest.strip()


def throw_form(token):
    """던지기 상자. 저장 뒤 같은 화면으로 돌아온다 — 연속 투입이 되어야 한다."""
    return (f'<div class="card"><form action="{ui.base()}/inbox/new" method="post" data-draft="inbox">'
            + ui.hidden("token", token)
            + f'<textarea name="text" rows="{THROW_ROWS}" '
              'placeholder="지금 머릿속에 있는 것 — 첫 줄이 제목이 된다. '
              '여물지 않아도 된다" autocomplete="off"></textarea>'
              '<div class="btns qbtns"><button type="submit" class="btn wide"'
            + ui.tip("이슈를 만들지 않고 조각으로 담는다 — 나중에 기르거나 "
                     "그대로 띄운다")
            + '>담기</button></div></form></div>')


def team_marks_form(token):
    """「팀 포털 마크 불러오기」(이슈 #2182) — 143 팀 포털이 모은 화면 마크를 당겨 인박스 묶음에 담는다."""
    return (f'<form action="{ui.base()}/inbox/team-marks" method="post">'
            + ui.hidden("token", token)
            + '<div class="btns end"><button type="submit" class="btn sm ghost"'
            + ui.tip("팀 포털에서 찍은 화면 마크 중 아직 안 담은 것을 화면별 묶음으로 담는다")
            + f'>{ui.icon("download")} 팀 포털 마크 불러오기</button></div></form>')


def render_page(token, *, added=None, team=None):
    """`team` 은 팀 포털 마크 불러오기의 결과 토스트 글(`teammarks.message`) — 쿼리 숫자·사유 키로만 짓는다."""
    conn = tracker.connect()
    try:
        rows = tracker.list_ideas(conn)
    finally:
        conn.close()
    body = (ui.toast("담았다", f"/inbox/{added}") if added else "")
    body += ui.toast(team) if team else ""
    body += throw_form(token)
    body += team_marks_form(token)
    body += (_rows_html(rows) if rows
             else ui.empty("담긴 조각이 없다. 위에 던져 두면 여기 쌓인다."))
    # 자동 갱신 없음 — 던지기 입력이 날아가면 안 된다(ui.page 주석의 규칙).
    return ui.page("인박스", body, active="/inbox", fresh="issues decisions")


def _rows_html(rows):
    # `.rows` 로 감싼다(이슈 #695 K) — 맨 카드에 `.row` 를 직접 두면 카드 여백
    # 위에 행 여백이 겹치고 첫 행의 선이 빈 머리 띠로 보였다. 다른 목록 화면의
    # 관용구(카드 안 `.rows`)와 같은 모양이 된다.
    out = '<div class="card"><div class="rows">'
    for r in rows:
        out += (f'<div class="row"><a href="{ui.base()}/inbox/{r["id"]}">'
                f'{ui.esc(r["title"])}</a>'
                f'<div class="row-detail">{ui.ago(r["updated"])}</div></div>')
    return out + "</div></div>"


def handle_new(form):
    """POST /inbox/new → (code, html, location)."""
    title, body = _split((form.get("text") or [""])[0])
    if not title:
        return 400, ui.page("인박스", ui.empty("빈 조각은 담지 않는다."),
                            active="/inbox"), ""
    conn = tracker.connect()
    try:
        # 출처(이슈 #619 A2) — 인박스 **새 항목**이다. 실제 승격
        # (`tracker.promote`)은 UPDATE 뿐이라 여기 심을 것이 없다.
        iid = tracker.create(conn, title, body=body or "", kind="idea",
                             src=("web", "인박스 등록"))
    finally:
        conn.close()
    if not iid:
        return 400, ui.page("인박스", ui.empty("담지 못했다."),
                            active="/inbox"), ""
    return 302, "", f"/inbox?added={iid}"


# ── 화면 마킹(이슈 #1120, #1113 설계 §9.5) — 화면에서 찍은 자리를 조각으로 ──
#
# 마크 하나가 조각 하나다. 조각들은 열린 「화면 마킹」 묶음(태그 `MARK_TAG` 를 단 최상위
# 조각) 밑에 묶이고, 묶음 상세의 기존 「발사」가 그대로 넘긴다. 캡처는 담지 않는다(D7 ①) —
# 선택자와 뷰포트가 있으면 발사된 세션이 `capture shot` 으로 같은 자리를 다시 찍는다.
#
# 묶음 표식이 제목이 아니라 태그인 이유: 제목은 「관제소 화면 마킹 N건」으로 마크마다
# 바뀌고, 승격 뒤에도 남아야 발사 머리말(`mark_preamble`)이 그 이슈를 알아본다.

MARK_TAG = "화면마킹"
# 마크가 속한 저장소 키(이슈 #2005) — 마크는 관제소 화면에서 찍으니 그 고칠 자리는 관제소 저장소다. 묶음과 마크가
# `repo:<키>` 를 달아, 발사된 세션이 site 기본 저장소가 아니라 이 저장소 폴더에서 뜬다(`repos.repo_key_for`).
# 키는 `config.SELF_REPO[0]` 이다(이슈 #2294 판 A) — 관제소 트리가 든 저장소가 바뀌어도(전환 뒤) 따라간다. 늦은 값이라
# 모듈 상수로 복사하지 않고 마크마다 읽는다. 빈 값(못 잰 것)이면 태그를 달지 않는다.
MARK_GROUP_TITLE = "관제소 화면 마킹 {n}건"
MARK_EXCERPT = 80        # 요소 글 발췌 상한(설계 §9.5)
MARK_WHOLE = "(화면 전체)"   # 요소 없이 화면에 거는 마크의 자리 글
# 칸마다 상한 — 사람이 찍는 값이지만 JSON 은 무엇이든 실을 수 있다. 넘치면 자른다(거절하지
# 않는다 — 찍은 사람이 손쓸 방법이 없는 칸들이다). 메모만은 사람 글이라 넘치면 400 이다.
_MARK_CAP = {"path": 400, "title": 120, "selector": 400}
MARK_MEMO_MAX = 4000
# 한 마크의 자리 여럿(이슈 #20485 판 2, 설계 specs/2026-12-18-multishot-design.md) — 안전 막이라 설정이 아니라 코드 상수다.
MARK_MAX_PLACES = 12                    # 자리 상한(이슈 #20568 시안 판단 — 화면 여럿). GET /inbox/mark 의 `cap` 으로 브라우저가 읽는다. 화면 수 상한도 같다
MARK_MAX_PIC = 8 * 1024 * 1024          # 그림 한 장 — markbatch.MAX_PIC 과 같은 값(tests/test_mark_places.py 가 잰다)
# 담기·세션 보내기 multipart 상한 — 자리 수에 곱하지 않고 고정한다(자리 12곳이어도 요청 상한은 그대로). 그림 합이 넘으면 브라우저가 질을 낮춘다
MARK_MAX_POST = 6 * MARK_MAX_PIC + 256 * 1024
MARK_NOTE_MAX = 200                     # 자리 메모 한 줄
MARK_PIC_FAIL = "그림 없음(찍지 못했다)"   # `markreq` 가 이 글로 읽는다 — markreq 가 이 모듈을 실어 거꾸로는 못 싣는다
MARK_PIC_USER = "그림 없음(사람이 뺐다)"   # 팀원 콘솔의 「그림 빼기」
MARK_MASKED = "그림에서 입력칸 {n}곳의 값을 가렸다"
MARK_AREA = "(끌어 고름)"                # 끌어 그린 자리의 머리 — 뒤에 넓이를 감싼 요소의 선택자
_PLACE_KINDS = ("el", "area", "whole")
_PIC_FIELD = re.compile(r"pic[1-9][0-9]?")
_SHELL_PCT = {ch: f"%{ord(ch):02X}" for ch in "$`\\\"' "}


def _clip(v, n):
    t = " ".join(str(v or "").split())
    return t if len(t) <= n else t[:n - 1] + "…"


def _int(v, lo=0, hi=100000):
    try:
        n = int(round(float(v)))
    except (TypeError, ValueError):
        return None
    return n if lo <= n <= hi else None


# 팀 포털 화면 마킹(이슈 #2182, `teammarks.py`) — 143 빌드 서비스가 모은 마크를 당겨 온 묶음. 화면 경로마다
# 열린 묶음 하나이고 본문 첫 줄 `TEAM_GROUP_HEAD + 화면 주소` 로 찾는다. 관제소 묶음(`MARK_TAG`)과 태그가 달라
# `open_mark_group` 은 팀 묶음을 못 보고 팀 묶음 찾기(`teammarks.open_team_group`)는 관제소 묶음을 못 본다.
TEAM_MARK_TAG = "팀포털마킹"
TEAM_GROUP_TITLE = "팀 포털 화면 마킹 {n}건 · {screen}"
TEAM_GROUP_HEAD = "팀 포털 화면: "
_TEAM_TITLE_RE = re.compile(r"^팀 포털 화면 마킹 \d+건")


def is_mark_group(row):
    """조각이나 이슈 행이 **관제소** 화면 마킹 묶음인지 — 태그로만 가른다(승격 뒤에도 같은 답)."""
    return MARK_TAG in (row.get("tags") or "").split(",") if row else False


def is_team_mark_group(row):
    """팀 포털 화면 마킹 묶음인지(이슈 #2182) — 태그로만 가른다."""
    return TEAM_MARK_TAG in (row.get("tags") or "").split(",") if row else False


def is_any_mark_group(row):
    """관제소든 팀 포털이든 마킹 묶음인지 — 승격 때 마크를 닫고 본문으로 옮기는 갈래를 고른다."""
    return is_mark_group(row) or is_team_mark_group(row)


def team_group_title(n, screen):
    return TEAM_GROUP_TITLE.format(n=n, screen=_clip(screen, _MARK_CAP["title"]))


def group_title(row, n):
    """마킹 묶음의 제목을 n 건으로 다시 쓴 것 — 마킹 묶음이 아니면 None. 팀 묶음은 화면 제목 꼬리를 살린다."""
    if is_mark_group(row):
        return MARK_GROUP_TITLE.format(n=n)
    if is_team_mark_group(row):
        t = row.get("title") or ""
        if _TEAM_TITLE_RE.match(t):
            return _TEAM_TITLE_RE.sub(f"팀 포털 화면 마킹 {n}건", t, count=1)
        return team_group_title(n, "")
    return None


def open_mark_group(conn):
    """열린 화면 마킹 묶음(최상위 조각, 닫히지 않음) — 없으면 None. 여럿이면 가장 새 것.

    원문 표를 직접 읽지 않고 `tracker.list_ideas` 를 거른다 — 조각 조회는 그 함수 한 곳이
    맡는다(누수 그물, tests/test_inbox_leak.py)."""
    rows = [r for r in tracker.list_ideas(conn)
            if r.get("state") != "done" and is_mark_group(r)]
    return max(rows, key=lambda r: r["id"]) if rows else None


def _place_head(p):
    if not p["selector"]:
        return MARK_WHOLE
    return f"{MARK_AREA} {p['selector']}" if p["kind"] == "area" else p["selector"]


def _place_lines(p, *, note):
    out = []
    if p["selector"]:
        if p["excerpt"]:
            out.append(f"글: 「{p['excerpt']}」")
        if p["rect"]:
            x, y, w, h = p["rect"]
            # 셸 창이 있으면 그 창이 기준이라 `win` 은 안 싣는다(`parse_places` 도 함께 거른다)
            suffix = (f" · 셸 창 {p['shell'][0]}×{p['shell'][1]}" if p["shell"]
                      else f" · 창 {p['win'][0]}×{p['win'][1]}" if p.get("win") else "")
            out.append(f"좌표: {x},{y} · {w}×{h}{suffix}")
    if note and p["note"]:
        out.append(f"메모: {p['note']}")
    if p["shot"] in ("fail", "user"):
        out.append(MARK_PIC_FAIL if p["shot"] == "fail" else MARK_PIC_USER)
    elif p["shot"]:
        out.append(f"그림: {p['shot']}")
        if p.get("masked"):
            out.append(MARK_MASKED.format(n=p["masked"]))
    return out


def _screen_head(label, s):
    head = f"{label}: {s['path']}"
    if s["title"]:
        head += f" ({s['title']})"
    if s["vw"] and s["vh"]:
        head += f" · {s['vw']}×{s['vh']}"
    return head


def mark_body(m, *, places=None, screens=None):
    """마크 dict → 조각 본문(설계 §9.5 의 꼴). 사람이 읽고 세션이 그대로 `capture shot` 인자로
    옮겨 적는 글이라 칸 이름을 줄 머리에 둔다.

    `places`(`parse_places` 의 목록)를 주면 자리 여럿 설계(specs/2026-12-18-multishot-design.md 4절)의 꼴이다 —
    자리 하나면 지금 줄에 필요한 줄만 붙고(자리 메모는 안 쓴다), 둘 이상이면 `자리 n:` 머리와 두 칸 들여 쓴 칸 줄이다.
    `screens`(`parse_screens` 의 목록)를 더 주면 자리가 든 화면이 둘 이상일 때(이슈 #20568, 시안 9절) 화면마다 `화면 k:` 줄 아래
    그 화면의 자리를 잇는다(화면 번호는 자리가 든 화면끼리 1부터). 자리가 든 화면이 하나뿐이면 그 화면의 주소로 머리를 짓는 지금 꼴이다.
    인자 하나로 부르면 지금과 바이트까지 같다(팀원 갈래 `markbatch`·`markreq` 가 부른다)."""
    used = sorted({p.get("s", 0) for p in places}) if places else []
    if screens and len(used) >= 2:
        lines = []
        for k, si in enumerate(used, 1):
            lines.append(_screen_head(f"화면 {k}", screens[si]))
            for p in places:
                if p.get("s", 0) == si:
                    lines.append(f"자리 {p['n']}: {_place_head(p)}")
                    lines += ["  " + t for t in _place_lines(p, note=True)]
        return "\n".join(lines)
    if screens and used and used[0] != 0:
        m = {**m, **{k: screens[used[0]][k] for k in ("path", "title", "vw", "vh")}}
    head = _screen_head("화면", m)
    if places is not None:
        if len(places) == 1:
            p = places[0]
            return "\n".join([head, f"자리: {_place_head(p)}", *_place_lines(p, note=False)])
        lines = [head]
        for p in places:
            lines.append(f"자리 {p['n']}: {_place_head(p)}")
            lines += ["  " + t for t in _place_lines(p, note=True)]
        return "\n".join(lines)
    lines = [head, f"자리: {m['selector'] or MARK_WHOLE}"]
    if m["selector"]:
        if m["excerpt"]:
            lines.append(f"글: 「{m['excerpt']}」")
        if m["rect"]:
            x, y, w, h = m["rect"]
            lines.append(f"좌표: {x},{y} · {w}×{h}")
    return "\n".join(lines)


def _screen_path(raw):
    """화면 주소 한 칸 → (거른 경로, None) 또는 (None, 사유) — 맨 위 칸과 `screens` 의 칸이 같은 함수로 거른다."""
    # 셸이 뜻을 붙이는 글자는 퍼센트로 바꾼다 — 머리말이 세션에게 이 경로를 큰따옴표 안
    # `--url "…<화면>"` 으로 옮겨 적게 해서, `$(…)`·백틱이 그대로 오면 명령 치환이 된다
    # (#1120 리뷰). 브라우저는 경로와 질의의 `$`·백틱을 인코딩하지 않는다.
    path = "".join(_SHELL_PCT.get(ch, ch) for ch in _clip(raw, _MARK_CAP["path"]))
    # 같은 콘솔의 화면 경로만 받는다 — 세션이 이 글을 `--url <관제소><경로>` 로 이어 쓴다.
    if not path.startswith("/") or path.startswith("//"):
        return None, "화면 주소가 관제소 경로가 아니다"
    return path, None


def parse_mark(payload):
    """`POST /inbox/mark` 의 payload(JSON 글) → (마크 dict, None) 또는 (None, 거절 사유).

    받는 칸은 설계 §9.5 의 여덟이다: 화면 주소(path)·화면 제목(title)·CSS 선택자(selector)·
    요소 글 발췌(excerpt)·뷰포트 폭·높이(vw·vh)·요소 좌표(rect {x,y,w,h})·메모(memo).
    선택자가 비면 화면 전체 마크다(그때 발췌·좌표는 버린다)."""
    try:
        d = json.loads(payload or "")
    except ValueError:
        return None, "마크 형식이 아니다"
    if not isinstance(d, dict):
        return None, "마크 형식이 아니다"
    memo = str(d.get("memo") or "").replace("\r\n", "\n").strip()
    if not memo:
        return None, "메모가 비었다 — 무엇이 불편한지 한 줄 적어라"
    if len(memo) > MARK_MEMO_MAX:
        return None, f"메모가 {MARK_MEMO_MAX}자를 넘는다"
    path, why = _screen_path(d.get("path"))
    if why:
        return None, why
    selector = _clip(d.get("selector"), _MARK_CAP["selector"])
    r = d.get("rect") if isinstance(d.get("rect"), dict) else {}
    rect = tuple(_int(r.get(k), -100000) for k in ("x", "y", "w", "h"))
    m = {"path": path, "title": _clip(d.get("title"), _MARK_CAP["title"]),
         "selector": selector,
         "excerpt": _clip(d.get("excerpt"), MARK_EXCERPT) if selector else "",
         "vw": _int(d.get("vw"), 1), "vh": _int(d.get("vh"), 1),
         "rect": rect if selector and None not in rect else None,
         "memo": memo}
    return m, None


def parse_screens(payload, m):
    """payload 의 `screens` → (화면 목록, None) 또는 (None, 거절 사유)(이슈 #20568). 화면 dict: path·title·vw·vh — 맨 위 칸과 같은 거르개다.
    `screens` 가 없으면 `m` 의 네 칸이 화면 하나다(옛 클라이언트·화면 하나인 마크). 화면은 `MARK_MAX_PLACES` 곳까지다."""
    try:
        d = json.loads(payload or "")
    except ValueError:
        return None, "마크 형식이 아니다"
    raw = d.get("screens") if isinstance(d, dict) else None
    if raw is None:
        return [{"path": m["path"], "title": m["title"], "vw": m["vw"], "vh": m["vh"]}], None
    if not isinstance(raw, list) or not raw or not all(isinstance(s, dict) for s in raw):
        return None, "화면 형식이 아니다"
    if len(raw) > MARK_MAX_PLACES:
        return None, f"화면은 {MARK_MAX_PLACES}곳까지다"
    out = []
    for s in raw:
        path, why = _screen_path(s.get("path"))
        if why:
            return None, why
        out.append({"path": path, "title": _clip(s.get("title"), _MARK_CAP["title"]),
                    "vw": _int(s.get("vw"), 1), "vh": _int(s.get("vh"), 1)})
    return out, None


def parse_places(payload, m, screens=None):
    """payload 의 `places` → (자리 목록, None) 또는 (None, 거절 사유). `m` 은 `parse_mark` 의 결과, `screens` 는 `parse_screens` 의 결과다
    (None 이면 화면 하나로 본다).
    `places` 가 없으면 `m` 의 낱 칸으로 자리 하나를 짓는다(옛 클라이언트) — 그 자리로 지은 본문은 `mark_body(m)` 과 바이트가 같다.
    자리 dict: n·s(화면 번호, 0부터)·kind·selector·excerpt·rect(튜플|None)·note·pic(파일 칸 이름|"")·nopic(""|"fail"|"user")·
    masked(그림에서 가린 입력칸 수)·shell((vw,vh)|None)·win((vw,vh)|None, 셸이 없을 때만)·shot(""). 차례는 n 오름차순.
    `user`(사람이 그림을 뺐다)와 `masked` 는 팀원 콘솔이 싣는다(이슈 #20568 판 4)."""
    try:
        d = json.loads(payload or "")
    except ValueError:
        return None, "마크 형식이 아니다"
    raw = d.get("places") if isinstance(d, dict) else None
    if raw is None:
        return [{"n": 1, "s": 0, "kind": "el" if m["selector"] else "whole", "selector": m["selector"],
                 "excerpt": m["excerpt"], "rect": m["rect"], "note": "", "pic": "", "nopic": "", "masked": 0,
                 "shell": None, "win": None, "shot": ""}], None
    if not isinstance(raw, list) or not raw:
        return None, "자리 형식이 아니다"
    if len(raw) > MARK_MAX_PLACES:
        return None, f"자리는 {MARK_MAX_PLACES}곳까지다"
    out, seen = [], set()
    for p in raw:
        if not isinstance(p, dict):
            return None, "자리 형식이 아니다"
        n, kind, s = _int(p.get("n"), 1, 99), p.get("kind"), p.get("s", 0)
        if (n is None or n in seen or kind not in _PLACE_KINDS
                or isinstance(s, bool) or not isinstance(s, int) or not 0 <= s < len(screens or [None])):
            return None, "자리 형식이 아니다"
        seen.add(n)
        sel = "" if kind == "whole" else _clip(p.get("selector"), _MARK_CAP["selector"])
        r = p.get("rect") if isinstance(p.get("rect"), dict) else {}
        rect = tuple(_int(r.get(k), -100000) for k in ("x", "y", "w", "h"))
        sh = p.get("shell") if isinstance(p.get("shell"), dict) else None
        shell = (_int(sh.get("vw"), 1), _int(sh.get("vh"), 1)) if sh else None
        win = p.get("win") if isinstance(p.get("win"), dict) else None
        win = (_int(win.get("vw"), 1), _int(win.get("vh"), 1)) if win else None
        pic = str(p.get("pic") or "")
        out.append({"n": n, "s": s, "kind": kind if sel else "whole", "selector": sel,
                    "excerpt": _clip(p.get("excerpt"), MARK_EXCERPT) if sel else "",
                    "rect": rect if sel and None not in rect else None,
                    "note": _clip(p.get("note"), MARK_NOTE_MAX),
                    "pic": pic if _PIC_FIELD.fullmatch(pic) else "",
                    "nopic": p["nopic"] if p.get("nopic") in ("fail", "user") else "",
                    "masked": _int(p.get("masked")) or 0,
                    "shell": shell if shell and None not in shell else None,
                    "win": win if win and None not in win and not shell else None, "shot": ""})
    return sorted(out, key=lambda p: p["n"]), None


def take_pics(places, pics):
    """자리마다 붙일 그림 → {n: 바이트}. `pics` 는 {파일 칸 이름: 바이트}. 칸이 없거나 JPEG 가 아니거나 `MARK_MAX_PIC` 를 넘으면
    그 자리만 `shot="fail"` 로 고치고 마크는 담는다(설계 3.2). 브라우저가 못 찍었다고 적은 자리(`nopic`)도 `shot="fail"` 이고, 사람이
    그림을 뺀 자리는 그림이 실려 와도 버리고 `shot="user"` 다."""
    import sessionchat   # 늦은 import — 그림 판별의 정본(`raster_type`) 하나를 쓴다
    got = {}
    for p in places:
        if p["nopic"] == "user":
            p["shot"] = "user"
            continue
        data = (pics or {}).get(p["pic"]) if p["pic"] else None
        if data and len(data) <= MARK_MAX_PIC and sessionchat.raster_type(data) == "image/jpeg":
            got[p["n"]] = data
        elif p["pic"] or p["nopic"]:
            p["shot"] = "fail"
    return got


_PLACE_HEAD_RE = re.compile(r"^자리(?: ([0-9]{1,2}))?: ")
_SCREEN_HEAD_RE = re.compile(r"^화면 [0-9]{1,2}: ")     # 화면이 여럿인 마크의 화면 머리(이슈 #20568) — 화면 하나는 `화면: `
_PIC_LINE_RE = re.compile(r"^ *그림: (mark-[0-9]+-[0-9]{1,2}\.jpg)$")
_NOTE_LINE_RE = re.compile(r"^  메모: (.+)$")


def mark_pics(body):
    """마크 본문 → [(자리 번호, 자리 메모, 그림 이름)] — `그림:` 줄이 있는 자리만, 본문 차례대로. 사람이 고친 본문이라 꼴이 어긋난 줄은 건너뛴다."""
    out, n, note = [], None, ""
    for line in (body or "").split("\n"):
        if not line.strip():
            break            # 빈 줄 뒤는 마크 메모의 둘째 줄부터다
        h = _PLACE_HEAD_RE.match(line)
        if h:
            n, note = int(h.group(1) or 1), ""
            continue
        if _SCREEN_HEAD_RE.match(line):
            n, note = None, ""      # 화면 줄에서 앞 자리가 끝난다(이슈 #20568)
            continue
        if n is None:
            continue
        mn = _NOTE_LINE_RE.match(line)
        if mn:
            note = mn.group(1)
            continue
        mp = _PIC_LINE_RE.match(line)
        if mp:
            out.append((n, note, mp.group(1)))
    return out


def handle_mark(payload, *, pics=None):
    """POST /inbox/mark → (code, dict). 마크 조각 하나를 만들고 열린 묶음 밑에 묶는다(없으면
    묶음부터 만든다). 돌려주는 dict 는 `web/mark.js` 가 알약을 그리는 재료다 —
    {id: 마크, group: 묶음, n: 묶음 안 마크 수}.

    자리 여럿(이슈 #20485 판 2): payload 의 `places` 를 `parse_places` 로 읽고, `pics`({파일 칸 이름: 바이트})의
    그림은 마크 행을 만든 뒤 `mark-<마크 번호>-<n>.jpg` 첨부로 저장한다. `pics` 없이 부르면 지금과 같다(팀원 갈래 `markbatch`).

    묶기는 `handle_group` 과 같은 `tracker.set_parent` 다. 둘 다 새로 만든 조각이라 순환이
    생길 수 없어 `_ancestor_ids` 가드는 안 건다."""
    m, why = parse_mark(payload)
    if why:
        return 400, {"error": why}
    screens, why = parse_screens(payload, m)
    if why:
        return 400, {"error": why}
    places, why = parse_places(payload, m, screens)
    if why:
        return 400, {"error": why}
    data = take_pics(places, pics)
    title, rest = _split(m["memo"])
    body = mark_body(m, places=places, screens=screens) + (f"\n\n{rest}" if rest else "")
    repo_key = config.SELF_REPO[0]
    repo_tag = repos.REPO_TAG_PREFIX + repo_key if repo_key else ""
    conn = tracker.connect()
    try:
        group = open_mark_group(conn)
        if group is None:
            gid = tracker.create(conn, MARK_GROUP_TITLE.format(n=0), kind="idea",
                                 tags=",".join(t for t in (MARK_TAG, repo_tag) if t),
                                 src=("web", "화면 마킹 묶음"))
            if not gid:
                return 500, {"error": "묶음을 만들지 못했다"}
            group_tags = None
        else:
            gid = group["id"]
            # 배포 전에 열린 묶음은 `repo:` 가 없다 — 발사되는 것은 묶음이라 여기서 단다. 이미 단 키는 덮지 않는다.
            group_tags = (None if repos.tag_repo(group.get("tags")) or not repo_tag
                          else tracker.norm_tags(f"{group.get('tags') or ''},{repo_tag}"))
        iid = tracker.create(conn, title, body=body, kind="idea", tags=repo_tag,
                             src=("web", "화면 마킹"))
        if not iid:
            return 500, {"error": "마크를 담지 못했다"}
        reason = tracker.set_parent(conn, iid, gid)
        if reason:
            return 500, {"error": reason}
        for p in places:
            blob = data.get(p["n"])
            if blob is None:
                continue
            name = f"mark-{iid}-{p['n']}.jpg"
            try:
                fid = issue_file.save(conn, iid, name, blob)
            except (OSError, sqlite3.Error, issue_file.PartialSave):
                fid = None
            p["shot"] = name if fid else "fail"
        if data:   # 이름은 행을 만든 뒤에야 짓는다 — 저장된 것만 그림 줄, 실패는 그림 없음 줄로 본문을 다시 쓴다
            conn.execute("UPDATE issue SET body=? WHERE id=?",
                         (mark_body(m, places=places, screens=screens) + (f"\n\n{rest}" if rest else ""), iid))
        n = len(tracker.list_ideas(conn, parent_id=gid))
        # 제목·「방금 만졌다」를 한 문장으로 — `handle_add` 와 같은 이유로 직접 쓴다
        # (`tracker.update` 는 순수 touch 를 못 한다).
        conn.execute("UPDATE issue SET title=?, updated=? WHERE id=?",
                     (MARK_GROUP_TITLE.format(n=n), tracker._now(), gid))
        if group_tags is not None:
            conn.execute("UPDATE issue SET tags=? WHERE id=?", (group_tags, gid))
        conn.commit()
    finally:
        conn.close()
    return 200, {"id": iid, "group": gid, "n": n}


def mark_status():
    """GET /inbox/mark → 열린 묶음과 그 안 마크 수(`web/mark.js` 알약). 없으면 n=0. 관제소 담당자가 따로 있는
    콘솔(팀원)이면 `keeper` 가 참이다 — 메모 상자가 마크는 담당자에게 안 간다고 말한다(이슈 #20110 판단 52). 팀에 든 콘솔이면 찍은
    마크가 갈 곳 `to` 와 보낼 마크 묶음 `batch` 도 든다(이슈 #20442, `markbatch.mark_status`)."""
    import markbatch   # 함수 안 — 둘 다 issues 를 거쳐 이 모듈을 싣는다
    import screensend
    conn = tracker.connect()
    try:
        mate = {**({"keeper": True} if screensend.keeper(conn) else {}), **markbatch.mark_status(conn)}
        g = open_mark_group(conn)
        # 마킹 자리의 그림(`mark.shot`)과 자리 상한(이슈 #20485 판 2) — `web/mark.js` `load()` 가 읽는다
        shot = {"shot": defaults.load(conn, "mark")["mark.shot"], "cap": MARK_MAX_PLACES}
        if g is None:
            return {"group": None, "n": 0, **shot, **mate}
        return {"group": g["id"],
                "n": len(tracker.list_ideas(conn, parent_id=g["id"])), **shot, **mate}
    finally:
        conn.close()


_TEAM_PORTAL_PREAMBLE = ("[팀 포털 마킹] 아래 항목 하나가 팀 포털(EdgeSquare 빌드 서비스, `tools/build-service/`) 화면에 "
                         "찍은 마크 하나다(화면 주소·자리 선택자·글·좌표). 팀 포털은 GitHub 로그인 세션이 있어야 열리니 "
                         "라이브 포털 대신 개발 인스턴스나 픽스처로 같은 자리를 재현해 확인해라.\n\n")


def mark_preamble(row):
    """마킹 묶음에서 나온 이슈의 발사 머리말 한 줄(없으면 ""). `issues.handle_session_launch` 가
    프롬프트 맨 앞에 붙인다 — 첫 발사(인박스)든 그 뒤 재발사(이슈 화면)든 같다.

    명령은 CLI 전체 경로로 적는다 — 세션의 PATH 에 bin 이 없다. 발사문이라 경로는 자리표시 `{wd_bin}` 이고
    실행기가 실행 직전에 채운다(이슈 #1153, `prompt_pieces` 머리말)."""
    sent = tracker.sent_src(row) if row else ""
    if is_team_mark_group(row) or sent == "portal":
        # 팀 포털은 GitHub 로그인 세션이 있어야 열린다 — 세션이 라이브 포털을 찍으려 들지 않게 재현 자리를 정한다.
        return _TEAM_PORTAL_PREAMBLE
    if sent == "mark":
        # 팀원이 자기 콘솔에서 찍어 보낸 마크(이슈 #20442) — 그 주소는 팀원 콘솔의 것이라 이 콘솔에서 열면 다른 화면이거나 안 열린다.
        return ("[화면 마킹 보내기] 아래 항목이 팀원이 자기 관제소 화면에 찍어 보낸 마크다(메모·화면·자리 선택자·글·좌표·첨부 그림). "
                "팀원 콘솔의 화면이라 적힌 주소를 열지 말고, 첨부 그림과 선택자로 자기 관제소의 같은 화면을 찾아 확인해라.\n\n")
    if not is_mark_group(row):
        return ""
    wd = "{wd_bin}/watchdog"
    return ("[화면 마킹] 아래 항목 하나가 관제소 화면에 찍은 마크 하나다(화면·자리·글·좌표·자리 메모·그림). "
            "마크에 「그림:」 줄이 있으면 같은 이름의 첨부가 찍은 사람이 본 그대로다 — 아래 「첨부 파일」 절의 명령으로 내려받아 먼저 본다. "
            "좌표는 그 자리를 찍은 순간 창 안의 CSS px 이고 「화면:」의 폭×높이가 그 창이다. "
            "한 마크에 화면이 여럿이면 「화면 1:」·「화면 2:」 아래에 그 화면의 자리가 이어진다 — 자리마다 바로 위 「화면 k:」가 그 자리의 화면이다. "
            f'다시 찍어야 하면 `{wd} capture shot --url "$({wd} url)<화면>" '
            "--selector '<자리>' --width <폭> --height <높이> --out <증거 자리>/marks/<번호>.png` 를 쓴다 — "
            "자리가 (화면 전체)면 --selector 를 빼고, (끌어 고름)이면 그 뒤의 선택자가 그 넓이를 감싼 요소다.\n\n")


# ── Task 3: 기르기 — 덧붙이기·묶기·gather ──────────────────────────────


def _idea_row(conn, iid):
    """조각이면 행(dict), 아니면 None — 이슈를 인박스 경로(add·group·launch)로
    조작하는 것을 막는 문지기. `tracker.get`은 kind 를 안 가린다(단건 조회라
    issue_task 뷰가 애초에 상관없는 자리) — kind 판정만 여기서 더한다. 원문
    표를 직접 SELECT 하지 않으므로 누수 그물이 볼 대상 자체가 아니다."""
    try:
        iid = int(iid)
    except (TypeError, ValueError):
        return None
    row = tracker.get(conn, iid)
    return row if row and row.get("kind") == "idea" else None


CLOSED_IDEA = "이미 닫힌 조각이다 — 이슈에 실려 있다"


def _closed_refusal():
    """닫힌 조각(승격된 마킹 묶음의 마크, `state='done'`)을 발사·승격하려는 요청의 400 화면(이슈 #2182 리뷰).

    그 마크의 글은 이미 승격된 묶음 이슈 본문에 실려 있다. 다시 올리면 같은 마크가 이슈 둘이 된다."""
    return 400, ui.page("인박스", ui.empty(CLOSED_IDEA), active="/inbox"), ""


def handle_add(iid, form):
    """POST /inbox/<id>/add — 조각에 한 줄 더. 이미 있는 issue_log 표
    (계보 부품이 이미 읽는 그 표, `tracker.add_log`)를 그대로 쓴다 — 인박스만의
    별도 저장소를 두지 않는다."""
    text = ((form.get("text") or [""])[0] or "").strip()
    conn = tracker.connect()
    try:
        if not text or not _idea_row(conn, iid):
            return 400, ui.page("인박스", ui.empty("담지 못했다."),
                                active="/inbox"), ""
        tracker.add_log(conn, int(iid), text)
        # add_log 는 issue.updated 를 안 건드린다(로그 자체의 시각만 남긴다).
        # "방금 만졌다"는 /inbox 목록(ui.ago)이 읽는 이 칸으로 낸다.
        # tracker.update()는 _EDITABLE 필드가 하나도 안 바뀌면 아무것도 안
        # 해서(순수 touch 용으로 못 쓴다) 여기서 직접 쓴다 — UPDATE 문이라
        # 누수 그물(FROM/JOIN 목록형 스캔) 대상도 아니다.
        conn.execute("UPDATE issue SET updated=? WHERE id=?",
                     (tracker._now(), int(iid)))
        conn.commit()
    finally:
        conn.close()
    return 302, "", f"/inbox/{int(iid)}"


def _ancestor_ids(conn, iid):
    """iid 를 parent_id 로 걸어 올라간 조상 id 집합(자신 제외) — kind 무관
    (`tracker.get`, 뷰를 안 쓴다).

    **`tracker._descendant_ids`를 그대로 못 쓰는 이유(실측, 코드리뷰 수리
    라운드 1 — Critical-1).** 그 함수는 `issue_task` **뷰**를 걷는데, 그
    뷰는 `kind='idea'` 행을 통째로 뺀다. `handle_group`이 만드는 관계는
    항상 조각↔조각(둘 다 `kind='idea'`)뿐이라, 조각 A→B→A 순환을 만들면
    `tracker.set_parent`의 내장 가드(`_descendant_ids` 기반)는 그 순환을
    **못 본다** — 양쪽 다 뷰에서 안 보이는 행이라 조상 집합이 항상 빈
    집합으로 나온다:

    ```
    set_parent(b, a) -> None   # b.parent_id = a
    set_parent(a, b) -> None   # 걸려야 하는데 통과했다
    _descendant_ids(a) -> set()   # a·b 가 둘 다 kind='idea'라 뷰에서 안 보임
    ```

    (직접 재현해 확인 — `tracker.set_parent`만으로는 이 순환을 못 막는다.)
    그래서 묶기 전용으로 kind 무관 조상 걷기를 따로 둔다. `seen`은 이미
    있을 수 있는 순환 데이터에서도 무한루프 없이 멈추게 한다(`gather`의
    `seen`과 같은 방어 — Critical-2도 같은 이유로 요구됨)."""
    seen = set()
    cur = tracker.get(conn, iid)
    while cur and cur.get("parent_id") is not None:
        pid = cur["parent_id"]
        if pid in seen:
            break
        seen.add(pid)
        cur = tracker.get(conn, pid)
    return seen


def handle_group(iid, form):
    """POST /inbox/<id>/group — 다른 **조각**을 이 조각 밑으로.

    이슈는 못 넣는다: 넣으면 그 이슈가 인박스 안에 갇힌다 — 목록 최상위
    (parent_id IS NULL)에서 빠지는데, kind 는 여전히 'normal'이라도 그걸
    찾아 줄 목록이 이슈 화면 어디에도 없다(부모를 통해서만 닿는데 부모는
    조각이라 이슈 화면에 아예 안 뜬다).

    **순환은 이중으로 막는다**(코드리뷰 수리 라운드 1, Critical-1):
    ① `_ancestor_ids` — 조각↔조각 순환 전용(위 docstring, `tracker` 내장
    가드가 못 보는 자리를 메운다) ② `tracker.set_parent` — 자기 자신·
    존재하지 않는 행까지 다시 검사하고, **실제 UPDATE도 이 함수가 한다**
    (여기서 raw UPDATE를 더 이상 안 친다). 거절 사유는 `set_parent`가
    돌려주는 문자열을 사람이 읽는 그대로 화면에 낸다 — 조용히 302로
    접지 않는다."""
    try:
        child = int((form.get("child") or [""])[0])
    except (TypeError, ValueError):
        return 400, ui.page("인박스", ui.empty("대상이 아니다."),
                            active="/inbox"), ""
    conn = tracker.connect()
    try:
        iid = int(iid)
        if not _idea_row(conn, iid) or not _idea_row(conn, child) or child == iid:
            return 400, ui.page("인박스", ui.empty("조각끼리만 묶는다."),
                                active="/inbox"), ""
        if child in _ancestor_ids(conn, iid):
            return 400, ui.page(
                "인박스",
                ui.empty(f"#{child} 는 이미 이 조각의 조상이다 — 순환이 된다"),
                active="/inbox"), ""
        reason = tracker.set_parent(conn, child, iid)
        if reason:
            return 400, ui.page("인박스", ui.empty(reason),
                                active="/inbox"), ""
    finally:
        conn.close()
    return 302, "", f"/inbox/{int(iid)}"


def _subtree_ids(conn, iid):
    """`iid` 와 그 밑에 묶인 조각 전부(몇 단이든). 순환이 이미 있어도 끝난다 —
    `_gather_walk` 와 같은 이유로 `seen` 으로 끊는다. 조각만 걷는다(`list_ideas`
    가 kind 를 가린다) — 발사돼 이슈가 된 행은 인박스 삭제가 닿지 않는다."""
    out, stack, seen = [], [int(iid)], set()
    while stack:
        x = stack.pop()
        if x in seen:
            continue
        seen.add(x)
        out.append(x)
        stack += [c["id"] for c in
                  tracker.list_ideas(conn, parent_id=x, limit=100000)]
    return out


def handle_delete(iid, form):
    """POST /inbox/<id>/delete — 조각을 버린다(이슈 #1444).

    묶인 조각도 **함께** 지운다 — `tracker.delete` 는 자식의 부모만 풀어
    살려 두지만(이슈의 후속은 잔여 작업의 정본이라서), 조각 묶음의 자식은
    그 묶음을 이루는 재료일 뿐이라 남기면 인박스 최상위로 흩어진다(사용자
    결정 2026-11-03). 지우는 개수는 상세 화면 확인창이 미리 알린다.

    부모가 화면 마킹 묶음 조각이면(관제소든 팀 포털이든) 제목의 「N건」을 다시
    센다 — `handle_mark` 와 같은 문장(`group_title`). 부모가 이미 이슈로 승격됐으면 그 제목은
    건드리지 않는다(이슈 제목은 사람 것이다).

    이미 없는 조각이면 인박스로 302 — 다른 탭에서 지웠다는 뜻이고, 다시 그린
    목록에서 사라져 있는 것이 곧 답이다(`issues.handle_report_delete` 와 같다).
    이슈를 이 경로로 지우는 것은 400 — 이슈 삭제는 이슈 화면이 맡는다."""
    del form  # 받을 칸이 없다 — 되돌아갈 곳은 부모 조각 또는 인박스뿐
    conn = tracker.connect()
    try:
        try:
            iid = int(iid)
        except (TypeError, ValueError):
            return 400, ui.page("인박스", ui.empty("대상이 아니다."),
                                active="/inbox"), ""
        row = tracker.get(conn, iid)
        if not row:
            return 302, "", "/inbox"
        if row.get("kind") != "idea":
            return 400, ui.page("인박스", ui.empty(
                "조각만 지운다 — 이슈는 이슈 화면에서 지운다."),
                active="/inbox"), ""
        parent = _idea_row(conn, row.get("parent_id"))
        ids = _subtree_ids(conn, iid)
        # 팀 번호대 행이 끼어 있으면 하나도 지우지 않는다(이슈 #2294 판 C 3.3) — 조각은 개인 번호라 보통은 없지만,
        # 반쯤 지운 묶음을 남기지 않게 지우기 전에 모두 잰다.
        if any(tracker.team_locked(conn, "issue", x) for x in ids):
            raise tracker.TeamRecordLocked()
        # 깊은 쪽부터 — 순서는 결과에 상관없지만(어차피 전부 지운다) 중간에
        # 실패해도 남는 것이 부모를 잃은 고아가 아니라 덜 지워진 묶음이 된다.
        gone = [x for x in reversed(ids) if tracker.delete(conn, x)]
        if parent:
            pid = parent["id"]
            if is_any_mark_group(parent):
                n = len(tracker.list_ideas(conn, parent_id=pid, limit=100000))
                conn.execute("UPDATE issue SET title=?, updated=? WHERE id=?",
                             (group_title(parent, n), tracker._now(), pid))
            else:
                conn.execute("UPDATE issue SET updated=? WHERE id=?",
                             (tracker._now(), pid))
            conn.commit()
    except tracker.TeamRecordLocked as e:
        return 400, ui.page("인박스", ui.empty(f"지우지 않았다: {e}"),
                            active="/inbox"), ""
    except sqlite3.Error as e:
        return 500, ui.page("인박스", ui.empty(f"지우지 못했다: {e}"),
                            active="/inbox"), ""
    finally:
        conn.close()
    # 행이 실제로 지워진 것만 파일을 지운다 — issues.handle_delete 와 같은 규칙.
    for x in gone:
        issue_report.delete_all_files(x)
        issue_file.delete_all_files(x)
    return 302, "", f"/inbox/{parent['id']}" if parent else "/inbox"


def _thoughts(conn, iid):
    """덧붙임(오래된 것부터) — 띄우면서 저장소를 바꾼 기록은 사람이 쓴 생각이 아니라 뺀다."""
    return [r["text"] for r in reversed(tracker.logs(conn, iid))
            if not (r["text"].startswith(repos.PICK_HEAD) and r["text"].endswith(f" — {WHERE_INBOX}"))]


def _gather_walk(conn, iid, level, seen):
    """`iid` 의 자식들을 `level` 단 들여쓰기로 재귀 서술한다(자기 자신은 안
    담음 — `gather`가 이미 담았다).

    **코드리뷰 수리 라운드 1, Critical-2**: 원래 구현은 직계 자식 한 단만
    보고 멈췄다 — group()으로 B를 A 밑에, C를 B 밑에 두면(2단 중첩, 화면
    묶기 셀렉트로 그대로 만들 수 있다) C의 글이 발사 프롬프트에서 통째로
    빠졌다(재현: `gather(할아버지)`에 "손자"가 없음). 여기서는 깊이 제한
    없이 재귀한다.

    `seen`은 Critical-1(핸들그룹 순환 가드)이 **새** 순환은 막아도, 이미
    있던 데이터나 다른 진입경로(`tracker.set_parent`를 handle_group 밖에서
    직접 호출하는 등)로 생긴 순환까지 막지는 못하므로 필요하다 — 가드 없는
    재귀는 그런 순환에서 요청이 끝나지 않고 걸린다(스택 소진으로 죽거나,
    응답 없이 매달리거나 — 어느 쪽도 "실패"가 아니라 "응답 없음"이라 더
    나쁘다)."""
    parts = []
    prefix = "  " * level
    for ch in tracker.list_ideas(conn, parent_id=iid):
        if ch["id"] in seen:
            continue
        seen.add(ch["id"])
        # 본문의 둘째 줄부터도 같은 들여쓰기를 준다 — 마크 본문(화면·자리·글 여러 줄,
        # 이슈 #1120)이 첫 줄만 들여쓰이면 다음 항목 머리와 섞여 읽힌다.
        body = "".join(f"\n{prefix}  {ln}" for ln in ch["body"].split("\n")) \
            if ch["body"] else ""
        parts.append(f"{prefix}- {ch['title']}{body}")
        parts += [f"{prefix}  {t}" for t in _thoughts(conn, ch["id"])]
        parts += _gather_walk(conn, ch["id"], level + 1, seen)
    return parts


def gather(conn, iid):
    """조각 하나를 발사 프롬프트 원문으로 편다 — 본문 → 덧붙임 → 묶인 조각들
    (몇 단이든, `_gather_walk` 참고).

    이 함수가 인박스의 존재 이유다: 쌓아 둔 조각이 곧 발사 프롬프트라서,
    발사할 때 브라우저 입력상자에 다시 길게 쓸 필요가 없다(Task 4가 이
    반환값을 그대로 세션 프롬프트로 쓴다). `tracker.logs`는 최신순(DESC)
    이라 뒤집어(오래된 것부터) 담는다 — 생각이 자란 순서 그대로 읽혀야
    한다."""
    row = _idea_row(conn, iid)
    if not row:
        return ""
    iid = row["id"]
    parts = [row["title"]]
    if row["body"]:
        parts.append(row["body"])
    parts += _thoughts(conn, iid)
    parts += _gather_walk(conn, iid, 0, {iid})
    return "\n\n".join(p for p in parts if p)


# ── Task 4: 발사 — 조각이 프롬프트, 발사가 승격 ────────────────────────


def _select(name, options, current):
    """<select> 하나 — `issues._select`와 같은 모양의 의도적 중복(4줄짜리
    중복이 inbox 가 issues 를 끌어오는 결합보다 싸다 — issues.py 의
    `_people_names` 옆 주석과 같은 논거). 값 목록의 SOT 는 `defaults`."""
    opts = "".join(
        f'<option value="{ui.esc(v)}"{" selected" if v == current else ""}>'
        f'{ui.esc(label)}</option>' for v, label in options)
    return f'<select name="{ui.esc(name)}">{opts}</select>'


def _detach_idea_parent(conn, iid):
    """승격된 행이 **조각 부모를 물고 있으면** 그 고리를 끊는다(코드리뷰 라운드
    2, Critical-2).

    T34-A 는 승격행의 *자식*만 떼어 냈고 승격행 **자신의** `parent_id` 는
    그대로 뒀다. 그래서 다른 조각 밑에 묶인 조각을 발사하면(`/inbox` →
    부모 → 자식 링크 → `/inbox/<child>` 의 발사 폼 — 헤드라인 기능의
    정상 동선이다) `kind='normal'` 이 된 행이 여전히 조각을 가리킨다.
    `chain_root_id` 는 `WHERE id=?` 단건 걷기라 뷰가 원리적으로 못 가리고
    (그물의 구조적 사각), 그 걷기가 **조각을 사슬 시작점으로** 세우면
    `collapse_chains` 가 조각을 `/issues` **표시행**으로 그린다. 실측 재현:
    당시 상태별 목록 출력에 조각 제목이 그대로 났다.

    파급이 목록 한 줄에서 안 끝난다 — 부모 제목(`_parent_title`)·
    `chain_of` 가 조각을 싣고, **`upstream_guidance` 는 조각의 로그 본문을
    후속 세션 프롬프트에 넣는다**. 조각 rank 는 `create()` 가 주는 가장 낮은
    음수라 그 행이 목록 **맨 위**에 선다.

    **조각 부모일 때만 끊는다** — 조각이 진짜 이슈 밑에 달려 있는 배치는
    정당하고(테스트가 실제로 그렇게 만든다), 그걸 함께 끊으면 승격이 멀쩡한
    계보를 지운다.

    **부모 kind 판정을 SQL 하위질의가 아니라 파이썬에서 하는 이유**: 조각
    id 집합을 뽑는 하위질의는 뷰가 아니라 원문 표를 직접 읽어야 해서(뷰는
    조각을 통째로 가린다) 누수 그물에 걸리는데, 그물을 통과시키려고 문장
    줄바꿈을 맞추는 것은 그물 docstring 이 금지한 "텍스트 패턴 면제" 와
    같은 짓이다. `tracker.get` 두 번은 그물이 볼 대상 자체가 아니고, 실제
    UPDATE 는 **읽은 그 부모일 때만** 적용되는 CAS(`WHERE id=? AND
    parent_id=?`)라 읽기와 쓰기 사이가 벌어져도 엉뚱한 부모를 끊지 않는다.

    (그물은 줄 단위 정규식이라 **주석·docstring 안의 SQL 인용도 잡는다** —
    파싱을 안 하는 것이 그 그물의 의도적 설계다. 그래서 이 설명은 SQL 문을
    그대로 옮겨 적지 않는다. 그물을 무르게 하는 대신 글을 고치는 쪽이 맞다.)"""
    row = tracker.get(conn, iid)
    pid = (row or {}).get("parent_id")
    if pid is None:
        return False
    parent = tracker.get(conn, pid)
    if not parent or parent.get("kind") != "idea":
        return False
    n = conn.execute(
        "UPDATE issue SET parent_id=NULL, updated=? WHERE id=? AND parent_id=?",
        (tracker._now(), iid, pid)).rowcount
    if n:
        # 묶여 있던 사실이 조용히 사라지면 안 된다 — 자식 detach 와 같은
        # 관용구로 이슈 로그(기존 화면이 이미 그리는 자리)에 한 줄 남긴다.
        tracker.add_log(
            conn, iid,
            f"[인박스 정리] 조각 #{pid} 밑에 묶여 있었다 — 승격하며 묶음을 "
            "풀었다(그 조각은 인박스에 그대로 있다)")
    return bool(n)


_MARK_PIC_NAME = re.compile(r"mark-[0-9]+-[0-9]{1,2}\.jpg")


def carry_mark_files(conn, gid):
    """관제소 마킹 묶음 `gid` 의 자식 마크 그림(`mark-<번호>-<n>.jpg`)을 묶음 행에 같은 이름으로 복사한다 → (옮긴 수, 못 옮긴 수).
    묶음에 같은 이름이 있으면 건너뛴다 — 몇 번 불러도 같다. 자식의 첨부는 남는다(시안 판단 45). 관제소 마킹 묶음이 아니면 (0, 0)
    — 팀 포털 묶음은 밖이다. `issue_file.save` 가 커밋하므로 승격 트랜잭션 안에서 부르지 않는다(이슈 #20485 판 2, 설계 6절)."""
    if not is_mark_group(tracker.get(conn, gid)):
        return 0, 0
    have = {f["name"] for f in tracker.files_for(conn, gid)}
    moved = lost = 0
    for ch in reversed(tracker.list_ideas(conn, parent_id=gid, limit=100000)):     # 오래된 마크부터
        for f in reversed(tracker.files_for(conn, ch["id"])):                       # files_for 는 새 것부터다
            if not _MARK_PIC_NAME.fullmatch(f["name"] or "") or f["name"] in have:
                continue
            try:
                with open(issue_file.path_for(ch["id"], f["id"]), "rb") as fh:
                    ok = issue_file.save(conn, gid, f["name"], fh.read()) is not None
            except (OSError, sqlite3.Error, issue_file.PartialSave):
                ok = False
            if ok:
                have.add(f["name"])
            moved, lost = moved + ok, lost + (not ok)
    return moved, lost


def _mark_files_block(conn, iid, row):
    """인박스 발사 프롬프트에 붙일 마크 그림 첨부 절(이슈 #20485 판 2) — 관제소 마킹 묶음이면 자식 그림을 먼저 묶음으로 옮긴다.
    묶음이 아니어도 마크 하나를 띄우면 그 마크의 그림을 싣는다. 실을 그림이 없으면 ""(종전 프롬프트와 바이트 같다)."""
    import issue_file_view
    if is_mark_group(row):
        carry_mark_files(conn, iid)
    rows = tracker.files_for(conn, iid)
    if not is_mark_group(row) and not any(_MARK_PIC_NAME.fullmatch(r["name"] or "") for r in rows):
        return ""
    return prompt_pieces.fill_machine(issue_file_view.prompt_block(iid, rows))      # 이 글은 폼의 글로 들어가 통째로 감싸진다


def settle_promotion(conn, iid, marks, tail):
    """조각을 이슈로 올리고 인박스를 정리한다 — 발사(`handle_launch`)의 성공 뒤와 「이슈로만 올리기」
    (`handle_promote`, 이슈 #2182)가 같이 부른다. 둘이 갈라지지 않게 이 한 곳이다. 승격이 안 됐으면
    (조각이 아니다) False 이고 아무것도 안 바꾼다.

    `marks` 는 마킹 묶음(관제소 `MARK_TAG`·팀 포털 `TEAM_MARK_TAG`)인지다. 묶음이면 자식 마크를 닫고 그 목록을
    이슈 본문으로 옮기고, 아니면 자식 조각을 인박스 최상위로 돌려보낸다. `tail` 은 `[인박스 정리]` 로그 줄
    끝말이다(발사는 「프롬프트에 실렸다」, 올리기만 하면 「세션은 띄우지 않았다」).

    승격한 조각이 마킹 묶음 밑의 마크 하나면(마크 하나를 이슈 하나로 올리는 길) 묶음에서 풀리므로 그 묶음
    제목의 「N건」을 다시 센다 — 안 세면 묶음 제목이 이미 빠진 마크까지 센다.

    **Ruling T34-A(2026-09-05, 컨트롤러 판정)**: 승격되는 건 이 조각 하나뿐이다 — 묶인 자식을 부모 밑에
    그대로 두면, 부모가 이슈로 바뀐 뒤 자식은 `/inbox` 최상위 목록(parent_id IS NULL)에서도 빠지고 이슈
    화면에서도 kind='idea'라 안 보이는 고아가 된다. 그래서 승격이 성공한 바로 그 자리에서 남은 자식(여전히
    kind='idea')을 최상위로 되돌린다.

    detach·닫기는 **단일 UPDATE 문**(루프 아님)이다 — 원자적이라 절반만 적용될 수 없다(코드리뷰 수리 라운드 1,
    Important-1). 쓰기 오류(`sqlite3.Error`)는 올린다 — 부른 쪽이 화면 말을 정한다."""
    iid = int(iid)
    old_parent = _idea_row(conn, (tracker.get(conn, iid) or {}).get("parent_id"))
    if not tracker.promote(conn, iid):
        return False
    _detach_idea_parent(conn, iid)
    now = tracker._now()
    if old_parent and is_any_mark_group(old_parent):
        n = len(tracker.list_ideas(conn, parent_id=old_parent["id"], limit=100000))
        conn.execute("UPDATE issue SET title=?, updated=? WHERE id=?",
                     (group_title(old_parent, n), now, old_parent["id"]))
    if marks:
        # 화면 마킹 묶음(이슈 #1120) — 자식 마크는 최상위로 되돌리지
        # 않고 닫는다. 글은 이미 발사 프롬프트에 실렸고, 되돌리면 발사한
        # 마크가 인박스 최상위에 다시 쌓여 다음 「열린 묶음」 찾기를
        # 흐린다(설계 §9.5). 부모 밑에 그대로 두므로 어느 목록에도 안
        # 선다 — `/inbox` 는 최상위만, 이슈 화면은 조각을 안 본다.
        # 닫기 전에 마크 목록을 이슈 본문으로 옮긴다 — 그러지 않으면 첫
        # 발사 프롬프트가 마크 글이 남은 유일한 자리라, 이슈 화면에서
        # 다시 발사하면(`session_prompt` 는 본문을 싣는다) 머리말만 서고
        # 가리킬 마크가 없다(#1120 리뷰 I1). 닫기와 같은 트랜잭션이다.
        # 「이슈로만 올리기」(#2182)는 이 본문이 마크 글이 남는 유일한 자리다.
        listing = "\n\n".join(_gather_walk(conn, iid, 0, {iid}))
        if listing:
            body = (tracker.get(conn, iid) or {}).get("body") or ""
            conn.execute("UPDATE issue SET body=? WHERE id=?",
                         ((body + "\n\n" if body else "") + listing, iid))
        n = conn.execute(
            "UPDATE issue SET state='done', done_at=?, "
            "end_kind='인계', updated=? "
            "WHERE parent_id=? AND kind='idea' AND state<>'done'",
            (now, now, iid)).rowcount
        note = f"마크 {n}개를 이슈 본문으로 옮기고 닫았다"
    else:
        n = conn.execute(
            "UPDATE issue SET parent_id=NULL, updated=? "
            "WHERE parent_id=? AND kind='idea'",
            (now, iid)).rowcount
        note = f"묶여 있던 조각 {n}개를 인박스로 돌려보냈다"
    if n:
        # "사라졌다"가 아니라 어디로 갔는지를 사람이 알아야 한다 —
        # 새 UI 없이 이슈 로그(기존 화면이 이미 그리는 자리)에 한
        # 줄 남긴다.
        tracker.add_log(conn, iid, f"[인박스 정리] {note} — {tail}")
    conn.commit()
    if marks and is_mark_group(tracker.get(conn, iid)):
        _moved, lost = carry_mark_files(conn, iid)    # 커밋 뒤 — 파일 쓰기가 승격을 중간에 커밋하지 않게. 인박스 발사는 이미 옮겨 0 이다
        if lost:
            tracker.add_log(conn, iid, f"[인박스 정리] 그림 {lost}장을 옮기지 못했다 — 마크 첨부에 남아 있다")
            conn.commit()
    return True


def handle_promote(iid, form):
    """POST /inbox/<id>/promote — 「이슈로만 올리기」(이슈 #2182). 세션을 띄우지 않고 조각을 이슈로 올린다.

    효과는 발사가 성공한 뒤의 정리(`settle_promotion`)와 똑같다 — 세션만 없다. 마킹 묶음이면 마크 목록이 이슈
    본문으로 옮겨지고 마크는 닫히며, 그 밖의 조각이면 묶인 조각이 인박스로 돌아간다. 마크 하나를 올리면 그
    마크 하나가 이슈 하나다(묶음에서 풀리고 묶음 제목은 다시 센다). 성공하면 그 이슈 화면으로 302."""
    del form  # 받을 칸이 없다
    conn = tracker.connect()
    try:
        row = _idea_row(conn, iid)
        if not row:
            return 400, ui.page("인박스", ui.empty("조각이 아니다."),
                                active="/inbox"), ""
        if row.get("state") == "done":
            return _closed_refusal()
        try:
            ok = settle_promotion(conn, row["id"], is_any_mark_group(row),
                                  "세션은 띄우지 않았다")
        except sqlite3.Error as e:
            return 500, ui.page("인박스", ui.empty(
                f"이슈로 올리지 못했다: {e}"), active="/inbox"), ""
    finally:
        conn.close()
    if not ok:
        return 400, ui.page("인박스", ui.empty("조각이 아니다."),
                            active="/inbox"), ""
    _link_team_marks(row["id"])
    return 302, "", f"/issues/{row['id']}"


def _link_team_marks(iid):
    """승격 뒤 팀 포털 마크에 이슈 번호를 되적는다(이슈 #2184, `teammarks.link_after_promotion`). 팀 마크가
    실리지 않은 이슈면 아무것도 안 부른다. 어떤 실패도 승격을 되돌리거나 화면 말을 바꾸지 않는다 — 사유는
    그 이슈 로그에 남는다."""
    import teammarks                 # 순환 import 회피 — teammarks 가 inbox 를 import 한다
    try:
        teammarks.link_after_promotion(int(iid))
    except Exception:  # noqa: BLE001 — 승격은 이미 끝났다
        pass


def _team_bound(conn, row):
    """이 조각이 이슈가 되면 팀 이슈인가(이슈 #2294 판 C 3.6) — 합류한 콘솔에서 `teamsync.judge` 를 이슈 꼴(`kind`
    가 `idea` 가 아니게)로 부른다. 합류하지 않았으면 `teamsync` 를 싣지 않고 거짓."""
    ts = tracker._teamsync(conn)
    if ts is None:
        return False
    pids = [r[0] for r in conn.execute("SELECT project_id FROM issue_project WHERE issue_id=?", (row["id"],))]
    return ts.judge(conn, row.get("tags") or "", pids, row.get("parent_id"), kind="normal")


def _launch_team_idea(iid, f, marks):
    """팀 조건 조각의 발사(이슈 #2294 판 C 3.6) — **띄우기 전에** 이슈로 올리고(`settle_promotion`, 그 안의
    `tracker.promote` 가 `team_pending` 줄을 넣는다) 곧바로 팀으로 올려(`teampromote.promote_now`) 새 팀 번호로 띄운다.
    세션이 옛 개인 번호에 묶이면 사람 확인 없는 자동 올리기는 그 세션이 끝날 때까지 기다려야 하고(산 세션 가드), 그동안
    세션의 기록이 팀 밖에 쌓인다. 서버에 못 닿으면 옛 번호로 띄우고 줄은 남아 동기화 스레드가 세션이 끝난 뒤 올린다(사람이
    이슈 화면에서 확인하면 산 세션이 있어도 그 자리에서 올라간다, 이슈 #20080).

    그래서 개인 조각의 「발사가 확인된 뒤에만 승격」(`handle_launch` 머리말)과 순서가 다르다 — 발사가 실패하면 조각이
    아니라 (팀) 이슈로 남는다. 팀 이슈는 서버에 이미 있어 되돌릴 수 없으므로, 이슈 화면에서 다시 띄우면 된다. 프리플라이트
    재제출도 이미 이슈라 기본 문(`/issues/<번호>/session`)으로 간다."""
    import issues                    # 순환 import 회피 — 함수 지역에서
    import teampromote
    conn = tracker.connect()
    try:
        try:
            if not settle_promotion(conn, iid, marks, "내용은 발사 프롬프트에 실린다"):
                return 400, ui.page("인박스", ui.empty("조각이 아니다."), active="/inbox"), ""
            run_id = teampromote.promote_now(conn, iid) or iid
            if marks and is_mark_group(tracker.get(conn, run_id)):
                # 그림은 `settle_promotion` 안의 옮기기가 이미 묶음에 붙였고 `promote_now` 가 첨부를 함께 올렸다(이슈 #20485 판 2)
                import issue_file_view
                f["prompt"] = [f["prompt"][0] + prompt_pieces.fill_machine(issue_file_view.prompt_block(run_id, tracker.files_for(conn, run_id)))]
        except sqlite3.Error as e:
            return 500, ui.page("인박스", ui.empty(f"이슈로 올리지 못했다: {e}"), active="/inbox"), ""
    finally:
        conn.close()
    _link_team_marks(run_id)
    return issues.handle_session_launch(run_id, f)


def _settle_repo(conn, iid, key):
    """띄울 저장소를 정한다 — 고른 키(`key`)가 있으면 조각의 `repo:` 를 갈아 끼우고, 거기서 세션을 못 띄우면 `repos.PickRefused`.

    값은 조각에 적는다. 발사 전 확인 화면의 재제출은 정해진 칸만 되싣고(`issues._LAUNCH_FORM_KEYS`), 발사가 실패해도 다시 누르면
    같은 저장소라야 한다."""
    if key:
        repos.pick(conn, iid, key, where=WHERE_INBOX)
    repos.check_launch(conn, iid)


@tracker.manual_entry
def handle_launch(iid, form):
    """POST /inbox/<id>/launch — 조각을 그대로 발사한다.

    폼의 `repo` 는 사람이 고른 저장소 키다(안 골랐으면 칸이 없다 — 조각의 값 그대로). 팀 이슈로 올릴지는 저장소가 정하므로
    `_team_bound` **앞에서** 쓰고, 모르는 키(400)와 세션을 못 띄우는 저장소(409)는 조각을 올리기 전에 거절한다(이슈 #20028).

    **승격은 발사가 성공했다고 확인된 뒤에만 한다.** 조각인 채로
    `issues.handle_session_launch`를 먼저 부르고, 돌아온 `loc`(위치
    문자열)이 채워졌을 때만 `tracker.promote`를 부른다 — 승격부터 하고
    실패 시 되돌리는 순서는 쓰지 않는다. 되돌리기 자체가(쓰기 오류 등으로)
    실패하면 승격만 되고 세션이 없는 이슈가 남는데, 그건 사람이 "처리해야
    할 일"로 잘못 읽는 상태다(사용자 결정 2026-09-05). 승격을 뒤로 미루면
    그 실패 모드 자체가 존재하지 않는다.

    **성공 판정은 `code`가 아니라 `loc`이다.** 성공은 즉시 발사·예약 발사
    둘 다 code 가 200 이고 loc 이 채워진다(브라우저가 보는 302 는 console.py
    라우팅 레이어가 loc 진위로 접어 주는 결과다). 실패는 loc 이 비고, code 는
    거절 409·발사 실패 502·내부 실패 500 이다(이슈 #1248 전에는 모두 200 이었다).
    그런데 프리플라이트 확인 화면은 200 에 loc 이 비어 있어서, code 로 가르면
    그 갈래가 성공도 실패도 아니게 된다 — 그래서 loc 으로 가른다.
    `test_launch_failure_does_not_leave_half_promoted` 가 loc 이 빈 실패 모양을
    흉내 낸다.

    **Ruling T34-A(2026-09-05, 컨트롤러 판정)**: 승격되는 건 발사한 조각
    하나뿐이다 — 묶인 자식을 부모 밑에 그대로 두면, 부모가 이슈로 바뀐 뒤
    자식은 `/inbox` 최상위 목록(parent_id IS NULL)에서도 빠지고 이슈
    화면에서도 kind='idea'라 안 보이는 고아가 된다(사람이 다시는 못 보고
    못 치운다). 그래서 **승격이 성공한 바로 그 자리에서** 남은 자식(여전히
    kind='idea')을 최상위로 되돌린다 — 실패 경로는 승격 자체를 안 하므로
    detach 도 안 한다(성공 경로 전용 부수효과).

    **코드리뷰 수리 라운드 1, Important-1**: 이 블록 전체가 `loc`이 채워진
    **뒤**(=세션이 이미 살아 도는 뒤)에 돈다. 승격·detach·로그 중 하나라도
    쓰기 오류(예: tracker.py 가 문서화한 3-writer `database is locked`)로
    죽으면, try/except 가 없던 예전 코드는 그 예외가 그대로 올라가 console.py
    catch-all 이 500 으로 접었다 — 사람은 "발사 실패"로 읽지만 세션은 실제로
    떠서 돌고 있다. `issues.handle_session_launch`가 `add_session` 실패를
    감싸는 것과 같은 관례를 그대로 따른다: 정직하게 "세션은 떴다"고 말한다.

    detach는 **단일 UPDATE 문**(루프 아님)이다 — 원자적이라 절반만 적용될
    수 없다. 루프였다면 자식이 여럿일 때 중간에 실패해도 이미 처리한 것과
    아닌 것이 섞여, 지금은 실이슈가 된 부모 밑에 조각이 일부 남는(T34-A가
    막으려던 고아 상태의 재발) 경로가 생겼을 것이다."""
    import issues                    # 순환 import 회피 — 함수 지역에서
    conn = tracker.connect()
    try:
        row = _idea_row(conn, iid)
        if not row:
            return 400, ui.page("인박스", ui.empty("조각이 아니다."),
                                active="/inbox"), ""
        if row.get("state") == "done":
            # 닫힌 마크(승격된 묶음의 자식)를 다시 띄우면 세션이 뜨고 그 마크가 둘째 이슈가 된다(#2182 리뷰).
            return _closed_refusal()
        try:
            with driver.choosing(int(row["id"]), lambda: issues.form_model(conn, row["id"], form) or "-"):
                _settle_repo(conn, row["id"], (form.get("repo") or [""])[0].strip())
        except repos.PickRefused as e:
            return e.code, ui.page("인박스", ui.alert(
                "띄우지 않았다", repo_pick.refusal_text(e, "아무것도 만들지 않았다"), "저장소를 바꾸거나 고친 뒤 다시 띄운다")
                + f'<p class="meta"><a href="{ui.addr("/inbox/%s" % row["id"])}">이 조각으로 돌아가기</a></p>', active="/inbox"), ""
        row = _idea_row(conn, iid)
        prompt = gather(conn, iid)
        marks = is_any_mark_group(row)
        team = _team_bound(conn, row)
    finally:
        conn.close()

    f = dict(form)
    f["prompt"] = [prompt]
    if team:
        return _launch_team_idea(int(iid), f, marks)
    # 마크 그림(이슈 #20485 판 2) — 첫 발사 프롬프트는 `gather()` 글뿐이고 승격은 발사 뒤라, 발사 **전**에 그림을 묶음으로 옮기고
    # 첨부 절을 붙인다(설계 6절). 묶음 행 번호는 승격 뒤에도 같은 이슈 번호다.
    conn = tracker.connect()
    try:
        f["prompt"] = [prompt + _mark_files_block(conn, int(iid), row)]
    except sqlite3.Error:
        pass      # 그림을 못 실어도 발사는 된다(`issues._files_block` 과 같은 격리) — 이슈 화면에서 다시 띄우면 첨부 절이 실린다
    finally:
        conn.close()
    # 프리플라이트 인터스티셜의 재제출 주소를 **인박스 문으로** 되돌린다
    # (코드리뷰 라운드 2, Critical-3). 안 넘기면 「그대로 발사」가
    # `/issues/<id>/session` 으로 곧장 들어가 이 함수를 안 타고, 승격이 이
    # 함수 안에만 있으므로 `kind='idea'` 인 행에 세션이 붙는다 — 그 상태는
    # `/verdict`·`/issues` 가 배제하고 `/inbox` 는 세션을 안 그려서 살아
    # 있는 세션 산출물에 닿을 화면이 하나도 없다. 방아쇠는 예외가 아니라
    # **두 줄 이상 던진 조각 전부**(missing_ms = 본문 있는 조각)다.
    # `f` 는 form 의 복사본이라 재제출로 들어온 `pf_force=1` 이 그대로
    # 실려 두 번째 진입에서 인터스티셜을 지나간다.
    code, html, loc = issues.handle_session_launch(
        int(iid), f,
        preflight_origin=(f"/inbox/{int(iid)}/launch", f"/inbox/{int(iid)}",
                          "이 조각으로 돌아가기", "/inbox", "조각"))
    if loc:
        conn = tracker.connect()
        try:
            try:
                if settle_promotion(conn, int(iid), marks,
                                    "내용은 이미 발사 프롬프트에 실렸다"):
                    _link_team_marks(int(iid))
            except sqlite3.Error as e:
                # 세션은 이미 떴다(loc truthy) — "발사 실패"로 접으면 거짓말
                # 이다(add_session 실패 처리, issues.py 와 같은 관례).
                return 200, ui.page("인박스", ui.alert(
                    "세션은 떴는데 인박스 정리를 기록하지 못했다",
                    str(e) or e.__class__.__name__,
                    "이슈 상세(" + loc + ")에서 세션이 도는지 직접 확인해라 "
                    "— 묶인 조각이 인박스에 그대로 남아 있을 수 있다"),
                    active="/inbox"), ""
        finally:
            conn.close()
    return code, html, loc


def _mark_split(body):
    """마크 본문 → (머리 줄들, [(화면 줄|None, [(자리 번호, 줄들)])], 꼬리 줄들) — 머리는 첫 `자리`·`화면 k` 줄 앞(`화면:`), 꼬리는 첫 빈 줄 뒤(마크 메모 둘째 줄부터).
    화면 하나인 마크는 화면 줄이 None 인 묶음 하나다. 화면이 여럿이면(이슈 #20568) `화면 k:` 줄마다 묶음이 선다."""
    lines = (body or "").split("\n")
    cut = next((i for i, ln in enumerate(lines) if not ln.strip()), len(lines))
    head, groups, tail = [], [], lines[cut:]
    for line in lines[:cut]:
        h = _PLACE_HEAD_RE.match(line)
        if _SCREEN_HEAD_RE.match(line):
            groups.append((line, []))
        elif h:
            if not groups:
                groups.append((None, []))
            groups[-1][1].append((int(h.group(1) or 1), [line]))
        elif groups and groups[-1][1]:
            groups[-1][1][-1][1].append(line)
        else:
            head.append(line)
    return head, groups, tail


def _mark_pics_html(cid, body, files):
    """마크 본문의 자리마다 한 칸 — 192×120 그림과 「자리 n · 자리 메모」, 그 옆(폰은 아래)에 그 자리의 글줄(시안 판단 26, 이슈 #20485 판 2).
    누르면 새 탭에 그림이 크게 뜬다 — 첨부를 내려 주는 `/file/<번호>` 로 걸면 폰 셸이 안 올 화면을 기다린다(이슈 #20606).
    첨부가 없는 이름은 그림만 건너뛴다(사람이 본문을 고쳤거나 첨부를 지웠다). `그림:` 줄이 하나도 없으면 ""
    (호출자가 본문을 종전대로 줄째 보인다). 화면이 여럿인 마크는 화면마다 머리 한 줄 아래 그 화면의 자리 칸이 선다(이슈 #20568)."""
    if not mark_pics(body):
        return ""
    head, groups, tail = _mark_split(body)
    if not any(spots for _, spots in groups):
        return ""
    names = {n: (note, name) for n, note, name in mark_pics(body)}
    out = []
    if head:
        out.append(f'<div class="row-detail markrow">{_mark_lines(chr(10).join(head))}</div>')
    for screen, spots in groups:
        if screen:
            out.append(f'<div class="row-detail markrow">{_mark_lines(screen)}</div>')
        cells = []
        for n, lines in spots:
            fig = ""
            note, name = names.get(n, ("", ""))
            fid = files.get(name)
            if fid:
                cap = f"자리 {n}" + (f" · {ui.esc(note)}" if note else "")
                fig = (f'<figure class="markpic"><a href="{ui.addr(f"/issues/{cid}/file/{fid}/img")}" target="_blank" rel="noopener">'
                       f'<img src="{ui.addr(f"/issues/{cid}/file/{fid}/img")}" alt="자리 {n} 그림" loading="lazy" width="192" height="120"></a>'
                       f'<figcaption>{cap}</figcaption></figure>')
                lines = [ln for ln in lines if not _PIC_LINE_RE.match(ln)]
            cells.append(f'<div class="markspot">{fig}<div class="row-detail markrow">{_mark_lines(chr(10).join(lines))}</div></div>')
        if cells:
            out.append(f'<div class="markspots">{"".join(cells)}</div>')
    if tail:
        out.append(f'<div class="row-detail markrow">{_mark_lines(chr(10).join(tail).strip(chr(10)))}</div>')
    return "".join(out)


def _mark_lines(text):
    """마크 본문을 줄마다 이스케이프해 `<br>` 로 잇는다 — 사람이 찍은 값(선택자·발췌·메모)이라
    전부 `ui.esc` 를 거친다(이 페이지에 ops 토큰이 실린다)."""
    return "<br>".join(ui.esc(ln) for ln in (text or "").split("\n"))


def _repo_fold(conn, row):
    """`(띄우기 줄과 「바꾸기」 목록, 띄울 수 있나)` — 그림은 `repo_pick.fold` 다. 스크립트(`web/inbox.js`)가 고른 저장소의 줄로 갈아 끼우며
    단추를 풀고, 스크립트가 없으면 `noscript` 단추가 고른 값을 보낸다."""
    judged = repo_state.judge_all(conn, asks_trust=driver.launches_claude(conn, row["id"]))
    st = repo_pick.resolve(conn, row, judged)
    stop = bool(repo_pick.blocked(st)) and not (st["repo"] and repo_pick.pickable(st["repo"]))
    alone = ('<noscript><button type="submit" class="rk-btn rk-save">고른 저장소에서 띄우기</button></noscript>'
             if stop and any(j["can_launch"] for j in judged) else "")
    return repo_pick.fold(st, judged, repo_pick.team_tails(conn, judged), extra=alone), not stop


@textlinks.drawn_by(textlinks.by_row, 0)
def _log_html(lg):
    return (f'<div class="row"><div class="row-main">{textlinks.esc(lg["text"])}'
            f'</div><div class="row-detail">{ui.ts(lg["at"])}</div></div>')


def render_detail(token, iid):
    """GET /inbox/<id> — 조각 상세: 본문 + 덧붙임 목록 + 묶인 자식 목록 +
    덧붙이기 폼 + 묶기 셀렉트(다른 최상위 조각). 없거나 조각이 아니면 None —
    호출자(console.py)가 404로 접는다. 발사 폼은 Task 4가 여기 이어 붙인다."""
    conn = tracker.connect()
    try:
        row = _idea_row(conn, iid)
        if not row:
            return None
        iid = row["id"]
        logs = list(reversed(tracker.logs(conn, iid)))
        children = tracker.list_ideas(conn, parent_id=iid)
        siblings = [r for r in tracker.list_ideas(conn) if r["id"] != iid]
        # load(conn, ...)  — 사용자가 /settings 에서 바꾼 실제 현재값(행이
        # 없으면 load 내부가 공장값으로 접는다). 이슈 발사 폼과 같은 조회
        # (issues._session_launch_card 의 dflt 인자와 동일 출처).
        dflt = driver.launch_settings(conn)
        under = _subtree_ids(conn, iid)
        n_under = len(under) - 1   # 삭제 확인창이 알릴 개수
        # 팀 번호대 행이 끼면 버리기가 거절된다(`handle_delete`, 이슈 #2294 판 C 3.3) — 단추를 그리지 않는다
        locked = any(tracker.team_locked(conn, "issue", x) for x in under)
        closed = row.get("state") == "done"
        where, can = ("", False) if closed else _repo_fold(conn, row)
        picks = None if closed else driver.pick_data(conn)    # 닫힌 조각은 발사 칸이 없다
        # 자리 그림(이슈 #20485 판 2) — 마크 본문의 `그림:` 줄이 가리키는 첨부. 그림 줄이 없는 행은 첨부를 읽지 않는다
        pic_files = {c["id"]: {f["name"]: f["id"] for f in tracker.files_for(conn, c["id"])}
                     for c in children if is_mark_group(row) and mark_pics(c["body"])}
        own_pics = ({f["name"]: f["id"] for f in tracker.files_for(conn, iid)}
                    if mark_pics(row["body"]) else {})
    finally:
        conn.close()

    body = f'<div class="card"><h3>{ui.esc(row["title"])}</h3>'
    if row["body"]:
        # 줄바꿈을 살린다 — 마크 본문(화면·자리·글)이 한 줄로 뭉치면 못 읽는다.
        body += (_mark_pics_html(iid, row["body"], own_pics)
                 or f'<p>{_mark_lines(row["body"])}</p>')
    body += f'<div class="row-detail">{ui.ago(row["updated"])}</div></div>'

    if logs:
        body += '<div class="card">' + "".join(map(_log_html, logs)) + '</div>'

    if children:
        # 하위 조각 카드는 자식 하나하나가 행인 목록이다(j/k, 이슈 #780 3k).
        # 화면 마킹 묶음(이슈 #1120)이면 행마다 마크 본문(화면·자리·글)을 줄 그대로
        # 보인다 — 어느 자리를 찍었는지가 이 화면에서 바로 읽혀야 발사 전에 고른다.
        marks = is_any_mark_group(row)
        body += '<div class="card" data-rows>' + "".join(
            f'<div class="row{" markkid" if marks else ""}"><a href="{ui.base()}/inbox/{c["id"]}">'
            f'{ui.esc(c["title"])}</a>'
            + (_mark_pics_html(c["id"], c["body"], pic_files.get(c["id"], {}))
               or (f'<div class="row-detail markrow">{_mark_lines(c["body"])}</div>'
                   if marks and c["body"] else ""))
            + f'<div class="row-detail">{ui.ago(c["updated"])}</div></div>'
            for c in children) + '</div>'

    body += ('<div class="card"><form action="' + f"{ui.base()}/inbox/{iid}/add"
             + f'" method="post" data-draft="inbox-add:{int(iid)}">' + ui.hidden("token", token)
             + f'<textarea name="text" rows="{THROW_ROWS}" '
               'placeholder="더 생각난 것 — 있는 그대로 이어 붙인다" '
               'autocomplete="off"></textarea>'
             + '<div class="btns qbtns"><button type="submit" class="btn wide">'
             + f'{ui.icon("add")} 덧붙이기</button></div></form></div>')

    if siblings:
        opts = "".join(f'<option value="{s["id"]}">{ui.esc(s["title"])}'
                       '</option>' for s in siblings)
        body += ('<div class="card"><form action="' + f"{ui.base()}/inbox/{iid}/group"
                 + '" method="post">' + ui.hidden("token", token)
                 + f'<select name="child">{opts}</select>'
                 + '<div class="btns qbtns"><button type="submit" '
                   'class="btn ghost wide"'
                 + ui.tip("고른 조각을 이 조각 밑으로 옮긴다 — "
                          "발사할 때 함께 실린다")
                 + '>묶기</button></div></form></div>')

    # 닫힌 조각(승격된 마킹 묶음의 마크)은 띄우기·올리기 카드를 안 그린다 — 핸들러도 400 으로 막는다(#2182 리뷰).
    if closed:
        body += (f'<div class="card"><p class="meta">{ui.esc(CLOSED_IDEA)} — '
                 '띄우기와 이슈로 올리기는 막아 두었다.</p></div>')

    # 발사 폼(Task 4) — 이슈 발사 폼과 같은 옵션(model·effort·ctx_max·
    # notify·perm_mode)만 받는다. 모델과 effort 는 그 폼의 칸을 그대로 쓴다. 프롬프트 칸은 없다 — gather()가 서버에서
    # 채운다(인박스는 옵션을 따로 갖지 않는다, 태스크 브리프 §발사 옵션).
    if not closed:
        import issues                    # 순환 import 회피 — 함수 지역에서
        body += (f'<style>{ui.REPOPICK_CSS}</style><div class="card"><form action="{ui.base()}/inbox/{iid}/launch"'
                 ' method="post" data-inbox-launch>' + ui.hidden("token", token)
                 + "".join(issues._launch_selects(dflt["launch.model"], dflt["launch.effort"]))
                 + _select("perm_mode", defaults.SESSION_PERM_OPTIONS,
                           dflt["launch.perm_mode"])
                 + _select("ctx_max",
                           [(str(c), f"컨텍스트 상한 {c}%")
                            # 설정에 적은 수가 보기 밖이어도 그 값이 첫 선택이다(이슈 #20252 — 이슈 발사 폼과 같은 규칙)
                            for c in sorted(set(defaults.CTX_CHOICES) | {dflt["launch.ctx_max"]})],
                           str(dflt["launch.ctx_max"]))
                 # 권한 확인 생략(이슈 #1892) — 이 칸이 없던 동안 폼이 값을 안 보내 인박스 발사가 늘 0(auto 모드)으로 떴다.
                 + '<label style="display:block;margin:6px 0">'
                   '<input type="checkbox" name="skip_perms" value="1"'
                 + (" checked" if dflt["launch.skip_perms"] else "")
                 + '> 권한 확인 생략 — 세션이 명령마다 묻지 않고 실행한다. 권한 모드를 plan 으로 고르면 꺼진다</label>'
                 + '<label style="display:block;margin:6px 0">'
                   '<input type="checkbox" name="notify" value="1"'
                 + (" checked" if dflt["launch.notify"] else "")
                 + '> 폰 알림 — 세션이 막히거나 끝나면 폰으로 알린다</label>'
                 + '<p class="meta">프롬프트는 위 조각 + 덧붙임 + 묶인 조각을 '
                   '모두 이어 붙여 서버가 만든다 — 여기서 따로 쓰지 않는다.</p>' + where
                 + '<div class="btns"><button type="submit" class="btn wide"'
                 + ("" if can else " disabled") + ui.tip("조각을 이슈로 올리고 세션을 띄운다")
                 + f'>{ui.icon("play_arrow")} 띄우기</button></div></form></div><script>{ui.INBOX_JS}</script>'
                 + ui.modelpick_tags(picks))

        # 이슈로만 올리기(이슈 #2182) — 세션 없이 승격만. 발사 성공 뒤 정리와 같은 함수(`settle_promotion`)를 탄다.
        body += ('<div class="card"><form action="' + f"{ui.base()}/inbox/{iid}/promote"
                 + '" method="post">' + ui.hidden("token", token)
                 + '<div class="btns"><button type="submit" class="btn sm ghost"'
                 + ui.tip("세션을 띄우지 않고 이 조각을 이슈로 올린다 — "
                          + ("마크 목록은 이슈 본문으로 옮겨진다" if is_any_mark_group(row)
                             else "묶인 조각은 인박스로 돌아간다"))
                 + f'>{ui.icon("upload")} 이슈로만 올리기</button></div></form></div>')

    # 삭제(이슈 #1444) — 이슈 상세의 삭제 버튼과 같은 꼴(확인창·danger). 묶인
    # 조각도 함께 지워지므로(handle_delete) 확인창이 그 개수를 미리 말한다.
    ask = "이 조각을 지울까요? "
    if n_under:
        ask += f"묶인 조각 {n_under}개도 함께 지워집니다. "
    ask += "되돌릴 수 없습니다"
    if not locked:
        body += ('<div class="card"><form action="' + f"{ui.base()}/inbox/{iid}/delete"
                 + f'" method="post" onsubmit="return confirm(\'{ask}\')">'
                 + ui.hidden("token", token)
                 + '<div class="btns end"><button type="submit" class="btn sm danger"'
                 + ui.tip((f"이 조각과 묶인 조각 {n_under}개를" if n_under
                           else "이 조각을") + " 지운다 — 되돌릴 수 없다")
                 + f'>{ui.icon("delete")} 삭제</button></div></form></div>')

    return ui.page(f"인박스 · {row['title']}", body, active="/inbox")
