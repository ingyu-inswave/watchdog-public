"""결정 글 검사(이슈 #1498) — 세션이 올리는 `[결정 필요]` 한 줄에 배경·보기별 결과·제안·이유가 있는가.

잣대는 `decisions.lint_decision` 하나다(설계 §3.2). 칸마다 통과 짝과 거절 짝을 같이 둔다 — 거절만 재면 잣대가 모든
결정을 막아도 초록이다. 거절 문구는 `decisions.lint_message` 가 짓는다(§3.4).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import decisions
import tracker

P = tracker.DECISION_PREFIX
BG = "새 경로로 옮긴 뒤 옛 경로를 쓰는 호출자가 두 곳 남아 지금 정해야 한다"

# 숫자 기본값 + 이유
GOOD_NUM = (f"{P} 옛 경로 삭제 파급 — {BG} — 1) 지금 삭제 — 두 호출자가 다음 배포에서 404 를 받는다 "
            "2) 이관 확인 후 삭제 — 한 판 더 걸리지만 깨지는 곳이 없다 · 기본값(답 없으면): 2 · 깨지는 곳이 없는 쪽이 안전하다")
# 눈 승인 — 기본값 없음 + (권장, 이유)
GOOD_EYE = (f"{P} 결정 화면 시안 승인 — 폰 390 과 1280 캡처를 리포트에 올렸고 눈으로 봐야 뜻이 있다 — "
            "1) 이대로 승인 — 배포로 넘어간다 (권장, 두 폭 모두 넘침 0) 2) 고칠 곳을 적는다 — 선택지 밖 답에 적은 대로 고치고 다시 묻는다 "
            "· 기본값(답 없으면): 없음 — 기다린다")

# 승인 결정 #1498 원문(로그 17640) — 배경이 없어 걸려야 한다(계획 A1 실측 픽스처).
REAL_1498 = (
    "[결정 필요] 결정 카드 설계 승인 — 1) 승인: 이대로 승인 — 계획을 쓰고 구현으로 넘어간다 (권장) / 고칠 곳을 적는다 — "
    "아래 「선택지 밖 답」에 적으면 고치고 다시 묻는다 · 2) 승인 꼴: 묶음 한 건 — 지금 이 결정처럼 한 번 눌러 승인한다 (권장) "
    "/ 갈림길마다 결정 — 갈림길을 하나씩 답하고 마지막에 승인한다 · 3) 이유 의무: 모든 결정 — 숫자 기본값에도 이유를 써야 "
    "올라간다 (권장) / 눈 승인만 — 숫자 기본값은 번호만 달아도 올라간다 · 4) 전문가가 정한 갈림길: 권장 하나 의무 — 전문가 "
    "몫 갈림길도 미리 골라 둔다 (권장) / 권장 없이 허용 — 그 물음은 사람이 직접 골라야 답이 나간다 · 5) 요약 줄 범위: 결정 "
    "앞 줄만 — 결정 뒤에 붙인 원문 주소 줄은 안 보인다 (권장) / 결정 뒤 10분 줄도 — 읽는 사이 줄이 늘 수 있다 · 6) 화면 "
    "부품: 문서대로 짓는다 — 묶음 라디오·접이를 다시 써 바로 짓는다 (권장) / ui-ux-expert 에게 먼저 — 시안 한 회차가 더 "
    "든다 · 기본값(답 없으면): 없음 — 기다린다")
# 같은 결정에 배경을 넣은 판 — 설계 §2.2 꼴, 통과해야 한다.
GOOD_BUNDLE = REAL_1498.replace(
    "결정 카드 설계 승인 — 1)",
    "결정 카드 설계 승인 — 결정 카드 한 장만 보고 답하게 하는 설계다, 만들 것과 안 할 것은 위 줄에 남겼다 — 1)")


def _fields(problems):
    return [p.split(":", 1)[0] for p in problems]


# ── 통과 ─────────────────────────────────────────────────────────────

def test_good_numeric_default_passes():
    assert decisions.lint_decision(GOOD_NUM) == []


def test_good_eye_approval_passes():
    assert decisions.lint_decision(GOOD_EYE) == []


def test_status_quo_option_needs_no_result():
    """「현 상태 유지 …」로 시작하는 보기는 뜻이 이미 결과다."""
    text = (f"{P} 캐시 무효화 — {BG} — 1) 지금 고친다 — 다음 배포에 실린다 2) 현 상태 유지 "
            "· 기본값(답 없으면): 1 · 고칠 곳이 한 줄이다")
    assert decisions.lint_decision(text) == []


def test_result_in_trailing_parens_passes():
    """보기 끝 괄호(`<보기>(<고르면 생기는 일>)`)도 결과다 — 안이 4자 이상이면."""
    text = (f"{P} 빌드 경고 — {BG} — 1) 넣고 경고(빌드는 돌고 경고 한 줄이 남는다) "
            "2) 넣지 않는다(다음 판으로 미룬다) · 기본값(답 없으면): 1 · 지금 막을 일이 아니다")
    assert decisions.lint_decision(text) == []


def test_numeric_default_reason_may_live_in_recommend_mark():
    """숫자 기본값 메모가 비어도 `(권장, <이유>)` 의 이유가 있으면 이유 칸은 찼다."""
    text = (f"{P} 옛 경로 삭제 파급 — {BG} — 1) 지금 삭제 — 404 가 난다 "
            "2) 이관 확인 후 삭제 — 한 판 더 든다 (권장, 깨지는 곳이 없다) · 기본값(답 없으면): 2")
    assert decisions.lint_decision(text) == []


def test_carried_head_is_stripped():
    assert decisions.lint_decision(GOOD_NUM.replace(P, f"{P} (#12 이월)", 1)) == []


def test_approval_bundle_passes():
    assert decisions.lint_decision(GOOD_BUNDLE) == []


# ── 거절: 칸마다 ──────────────────────────────────────────────────────

def test_real_1498_lacks_only_background():
    assert _fields(decisions.lint_decision(REAL_1498)) == ["배경"]


def test_background_missing():
    text = GOOD_NUM.replace(f"— {BG} — ", "— ")
    assert _fields(decisions.lint_decision(text)) == ["배경"]


def test_background_too_short():
    text = GOOD_NUM.replace(BG, "급하다")
    assert _fields(decisions.lint_decision(text)) == ["배경"]
    assert "10자" in decisions.lint_decision(text)[0]


def test_background_measured_from_raw_head_not_stored_title():
    """저장 제목은 60자에서 잘린다(`tracker._TITLE_MAX`). 잘린 제목으로 떼면 제목 나머지가 배경으로 잡혀 거짓 통과한다."""
    head = "가" * 70
    text = (f"{P} {head} — 1) 지금 삭제 — 404 가 난다 2) 미룬다 — 한 판 더 든다 "
            "· 기본값(답 없으면): 2 · 깨지는 곳이 없다")
    assert len(tracker.parse_decision(text)["title"]) < len(head)
    assert _fields(decisions.lint_decision(text)) == ["배경"]


def test_options_fewer_than_two():
    text = f"{P} 옛 경로 삭제 파급 — {BG} — 지울지 말지 답해 달라"
    assert "보기" in _fields(decisions.lint_decision(text))


def test_results_missing_names_the_options():
    text = (f"{P} 옛 경로 삭제 파급 — {BG} — 1) 지금 삭제 2) 이관 확인 후 삭제 "
            "· 기본값(답 없으면): 2 · 깨지는 곳이 없다")
    probs = decisions.lint_decision(text)
    assert _fields(probs) == ["보기별 결과"]
    assert "1번·2번" in probs[0]


def test_short_trailing_parens_is_not_a_result():
    text = (f"{P} 빌드 경고 — {BG} — 1) 넣는다(경고) 2) 넣지 않는다(다음 판으로 미룬다) "
            "· 기본값(답 없으면): 1 · 지금 막을 일이 아니다")
    probs = decisions.lint_decision(text)
    assert _fields(probs) == ["보기별 결과"] and "1번" in probs[0] and "2번" not in probs[0]


def test_no_proposal():
    text = GOOD_EYE.replace(" (권장, 두 폭 모두 넘침 0)", "")
    assert _fields(decisions.lint_decision(text)) == ["제안"]


def test_two_recommends_without_default():
    text = GOOD_EYE.replace("다시 묻는다 ", "다시 묻는다 (권장, 고칠 곳이 보인다) ")
    assert _fields(decisions.lint_decision(text)) == ["제안"]


def test_default_out_of_range():
    text = GOOD_NUM.replace("기본값(답 없으면): 2", "기본값(답 없으면): 5")
    probs = decisions.lint_decision(text)
    assert _fields(probs) == ["제안"] and "5" in probs[0]


def test_numeric_default_without_reason():
    text = GOOD_NUM.replace(" · 깨지는 곳이 없는 쪽이 안전하다", "")
    probs = decisions.lint_decision(text)
    assert _fields(probs) == ["이유"]
    assert "기본값 2" in probs[0]


def test_recommend_without_reason():
    text = GOOD_EYE.replace("(권장, 두 폭 모두 넘침 0)", "(권장)")
    assert _fields(decisions.lint_decision(text)) == ["이유"]


def test_bundle_question_without_recommend():
    text = GOOD_BUNDLE.replace("한 번 눌러 승인한다 (권장)", "한 번 눌러 승인한다")
    probs = decisions.lint_decision(text)
    assert _fields(probs) == ["제안"] and "물음 2" in probs[0]


def test_bundle_skips_reason_field():
    """묶음은 이유 칸을 안 본다 — `(권장)` 만 있어도 된다(권장 = 문서에 적힌 쪽이라고 배경이 말한다)."""
    assert "(권장, " not in GOOD_BUNDLE
    assert decisions.lint_decision(GOOD_BUNDLE) == []


def test_bundle_option_without_result():
    text = GOOD_BUNDLE.replace("/ 갈림길마다 결정 — 갈림길을 하나씩 답하고 마지막에 승인한다", "/ 갈림길마다 결정")
    probs = decisions.lint_decision(text)
    assert _fields(probs) == ["보기별 결과"] and "물음 2" in probs[0]


def test_broken_bundle_is_named_not_misread():
    """`N) 이름:` 이 둘 이상인데 묶음으로 안 읽히면 그 사실을 짚는다 — 보통 결정으로 떨어뜨려 「(권장) 하나」를 걸지 않는다."""
    long_name = "승인 꼴을 무엇으로 할지 정하는 아주 긴 물음 이름이라 마흔 자를 훌쩍 넘겨 버린 경우"
    assert len(long_name) > 40
    text = GOOD_BUNDLE.replace("2) 승인 꼴:", f"2) {long_name}:")
    probs = decisions.lint_decision(text)
    assert _fields(probs) == ["묶음 꼴"]
    assert "40자" in probs[0] and " / " in probs[0]


# ── 거절 문구 ────────────────────────────────────────────────────────

def test_message_carries_each_problem_and_the_form():
    text = (f"{P} 옛 경로 삭제 파급 — 1) 지금 삭제 2) 이관 확인 후 삭제 · 기본값(답 없으면): 2")
    probs = decisions.lint_decision(text)
    assert set(_fields(probs)) == {"배경", "보기별 결과", "이유"}
    msg = decisions.lint_message(probs)
    lines = msg.splitlines()
    assert lines[0] == ("결정을 올리지 않았다 — 빠진 것을 채워 같은 명령으로 다시 올려라. "
                        "다시 올리기 전에는 결정 대기 표식(issue-wait-decision)을 달지 마라.")
    for p in probs:
        assert f"- {p}" in lines
    assert any(l.startswith("꼴: [결정 필요] <제목> — <배경> — 1) <보기> — <결과>") for l in lines)
    assert lines[-1] == "spec·plan 승인 묶음 꼴은 watchdog:session-report ⑤ 를 보라."


def test_message_empty_when_no_problems():
    assert decisions.lint_message([]) == ""


def test_colon_result_options_are_not_a_broken_bundle():
    """「1) 된다: <결과>」 처럼 쌍점으로 결과를 단 보통 결정은 ` / ` 가 없어 묶음일 수 없다 — 보통 잣대가 칸을 짚는다."""
    text = (f"{P} JEUS 실물 환경 — {BG} — 1) 구할 수 있다: 판 5 가 실물로 띄운다 2) 못 구한다: 흉내에서 출발한다 "
            "· 기본값(답 없으면): 2 · 지금 구할 길이 없다")
    assert _fields(decisions.lint_decision(text)) == ["보기별 결과"]


# ── 받는 자리(설계 §3.1·§3.3) — 세션 CLI 출처만 거절, 거절이면 아무것도 안 남긴다 ──────────────────

import runpy  # noqa: E402
import urllib.parse  # noqa: E402

import pytest  # noqa: E402

import issues  # noqa: E402

BAD = f"{P} 옛 경로 삭제 파급 — 1) 지금 삭제 2) 이관 확인 후 삭제 · 기본값(답 없으면): 2"
BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin")


def _issue():
    tracker.set_src("web", "test_decision_lint")
    try:
        conn = tracker.connect()
        try:
            return tracker.create(conn, "결정 검사 이슈", size="M")
        finally:
            conn.close()
    finally:
        tracker.clear_src()


def _post_log(iid, text, kind, detail="issue-log"):
    tracker.set_src(kind, detail, "abcd1234")
    try:
        return issues.handle_log(iid, {"text": [text], "back": [""]})
    finally:
        tracker.clear_src()


def _counts(iid):
    conn = tracker.connect()
    try:
        return len(tracker.logs(conn, iid)), len(tracker.decisions(conn, iid))
    finally:
        conn.close()


def test_cli_bad_decision_is_rejected_and_nothing_written():
    iid = _issue()
    before = _counts(iid)
    code, body, loc = _post_log(iid, BAD, "cli")
    assert code == 422 and loc == ""
    assert body == decisions.lint_message(decisions.lint_decision(BAD))
    assert _counts(iid) == before


def test_web_form_same_text_passes():
    """사람 폼(`web`)은 검사하지 않는다 — 같은 글이 그대로 결정이 된다."""
    iid = _issue()
    logs0, decs0 = _counts(iid)
    code, _body, loc = _post_log(iid, BAD, "web", "POST /issues/x/log")
    assert code == 200 and loc.startswith(f"/issues/{iid}")
    assert _counts(iid) == (logs0 + 1, decs0 + 1)


def test_cli_good_decision_passes():
    iid = _issue()
    logs0, decs0 = _counts(iid)
    code, _body, loc = _post_log(iid, GOOD_NUM, "cli")
    assert code == 200 and loc.startswith(f"/issues/{iid}")
    assert _counts(iid) == (logs0 + 1, decs0 + 1)


def test_cli_plain_log_is_not_linted():
    iid = _issue()
    code, _body, loc = _post_log(iid, "처리 결과 한 줄", "cli")
    assert code == 200 and loc


def test_route_sends_422_as_plain_text(monkeypatch):
    """`/log` 갈래가 422 를 평문으로 낸다 — text/html 로 내면 세션 셸에 태그가 찍힌다."""
    import console
    from helpers import LiveConsole
    iid = _issue()
    before = _counts(iid)
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    body = urllib.parse.urlencode({"token": "tok", "text": BAD}).encode()
    with LiveConsole() as c:
        st, hdrs, text = c.request("POST", f"/issues/{iid}/log", headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Watchdog-Src": "cli:issue-log"}, body=body)
        st_web, _h, _t = c.request("POST", f"/issues/{iid}/log", headers={
            "Content-Type": "application/x-www-form-urlencoded"}, body=body)
    assert st == 422
    assert hdrs["content-type"].startswith("text/plain")
    assert text == decisions.lint_message(decisions.lint_decision(BAD))
    assert st_web == 302              # 브라우저 폼은 같은 글로 지금처럼 상세로 간다
    assert _counts(iid)[0] == before[0] + 1


def test_issue_log_cli_prints_whole_rejection(monkeypatch):
    """`bin/issue-log` 는 422 본문을 300자에서 자르지 않고 다 찍고 종료코드 1 로 끝낸다(`sys.exit(<글>)`)."""
    import console
    from helpers import LiveConsole
    iid = _issue()
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    for k in ("CLAUDE_JOB_DIR", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setattr(sys, "path", list(sys.path))
    expect = decisions.lint_message(decisions.lint_decision(BAD))
    assert len(expect) > 300
    with LiveConsole() as c:
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        monkeypatch.setattr(sys, "argv", ["issue-log", str(iid), BAD])
        with pytest.raises(SystemExit) as e:
            runpy.run_path(os.path.join(BIN, "issue-log"), run_name="__main__")
    assert isinstance(e.value.code, str)      # 글을 넘긴 sys.exit — stderr 로 찍히고 종료코드 1
    assert e.value.code == expect


# ── 글과 검사가 같은 말인가(설계 §4·§7) — 결정 꼴을 가르치는 글의 예시 줄이 모두 검사를 통과한다 ──────────────
#
# 뽑는 규칙: 글에서 `[결정 필요]` 바로 앞이 따옴표(`"` 또는 `'`)인 자리를 예시 줄로 보고, 같은 줄의 짝 따옴표까지를
# 뗀다. 따옴표 없이 문장 속에 든 `[결정 필요]`(예: `[결정 필요] [판 밖 등록] …` 를 가리키는 말)는 예시가 아니라 이름
# 이라 안 뽑는다. `<자리표시자>` 는 그대로 둔 채 잰다 — 예시를 베낀 세션이 칸만 채우면 통과해야 하므로 자리표시자 꼴로도
# 통과해야 한다. HTML 은 엔티티를 푼 뒤, 파이썬 쪽 글(발사문 꼬리·diff-report 거절문)은 파일이 아니라 그 함수가 실제로
# 내는 글에서 뽑는다 — 문자열 이어 붙이기로 소스 한 줄에 안 담긴 예시도 잡는다.

import html  # noqa: E402
import importlib.util  # noqa: E402
import re  # noqa: E402

from helpers import claude_home_here, claude_home_root, in_work_checkout, skip_without_claude_home  # noqa: E402

# 발행 트리가 빼는 글(`pubgate.PUBLISH_EXCLUDE` — 라이브 데이터 캡처 문서). 발행본엔 없어 그 자리만 건너뛰고,
# claude-home 안에서 없으면 읽기가 터져 그물이 비지 않는다(이슈 #1560 — 무조건 읽어 팀 콘솔 반영이 멈췄다).
_GUIDE = ("docs", "coordinator-guide.html")

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_EXAMPLE_RE = re.compile(r"""(["'])(\[결정 필요\][^\n]*?)\1""")


def _examples(text):
    return [m.group(2) for m in _EXAMPLE_RE.finditer(text)]


def _read(*parts):
    with open(os.path.join(WD, *parts), encoding="utf-8") as f:
        return f.read()


def _diff_report_refusal():
    spec = importlib.util.spec_from_file_location("diff_report_lint", os.path.join(WD, "diff-report", "diff_report.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        mod.check_next_register_asks([("판 밖", "[판 밖 등록] 끊기 API 등록 여부")])
    except SystemExit as e:
        return str(e.code)
    raise AssertionError("diff-report 가 판 밖 등록 물음을 거절하지 않았다")


def _teaching_texts():
    """§4 표의 자리 → 그 글. 바깥 자리(`notes/task-boundary.md`)는 claude-home 안에서만 있다."""
    out = {
        "issues._decision_ask": issues._decision_ask("{wd_bin}", 7),
        "issues._SPAWN_RULE": issues._SPAWN_RULE,
        "prompts/coordinator.md": _read("prompts", "coordinator.md"),
        "session-report SKILL.md": _read("claude-plugin", "skills", "session-report", "SKILL.md"),
        "docs/coordinator.md": _read("docs", "coordinator.md"),
        "diff-report --next": _diff_report_refusal(),
    }
    if in_work_checkout() or os.path.exists(os.path.join(WD, *_GUIDE)):
        out["docs/coordinator-guide.html"] = html.unescape(_read(*_GUIDE))
    # claude-home 의 판 경계 규칙 — claude-home 이 있는 작업 체크아웃에서 없으면 실패, 밖(공개 레포·등록 PC 의 스냅숏)에서는
    # 그 자리만 뺀다(needs_claude_home 규칙)
    if claude_home_here() or (claude_home_root() / "notes" / "task-boundary.md").is_file():
        tb = skip_without_claude_home("notes", "task-boundary.md")
        out["notes/task-boundary.md"] = tb.read_text(encoding="utf-8")
    return out


def test_every_taught_example_passes_the_lint():
    texts = _teaching_texts()
    found = {k: _examples(v) for k, v in texts.items()}
    # 뽑기 규칙이 조용히 0건이 되면 그물이 빈다 — 예시를 싣는 자리는 적어도 이만큼 있어야 한다.
    # `_SPAWN_RULE`·diff-report `--next` 거절문의 판 밖 등록 예시는 `issue-ask --register` 꼴로 옮겼다(이슈 #2373) — 그 예시는
    # `test_decision_card_2373.py` 의 「가르치는 issue-ask 예시가 힌트 없이 조립된다」 그물이 잰다.
    # 발사문 `_decision_ask` 의 `issue-log` 한 줄 예시는 session-report ⑤ 로 미뤘다(이슈 #20344) — 0건이어도 된다.
    expect_min = {"prompts/coordinator.md": 3,
                  "session-report SKILL.md": 4, "docs/coordinator.md": 3, "docs/coordinator-guide.html": 2}
    for k, n in expect_min.items():
        if k not in found:              # 발행본에서 뺀 글뿐이다 — `_teaching_texts` 가 claude-home 안에선 늘 싣는다
            continue
        assert len(found[k]) >= n, (k, found[k])
    bad = {(k, ex): decisions.lint_decision(ex) for k, exs in found.items() for ex in exs
           if decisions.lint_decision(ex)}
    assert not bad, bad


def test_extraction_rule_skips_named_mentions():
    """따옴표 없이 이름으로 든 `[결정 필요]` 는 예시가 아니다 — 뽑기 규칙 자체를 잰다."""
    text = ("판 밖 발견은 관제소 결정(`[결정 필요] [판 밖 등록] …`)으로 묻는다. "
            "예: `issue-log 7 \"[결정 필요] 제목 — 배경 — 1) 가 — 나 2) 다 — 라\"`")
    assert _examples(text) == ["[결정 필요] 제목 — 배경 — 1) 가 — 나 2) 다 — 라"]


# ------------------------------------------------------------ 리뷰 반영(code-reviewer, 이음매)

def _row(text):
    """`parse_bundle` 이 읽는 칸만 — 화면이 저장 행에서 읽는 것과 같은 값."""
    d = tracker.parse_decision(text)
    return {"body": text, "title": d["title"], "default_opt": d["default_opt"], "default_note": d["default_note"]}


PAREN_NAME_BUNDLE = GOOD_BUNDLE.replace("2) 승인 꼴:", "2) 승인 꼴(2절):").replace("3) 이유 의무:", "3) 이유·의무:")


def test_bundle_name_with_parens_or_dot_is_a_bundle_like_the_screen():
    """화면(`parse_bundle`)이 묶음으로 그리는 이름(괄호·가운뎃점)을 검사도 묶음으로 읽는다."""
    assert decisions.parse_bundle(_row(PAREN_NAME_BUNDLE)) is not None
    assert decisions.lint_decision(PAREN_NAME_BUNDLE) == []


def test_bundle_numeric_default_is_rejected():
    """설계 §2.2 — 묶음에 숫자 기본값을 달면 기한 뒤 승인으로 흐른다."""
    text = PAREN_NAME_BUNDLE.replace("기본값(답 없으면): 없음 — 기다린다", "기본값(답 없으면): 1 · 문서대로다")
    assert "기본값" in _fields(decisions.lint_decision(text))


def test_every_taught_example_renders_as_the_lint_reads_it():
    """가르치는 예시가 검사에서 묶음이면 화면에서도 묶음이고, 묶음이면 물음마다 권장 하나가 미리 골라진다."""
    for k, text in _teaching_texts().items():
        for ex in _examples(text):
            b = decisions.parse_bundle(_row(ex))
            body, _c = decisions._cut_default(decisions._lint_head(ex))
            marks = tracker._option_marks(body)
            lint_bundle = bool(marks) and decisions._bundle_subs(body[marks[0].start():]) is not None
            assert (b is not None) == lint_bundle, (k, ex)
            if b is not None:
                assert all(sum(o["rec"] for o in s["opts"]) == 1 for s in b["subs"]), (k, ex)


# ── 결정 카드의 이 머신 포트 주소 등록(이슈 #20059 판 3, 설계 4.4) ──────────────────────────────

SEE_APP = "http://192.0.2.8:8104/_compare/index.html"
GOOD_SEE = GOOD_NUM.replace(f" — {BG} — ", f" — {BG} — 볼 것: 비교 화면 {SEE_APP} — ", 1)


def test_cli_decision_with_dead_port_is_rejected(https_console_base, monkeypatch):
    """CLI 결정에 실린 이 머신 포트를 등록하지 못하면 로그도 결정도 남기지 않고 422 와 까닭을 낸다."""
    import showreg

    def dead(url):
        raise showreg.Refused("8104 에서 듣는 서버가 없다")
    monkeypatch.setattr(showreg, "check_port", dead)
    assert decisions.lint_decision(GOOD_SEE) == []
    iid = _issue()
    before = _counts(iid)
    code, body, loc = _post_log(iid, GOOD_SEE, "cli")
    assert code == 422 and loc == ""
    assert "결정을 올리지 않았다" in body
    assert f"{SEE_APP}: 8104 에서 듣는 서버가 없다" in body
    assert "(사내 전용)" in body
    assert _counts(iid) == before


def test_cli_decision_with_live_port_registers(https_console_base, monkeypatch):
    import showreg
    monkeypatch.setattr(showreg, "check_port", lambda url: ("http://192.0.2.8:8104", "/w", 4321))
    iid = _issue()
    logs0, decs0 = _counts(iid)
    code, _body, loc = _post_log(iid, GOOD_SEE, "cli")
    assert code == 200 and loc.startswith(f"/issues/{iid}")
    assert _counts(iid) == (logs0 + 1, decs0 + 1)
    conn = tracker.connect()
    try:
        row = showreg.find_target(conn, "http://192.0.2.8:8104")
    finally:
        conn.close()
    assert row is not None and (row["issue"], row["title"]) == (iid, "비교 화면")


def test_web_decision_with_port_is_not_registered(https_console_base, monkeypatch):
    """사람 폼(`web`)의 결정은 등록을 시도하지 않는다 — 결정 카드 검사는 CLI 갈래 몫이다."""
    import showreg
    tried = []
    monkeypatch.setattr(showreg, "check_port", lambda url: tried.append(url))
    iid = _issue()
    code, _body, _loc = _post_log(iid, GOOD_SEE, "web", "POST /issues/x/log")
    assert code == 200 and tried == []


def _run_ask(monkeypatch, base, iid, note="답하기 전에 알아 둘 것"):
    """`bin/issue-ask` 를 이 프로세스에서 돌린다 → `SystemExit` 의 글(정상으로 끝나면 None)."""
    for k in ("CLAUDE_JOB_DIR", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", base)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(sys, "argv", [
        "issue-ask", str(iid), "--title", "비교 확인", "--goal", "옛 경로를 쓰는 호출자를 없앤다", "--bg", BG,
        "--see", f"비교 화면 => {SEE_APP}", "--opt", "지금 삭제 => 두 호출자가 다음 배포에서 404 를 받는다",
        "--opt", "이관 뒤 삭제 => 한 판 더 걸리지만 깨지는 곳이 없다", "--pick", "2", "--why", "깨지는 곳이 없다",
        *(["--note", note] if note else [])])
    try:
        runpy.run_path(os.path.join(BIN, "issue-ask"), run_name="__main__")
    except SystemExit as e:
        return e.code
    return None


def test_issue_ask_refused_card_leaves_no_notes(https_console_base, monkeypatch):
    """결정이 거절될 카드면 알릴 말도 남기지 않는다 — 남으면 고쳐 다시 부를 때 겹친다. 서버를 띄우고 같은 명령을 다시 부르면 알릴
    말 하나와 결정 하나가 그 차례로 선다."""
    import console
    import showreg
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")

    def dead(url):
        raise showreg.Refused("8104 에서 듣는 서버가 없다")
    monkeypatch.setattr(showreg, "check_port", dead)
    iid = _issue()
    before = _counts(iid)
    with LiveConsole() as c:
        said = _run_ask(monkeypatch, c.base, iid)
        assert "결정을 올리지 않았다" in said and "8104 에서 듣는 서버가 없다" in said
        assert _counts(iid) == before
        monkeypatch.setattr(showreg, "check_port", lambda url: ("http://192.0.2.8:8104", "/w", 4321))
        monkeypatch.setattr(showreg, "check_live", lambda row: "")
        assert _run_ask(monkeypatch, c.base, iid) is None
    assert _counts(iid) == (before[0] + 2, before[1] + 1)
    conn = tracker.connect()
    try:
        texts = [r["text"] for r in sorted(tracker.logs(conn, iid), key=lambda r: r["id"])][-2:]
    finally:
        conn.close()
    assert texts[0] == "답하기 전에 알아 둘 것" and texts[1].startswith(P)


def test_log_check_route_writes_nothing(https_console_base, monkeypatch):
    """`/log/check` — 토큰은 `/log` 와 같고, 통과·거절 어느 쪽도 로그·결정을 안 남긴다. 거절문은 `/log` 의 422 와 같다."""
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    iid = _issue()
    before = _counts(iid)
    hdrs = {"Content-Type": "application/x-www-form-urlencoded", "X-Watchdog-Src": "cli:issue-ask"}

    def post(path, text, token="tok"):
        return c.request("POST", path, headers=hdrs, body=urllib.parse.urlencode({"token": token, "text": text}).encode())
    with LiveConsole() as c:
        st, h, text = post(f"/issues/{iid}/log/check", BAD)
        assert st == 422 and h["content-type"].startswith("text/plain")
        assert text == post(f"/issues/{iid}/log", BAD)[2]
        assert post(f"/issues/{iid}/log/check", GOOD_NUM)[0] == 200
        assert post(f"/issues/{iid}/log/check", GOOD_NUM, token="wrong")[0] == 403
        assert post(f"/issues/{iid}/log/check/", GOOD_NUM)[0] == 404
    assert _counts(iid) == before


@pytest.mark.parametrize("note,paths", [("알릴 말", ["log/check", "log", "log"]), ("", ["log"])])
def test_issue_ask_goes_on_when_old_console_has_no_check(monkeypatch, note, paths):
    """옛 콘솔은 `/log/check` 가 404 다 — 지금까지처럼 올린다. 알릴 말이 없으면 미리 묻지 않는다."""
    import contextlib
    import io
    import urllib.error

    import config
    seen = []

    @contextlib.contextmanager
    def fake(name, path, **kw):
        seen.append(path)
        if path.endswith("/check"):
            raise urllib.error.HTTPError("http://x", 404, "없음", {}, io.BytesIO(b""))
        yield io.BytesIO(b"")
    monkeypatch.setattr(config, "cli_request", fake)
    assert _run_ask(monkeypatch, "http://127.0.0.1:1", 7, note=note) is None
    assert seen == [f"/issues/7/{p}" for p in paths]


def test_log_check_db_error_is_not_a_pass(monkeypatch):
    import sqlite3

    def locked(*_a, **_kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(issues, "_cli_decision_refusal", locked)
    assert issues.handle_log_check(7, {"text": [GOOD_NUM]})[0] == 500
