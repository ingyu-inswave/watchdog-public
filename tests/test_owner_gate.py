"""#703 — owner='claude' 는 사람 클릭에서만 저장된다(spec §6.1.2 · §14)."""
import importlib.machinery
import importlib.util
import os
import sys

import issues
import tracker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_issue_new_cli():
    """`bin/issue-new` 는 확장자가 없어 일반 import 가 안 된다 — 기존 CLI
    테스트(tests/test_issue_new_cli.py)와 같은 SourceFileLoader 방식."""
    path = os.path.join(ROOT, "bin", "issue-new")
    spec = importlib.util.spec_from_loader(
        "issue_new_cli_owner_gate", importlib.machinery.SourceFileLoader(
            "issue_new_cli_owner_gate", path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["issue_new_cli_owner_gate"] = mod
    spec.loader.exec_module(mod)
    return mod


parse_args = _load_issue_new_cli().parse_args


def test_cli_owner_claude_folds_to_hint(conn):
    """CLI 가 보낸 claude 는 확정이 아니라 제안으로 접힌다."""
    tracker.set_src("cli", "issue-new")
    try:
        iid = tracker.create(conn, "세션이 만든 후속", size="M", owner="claude")
    finally:
        tracker.clear_src()
    row = tracker.get(conn, iid)
    assert row["owner"] == ""
    assert row["owner_hint"] == "claude"


def test_web_owner_claude_is_stored(conn):
    """빠른등록 「클로드에게」 버튼은 사람 클릭이라 그대로 저장된다."""
    tracker.set_src("web", "빠른등록 폼")
    try:
        iid = tracker.create(conn, "사람이 위임한 일", size="M", owner="claude")
    finally:
        tracker.clear_src()
    assert tracker.get(conn, iid)["owner"] == "claude"


def test_owner_me_is_stored_from_cli(conn):
    """me 는 사람 쪽으로 보내는 값이라 자동 발사와 반대 방향이다 — 막지 않는다."""
    tracker.set_src("cli", "issue-new")
    try:
        iid = tracker.create(conn, "내가 할 일", size="M", owner="me")
    finally:
        tracker.clear_src()
    assert tracker.get(conn, iid)["owner"] == "me"


def test_update_owner_claude_from_cli_folds_to_hint(conn):
    """`bin/issue set --owner claude` 가 타는 handle_api_update 우회.

    CLI 파서에만 게이트를 걸면 이 경로가 열린 채로 남는다 — 그래서 거르는
    자리는 tracker 한 곳이어야 한다. 시작 상태 owner='' — 3상태 중 첫째."""
    tracker.set_src("web", "빠른등록 폼")
    try:
        iid = tracker.create(conn, "이슈", size="M")
    finally:
        tracker.clear_src()
    tracker.set_src("cli", "issue")
    try:
        tracker.update(conn, iid, owner="claude")
    finally:
        tracker.clear_src()
    row = tracker.get(conn, iid)
    assert row["owner"] == ""
    assert row["owner_hint"] == "claude"


def test_update_owner_claude_from_cli_on_me_row_is_untouched(conn):
    """수리 라운드 1 — 이미 사람이 me 로 판정한 행. 시작 상태 owner='me' —
    3상태 중 둘째. 옛 코드는 이 행을 owner=''+hint='claude' 로 덮어써 사람이
    이미 한 판정을 지우고 이슈를 판정 큐에 되돌렸다(컨트롤러 실측 재현)."""
    tracker.set_src("web", "빠른등록 폼")
    try:
        iid = tracker.create(conn, "이미 판정된 이슈", size="M", owner="me")
    finally:
        tracker.clear_src()
    tracker.set_src("cli", "issue")
    try:
        tracker.update(conn, iid, owner="claude")
    finally:
        tracker.clear_src()
    row = tracker.get(conn, iid)
    assert row["owner"] == "me"
    assert row["owner_hint"] == ""


def test_update_owner_claude_from_cli_on_claude_row_is_untouched(conn):
    """이미 claude 로 확정된 행에 같은 값을 다시 보내도 no-op. 시작 상태
    owner='claude' — 3상태 중 셋째."""
    tracker.set_src("web", "빠른등록 폼")
    try:
        iid = tracker.create(conn, "이미 위임된 이슈", size="M", owner="claude")
    finally:
        tracker.clear_src()
    tracker.set_src("cli", "issue")
    try:
        tracker.update(conn, iid, owner="claude")
    finally:
        tracker.clear_src()
    row = tracker.get(conn, iid)
    assert row["owner"] == "claude"
    assert row["owner_hint"] == ""


def test_update_owner_claude_no_op_but_other_field_in_same_call_still_applies(conn):
    """owner 필드는 no-op 이어도 같은 호출의 다른 필드는 그대로 적용된다
    (size 의 부분 갱신 계약과 같은 field-level no-op, 수리 라운드 1)."""
    tracker.set_src("web", "빠른등록 폼")
    try:
        iid = tracker.create(conn, "옛 제목", size="M", owner="me")
    finally:
        tracker.clear_src()
    tracker.set_src("cli", "issue")
    try:
        result = tracker.update(conn, iid, title="새 제목", owner="claude")
    finally:
        tracker.clear_src()
    assert result is True
    row = tracker.get(conn, iid)
    assert row["title"] == "새 제목"
    assert row["owner"] == "me"
    assert row["owner_hint"] == ""


def test_update_owner_claude_alone_on_judged_row_returns_false(conn):
    """owner 하나만 보냈는데 이미 판정된 행이면 '바꿀 게 없다'와 같은 계약
    으로 False 를 돌려준다 — size 단독 no-op(tests/test_size_gate.py)과
    같은 모양(수리 라운드 1)."""
    tracker.set_src("web", "빠른등록 폼")
    try:
        iid = tracker.create(conn, "이슈", size="M", owner="me")
    finally:
        tracker.clear_src()
    tracker.set_src("cli", "issue")
    try:
        result = tracker.update(conn, iid, owner="claude")
    finally:
        tracker.clear_src()
    assert result is False
    row = tracker.get(conn, iid)
    assert row["owner"] == "me"
    assert row["owner_hint"] == ""


def test_update_owner_claude_from_web_is_stored(conn):
    """상세의 [위임 확정]·새 판정 칸은 통과한다."""
    tracker.set_src("web", "빠른등록 폼")
    try:
        iid = tracker.create(conn, "이슈", size="M")
        tracker.update(conn, iid, owner="claude")
    finally:
        tracker.clear_src()
    assert tracker.get(conn, iid)["owner"] == "claude"


def test_handle_owner_confirm_button_from_web_is_stored(conn):
    """상세의 [위임 확정] 버튼 — `handle_owner`(POST /issues/<id>/owner). 실제
    브라우저 POST 는 `console.do_POST` 가 헤더 없음을 보고 web 을 심는다."""
    tracker.set_src("web", "빠른등록 폼")
    try:
        iid = tracker.create(conn, "위임 확정 대상", size="M")
    finally:
        tracker.clear_src()
    tracker.set_src("web", "POST /issues/<id>/owner")
    try:
        issues.handle_owner(iid, {"owner": ["claude"], "back": ["/"]})
    finally:
        tracker.clear_src()
    assert tracker.get(conn, iid)["owner"] == "claude"


def test_handle_update_detail_form_owner_from_web_is_stored(conn):
    """상세 편집 폼(전체 저장, `handle_update`) 의 owner select 도 같은 web
    경로다 — 브리프가 꼽은 '[위임 확정] 말고 또 있을 수 있는 자리'가 이거다."""
    tracker.set_src("web", "빠른등록 폼")
    try:
        iid = tracker.create(conn, "상세편집 대상", size="M")
    finally:
        tracker.clear_src()
    tracker.set_src("web", "POST /issues/<id>")
    try:
        issues.handle_update(iid, {
            "title": ["상세편집 대상"], "state": ["open"], "prio": ["normal"],
            "kind": ["normal"], "size": ["M"], "owner": ["claude"],
            "back": ["/"]})
    finally:
        tracker.clear_src()
    assert tracker.get(conn, iid)["owner"] == "claude"


def test_no_src_folds_to_hint(conn):
    """HTTP 를 안 탄 호출(배치·직접 모듈 import)도 제안으로 접힌다."""
    tracker.clear_src()
    iid = tracker.create(conn, "배치가 만든 일", size="M", owner="claude")
    row = tracker.get(conn, iid)
    assert row["owner"] == ""
    assert row["owner_hint"] == "claude"


# ------------------------------------------------------- CLI 파서(단계 7)
# `bin/issue-new` 의 parse_args — 순수 함수라 서버 없이 잰다. 앞 셋은 기존
# 관례(issue-report·이 파일의 size 게이트) 회귀 핀이고, dep 둘이 이 판의
# 새 표면이다.

def test_cli_rejects_bad_size():
    assert parse_args(["제목", "--size", "XL"])[-1]  # err 가 비어 있지 않다


def test_cli_rejects_equals_form():
    """`--size=M` 등호 형식 거절 — issue-report 의 기존 관례와 같다."""
    assert parse_args(["제목", "--size=M"])[-1]


def test_cli_rejects_unknown_option():
    assert parse_args(["제목", "--sizee", "M"])[-1]


def test_cli_dep_parses_commas():
    *_, err = parse_args(["제목", "--size", "M", "--dep", "367,375"])
    assert not err


def test_cli_dep_rejects_nonnumeric():
    *_, err = parse_args(["제목", "--size", "M", "--dep", "367,abc"])
    assert err
