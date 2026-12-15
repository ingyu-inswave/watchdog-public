"""이슈 #494 — 이어달리기 라이브가 드러낸 불일치 6건.

#489 라이브 스모크가 잰 것들이라, 그물도 **실측이 잡아낸 자리**를 겨눈다:
안내가 무한 루프인가 · 꼬리가 없는 번호를 가리키는가 · 창이 옛 지시로 차는가.
"""
import importlib.machinery
import importlib.util
import os
import shlex

import pytest

import config
import console
import decisions
import issues
import tracker
import verdict

_SCOPE = "이번 판은 A 를 닫는다\n- B 는 밖"


def _scoped_issue(conn, title="판"):
    return tracker.create(conn, title,
                          body=issues.apply_scope("본문", _SCOPE), size="M")


def _pending_decision(conn, iid, text="[결정 필요] 값을 1 로 둘까 2 로 둘까"):
    lid = tracker.add_log(conn, iid, text)
    issues.decision_from_log(conn, iid, lid, text)
    conn.commit()


# ── A1: 합격선 이슈의 결정 게이트 안내가 무한 루프였다 ──────────────────

def test_decision_gate_on_scoped_issue_does_not_loop(tmp_path, monkeypatch):
    """합격선 이슈의 409 는 이어붙기로 떨어지는 issue-followup 을 시키지 않는다.

    없으면: 안내대로 `issue-followup` 을 부르면 이어붙이기라 자식이 안 생기고,
    다시 닫으면 같은 409 가 그대로 뜬다 — 세션이 빠져나갈 길이 안내에 없다
    (2026-09-10 라이브 실측, 이 판의 A1)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _scoped_issue(conn)
    _pending_decision(conn, iid)
    conn.close()

    # 안내대로 후속을 등록해도(합격선 안이므로) 자식은 안 생긴다 — 전제 확인.
    assert issues.handle_handoff_api(iid, "잔여", "", launch=0)[0] == 200
    conn = tracker.connect()
    assert conn.execute("SELECT COUNT(*) c FROM issue_task WHERE parent_id=?",
                        (iid,)).fetchone()["c"] == 0
    conn.close()

    code, text = issues.handle_close_api(iid, "요약", no_report="시험")
    assert code == 409
    # ② 는 결정 재개 표식이다(이슈 #1799) — `--outside` 자식은 결정을 받지 않으므로 따라도 같은 409 다.
    assert f"/issue-wait-decision {iid}" in text, "닫지 않고 멈추는 길이 안내에 없다"
    assert "--outside" not in text
    assert "issue-answer" in text
    assert "--via-session" in text, "맨 답을 시켜 출처가 user 로 위조된다"
    assert "--session-default" in text
    assert "--drop-decisions" in text
    assert "--body-file" not in text, "이어붙이기로 떨어지는 명령을 또 시킨다"
    assert "같은 이슈에 이어붙는다" in text


def test_decision_gate_without_scope_is_unchanged(tmp_path, monkeypatch):
    """합격선이 없으면 종전 안내 그대로 — 이 판은 안전 하락이 없다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = tracker.create(conn, "판", body="합격선 없는 본문", size="M")
    _pending_decision(conn, iid)
    conn.close()
    code, text = issues.handle_close_api(iid, "요약", no_report="시험")
    assert code == 409
    assert "--body-file" in text
    assert "--outside" not in text


def test_decision_gate_scoped_issue_escapes_via_wait_decision(tmp_path, monkeypatch):
    """안내 ②를 따르면 실제로 멈출 자리가 생긴다 — 결정 재개 표식이 달리고 이슈는 열린 채 남는다(이슈 #1799).

    안내문의 글자만 재면 '있지도 않은 탈출구를 적어 둔' 상태를 통과시킨다. 옛 ②(`--outside` 후속)는 이제 탈출구가
    아니다 — 판 밖 후속은 결정 이월을 받지 않아 다시 닫아도 같은 409 다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · z")
    conn = tracker.connect()
    iid = _scoped_issue(conn)
    _pending_decision(conn, iid)
    conn.close()
    code, text = issues.handle_handoff_api(iid, "밖 잔여", "",
                                           outside="B 영역이라 밖")
    assert code == 200 and text.splitlines()[0].startswith("followup #")
    code, text = issues.handle_close_api(iid, "요약", no_report="시험", end="완료")
    assert code == 409, text
    assert decisions.handle_wait_decision(iid, {"on": ["1"], "by": ["session"]})[0] == 200
    conn = tracker.connect()
    row = tracker.get(conn, iid)
    conn.close()
    assert row["state"] != "done"
    assert tracker.WAIT_DECISION_TAG in (row["tags"] or "").split(",")


# ── A2: scope 갈래 꼬리가 없는 후속 이슈를 가리켰다 ──────────────────────

def test_scope_tail_points_at_the_same_issue():
    """합격선 갈래 꼬리는 '후속 이슈' 가 아니라 '이 이슈' 를 가리킨다."""
    tail = issues.followup_block(494, 30, auto_next=1, scope=_SCOPE)
    assert "후속 이슈에 새 세션이 자동으로 뜬다" not in tail
    assert "이 이슈 #494 에 다음 회차" in tail
    assert "새 번호는 안 생긴다" in tail


def test_scope_tail_off_variant_also_points_at_the_same_issue():
    """auto_next=0 이어도 같은 문구다 — 넘기면 뜨므로 꺼짐 갈래가 없다(이슈 #1481)."""
    tail = issues.followup_block(494, 30, auto_next=0, scope=_SCOPE)
    assert tail == issues.followup_block(494, 30, auto_next=1, scope=_SCOPE)
    assert "이 이슈 #494 에 다음 회차" in tail
    assert "등록만 되고" not in tail and "사람 몫" not in tail


def test_plain_tail_still_says_followup_issue():
    """합격선이 없는 종전 꼬리는 그대로 — 그쪽은 정말 새 번호가 생긴다."""
    tail = issues.followup_block(494, 30, auto_next=1)
    assert "후속 이슈에 새 세션이 자동으로 뜬다" in tail
    assert "이 이슈 #494 에 다음 회차" not in tail


# ── A3: 합격선을 남긴 채 조용히 닫혔다 ──────────────────────────────────

def test_close_mirrors_scope_and_logs_it(tmp_path, monkeypatch):
    """합격선 이슈를 닫으면 합격선을 되비추고 `[합격선 종료]` 를 박제한다.

    게이트가 아니다 — 닫기는 통과한다. 없으면 #490 처럼 합격선이 박힌 이슈가
    아무 흔적 없이 닫힌다(2026-09-10 스모크 실측)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _scoped_issue(conn)
    conn.close()
    code, text = issues.handle_close_api(iid, "요약", no_report="시험", end="완료")
    assert code == 200
    assert "scope-check:" in text
    assert "이번 판은 A 를 닫는다" in text
    conn = tracker.connect()
    logs = [r["text"] for r in tracker.logs(conn, iid)]
    conn.close()
    assert any(t.startswith("[합격선 종료]") for t in logs)


def test_close_with_broken_scope_marker_still_leaves_a_trace(
        tmp_path, monkeypatch):
    """마커가 반쯤 지워진 본문도 흔적을 남긴다 — 게이트 잣대가 `has_scope` 다.

    없으면: BEGIN 만 남은 본문은 이어붙이기 트랙(`has_scope`)으로 취급되면서
    닫힐 때는 `scope_section`(짝이 맞아야 값이 난다) 기준에 걸려 **조용히**
    닫힌다 — A3 가 없애려던 #490 증상이 그 틈으로 돌아온다(재리뷰 I-3:
    되돌려도 80건이 전부 초록이었다)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = tracker.create(conn, "판",
                         body="본문\n" + issues.SCOPE_BEGIN + "\n합격선 A\n", size="M")
    conn.close()
    assert issues.has_scope(tracker.connect().execute(
        "SELECT body FROM issue WHERE id=?", (iid,)).fetchone()["body"])
    code, text = issues.handle_close_api(iid, "요약", no_report="시험", end="완료")
    assert code == 200
    assert "scope-check:" in text, "반파 본문이 조용히 닫혔다"
    conn = tracker.connect()
    logs = [r["text"] for r in tracker.logs(conn, iid)]
    conn.close()
    assert any(t.startswith("[합격선 종료]") for t in logs)


def test_close_without_scope_stays_quiet(tmp_path, monkeypatch):
    """합격선이 없으면 한 글자도 안 붙는다 — 대다수 이슈의 응답은 그대로다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = tracker.create(conn, "판", body="본문", size="M")
    conn.close()
    code, text = issues.handle_close_api(iid, "요약", no_report="시험", end="완료")
    assert code == 200
    assert "scope-check:" not in text
    conn = tracker.connect()
    logs = [r["text"] for r in tracker.logs(conn, iid)]
    conn.close()
    assert not any(t.startswith("[합격선 종료]") for t in logs)


def test_close_of_already_done_issue_does_not_relog(tmp_path, monkeypatch):
    """재시도(이미 done)는 로그를 또 쌓지 않는다 — 멱등 계약을 지킨다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _scoped_issue(conn)
    conn.close()
    issues.handle_close_api(iid, "요약", no_report="시험", end="완료")
    code, text = issues.handle_close_api(iid, "요약", no_report="시험", end="완료")
    assert code == 200
    assert "scope-check:" not in text
    conn = tracker.connect()
    logs = [r["text"] for r in tracker.logs(conn, iid)]
    conn.close()
    assert sum(t.startswith("[합격선 종료]") for t in logs) == 1


# ── B4: 옛 회차 잔여 본문이 프롬프트 창을 삼켰다 ────────────────────────

def _prompt_of(iid):
    conn = tracker.connect()
    try:
        return issues.session_prompt(tracker.get(conn, iid))
    finally:
        conn.close()


def _two_rounds(tmp_path, monkeypatch, first, second):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · z")
    conn = tracker.connect()
    iid = _scoped_issue(conn)
    conn.close()
    assert issues.handle_handoff_api(iid, "1회차", first)[0] == 200
    assert issues.handle_handoff_api(iid, "2회차", second)[0] == 200
    return iid


def test_old_round_body_is_folded_newest_is_whole(tmp_path, monkeypatch):
    """옛 회차 잔여 본문만 접힌다 — 이번 회차 전문은 그대로 닿는다.

    없으면: 이어달리기가 회차마다 인계문 한 벌을 쌓아, 10행 창이 **이미 실행된**
    옛 지시로 찬다(실측: 8,000자 본문 하나가 다음 프롬프트 13,685자를 먹었다)."""
    iid = _two_rounds(tmp_path, monkeypatch,
                      "옛머리" + "가" * 3000, "새머리" + "나" * 3000)
    p = _prompt_of(iid)
    assert "새머리" + "나" * 3000 in p, "이번 회차 인계문이 잘렸다"
    assert "옛머리" in p, "옛 회차가 무슨 잔여였는지도 안 남았다"
    assert "옛 회차 잔여 본문" in p and "접음" in p
    assert p.count("가") <= issues.OLD_CONTINUE_BODY_KEEP


def test_single_round_body_is_not_folded(tmp_path, monkeypatch):
    """회차가 하나뿐이면 접을 옛 것이 없다 — 종전과 같다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · z")
    conn = tracker.connect()
    iid = _scoped_issue(conn)
    conn.close()
    assert issues.handle_handoff_api(iid, "1회차", "머리" + "가" * 3000)[0] == 200
    p = _prompt_of(iid)
    assert "머리" + "가" * 3000 in p
    assert "옛 회차 잔여 본문" not in p


def test_short_old_body_is_left_alone(tmp_path, monkeypatch):
    """짧은 옛 본문은 안 건드린다 — 상한 밑을 자르면 고지만 늘어난다."""
    iid = _two_rounds(tmp_path, monkeypatch, "짧은 옛 잔여", "새머리" + "나" * 100)
    p = _prompt_of(iid)
    assert "짧은 옛 잔여" in p
    assert "옛 회차 잔여 본문" not in p


def test_fold_follows_the_tag_constant(tmp_path, monkeypatch):
    """쓰는 쪽과 접는 쪽이 **같은 상수**를 탄다 — 행동으로 잰다.

    소스 grep 으로 재면 따옴표만 바꿔도 통과하면서 드리프트가 산다(재리뷰
    Nitpick). 상수를 바꿔치고도 접기가 그대로 돌면 두 곳이 같은 값을 본 것이다."""
    monkeypatch.setattr(issues, "CONTINUE_BODY_TAG", "[딴표식]")
    iid = _two_rounds(tmp_path, monkeypatch,
                      "옛머리" + "가" * 3000, "새머리" + "나" * 3000)
    p = _prompt_of(iid)
    assert "[딴표식]" in p, "쓰는 쪽이 상수를 안 탄다"
    assert "옛 회차 잔여 본문" in p, "접는 쪽이 상수를 안 탄다"
    assert p.count("가") <= issues.OLD_CONTINUE_BODY_KEEP


def test_continue_body_max_counts_characters_not_bytes(tmp_path, monkeypatch):
    """상한은 문자 수다 — 한글 본문은 바이트로 재면 진작 잘렸을 길이가 산다.

    8,000자 한글은 UTF-8 로 24,000바이트다. 바이트 기준이었다면 이 본문은
    잘렸을 것이고, 문자 기준이면 통째로 실린다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · z")
    conn = tracker.connect()
    iid = _scoped_issue(conn)
    conn.close()
    body = "머리표식" + "가" * (issues.CONTINUE_BODY_MAX - 8) + "꼬리표식"
    assert len(body) == issues.CONTINUE_BODY_MAX
    assert len(body.encode("utf-8")) > issues.CONTINUE_BODY_MAX
    assert issues.handle_handoff_api(iid, "잔여", body)[0] == 200
    p = _prompt_of(iid)
    assert "머리표식" in p and "꼬리표식" in p
    assert "…(잘림" not in p


# ── B5: `판정: 다시` 는 사람이 못 누른다 ────────────────────────────────

def test_verdict_post_route_stays_folded_and_is_documented():
    """판정 POST 라우트가 없다는 사실과 문구가 함께 간다.

    되살리면 첫 단언이 깨져 문구부터 고치게 된다 — 반대로 라우트가 없는데
    문구가 '관제소에서 눌러라' 로 남는 지금 상태도 두 번째 단언이 잡는다."""
    src = open(console.__file__, encoding="utf-8").read()
    assert "handle_verdict" not in src, "라우트가 돌아왔다 — 문구를 되돌려라"
    assert "/verdict" in console.ABSORBED
    doc = verdict.handle_verdict.__doc__ or ""
    assert "사람은 이 경로를 못 탄다" in doc


def test_verdict_again_still_works_when_called_directly(tmp_path, monkeypatch):
    """C1 회귀 관문 — 도달 경로가 없어도 함수 계약은 지킨다.

    합격선 이슈의 `again` 은 새 번호가 아니라 **그 이슈로** 되돌린다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · z")
    conn = tracker.connect()
    iid = _scoped_issue(conn)
    sid = tracker.add_session(conn, iid, "t")
    conn.close()
    code, _body, loc = verdict.handle_verdict(sid, {"verdict": ["again"]})
    assert code == 302 and loc == f"/issues/{iid}"


# ── B6: 남의 이슈를 닫은 세션이 자기를 죽였다 ───────────────────────────

def _load_close_cli():
    """bin/issue-close 는 확장자가 없어 일반 import 가 안 된다."""
    path = os.path.join(os.path.dirname(os.path.abspath(issues.__file__)),
                        "bin", "issue-close")
    spec = importlib.util.spec_from_loader(
        "close_cli", importlib.machinery.SourceFileLoader("close_cli", path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeResp:
    def __init__(self, text):
        self._text = text

    def read(self):
        return self._text.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _run_close(cli, monkeypatch, capsys, me, bg_line, argv):
    """가짜 콘솔은 서버 규칙 그대로다(`issues.handle_close_api`, 이슈 #1159) — 닫기 요청의 `stop` 이 그 이슈의 세션
    (`bg:` 줄)일 때만 늦춘 멈춤 일을 넣고 `stop-work:` 를 싣는다. `stopped` 는 콘솔이 넣은 정지다."""
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setattr(cli, "own_bg_id", lambda: me)
    stopped = []

    def fake_urlopen(req, *a, **k):
        import urllib.parse
        stop = (urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query).get("stop") or [""])[0]
        extra = ""
        if stop and stop in bg_line.split():
            stopped.append(stop)
            extra = f"\nstop-work: #{len(stopped)} {stop}"
        return _FakeResp(f"closed #7{extra}{bg_line}")
    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    cli.main(argv)
    return stopped, capsys.readouterr().out


def test_close_does_not_stop_a_session_absent_from_the_issue(
        monkeypatch, capsys):
    """기록에 없는 세션이 닫으면 정리 예약을 안 건다.

    없으면: 시험·대리 닫기가 자기를 죽인다 — 실측으로 #491~#493 을 닫자 120초
    정리가 세 번 예약돼 손으로 kill 해야 했다(2026-09-10)."""
    cli = _load_close_cli()
    stopped, out = _run_close(cli, monkeypatch, capsys, "aaaaaaaa",
                              "\nbg: bbbbbbbb", ["issue-close", "7", "요약"])
    assert stopped == []
    assert "정리 예약은 걸지 않는다" in out
    assert "claude stop aaaaaaaa" in out


def test_close_still_stops_its_own_session(monkeypatch, capsys):
    """역회귀 — 자기 이슈를 닫는 정상 경로는 그대로 정리를 예약한다."""
    cli = _load_close_cli()
    stopped, out = _run_close(cli, monkeypatch, capsys, "aaaaaaaa",
                              "\nbg: aaaaaaaa bbbbbbbb",
                              ["issue-close", "7", "요약"])
    assert stopped == ["aaaaaaaa"]
    assert "정리 예약" in out


def test_close_with_unknown_own_id_stops_nothing(monkeypatch, capsys):
    """자기 id 를 못 구하면 종전대로 아무것도 안 멈춘다."""
    cli = _load_close_cli()
    stopped, out = _run_close(cli, monkeypatch, capsys, "",
                              "\nbg: aaaaaaaa", ["issue-close", "7", "요약"])
    assert stopped == []
    assert "아무것도 멈추지 않았다" in out


class _FakeHTTPError(Exception):
    """`urllib.error.HTTPError` 대역 — 상태·본문만 흉내 낸다."""

    def __init__(self, code, body):
        self.code = code
        self._body = body

    def read(self):
        return self._body.encode("utf-8")


def _worst_case_409(tmp_path, monkeypatch, n_decisions=None, make=None):
    """서버가 낼 수 있는 **최장** 결정 게이트 거절문.

    결정 문안을 길게 지어 `heads` 의 120자 슬라이스를 만충시킨다 — 현실 문안으로
    지으면 950자짜리가 나와 "최악" 이라는 이름이 거짓이 된다(재리뷰 I-1: 진짜
    최악은 1,068자라 여유가 118자뿐인데 그물은 그걸 안 쟀다).

    `make` 는 이슈를 만드는 함수(conn → 번호)다 — 안 주면 합격선 있는 일반 이슈다
    (이슈 #883: 조각 안내를 같은 틀로 잰다)."""
    if n_decisions is None:
        n_decisions = issues.DECISION_HEADS_MAX
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = (make or _scoped_issue)(conn)
    for i in range(n_decisions):
        _pending_decision(conn, iid, f"[결정 필요] {i}번 " + "가" * 300)
    # 이월 출처 표시(이슈 #2006)도 최악에 넣는다 — 결정마다 「(이월: #<이슈>.<순번>)」과 안내 한 줄이 붙는다.
    src = tracker.create(conn, "이월 출처", size="S")
    sid = tracker.add_decision(conn, src, title="원 결정", body="[결정 필요] 원")
    conn.execute("UPDATE issue_decision SET carried_from=? WHERE issue_id=?", (sid, iid))
    conn.commit()
    conn.close()
    code, text = issues.handle_close_api(iid, "요약", no_report="시험")
    assert code == 409
    assert text.count("(이월: #") == min(n_decisions, issues.DECISION_HEADS_MAX), "최악에 이월 표시가 안 실렸다"
    return text


def test_worst_case_409_survives_the_cli_cap(tmp_path, monkeypatch, capsys):
    """세션이 **실제로 읽는** 문자열에 탈출구 셋이 온전히 남는다(재리뷰 C1).

    없으면: 서버 반환값만 재는 그물은 통과하는데 `bin/issue-close` 가 본문을
    자른 뒤라 마지막 줄의 `--drop-decisions "<사유>"` 가 통째로 사라지고, 그
    자리에 문법적으로 그럴듯한 잘못된 명령이 남는다 — 그대로 따르면 같은 409 가
    다시 뜬다(A1 이 없애려던 무한 루프의 부분 복원)."""
    body = _worst_case_409(tmp_path, monkeypatch)
    cli = _load_close_cli()
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setattr(cli.urllib.error, "HTTPError", _FakeHTTPError)

    def _raise(*_a, **_k):
        raise _FakeHTTPError(409, body)

    monkeypatch.setattr(cli.urllib.request, "urlopen", _raise)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-close", "7", "요약"])
    shown = str(e.value)
    assert '--drop-decisions "<사유>"' in shown, "탈출구 ③ 이 잘려 나갔다"
    assert "/issue-wait-decision 1\n" in shown, "탈출구 ② 가 잘려 나갔다"   # 이슈 #1799 — ② 는 결정 재개 표식
    assert "--via-session" in shown, "탈출구 ① 이 잘려 나갔다"
    # **상한 자체를 앵커로 잡는다**(재리뷰 I-1). 위 셋만 재면 상한을 1000 으로
    # 낮춰도 이 그물이 초록으로 통과한다 — 잰 본문이 그때 마침 짧아서다.
    # 서버 최악이 상한 안이라는 성질을 직접 걸어 두면 어느 쪽 값을 건드려도
    # 여기가 먼저 빨개진다.
    assert len(body) < cli.MAX_ERR_CHARS, (
        f"서버 최악 {len(body)}자가 CLI 상한 {cli.MAX_ERR_CHARS}자를 넘는다")


def test_decision_heads_are_capped(tmp_path, monkeypatch):
    """결정이 많아도 목록이 안내를 밀어내지 않는다 — 앞 N건 + 건수."""
    body = _worst_case_409(tmp_path, monkeypatch, n_decisions=9)
    # 머리말에도 `[결정 필요]` 가 들어가므로 **목록 행**만 센다.
    rows = [ln for ln in body.splitlines() if ln.startswith("  - ")]
    assert len(rows) == issues.DECISION_HEADS_MAX + 1      # + '(외 N건)' 행
    assert f"(외 {9 - issues.DECISION_HEADS_MAX}건" in rows[-1]
    assert "9건이 남아 있다" in body, "전체 건수는 여전히 말한다"


# ── A1 의 짝: 조각·조정 이슈는 후속 이슈로 이월할 수 없다(이슈 #883) ─────────────────

def _fragment(conn, scoped=True):
    """조정 이슈 밑의 조각. 합격선이 있는 쪽이 `coord-launch` 가 띄우는 정상 모양이고, 없는 쪽은
    `issue-new --parent` 로 만든 모양이다 — 둘 다 같은 안내를 받는다(후속 이월 길을 아예 안 싣는다)."""
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    body = issues.apply_scope("본문", _SCOPE) if scoped else "합격선 없는 본문"
    return tracker.create(conn, "조각", body=body, size="S", parent_id=cid)


def _coord_issue(conn, scoped=True):
    """조정 이슈 자신 — 조정자가 닫는 이슈다. 조정자는 `issue-followup` 을 못 쓴다(`handle_handoff_api` 의 조정자 칸 409,
    이슈 #841) — 조각과 같은 사정이라 같은 안내를 받는다. 합격선 유무가 안내를 가르지 않는 것도 같다."""
    body = issues.apply_scope("본문", _SCOPE) if scoped else "합격선 없는 본문"
    return tracker.create(conn, "큰 일", body=body, size="L", tags="조정")


_BIN = config.CLI_BIN
_FRAG_GATES = pytest.mark.parametrize("scoped", [True, False], ids=["scope", "no-scope"])
_NO_FOLLOWUP = pytest.mark.parametrize("make", [_fragment, _coord_issue], ids=["fragment", "coord-issue"])


@_NO_FOLLOWUP
@_FRAG_GATES
def test_decision_gate_on_a_fragment_or_coord_issue_does_not_send_it_to_issue_followup(
        tmp_path, monkeypatch, make, scoped):
    """조각과 조정 이슈의 미응답 결정 409 는 거절되는 `issue-followup` 으로 보내지 않는다.

    없으면: 조각은 `issue-followup` 을 어느 갈래로도 못 쓰고(`handle_handoff_api` 409, 이슈 #883) 조정자도
    못 쓰는데(조정자 칸 409, 이슈 #841) 닫기 거절문이 그 명령을 권해 서버 메시지 둘이 서로 모순된다 — 안내대로 한
    세션은 다른 409 를 받고 빠져나갈 길을 잃는다. 합격선 유무와 무관하게 같은 안내다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = make(conn, scoped)
    _pending_decision(conn, iid)
    conn.close()
    code, text = issues.handle_close_api(iid, "요약", no_report="시험")
    assert code == 409
    assert "issue-followup" not in text
    assert "--outside" not in text and "--body-file" not in text
    assert "같은 이슈에 이어붙는다" not in text
    # 이월할 길이 없다는 말은 둘 다에 맞는 한 문장이다 — 조각 전용 표현이 아니다
    assert "조정 하위 이슈와 조정 이슈는 후속 이슈를 만들 수 없어 이월할 길이 없다" in text
    assert "조각은 후속 이슈를 만들 수 없어" not in text
    # 머리는 그대로다 — 건수와 결정 목록
    assert "미응답 [결정 필요] 1건이 남아 있다" in text
    assert "값을 1 로 둘까 2 로 둘까" in text
    # 셋이 복붙할 수 있는 모양으로 온전히, 이 순서로 있다
    answer = f'{_BIN}/issue-answer {iid}.<번호> <선택지번호> --via-session "<사용자 원문>"'
    wait = f"{_BIN}/issue-wait-decision {iid}\n"
    drop = f'{_BIN}/issue-close {iid} "<요약>" --drop-decisions "<사유>" --end <완료|절단|인계>'
    for cmd in (answer, wait, drop):
        assert cmd in text, cmd
    assert "--session-default" in text
    assert text.index(answer) < text.index(wait) < text.index(drop)


@_NO_FOLLOWUP
@_FRAG_GATES
def test_the_exits_the_no_followup_gate_offers_really_work(tmp_path, monkeypatch, make, scoped):
    """안내한 셋이 조각·조정 이슈에서 실제로 빠져나가는 길이다 — 글자만 재면 '있지도 않은 탈출구' 를
    통과시킨다(A1 의 `escapes_via_outside` 와 같은 이유). ③ 은 닫히고, ② 는 표식이 달리고,
    ① 은 답이 닫기를 연다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    dropped, waiting, answered = (make(conn, scoped) for _ in range(3))
    for iid in (dropped, waiting, answered):
        _pending_decision(conn, iid)
    # ③ 결정이 더는 유효하지 않다
    code, text = issues.handle_close_api(dropped, "요약", no_report="시험",
                                         drop_decisions="유효하지 않다", end="절단")
    assert code == 200, text
    # ② 표식을 달고 멈춘다
    code, _body, _loc = decisions.handle_wait_decision(
        waiting, {"on": ["1"], "by": ["session"]})
    assert code == 200
    assert tracker.WAIT_DECISION_TAG in (tracker.get(conn, waiting)["tags"] or "").split(",")
    # ① 대화로 받은 답을 옮겨 적고 나면 닫힌다
    did = tracker.unanswered_decisions(conn, answered)[0]["id"]
    code, _body, _loc = decisions.handle_answer(did, {"text": ["승인"], "via": ["session"]})
    assert code == 200
    code, text = issues.handle_close_api(answered, "요약", no_report="시험", end="완료")
    assert code == 200, text
    conn.close()


def test_decision_gate_still_carries_a_fragments_decisions_to_an_open_child(
        tmp_path, monkeypatch):
    """게이트 논리는 그대로다 — 열린 후속(자식)이 있으면 조각도 결정을 이월하고 닫는다. 갈리는 것은 거절문뿐이다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _fragment(conn)
    _pending_decision(conn, iid)
    kid = tracker.create(conn, "조각의 후속", size="S", parent_id=iid)
    conn.close()
    code, text = issues.handle_close_api(iid, "요약", no_report="시험", end="완료")
    assert code == 200, text
    assert f"decisions-carried: 1건 → #{kid}" in text


@_FRAG_GATES
def test_decision_gate_on_a_coord_issue_never_carries_to_its_open_fragment(tmp_path, monkeypatch, scoped):
    """조정 이슈는 열린 조각이 있어도 미응답 결정을 이월하지 않고 409 로 막는다(이슈 #883 최종 리뷰). `_open_child` 는 조정
    이슈의 열린 조각도 「열린 후속」으로 집는다 — 이월하면 조정자에게 묻던 결정이 조각 결정함으로 옮겨 가 사람이 답해도
    조정자에게 닿지 않는다. 멈춘 조각을 「그대로 두고 사람이 본다」로 열어 둔 채 조정 이슈를 닫는 판이다. 거절문은 조정
    이슈의 셋 그대로이고, 아무것도 옮기거나 닫지 않으며 조각의 로그도 그대로다. 반대 상태(일반 부모와 조각은 열린 자식으로
    이월하고 닫는다)는 test_issue107 의 `test_close_carries_decisions_to_open_followup` 과 바로 위 테스트가 잰다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    cid = _coord_issue(conn, scoped)
    _pending_decision(conn, cid)
    frag = tracker.create(conn, "조각", body=issues.apply_scope("본문", _SCOPE), size="S", parent_id=cid)
    assert issues._open_child(conn, cid)["id"] == frag          # 판정이 없으면 이 조각이 이월 대상이다
    did = tracker.unanswered_decisions(conn, cid)[0]["id"]
    frag_logs = [(e["id"], e["text"]) for e in tracker.logs(conn, frag)]
    conn.close()
    code, text = issues.handle_close_api(cid, "요약", no_report="시험", end="완료")
    assert code == 409, text
    assert "decisions-carried" not in text
    assert "조정 하위 이슈와 조정 이슈는 후속 이슈를 만들 수 없어 이월할 길이 없다" in text
    for cmd in (f'{_BIN}/issue-answer {cid}.<번호> <선택지번호> --via-session "<사용자 원문>"',
                f"{_BIN}/issue-wait-decision {cid}\n",
                f'{_BIN}/issue-close {cid} "<요약>" --drop-decisions "<사유>" --end <완료|절단|인계> --keep-session'):
        assert cmd in text, cmd
    conn = tracker.connect()
    assert tracker.get(conn, cid)["state"] != "done"
    assert [d["id"] for d in tracker.unanswered_decisions(conn, cid)] == [did]
    assert tracker.get_decision(conn, did)["state"] == "open"
    assert tracker.unanswered_decisions(conn, frag) == []
    assert [(e["id"], e["text"]) for e in tracker.logs(conn, frag)] == frag_logs
    conn.close()


@pytest.mark.parametrize("scoped", [True, False], ids=["scope", "no-scope"])
@pytest.mark.parametrize("kind", ["child-of-plain-parent", "child-of-a-fragment"])
def test_decision_gate_text_of_a_non_fragment_keeps_the_old_exits(
        tmp_path, monkeypatch, scoped, kind):
    """반대 상태 — 조각이 아닌 이슈(부모가 조정 이슈가 아닌 자식, 조각의 자식)는 종전 안내 그대로다.
    조각 판정은 직접 부모(`coord.parent_coord`)뿐이라 조각의 자식은 조각이 아니다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    parent = (tracker.create(conn, "일반 부모", size="M") if kind == "child-of-plain-parent"
              else _fragment(conn))
    body = issues.apply_scope("본문", _SCOPE) if scoped else "합격선 없는 본문"
    iid = tracker.create(conn, "자식", body=body, size="S", parent_id=parent)
    _pending_decision(conn, iid)
    conn.close()
    code, text = issues.handle_close_api(iid, "요약", no_report="시험")
    assert code == 409
    assert "issue-followup" in text
    # 합격선 갈래의 ② 는 결정 재개 표식이다(이슈 #1799) — `--outside` 자식은 결정 이월을 받지 않는다.
    assert ("issue-wait-decision" in text) is scoped and ("--body-file" in text) is not scoped
    assert "--outside" not in text
    assert "조각과 조정 이슈는" not in text


@pytest.mark.parametrize("kind", ["plain", "scoped", "fragment", "coord-issue"])
def test_the_drop_exit_of_every_gate_branch_closes_in_one_go(tmp_path, monkeypatch, kind):
    """세 갈래(조각·조정 이슈 / 합격선 이슈 / 일반 이슈) 모두 ③ `--drop-decisions` 안내를 그대로 따르면 종료 유형(`--end`)
    409 를 한 번 더 받지 않고 닫힌다. `--end` 가 빠져 있으면 안내한 명령이 바로 다음 게이트에서 다시 거절한다. 조정 이슈의
    ③ 만 `--keep-session` 을 단다 — 조정 이슈를 닫는 쪽은 조정자 자신이라 빠지면 `bin/issue-close` 가 그 세션을 120초 뒤
    멈추고, 조각은 제 조각을 닫은 조각 세션이 멈추는 것이 맞다. 안내의 자리표시(`<요약>`·`<사유>`·`<완료|절단|인계>`)를
    채워 진짜 CLI 파서에 넣고 그 값으로 서버를 부른다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = {"plain": lambda c: tracker.create(c, "판", body="합격선 없는 본문", size="M"),
           "scoped": _scoped_issue, "fragment": _fragment, "coord-issue": _coord_issue}[kind](conn)
    _pending_decision(conn, iid)
    conn.close()
    code, text = issues.handle_close_api(iid, "요약", no_report="시험")
    assert code == 409
    line = next(ln for ln in text.splitlines() if "--drop-decisions" in ln)
    keep_session = kind == "coord-issue"
    assert line.strip() == (f'{_BIN}/issue-close {iid} "<요약>" --drop-decisions "<사유>" --end <완료|절단|인계>'
                            + (" --keep-session" if keep_session else ""))
    fill = {"<요약>": "끝", "<사유>": "유효하지 않다", "<완료|절단|인계>": "절단"}
    keep, _no_report, drop, end, rest = _load_close_cli().parse_args(
        [fill.get(a, a) for a in shlex.split(line)[1:]])
    assert (keep, drop, end, rest) == (keep_session, "유효하지 않다", "절단", [str(iid), "끝"])
    code, text = issues.handle_close_api(iid, rest[1], no_report="시험", drop_decisions=drop, end=end)
    assert code == 200, text


@_NO_FOLLOWUP
@_FRAG_GATES
def test_a_no_followup_gate_text_survives_the_cli_cap(tmp_path, monkeypatch, make, scoped):
    """조각·조정 이슈 안내도 최장 목록(결정 문안이 길어 `heads` 가 만충)에서 CLI 가 자른 뒤에 셋이 온전히 남는다.

    상한을 넘으면 마지막 줄의 `--drop-decisions "<사유>" --end …`(조정 이슈는 그 끝의 `--keep-session` 부터)가 먼저
    사라지고 그 자리에 그럴듯한 잘못된 명령이 남는다(A1 의 재리뷰 C1 과 같은 이유)."""
    body = _worst_case_409(tmp_path, monkeypatch, make=lambda c: make(c, scoped))
    cli = _load_close_cli()
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setattr(cli.urllib.error, "HTTPError", _FakeHTTPError)

    def _raise(*_a, **_k):
        raise _FakeHTTPError(409, body)

    monkeypatch.setattr(cli.urllib.request, "urlopen", _raise)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue-close", "7", "요약"])
    shown = str(e.value)
    assert "--via-session" in shown, "탈출구 ① 이 잘려 나갔다"
    assert "issue-wait-decision" in shown, "탈출구 ② 가 잘려 나갔다"
    drop = '--drop-decisions "<사유>" --end <완료|절단|인계>' + (" --keep-session" if make is _coord_issue else "")
    assert drop in shown, "탈출구 ③ 이 잘려 나갔다"
    assert len(body) < cli.MAX_ERR_CHARS, (
        f"조각·조정 이슈 최악 {len(body)}자가 CLI 상한 {cli.MAX_ERR_CHARS}자를 넘는다")


def test_close_bg_line_stays_hidden(monkeypatch, capsys):
    """`bg:` 줄은 내부 계약이라 이 갈래에서도 안 보인다."""
    cli = _load_close_cli()
    _stopped, out = _run_close(cli, monkeypatch, capsys, "aaaaaaaa",
                               "\nbg: aaaaaaaa bbbbbbbb", ["issue-close", "7", "요약"])
    assert "bg:" not in out and "stop-work:" not in out


if __name__ == "__main__":       # pragma: no cover
    raise SystemExit(pytest.main([__file__]))


# ── 이슈 #1674 머지 전 리뷰: 회차 절의 닫기 줄 판정·결정 로그 머리말 ─────────────

def test_handoff_moved_line_is_not_a_close_line(tmp_path, monkeypatch):
    """「[인계] 잔여를 후속 #N 로 넘김」 은 닫기 줄이 아니다 — 「## 이번 회차」 가 그대로 선다.

    머리가 `[인계]` 라 닫기 줄과 같아 보이지만 후속을 딴 기록이다(부모를 안 닫는 길도 쓴다). 없으면:
    그 줄 하나로 이번 회차 인계문이 로그 한 줄로 되접혀, 가장 중요한 지시가 다시 안 보인다."""
    iid = _two_rounds(tmp_path, monkeypatch, "옛머리", "새머리 지시")
    conn = tracker.connect()
    tracker.add_log(conn, iid, f"{issues.HANDOFF_MOVED_PREFIX}99 로 넘김")
    conn.close()
    p = _prompt_of(iid)
    assert "## 이번 회차" in p and p.index("## 이번 회차") < p.index("새머리 지시") < p.index("## 이슈 본문")


def test_real_close_line_retires_the_handoff(tmp_path, monkeypatch):
    """역회귀 — 진짜 닫기 줄(`[완료] …`) 뒤 다시 연 발사는 옛 인계문을 「이번 회차」 로 받지 않는다."""
    iid = _two_rounds(tmp_path, monkeypatch, "옛머리", "새머리 지시")
    conn = tracker.connect()
    tracker.add_log(conn, iid, "[완료] 다 닫았다")
    conn.close()
    assert "## 이번 회차" not in _prompt_of(iid)


def test_log_header_keeps_previous_pan_remainder_as_instruction(tmp_path, monkeypatch):
    """결정 로그 머리말이 앞 판이 남긴 `[잔여]` 를 지시로 묶는다(분할 사슬 — 앞 판은 다음 판 로그로 잔여를 넘긴다).

    없으면: 머리말이 「사람이 적은 방향과 답한 결정」 으로 좁아져, 세션이 쓴 `[잔여]` 를 참고로 읽고 건너뛴다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = tracker.create(conn, "다음 판", body="본문", size="M")
    tracker.add_log(conn, iid, "[잔여] 앞 판이 못 한 시험 둘")
    conn.close()
    p = _prompt_of(iid)
    assert "이 판이 뜨기 전에 남은 줄(앞 판이 남긴 `[잔여]` 포함)은 이번 판의 처리 지침이다" in p
    assert "사람이 적은 방향과 답한 결정은" not in p
