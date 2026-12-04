"""#703 — 종료 유형(spec §6.3). 어휘는 글로벌 룰이 정한 셋뿐이다."""
import importlib.machinery
import importlib.util
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import console
import issues
import tracker
from helpers import LiveConsole

_BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "bin", "issue-close")


def _load_cli():
    """확장자 없는 실행 파일이라 일반 import 로는 못 든다 — tests/test_issue_close.py
    와 같은 방식(브리프 지시: 새 방식을 만들지 마라)."""
    spec = importlib.util.spec_from_loader(
        "issue_close_cli_end",
        importlib.machinery.SourceFileLoader("issue_close_cli_end", _BIN))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


parse_args = _load_cli().parse_args


def _closable(conn):
    """리포트 게이트를 통과할 수 있게 리포트가 붙은 이슈 하나."""
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "이슈", size="M")
    finally:
        tracker.clear_src()
    tracker.add_report(conn, iid, "리포트", 1000)
    return iid


def test_close_without_end_is_rejected(conn):
    code, body = issues.handle_close_api(_closable(conn), "요약")
    assert code == 409
    assert "--end" in body


def test_rejection_lists_all_three_values(conn):
    """거절문이 곧 이행 안내다 — 별도 유예 기간을 두지 않는 근거가 이것이다."""
    _, body = issues.handle_close_api(_closable(conn), "요약")
    for v in ("완료", "절단", "인계"):
        assert v in body


def test_rejection_names_the_issue(conn):
    """거절문 문체: `<무엇이 문제인가> — #N 를 닫지 않았다.`"""
    iid = _closable(conn)
    _, body = issues.handle_close_api(iid, "요약")
    assert f"#{iid}" in body
    assert "닫지 않았다" in body


def test_valid_end_kinds_pass(conn):
    for v in ("완료", "절단", "인계"):
        iid = _closable(conn)
        code, _ = issues.handle_close_api(iid, "요약", end=v)
        assert code == 200, v
        assert tracker.get(conn, iid)["end_kind"] == v


def test_unknown_end_kind_is_rejected(conn):
    code, body = issues.handle_close_api(_closable(conn), "요약", end="보류")
    assert code == 409
    assert "보류" in body


def test_log_prefix_follows_end_kind(conn):
    """지금 `[완료] …` 한 줄이 나가는 자리를 값에 따라 가른다.

    `issue_log` 스키마 컬럼은 `note` 가 아니라 `text` 다(tracker.add_log 의
    INSERT·tracker.logs 의 반환 키 — 브리프 원안의 `note` 는 오기)."""
    iid = _closable(conn)
    issues.handle_close_api(iid, "여기서 그만두기로 했다", end="절단")
    texts = [r["text"] for r in conn.execute(
        "SELECT text FROM issue_log WHERE issue_id=?", (iid,)).fetchall()]
    assert any(n.startswith("[절단]") for n in texts)
    assert not any(n.startswith("[완료]") for n in texts)


def test_already_done_issue_does_not_need_end(conn):
    """이미 닫힌 이슈를 다시 닫는 호출은 상태를 안 바꾼다 — 게이트도 안 건다.

    기존 코드가 `row["state"] != "done"` 으로 리포트·결정 게이트를 건너뛰는
    것과 같은 결이다. 여기만 다르게 굴면 재시도가 막힌다."""
    iid = _closable(conn)
    issues.handle_close_api(iid, "요약", end="완료")
    code, _ = issues.handle_close_api(iid, "다시")
    assert code == 200


# ── 수리 라운드 1 — 컨트롤러가 실측 재현한 결함 2건 ─────────────────────────

def test_end_kind_clears_on_reopen(conn):
    """종료 유형은 `done_at` 과 같은 조건으로 지워진다 — done 을 벗어나는
    모든 전이에서. 안 지우면 열린 이슈가 종료 뱃지(예: [절단])를 그대로 들고
    있어, 과제 7 의 /recent·마감 브리핑이 이미 재오픈된 이슈를 닫힌 것으로
    그린다(컨트롤러 실측 재현: 닫은 뒤 done·'절단'·done_at 있음 → 다시 연
    뒤 open·'절단'·done_at 없음 — end_kind 만 안 지워졌다)."""
    iid = _closable(conn)
    issues.handle_close_api(iid, "요약", end="절단")
    assert tracker.get(conn, iid)["end_kind"] == "절단"
    assert tracker.update(conn, iid, state="open")
    row = tracker.get(conn, iid)
    assert row["state"] == "open"
    assert row["end_kind"] == ""


def test_retry_log_prefix_matches_stored_end_kind_not_the_call(conn):
    """재시도 로그 머리는 이번 호출의 `end` 가 아니라 **실제 저장값**을
    따른다. 브리프 원안 `end or '완료'` 는 절단으로 닫힌 이슈를 `--end` 없이
    다시 닫으면 로그가 `[완료]`, DB 는 `절단` 인 채로 남아 장부가
    자기모순을 낸다 — 컨트롤러가 실결함으로 확정해 뒤집었다."""
    iid = _closable(conn)
    issues.handle_close_api(iid, "첫 닫기", end="절단")
    issues.handle_close_api(iid, "다시")            # end 없이 재시도
    texts = [r["text"] for r in conn.execute(
        "SELECT text FROM issue_log WHERE issue_id=?", (iid,)).fetchall()]
    assert any(t.startswith("[절단] 다시") for t in texts)
    assert not any(t.startswith("[완료] 다시") for t in texts)


def test_cli_parses_end():
    """bin/issue-close 의 parse_args 는 (keep, no_report, drop_decisions, rest)
    를 주고 있었다 — end 가 붙어 5-튜플이 된다."""
    keep, no_report, drop_dec, end, rest = parse_args(
        ["703", "요약", "--end", "절단"])
    assert end == "절단"
    assert rest == ["703", "요약"]


def test_cli_rejects_equals_form_for_end():
    """`--end=완료` 등호 형식 거절 — issue-report 의 기존 관례와 같다."""
    with pytest.raises(SystemExit):
        parse_args(["703", "요약", "--end=완료"])


def test_cli_rejects_unknown_end_value():
    """파서도 값을 검사한다 — 서버 게이트는 curl 우회를 막는 최종선이고,
    CLI 는 사람이 읽을 이유를 말하는 자리다."""
    with pytest.raises(SystemExit):
        parse_args(["703", "요약", "--end", "보류"])


# ── 수리 라운드 2 — followup_block 세 갈래 중 남은 둘 ───────────────────────
# 합격선 갈래는 이미 --end 안내가 있다(위 브리프 반영분) — 나머지 두 갈래만
# 늘어놨을 때 하나만 다르면 "일부러 뺐다"로 읽힌다는 것이 리뷰 지적이다.

def test_followup_block_next_pan_branch_mentions_end():
    t = issues.followup_block(7, 70, True, next_pan=9)
    assert "--end <완료|절단|인계>" in t


def test_followup_block_default_branch_mentions_end():
    t = issues.followup_block(7, 70, True)
    assert "--end <완료|절단|인계>" in t


# ── 실기동 왕복 — 라우트를 지나가며 잰다 ─────────────────────────────────
#
# `tests/helpers.py:30` LiveConsole 머리말이 SOT: "렌더 함수를 직접 부르는
# 테스트는 do_GET 의 분기(경로 허용목록·쿼리 전달)를 한 줄도 안 지난다 —
# 라우트가 인자를 빠뜨려도 초록이다." 위 서버 게이트 그물 7건(handle_close_api
# 직접 호출)은 `console.py` 의 `/issues/<id>/close` 라우트가 `end` 쿼리를
# 안 읽고 넘겨도(브리프에 없던 배선 자리 — 실측: 되돌려 봤더니 그랬다) 전부
# 그대로 초록이고, 실제 서버만 늘 "종료 유형이 없다" 를 낸다. 진짜 소켓을
# 지나가야 잡힌다. (CLI 파서 3건은 이 배선과 무관 — parse_args 단위 테스트다.)

@pytest.fixture
def live(monkeypatch, tmp_path):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    with LiveConsole() as lc:
        yield lc


def test_live_close_route_carries_end(conn, live):
    iid = _closable(conn)
    q = urllib.parse.urlencode({"note": "끝", "end": "완료"})
    req = urllib.request.Request(f"{live.base}/issues/{iid}/close?{q}",
                                 data=b"", method="POST")
    req.add_header("X-Watchdog-Token", "tok")
    with urllib.request.urlopen(req, timeout=10) as r:
        status = r.status
    assert status == 200
    assert tracker.get(conn, iid)["end_kind"] == "완료"


def test_live_close_route_rejects_missing_end(conn, live):
    """배선이 살아 있다는 증거의 반대쪽 — 라우트를 지나도 게이트가 여전히 문다."""
    iid = _closable(conn)
    q = urllib.parse.urlencode({"note": "끝"})
    req = urllib.request.Request(f"{live.base}/issues/{iid}/close?{q}",
                                 data=b"", method="POST")
    req.add_header("X-Watchdog-Token", "tok")
    try:
        with urllib.request.urlopen(req, timeout=10):
            pytest.fail("게이트를 지나갔다 — end 없이 닫혔다")
    except urllib.error.HTTPError as e:
        assert e.code == 409
