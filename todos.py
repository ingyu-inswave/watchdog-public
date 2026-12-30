"""할 일 화면(`/todos`, 이슈 #1478 → #2145) — 사람 몫 일을 갈래마다 한 화면에 모으는 자리.

리포트의 `--next` 줄은 예전엔 리포트 HTML 안에만 있어서, 이슈가 닫히면 초안 발송·143 반영·구현 발사·판정 같은
사람 몫이 함께 묻혔다. 이제 `issue_report.save` 가 줄마다 `human_todo` 한 행을 넣고, 이 화면의 「리포트 할 일」
묶음이 그 행을 이슈별로 붙여 한 줄 행으로 낸다(펼침에 합격선·판정·이슈). 「했다」를 누르면 목록에서 빠지고 묶음 끝
「끝낸 할 일」에서 되살린다. 이슈를 닫거나 지워도 행은 남는다(`tracker.human_todo` 표 머리말). 이슈 #2145 가 이 화면을
일곱 갈래(답 기다림·머지 실패·멈춤·계정·리포트 할 일·안 본 리포트·내 차례 이슈)로 넓혔다 — 아래 「화면」 절. 이슈 #20787 이 「내가 할 일」을
리포트 할 일 앞에 더하고, 닫힌 이슈와 오래된 줄을 묶음 끝에 접었다(`todos_model.split_todos`).

`card_lines` 는 같은 세 줄을 알림 본문용 글로 낸다 — 세션 종료(`tick.check_agents`)와 완료 리포트
(`console._post_api_notify`) 알림이 무엇에 관한 것이었는지 사람이 떠올리게 하는 자리다. 알림은 이 카드 때문에
실패하면 안 되므로 어떤 오류에도 빈 글을 낸다."""
import datetime
import html
import json
import re
import threading
import time
import urllib.parse

import auth
import rowpanel
import tracker
import ui

# 합격선 한 줄의 길이 상한 — 알림 본문과 카드가 같은 값을 쓴다.
LINE_CHARS = 120
DONE_LIMIT = 20

# 줄 머리의 목록·인용 표지와 굵게·코드 표지. 합격선 구획은 사람이 마크다운으로 쓴다.
_LEAD_RE = re.compile(r"^(?:[-*+>]\s+|\d+[.)]\s+)+")
_MARK_RE = re.compile(r"\*\*|__|`")
_SCOPE_PREFIX_RE = re.compile(r"^(?:이번\s*판\s*)?합격선\s*[:：]\s*")


def _trim(text, n=LINE_CHARS):
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def scope_line(body):
    """이슈 본문 합격선 구획의 첫 뜻있는 줄(목록 표지·마크다운 표지를 걷고 120자로 자른다). 없으면 ''."""
    try:
        import issues     # 늦게 부른다 — tick 프로세스가 알림 카드 때문에 무거운 이슈 모듈을 매번 싣지 않게
        section = issues.scope_section(body or "")
    except Exception:  # noqa: BLE001 — 합격선을 못 읽으면 그 줄만 빠진다
        return ""
    for raw in section.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("<!--"):
            continue
        line = _MARK_RE.sub("", _LEAD_RE.sub("", line)).strip()
        line = _SCOPE_PREFIX_RE.sub("", line).strip()
        if line:
            return _trim(line)
    return ""


def todo_text(label, text):
    """「라벨: 할 일」 — 라벨이 비면 할 일만."""
    label = (label or "").strip()
    return f"{label}: {text}" if label else (text or "")


def _verdict(verdict, report_title):
    """판정 줄 — 리포트의 판정 한 문장, 없으면 리포트 제목."""
    return _trim((verdict or "").strip() or (report_title or "").strip())


def card_lines(conn, iid):
    """알림 본문 머리의 세 줄 — `합격선: …`·`판정: …`·`할 일: …`. 판정과 할 일은 그 이슈의 **최신** 리포트에서
    온다(판정이 비면 화면 카드처럼 리포트 제목, 할 일은 그 리포트의 안 끝낸 첫 줄, 더 있으면 「외 N건」, 하나도
    없으면 「없음」). 없는 조각은 빼고,
    아무것도 없으면 ''. 어떤 오류에도 ''(알림이 이 카드 때문에 실패하면 안 된다)."""
    try:
        row = tracker.get(conn, int(iid))
        if row is None:
            return ""
        lines = []
        scope = scope_line(row["body"])
        if scope:
            lines.append(f"합격선: {scope}")
        reports = tracker.reports_for(conn, int(iid))
        if reports:
            rep = reports[0]
            verdict = _verdict(rep.get("verdict"), rep.get("title"))     # 화면 카드와 같은 대체(리포트 제목)
            if verdict:
                lines.append(f"판정: {verdict}")
            todos = tracker.report_todos(conn, rep["id"])
            if todos:
                text, url = split_place(todos[0]["text"])     # 긴 처리 자리 주소 대신 짧은 이름(이슈 #2179)
                first = _trim(todo_text(todos[0]["label"], text) + (f" → {_place_name(url)}" if url else ""))
                more = f" 외 {len(todos) - 1}건" if len(todos) > 1 else ""
                lines.append(f"할 일: {first}{more}")
            else:
                lines.append("할 일: 없음")
        return "\n".join(lines)
    except Exception:  # noqa: BLE001
        return ""


def with_card(conn, iid, body):
    """`card_lines` 를 알림 본문 앞에 붙인다(카드 먼저, 원래 본문은 그 아래 한 줄). 카드가 없거나 못 만들면
    원래 본문 그대로다."""
    card = card_lines(conn, iid) if iid else ""
    if not card:
        return body or ""
    return f"{card}\n{body}" if body else card


def _parse(raw):
    try:
        return datetime.datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None


def age_text(created, now=None):
    """「N일째」(하루를 넘겼을 때) 또는 「오늘」. 시각을 못 읽으면 ''."""
    at = _parse(created)
    if at is None:
        return ""
    days = ((now or datetime.datetime.now()) - at).days
    return f"{days}일째" if days >= 1 else "오늘"


# ── 화면(이슈 #2145) — 사람 몫 여덟 갈래를 한 화면에. 이 판(골격)은 리포트 할 일·끝낸 할 일·내 차례 이슈를 그리고,
# 다섯 갈래(답 기다림·머지 실패·멈춤·계정·안 본 리포트)는 조각 `/todos/next` 두 자리가 채운다. 시안 계약은
# specs/2026-11-27-todos-hub-2145-mockups/decisions.md 7·9·12절, 마크업·문구는 그 폴더 index.html 을 `.td-` 접두로 옮겼다.

# 조각 경로 — 골격은 `?part=top`(답 기다림·머지 실패·멈춤·계정)과 `?part=rep`(안 본 리포트) 두 자리를 둔다
NEXT_PATH = "/todos/next"
# 갈래 아이콘(시안 9절) — 앞 넷과 안 본 리포트는 옛 「지금」 카드(`next_view._ic`)와 같은 얼굴
_KIND_ICON = {"ask": "contact_support", "fail": "report_problem", "stall": "pause_circle", "acct": "perm_identity",
              "own": "person", "todo": "assignment", "rep": "description", "mine": "notifications"}
TODO_DESC = "세션 리포트의 「당신이 할 일」 — 끝냈으면 「했다」"
HOLD_HREF = "/issues?view=made&amp;state=hold"       # 만든 순의 「보류」 칩(이슈 #20619) — 속성에 바로 싣는 꼴
OWN_DESC = "직접 맡은 일과 메모에서 고른 일 — 최근에 바뀐 것 먼저"
MINE_DESC = "판정할 차례 → 사람이 띄울 판 → 내가 함 → 보류 풀림 기다림, 안에서는 최근에 바뀐 것 먼저"
# 내 차례 사유 → 할 것(판단 26) — 펼침과 단추 `title` 에 선다
_MINE_HOW = {"위임 처분 요약 대기": "위임 처분이 등록만 해 둔 판 — 맡길 거리에서 맡기거나, 이슈를 열어 담당을 정하거나 닫는다",
             "사람이 띄울 판": "내가 띄울 때까지 안 뜬다 — 상세의 발사 줄에서 경고를 보고 띄운다",
             "내가 함": "담당이 나다 — 상세에서 이어 한다",
             "메모에서 고른 일": "메모에서 이슈로 담았다 — 직접 하거나 상세에서 세션에 맡긴다",
             # 안내 행(이슈 #20306 결정 2) — 맡기기도 완료도 없다
             tracker.COORD_HOLD_WORD: "이슈 조정자가 스스로 승인한 하위 이슈 — 위임대기가 풀리면 이슈 조정자가 띄운다. "
                                      "할 것은 없다"}
_FAILED = "failed"     # `band_html` counts 값 — 그 골격 묶음을 못 읽었다(「못 읽음」)
_SPIN = '<span class="msr spin" aria-hidden="true">progress_activity</span>'
_ISSUE_BACK = "?back=/todos"

# 이스케이프된 글 속 http(s) 주소 — 따옴표·꺾쇠의 이스케이프(`&quot;` 등)·괄호·낫표·마침표(。)·한글에서 끊고, 끝의 `.,;:` 는
# 문장부호라 뗀다(`ui._URL_RE` 와 같은 뜻을 이스케이프된 글에 맞췄다). `&amp;` 는 주소 안 `&` 라 둔다.
_URL_IN_ESC_RE = re.compile(r"https?://(?:(?!&(?:quot|#x27|lt|gt);)[^\s<>\"'()「」。가-힣ㄱ-ㆎ])+")
# 주소 밖 조각의 관제소 경로 후보와 `#이슈 번호` — 앞이 글자·`&`·`/` 면 후보가 아니다(상대 경로 한가운데, `&#x27;`)
# 번호 뒤는 숫자만 아니면 된다 — `#2145에서` 처럼 조사가 붙어도 링크다(`\b` 는 한글 앞에서 끊기지 않는다)
_TAG_RE = re.compile(r"<[^>]*>")
_REF_RE = re.compile(rf"(?<![\w&/])(?:(/[A-Za-z][A-Za-z0-9_\-./]*)|#({ui.ISSUE_NO}))")


def _console_paths():
    """관제소 화면 경로 — 전 화면 모집단(`ui.drawer_items`)에서 맨 `/` 를 뺀 것. 부를 때 읽는다(플러그인 메뉴 포함). 사이트가
    숨긴 화면(이슈 #20203)도 든다 — 메뉴에서만 빠지고 주소는 열린다."""
    out = {p for p, _l, _i in ui.hidden_rows()}
    for gpath, glabel, gic in ui.NAV:
        out.update(p for p, _l, _i in ui.drawer_items(gpath, glabel, gic) if p != "/")
    return out


def _link_refs(seg, paths, known_ids):
    def sub(m):
        if m.group(2):
            n = int(m.group(2))
            if n not in known_ids:          # 없는 이슈로 보내는 링크는 없느니만 못하다(`ui.link_refs` 와 같은 규칙)
                return m.group(0)
            return f'<a href="{ui.base()}/issues/{n}{_ISSUE_BACK}">#{n}</a>'
        raw = m.group(1)
        head = raw.rstrip(".")
        if any(head == p or head.startswith(p + "/") for p in paths):
            return f'<a href="{ui.base()}{head}">{head}</a>{raw[len(head):]}'
        return raw
    return _REF_RE.sub(sub, seg)


def linkify(escaped, known_ids=()):
    """`ui.esc` 를 거친 글에 링크를 건다(판단 24) — http(s) 주소는 새 탭 링크, 관제소 화면 경로(`ui.drawer_items` 의 경로
    하나로 시작하는 `/…`)는 관제소 안 링크, `#숫자` 는 그 이슈(`?back=/todos`). 주소 끝의 `)`·`.`·`,`·`。`·`」` 는 링크
    밖에 둔다. 그 밖 `/…` 경로(팀 사이트 것 등)는 글자 그대로다. 이스케이프는 부르는 쪽이 먼저 한다 — 여기서 넣는
    태그 말고는 글이 그대로 나간다.

    `known_ids` 는 있는 이슈 번호 집합이다 — 그 밖의 `#숫자` 는 글자로 남는다(그물 `tests/test_issue_link_net.py`).
    부르는 쪽이 `tracker.issue_meta_map` 으로 한 번에 재서 넘긴다(`render_page`)."""
    text = "" if escaped is None else str(escaped)
    paths = _console_paths()
    known_ids = {int(i) for i in known_ids}
    out, at = [], 0
    for m in _URL_IN_ESC_RE.finditer(text):
        url = m.group(0).rstrip(".,;:")
        if len(url) <= url.index("//") + 2:      # 스킴만 남았다 — 글자로 둔다
            continue
        out.append(_link_refs(text[at:m.start()], paths, known_ids))
        out.append(f'<a href="{ui.addr(url)}" target="_blank" rel="noopener">{url}</a>')   # 늘 절대 주소라 접두가 안 붙는다
        at = m.start() + len(url)
    out.append(_link_refs(text[at:], paths, known_ids))
    return "".join(out)


# 처리 자리(이슈 #2154) — 리포트 도구가 `=> 없음:<이유>` 를 할 일 글 끝 ` · 주소 없음(<이유>)` 로 싣는다
# (diff_report `NEXT_NO_PLACE`). 글이 두 줄에서 잘려도 보이게 표지로 앞에 세운다.
_NO_PLACE_RE = re.compile(r"\s*·\s*주소 없음\((.*)\)\s*$")


# 리포트 도구가 `=> <웹 주소>` 를 할 일 글 끝 ` → <주소>` 로 싣는다(diff_report `resolve_next`). 긴 주소(Gmail 검색·
# code-server)는 두 줄 자름에 밀려 폰에서 안 보이니 짧은 이름의 링크 표지로 글 앞에 세운다.
_PLACE_URL_RE = re.compile(r"\s*→\s*(https?://\S+)\s*$")


def _place_name(url):
    """처리 자리 링크 표지의 이름 — 사람이 어디로 가는지 알 만큼만."""
    parts = urllib.parse.urlsplit(url)
    if parts.netloc == "mail.google.com":
        return "Gmail"
    if "openFile" in urllib.parse.unquote(parts.query):
        return "편집기"
    return parts.netloc or "주소"


def split_place(text):
    """할 일 글 → (글 끝 처리 자리 주소를 뗀 글, 그 웹 주소 또는 None). 글 끝에 붙은 주소 하나만 뗀다."""
    text = text or ""
    m = _PLACE_URL_RE.search(text)
    return (text[:m.start()], m.group(1)) if m else (text, None)


def _place_go(url):
    """처리 자리 링크 표지 — 짧은 이름, 전체 주소는 href·title 에(이슈 #2154·#2179)."""
    return (f'<a class="td-go" href="{ui.esc(ui.addr(url))}" target="_blank" rel="noopener" title="{ui.esc(url)}">'
            f'{ui.icon("open_in_new")}{ui.esc(_place_name(url))}</a>')


NO_PLACE_TIP = "이 할 일에는 처리 자리로 가는 주소가 없다 — 리포트를 만든 세션이 주소를 안 실었다"
# 묶음 머리 한 줄(이슈 #2308 판단 7) — 행마다 붙던 호박색 알약 대신 꼬리 끝 낱말 「주소 없음」과 이 한 줄이 뜻을 말한다
NO_PLACE_HEAD = "주소 없는 줄 {n} — 리포트가 처리 자리 링크를 안 적었다"
NO_PLACE_HEAD_TIP = "세션 리포트가 이 일을 처리할 자리(웹 주소·화면 링크)를 적지 않은 줄 — 행 꼬리 끝에 「주소 없음」이 붙는다"


def todo_text_parts(text, known_ids=()):
    """리포트 할 일 글 → `(행 글 HTML, 주소 없음 까닭 또는 None)`. 글 끝 처리 자리 주소(` → <웹 주소>`)는 짧은 이름의 링크
    표지로 글 앞에 세운다. 처리 자리로 가는 링크가 하나도 없거나 세션이 이유를 단 줄(` · 주소 없음(<이유>)`)이면 둘째 값이
    그 까닭(행 꼬리 끝 낱말 「주소 없음」의 `title`)이다 — 글에는 표지를 붙이지 않는다(이슈 #2308 판단 7: 상태는 꼬리 낱말로)."""
    text, url = split_place(text)
    if url:
        return f'{_place_go(url)} {linkify(ui.esc(text), known_ids)}', None
    m = _NO_PLACE_RE.search(text)
    if m:
        why = m.group(1).strip()
        return linkify(ui.esc(text[:m.start()]), known_ids), f"처리 자리 주소 없음 — {why}"
    body = linkify(ui.esc(text), known_ids)
    return body, (None if "<a " in body else NO_PLACE_TIP)


def todo_text_html(text, known_ids=()):
    """리포트 할 일 글 → 행 글 HTML(`todo_text_parts` 의 첫 값)."""
    return todo_text_parts(text, known_ids)[0]


def _kind_icon(kind):
    """갈래 아이콘 — 갈래 표시색(`k-<갈래>`)은 아이콘에만 붙는다(시안 6절)."""
    return f'<span class="k-{kind}">{ui.icon(_KIND_ICON[kind])}</span>'


def _btn_cls(sec=False):
    """주 동작은 테두리 단추, 보조는 글자 단추(판단 11). 조각 행의 `next_view` 단추(`btn sm ghost nx-b`)와 같은 뼈대다."""
    return "btn sm ghost td-b" + (" sec" if sec else "")


def _stamp(iso):
    at = _parse(iso)
    return at.strftime("%m-%d %H:%M") if at else ""


def _wait(iso, now, what):
    """기다린 시간 칸의 (글, title) — 한 뜻·한 꼴(판단 23), 기준 시각은 title 에."""
    import todos_model
    stamp = _stamp(iso)
    return todos_model.wait_text(todos_model.minutes_since(iso, now)), (f"{what} {stamp}" if stamp else "")


def hub_row(*, kind, key, lead, text_html, iid, wait, wait_title, main_html, sec_html="", menu_html="",
            detail_html="", swipe_l="", swipe_r="", title="", iss_html="", no_place=None):
    """할 일 화면의 한 행(판단 6) — 일곱 갈래가 이 함수 하나로 그린다. 꼴은 공용 행 → 판 부품(`rowpanel`, 이슈 #2308 판단 4·5)이다.

    보이는 것은 갈래 아이콘 · 제목 줄(굵은 `lead` + `text_html` — 이미 이스케이프된 HTML, 글 안 링크는 링크로 남는다) · 꼬리 줄
    (`#iid` 링크(제목은 `title` 속성) · `wait`(기준은 `wait_title`) · 주소 없음) · 끝 화살표다. 행 안에 보이는 단추는 없다 — 보조
    `sec_html` · ⋯ `menu_html` 항목은 판의 줄, `main_html` 은 판 맨 아래 채운 주 단추, 펼침이던 `detail_html` 은 판의 덧줄이다.
    `title=None` 은 이슈가 지워졌다는 뜻이다 — 링크 없이 「(지워진 이슈)」 글자. `iid=None` 이면 이슈 자리가 빈다 —
    `iss_html`(이미 이스케이프된 HTML)을 주면 그것이 선다(이슈 없는 세션의 bg8). `swipe_l`/`swipe_r` 는 밀기 동작
    이름(`data-swipe-l|r`, 그 동작의 폼은 `data-sw` 를 단다). `no_place` 는 처리 자리 주소가 없는 까닭(꼬리 끝 낱말 「주소 없음」의
    `title`, 판단 7) — None 이면 낱말이 없다."""
    attrs = f' data-kind="{ui.esc(kind)}"'
    if iid is not None:
        attrs += f' data-iid="{int(iid)}"'
    if swipe_l:
        attrs += f' data-swipe-l="{ui.esc(swipe_l)}"'
    if swipe_r:
        attrs += f' data-swipe-r="{ui.esc(swipe_r)}"'
    if iid is None:
        iss = iss_html
    elif title is None:
        iss = f'<span title="(지워진 이슈)">#{int(iid)} (지워진 이슈)</span>'
    else:
        tattr = f' title="{ui.esc(title)}"' if title else ""
        iss = (f'<a href="{ui.base()}/issues/{int(iid)}{_ISSUE_BACK}"{tattr}>#{int(iid)}</a>'
               + (" 닫힘" if title.endswith(" (닫힘)") else ""))
    wattr = f' title="{ui.esc(wait_title)}"' if wait_title else ""
    bits = [iss] if iss else []
    if wait:
        bits.append(f'<span class="num"{wattr}>{ui.esc(wait)}</span>')
    if no_place:
        bits.append(f'<span class="td-npw" title="{ui.esc(no_place)}">주소 없음</span>')
    lead_html = f"<b>{ui.esc(lead)}</b> " if lead else ""
    # 필터 칸(#20485 6-1, 판단 56) — 맞출 글은 사유 + 글(태그 뗀) + 이슈 번호, 번호는 앞자리로, 열쇠는 행 열쇠(착지 `at`)
    plain = html.unescape(_TAG_RE.sub("", text_html or "")).strip()
    attrs += ui.find_attrs(" ".join(x for x in (lead, plain, f"#{int(iid)}" if iid is not None else "") if x),
                           (iid,), key)
    return rowpanel.row(key=key, icon="", icon_html=_kind_icon(kind), title_html=f"{lead_html}{text_html}",
                        tail_html=" · ".join(bits), acts_html=rowpanel.acts(sec_html + menu_html, main_html),
                        info_html=detail_html, cls="td-row", attrs=attrs)


def _post(action, token, ids, label, ic, *, sec=False, main=False, sw="", form_cls="", tip="", bulk=""):
    """할 일 폼 하나 — `token`·`id`(여럿이면 여럿)·`back=todos`. sw: 밀기가 누를 폼 표식(`data-sw`).
    `bulk` 가 있으면 한 폼이 여러 행의 id 를 싣는 「모두 했다」다(이슈 #20485 I2) — `label` 안 `{n}` 이 필터가 숨긴 행을 뺀 수로 바뀌고
    (`web/rowfind.js`), 각 id 는 그 행의 열쇠(`todo-<id>`)를 달아 숨은 행의 것은 제출에서 빠진다."""
    import flow
    sw_attr = f' data-sw="{sw}"' if sw else ""
    nav = " data-nav-main" if main else ""
    if bulk:
        ids_html = "".join(f'<input type="hidden" name="id" value="{int(t)}" data-wd-for="todo-{int(t)}">' for t in ids)
        text = ui.esc(label).replace("{n}", f'<span data-wd-n>{len(ids)}</span>')
        sw_attr += " data-wd-bulk"
    else:
        ids_html = "".join(ui.hidden("id", str(int(t))) for t in ids)
        text = ui.esc(label)
    return (f'<form class="nw-f{form_cls}" action="{ui.base()}{action}" method="post"{sw_attr}>'
            + ui.hidden("token", token) + ids_html
            + ui.hidden("back", flow.TODOS_BACK)
            + f'<button type="submit" class="{_btn_cls(sec)}"{nav}{ui.tip(tip)}>{ui.icon(ic)} {text}</button>'
              '</form>')


def _todo_row(token, r, now, group_ids, known_ids):
    """리포트 할 일 행 — 라벨 + 할 일 글(링크 처리). 판의 주 단추 「했다」, 줄 「리포트」, 같은 이슈 할 일이 둘 이상이면 그 묶음
    첫 행에 줄 「이 이슈 할 일 N건 모두 했다」. 덧줄은 합격선·판정·이슈(주소가 없으면 그 까닭도)."""
    tid = int(r["id"])
    iid = r.get("issue_id")
    gone = iid is not None and r.get("issue_title") is None
    closed = r.get("issue_state") == "done"
    main = _post("/todos/done", token, [tid], "했다", "check", main=True, sw="done", tip="끝냈다 — 목록에서 빠진다")
    sec = ""
    if iid is not None and r.get("report_title") is not None:
        # 폰 누름의 도착지(이슈 #20169) — 주 동작 「했다」는 바꾸는 폼이라 행 누름은 이 리포트로 간다
        sec = (f'<a class="{_btn_cls(True)}" href="{ui.base()}/issues/{int(iid)}/report/{int(r["report_id"])}"{rowpanel.GO}'
               f'{ui.tip("이 할 일이 나온 리포트를 연다")}>{ui.icon("description")} 리포트</a>')
    if len(group_ids) > 1 and group_ids[0] == tid:
        sec += _post("/todos/done", token, group_ids, "이 이슈 할 일 {n}건 모두 했다", "check",
                     form_cls=" td-all", tip="이 이슈에 남은 할 일을 한꺼번에 끝낸다", bulk=True)
    if iid is None:
        issue_dd = "—"
    elif gone:
        issue_dd = f"#{int(iid)} (지워진 이슈)"
    else:
        issue_dd = (f'<a href="{ui.base()}/issues/{int(iid)}{_ISSUE_BACK}">#{int(iid)} {ui.esc(r["issue_title"])}</a>'
                    + (" (닫힘)" if closed else ""))
    text_html, no_place = todo_text_parts(r.get("text") or "", known_ids)
    scope = scope_line(r.get("issue_body") or "") or _trim(r.get("issue_title") or "")
    verdict = _verdict(r.get("report_verdict"), r.get("report_title"))
    detail = (f'<dl><dt>합격선</dt><dd>{ui.esc(scope or "—")}</dd><dt>판정</dt><dd>{ui.esc(verdict or "—")}</dd>'
              f'<dt>이슈</dt><dd>{issue_dd}</dd>'
              + (f'<dt>주소</dt><dd>{ui.esc(no_place)}</dd>' if no_place else "") + '</dl>')
    wait, wait_title = _wait(r.get("created"), now, "할 일이 생긴 때")
    title = None if gone else ((r.get("issue_title") or "") + (" (닫힘)" if closed else ""))
    return hub_row(kind="todo", key=f"todo-{tid}", lead=r.get("label") or "",
                   text_html=text_html, iid=iid, wait=wait, wait_title=wait_title, main_html=main, sec_html=sec,
                   detail_html=detail, swipe_l="done", title=title, no_place=no_place)


# 기술지원 이슈를 바로 닫을 때의 경고 한 줄(이슈 #20074) — 막지 않는다. 그 이슈는 보통 「마무리」(field-wrapup)로 닫는다
FIELD_CLOSE_WARN = "기술지원 이슈는 보통 「마무리」로 닫는다 — 여기서 완료하면 후속·회신 정리를 건너뛴다"


def mine_close_form(token, iid, state, *, field=False):
    """내 차례 행의 「완료」(이슈 #20074) — 기존 상태 폼(`/issues/<N>/state`)에 끝난 방식 「완료」를 실어 보낸다. 닫기 전 경고·세션 거절은
    그 길이 그대로 본다. `web/todos.js` 가 `data-close` 폼을 10초 유예로 보내므로(되돌리기는 보내기 전 취소) 성공 판정은 이 화면으로 돌아온
    리다이렉트다 — `fmt=json` 을 싣지 않는다. 스크립트가 없으면 폼이 보통으로 나가 할 일 화면으로 돌아온다."""
    tip = FIELD_CLOSE_WARN if field else "이 이슈를 완료로 닫는다 — 10초 안에 되돌릴 수 있다"
    return (f'<form class="nw-f" action="{ui.base()}/issues/{int(iid)}/state" method="post" data-sw="close" data-close{" data-field" if field else ""}>'
            + ui.hidden("token", token) + ui.hidden("state", "done") + ui.hidden("end", "완료")
            + ui.hidden("was", state or "") + ui.hidden("back", "/todos")      # 상태 폼의 복귀는 `safe_back` 경로라 「todos」 별칭이 아니다
            + f'<button type="submit" class="{_btn_cls(True)}"{ui.tip(tip)}>{ui.icon("check_circle")} 완료</button></form>')


def _mine_row(m, now, token="", kind="mine"):
    """내 차례 이슈 행(「내가 할 일」 묶음도 `kind="own"` 으로 같은 행이다) — 사유 말 + 이슈 제목, 단추는 판단 12, 펼침은 사유 원문·할 것·이슈 링크.
    판정할 차례(위임 처분 요약 대기)가 아니면 줄 「완료」와 왼쪽 밀기 완료가 선다(이슈 #20074) — 그 행은 판정이 할 일이라 닫기를 두지 않는다.
    스스로 승인한 조각(보류 풀림 기다림, 이슈 #20306)은 안내 행이다 — 「열기」만 서고 닫기도 판정도 없다."""
    iid = int(m["iid"])
    why = m.get("why") or ""
    how = _MINE_HOW.get(why, "")
    href = f"/issues/{iid}{_ISSUE_BACK}" + ("#launch" if why == "사람이 띄울 판" else "")
    # 맡기는 자리는 맡길 거리다(이슈 #20619) — 위 조각이 그 화면에 선 이슈라고 하면(`data-give`) `web/todos.js` 가 이 단추를 그 행 하나로 거른
    # 맡길 거리로 바꾼다. 그 화면에 안 서는 이슈(상위가 열려 있거나 선행이 남았다)와 스크립트가 없을 때는 이슈로 간다
    give = (f' data-give-href="{ui.esc(ui.addr(f"/delegate?q={iid}"))}" data-give-word="맡길 거리"'
            if why == "위임 처분 요약 대기" else "")
    main = (f'<a class="{_btn_cls()}" data-nav-main href="{ui.esc(ui.addr(href))}"{give}{ui.tip(how or "이슈 상세를 연다")}>'
            f'{ui.icon("open_in_new")} 열기</a>')
    closable = bool(token) and why not in ("위임 처분 요약 대기", tracker.COORD_HOLD_WORD)
    sec = mine_close_form(token, iid, m.get("state"), field=bool(m.get("field"))) if closable else ""
    detail = (f'<dl><dt>사유</dt><dd>{ui.esc(why or "—")}</dd>'
              + (f'<dt>할 것</dt><dd>{ui.esc(how)}</dd>' if how else "")
              + (f'<dt>닫기</dt><dd>{ui.esc(FIELD_CLOSE_WARN)}</dd>' if closable and m.get("field") else "")
              + f'<dt>이슈</dt><dd><a href="{ui.base()}/issues/{iid}{_ISSUE_BACK}">'
                f'#{iid} {ui.esc(m.get("title") or "")}</a>'
              '</dd></dl>')
    wait, wait_title = _wait(m.get("updated"), now, "이슈가 마지막으로 바뀐 때")
    return hub_row(kind=kind, key=f"{kind}-{iid}", lead=m.get("say", why), text_html=ui.esc(m.get("title") or ""),
                   iid=iid, wait=wait, wait_title=wait_title, main_html=main, sec_html=sec, detail_html=detail,
                   swipe_l="close" if closable else "", title=m.get("title") or "")


def _section(kind, n, desc, inner, foot="", lead=""):
    """묶음 하나 — n 이 수면 숫자 칸, 글이면(「세는 중」·「1 · 정지」) 그 글 그대로. `lead` 는 머리 아래 줄(안내·주소 없는 줄 수,
    이미 HTML)."""
    import todos_model
    name = ui.esc(todos_model.NAMES[kind])
    num = f'<span class="td-n num">{int(n)}</span>' if isinstance(n, int) else f'<span class="td-n">{ui.esc(n)}</span>'
    return (f'<section class="td-sec" id="td-{kind}" data-kind="{kind}" data-wd-fgroup aria-labelledby="td-h-{kind}">'
            f'<header class="td-gh">{_kind_icon(kind)}<h2 id="td-h-{kind}">{name}</h2>'
            f'{num}<p class="td-gd">{ui.esc(desc)}</p></header>{lead}'
            + (f'<div class="td-rows">{inner}</div>' if inner else "") + foot + "</section>")


# 절 머리 아래 한 줄 안내(이슈 #2308 판단 16) — 리포트 할 일 묶음에만. 폰 글과 데스크톱 글을 함께 싣고 CSS 가 하나를 보인다
TODO_HINT_PHONE = "길게 누르면 「했다」 · 왼쪽으로 밀어도 「했다」"   # 누름은 리포트로 간다(이슈 #20169)
TODO_HINT_DESK = "행을 누르면 오른쪽 판에 「했다」 · 판이 열린 동안 Enter 「했다」 · j·k 다음·앞 행 · Esc 닫기"


def _failed_section(kind, err):
    """골격 묶음 하나가 못 읽혔다 — 그 자리에만 경고(다른 묶음은 선다, 시안 12절 4)."""
    import todos_model
    return (f'<section class="td-sec td-err" id="td-{kind}" data-kind="{kind}">'
            + ui.alert(f"{todos_model.NAMES[kind]} 묶음을 읽지 못했다", str(err), "다른 묶음은 이 실패와 무관하다")
            + "</section>")


def _done_section(token, rows):
    """끝낸 할 일 접이(판단 9) — 리포트 할 일 묶음 끝, 행마다 「되살리기」(`POST /todos/undone`)."""
    if not rows:
        return ""
    items = []
    for r in rows:
        iid = r.get("issue_id")
        where = f"#{int(iid)} · " if iid is not None else ""
        text, url = split_place(r["text"])        # 글 끝 처리 자리 주소는 /todos 행처럼 짧은 이름 표지로(이슈 #2179)
        go = f"{_place_go(url)} " if url else ""
        items.append(f'<div class="td-drow"><span class="td-dt">{go}{ui.esc(todo_text(r["label"], text))}</span>'
                     f'<span class="td-iss">{where}{ui.ts(r["done_at"])} 끝냄</span>'
                     + _post("/todos/undone", token, [r["id"]], "되살리기", "undo", sec=True,
                             tip="끝냄을 되돌린다 — 리포트 할 일로 돌아간다")
                     + "</div>")
    return (f'<details class="td-done" id="td-done"><summary>{ui.icon("check_circle")}'
            f'끝낸 할 일 — 최근 {len(rows)}건<span class="td-chev">{ui.icon("expand_more")}</span></summary>'
            + "".join(items) + "</details>")


def _todo_rows(token, rows, now, known_ids):
    """리포트 할 일 행들 — 붙어 선 같은 이슈의 행이 한 묶음이다(「모두 했다」가 그 묶음만 싣는다)."""
    groups, cur = [], None
    for r in rows:
        if cur is None or r.get("issue_id") != cur[0]:
            cur = (r.get("issue_id"), [])
            groups.append(cur)
        cur[1].append(r)
    out = []
    for iid, rs in groups:
        ids = [int(r["id"]) for r in rs] if iid is not None else []
        out.extend(_todo_row(token, r, now, ids, known_ids) for r in rs)
    return "".join(out)


def _fold_box(kind, name, n, note, inner):
    """접은 줄(이슈 #20787) — 묶음 끝의 접이 하나. 줄은 접힌 채 문서에 다 있어 한 번에 펴지고, 필터에 맞거나 주소 `at` 이 가리키면
    저절로 열린다(`data-wd-fgroup`, web/rowfind.js). `n` 은 앞의 수에 안 든다."""
    if not n:
        return ""
    return (f'<details class="td-done td-old" id="td-{kind}-old" data-wd-fgroup data-keep-tab="td-{kind}-old"><summary>'
            f'{ui.icon("unfold_more")}<span>{ui.esc(name)} <span class="td-n num">{int(n)}</span> — {ui.esc(note)}</span>'
            f'<span class="td-chev">{ui.icon("expand_more")}</span></summary><div class="td-rows">{inner}</div></details>')


def _old_todos(token, folded, rule, now, known_ids):
    """접은 할 일 — 까닭마다 수를 말하고 새것이 먼저다."""
    import todos_model
    n_old = sum(1 for r in folded if r["fold"] == todos_model.FOLD_OLD)
    n_closed = len(folded) - n_old
    note = " · ".join(x for x in (f"닫힌 이슈 {n_closed}" if n_closed else "", f"{rule[0]}일 지남 {n_old}" if n_old else "") if x)
    return _fold_box("todo", "접은 할 일", len(folded), note,
                     _todo_rows(token, todos_model.group_todos(folded, newest=True), now, known_ids))


def _todo_section(token, rows, done, now, known_ids, old=""):
    """`rows` 는 앞에 선 행, `old` 는 접은 할 일 접이(`_old_todos`)."""
    inner, lead = _todo_rows(token, rows, now, known_ids), ""
    if rows:
        lead = rowpanel.hint(TODO_HINT_PHONE, TODO_HINT_DESK).replace('class="rp-hint"', 'class="rp-hint td-hint"', 1)
        # 행 꼬리와 같은 술어(같은 `known_ids`) — 있는 이슈 `#N` 링크만 든 줄은 행에서 링크가 서니 세지 않는다(리뷰 I4)
        n_np = sum(1 for r in rows if todo_text_parts(r.get("text") or "", known_ids)[1])
        if n_np:
            lead += (f'<p class="td-npl" title="{ui.esc(NO_PLACE_HEAD_TIP)}">'
                     f'{ui.esc(NO_PLACE_HEAD.format(n=n_np))}</p>')
    return _section("todo", len(rows), TODO_DESC, inner, old + _done_section(token, done), lead=lead)


def _own_section(rows, now, token=""):
    """「내가 할 일」(이슈 #20787) — 직접 맡은 일과 메모에서 고른 일. 끝 줄이 이슈 목록의 같은 이름 탭으로 잇는다(메모·한 줄 담기는 거기 있다)."""
    import todos_model
    if not rows:
        return ""
    foot = (f'<div class="td-gfoot"><span><a href="{ui.esc(ui.addr(todos_model.DIRECT_HREF))}">이슈의 「내가 할 일」 탭</a>'
            '에서 메모를 쓰고 새로 적는다</span></div>')
    return _section("own", len(rows), OWN_DESC, "".join(_mine_row(m, now, token, "own") for m in rows), foot)


def _mine_section(mine, now, token=""):
    if not mine["rows"]:
        return ""
    # 보류·맡길 거리는 0 이어도 선다(시안 index.html 접는 줄) — 「없다」도 그 묶음이 답하는 말이다. 맡길 거리 수는 위 조각이 와야 붙는다
    foot_html = (f'<div class="td-gfoot"><span>보류 <span class="num">{int(mine.get("hold_n") or 0)}</span>건 — '
                 f'<a href="{ui.base()}{HOLD_HREF}">이슈에서</a></span>'
                 f'<span><a data-give href="{ui.base()}/delegate">맡길 거리</a>(위 행 일부 포함)</span></div>')
    return _section("mine", len(mine["rows"]), MINE_DESC, "".join(_mine_row(m, now, token) for m in mine["rows"]), foot_html)


def _folded_links(folded):
    """접어 둠 링크 — 접은 할 일(이슈 #20787)·보류·맡길 거리·밀어 둔 결정(판단 13, 이슈 #20619). 보류와 맡길 거리의 수는 그 링크가 여는 화면과 같은 셈이다. 맡길 거리 수는
    작업 흐름을 모아야 알아서 링크만 세우고, 위 조각의 `data-give` 로 `web/todos.js` 가 수를 붙이거나 0 이면 링크를 걷는다.
    밀어 둔 결정 수는 답 기다림 행에 선 이슈의 것을 뺀 수라(`data-dfr`) 결정 화면의 「밀어 둔 결정」보다 작을 수 있다."""
    if not folded:
        return []
    out = []
    if folded.get("old_n"):
        # `data-old` — 「했다」로 접은 줄이 빠지면 `web/todos.js` 가 수를 줄인다. 누르면 접이를 펴고 그리로 간다
        out.append(f'<a data-old href="#td-todo-old" title="닫힌 이슈의 것과 오래된 것 — 누르면 편다">'
                   f'접은 할 일 <span class="num">{int(folded["old_n"])}</span></a>')
    if folded.get("hold_n"):
        out.append(f'<a href="{ui.base()}{HOLD_HREF}" title="만든 순의 보류 — 같은 수">'
                   f'보류 <span class="num">{int(folded["hold_n"])}</span></a>')
    out.append(f'<a data-give href="{ui.base()}/delegate" title="맡길 거리 화면 — 같은 수, 내 차례 행 일부 포함">맡길 거리</a>')
    deferred = folded.get("deferred") or []
    if deferred:
        # `data-dfr` — 위 조각이 답 기다림 행에 선 이슈의 결정을 뺀 목록(`data-dfr`)을 실으면 `web/todos.js` 가 이 링크의
        # 수·`?d=` 를 그것으로 줄이거나 링크를 걷는다(골격은 답 기다림 행을 모른다)
        out.append(f'<a data-dfr href="{ui.base()}/decisions?d={int(deferred[0]["id"])}" title="결정 화면 맨 아래 「밀어 둔 결정」 — 답 기다림 행에 선 이슈의 것은 뺀 수">'
                   f'밀어 둔 결정 <span class="num">{len(deferred)}</span></a>')
    return out


def band_html(counts, folded, find=""):
    """갈래 띠(판단 15·16·17) — `<div class="td-band" role="navigation">`. counts 는 갈래 → 수. 값이 None 이면 「세는 중」(세션 상태를 모름),
    `"failed"` 면 「못 읽음」, 키가 없으면 아직 안 온 갈래라 한 덩어리 「불러오는 중」(`data-pending`). 남은 갈래 칩
    (`href="#td-<갈래>"`)을 `todos_model.KINDS` 순으로 먼저, 0건 갈래는 「0건 …」 한 덩어리, 끝에 접어 둠 링크
    (folded: `todos_model.mine_issues` 의 `hold_n`·`deferred`, None 이면 없음)."""
    import todos_model
    lead, on, zero = [], [], []
    pending = [k for k in todos_model.KINDS if k not in counts]
    if pending:
        names = "·".join(todos_model.NAMES[k] for k in pending)
        lead.append(f'<li data-pending data-kinds="{" ".join(pending)}"><span class="td-unk">{_SPIN}'
                    f'{ui.esc(names)} 불러오는 중</span></li>')
    for k in todos_model.KINDS:
        if k not in counts:
            continue
        v, name = counts[k], ui.esc(todos_model.NAMES[k])
        if v is None:
            on.append(f'<li data-kind="{k}"><span class="td-unk" title="세션 상태를 모으는 중">'
                      f'{_kind_icon(k)}{name} 세는 중</span></li>')
        elif v == _FAILED:
            on.append(f'<li data-kind="{k}"><span class="td-unk" title="이 묶음을 읽지 못했다">'
                      f'{_kind_icon(k)}{name} 못 읽음</span></li>')
        elif v:
            label = f"{name} {int(v)}건 — 그 묶음으로"
            on.append(f'<li data-kind="{k}"><a class="td-chip" href="#td-{k}" aria-label="{label}" title="{label}">'
                      f'{_kind_icon(k)}<span class="td-lbl">{name}</span> <b class="num">{int(v)}</b></a></li>')
        else:
            zero.append(k)
    h = "".join(lead + on)
    if zero:
        sep = '<li class="td-sep" aria-hidden="true"></li>' if h else ""
        names = "·".join(todos_model.NAMES[k] for k in zero)
        h += (f'{sep}<li data-zero data-kinds="{" ".join(zero)}"><span class="td-zero" title="지금 없는 갈래">'
              f'0건 {ui.esc(names)}</span></li>')
    fold = _folded_links(folded)
    if fold:
        sep = '<li class="td-sep" aria-hidden="true"></li>' if h else ""
        h += f'{sep}<li data-folded><span class="td-fold">접어 둠 {" · ".join(fold)}</span></li>'
    # `<nav>` 가 아니다 — 셸 CSS 의 `nav` 규칙(하단 탭: fixed·데스크톱 display:none)과 `web/sheet.js` 의 하단 탭 잡기
    # (`querySelector('nav')`·`nav a[href]` 길게 누르기)가 이 띠를 하단 탭으로 잡는다(`docs_page` 의 돌아가기 줄과 같은 이유)
    # `data-k`(갈래 순서·이름·아이콘)와 `data-base`(골격이 센 수)는 `web/todos.js` 가 조각 수를 받아 띠를 다시 그릴 재료다 —
    # 이름·아이콘을 스크립트에 두 벌 적지 않는다. JSON 은 `ui.esc` 를 거쳐 홑따옴표 속성에 싣는다
    meta = json.dumps([[k, todos_model.NAMES[k], _KIND_ICON[k]] for k in todos_model.KINDS], ensure_ascii=False)
    base = json.dumps(counts, ensure_ascii=False)
    return (f'<div class="td-band" role="navigation" aria-label="갈래" data-k=\'{ui.esc(meta)}\''
            f' data-base=\'{ui.esc(base)}\'><ul>{h}</ul>{find}</div>')


def _empty_block(folded):
    """빈 화면(판단 20, 시안 12절 9) — 숨긴 채 골격에 둔다. 여덟 갈래가 모두 0이고 세션 상태가 `ok` 이고 두 조각을 다 읽었을
    때만 `web/todos.js` 가 편다(그 셋은 조각이 와야 안다). 접어 둔 것이 남으면 그 수와 링크를 문장에 잇는다(띠의 접어 둠과 같은
    링크). 다음 행동은 옛 「지금」 빈 카드와 같던 [맡길 거리 고르기] 하나."""
    import delegate_view
    import next_view
    fold = _folded_links(folded)
    tail = f"<span data-fold> 접어 둔 것은 남아 있다: {' · '.join(fold)}.</span>" if fold else ""     # `web/todos.js` 가 띠와 같이 고친다
    return (f'<div class="td-empty" hidden><p>지금 손댈 것이 없다 — 여덟 갈래 모두 0건이다.{tail}</p>'
            + next_view._link(delegate_view.PATH, "맡길 거리 고르기", ui.icon("outbox"),
                              "맡길 거리 화면에서 세션에 맡길 일을 고른다", filled=True)
            + "</div>")


def _frag(part, wait):
    """조각 자리 — 골격에는 「불러오는 중」 한 줄, `web/frag.js` 가 `/todos/next?part=…` 응답으로 갈아 끼운다."""
    src = ui.addr(f"{NEXT_PATH}?part={part}")
    return f'<div class="td-fw frag-wait" data-frag="{ui.esc(src)}"><p class="td-wait">{_SPIN}{ui.esc(wait)}</p></div>'


def render_page(token, now=None, q=""):
    """`/todos` 골격 — 갈래 띠 → 조각 위 자리 → 내가 할 일 묶음 → 리포트 할 일 묶음(접은 할 일·끝낸 할 일 접이 포함) → 조각 아래 자리 → 내 차례 이슈
    묶음. 골격 묶음 하나가 예외를 내면 그 묶음 자리에만 경고가 서고 나머지는 선다."""
    import todos_model
    now = now or datetime.datetime.now()
    counts, folded, old_n = {}, {}, 0
    conn = tracker.connect()
    try:
        try:
            own = todos_model.own_issues(conn)
            own_html, counts["own"] = _own_section(own, now, token), len(own)
        except Exception as e:  # noqa: BLE001 — 이 묶음만 경고로
            own_html, counts["own"] = _failed_section("own", e), _FAILED
        try:
            rule = todos_model.fold_rule(conn)
            rows, old = todos_model.split_todos(tracker.open_todos(conn), rule, now)
            rows, old_n = todos_model.group_todos(rows), len(old)
            refs = {int(m.group(2)) for r in rows + old for m in _REF_RE.finditer(ui.esc(r.get("text") or "")) if m.group(2)}
            known = tracker.issue_meta_map(conn, sorted(refs)) if refs else {}
            todo_html = _todo_section(token, rows, tracker.done_todos(conn, DONE_LIMIT), now, set(known),
                                      _old_todos(token, old, rule, now, set(known)))
            counts["todo"] = len(rows)
        except Exception as e:  # noqa: BLE001 — 이 묶음만 경고로(시안 12절 4)
            todo_html, counts["todo"], old_n = _failed_section("todo", e), _FAILED, 0
        try:
            mine = todos_model.mine_issues(conn)
            mine_html = _mine_section(mine, now, token)
            counts["mine"], folded = len(mine["rows"]), {**mine, "old_n": old_n}
        except Exception as e:  # noqa: BLE001
            mine_html, counts["mine"] = _failed_section("mine", e), _FAILED
            folded = {"old_n": old_n} if old_n else None
    finally:
        conn.close()
    body = (f'<style>{ui.TODOS_CSS}</style><div class="td" data-wd-rows>'
            f'<p class="td-at">{now.strftime("%H:%M")} 기준 · <a href="{ui.base()}/todos">새로 읽기</a></p>'
            + band_html(counts, folded, find=ui.row_find_bar("사유·이슈 번호·제목", "할 일", q=q))
            + _empty_block(folded)
            + _frag("top", "답 기다림·머지 실패·멈춤·계정 불러오는 중…")
            + own_html + todo_html
            + _frag("rep", "안 본 리포트 불러오는 중…")
            + mine_html + ui.filter_zero("할 일이", q) + "</div>")
    # 손짓·유예 — 밀기 엔진이 먼저(쓰는 쪽이 읽자마자 `esqSwipe` 를 쓴다), 행 ⋯ 메뉴 닫기는 rowmenu.js
    scripts = (ui.ROWFIND_SCRIPTS + f"<script>{ui.ROWMENU_JS}</script><script>{ui.SWIPE_JS}</script><script>{ui.ROWPANEL_JS}</script>"
               f"<script>{ui.TODOS_JS}</script>")
    return ui.page("할 일", body + scripts, active="/todos", fresh="perms", acts=(ui.FIND_ACT,))


# ── 조각 `GET /todos/next?part=top|rep`(이슈 #2145) — 다섯 갈래(답 기다림·머지 실패·멈춤·계정·안 본 리포트)와 머지 큐
# 정지 행. 재료와 판정은 옛 「지금」 카드와 같던 `next_action.collect` → `card` 다(판단 4). 행은 `hub_row` 로 그리고 단추·메뉴·
# 글은 `next_view`·`now_view` 함수를 부른다 — 알림함 묶음 머리 행 HTML(`next_view.row_html`)은 건드리지 않는다
# (시안 12절 1). 옛 「지금」 카드(`render_card`)는 #2349 에서 손댈 것 절(`now_list`)로 바뀌며 지웠다.

PARTS = ("top", "rep")              # 위 자리(답 기다림·머지 실패·멈춤·계정) · 아래 자리(안 본 리포트)
FRAG_REUSE_S = 2                    # 두 자리가 한 번 모은 재료를 나눠 쓰는 창(시안 12절 2)
# 보는 사람 → (monotonic, 재료) — 2초 안이면 다시 모으지 않고, 읽기 실패 때는 `next_view.LAST_TTL_S` 까지 다시 낸다.
_FRAG = {}
# 묶음 머리 설명 — 답 기다림·안 본 리포트는 시안 index.html 글, 머지 실패·멈춤·계정은 시안에 행이 없어 같은 꼴로 지었다
_DESC = {"ask": "세션 물음·권한 요청·결정 — 답해야 세션이 간다",
         "fail": "머지 게이트에서 떨어진 요청 — 오래된 실패 먼저",
         "stall": "띄우거나 닫아야 넘어가는 이슈 — 최근에 멈춘 것 먼저",
         "acct": "다시 로그인해야 하는 Claude 계정",
         "rep": "최근 24시간 리포트 가운데 그 뒤로 이슈를 안 연 것 — 새것 먼저"}
# 멈춤 행 앞머리 — 멈춘 모양(`flow` 의 `stall` 칸) 낱말. 목록 밖(세션 없이 진행 등)은 「멈춤」
_STALL_WORD = {"cut": "끊긴 회차", "next": "회차 끝남", "stopped": "세움"}
# 멈춤 행 시간 칸 title 앞말 — 기준 시각 `stall_at` 은 마지막 세션이거나, 세션 기록이 없으면 이슈 마지막 변경이다
_STALL_SINCE = {"round": "마지막 세션", "issue": "이슈 마지막 변경", "turn": "내 차례가 된 때"}
_HALT_NOTE = "정지가 풀려야 뒤 요청이 돈다 — 풀기는 머지 큐 화면"
_GIVEUP = "세션 상태를 못 읽었다 — 답 기다림·멈춤은 지금 모른다"


def _frag_src(part):
    return ui.addr(f"{NEXT_PATH}?part={part}")


def _gather(kw, now):
    """조각 재료 하나 — `next_action.card` 결과 · 정지 저장소 이름들 · 밀어 둔 결정 · 맡길 거리에 선 이슈(`give`, 못 셌으면 None).
    연결 하나로 모은다. `give` 의 세션 경계는 방금 모은 흐름의 것이다(이슈 #20619)."""
    import delegate_model
    import next_action
    import recent
    import todos_model
    conn = tracker.connect()
    try:
        facts = next_action.collect(conn, now=now, **kw)
        card = next_action.card(facts)
        halted = list(recent.merge_signal(conn)[1])
        deferred = todos_model.deferred_decisions(conn)
        # 닫힌 이슈의 안 본 리포트도 같은 규칙으로 접는다(이슈 #20787) — 수는 앞에 선 것만이다
        rule, at, rep = todos_model.fold_rule(conn), now or facts["at"], card["rows"]["rep"]
        rep_old = [d for d in rep if todos_model.closed_fold(d["hit"].get("state"), d["hit"].get("done_at"), rule, at)]
        card["rows"]["rep"] = [d for d in rep if d not in rep_old]
        card["counts"]["rep"] = len(card["rows"]["rep"])
        try:
            give = sorted(delegate_model.shown_ids(conn, now_of=facts.get("now_of") or {}))
        except Exception:  # noqa: BLE001 — 수 하나 때문에 다섯 갈래가 죽으면 안 된다
            give = None
    finally:
        conn.close()
    return {"card": card, "halted": halted, "deferred": deferred, "give": give, "rep_old": rep_old}


def _stamp_at(at):
    return at.strftime("%m-%d %H:%M") if at is not None else ""


def _issue_dd(iid, title, closed=False):
    return (f'<a href="{ui.base()}/issues/{int(iid)}{_ISSUE_BACK}">#{int(iid)} {ui.esc(title or "")}</a>'
            + (" (닫힘)" if closed else ""))


def _also_dd(d):
    also = d.get("also") or []
    return f'<dt>그 밖에</dt><dd>{ui.esc(" · ".join(also))}</dd>' if also else ""


def _iss_title(h):
    return (h.get("title") or "") + (" (닫힘)" if h.get("closed") else "")


def _ask_row(d, token, at):
    """답 기다림 — 앞머리는 물은 말 「…」, 없으면 상태 낱말(판단 25). 권한 요청은 앞머리가 늘 「권한 요청」이고 명령 한 줄이 뒤를
    잇는다 — 명령만 서면 무엇을 하라는 줄인지 안 읽힌다(이슈 #20020). 주 동작은 옛 「지금」 카드와 같던 [답하기]·[승인 화면]·[열기]."""
    import flow
    import next_view
    import todos_model
    h, iid = d["hit"], d.get("iid")
    q = (h.get("q") or "").strip()
    bg8 = h.get("bg8") or ""
    main, sec = next_view._main_action(d, token=token, back=flow.TODOS_BACK)
    menu = next_view._menu(next_view._open_item(iid)) if iid is not None else ""
    wait_min = h.get("wait_min")
    wait = todos_model.wait_text(wait_min)
    since = at - datetime.timedelta(minutes=wait_min) if (at is not None and wait_min is not None) else None
    wait_title = f"물음이 선 때 {_stamp_at(since)}" if since is not None else ""
    state = " · ".join(x for x in (h.get("word") or "", wait, f"세션 {bg8}" if bg8 else "") if x)
    detail = (f'<dl><dt>물은 말</dt><dd>{ui.esc(q or "—")}</dd><dt>상태</dt><dd>{ui.esc(state)}</dd>' + _also_dd(d)
              + (f'<dt>이슈</dt><dd>{_issue_dd(iid, h.get("title"))}</dd>' if iid is not None else "") + '</dl>')
    iss = "" if iid is not None or not bg8 else f'<a href="{ui.addr(ui.esc(f"/sessions?s={bg8}"))}">{ui.esc(bg8)}</a>'
    lead, text = f"「{q}」" if q else (h.get("word") or ""), ui.esc(h.get("title") or bg8)
    if (h.get("row") or {}).get("kind") == "perm":
        lead, text = h["word"], (f"<code>{ui.esc(q)}</code> " if q else "") + text
    return hub_row(kind="ask", key=f"ask-{iid}" if iid is not None else f"ask-{bg8}", lead=lead, text_html=text,
                   iid=iid, wait=wait, wait_title=wait_title, main_html=main, sec_html=sec, menu_html=menu,
                   detail_html=detail, title=_iss_title(h), iss_html=iss)


def _fail_row(d, token, at):
    """머지 실패 — 「머지 게이트 실패」 + 실패 글 첫 줄. [재시도]·[로그]·⋯ 내리기는 지금 카드와 같은 폼(돌아올 곳만 /todos)."""
    import flow
    import next_view
    import now_view
    h, iid = d["hit"], d.get("iid")
    main, sec = next_view._main_action(d, token=token, back=flow.TODOS_BACK)
    items = now_view._form(f'/merge/{h["rid"]}/dismiss', token, (("back", flow.TODOS_BACK),),
                           "내리기", ui.icon("delete_outline"), cls="mi")
    if iid is not None:
        items += next_view._open_item(iid, go=True)   # 폰 누름은 이슈로(#20169) — 주 동작이 재시도 폼이다
    first = ((h.get("detail") or "").splitlines() or [""])[0]
    wait, wait_title = _wait(h.get("at"), at, "실패한 때")
    detail = (f'<dl><dt>머지</dt><dd>{next_view._fail_line(h)}</dd>'
              f'<dt>실패</dt><dd>{ui.esc(" · ".join(x for x in (_stamp(h.get("at")), h.get("detail")) if x) or "—")}</dd>'
              + _also_dd(d) + '</dl>')
    return hub_row(kind="fail", key=f"fail-{iid}" if iid is not None else f'fail-r{int(h["rid"])}',
                   lead="머지 게이트 실패", text_html=ui.esc(first), iid=iid, wait=wait, wait_title=wait_title,
                   main_html=main, sec_html=sec, menu_html=next_view._menu(items), detail_html=detail,
                   title=_iss_title(h))


def _halt_row(halted):
    """머지 큐 정지(시안 12절 표) — 머지 실패 묶음 맨 위. 이슈·시간 칸은 비고, 수에는 넣지 않는다."""
    import next_view
    main = next_view._link("/merge", "머지 큐", ui.icon("open_in_new"), "머지 큐 화면을 연다 — 정지는 거기서 푼다",
                           main=True)
    return hub_row(kind="fail", key="halt", lead="머지 큐 정지", text_html=ui.esc(" · ".join(halted)), iid=None,
                   wait="", wait_title="", main_html=main, detail_html=f"<p>{ui.esc(_HALT_NOTE)}</p>")


def _back_todos(fields):
    """`now_view._stall_secondary` 의 폼 칸에서 돌아올 곳만 이 화면으로 — 이슈 폼은 경로 `back`(`issues.safe_back`)이다."""
    return tuple((k, "/todos" if k == "back" else v) for k, v in fields)


def _stall_row(d, token):
    """멈춤 — [다시 띄우기]와 보조(대기로·보관·닫기)는 지금 카드와 같은 폼, 돌아올 곳만 /todos. 왼쪽 밀기는 보조 첫 폼."""
    import chain_state
    import flow
    import next_view
    import now_view
    import todos_model
    h, iid = d["hit"], d.get("iid")
    r = h["row"]
    main = next_view._stall_main(r, token, back=flow.TODOS_BACK, sw=True)
    secs = now_view._stall_secondary(r, token)
    left = now_view.stall_left(r, secs)
    sec = "".join(now_view._form(href, token, _back_todos(fields), label, ic, cls="btn sm ghost nx-b sec",
                                 attrs=ui.tip(tip), sw=left if i == 0 else "")
                  for i, (label, ic, href, fields, tip) in enumerate(secs))
    stamp = _stamp(r.get("stall_at"))
    src = r.get("stall_src") if r.get("stall_src") in _STALL_SINCE else "round"     # 기준 시각의 출처(`now_model.partition`)
    detail = f'<p>{now_view._stall_meta(r)}</p>' + (f'<dl>{_also_dd(d)}</dl>' if d.get("also") else "")
    return hub_row(kind="stall", key=f"stall-{iid}", lead=(r.get("turn") or {}).get("word") or
                   (chain_state.LAUNCH_WORD if r.get("ran") else _STALL_WORD.get(r.get("stall"), "멈춤")),
                   text_html=ui.esc(h.get("title") or r.get("title") or ""), iid=iid,
                   wait=todos_model.wait_text(r.get("stall_min")), wait_title=f"{_STALL_SINCE[src]} {stamp}" if stamp else "",
                   main_html=main, sec_html=sec,
                   # 주 동작이 「다시 띄우기」 폼이면 폰 누름은 이슈로 간다(이슈 #20169). 링크면(열기·발사 폼 자리) 그 링크가 도착지다
                   menu_html=next_view._menu(next_view._open_item(iid, go=next_view._stall_resumes(r))),
                   detail_html=detail, swipe_l=left, swipe_r="resume" if next_view._stall_resumes(r) else "",
                   title=_iss_title(h))


def _acct_row(d, token):
    import flow
    import next_view
    h = d["hit"]
    main, _sec = next_view._main_action(d, token=token, back=flow.TODOS_BACK)
    return hub_row(kind="acct", key=f'acct-{h.get("name") or ""}', lead="재로그인 필요",
                   text_html=ui.esc(h.get("name") or ""), iid=None, wait="", wait_title="", main_html=main,
                   detail_html="<p>다시 로그인하는 명령은 계정 화면에 있다</p>")


def _rep_row(d, token, at):
    """안 본 리포트 — 리포트 제목 + 판정, [봤음](밀기 `seen`) [리포트 열기](판단 11)."""
    import flow
    import next_view
    h, iid = d["hit"], d.get("iid")
    main, sec = next_view._main_action(d, token=token, back=flow.TODOS_BACK)
    wait, wait_title = _wait(h.get("at"), at, "리포트가 올라온 때")
    detail = (f'<dl><dt>판정</dt><dd>{ui.esc(h.get("verdict") or "—")}</dd>' + _also_dd(d)
              + f'<dt>이슈</dt><dd>{_issue_dd(iid, h.get("title"), h.get("closed"))}</dd></dl>')
    return hub_row(kind="rep", key=f"rep-{iid}", lead=h.get("rtitle") or "", text_html=ui.esc(h.get("verdict") or ""),
                   iid=iid, wait=wait, wait_title=wait_title, main_html=main, sec_html=sec, detail_html=detail,
                   swipe_l="seen", title=_iss_title(h))


def _deferred_foot(deferred):
    """답 기다림 묶음 끝 줄 — 밀어 둔 결정은 수에 넣지 않고 여기와 접어 둠에만(판단 14)."""
    if not deferred:
        return ""
    first = deferred[0]
    one = f'(#{int(first["iid"])} 「{ui.esc(first.get("title") or "")}」)' if len(deferred) == 1 else ""
    return (f'<div class="td-gfoot"><span>밀어 둔 결정 <span class="num">{len(deferred)}</span>건{one} — 수에 넣지 않는다 · '
            f'<a href="{ui.base()}/decisions?d={int(first["id"])}">결정에서</a></span></div>')


def _frag_stale_band(at, err):
    """읽기 실패 띠 — 다섯 갈래가 마지막으로 읽은 값이라고 말한다(시안 12절 4). 위 자리에만 선다."""
    when = at.strftime("%H:%M") if at is not None else "마지막으로"
    text = (f"답 기다림·머지 실패·멈춤·계정·안 본 리포트를 새로 읽지 못했다. 그 다섯은 {when} 에 읽은 값이다"
            " — 몇 초 뒤 다시 읽는다.")
    return (f'<div class="nx-stale" role="alert"><span class="nx-ic k-fail">{ui.icon("warning")}</span><p>'
            f'{ui.esc(text)} <a href="{ui.base()}/todos">지금 다시 읽기</a> '
            f'<span class="meta" title="{ui.esc(err or "")}">(자세히)</span></p></div>')


def _counted(c, k):
    n = c["counts"].get(k)
    return len(c["rows"][k]) if n is None else int(n)


def _kind_section(k, c, inner_rows, *, n_text=None, foot="", lead_rows=""):
    """조각 갈래 묶음 하나 — 그 갈래 수가 그린 행보다 많으면(이슈의 행이 앞 갈래에 섰다 — 머지 실패 수는 실패가 걸린 이슈를
    다 센다) 묶음 머리를 세우고 남은 수를 한 줄로 말한다. 띠 칩 `#td-<갈래>` 가 갈 곳이 없으면 안 된다(룰링 R10).
    수도 행도(앞머리 행 `lead_rows` 포함) 없으면 빈 글."""
    n = _counted(c, k)
    drawn = len(c["rows"][k])
    if not (n or drawn or lead_rows):
        return ""
    rest = n - drawn
    elsewhere = (f'<div class="td-gfoot"><span>이 {rest}건은 앞 갈래 행에 함께 있다 — 그 행의 「그 밖에」를 보라'
                 '</span></div>') if rest > 0 else ""
    return _section(k, n if n_text is None else n_text, _DESC[k], lead_rows + inner_rows, elsewhere + foot)


def _draw_top(m, token, stale_err):
    c = m["card"]
    rows, at, sess = c["rows"], c.get("at"), c.get("sess") or "ok"
    out = _frag_stale_band(at, stale_err) if stale_err is not None else ""
    if sess != "ok":
        # 모으는 중이든 못 읽었든 다시 받는다(`data-refetch`, 시안 12절 3) — 끝내 못 받으면 frag.js 가 `data-giveup` 글로 바꾼다
        say = ("세션 상태를 모으는 중 — 답 기다림·멈춤은 몇 초 뒤 이 자리에 선다" if sess == "pending"
               else f"{_GIVEUP} — 몇 초 뒤 다시 읽는다")
        line = f'<div class="td-wait" data-giveup="{ui.esc(_GIVEUP)}">{_SPIN}{ui.esc(say)}</div>'
        out += _section("ask", "세는 중", _DESC["ask"], "", line)
    else:
        out += _kind_section("ask", c, "".join(_ask_row(d, token, at) for d in rows["ask"]),
                             foot=_deferred_foot(_deferred_left(m)) if rows["ask"] else "")
    halted = m.get("halted") or []
    n_fail = _counted(c, "fail")
    out += _kind_section("fail", c, "".join(_fail_row(d, token, at) for d in rows["fail"]),
                         n_text=f"{n_fail} · 정지" if halted else None, lead_rows=_halt_row(halted) if halted else "")
    out += _kind_section("stall", c, "".join(_stall_row(d, token) for d in rows["stall"]))
    out += _kind_section("acct", c, "".join(_acct_row(d, token) for d in rows["acct"]))
    return out


def _deferred_left(m):
    """끝 줄·접어 둠에 남길 밀어 둔 결정 — 답 기다림 행에 선 이슈의 것은 뺀다(`todos_model.deferred_outside`)."""
    import todos_model
    asked = {d["iid"] for d in m["card"]["rows"]["ask"] if d.get("iid") is not None}
    return todos_model.deferred_outside(m["deferred"], asked)


def _draw(part, m, token, stale_err=None):
    c = m["card"]
    src = _frag_src(part)
    attrs = f' data-part="{part}" data-src="{ui.esc(src)}"'
    if part == "top":
        attrs += f" data-counts='{json.dumps(c['counts'])}'"          # 수와 null 뿐이라 홑따옴표 안에서 안전하다
        # 접어 둠 「밀어 둔 결정」이 남길 결정 id(밀어 둔 순) — 끝 줄과 같은 목록, 정수뿐이라 홑따옴표 안에서 안전하다
        attrs += f" data-dfr='{json.dumps([int(d['id']) for d in _deferred_left(m)])}'"
        if m.get("give") is not None:
            attrs += f" data-give='{json.dumps(m['give'])}'"         # 맡길 거리에 선 이슈 — 접어 둠·끝 줄의 수와 판정할 차례 행의 단추
        if m.get("halted"):
            attrs += f' data-halt="{ui.esc(" · ".join(m["halted"]))}"'
        body = _draw_top(m, token, stale_err)
        again = stale_err is not None or (c.get("sess") or "ok") != "ok"
    else:
        old = m.get("rep_old") or []
        box = _fold_box("rep", "접은 리포트", len(old), "닫힌 이슈의 것", "".join(_rep_row(d, token, c.get("at")) for d in old))
        inner = "".join(_rep_row(d, token, c.get("at")) for d in c["rows"]["rep"])
        body = _kind_section("rep", c, inner, foot=box) or (_section("rep", 0, _DESC["rep"], "", box) if box else "")
        again = stale_err is not None
    if again:
        attrs += f' data-refetch="{ui.esc(src)}"'
    return f'<div class="td-frag"{attrs}>{body}</div>'


_FRAG_LOCKS = {}                    # 보는 사람 → 잠금 — 두 자리가 동시에 와도 한 번만 모은다(콘솔은 스레드 서버)
_FRAG_LOCKS_GUARD = threading.Lock()


def _viewer_lock(viewer):
    with _FRAG_LOCKS_GUARD:
        return _FRAG_LOCKS.setdefault(viewer, threading.Lock())


def _material(kw, viewer, now):
    """(재료, 읽기 실패 글 또는 None, 예외 또는 None) — 보는 사람 잠금 안에서 캐시를 다시 보고, 낡았으면 모은다.
    실패는 캐시하지 않는다. 마지막 값이 15분 안이면 그것을 실패 글과 함께 돌려주고, 아니면 재료가 None 이다."""
    import next_view
    with _viewer_lock(viewer):
        last = _FRAG.get(viewer)
        if last is not None and time.monotonic() - last[0] <= FRAG_REUSE_S:
            return last[1], None, None
        try:
            m = _gather(kw, now)
        except Exception as e:                              # noqa: BLE001 — 조각 뿌리는 선다
            err = f"{type(e).__name__}: {e}"
            if last is not None and time.monotonic() - last[0] <= next_view.LAST_TTL_S:
                return last[1], err, e
            return None, err, e
        _FRAG[viewer] = (time.monotonic(), m)
        return m, None, None


def render_fragment(token, *, part, now=None):
    """`GET /todos/next?part=top|rep` — 위 자리(답 기다림·머지 실패(정지 행 먼저)·멈춤·계정, 뿌리에 `data-counts`)나
    아래 자리(안 본 리포트). 0건 묶음은 그리지 않는다. 세션 상태가 `ok` 가 아니면 「세는 중」과 `data-refetch`.

    재료는 보는 사람별로 2초 동안 재사용한다(두 자리가 한 번 모은 것을 나눠 쓴다 — 동시에 와도 잠금으로 한 번). 모으기가
    실패하면 그 사람의 마지막 재료가 15분(`next_view.LAST_TTL_S`) 안일 때 그것을 경고 띠(위 자리)와 `data-refetch` 로
    다시 내고, 아니면 `ui.alert` 와 `data-refetch` 만 낸다."""
    import next_view
    part = part if part in PARTS else "top"
    kw = next_view.flow_viewer()
    m, err, exc = _material(kw, kw.get("viewer"), now)
    if m is not None:
        return _draw(part, m, token, stale_err=err)
    import sqlite3
    why = "관제소 DB 가 잠깐 잠겼다" if isinstance(exc, sqlite3.OperationalError) else "다섯 갈래를 모으다 실패했다"
    title = "다섯 갈래를 읽지 못했다" if part == "top" else "안 본 리포트를 읽지 못했다"
    src = ui.esc(_frag_src(part))
    return (f'<div class="td-frag" data-part="{part}" data-src="{src}" data-refetch="{src}">'
            + ui.alert(title, err, why + " — 몇 초 뒤 다시 읽는다") + "</div>")


def _ids(form):
    """폼의 `id` 들 중 숫자인 것만 — 여러 건을 한 번에 받는다(같은 이슈 할 일 「모두 했다」). 숫자가 아닌 것은 건너뛴다."""
    out = []
    for raw in form.get("id") or []:
        raw = (raw or "").strip()
        if raw.isascii() and raw.isdecimal():
            out.append(int(raw))
    return out


def _reply(form):
    """동작 뒤 응답 — `fmt=json` 이면 JSON(유예 전송이 리다이렉트를 따라가지 않게, loc 없음), 아니면 목록으로 돌린다."""
    if (form.get("fmt") or [""])[0] == "json":
        return 200, '{"ok": true}', None
    return 200, "", "/todos"


def handle_done(form):
    """「했다」 → (code, body, 돌아갈 곳). `id` 가 여럿이면 모두 끝낸다. 숫자가 아닌 것은 아무것도 안 바꾸고 건너뛴다.
    `fmt=json` 이면 돌아갈 곳 없이 JSON 한 줄."""
    ids = _ids(form)
    if ids:
        conn = tracker.connect()
        try:
            user = auth.acting_user()
            for tid in ids:
                tracker.todo_done(conn, tid, user)
        finally:
            conn.close()
    return _reply(form)


def handle_undone(form):
    """「되살리기」 → `handle_done` 과 같은 꼴. 안 끝낸 행·없는 id 는 아무것도 안 바꾸고 오류 없이 돌려보낸다."""
    ids = _ids(form)
    if ids:
        conn = tracker.connect()
        try:
            for tid in ids:
                tracker.todo_undone(conn, tid)
        finally:
            conn.close()
    return _reply(form)
