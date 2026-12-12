import json
import os, re, shlex, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import console
import ops
import pytest
from helpers import argv_hosts, fake_infra, stray_ipv4

_RELAY_HOST = "relay-host.test"


@pytest.fixture(autouse=True)
def _relay_host(monkeypatch):
    """relay 호스트 기본값은 비어 있다(이슈 #20089) — 이 파일의 시험은 relay 를 쓰는 자리를 재니 호스트를 준다.
    두 모듈 다 import 때 읽으니 환경변수가 아니라 모듈 값을 바꾼다."""
    monkeypatch.setattr(ops, "RELAY_SSH_HOST", _RELAY_HOST)
    monkeypatch.setattr(ops, "RELAY_SSH", ops.RELAY_SSH[:-1] + [_RELAY_HOST])
    monkeypatch.setattr(console, "RELAY_SSH", console.RELAY_SSH[:-1] + [_RELAY_HOST])
    monkeypatch.setattr(console, "RELAY_STATUS_CMD",
                        console.RELAY_SSH + console.RELAY_STATUS_CMD[len(console.RELAY_SSH):])


def test_relay_answer_registered_with_params():
    op = ops.get("relay-answer", {"track": "demo", "answer": "네"})
    assert op["tier"] == "soft"
    assert "demo" in op["argv"]
    # C1: 답은 shlex.quote로 감싸져 원문 그대로 들어있지 않을 수 있다(비ASCII도 quote 대상) —
    # 감싸진 토큰 안에 원문이 들어있는지로 확인한다.
    assert any("네" in tok for tok in op["argv"])


def test_relay_answer_rejects_unsafe_track_name():
    with pytest.raises(ValueError):
        ops.get("relay-answer", {"track": "../evil", "answer": "x"})


def test_relay_answer_rejects_track_name_with_trailing_newline():
    # `$`는 문자열 끝 개행 앞에서도 매치해 "demo\n"이 통과했다 — `\Z`로 고정 후 회귀 확인.
    with pytest.raises(ValueError):
        ops.get("relay-answer", {"track": "demo\n", "answer": "x"})


def test_relay_start_registered():
    op = ops.get("relay-start", {"track": "demo"})
    assert op["tier"] == "soft" and "demo" in op["argv"]


def test_relay_stop_registered():
    op = ops.get("relay-stop", {"track": "demo"})
    assert op["tier"] == "soft" and "demo" in op["argv"]


def test_relay_targets_tower_not_laptop():
    """옛 단언은 `RELAY_SSH_HOST in " ".join(argv)` 였는데, argv 를 그 값으로 만들었으니
    항진명제였다 — 실증: `WATCHDOG_RELAY_SSH=<사용자>@<노트북 주소>` 로 두고 돌려도 통과했다.
    relay 가 사는 곳(=타워)이 아니라 노트북으로 되돌아가는 회귀를 잡아야 한다.

    노트북 주소는 글자로 적지 않고, 루트 conftest 가 덮기 전에 laptop-run 설정에서 읽은
    `_REAL_LAPTOP_HOSTS` 와 대조한다(이슈 #1054) — 설정한 relay 대상이 노트북이어도 잡힌다.
    laptop-run 설정이 없는 머신에선 그 한 벌이 비어 주소 대조는 공허하다(별칭 대조만 남는다)."""
    op = ops.get("relay-start", {"track": "demo"})
    joined = " ".join(op["argv"])
    assert ops.RELAY_SSH_HOST                     # 빈 값이면 부정 단언이 공허하다
    assert ops.RELAY_SSH_HOST in op["argv"]
    laptop = sys.modules["conftest"]._REAL_LAPTOP_HOSTS
    assert argv_hosts(op["argv"], laptop) == []   # 노트북(laptop-run 설정의 호스트)으로 안 간다
    assert stray_ipv4(op["argv"], ops.RELAY_SSH_HOST) == []   # 대상 말고 손 박은 주소도 없다
    assert "esq-laptop" not in joined           # 노트북 별칭
    assert "lig-x1" not in joined


# --- C1: ssh 경계를 건너는 답 텍스트는 shlex.quote로 감싸야 원격 셸에서도 원문 그대로다 ---

def test_relay_answer_survives_shell_roundtrip_with_tricky_chars():
    """리뷰가 측정한 세 실패(괄호 syntax error·개행 뒤 줄이 명령으로 실행·따옴표 증발)를
    낳던 바로 그 문자 조합. ssh는 호스트 뒤 인자를 공백으로 이어붙여 원격 로그인 셸에
    통째로 넘기므로, 그 이어붙인 문자열을 셸처럼(shlex) 다시 파싱해도 답이 원문 그대로
    살아남아야 한다."""
    answer = '네 (A안)으로 가주세요 "확정" 입니다\n둘째 줄'
    op = ops.get("relay-answer", {"track": "demo", "answer": answer})
    argv = op["argv"]
    host_idx = argv.index(ops.RELAY_SSH_HOST)
    remote_cmd = " ".join(argv[host_idx + 1:])
    parsed = shlex.split(remote_cmd)
    assert answer in parsed


def test_relay_answer_argv_quotes_track_too():
    """트랙명은 TRACK_RE로 이미 안전하지만, quote는 해가 없고 한 클래스를 통째로 없앤다."""
    op = ops.get("relay-answer", {"track": "demo", "answer": "x"})
    assert shlex.quote("demo") in op["argv"]


# --- C4: detached 원격 프로세스는 표준출력을 로그 파일로 돌려야 캡처하는 쪽이 EOF를 받는다 ---

def test_relay_start_argv_redirects_to_track_log():
    op = ops.get("relay-start", {"track": "demo"})
    argv = op["argv"]
    assert ">>" in argv and "2>&1" in argv and "/dev/null" in argv
    log_path = argv[argv.index(">>") + 1]
    assert "demo" in log_path and log_path.endswith(".log")


def test_relay_answer_argv_redirects_to_track_log():
    op = ops.get("relay-answer", {"track": "demo", "answer": "네"})
    argv = op["argv"]
    assert ">>" in argv
    log_path = argv[argv.index(">>") + 1]
    assert "demo" in log_path and log_path.endswith(".log")


def test_relay_stop_argv_not_redirected():
    # stop은 detach 안 한다 — 캡처 그대로 받아도 된다(짧게 끝난다)
    op = ops.get("relay-stop", {"track": "demo"})
    assert ">>" not in op["argv"]


# --- R4(재리뷰): logs/ 디렉토리가 사라져 있어도 리다이렉션 전에 스스로 만든다 ---

def test_relay_start_argv_ensures_log_dir_before_setsid():
    op = ops.get("relay-start", {"track": "demo"})
    argv = op["argv"]
    assert "mkdir" in argv and "-p" in argv and "&&" in argv
    mkdir_i, and_i, setsid_i = argv.index("mkdir"), argv.index("&&"), argv.index("setsid")
    assert mkdir_i < and_i < setsid_i          # mkdir -p ... && setsid ... 순서
    log_dir_i = argv.index(ops.RELAY_LOG_DIR)
    assert mkdir_i < log_dir_i < and_i         # 대상 디렉토리는 mkdir과 && 사이


def test_relay_answer_argv_ensures_log_dir_before_setsid():
    op = ops.get("relay-answer", {"track": "demo", "answer": "네"})
    argv = op["argv"]
    assert "mkdir" in argv and "&&" in argv
    assert argv.index("mkdir") < argv.index("&&") < argv.index("setsid")


def test_relay_stop_argv_has_no_mkdir():
    # stop은 리다이렉션이 없으니 디렉토리도 필요 없다
    op = ops.get("relay-stop", {"track": "demo"})
    assert "mkdir" not in op["argv"]


# --- 등록 잔여 ②: 로그 회전(10MB 초과 시 .1로 밀어) ---

def test_relay_start_argv_rotates_oversized_log_before_launch():
    argv = ops._relay_start_argv("smoke")
    joined = " ".join(argv)
    log = f"{ops.RELAY_LOG_DIR}/smoke.log"
    assert f"$(wc -c < {log})" in joined
    assert f"-gt {ops.RELAY_LOG_MAX_BYTES}" in joined
    assert f"mv -f {log} {log}.1" in joined
    # 순서: mkdir → 회전 → setsid. 회전 불발이 기동을 못 막게 항상 참 서브셸.
    assert joined.index("mkdir") < joined.index("wc -c") < joined.index("setsid")
    assert "|| true )" in joined


def test_relay_answer_argv_rotates_log_too():
    argv = ops._relay_answer_argv("smoke", "답")
    joined = " ".join(argv)
    assert f"$(wc -c < {ops.RELAY_LOG_DIR}/smoke.log)" in joined


def test_rotate_threshold_is_10mb():
    assert ops.RELAY_LOG_MAX_BYTES == 10 * 1024 * 1024


# --- 트랙 카드 통합(2026-08-07) — 질문·답이 트랙 카드 안에 있다 ---

def test_render_relay_inlines_question_form():
    rows = [{"name": "demo", "question": "물음", "turn": 1, "verdict": "needs_input",
             "running": False, "pending": True, "answered": False, "cost_usd": 0.0}]
    html_out = console.render_relay(rows, "tok")
    assert "물음" in html_out
    assert 'action="/pending"' in html_out          # POST 엔드포인트는 유지된다
    assert 'name="answer"' in html_out
    assert "width=device-width" in html_out


def test_render_relay_escapes_question_html():
    rows = [{"name": "demo", "question": "<script>x</script>", "turn": 2,
             "verdict": "needs_input", "running": False, "pending": True,
             "answered": False, "cost_usd": 1.0}]
    html_out = console.render_relay(rows, "tok")
    # 페이지 껍데기가 자체 <script>(제출 가드·fragment 로더)를 싣게 되면서
    # '<script> 전무' 단언은 못 쓴다 — 질문 페이로드가 그대로 나오는지로 잰다.
    assert "<script>x</script>" not in html_out
    assert "&lt;script&gt;x&lt;/script&gt;" in html_out


def test_render_relay_shows_delivering_state_without_form():
    """답 저장 후 판이 뜨기까지 ~60초 — 이 구간을 '전달 중'으로 말해야 제출이 먹혔는지
    안다(2026-08-06 실사용 구멍). 이때 답 폼은 그리지 않는다(이미 저장된 답이 있다)."""
    rows = [{"name": "demo", "turn": 3, "verdict": "needs_input", "running": False,
             "pending": True, "answered": True, "cost_usd": 1.0}]
    out = console.render_relay(rows, "tok")
    assert "전달" in out
    assert "<textarea" not in out


def test_render_relay_needs_input_without_card_is_not_a_contradiction():
    """verdict 가 needs_input 인데 pending 카드가 없는 상태 — 옛 화면은 트랙 페이지가
    '판단을 기다린다'고 말하면서 대기함은 비어 있는 모순을 그렸다(실사용 피드백의
    근원). 이제 카드가 그 상태를 직접 설명해야 한다."""
    rows = [{"name": "demo", "turn": 6, "verdict": "needs_input", "running": False,
             "pending": False, "answered": False, "cost_usd": 3.5}]
    out = console.render_relay(rows, "tok")
    assert "needs_input" not in out                  # 구현 어휘를 사람에게 내밀지 않는다
    assert "시작" in out and "처리됐다" in out


def test_parse_relay_status_handles_garbage():
    assert console.parse_relay_status("not json") == []


def test_parse_relay_status_reads_rows():
    raw = json.dumps([{"name": "demo", "turn": 3, "verdict": "needs_input",
                       "session": "s", "cost_usd": 2.0, "pending": True, "running": False}])
    rows = console.parse_relay_status(raw)
    assert rows[0]["name"] == "demo" and rows[0]["turn"] == 3


# --- fetch_pending_question / fetch_relay_status: 1라운드 결함(호스트 누락 슬라이싱) 재발 방지 ---
# 반드시 subprocess.run에 실제로 전달된 argv(call_args)를 검사한다 — 설정한 stdout이 아니라
# console이 만든 명령 자체를 대조해야 "인자가 없어도 통과"하는 가짜 테스트가 안 된다.

class _R:
    def __init__(self, stdout="", returncode=0):
        self.stdout = stdout
        self.stderr = ""
        self.returncode = returncode


def test_fetch_pending_question_argv_reaches_host_and_cat(monkeypatch):
    calls = {}

    def fake_run(argv, **kw):
        calls["argv"] = argv
        return _R(stdout=json.dumps({"question": "질문 있음"}))

    monkeypatch.setattr(console.subprocess, "run", fake_run)
    q = console.fetch_pending_question("demo")
    argv = calls["argv"]
    assert argv[0] == "ssh"
    assert console.RELAY_SSH[-1] in argv                # ssh 옵션 뒤 실제 호스트가 argv에 있다
    assert argv[-2] == "cat"
    assert "demo" in argv[-1]                            # 경로에 트랙명 포함
    assert q == "질문 있음"


def test_fetch_relay_status_argv_includes_host(monkeypatch):
    calls = {}

    def fake_run(argv, **kw):
        calls["argv"] = argv
        return _R(stdout="[]")

    monkeypatch.setattr(console.subprocess, "run", fake_run)
    console.fetch_relay_status()
    assert console.RELAY_SSH[-1] in calls["argv"]


def test_fetch_pending_question_malformed_json_returns_empty(monkeypatch):
    monkeypatch.setattr(console.subprocess, "run", lambda argv, **kw: _R(stdout="not json"))
    assert console.fetch_pending_question("demo") == ""


def test_fetch_pending_question_empty_stdout_returns_empty(monkeypatch):
    monkeypatch.setattr(console.subprocess, "run", lambda argv, **kw: _R(stdout=""))
    assert console.fetch_pending_question("demo") == ""


def test_fetch_pending_question_non_object_json_returns_empty(monkeypatch):
    # 유효한 JSON이지만 dict가 아닌 값(list) — .get 호출 전 타입 확인이 없으면 크래시
    monkeypatch.setattr(console.subprocess, "run",
                        lambda argv, **kw: _R(stdout=json.dumps([1, 2, 3])))
    assert console.fetch_pending_question("demo") == ""


def test_fetch_pending_question_rejects_unsafe_track_without_ssh_call(monkeypatch):
    called = {"n": 0}

    def fake_run(argv, **kw):
        called["n"] += 1
        return _R(stdout="{}")

    monkeypatch.setattr(console.subprocess, "run", fake_run)
    assert console.fetch_pending_question("../evil") == ""
    assert called["n"] == 0  # 검증 실패 시 원격 호출 자체가 안 나가야 한다(경로 조립 전 차단)


# --- /relay 화면 ---

def test_render_relay_lists_tracks_with_buttons():
    rows = [{"name": "demo", "turn": 3, "verdict": "continue", "running": True,
             "pending": False, "cost_usd": 2.5}]
    out = console.render_relay(rows, "tok")
    assert "demo" in out
    assert 'name="name" value="relay-start"' in out
    assert 'name="name" value="relay-stop"' in out
    assert "width=device-width" in out


def test_render_relay_escapes_track_name():
    rows = [{"name": "<b>x</b>", "turn": 0, "verdict": None, "running": False,
             "pending": False, "cost_usd": 0.0}]
    assert "<b>x</b>" not in console.render_relay(rows, "tok")


def test_render_relay_shows_cost():
    rows = [{"name": "demo", "turn": 3, "verdict": "continue", "running": True,
             "pending": False, "cost_usd": 2.5}]
    assert "2.5" in console.render_relay(rows, "tok")


def _button_disabled(html_out, action_value):
    """action_value(예: "relay-start")를 담은 hidden name="name" 필드 바로 뒤에 오는
    그 폼의 <button>이 disabled인지 반환한다. 페이지 전체에 "disabled" 문자열이
    있는지가 아니라 — 그 값을 가진 폼(버튼) 자신에 disabled가 실제로 붙었는지를
    본다. `.*?`(non-greedy) + DOTALL로 hidden 필드 다음에 나오는 **첫** <button>
    태그만 매치해 같은 폼 안의 버튼과 짝짓는다."""
    m = re.search(
        r'name="name" value="' + re.escape(action_value) + r'".*?<button type="submit"( disabled)? ',
        html_out, re.DOTALL)
    assert m, f"{action_value} 폼을 찾지 못했다: {html_out!r}"
    return m.group(1) is not None


def test_render_relay_running_disables_start_keeps_stop_enabled():
    rows = [{"name": "demo", "turn": 3, "verdict": "continue", "running": True,
             "pending": False, "cost_usd": 2.5}]
    out = console.render_relay(rows, "tok")
    assert _button_disabled(out, "relay-start") is True
    assert _button_disabled(out, "relay-stop") is False


def test_render_relay_stopped_keeps_start_enabled_and_stop_never_disabled():
    """C2-3 — 정지는 어떤 상태에서도 disabled 하지 않는다. running 판정(lock_alive)이
    틀려도(예: 락이 죽은 것처럼 보이지만 실은 도는 중) 유일한 kill switch 가 사라지면
    안 된다 — 불필요한 정지는 공짜지만, 못 누르는 정지는 밤새 헛도는 비용을 낸다."""
    rows = [{"name": "demo", "turn": 3, "verdict": "continue", "running": False,
             "pending": False, "cost_usd": 2.5}]
    out = console.render_relay(rows, "tok")
    assert _button_disabled(out, "relay-start") is False
    assert _button_disabled(out, "relay-stop") is False


def test_render_relay_stop_never_disabled_even_when_running():
    rows = [{"name": "demo", "turn": 3, "verdict": "continue", "running": True,
             "pending": False, "cost_usd": 2.5}]
    out = console.render_relay(rows, "tok")
    assert _button_disabled(out, "relay-stop") is False


# --- 조용한 실패: "못 물어봤다"와 "트랙이 없다"의 구분 (2026-08-05 실증된 결함) ---
# 결함 재현: ssh 가 실패하면 stdout 이 비고 빈 목록이 되어, /relay 는 "등록된 트랙이
# 없습니다", /pending 은 "판단 대기 중인 트랙이 없습니다" 라고 단언했다. 폰에서 그 화면은
# '아무 일 없음'으로 읽혀, 답을 기다리며 멈춘 판을 밤새 못 알아챈다.

def test_fetch_relay_status_raises_when_ssh_fails(monkeypatch):
    r = _R(stdout="", returncode=255)
    r.stderr = "ssh: connect to host esq-tower port 22: No route to host"
    monkeypatch.setattr(console.subprocess, "run", lambda argv, **kw: r)
    with pytest.raises(console.RelayUnreachable) as ei:
        console.fetch_relay_status()
    assert "No route to host" in str(ei.value)


def test_fetch_relay_status_raises_when_output_is_not_json(monkeypatch):
    """rc==0 인데 JSON 이 아닌 경우도 실패다 — 로그인 배너·relay.py 파손 등."""
    monkeypatch.setattr(console.subprocess, "run",
                        lambda argv, **kw: _R(stdout="Welcome to Ubuntu\n"))
    with pytest.raises(console.RelayUnreachable):
        console.fetch_relay_status()


def test_fetch_relay_status_raises_when_json_is_not_a_list(monkeypatch):
    monkeypatch.setattr(console.subprocess, "run",
                        lambda argv, **kw: _R(stdout='{"name":"demo"}'))
    with pytest.raises(console.RelayUnreachable):
        console.fetch_relay_status()


def test_fetch_relay_status_empty_list_is_not_an_error(monkeypatch):
    """진짜로 트랙이 없는 것은 실패가 아니다 — 이 경계를 지워버리면 안 된다."""
    monkeypatch.setattr(console.subprocess, "run", lambda argv, **kw: _R(stdout="[]"))
    assert console.fetch_relay_status() == []


def test_render_relay_error_does_not_claim_no_tracks():
    out = console.render_relay([], "tok", error="ssh 실패: No route to host")
    assert "물어보지 못했다" in out
    assert "No route to host" in out
    assert "등록된 트랙이 없습니다" not in out


def test_render_relay_empty_still_says_no_tracks_when_reachable():
    """양 상태 매트릭스 — 실패를 구분하느라 '정말 없음'까지 잃으면 반대 회귀다."""
    out = console.render_relay([], "tok")
    assert "등록된 트랙이 없습니다" in out
    assert "물어보지 못했다" not in out


def test_track_face_expired_outranks_answered():
    face, guide, ask = console._track_face(
        {"name": "t", "pending": True, "answered": True, "expired": True})
    assert "묵은 답" in face or "만료" in face
    assert ask is True  # 재확인 폼을 그린다


def test_render_relay_expired_card_prefills_old_answer():
    rows = [{"name": "t", "turn": 3, "verdict": "needs_input", "cost_usd": 0,
             "tokens": {}, "pending": True, "answered": True, "expired": True,
             "running": False, "question": "질문?", "old_answer": "옛 답"}]
    html = console.render_relay(rows, token="tok")
    assert "옛 답" in html and "<textarea" in html


def test_render_relay_escapes_old_answer_html():
    """old_answer는 원격 파일 derived input — 활성 HTML이 textarea 내용으로 들어오면
    반드시 이스케이프돼 XSS를 막아야 한다. 폼이 </textarea>로 인해 깨질 수도 있다."""
    rows = [{"name": "t", "turn": 3, "verdict": "needs_input", "cost_usd": 0,
             "tokens": {}, "pending": True, "answered": True, "expired": True,
             "running": False, "question": "질문?",
             "old_answer": "<script>alert(1)</script></textarea>"}]
    html_out = console.render_relay(rows, token="tok")
    # 실제 payload 태그들은 이스케이프돼야 한다
    assert "<script>alert(1)</script>" not in html_out
    assert "&lt;script&gt;" in html_out
    assert "&lt;/textarea&gt;" in html_out
    # textarea 폼이 정상 종료돼야 한다 (form action="/pending")
    assert 'action="/pending"' in html_out
    assert "placeholder=" in html_out
    assert html_out.count("</textarea>") >= 1  # 최소한 폼 닫기 태그는 있어야 한다


def test_fetch_pending_returns_full_dict(monkeypatch):
    import json as _json

    def fake_run(cmd, **kw):
        class P:
            stdout = _json.dumps({"question": "q", "answer": "a"})
            returncode = 0
        return P()
    monkeypatch.setattr(console.subprocess, "run", fake_run)
    d = console.fetch_pending("smoke")
    assert d["question"] == "q" and d["answer"] == "a"
    assert console.fetch_pending("bad name") == {}  # TRACK_RE 미통과는 ssh 없이 빈 dict


# --- 자동 갱신: 입력을 잡아먹지 않는 조건부 refresh ---

def test_relay_autorefreshes_only_when_nothing_to_type():
    """답 폼이 그려져 있으면 meta refresh 를 켜면 안 된다 — 쓰던 답이 날아간다.
    (옛 /pending 의 규칙 — 통합하며 트랙 화면이 물려받았다.)"""
    rows = [{"name": "demo", "pending": True, "answered": False, "turn": 2,
             "question": "무엇을?", "cost_usd": 0.0}]
    filled = console.render_relay(rows, "tok")
    assert "http-equiv" not in filled.lower()
    assert "<textarea" in filled


def test_relay_screen_autorefreshes():
    rows = [{"name": "demo", "running": True, "turn": 1, "cost_usd": 0.5}]
    assert "http-equiv" in console.render_relay(rows, "tok").lower()


def test_relay_autorefreshes_while_delivering():
    """'전달 중'은 입력이 없으니 갱신해도 안전하다 — 갱신돼야 '도는 중'으로 넘어가는
    걸 사람이 본다."""
    rows = [{"name": "demo", "pending": True, "answered": True, "turn": 2,
             "cost_usd": 0.0}]
    assert "http-equiv" in console.render_relay(rows, "tok").lower()


# --- 대시보드 트랙 요약 ---

def _snap():
    return {"ts": 1781478000,
            "checks": [{"name": "disk", "ok": True, "severity": "info", "detail": "42%"}]}


def test_dashboard_shows_track_summary_without_cost():
    """누적 비용은 `/relay` 화면의 값이다 — 현황 relay 행에서는 걷었다(이슈 #20163 시안 3회차)."""
    rows = [{"name": "nightly", "running": True, "turn": 7, "cost_usd": 8.42},
            {"name": "smoke", "running": False, "pending": False, "cost_usd": 3.1495}]
    out = console.render_dashboard(_snap(), rows, None)
    assert "트랙 2(nightly)" in out and "11.5695" not in out


def test_dashboard_flags_waiting_track():
    rows = [{"name": "smoke", "running": False, "pending": True, "cost_usd": 1.0}]
    out = console.render_dashboard(_snap(), rows, None)
    assert "판단 대기" in out


def test_dashboard_survives_relay_failure_and_says_so(monkeypatch):
    """relay 조회 실패가 대시보드 전체를 막지 않는다 — 감시 점검은 로컬에서 온다."""
    fake_infra(monkeypatch)   # 현황 제공자 대역 — 관제소 레인엔 개인 home 이 없다
    out = console.render_dashboard(_snap(), None, "ssh 실패: timeout")
    assert "disk" in out and "42%" in out          # 점검은 그대로 보인다
    assert "물어보지 못했다" in out                  # 실패는 실패로 보인다
    assert "등록된 트랙이 없다" not in out


def test_relay_host_default_is_empty():
    """relay 호스트를 안 준 자리는 남의 호스트로 ssh 하지 않는다(이슈 #20089 — 옛 기본값은 소유자 호스트였다)."""
    import subprocess
    env = {k: v for k, v in os.environ.items() if k != "WATCHDOG_RELAY_SSH"}
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = subprocess.run([sys.executable, "-c", "import ops; print(repr(ops.RELAY_SSH_HOST))"],
                         cwd=root, env=env, capture_output=True, text=True, timeout=30)
    assert out.stdout.strip() == "''", out.stderr


def test_dashboard_relay_off_is_quiet(monkeypatch):
    """relay 를 안 쓰는 자리는 경고가 아니라 「안 씀」 한 장이다(이슈 #20089)."""
    fake_infra(monkeypatch)
    out = console.render_dashboard(_snap(), console.RELAY_OFF, None)
    assert "안 씀" in out and "WATCHDOG_RELAY_SSH" in out
    assert "물어보지 못했다" not in out


# ── ⑧ 동작 spec 의 after·back(판 C Task 1) ─────────────────────────────────

def test_handle_op_runs_after_hook(monkeypatch, capsys):
    """spec 의 `after` 는 실행 결과와 무관하게 실행 뒤 한 번 불린다(claude-switch 의 캐시
    무효화 자리). after 의 예외는 결과 화면을 막지 않고 stderr 한 줄로 남는다."""
    calls = []
    monkeypatch.setattr(ops, "CATALOG", {
        "x-ok": {"tier": "soft", "call": lambda: ("done", 0),
                 "after": lambda: calls.append("ok")},
        "x-fail": {"tier": "soft", "call": lambda: ("nope", 1),
                   "after": lambda: calls.append("fail")},
        "x-boom": {"tier": "soft", "call": lambda: ("done", 0),
                   "after": lambda: 1 / 0},
    })
    monkeypatch.setattr(console, "_read_token", lambda: "T")
    code, body = console.handle_op("T", "x-ok", {}, confirm=False)
    assert code == 200 and "실행됨" in body
    code, body = console.handle_op("T", "x-fail", {}, confirm=False)
    assert code == 200 and "실패" in body
    assert calls == ["ok", "fail"]
    code, body = console.handle_op("T", "x-boom", {}, confirm=False)
    assert code == 200 and "실행됨" in body
    assert "x-boom" in capsys.readouterr().err


def test_confirm_back_link_comes_from_op_spec(monkeypatch):
    """확인 화면의 「취소 — 돌아가기」는 spec 의 `back` 으로 간다. spec 에 없으면 콘솔은
    기본값을 만들지 않는다 — 출발 화면을 모르는 동작은 history.back() 갈래다(G6-21)."""
    monkeypatch.setattr(ops, "CATALOG", {
        "x-back": {"tier": "hard", "argv": ["true"], "back": "/issues"},
        "x-nowhere": {"tier": "hard", "argv": ["true"]},
    })
    _c, body = console.handle_confirm("x-back", token="T")
    m = re.search(r'<p class="meta"><a [^>]*>[^<]*(<span[^>]*>[^<]*</span>)?'
                  r'\s*취소 — 돌아가기</a>', body)
    assert m and 'href="/issues"' in m.group(0) and "history.back()" not in m.group(0)
    _c, body = console.handle_confirm("x-nowhere", token="T")
    m = re.search(r'<p class="meta"><a [^>]*>[^<]*(<span[^>]*>[^<]*</span>)?'
                  r'\s*취소 — 돌아가기</a>', body)
    assert m and "history.back()" in m.group(0)


# ── 표로 온 요청(이슈 #20059 판 1) — CORS 머리와 사외 화면 미리보기 `/screen/` ─────────────────────────────
# 문지기가 표 주소로 온 요청을 넘기며 `X-Watchdog-Relay-Ticket` 을 싣는다. 콘솔은 그 머리를 사외 길(`RelayAddr`)로 온 요청에서만
# 믿는다 — 사내 요청은 로그인 없이 답하므로 같은 머리를 꾸며 실어도 CORS 도 `/screen/` 도 안 열린다(Review Focus 4).
import email.message  # noqa: E402
import http.client  # noqa: E402

import codeview  # noqa: E402
import config  # noqa: E402
import isolate  # noqa: E402
import relayproto  # noqa: E402
import tlsserve  # noqa: E402
from helpers import RELAY_PREFIX, LiveConsole, PREVIEW_DOC as DOC, relay_request as _relay  # noqa: E402

TICKET = "0123456789abcdef0123456789abcdef"
ORIGIN = "https://out.example"
SCREEN_Q = "?w2xPath=%2Fsetting%2FauditLog.xml"


class _FakeHandler:
    def __init__(self, addr, ticket=None):
        self.client_address = addr
        self.headers = email.message.Message()
        if ticket is not None:
            self.headers[relayproto.H_TICKET] = ticket


def test_relay_ticket_only_on_relay_and_only_well_formed():
    relay = tlsserve.RelayAddr(3, RELAY_PREFIX, ORIGIN)
    assert tlsserve.relay_ticket(_FakeHandler(relay, TICKET)) == TICKET
    assert tlsserve.relay_ticket(_FakeHandler(relay)) == ""
    for bad in ("0123", TICKET.upper(), TICKET + "0", TICKET + "\n", "../" + TICKET[3:], ""):
        assert tlsserve.relay_ticket(_FakeHandler(relay, bad)) == "", bad
    # 사내 요청은 머리를 꾸며 실어도 빈 값이다
    assert tlsserve.relay_ticket(_FakeHandler(("192.0.2.5", 5000), TICKET)) == ""
    assert tlsserve.relay_ticket(object()) == ""


class _FakeViewer(_FakeHandler):
    def __init__(self, addr, viewer=None):
        super().__init__(addr)
        if viewer is not None:
            self.headers[relayproto.H_VIEWER] = viewer


def test_relay_viewer_only_on_relay_and_only_well_formed():
    """보는 사람(`X-Watchdog-Relay-Viewer`, 이슈 #20059 판 2)도 표와 같은 꼴 — 중계 요청에서만, 꼴이 맞을 때만."""
    relay = tlsserve.RelayAddr(3, RELAY_PREFIX, ORIGIN)
    assert tlsserve.relay_viewer(_FakeViewer(relay, TICKET)) == TICKET
    assert tlsserve.relay_viewer(_FakeViewer(relay)) == ""
    for bad in ("0123", TICKET.upper(), TICKET + "0", TICKET + "\n", "../" + TICKET[3:], ""):
        assert tlsserve.relay_viewer(_FakeViewer(relay, bad)) == "", bad
    assert tlsserve.relay_viewer(_FakeViewer(("192.0.2.5", 5000), TICKET)) == ""
    assert tlsserve.relay_viewer(object()) == ""


def test_request_ticket_set_and_cleared_with_the_prefix():
    try:
        config.set_request_base(RELAY_PREFIX, ORIGIN, TICKET)
        assert config.request_ticket() == TICKET
        config.set_request_base(RELAY_PREFIX, ORIGIN)
        assert config.request_ticket() == ""
        config.set_request_base(RELAY_PREFIX, ORIGIN, TICKET)
    finally:
        config.set_request_base(None)
    assert config.request_ticket() == ""


def _inside(lc, path, headers=None):
    host, port = lc.srv.server_address[:2]
    c = http.client.HTTPConnection(host, port, timeout=10)
    try:
        c.request("GET", path, headers=headers or {})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally:
        c.close()


def test_ticket_relay_response_carries_cors_and_inside_stays_byte_identical(preview_snap, relay_srv):
    codeview.get_snap("edge", preview_snap.sha)
    path = f"/code/edge/{preview_snap.sha}/preview/{DOC}/index.html"
    status, h, body = _relay(relay_srv, "GET", path, {relayproto.H_TICKET: TICKET}, origin=ORIGIN)
    assert status == 200 and "화면" in body.decode()
    assert h["access-control-allow-origin"] == "*"
    exposed = [n.strip() for n in h["access-control-expose-headers"].split(",")]
    for name in ("Content-Type", "Content-Security-Policy", "Referrer-Policy", "X-Content-Type-Options",
                 "Content-Length"):
        assert name in exposed, (name, exposed)
    assert "allow-same-origin" not in h["content-security-policy"]
    # 표 없는 사외 요청은 CORS 가 없다
    status, h, _b = _relay(relay_srv, "GET", path, origin=ORIGIN)
    assert status == 200 and "access-control-allow-origin" not in h
    # 사내 요청은 같은 머리를 실어도 없다 — 머리·본문이 머리 없는 요청과 같다(날짜만 뺀다)
    with LiveConsole() as lc:
        s1, h1, b1 = _inside(lc, path)
        s2, h2, b2 = _inside(lc, path, {relayproto.H_TICKET: TICKET})
    h1.pop("date", None)
    h2.pop("date", None)
    assert (s1, h1, b1) == (s2, h2, b2) and s1 == 200
    assert not any(k.startswith("access-control-") for k in h2)


def test_screen_route_serves_the_host_document_only_to_ticket_relay(preview_snap, relay_srv):
    sha = preview_snap.sha
    path = f"/screen/edge/{sha}/websquare/__preview_host__.html" + SCREEN_Q
    status, h, body = _relay(relay_srv, "GET", path, {relayproto.H_TICKET: TICKET}, origin=ORIGIN)
    assert status == 200, body[:300]
    front = f"{ORIGIN}{RELAY_PREFIX}/~{TICKET}/screen/edge/{sha}/"
    assert h["content-security-policy"] == isolate.csp(front)
    assert h["referrer-policy"] == "no-referrer"
    assert h["x-content-type-options"] == "nosniff"
    assert h["access-control-allow-origin"] == "*"
    ctx = f"{RELAY_PREFIX}/~{TICKET}/screen/edge/{sha}"
    text = body.decode("utf-8")
    assert f'var CTX = "{ctx}", API = "{ctx}"' in text
    assert "/p/edge/" not in text
    # 엔진 번들도 같은 갈래로 나간다
    status, h, js = _relay(relay_srv, "GET", f"/screen/edge/{sha}/websquare/_websquare_/wbd_R1564_babel_main.js",
                           {relayproto.H_TICKET: TICKET}, origin=ORIGIN)
    assert status == 200 and js == b"/* engine */\n" and h["access-control-allow-origin"] == "*"
    # 표 없는 사외 요청·사내 요청(머리를 꾸며 실어도)은 없는 주소다
    status, _h, _b = _relay(relay_srv, "GET", path, origin=ORIGIN)
    assert status == 404
    # 바깥 origin 을 모르면 경로뿐인 CSP 출처를 내지 않고 404 다
    status, h, _b = _relay(relay_srv, "GET", path, {relayproto.H_TICKET: TICKET})
    assert status == 404 and "content-security-policy" not in h
    with LiveConsole() as lc:
        status, h, _b = _inside(lc, path, {relayproto.H_TICKET: TICKET})
    assert status == 404 and "content-security-policy" not in h


def test_screen_route_folds_bad_paths_into_404(preview_snap, relay_srv):
    sha = preview_snap.sha
    for bad in (f"/screen/edge/{sha[:12]}/websquare/__preview_host__.html{SCREEN_Q}",
                f"/screen/nope/{sha}/websquare/__preview_host__.html{SCREEN_Q}",
                f"/screen/edge/{sha}/..%2F..%2Fconfig/SiteA/logback-spring-prod.xml",
                f"/screen/edge/{sha}/../../config/SiteA/logback-spring-prod.xml",
                f"/screen/edge/{sha}/link.js",
                f"/screen/edge/{sha}/websquare/__preview_host__.html?w2xPath=..%2Fx.xml",
                f"/screen/edge/{sha}",
                "/screen/edge"):
        status, _h, body = _relay(relay_srv, "GET", bad, {relayproto.H_TICKET: TICKET}, origin=ORIGIN)
        assert status == 404, (bad, status)
        assert b"s3cr3t" not in body, bad


def test_ticket_relay_folds_unsandboxed_pages_into_plain_404(preview_snap, relay_srv, monkeypatch):
    """표 앞부분 안이어도 격리 머리(sandbox CSP) 없는 응답(콘솔 오류 화면·예외 화면)은 글 없는 404 다 — 그 화면은
    쓰기 토큰을 품고 CORS `*` 가 붙어, 표만 가진 쪽이 쿠키 없이 읽는다(이슈 #20059 판 1 리뷰 Important)."""
    import ui
    monkeypatch.setattr(ui, "_page_token", lambda: "s3cr3t-write-token")
    codeview.get_snap("edge", preview_snap.sha)
    sha = preview_snap.sha
    for path in (f"/code/edge/{sha}/preview/{DOC}/nope.html", f"/code/edge/{sha}/preview/{DOC}/a.zz",
                 "/issues/1/report/1/a/nope.html"):
        status, h, body = _relay(relay_srv, "GET", path, {relayproto.H_TICKET: TICKET}, origin=ORIGIN)
        assert status == 404, (path, status)
        assert body == b"" and h["content-type"].startswith("text/plain"), (path, body[:200])
        assert h["x-content-type-options"] == "nosniff"
        assert b"s3cr3t" not in body and b"data-token" not in body
    # 같은 경로라도 표 없는 사외 요청(로그인 쿠키로 온 것)은 지금 그대로 콘솔 화면이다
    status, _h, body = _relay(relay_srv, "GET", f"/code/edge/{sha}/preview/{DOC}/nope.html", origin=ORIGIN)
    assert status == 404 and b"<html" in body.lower()
    # 정상 미리보기는 그대로 200 이다
    status, h, _b = _relay(relay_srv, "GET", f"/code/edge/{sha}/preview/{DOC}/index.html",
                           {relayproto.H_TICKET: TICKET}, origin=ORIGIN)
    assert status == 200 and "sandbox" in h["content-security-policy"]


def test_page_token_is_empty_under_ticket(monkeypatch):
    """표로 온 요청에는 화면이 쓰기 토큰을 싣지 않는다 — 오류 화면 접기와 별개인 방어 한 겹(리뷰 Important)."""
    import auth
    monkeypatch.setattr(auth, "_shared_token", lambda: "s3cr3t-write-token")
    try:
        config.set_request_base(RELAY_PREFIX, ORIGIN, TICKET)
        assert auth.page_token() == ""
        config.set_request_base(RELAY_PREFIX, ORIGIN)
        assert auth.page_token() == "s3cr3t-write-token"
    finally:
        config.set_request_base(None)
    assert auth.page_token() == "s3cr3t-write-token"


def test_ticket_preview_pending_snapshot_is_isolated_refresh(preview_snap, relay_srv, monkeypatch):
    """표로 연 미리보기가 「스냅샷 준비 중」이면 격리 머리를 단 짧은 새로고침 문서다 — 콘솔 크롬(`ui.page`)이면 접기가
    빈 404 로 만들어 iframe 이 다시 오지 않는다(이슈 #20059 판 1 Minor, 판 3 Task 5). 사내 요청은 지금처럼 콘솔 화면이다."""
    import time

    import codecache
    import ui
    monkeypatch.setattr(ui, "_page_token", lambda: "s3cr3t-write-token")
    monkeypatch.setattr(codeview, "get_snap", lambda *_a: codecache.Pending(since=time.time()))
    path = f"/code/edge/{preview_snap.sha}/preview/{DOC}/index.html"
    status, h, body = _relay(relay_srv, "GET", path, {relayproto.H_TICKET: TICKET}, origin=ORIGIN)
    assert status == 200, body[:200]
    assert isolate.sandboxed(list(h.items()))
    assert h["referrer-policy"] == "no-referrer" and h["access-control-allow-origin"] == "*"
    assert b'<meta http-equiv="refresh" content="3">' in body
    assert b"s3cr3t" not in body and b"data-token" not in body
    # 사내 요청은 콘솔 화면(새로고침 크롬) 그대로다
    with LiveConsole() as lc:
        s_in, h_in, b_in = _inside(lc, path)
    assert s_in == 200 and "content-security-policy" not in h_in and "준비 중".encode() in b_in
    # 시한을 넘긴 잠금이면 같은 격리 문서지만 새로고침하지 않는다
    monkeypatch.setattr(codeview, "get_snap", lambda *_a: codecache.Pending(since=0))
    status, h, body = _relay(relay_srv, "GET", path, {relayproto.H_TICKET: TICKET}, origin=ORIGIN)
    assert status == 200 and isolate.sandboxed(list(h.items()))
    assert b"refresh" not in body and "오래 걸린다".encode() in body


# ── 손님(이슈 #20059 판 4) — 주인이 공유한 `/show/<열쇠>/` 하나만 ──────────────────────────────────────────────
# 양쪽으로 잰다. 손님의 요청은 `/show/<열쇠>/` 처리기만 답한다. 그 밖의 들머리(라우트 표·옛 사슬·자산·SSE·본문 읽기·413·302·
# 예외 화면)는 손님에게 닿기 전에 `Handler._guest_refused` 가 글 없는 404 로 끝낸다.
GUEST_KEY = "ab" * 16
GUEST_HDRS = {relayproto.H_TICKET: TICKET, relayproto.H_VIEWER: "fedcba9876543210" * 2, relayproto.H_GUEST: "1"}


class _FakeGuest(_FakeHandler):
    def __init__(self, addr, value=None):
        super().__init__(addr)
        if value is not None:
            self.headers[relayproto.H_GUEST] = value


def test_relay_guest_only_on_relay_and_only_exactly_one():
    relay = tlsserve.RelayAddr(3, RELAY_PREFIX, ORIGIN)
    assert tlsserve.relay_guest(_FakeGuest(relay, "1")) is True
    assert tlsserve.relay_guest(_FakeGuest(relay)) is False
    for other in ("", "0", "01", "11", "true", "1 ", "1,1"):
        assert tlsserve.relay_guest(_FakeGuest(relay, other)) is False, other
    # 사내 요청은 같은 머리를 실어도 손님이 아니다
    assert tlsserve.relay_guest(_FakeGuest(("192.0.2.5", 5000), "1")) is False
    assert tlsserve.relay_guest(object()) is False


@pytest.fixture
def past_gate(monkeypatch):
    """문 뒤의 자리(봉한 번호 넘김·라우트 표 찾기·413 판정·본문 읽기·`/show/` 처리기)에 닿은 것을 적는다. 정확 경로 `/show` 는
    닿은 것을 적는 대역이 답한다 — 진짜 목록과 끄기는 `tests/test_showpage.py` 가 같은 손님 요청으로 잰다."""
    import routes
    import showroute
    seen = []

    def page(handler, u, _arg):
        seen.append("route " + u.path)
        handler._send_bytes(200, b"list", "text/plain; charset=utf-8", showroute.base_headers(ORIGIN + "/"))

    def with_show_row(reg, method):
        real, row = reg.resolve, routes.Route(method, "exact", "/show", page)

        def resolve(m, path):
            seen.append(f"resolve {m} {path}")
            return row if path == "/show" else real(m, path)
        monkeypatch.setattr(reg, "resolve", resolve)

    def spy(owner, name):
        real = getattr(owner, name)

        def wrapped(*a, **kw):
            seen.append(name)
            return real(*a, **kw)
        monkeypatch.setattr(owner, name, wrapped)

    def show(handler, method, u, _length):
        seen.append(f"show {method} {u.path}")
        showroute.send_error(handler, showroute.front(handler, GUEST_KEY), 404, "처리기")
        return 404

    with_show_row(console.GET_ROUTES, "GET")
    with_show_row(console.POST_ROUTES, "POST")
    spy(console, "parse_post_length")
    spy(console.Handler, "_relay_unrewrite_body")
    spy(console.Handler, "_forward_sealed")
    monkeypatch.setattr(showroute, "handle", show)
    return seen


@pytest.mark.parametrize("method,path", [
    ("GET", "/"), ("GET", "/issues"), ("GET", "/issues/1"), ("GET", "/show"), ("GET", "/show/"), ("GET", "/show?x=1"),
    ("GET", f"/show/{GUEST_KEY}"), ("GET", "/show/nope/x"), ("GET", f"/show/{GUEST_KEY.upper()}/"),
    ("GET", f"/show//{GUEST_KEY}/"), ("GET", f"/sh%6fw/{GUEST_KEY}/"), ("GET", f"/x/../show/{GUEST_KEY}/"),
    ("GET", f"http://h/show/{GUEST_KEY}/"), ("GET", f"/code/edge/{'0' * 40}/preview/x.html"),
    ("GET", f"/screen/edge/{'0' * 40}/websquare/x.js"), ("GET", "/assets/0.css"), ("GET", "/favicon.ico"),
    ("GET", "/search/stream?q=a"), ("GET", "/fresh?wait=1"), ("GET", "/pending"), ("GET", "/confirm?name=x"),
    ("GET", "/no-such"),
    ("POST", "/show"), ("POST", "/show/"), ("POST", f"/show/{GUEST_KEY}"), ("POST", "/api/show/list"), ("POST", "/op"),
    ("POST", "/relay/on"), ("POST", "/perm/k/answer"), ("POST", "/issues/1/log"), ("POST", "/no-such"),
])
def test_guest_outside_show_key_is_refused_before_dispatch(relay_srv, past_gate, monkeypatch, method, path):
    monkeypatch.setattr(console, "_read_token", lambda: "s3cr3t-write-token")
    hdrs = {"X-Watchdog-Token": "s3cr3t-write-token", "Content-Type": "application/x-www-form-urlencoded"}
    body = b"token=s3cr3t-write-token" if method == "POST" else b""
    for guest in (GUEST_HDRS, {relayproto.H_GUEST: "1"}):          # 표가 없어도 같다 — `_send_bytes` 의 접기에 기대지 않는다
        status, h, got = _relay(relay_srv, method, path, {**hdrs, **guest}, body, origin=ORIGIN)
        assert (status, got) == (404, b""), (path, got[:200])
        assert h["content-type"].startswith("text/plain") and "location" not in h
        assert past_gate == [], path


def test_the_same_requests_reach_dispatch_without_the_guest_header(relay_srv, past_gate):
    """위 시험의 짝 — 손님 머리만 떼면 `/show` 행이 실제로 답한다. 이 대역이 안 서면 위 시험은 아무것도 재지 않는다."""
    owner = {k: v for k, v in GUEST_HDRS.items() if k != relayproto.H_GUEST}
    assert _relay(relay_srv, "GET", "/show", owner, origin=ORIGIN)[::2] == (200, b"list")
    assert _relay(relay_srv, "POST", "/show", {}, b"a=1", origin=ORIGIN)[::2] == (200, b"list")       # 표로 온 POST 는 아래 시험이 잰다
    assert past_gate.count("route /show") == 2
    assert {"_forward_sealed", "parse_post_length", "_relay_unrewrite_body"} <= set(past_gate)
    # 사내 요청은 손님 머리를 꾸며 실어도 손님이 아니다
    past_gate.clear()
    with LiveConsole() as lc:
        assert _inside(lc, "/show", {relayproto.H_GUEST: "1"})[::2] == (200, b"list")
    assert "route /show" in past_gate


def test_ticket_post_outside_show_key_is_refused_even_for_the_owner(relay_srv, past_gate, monkeypatch):
    """주인의 표로 온 `POST` 도 `/show/<열쇠>/…` 밖이면 라우트에 닿지 않는다 — 맞는 쓰기 토큰을 실어도 같다."""
    monkeypatch.setattr(console, "_read_token", lambda: "s3cr3t-write-token")
    hdrs = {relayproto.H_TICKET: TICKET, "X-Watchdog-Token": "s3cr3t-write-token", "Content-Type": "application/x-www-form-urlencoded"}
    for path in ("/show", "/repos/add", "/api/repos/enable", "/issues/1/log", "/op", "/no-such"):
        assert _relay(relay_srv, "POST", path, hdrs, b"token=s3cr3t-write-token", origin=ORIGIN)[::2] == (404, b""), path
    assert past_gate == []
    assert _relay(relay_srv, "POST", f"/show/{GUEST_KEY}/a", hdrs, b"a=1", origin=ORIGIN)[2].decode("utf-8") == "처리기"


def test_guest_show_key_goes_to_the_show_handler_and_nowhere_else(relay_srv, past_gate):
    """`/show/<열쇠>/…` 는 라우트 표보다 먼저 처리기로 간다 — 플러그인이 `/show/` 접두 행을 달아도 손님에게 답하지 않는다."""
    path = f"/show/{GUEST_KEY}/a"
    for method, body in (("GET", b""), ("POST", b"a=1")):
        past_gate.clear()
        status, _h, got = _relay(relay_srv, method, path, GUEST_HDRS, body, origin=ORIGIN)
        assert status == 404 and got.decode("utf-8") == "처리기"
        assert [s for s in past_gate if s not in ("_forward_sealed", "parse_post_length")] == [f"show {method} {path}"]


def test_guest_without_ticket_never_reaches_the_show_handler(relay_srv, past_gate):
    for hdrs in ({relayproto.H_GUEST: "1"}, {**GUEST_HDRS, relayproto.H_TICKET: "nope"}):
        for method, body in (("GET", b""), ("POST", b"a=1")):
            status, _h, got = _relay(relay_srv, method, f"/show/{GUEST_KEY}/", hdrs, body, origin=ORIGIN)
            assert (status, got) == (404, b"")
    assert past_gate == []


_G = relayproto.H_GUEST


@pytest.mark.parametrize("marks", [{_G: "0"}, {_G: ""}, {_G: "1,1"}, {_G: "true"}, {_G: "1 "},
                                   {_G: "1", _G.lower(): "1"}, {_G: "0", _G.lower(): "1"}, {_G: "1", _G.lower(): "0"}],
                         ids=repr)
def test_malformed_guest_mark_on_relay_is_refused_everywhere(relay_srv, past_gate, marks):
    """손님 머리가 있는데 `1` 한 줄이 아니면 주인으로 보지 않는다 — `/show/<열쇠>/` 도 글 없는 404 다. 사내 요청은 그 머리를
    실어도 지금처럼 답한다."""
    owner = {k: v for k, v in GUEST_HDRS.items() if k != _G}
    for method, body in (("GET", b""), ("POST", b"a=1")):
        for path in ("/show", "/issues", f"/show/{GUEST_KEY}/"):
            status, _h, got = _relay(relay_srv, method, path, {**owner, **marks}, body, origin=ORIGIN)
            assert (status, got) == (404, b""), (method, path)
    assert past_gate == []
    with LiveConsole() as lc:
        assert _inside(lc, "/show", marks)[::2] == (200, b"list")


def test_guest_never_sees_the_console_error_page(relay_srv, monkeypatch):
    """처리기가 예외로 끝나도 손님에게는 글 없는 404 다 — 500 화면은 쓰기 토큰을 품은 콘솔 크롬이다."""
    import showroute
    monkeypatch.setattr(console, "_read_token", lambda: "s3cr3t-write-token")

    def boom(*_a):
        raise RuntimeError("boom")
    monkeypatch.setattr(showroute, "handle", boom)
    for method, body in (("GET", b""), ("POST", b"a=1")):
        status, _h, got = _relay(relay_srv, method, f"/show/{GUEST_KEY}/", GUEST_HDRS, body, origin=ORIGIN)
        assert (status, got) == (404, b"")


def test_guest_refusal_log_has_no_key_or_ticket(relay_srv, tmp_path, monkeypatch):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    for path in (f"/sh%6fw/{GUEST_KEY}/", f"/~{TICKET}/show/{GUEST_KEY}/", f"/show/{GUEST_KEY}"):
        assert _relay(relay_srv, "GET", path, GUEST_HDRS, origin=ORIGIN)[0] == 404
    text = log.read_text(encoding="utf-8")
    assert text.count(" -> 404 via=relay") == 3 and GUEST_KEY not in text and TICKET not in text


def test_handler_answers_only_get_and_post():
    """손님 문은 `do_GET`·`do_POST` 들머리에 선다 — 다른 `do_*` 가 생기면 그 들머리에도 세워야 한다."""
    assert {n for n in dir(console.Handler) if n.startswith("do_")} == {"do_GET", "do_POST"}
