"""issue_report_view — 결과 리포트의 화면 몫(이슈 #2294 판 B 3.1, 조정자 판단 F3).

`issue_report` 에서 옮겼다. 저장 몫(`save`·`save_with_bundle`·`read`·`read_asset`·`delete`·`pack_upload`·
`unpack_upload`·`extract_verdict`·`extract_next`·상수)은 그 모듈에 남고, 화면(`ui`)과 요건 관문을 쓰는 것 —
열람 바·형제 안내·카드·행, 열람 헤더, 묶음 주소, 업로드 라우트(`handle_upload`)와 요건 관문(`requirement_gate`) —
만 여기 둔다. 팀 서버(`server/`)는 저장 몫만 import 하고 이 모듈은 건너서도 싣지 않는다
(`tests/test_server_boundary.py`).

옮긴 함수는 저장 몫을 `issue_report.<이름>` 으로 부른다 — 시험이 그 모듈의 함수를 갈아 끼우면 여기도 따라간다."""
import html
import re
import sqlite3
import sys
import urllib.parse

import boxreport
import issue_report
import requirement
import tracker
import ui
from config import OPS_SVC_BASE


def body(conn, iid, rid):
    """화면이 연 리포트의 본문 바이트, 없으면 None — `issue_report.read` 에 팀 서버 받기를 더한 것(이슈 #20129). 닫힌 지 30일이
    넘은 팀 이슈의 리포트는 메타만 와 있다(`teamapply.apply_report_meta`, `lazy`) — 처음 열 때 받는다
    (`tracker.fetch_team_blob`, 끊김 동안은 기다리지 않는다). 못 받아도 줄은 남아 다시 열면 다시 받는다."""
    data = issue_report.read(conn, iid, rid)
    if data is not None or tracker.get_report(conn, iid, rid) is None \
            or not tracker.fetch_team_blob(conn, "report", iid, rid, issue_report.path_for(iid, rid)):
        return data
    return issue_report.read(conn, iid, rid)


def report_view_headers(nonce):
    """리포트 **열람** 응답 헤더(이슈 #1132) — `REPORT_CSP` 에 nonce 하나만 연다. 열람 창에 얹는
    화면 마킹(`ui.mark_float`)과 여기서 묻기(`ui.ask_float`)의 스크립트가 그 nonce 를 들고, 리포트 본문의 스크립트는 nonce 를 몰라
    계속 막힌다. `connect-src 'self'` 는 마킹의 담기·알약(`/inbox/mark`)과 묻기(`/here/…`) 몫이다.
    **script-src 에 'unsafe-inline'·'self' 를 넣지 마라** — 본문이 콘솔 토큰을 긁는 길이 다시 열린다.
    내려받기(`?dl=1`)는 저장본 그대로라 스크립트가 없고 `REPORT_VIEW_HEADERS` 를 그대로 쓴다."""
    # base-uri 'none' — 본문의 `<base href>` 가 마킹의 상대 주소(/inbox/…)를 딴 데로 돌리지 못하게. 저장 리포트
    # 1034건에 `<base` 는 0건이라(2026-10-16 실측) 본문 링크가 깨질 일이 없다.
    # img-src 에 blob: 만 더한다(이슈 #20442) — 팀원 마킹 목록의 작은 그림은 받아서 blob: 로 보인다. 'self' 를 열면 본문이 콘솔 주소의 그림을 부른다.
    # 같은 이름의 지시가 둘이면 앞의 것만 살아 뒤에 덧붙이지 않고 바꾼다.
    base = issue_report.REPORT_CSP.replace("img-src data:", "img-src data: blob:")
    csp = f"{base}; script-src 'nonce-{nonce}'; connect-src 'self'; base-uri 'none'"
    return (("X-Content-Type-Options", "nosniff"),
            ("Content-Security-Policy", csp))

def asset_url(iid, rid, rel=""):
    """묶음 파일 주소(콘솔 접두 포함). 경로 조각은 percent-encode 한다."""
    return (f"{ui.base()}/issues/{int(iid)}/report/{int(rid)}/a/"
            + urllib.parse.quote(rel))


def with_bundle_links(iid, rid, data):
    """열람 응답에서 `href="bundle:<경로>"` 를 묶음 주소로 바꾼다. 저장본은 그대로다
    (`?dl=1` 로 받은 파일엔 `bundle:` 가 남는다 — 관제소 밖에서는 묶음이 없다)."""
    if b'href="bundle:' not in data:
        return data
    base = asset_url(iid, rid).encode("utf-8")
    return issue_report._BUNDLE_HREF.sub(
        lambda m: b'href="' + base + urllib.parse.quote(
            html.unescape(m.group(1).decode("utf-8", "replace"))).encode() + b'"',
        data)


# 옛 리포트의 「어디서 보나」 줄(이슈 #20826) — 독립 확인자에게 준 글(`where`)이 그대로 실렸다: 작업하는 동안만 뜬 사본의
# 주소와 인증서·캡처 지시다. 2026-12-16~30 의 리포트 479장 가운데 262장이 이랬다. 새 리포트는 사용자 자리(`place`)만 싣는다.
_WHERE_LINE = re.compile('(<span class="pv-kind">([^<]*?) · 어디서 보나: )(.*?)(</span>)'.encode(), re.DOTALL)
_A_WHOLE = re.compile(issue_report.A_OPEN.pattern + rb'(.*?)</a>', re.IGNORECASE | re.DOTALL)
# 메뉴 모집단(`ui.factory_names`)에 없는 하위 화면의 이름
_SUB_SCREENS = {"/settings/menu": "내 메뉴", "/infra/pc": "PC 현황", "/infra/claude": "계정", "/search": "검색"}


_ISSUE_PLACE = re.compile(r"/issues/(\d{1,9})(/talk|/around)?")
_PLACE_TAIL = {"/talk": " 대화", "/around": " 둘레"}


def _seed_no(n):
    """시험 사본이 지어 쓰는 이슈 번호인가 — 새 DB 의 첫 번호들과 개인 번호대(20001~)의 첫 열이다. 운영에 같은 번호가 있어도
    딴 이슈다. 2026-12-30 에 옛 리포트의 이슈 주소 593개를 세어 보니 그 밖의 번호는 운영 DB 사본에서 연 진짜 이슈였다."""
    return n < 1000 or 20000 < n <= 20010


def _open_place(iid, url, names, known):
    """사본의 주소 → 운영 관제소의 같은 자리 `(경로, 이름)`, 없으면 None. 질의는 사본의 시험 자료라 버리고 설정 카드(`#sec-…`)만
    잇는다. 이슈 번호는 이 리포트의 것이거나, 운영에 있고(`known`) 시험이 지어 쓰는 번호가 아닐 때만 잇는다."""
    p = urllib.parse.urlsplit(url)
    path = p.path.rstrip("/")
    if m := _ISSUE_PLACE.fullmatch(path):
        n = int(m[1])
        if n != int(iid) and (_seed_no(n) or not known(n)):
            return None
        return path, f"#{n}" + _PLACE_TAIL.get(m[2], "")
    if path not in names:
        return None
    frag = f"#{p.fragment}" if path == "/settings" and re.fullmatch(r"sec-[a-z0-9-]+", p.fragment) else ""
    return path + frag, ui.screen_name(path, names[path])


def with_open_links(iid, data, known=lambda n: False):
    """열람 응답에서 「내 PC」 주소로 가는 링크를 고친다(이슈 #20826). 저장본은 그대로다.

    「어디서 보나」 줄은 통째로 바꾼다 — 운영에 같은 화면이 있으면 그 링크로, 없으면 증거로 본다는 글로. 그 밖의 자리에 남은
    링크는 글자로 푼다. 그런 링크가 없는 리포트는 바이트까지 그대로다. `known(번호)` 는 그 이슈가 운영에 있나다."""
    if not issue_report.loop_links(data):
        return data
    names = {**_SUB_SCREENS, **ui.factory_names()}

    def line(m):
        urls = issue_report.loop_links(m[3])
        if not urls:
            return m[0]
        see = "캡처" if m[2].decode("utf-8", "replace") in ("화면", "고객 가이드") else "증거"
        got = dict.fromkeys(x for u in urls if (x := _open_place(iid, u, names, known)))
        if got:
            links = ", ".join(f'<a href="{ui.url(path)}">{ui.esc(name)}</a>' for path, name in got)
            text = f"관제소 {links}. 확인은 시험 자리에서 했으니 그때 장면은 아래 {see}로 본다"
        else:
            text = f"확인하는 동안만 띄운 시험 자리라 지금은 열 수 없다. 아래 {see}로 본다"
        return m[1] + text.encode("utf-8") + m[4]
    data = _WHERE_LINE.sub(line, data)
    return _A_WHOLE.sub(lambda m: m[3] if issue_report.loop_url(m[2]) else m[0], data)

# 거절 이유 한 조각의 글자 수 — 거절문 전체가 300자 안이어야 CLI 의 `body[:300]` 에서 안 잘린다.
_GATE_WHY_CHARS = 90


def requirement_gate(row, files, commit, no_change, had_check=False):
    """요건 리포트 관문 → `(거절문, 저장할 커밋, 저장할 이유)`. 거절문이 비면 통과다(설계 6.7).

    이슈가 어느 요건에도 안 속하면 지금과 똑같이 통과한다(둘 다 빈 값으로 저장). 요건 이슈는 셋 중 하나로 지난다.
    ① 그 이슈에 점검이 있었고(`had_check` — `handle_upload` 가 `requirement.check_rounds` 로 재서 넘긴다) `commit` 이
    커밋 해시면 커밋을 저장한다. ② 묶음 뿌리의 `CHECK_FILE` 이 형식에 맞고 `commit` 이 커밋 해시면 커밋을 저장한다 —
    배포 전에 뜬 세션이 옛 절차로 올리는 길이라 남긴다(지우면 그 세션의 업로드가 거절된다). ③ 비지 않은 이유가 있으면
    이유를 저장한다. 셋 다 아니면 한 줄 거절문을 낸다 — 점검이 있었으면 커밋 문제, 없었으면 `req-check record` 를
    먼저 안내한다. 둘 다 `--no-visible-change` 길을 함께 적는다."""
    rid = requirement.req_of(row)
    if rid is None:
        return "", "", ""
    commit = commit or ""
    check = (files or {}).get(requirement.CHECK_FILE)
    check_why = (requirement.check_result(check) if check is not None
                 else "이 이슈에 받는 사람 점검 기록이 없다")
    checked = had_check or (check is not None and not check_why)
    if checked:
        if issue_report.COMMIT_RE.fullmatch(commit):
            return "", commit, ""
        why = (f"--commit {commit[:20]!r} 이 커밋 해시(16진 소문자 7~40자)가 아니다" if commit
               else "--commit 이 없다")
    else:
        why = check_why
    reason = " ".join((no_change or "").split())
    if reason:
        return "", "", reason
    why = why if len(why) <= _GATE_WHY_CHARS else why[:_GATE_WHY_CHARS - 1] + "…"
    iid = int(row["id"])
    skip = f" · 보이는 변화가 없으면 issue-report {iid} <파일> --no-visible-change \"<이유>\""
    if checked:
        return (f"요건 #{rid} 의 리포트라 커밋이 있어야 한다({why}). "
                f"고칠 명령: issue-report {iid} <파일> --commit \"$(git -C <워크트리> rev-parse HEAD)\"" + skip), "", ""
    return (f"요건 #{rid} 의 리포트라 받는 사람 점검이 있어야 한다({why}). "
            f"고칠 명령: req-check record {iid} <점검 결과 파일> 뒤 issue-report {iid} <파일> --commit <sha>"
            + skip), "", ""


def handle_upload(iid, title, data, ctype="", *, commit="", no_change=""):
    """`POST /issues/<id>/report` — (code, 평문 본문).

    이 라우트만 **폼이 아니라 raw 본문**을 받는다(HTML 파일 그대로). 이유는
    크기다: urlencoded 로 싸면 UTF-8 한글이 percent-encoding 으로 약 3배 부풀어
    수백 KB 리포트가 상한을 넘고, 그 절단은 조용하다. 응답도 HTML 이 아니라
    **리포트 URL 한 줄**이다 — 부르는 쪽이 사람이 아니라 CLI(`bin/issue-report`)라
    그 값이 곧 사용자에게 건넬 링크가 된다.

    빈 본문은 400 — 만들다 만 파일을 올려 놓고 '붙였다'로 읽히면 안 된다.

    `ctype` 이 `TAR_CTYPE` 이면 본문은 리포트 + 시안 묶음 한 벌이다(이슈 #1216,
    `bin/issue-report --assets`). 한 요청으로 받는 이유는 원자성이다 — 리포트를 먼저
    올리고 묶음을 따로 올리면 둘째가 실패했을 때 죽은 링크를 든 리포트가 남는다.
    묶음 링크(`bundle:`)가 묶음에 없으면 어느 쪽이든 400 이다. 「내 PC」 주소로 가는 링크가 있어도 400 이다(이슈 #20826).

    요건에 속한 이슈면 저장 앞에서 `requirement_gate` 를 지난다(쿼리 `?commit=`·`?no_change=`). 그 이슈에 점검이
    있었는지(`requirement.check_rounds`)는 행을 읽은 연결로 재서 넘긴다. 이유로 지나면 이슈 로그에
    `[점검 생략] <이유>` 한 줄을 남긴다."""
    if not data:
        return 400, "empty body"
    files = {}
    if (ctype or "").split(";")[0].strip().lower() == issue_report.TAR_CTYPE:
        try:
            data, files = issue_report.unpack_upload(data)
        except ValueError as e:
            return 400, f"묶음 거절: {e}"
        if not data:
            return 400, "empty body"
    # 라우트 문턱(`max_upload_bytes`)은 묶음 몫까지 넉넉하다 — 리포트 본문 상한은 여기서 다시 잰다.
    if len(data) > issue_report.MAX_REPORT_BYTES:
        return 413, (f"리포트가 상한을 넘는다: {len(data) // 1024}KB > "
                     f"{issue_report.MAX_REPORT_BYTES // 1024}KB")
    why = issue_report.check_bundle_links(data, files) or issue_report.check_loop_links(data)
    if why:
        return 400, why
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, f"없는 이슈: #{iid}"
            had_check = requirement.req_of(row) is not None and requirement.check_rounds(conn, iid) > 0
            why, commit_sha, reason = requirement_gate(row, files, commit, no_change, had_check)
            if why:
                return 400, why
            why, data = boxreport.receive(conn, iid, title, data)
            if why:
                return 400, why
            rid = issue_report.save_with_bundle(conn, iid, title, data, files,
                                   commit_sha=commit_sha, no_change_reason=reason)
            if rid is not None and reason:
                # 리포트는 이미 커밋됐다 — 로그 한 줄 실패로 500 을 내면 세션이 다시 올려 리포트가 둘이 된다.
                try:
                    tracker.add_log(conn, iid, f"[점검 생략] {reason}")
                except sqlite3.Error as e:
                    print(f"issue_report: #{iid} 리포트 {rid} 의 [점검 생략] 로그 실패: {e}", file=sys.stderr)
        finally:
            conn.close()
    except (OSError, sqlite3.Error) as e:
        return 500, f"저장 실패: {e or e.__class__.__name__}"
    if rid is None:
        return 404, f"없는 이슈: #{iid}"
    return 200, f"{OPS_SVC_BASE}/issues/{int(iid)}/report/{rid}" + _bare_warning(iid)


def _bare_warning(iid):
    """처리를 안 남긴 사람 말이 있으면 URL 뒤에 붙는 경고 줄(이슈 #20836, 설계 8.4) — 리포트는 붙이고 막는 것은 닫기가 한다.
    `bin/issue-report` 가 첫 줄(URL)만 stdout 에 내고 나머지는 stderr 로 낸다. 리포트를 저장한 뒤라 무엇이 터져도 던지지 않는다 —
    500 이 가면 세션이 같은 리포트를 또 올린다."""
    try:
        import said
        conn = tracker.connect()
        try:
            mids = [a.mid for a in said.bare(conn, iid)]
        finally:
            conn.close()
    except Exception as e:      # noqa: BLE001 — 경고 한 줄 때문에 올리기가 실패하면 안 된다
        print(f"리포트 업로드: 처리를 안 남긴 사람 말을 못 읽었다: {e!r}", file=sys.stderr)
        return ""
    if not mids:
        return ""
    return (f"\n경고: 처리를 안 남긴 사람 말이 있다({', '.join(mids)}). "
            f"닫기 전에 `issue-said {int(iid)} <대화 번호> <처리> \"<한 줄>\"` 로 남긴다")

# 열람 응답 앞에 얹는 복귀 바(이슈 #240 E3-5, #189 1항) — 리포트는 한 화면을
# 통째로 차지해 "어느 이슈의 몇 번째 결과인가"와 돌아갈 길이 없었다. 저장본은
# 손대지 않는다: 응답을 만들 때 `<body>` 바로 뒤에 끼워 넣을 뿐이라 `?dl=1`
# 로 받는 파일·디스크의 바이트는 그대로다(test: 바를 빼면 저장본과 동일).
# CSP 가 `style-src 'unsafe-inline'` 만 열어 두므로 **인라인** 스타일만 산다 —
# style 속성과 바에 딸린 `<style>` 조각(아래 _BAR_CSS)이다. 외부 CSS·스크립트는
# 못 싣는다. 바가 제 규칙을 걸 때도 클래스가 아니라 `data-issue-bar` 속성으로
# 고른다: 리포트 CSS 의 클래스와 부딪히면 서로를 조용히 덮는다.
_BAR_STYLE = ("position:sticky;top:0;z-index:2147483000;display:flex;gap:8px;"
              "align-items:center;flex-wrap:wrap;padding:7px 12px;"
              "background:#1f2430;color:#e7e9ee;border-bottom:1px solid #3a4152;"
              "font-size:13px;line-height:1.4;font-family:-apple-system,"
              "BlinkMacSystemFont,'Segoe UI',Roboto,'Noto Sans KR',sans-serif")
_BAR_LINK_STYLE = ("margin-left:auto;color:#9ec1ff;text-decoration:none;"
                   "font-weight:650;white-space:nowrap;padding:6px 0")
# 폰에선 한 줄(#760 G2-15) — 이슈 제목 두 줄 + 회차 줄로 바가 90px(폰 화면의 11%)을
# 잡고 스크롤 내내 따라왔다. 좁은 폭에서만 줄바꿈을 막고 두 제목을 말줄임한다 —
# 데스크톱은 폭이 넉넉해 전문을 그대로 둔다. 바의 flex-wrap 은 style 속성이라
# 특이도로는 못 이긴다(그래서 !important). 리포트 본문의 「← 관제소 이슈」(p.back)는
# 바의 「→ 관제소 이슈로」와 목적지가 같으면 열람에서는 숨긴다(`view_bar` 가 이슈
# 번호로 고른다) — 바가 안 붙는 내려받은 파일에서는 그대로 보인다. **같을 때만**
# 숨긴다: 저장 리포트 407장 중 8장은 다른 이슈로 돌아가고(2026-09-25 실측), 업로드된
# 남의 리포트도 제 뜻으로 p.back 을 쓸 수 있다. 꺾쇠(`>` 자식 결합자)는 쓰지 않는다:
# 바 전체의 꺾쇠 짝을 재는 그물(test_issue240_ux_alpha E3-5)이 있다.
_BAR_CSS = ("@media (max-width:640px){"
            "[data-issue-bar]{flex-wrap:nowrap!important}"
            "[data-issue-bar] b,[data-issue-bar] span{min-width:0;overflow:hidden;"
            "text-overflow:ellipsis;white-space:nowrap}}")
_BODY_OPEN = re.compile(rb"<body\b[^>]*>", re.IGNORECASE)
# 머리 요소만 이어진 앞머리. `<body>` 없이 머리 요소 뒤에 곧장 본문이 오는 문서
# (야간·낡음·브리핑 리포트 템플릿이 그 꼴이다)에서 파서가 body 를 여는 자리다 —
# 그 앞(doctype 앞)에 끼우면 quirks 모드로 떨어지고, 머리 가운데 끼우면 머리가 둘로
# 갈린다. 머리 요소가 하나도 없으면 길이 0 이라 종전처럼 맨 앞이다. 앞의 BOM, 어디든
# 선 주석, 머리의 `<script>` 도 건넌다 — 거기서 멈추면 doctype 앞이나 머리 가운데에
# 끼우고, 그 뒤에 선 viewport 를 못 봐 한 벌을 더 끼운다(#760 리뷰 1라운드 Minor).
_HEAD_RUN = re.compile(
    rb"\A(?:\xef\xbb\xbf)?\s*(?:<!--.*?-->\s*)*(?:<!doctype\b[^>]*>\s*)?"
    rb"(?:<!--.*?-->\s*)*(?:<html\b[^>]*>\s*)?(?:<head\b[^>]*>\s*)?"
    rb"(?:(?:<meta\b[^>]*>|<link\b[^>]*>|<base\b[^>]*>|<!--.*?-->"
    rb"|<title\b[^>]*>.*?</title>|<style\b[^>]*>.*?</style>"
    rb"|<script\b[^>]*>.*?</script>)\s*)*",
    re.IGNORECASE | re.DOTALL)
VIEWPORT_META = b'<meta name="viewport" content="width=device-width,initial-scale=1">'
# viewport 가 없던 옛 저장본에 viewport 와 함께 끼우는 폰 규칙 — 생성기의 새 템플릿
# (`briefing._REPORT_CSS` — 옛 야간·낡음 생성기도 같은 규칙을 들었다, #742 에서 걷었다)이
# 가진 것과 같다.
# viewport 만 넣으면 옛 파일은 표가 실제 폭으로 서면서 긴 코드 토큰에 밀려 화면 밖으로
# 넘쳤다(A/B 스윕 실측: 낡음 리포트 폰 가로 넘침 0 → 310px, 제목 열이 화면 밖).
_OLD_STORED_PHONE_CSS = b"<style>@media (max-width:40rem){body{overflow-wrap:anywhere}}</style>"
_VIEWPORT_RE = re.compile(rb"<meta\b[^>]*\bname\s*=\s*[\"']?viewport\b", re.IGNORECASE)


def view_bar(iid, issue_title, report_title):
    """바 한 줄(str). `#N 제목 · 회차 제목 → 관제소 이슈로`."""
    iid = int(iid)
    parent = f"/issues/{iid}"
    # 폰 뒤로 단추(이슈 #20200) — 아이콘 폰트·셸 CSS 가 없는 창이라 인라인 SVG. 지금 링크(→ 관제소 이슈로)는 그대로 두고 맨 앞에 더한다.
    # 단계 3(이슈 안 문서)·부모는 이슈 정보다 — 속성의 부모는 접두 없는 앱 주소다(`stageback.js` 가 접두를 붙인다).
    return (f'<style>p.back:has(a[href$="/issues/{iid}"]){{display:none}}{_BAR_CSS}{ui.STAGE_BACK_FLOAT_CSS}</style>'
            f'<div style="{_BAR_STYLE}" data-issue-bar="{iid}" data-stage="3" data-parent="{parent}"'
            f' data-stage-name="#{iid} 리포트">'
            # 폰 껍데기의 칸 안에서는 뺀다(이슈 #20682) — 껍데기 머리에 같은 단추가 있어 둘이 겹쳐 선다.
            + ("" if ui.stage_slot_on() else ui.stage_back_html(parent, f"#{iid} 정보", svg=True)) +
            f'<b style="font-weight:650">#{iid} {ui.esc(issue_title)}</b>'
            # 구분점은 줄지 않는다 — 폰 말줄임 규칙이 span 에 걸리는데, 이 한
            # 글자가 줄면 「·」 가 말줄임표로 바뀐다.
            f'<span style="opacity:.6;flex:none">·</span>'
            f'<span>{ui.esc(report_title)}</span>'
            f'<a href="{ui.base()}/issues/{iid}" style="{_BAR_LINK_STYLE}">→ 관제소 이슈로</a>'
            '</div>')


# 같은 이슈의 다른 리포트 안내 — 한 이슈에 리포트가 여럿이어도 열람 화면은 제 것 하나만
# 보여 줘서, 알림·닫기 문구·검색 같은 직접 링크로 들어온 사람이 앞선 리포트나 더 새 리포트를
# 모르고 지나갔다. 리포트가 둘 이상일 때만 바 아래에 붙인다(하나면 바는 종전과 바이트 동일).
# 더 새 리포트가 있으면 강조색 줄을 먼저 세운다 — 지난 리포트를 최신으로 읽는 쪽이 앞선
# 리포트를 모르는 쪽보다 비싸다. 바와 같은 CSP 제약이라 style 속성만 쓰고 class 는 안 단다
# (`ui.ts` 도 class 를 달아 시각은 직접 줄인다). 바(sticky)와 달리 따라오지 않는다 —
# 여는 순간 보이면 되고, 따라오면 본문을 가린다.
_NAV_FONT = ("font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,"
             "'Noto Sans KR',sans-serif;font-size:13px;line-height:1.5")
_NAV_STYLE = ("display:flex;flex-wrap:wrap;gap:2px 14px;align-items:center;padding:6px 12px;"
              "background:#262c3a;color:#e7e9ee;border-bottom:1px solid #3a4152;" + _NAV_FONT)
_NAV_WARN_STYLE = ("padding:8px 12px;background:#4a3a12;color:#ffe3a3;"
                   "border-bottom:1px solid #8a6a1e;font-weight:600;" + _NAV_FONT)
_NAV_LINK = "color:#9ec1ff;text-decoration:none;font-weight:650;white-space:nowrap"
_NAV_WARN_LINK = "color:#ffd36b;text-decoration:underline;font-weight:700;white-space:nowrap"
_NAV_MUTED = "opacity:.7"


def _short_ts(raw):
    """`YYYY-MM-DD HH:MM` — 못 읽으면 원문. 바 안이라 `ui.ts`(class 를 단다)를 못 쓴다."""
    d, _has_time = ui._parse_ts(raw)
    return d.strftime("%Y-%m-%d %H:%M") if d else (raw or "")


def report_rounds(conn, iid, reports):
    """리포트 id → 회차 번호(첫 회차보다 이르면 없음). 경계 규칙은 이슈 상세 타임라인과
    한 벌이다(`timeline._round_of`) — 두 화면이 같은 리포트를 다른 회차로 부르면 안 된다."""
    import timeline     # timeline 이 이 모듈을 import 한다 — 맨 위에 두면 순환
    starts = [timeline.norm(s["created"])
              for s in reversed(tracker.sessions_for(conn, iid))]
    out = {}
    for r in reports:
        n = timeline._round_of(starts, timeline.norm(r["created"]))
        if n:
            out[r["id"]] = n
    return out


def sibling_nav(iid, rid, reports, rounds=None):
    """같은 이슈 리포트 안내(str) — `reports` 는 `tracker.reports_for` 꼴(새것부터).
    둘 미만이거나 `rid` 가 목록에 없으면 빈 문자열."""
    iid, rid, rounds = int(iid), int(rid), rounds or {}
    asc = sorted(reports, key=lambda r: r["id"])
    ids = [r["id"] for r in asc]
    if len(asc) < 2 or rid not in ids:
        return ""
    n, k = len(asc), ids.index(rid) + 1
    path = lambda r: f'/issues/{iid}/report/{int(r["id"])}'                # noqa: E731
    newer = n - k
    out = []
    if newer:
        last = asc[-1]
        out.append(f'<div style="{_NAV_WARN_STYLE}" data-report-newer="{newer}">'
                   f'이 리포트 뒤에 새 결과 리포트가 {newer}건 있다. '
                   f'최신은 「{ui.esc(last["title"])}」({ui.esc(_short_ts(last["created"]))}) '
                   f'<a href="{ui.url(path(last))}" style="{_NAV_WARN_LINK}">최신 리포트 열기 →</a></div>')
    parts = [f'<b style="font-weight:650">결과 리포트 {k}/{n}</b>'
             + (f' <span style="{_NAV_MUTED}">· 최신</span>' if not newer else "")]
    if k > 1:
        parts.append(f'<a href="{ui.url(path(asc[k - 2]))}" style="{_NAV_LINK}">◀ 이전 리포트</a>')
    if newer:
        parts.append(f'<a href="{ui.url(path(asc[k]))}" style="{_NAV_LINK}">다음 리포트 ▶</a>')
    items = []                                      # 번호는 시간순 k — <ol> 자동 번호는 안 쓴다
    for i in range(n, 0, -1):                       # 새것부터 — 이슈 카드와 같은 순서
        r = asc[i - 1]
        rnd = f'{rounds[r["id"]]}회차 · ' if rounds.get(r["id"]) else ""
        head = f'{i}. {rnd}{ui.esc(r["title"])}'
        when = f' <span style="{_NAV_MUTED}">— {ui.esc(_short_ts(r["created"]))}</span>'
        if r["id"] == rid:
            head = f'<b>{head}</b>{when} <span style="{_NAV_MUTED}">(지금 보는 리포트)</span>'
        else:
            head = f'<a href="{ui.url(path(r))}" style="{_NAV_LINK};white-space:normal">{head}</a>{when}'
        verdict = (r.get("verdict") or "").strip()
        if verdict:
            if len(verdict) > 160:
                verdict = verdict[:159] + "…"
            head += f'<div style="{_NAV_MUTED};font-size:12px">{ui.esc(verdict)}</div>'
        items.append(f'<li style="margin:3px 0">{head}</li>')
    parts.append(f'<details style="flex-basis:100%"><summary style="cursor:pointer;{_NAV_LINK}">'
                 f'이 이슈의 결과 리포트 {n}건 모두 보기</summary>'
                 f'<ul style="list-style:none;margin:4px 0;padding-left:12px">{"".join(items)}</ul>'
                 '</details>')
    out.append(f'<div style="{_NAV_STYLE}" data-report-nav="{iid}">' + "".join(parts) + '</div>')
    return "".join(out)


def inject_bar(data, bar):
    """저장본 bytes 앞에 바를 끼운다 — `<body …>` 바로 뒤, 없으면 머리 요소 뒤
    (`_HEAD_RUN`, 머리도 없으면 맨 앞). doctype 앞에 두면 quirks 모드로 떨어져
    리포트 CSS 가 달리 그려진다 — `<body>` 없는 야간·낡음·브리핑 리포트에 이
    함수를 쓰게 되면서(#760 G6-2) 「없으면 맨 앞」이 바로 그 자리가 됐다."""
    if not isinstance(bar, bytes):
        bar = bar.encode("utf-8")
    m = _BODY_OPEN.search(data)
    at = m.end() if m else _HEAD_RUN.match(data).end()
    return data[:at] + bar + data[at:]


def inject_viewport(data):
    """머리에 viewport 선언이 없으면 머리 끝에 끼운다(#760 G6-1). 있으면 그대로.

    선언이 없으면 폰은 문서를 980px 로 그린 뒤 화면 폭에 맞춰 줄인다 — 알림을 눌러
    여는 야간·낡음 리포트가 40% 크기(표 글자 5px 안팎)로 떴다. 생성기에도 넣었지만
    이미 디스크에 쌓인 옛 파일은 서빙할 때 고친다. 저장본은 손대지 않는다.

    선언을 끼울 때는 폰 규칙(`_OLD_STORED_PHONE_CSS`)도 함께 끼운다 — 선언이 없다는
    것이 곧 새 템플릿의 규칙도 없는 옛 파일이라는 뜻이다. 선언이 있는 새 파일은 제
    CSS 에 같은 규칙을 이미 갖고 있어 아무것도 더하지 않는다."""
    at = _HEAD_RUN.match(data).end()
    if _VIEWPORT_RE.search(data[:at]):
        return data
    return data[:at] + VIEWPORT_META + _OLD_STORED_PHONE_CSS + data[at:]


# 저장 리포트(야간·낡음·브리핑) 열람 바(#760 G6-2) — 이슈 리포트 바와 같은 색·같은
# 주입(`inject_bar`)이되 **따라오지 않는다**(sticky 없음). 그 바가 폰 화면 11% 를
# 계속 가린 것이 G2-15 다. 폰 알림으로 새 탭에 열면 뒤로 가기 기록도 없어, 이 줄이
# 관제소로 돌아가는 유일한 길이다 — 그래서 링크 칸을 44px 로 세운다(글자 18px +
# 위아래 13px, 바 자체는 위아래 여백 0).
_STORED_BAR_STYLE = ("display:flex;flex-wrap:wrap;gap:0 4px;align-items:center;"
                     "padding:0 8px;background:#1f2430;color:#e7e9ee;"
                     "border-bottom:1px solid #3a4152;font-size:13px;line-height:1.4;"
                     "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,"
                     "'Noto Sans KR',sans-serif")
_STORED_LINK_STYLE = ("color:#9ec1ff;text-decoration:none;font-weight:650;"
                      "white-space:nowrap;padding:13px 6px")


def stored_view_bar(links):
    """저장 리포트 복귀 줄(str) — `links` 는 (주소, 글자) 목록, 첫 칸이 「←」 복귀다."""
    items = "".join(f'<a href="{ui.addr(ui.esc(href))}" style="{_STORED_LINK_STYLE}">'
                    f'{ui.esc(label)}</a>' for href, label in links)
    return f'<div style="{_STORED_BAR_STYLE}" data-stored-bar="1">{items}</div>'


def with_stored_view(data, links):
    """저장 리포트 열람 응답 — viewport 를 채우고 복귀 줄을 얹는다(#760 G6-1·G6-2).
    CSP(REPORT_CSP)는 인라인 style 만 열어 두는데 둘 다 그 안이다(meta·링크는 CSP
    대상이 아니다)."""
    return inject_bar(inject_viewport(data), stored_view_bar(links))


def with_view_bar(conn, iid, rid, data, nonce=None):
    """열람 응답용 — 이슈·회차 제목을 DB 에서 읽어 바를 얹는다. 행이 없으면
    (read 가 통과했으니 실제론 없다) 바 없이 원문.

    API 세션의 상자가 올린 리포트면 본문이 틀 안에 서고 그 위에 관제소가 센 확인 띠가 선다(`boxreport.page`, 이슈 #20731). 마킹과 묻기는 틀 안의
    글을 못 짚어 싣지 않는다.

    `nonce` 가 오면 바 뒤에 화면 마킹 묶음(`ui.mark_float`, 이슈 #1132)과 여기서 묻기(`ui.ask_float`, 이슈 #20628)도 얹는다 — 응답 헤더는
    같은 nonce 로 `report_view_headers` 를 써야 스크립트가 돈다. 바·마킹이 본문 앞(`<body>` 바로 뒤)에
    서고, mark.js 는 `.topmark.markfloat` 를 먼저 집으므로 본문의 `.topmark` 를 토글로 잡지 않는다."""
    issue = tracker.get(conn, iid)
    rep = tracker.get_report(conn, iid, rid)
    if issue is None or rep is None:
        return data
    bar = view_bar(iid, issue["title"], rep["title"])
    reports = tracker.reports_for(conn, iid)
    if len(reports) > 1:
        bar += sibling_nav(iid, rid, reports, report_rounds(conn, iid, reports))
    strip, inner = boxreport.split(data)
    if strip is not None:
        if nonce:
            bar = ui.stageboot_script(nonce) + bar + ui.stageback_script(nonce)
        inner = with_open_links(iid, with_bundle_links(iid, rid, inner), lambda n: tracker.get(conn, n) is not None)
        return boxreport.page(bar.encode(), strip, inner)
    if nonce:
        bar = ui.stageboot_script(nonce) + bar          # 맨 앞 — 갈아탈 문서면 나머지를 그리기 전에 떠난다
        bar += ui.mark_float(nonce) + ui.ask_float(nonce, f"#{iid} 결과 리포트 「{rep['title']}」") + ui.stageback_script(nonce)
    return inject_bar(with_open_links(iid, with_bundle_links(iid, rid, data), lambda n: tracker.get(conn, n) is not None), bar)


def _size_label(n):
    if n < 1024:
        return f"{n}B"
    if n < 1024 * 1024:
        return f"{n // 1024}KB"
    return f"{n / (1024 * 1024):.1f}MB"


def _confirm_bits(iid, facts):
    """행 아랫줄의 확인 수와 내 할 일(이슈 #20621 결정 17) — `facts` 는 `issue_face.report_facts` 의 한 칸이고 없는 값은 안 그린다."""
    if not facts:
        return []
    bits = []
    if facts.get("ok") is not None:
        all_ok = facts["ok"] == facts["n"] and not facts["un"]
        more = f' · 확인 못 한 것 {facts["un"]}' if facts["un"] else ""
        bits.append(f'<span class="rp-ck {"ok" if all_ok else "warn"}">{ui.icon("check_circle" if all_ok else "priority_high")}'
                    f'확인됨 {int(facts["ok"])}/{int(facts["n"])}{more}</span>')
    elif facts.get("none"):
        bits.append(f'<span class="rp-ck warn">{ui.icon("priority_high")}{boxreport.NONE}</span>')
    if facts.get("todo"):
        at = f'?at=todo-{int(facts["first"])}' if facts.get("first") else ""
        bits.append(f'<a class="rp-todo" href="{ui.base()}/todos{at}"{ui.tip("할 일 화면의 이 리포트 줄로 간다")}>'
                    f'{ui.icon("flag")}내 할 일 {int(facts["todo"])}</a>')
    return bits


def render_row(token, iid, r, *, lock=None, facts=None, plain=False):
    """리포트 한 행(제목, 판정, 확인 수·내 할 일·시각, 열기, ⋯ 안의 내려받기·지우기) — 카드와 이슈 상세 타임라인의 리포트 상자
    (`timeline.py`, 이슈 #1081)가 같은 행을 쓴다. `lock` 은 `tracker.team_lock_check` 술어다 — 팀 이슈의 서버에
    간 리포트는 지우기가 거절되므로(이슈 #2294 판 C 3.3) 지우기 항목을 그리지 않는다. None 이면 늘 그린다.
    `facts` 는 `issue_face.report_facts` 의 한 칸이다(이슈 #20621 결정 17). 꼴은 `web/idinfo.css` 의 `.rp-main`.
    `plain` 은 그 꼴 규칙이 닿지 않는 화면(작업 흐름 동작 판)이 받는 행이다 — 제목, 시각과 크기, 열기, ⋯ 만 있고 `facts` 는 안 쓴다."""
    delete = "" if lock and lock("issue_report", r["id"]) else (
        f'<form action="{ui.base()}/issues/{int(iid)}/report/{r["id"]}/delete" '
        'method="post" onsubmit="return confirm(\'이 리포트를 지울까요? '
        '되돌릴 수 없습니다\')">'
        f'{ui.hidden("token", token)}'
        f'<button type="submit" class="mi danger"{ui.tip("이 리포트를 지운다")}>'
        f'{ui.icon("delete")} 리포트 지우기</button>'
        '</form>')
    # 내려받기와 지우기는 행의 ⋯ 안이다(이슈 #20621 결정 6) — `details` 라 스크립트가 없어도 열린다. 용량도 거기 있다(결정 17)
    size = "" if plain else f' · {ui.esc(_size_label(r["bytes"]))}'
    more = ('<details class="rowmenu"><summary aria-label="더 보기"'
            + ui.tip("더 보기 — 내려받기 · 리포트 지우기" if delete else "더 보기 — 내려받기")
            + f'>{ui.icon("more_horiz")}</summary><div class="rmenu">'
            f'<a class="mi" href="{ui.base()}/issues/{int(iid)}/report/{r["id"]}?dl=1" download>'
            f'{ui.icon("download")} 내려받기{size}</a>{delete}</div></details>')
    if plain:
        main = (f'<div class="row-main"><div class="row-name">{ui.icon("description")} {ui.esc(r["title"])}</div>'
                f'<div class="row-detail">{ui.ts(r["created"])} · {ui.esc(_size_label(r["bytes"]))}</div></div>')
    else:
        title = ui.esc(r["title"])
        verdict = (dict(r).get("verdict") or "").strip()
        main = (f'<div class="row-main rp-main">{ui.icon("description")}'
                f'<div class="row-name" title="{title}">{title}</div>'
                + (f'<div class="rp-v">{ui.esc(verdict)}</div>' if verdict else "")
                + f'<div class="row-detail">{"".join(_confirm_bits(iid, facts))}{ui.ts(r["created"])}</div></div>')
    return (
        f'<div class="row">{main}'
        f'<a class="btn ghost" href="{ui.base()}/issues/{int(iid)}/report/{r["id"]}" '
        'target="_blank" rel="noopener" style="flex:none">'
        f'{ui.icon("visibility")} 열기</a>'
        + more + '</div>')


def render_card(token, iid, rows, *, lock=None):
    """이슈 상세의 리포트 카드. 업로드 폼은 두지 않는다 — 리포트는 세션이
    `bin/issue-report` 로 올리는 것이고, 폰에서 HTML 파일을 고를 일이 없다.

    **제목은 글자, 링크는 짧은 토큰(열기·내려받기)** — 커밋 제목과 같은
    원칙이다(console-screens.md, 이슈 #240 E3-9): 폰에서 긴 제목 전체가
    링크면 스크롤하려다 눌린다. 열기는 새 탭(target=_blank): 리포트는 통째로
    한 화면이라 데스크톱에서 이슈 상세를 덮지 않는다. 폰 껍데기는 같은 링크를
    앱 안 새 단계로 연다(`web/stage.js` `inApp`, 이슈 #20682) — 이슈 상세는
    아래에 살아 있고 뒤로 한 번이 보던 자리로 돌아온다.

    **열기는 행 오른쪽 단추다**(#760 F4-f) — 아래 줄 링크일 때 폰에서 45×29 였다.
    상세줄 링크를 44px 로 키우는 길은 막혀 있다(web/shell.css `.row-detail a` 주석 — 윗줄을
    가로챈다). 단추(`.btn`)는 터치에서 44px 하한을 이미 받는다. `flex:none` 인 이유:
    `.btn` 의 flex:1 이 행 안에서 폭을 반쯤 가져간다.

    **다운로드는 같은 URL 의 `?dl=1`**(console.report_download_headers 가
    Content-Disposition 을 붙인다) — 사본을 따로 만들지 않으므로 화면에서 본
    것과 받은 파일이 어긋날 수 없다. 열기와 내려받기는 다른 토큰이다 — 폰에서
    열려다 파일을 받아 버리는 일이 없게.

    **리포트가 없으면 카드 자체를 안 그린다**(빈 문자열) — 누를 것도 채울 것도
    없는 빈 상자를 상세 맨 위에 두면 대부분의 이슈에서 본문이 한 화면 밀린다
    (옛 오늘 화면의 '빈 섹션 미렌더'와 같은 판단)."""
    if not rows:
        return ""
    # 가장 최근 한 건만 편다(이슈 #802) — rows 는 새것부터(tracker.reports_for).
    # 나머지는 「이전 결과 리포트 N」 안에 종전과 같은 행으로 선다.
    older = ""
    if len(rows) > 1:
        older = ('<details class="fold-inline"><summary>'
                 f'이전 결과 리포트 {len(rows) - 1}</summary><div class="rows">'
                 + "".join(render_row(token, iid, r, lock=lock) for r in rows[1:]) + '</div></details>')
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("description")} 결과 리포트</span>'
            f'{ui.pill("idle", str(len(rows)))}</div>'
            f'<div class="rows">{render_row(token, iid, rows[0], lock=lock)}</div>{older}</div>')
