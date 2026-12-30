"""경로별 출처 심기(이슈 #619 단계 2) — A2 표 그대로.

단계 1 의 유도기는 **그물**이다. 정본은 경로마다 심는 값이라, 여기서 재는 것은
"각 경로가 제 이름으로 남는가" 하나다. 안 심으면 그 경로는 조용히 `session`·
`direct` 로 떨어지고, 화면의 사각 표시가 **정상 경로에 거짓 양성**을 찍는다 —
설계가 피하려던 바로 그 자리다.
"""
import importlib.machinery
import importlib.util
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# 콘솔을 먼저 싣는다 — 그 `load_all` 이 google 플러그인 디렉터리를 sys.path 에 얹어야 달력 슬롯
# 경로(`calendar_page`, 판 G 가 플러그인으로 옮겼다)를 평면 이름으로 부른다.
import console
import assist
import calendar_page
import inbox
import issues
import plan
import tracker
from helpers import module_sources

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def _clean_src():
    tracker.clear_src()
    yield
    tracker.clear_src()


@pytest.fixture(autouse=True)
def _no_ambient_env(monkeypatch):
    """돌리는 환경이 세션이라 `CLAUDE_CODE_SESSION_ID` 가 실제로 들어 있다 —
    지우지 않으면 심기가 통째로 빠져도 `session` 이 대신 채워 초록이 된다."""
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("WATCHDOG_BATCH_JOB", raising=False)


def _src_of(iid, conn=None):
    """그 이슈의 (kind, detail, session)."""
    own = conn is None
    conn = conn or tracker.connect()
    try:
        r = tracker.get(conn, iid)
        return r["src_kind"], r["src_detail"], r["src_session"]
    finally:
        if own:
            conn.close()


def _latest_src():
    conn = tracker.connect()
    try:
        r = conn.execute("SELECT src_kind, src_detail, src_session FROM issue"
                         " ORDER BY id DESC LIMIT 1").fetchone()
        return r["src_kind"], r["src_detail"], r["src_session"]
    finally:
        conn.close()


# ── 요청 층: 헤더가 CLI 를 가른다 ───────────────────────────────────────

def _handler(path="/issues/new", **headers):
    """소켓 없이 헤더·경로만 든 Handler — `_req_src` 는 그 둘만 본다."""
    h = console.Handler.__new__(console.Handler)
    h.headers = headers
    h.path = path
    return h


def test_cli_header_marks_the_request_as_cli():
    h = _handler(**{"X-Watchdog-Src": "cli:issue-new",
                    "X-Watchdog-Session": "9b8aebbc"})
    assert h._req_src() == ("cli", "issue-new", "9b8aebbc")


def test_browser_form_without_headers_is_web():
    """브라우저는 이 헤더를 안 보낸다 — 없으면 웹이다."""
    kind, detail, sid = _handler("/issues/new?x=1")._req_src()
    assert (kind, sid) == ("web", "")
    assert detail == "POST /issues/new"          # 쿼리는 안 싣는다


def test_only_cli_prefix_is_honoured():
    """`batch`·`ingest` 를 헤더로 열면 경로가 스스로를 정상 경로라고 주장할 수
    있게 되고, 그 순간 화면의 사각 표시가 아무것도 못 막는다."""
    assert _handler(**{"X-Watchdog-Src": "batch:ci"})._req_src()[0] == "web"
    assert _handler(**{"X-Watchdog-Src": "session:x"})._req_src()[0] == "web"


def test_malformed_header_values_are_dropped():
    """저장돼 화면에 그대로 뜨는 라벨이다 — 아무 문자열이나 받을 자리가 아니다."""
    h = _handler(**{"X-Watchdog-Src": "cli:<script>",
                    "X-Watchdog-Session": "><img src=x>"})
    assert h._req_src() == ("web", "POST /issues/new", "")


def test_malformed_target_falls_back_to_the_raw_path():
    """`http://[abc/x` 는 `urlparse` 가 ValueError 를 던진다 — `do_POST` 는 `_req_src` 를 `try` 밖에서 부르므로 던지면 빈 응답으로
    끊긴다. 풀지 않은 글자의 `?` 앞을 쓴다(이슈 #20179 판 4)."""
    assert _handler("http://[abc/x?q=1")._req_src() == ("web", "POST http://[abc/x", "")


def test_do_post_plants_and_clears_even_on_error(monkeypatch):
    """`finally` 로 지운다 — 안 지우면 라벨이 같은 스레드의 뒤 호출에 묻어
    간다(ThreadingHTTPServer 라 보통은 요청마다 새 스레드지만, 그 전제에
    기대면 계약이 조용해진다)."""
    h = _handler(**{"X-Watchdog-Src": "cli:issue-new",
                    "X-Watchdog-Session": "9b8aebbc"})
    seen = []

    def boom():
        seen.append(tracker.src_kind_now())
        raise RuntimeError("라우트가 터졌다")
    h._do_post = boom
    with pytest.raises(RuntimeError):
        h.do_POST()
    assert seen == ["cli"]
    assert tracker.src_kind_now() == ""


# ── 웹·CLI 가 나눠 쓰는 라우트 ──────────────────────────────────────────

def test_quick_add_form_is_web():
    tracker.set_src("web", "POST /issues/new")        # 요청 층 기본 라벨
    issues.handle_create({"title": ["빠른등록"], "back": ["/"]})
    assert _latest_src()[:2] == ("web", "빠른등록 폼")


def test_quick_add_keeps_cli_when_header_said_so():
    """`bin/issue-new` 와 브라우저 폼이 **같은 라우트**를 쓴다 — 묻지 않고
    `web` 을 심으면 세션이 연 이슈가 화면에서 폼 등록으로 둔갑한다."""
    tracker.set_src("cli", "issue-new", "9b8aebbc")
    # 묶이지 않은 세션의 issue-new 는 --req 가 필요하다(이슈 #1556) — 이 시험은 출처를 재므로 none 을 준다.
    # 저장소도 묻는다(이슈 #2005) — 같은 까닭으로 `repo:` 태그를 싣는다.
    issues.handle_create({"title": ["CLI 등록"], "back": ["/"], "req": ["none"], "tags": ["repo:claude"]})
    assert _latest_src() == ("cli", "issue-new", "9b8aebbc")


def test_merge_api_is_cli_even_without_header():
    """평문 계약 라우트라 브라우저 폼이 없다 — 헤더를 못 실은 옛 CLI 가 와도
    `web` 으로 남기지 않는다."""
    conn = tracker.connect()
    a = tracker.create(conn, "가", size="M")
    b = tracker.create(conn, "나", size="M")
    conn.close()
    tracker.set_src("web", "POST /issues/merge")
    code, text = issues.handle_merge_api(f"{a},{b}", "묶음", "")
    assert code == 200
    new_id = int(re.search(r"merged #(\d+)", text).group(1))
    assert _src_of(new_id)[:2] == ("cli", "issue-merge")


# ── 계보 세 자리 ────────────────────────────────────────────────────────

def test_followup_form_is_child():
    conn = tracker.connect()
    parent = tracker.create(conn, "부모", size="M")
    conn.close()
    tracker.set_src("web", "POST /issues/%d/followup" % parent)
    issues.handle_followup(parent, {"title": ["잔여"], "close_parent": ["0"]})
    assert _latest_src()[:2] == ("child", f"#{parent} 후속")


def test_spawn_child_is_child():
    conn = tracker.connect()
    parent = tracker.create(conn, "부모", size="M")
    row = tracker.get(conn, parent)
    new_id = issues._spawn_child(conn, row, "쪼갠 판")
    assert _src_of(new_id, conn)[:2] == ("child", f"#{parent} 쪼갬")
    conn.close()


def test_handoff_api_is_child_and_keeps_the_cli_session():
    """**세션 id 를 물려받는 자리**다 — 그 값이 배지를 '이 이슈를 만든 대화'
    로 잇는다. 계보 라벨이 덮어 지우면 그 링크가 사라진다."""
    conn = tracker.connect()
    parent = tracker.create(conn, "부모", size="M")
    conn.close()
    tracker.set_src("cli", "issue-followup", "9b8aebbc")
    code, text = issues.handle_handoff_api(parent, "잔여", "", launch="0")
    assert code == 200
    new_id = int(re.search(r"followup #(\d+)", text).group(1))
    assert _src_of(new_id) == ("child", f"#{parent} 인계 후속", "9b8aebbc")


# ── 나머지 웹 자리 ──────────────────────────────────────────────────────

def test_inbox_new_is_web():
    tracker.set_src("web", "POST /inbox/new")
    inbox.handle_new({"text": ["인박스 조각"]})
    assert _latest_src()[:2] == ("web", "인박스 등록")


def test_calendar_slot_is_web():
    tracker.set_src("web", "POST /calendar/issue-new")
    code, _t, _l = calendar_page.handle_issue_new(
        {"title": ["달력에서"], "due": ["2026-09-20"]})
    assert code == 200
    assert _latest_src()[:2] == ("web", "달력 등록")


def test_scan_merge_is_web():
    """**A2 표에 없는 16번째 생성 경로다**(표는 15개를 셌다). 안 심으면 요청
    층의 기본 라벨(`web` + 경로)로 떨어져 사람이 읽을 게 없다."""
    conn = tracker.connect()
    a = tracker.create(conn, "중복 가", size="M")
    b = tracker.create(conn, "중복 나", size="M")
    conn.close()
    tracker.set_src("web", "POST /plan/scan-act")
    code, _b, loc = plan.handle_scan_act(
        {"act": ["merge"], "a": [str(a)], "b": [str(b)]})
    assert code == 302
    assert _src_of(int(loc.rsplit("/", 1)[1]))[:2] == ("web", "진단 탭 중복 병합")


# ── 배치 두 자리(CI·게이트 빨강) — 판 D(#998)에서 `ci_check` 와 함께
#    `plugins/edgesquare/tests/test_esq_issue_src.py` 로 옮겼다(생성 자리 수는 아래 표가 계속 센다).

# ── 따오기 세 자리 ──────────────────────────────────────────────────────

def test_mail_to_issue_is_ingest():
    """화면에서 눌렀지만 이 이슈가 온 곳은 메일이다 — `web` 이 아니다."""
    tracker.set_src("web", "POST /assist/mail-to-issue")
    assist.handle_mail_to_issue(
        {"uid": ["42"], "msgid": ["<abc@m>"], "subject": ["자료 요청"],
         "frm": ["김책임 <kim@example.com>"], "when": ["Tue"], "token": ["t"]})
    kind, detail, _s = _latest_src()
    assert kind == "ingest" and detail.startswith("메일 김책임")


# 메모·회의록 따오기의 출처(`ingest`)는 meetings 플러그인의 `tests/test_core_slots.py` 가 잰다(판 E).


# ── CLI 세 개가 헤더를 싣는가 ───────────────────────────────────────────

def _load_cli(name):
    path = os.path.join(ROOT, "bin", name)
    mod_name = "cli_" + name.replace("-", "_")
    spec = importlib.util.spec_from_loader(
        mod_name, importlib.machinery.SourceFileLoader(mod_name, path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


class _Resp:
    """`with opener.open(req) as resp:` 를 받는 최소 응답."""

    def __init__(self, location="", body=""):
        self.headers = {"Location": location}
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._body.encode("utf-8")


def _cli_headers(mod, argv, monkeypatch, location="", body="ok"):
    """CLI 를 한 번 돌려 실제로 나간 Request 의 헤더를 돌려준다 — 상수를
    grep 하면 '보내도록 적혀 있다'만 재고 **보냈다**는 못 잰다."""
    monkeypatch.setenv("WATCHDOG_TOKEN", "T")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.test")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID",
                       "9b8aebbc-1111-2222-3333-444455556666")
    box = {}

    def fake_urlopen(req, timeout=None):
        box["req"] = req
        return _Resp(location, body)

    def fake_build_opener(*a, **k):
        class _O:
            def open(self, req, timeout=None):
                box["req"] = req
                return _Resp(location, body)
        return _O()

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(mod.urllib.request, "build_opener", fake_build_opener)
    mod.main(argv)
    req = box["req"]
    return req.get_header("X-watchdog-src"), req.get_header("X-watchdog-session")


def test_issue_new_sends_src_headers(monkeypatch, capsys):
    mod = _load_cli("issue-new")
    src, sid = _cli_headers(mod, ["issue-new", "제목", "--size", "M"],
                            monkeypatch, location="/issues?added=7")
    assert (src, sid) == ("cli:issue-new", "9b8aebbc")
    capsys.readouterr()


def test_issue_followup_sends_src_headers(monkeypatch, capsys):
    mod = _load_cli("issue-followup")
    src, sid = _cli_headers(mod, ["issue-followup", "12", "잔여"], monkeypatch,
                            body="followup #13 — http://ops.test/issues/13")
    assert (src, sid) == ("cli:issue-followup", "9b8aebbc")
    capsys.readouterr()


def test_issue_merge_sends_src_headers(monkeypatch, capsys):
    mod = _load_cli("issue-merge")
    src, sid = _cli_headers(mod, ["issue-merge", "1,2", "묶음"], monkeypatch,
                            body="merged #3")
    assert (src, sid) == ("cli:issue-merge", "9b8aebbc")
    capsys.readouterr()


# ── session_event ───────────────────────────────────────────────────────

def test_create_records_a_session_event():
    """피드가 "이 이슈가 언제 어디서 생겼나"를 같은 타임라인에 싣는다."""
    tracker.set_src("web", "빠른등록 폼", "9b8aebbc")
    conn = tracker.connect()
    iid = tracker.create(conn, "등록 이벤트", size="M")
    ev = tracker.events(conn, kinds=("create",))[0]
    assert (ev["issue_id"], ev["bg_id"]) == (iid, "9b8aebbc")
    assert ev["detail"] == "web · 빠른등록 폼"
    conn.close()


def test_create_event_has_a_feed_label():
    """라벨이 없으면 타임라인에 영문 토큰(`create`)이 그대로 찍힌다."""
    assert console._FEED_KIND["create"][1] == "등록"


# ── 마무리 검사: 생성 경로 수 ───────────────────────────────────────────

# A2 표가 센 생성 경로(파일별 호출 자리 수). 표는 **15개**를 셌는데 실제로는
# 16개였다 — `plan.py` 의 진단 탭 중복 병합이 표에 없다(단계 2 구현 세션 실측,
# 2026-09-16). 그 뒤 배치 두 자리(`nightly.py` 야간·`docs_stale.py` 문서낡음)가
# 143 으로 옮겨 #742 에서 빠져 14개였고, 관리인 병합(`steward.py`, 이슈 #914)이
# 더해져 15개, 배치 게이트 빨강(`ci_check.open_push_issue`, 이슈 #991)이 더해져 16개, 팀 큐 제출 수리(`team_queue._repair_issue`, 이슈 #1161)·맡길 거리 묶음 조각(`delegate_model.create_bundle_idea`, 이슈 #1228)이 더해져 18개, 머지 워커 flaky 반복(`merge_worker._raise_flaky_issue`, 이슈 #1322)이 더해져 19개, 위임 처분 「등록만」(`disposition.act`, 이슈 #1963)이 더해져 20개, 위임 처분 표본 대조의 감사 이슈(`disposition.audit_issue`, 이슈 #1963)가 더해져 21개, 이슈 조정자 자가 승인 조각(`disposition.approve`, 이슈 #1963 판 3)이 더해져 22개, 기술지원 시작(`fieldstart._create`, 이슈 #2022)이 더해져 23개, 화면 보내기의 담당자에게(`newissue._to_keeper`, 이슈 #20110)가 더해져 24개, 내 도구 이어 붙이기 시작(`connectstart._create`, 이슈 #20434 판 4)이 더해져 25개다. 여기 수를 고치기 전에 그 경로에 출처를 심었는지부터 봐라.
# 프로젝트 플러그인의 `ci_check.py` 두 자리(배치 CI · 배치 게이트 빨강)는 그 플러그인 `test_esq_issue_src.py` 가
# 센다(4단계 판 A) — 이 표는 관제소 레인 몫이다.
_CREATION_SITES = {
    "ar_follow.py": 1,     # OpenCode 새 판이 점검에서 진 이슈(#20731) — src=("batch", …) 를 심는다
    "assist.py": 1,        # 메일 따오기
    "calendar_page.py": 1,  # 달력 슬롯
    "connectstart.py": 1,  # 내 도구 이어 붙이기 시작(#20434 판 4) — 출처는 부른 요청(화면 web · CLI cli:connect)이 심은 그대로
    "delegate_model.py": 1,  # 맡길 거리 묶음 조각(#1228)
    "picks.py": 1,         # 회의록에서 고른 할 일(묶음·낱개, #20788) — 옛 담기 폼도 이 길이다
    "plainchat.py": 1,     # 새 대화(#20544) — 출처는 부른 요청(`POST /talk/new`, 화면 web)이 심은 그대로
    "fieldstart.py": 1,    # 기술지원 시작(#2022) — 출처는 부른 요청(화면 web · CLI cli:field-start)이 심은 그대로
    "disposition.py": 3,   # 위임 처분 「등록만」(#1963) — 출처 dispose 는 act 가 검사 뒤 심는다 · 감사 이슈(audit_issue) — src=batch 명시 · 자가 승인 조각(approve) — 출처 dispose 를 검사 뒤 심는다
    "inbox.py": 3,         # 인박스 새 항목 · 화면 마킹 묶음 · 화면 마킹 마크(#1120)
    "issues.py": 5,        # 빠른등록·후속·쪼개기·인계·병합 API
    "mineadd.py": 1,       # 한 줄 담기(#20152 판 2) — src=("web", …) 를 심는다(CLI 요청이면 None 으로 요청 문맥을 따른다)
    "merge_worker.py": 1,  # flaky 테스트 반복 이슈(이슈 #1322) — src=("batch", …) 를 심는다
    "memos.py": 2,         # 메모 따오기(묶음·낱개)
    "newissue.py": 1,      # 화면 보내기 — 관제소 담당자에게(#20110), src=tracker.SCREEN_SEND_SRC 를 심는다
    "plan.py": 1,          # 진단 탭 중복 병합(표에 없던 16번째)
    "probe.py": 1,         # API 구동기의 실물 점검(#20643) — 임시 상태 뿌리에만 만든다. 운영 트래커에는 닿지 않는다
    "settleflip.py": 1,    # 닫힌 이슈의 뒤집은 결정을 받을 후속(#20794) — src=("child", …) 를 심는다
    "secretary.py": 1,     # 조수 시작(#20111) — 출처는 부른 요청(화면 web · CLI cli:secretary-start)이 심은 그대로
    "steward.py": 1,       # 관리인 병합 — 출처는 act 가 먼저 심는다
    "stalesweep.py": 1,    # 묵은 이슈 정리 카드(#20259) — src=("batch", …) 를 심는다
    "teammarks.py": 3,     # 팀 포털 마킹 묶음·마크(#2182)와 남의 마크를 받은 요청으로 세운 이슈(#20442) — src=("web", …) 를 심는다(사람이 누른 불러오기·담당자 콘솔의 저절로 가져오기)
    "tooldoor.py": 1,      # 바깥 도구 문(#20434 판 2) — src=("tool", 이름, "") 를 심는다(도구 토큰으로 들어온 요청)
    "tempsec.py": 1,       # 임시 조수(#20111 판 3) — 스레드에서 불려 요청 문맥이 없어 src=("web", …) 를 심는다(사람이 대화에서 보냄)
}
_CREATE_RE = re.compile(r"tracker\.create\(|tracker\.merge_register\(")


def test_creation_paths_are_all_accounted_for():
    """새 생성 경로가 생기면 RED — 그 경로에 출처를 심고 여기 등록해야 한다.

    그러지 않으면 새 경로는 조용히 `session`·`direct` 로 떨어지고, 화면의
    사각 표시가 정상 경로에 거짓 양성을 찍는다. 계획서의 「마무리 검사」
    (`grep -n 'tracker\\.create(\\|merge_register(' *.py`)를 1회성 명령이
    아니라 그물로 세운 것이다 — 표는 이미 한 번 뒤처졌다."""
    from pubgate import PROJECT_PLUGINS
    project_dirs = tuple(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                      "plugins", n) + os.sep for n in PROJECT_PLUGINS)
    found = {}
    for path in module_sources():
        name = os.path.basename(path)
        # 프로젝트 플러그인의 생성 자리는 그 플러그인 테스트가 센다(4단계 판 A — 발행본엔 그 디렉터리가 없다).
        if os.path.abspath(path).startswith(project_dirs):
            continue
        # `tracker.py` 는 정의 자리다 — 제 안에서는 `create(` 로 부르므로 이
        # 정규식에 안 걸리고, 걸리는 한 줄은 다른 함수의 설명문이다.
        if name == "tracker.py":
            continue
        with open(path, encoding="utf-8") as f:
            n = sum(1 for line in f if _CREATE_RE.search(line))
        if n:
            found[name] = n
    assert found == _CREATION_SITES
    assert sum(found.values()) == 35       # OpenCode 새 판이 진 이슈(#20731) · 뒤집은 결정의 후속(#20794) · API 구동기의 점검(#20643) · 새 대화(#20544) · 내 도구 이어 붙이기 시작(#20434 판 4) · 바깥 도구 문(#20434) · 한 줄 담기(#20152) · 묵은 이슈 정리 카드(#20259) · 임시 조수(#20111 판 3) · 화면 보내기(#20110) · 조수 시작(#20111) · 팀 포털 마킹 셋(#2182·받은 요청 #20442) · 화면 마킹 둘(#1120)·맡길 거리 묶음(#1228)·flaky 반복(#1322)·위임 처분 셋(#1963 — 등록만·감사 이슈·자가 승인)·기술지원 시작(#2022) 포함 · + 프로젝트 플러그인 ci_check 두 자리 = 37
