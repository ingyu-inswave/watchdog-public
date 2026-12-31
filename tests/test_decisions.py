"""결정 개체화 그물(이슈 #404)."""
import datetime
import glob
import json
import os
import sqlite3
import sys
import tempfile

import pytest

import tracker


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


LIVE_DB = "~/.watchdog/tracker.db"
# 두 실데이터 테스트가 단언하는 하한과 같은 값 — 이 아래면 "실데이터 없음"이다.
LIVE_MIN_DECISIONS = 100


def _live_corpus_conn():
    """라이브 `~/.watchdog/tracker.db` 를 **잠금을 지키며** 연다 — 없거나, 있어도
    결정 말뭉치가 비었거나 적으면(노트북처럼 DB 파일만 있고 비어 있는 머신) SKIP.

    `immutable=1` 로 열지 않는다. 그 플래그는 "이 파일은 안 바뀐다"는 약속이라
    SQLite 가 잠금도 WAL 도 통째로 건너뛰고 본체 파일을 그대로 읽는데, 이
    DB 는 관제소가 상시 쓰는 파일이고 WAL 체크포인트가 그 본체 파일에 페이지를
    옮겨 적는다. 그 사이에 읽으면 찢어진 이미지를 볼 수 있고, 증상은 게이트
    로그에 이름도 안 남는 **한 건짜리 red** 다(2026-09-21 큐 483 #712 —
    5936개 중 1건이 지고 재현이 안 됐다). `mode=ro` 는 같은 읽기 전용이면서
    WAL 스냅샷을 제대로 잡는다.
    """
    live = os.path.expanduser(LIVE_DB)
    if not os.path.exists(live):
        pytest.skip("라이브 DB 없음")
    c = sqlite3.connect(f"file:{live}?mode=ro", uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        n = c.execute("SELECT count(*) FROM issue_log WHERE text LIKE ?",
                      (tracker.DECISION_PREFIX + "%",)).fetchone()[0]
    except sqlite3.OperationalError:
        n = 0  # issue_log 테이블 자체가 없다 — 빈 DB 와 같이 본다
    if n < LIVE_MIN_DECISIONS:
        c.close()
        pytest.skip(f"라이브 결정 말뭉치 없음({n}건) — 실데이터가 없는 머신")
    return c


def _fake_live_db(tmp_path, n_decisions):
    p = tmp_path / "live.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE issue_log (id INTEGER PRIMARY KEY, text TEXT)")
    c.executemany("INSERT INTO issue_log (text) VALUES (?)",
                  [(tracker.DECISION_PREFIX + f" 질문 {i}",)
                   for i in range(n_decisions)])
    c.commit()
    c.close()
    return str(p)


def test_live_corpus_conn_skips_when_corpus_empty(tmp_path, monkeypatch):
    """테이블은 있어도 결정 말뭉치가 하한 미만이면 SKIP — 노트북의 빈 DB 가 거짓 RED 를 못 낸다."""
    monkeypatch.setattr(sys.modules[__name__], "LIVE_DB",
                        _fake_live_db(tmp_path, 0))
    with pytest.raises(pytest.skip.Exception):
        _live_corpus_conn()


def test_live_corpus_conn_skips_when_table_missing(tmp_path, monkeypatch):
    p = tmp_path / "bare.db"
    sqlite3.connect(p).close()
    monkeypatch.setattr(sys.modules[__name__], "LIVE_DB", str(p))
    with pytest.raises(pytest.skip.Exception):
        _live_corpus_conn()


def test_live_corpus_conn_opens_when_corpus_enough(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "LIVE_DB",
                        _fake_live_db(tmp_path, LIVE_MIN_DECISIONS))
    c = _live_corpus_conn()
    try:
        assert c.execute("SELECT count(*) FROM issue_log").fetchone()[0] \
            == LIVE_MIN_DECISIONS
    finally:
        c.close()


def _issue(conn, title="테스트 이슈", state="open"):
    return tracker.create(conn, title, state=state, size="M")


def test_add_decision_assigns_seq_from_one(conn):
    iid = _issue(conn)
    a = tracker.add_decision(conn, iid, title="첫째", body="본문 A",
                             options=["그대로", "고친다"], default_opt=1)
    b = tracker.add_decision(conn, iid, title="둘째", body="본문 B")
    assert tracker.get_decision(conn, a)["seq"] == 1
    assert tracker.get_decision(conn, b)["seq"] == 2


def test_seq_is_not_reused_after_close(conn):
    """주소 404.2 가 영구히 같은 질문을 가리켜야 딥링크·CLI 가 안 어긋난다."""
    iid = _issue(conn)
    a = tracker.add_decision(conn, iid, title="첫째", body="A")
    tracker.set_decision_state(conn, a, "dropped")
    b = tracker.add_decision(conn, iid, title="둘째", body="B")
    assert tracker.get_decision(conn, b)["seq"] == 2


def test_seq_is_unique_per_issue(conn):
    """주소 유일성은 DB 가 강제한다 — 조회 후 넣는 방식만으로는 동시 쓰기에서 샌다."""
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="첫째", body="b")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO issue_decision (issue_id, seq, title, body, created)"
            " VALUES (?, 1, '수동 중복', 'b', ?)", (iid, tracker._now()))


def test_options_roundtrip_as_json(conn):
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나", "다"])
    assert tracker.decision_options(tracker.get_decision(conn, did)) == \
        ["가", "나", "다", tracker.STATUS_QUO_LABEL]


def test_answer_decision_records_source(conn):
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    assert tracker.answer_decision(conn, did, answer="2", answer_opt=2,
                                   by="user") is True
    row = tracker.get_decision(conn, did)
    assert row["state"] == "answered"
    assert row["answer_opt"] == 2
    assert row["answered_by"] == "user"
    assert row["answered_at"]


def test_reopen_clears_answer_and_notified_at(conn):
    """되돌리면 타이머가 알림부터 다시 시작해야 한다 — notified_at 을 지운다."""
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, did)
    tracker.answer_decision(conn, did, answer="1", answer_opt=1,
                            by="default-auto")
    assert tracker.reopen_decision(conn, did) is True
    row = tracker.get_decision(conn, did)
    assert row["state"] == "open"
    assert row["answered_by"] is None or row["answered_by"] == ""
    assert row["notified_at"] is None or row["notified_at"] == ""


def test_decisions_filters_by_state(conn):
    iid = _issue(conn)
    a = tracker.add_decision(conn, iid, title="열림", body="b")
    b = tracker.add_decision(conn, iid, title="닫힘", body="b")
    tracker.set_decision_state(conn, b, "expired")
    ids = [r["id"] for r in tracker.decisions(conn, iid, state="open")]
    assert ids == [a]


def test_schema_is_idempotent(conn):
    """conn 을 두 번 열어도 CREATE TABLE IF NOT EXISTS 가 터지지 않는다."""
    c2 = tracker.connect()
    try:
        c2.execute("SELECT COUNT(*) FROM issue_decision")
    finally:
        c2.close()


REAL_A = ("[결정 필요] 납품 WAR 의 docs-dist 가 전 브랜드 무필터 — edgesquare 263 ·"
          " webtop 239 · matrix 35 항목이 실린다 · 이 판이 만든 것이 아니고 도입범위로"
          " 거른 매뉴얼은 별첨 zip 으로 따로 나가 합격선은 충족 · 1) 그대로 둔다"
          " 2) 별도 판으로 WAR 내 도움말에도 필터를 넣는다(전 고객사 영향) ·"
          " 기본값(답 없으면): 1) 그대로")

REAL_B = ("[결정 필요] (#212 이월) (#210 이월) (#209 이월) 전용 격리 SUT 프로비저닝"
          " 방식 — 1) 컨테이너(권고) 2) 격리 슬롯 · 기본값(답 없으면): 1(컨테이너)")

REAL_C = ("[결정 필요] 라이브 캠페인 go-ahead — 실 SUT 에 부하를 건다 ·"
          " 기본값(답 없으면): 없음(자원·위험 커 무응답 시 미실행 유지 — 공리 2/3)")

REAL_D = ("[결정 필요] 프로젝트팀 전달 메일 발송 — 초안이 임시보관함에 있고 수신자가"
          " 박혀 있다 · 1) 수신자를 바꿔 그대로 발송 2) 문안 손본 뒤 발송 3) 보류 ·"
          " 기본값(답 없으면): 발송하지 않고 대기(세션은 발송 권한을 쓰지 않는다)")


def test_parse_title_stops_at_em_dash():
    assert tracker.parse_decision(REAL_A)["title"] == "납품 WAR 의 docs-dist 가 전 브랜드 무필터"


def test_parse_options_two():
    opts = tracker.parse_decision(REAL_A)["options"]
    assert len(opts) == 2
    assert opts[0] == "그대로 둔다"
    assert "별도 판으로" in opts[1]


def test_parse_default_opt_from_number():
    assert tracker.parse_decision(REAL_A)["default_opt"] == 1


def test_parse_strips_repeated_carry_prefixes():
    """실데이터에 3중 이월이 있다 — 하나만 벗기면 제목이 '(#210 이월) …' 이 된다."""
    d = tracker.parse_decision(REAL_B)
    assert d["carried_from"] == [212, 210, 209]
    assert d["title"] == "전용 격리 SUT 프로비저닝 방식"


def test_parse_default_opt_with_trailing_paren():
    assert tracker.parse_decision(REAL_B)["default_opt"] == 1


def test_parse_narrative_default_has_no_opt():
    """'없음(…)' 은 자동 적용 영구 제외 — 숫자로 캐면 안 된다."""
    d = tracker.parse_decision(REAL_C)
    assert d["default_opt"] is None
    assert d["default_note"].startswith("없음")


def test_parse_narrative_default_keeps_options():
    d = tracker.parse_decision(REAL_D)
    assert len(d["options"]) == 3
    assert d["default_opt"] is None
    assert "발송하지 않고 대기" in d["default_note"]


def test_parse_single_option_becomes_free_form():
    """선택지가 1개면 고를 게 없다 — 자유답변형으로 접는다."""
    d = tracker.parse_decision("[결정 필요] 뭔가 — 1) 하나뿐 · 기본값(답 없으면): 1")
    assert d["options"] == []
    assert d["default_opt"] is None


def test_parse_unparseable_keeps_body_and_title():
    """파싱 실패는 실패가 아니다 — 결정을 놓치는 쪽이 나쁘다."""
    raw = "[결정 필요] 형식을 안 지킨 한 줄짜리 물음"
    d = tracker.parse_decision(raw)
    assert d["options"] == []
    assert d["title"] == "형식을 안 지킨 한 줄짜리 물음"
    assert d["body"] == raw


def test_parse_default_opt_out_of_range_dropped():
    d = tracker.parse_decision(
        "[결정 필요] 범위 밖 — 1) 가 2) 나 · 기본값(답 없으면): 3")
    assert d["options"] == ["가", "나"]
    assert d["default_opt"] is None
    assert d["default_note"] == "3"


def test_parse_title_falls_back_to_middot():
    d = tracker.parse_decision("[결정 필요] 대시 없는 제목 · 1) 가 2) 나")
    assert d["title"] == "대시 없는 제목"


def _gen_snapshot_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "gen_decisions_snapshot",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "gen_decisions_snapshot.py"))
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    return gen


def test_synthetic_corpus_snapshot_matches():
    """합성 결정 본문 세트의 해석이 안 뒤집혔는가(결정 1083.8). 실데이터 판은 개인 쪽
    `watchdog-personal` 의 `home` 플러그인 `test_decisions_real.py` 가 라이브 DB 와 잰다.

    본문 세트가 줄어 모양 하나가 통째로 빠져도 대조는 초록이다 — 그래서 실데이터에서
    고정한 모양(기본값 번호·서술 기본값·이월 사슬·자유답변형·보기 넷)이 남았는지도 잰다."""
    gen = _gen_snapshot_module()
    with open(gen.OUT, encoding="utf-8") as f:
        snap = json.load(f)
    got = gen.build(gen.load_corpus())
    assert got == snap, "합성 본문 세트의 해석이 스냅샷과 다르다 — 회귀인지 개선인지 가린 뒤 생성기를 다시 돌린다"
    assert len(snap) >= 30
    assert any(e["default_opt"] for e in snap)
    assert any(e["default_opt"] is None and e["n_options"] for e in snap)
    assert any(len(e["carried_from"]) >= 3 for e in snap)
    assert any(e["n_options"] == 0 for e in snap)
    assert any(e["n_options"] >= 4 for e in snap)


def test_synthetic_corpus_rejects_malformed_line(tmp_path):
    """모양이 틀린 줄을 조용히 버리면 본문 세트가 줄어도 대조가 초록이다."""
    p = tmp_path / "corpus.txt"
    p.write_text("# 주석\n\n7 [결정 필요] 하나 — 1) 가 2) 나\n이슈 번호 없는 줄\n", encoding="utf-8")
    with pytest.raises(ValueError, match=":4:"):
        _gen_snapshot_module().load_corpus(str(p))


# --- R5/R6 위임: 실데이터 재검증 후 파서를 넓혔다(2026-09-08). 위 REAL_A~D
# 11개는 세션 규약을 인코딩하므로 그대로 둔다 — 아래는 브리프 4표본이 못
# 다루던 실데이터 형태를 추가로 고정한다(원문은 축약, 형태는 실데이터 그대로).
#
# R5(항목-경계 가드: 기본값 note 안에 `N)` 이 있으면 절 인정을 거부)는 log 6
# 같은 중첩 구조는 막았지만, `기본값(답 없으면): 1) 그대로` 처럼 **선택한
# 항목 번호를 되풀이하는 정상 기본값**까지 같이 막아 정확히 구조화되던 9건
# (REAL_A 포함)을 자유답변형으로 퇴행시켰다. R6은 note 안 `N)` 을 세는 대신
# **결과로 판정**한다 — 절을 뗀 판으로 모양을 잡아 보고 제목이 비면(=새 항목을
# 절로 잘못 삼켰다는 신호) 그때만 절을 안 뗀 판으로 되돌아간다.

def test_default_note_echoing_option_number_keeps_structure():
    """`기본값(답 없으면): 1) 그대로` 의 `1)` 은 중첩 항목이 아니라 기본값
    번호다 — note 안의 `N)` 을 세면 정상 결정 9건이 자유답변형으로 무너진다."""
    d = tracker.parse_decision(REAL_A)
    assert d["title"] == "납품 WAR 의 docs-dist 가 전 브랜드 무필터"
    assert len(d["options"]) == 2
    assert d["default_opt"] == 1


def test_parse_default_equals_no_parens():
    """실데이터: `기본값=C` — 등호, 괄호 절 없음(log 6)."""
    d = tracker.parse_decision(
        "[결정 필요] 메일 수신자 — A) 정민호 PO 단독 B) 정민호+윤서준 PO"
        " C) 내가 직접 전달(초안 유지) · 기본값=C")
    assert d["title"] == "메일 수신자"
    assert d["default_note"] == "C"


def test_parse_default_paren_no_colon_recovers_structure():
    """실데이터: `기본값(답 없으면) 2)` — 콜론 없이 번호로 바로 이어진다(log 168).

    R5(항목-경계 가드, note 안 `N)` 을 세어 거부)에서는 이 형태가 구조·
    기본값 둘 다 못 건지고 자유답변형으로 접혔다 — `2)` 가 새 항목인지
    기본값 표기인지 로컬 패턴만으로는 못 갈랐기 때문이다. R6(결과로 판정:
    절을 떼고 모양을 만들어 보고 제목이 안 비면 그대로 쓴다)에서는 이
    형태가 **완전히 복원된다** — 절을 떼도 제목이 안 비므로 그 판을 그대로
    쓴다. 이 테스트는 R6 전환으로 바뀐 실제 동작을 고정한다(R5 시절엔
    자유답변형이었다)."""
    d = tracker.parse_decision(
        "[결정 필요] cells 업로드 측정 승인 — 1) 지금 올려서 재라 ·"
        " 2) 안 올린다 · 3) 작은 표본으로 대신 재라 · 기본값(답 없으면) 2)")
    assert d["title"] == "cells 업로드 측정 승인"
    assert d["options"] == ["지금 올려서 재라", "안 올린다", "작은 표본으로 대신 재라"]
    assert d["default_opt"] == 2


def test_parse_nested_default_then_new_item_keeps_title():
    """실데이터: 항목 1 안에 `기본값=C, 발송 안 함` 이 박히고 뒤에 새 항목
    `2) 발송 형태` 가 이어진다(log 6) — `_NOTE_ITEM_RE` 가 note 중간의
    `2)` 를 새 항목으로 잡아 절 인정을 거부하므로 절 전체가 무시되고
    원문 전체로 다시 모양을 잡는다. letter 선택지(A/B/C)뿐이라 숫자
    옵션은 애초에 없다 — 제목만 살고 구조는 안 만든다(확실하지 않다)."""
    d = tracker.parse_decision(
        "[결정 필요] 메일 수신자 — A) 정민호 PO 단독 B) 정민호+윤서준 PO"
        " C) 내가 직접 전달(초안 유지). 기본값=C, 발송 안 함 · 2) 발송 형태"
        " — A) 새 메일 B) 회신")
    assert d["title"] == "메일 수신자"
    assert d["options"] == []


def test_default_clause_with_item_after_it_loses_nothing():
    """절 뒤에 항목이 이어지면 꼬리 절이 아니다 — 잘라 버리면 3번 선택지가
    흔적 없이 사라지는데 제목·기본값은 멀쩡해 아무도 못 알아챈다."""
    d = tracker.parse_decision(
        "[결정 필요] 배포 방식 — 1) 즉시 배포 2) 야간 배치 · "
        "기본값=1, 사유 있음 · 3) 롤백 계획도 필요")
    assert d["title"] == "배포 방식"
    assert d["options"] == []        # 확신이 없으면 구조를 만들지 않는다
    assert d["default_opt"] is None


def test_parse_hash_reference_not_option_boundary():
    """실데이터: 커밋 해시 `(6cb76d46c6)` 끝자리가 옵션 번호로 오탐되던
    자리(log 182) — 공백/문자열 시작 뒤에서만 옵션을 인정해 막는다."""
    d = tracker.parse_decision(
        "[결정 필요] 제품 완화는 develop 머지 완료(6cb76d46c6) — 남은 것은"
        " 실제로 살리는 방법이다 · 1) 화면 60건 등록 2) 장비 재설치")
    assert d["title"] == "제품 완화는 develop 머지 완료(6cb76d46c6)"
    assert d["options"] == ["화면 60건 등록", "장비 재설치"]


def test_parse_section_reference_not_option_boundary():
    """실데이터: spec 절 참조 `§9)` 가 옵션 번호로 오탐되던 자리(log 2117)."""
    d = tracker.parse_decision(
        "[결정 필요] 네트워크 측정 «병렬 4»(spec §6.3) 와 «동시 1»(spec §9)"
        " 충돌 — 현재는 §9 우선 · 1) 동시 한도 4 로 개정 2) 유지 ·"
        " 기본값(답 없으면): 2")
    assert d["title"] == "네트워크 측정 «병렬 4»(spec §6.3) 와 «동시 1»(spec §9) 충돌"
    assert d["options"] == ["동시 한도 4 로 개정", "유지"]
    assert d["default_opt"] == 2


def test_parse_number_paren_in_preamble_not_option():
    """#824 — 보기 앞 본문의 `종료코드 1)` 이 보기 1로 읽혀 보기가 넷이 되던
    자리(#803 결정 803.15 초안). 진짜 `1)` 부터 이어지는 사슬만 보기다."""
    d = tracker.parse_decision(
        "[결정 필요] 판 밖 발견의 등록 — 가) collect 서비스가 종료코드 1) 로"
        " 실패 나) 이력 재작성 — 1) 하나씩 등록 2) 고른 것만 3) 등록 안 함"
        " · 기본값: 없음 — 기다린다")
    assert d["title"] == "판 밖 발견의 등록"
    assert d["options"] == ["하나씩 등록", "고른 것만", "등록 안 함"]


def test_parse_number_paren_inside_option_stays_in_label():
    """#824 — 보기 라벨 안의 `2) 는` 이 셋째 보기를 만들던 자리(log 4400 형태)."""
    d = tracker.parse_decision(
        "[결정 필요] 전환 여부 — 1) 지금 전환 2) 미룬다 · 주의=그래서 2) 는"
        " 설치도 안 한다는 뜻이다 · 기본값(답 없으면): 2")
    assert d["options"] == ["지금 전환",
                            "미룬다 · 주의=그래서 2) 는 설치도 안 한다는 뜻이다"]
    assert d["default_opt"] == 2


def test_parse_closing_paren_number_not_option():
    """#824 — 괄호를 닫는 `라운드 2)` 가 보기 표지로 읽혀 라벨이 `(… 라운드`
    에서 잘리던 자리(log 9903·9504 형태)."""
    d = tracker.parse_decision(
        "[결정 필요] 눈 라운드 1 — 1) 이대로 졸업 2) 고칠 점 있음(이슈에 적어"
        " 주면 라운드 2) · 기본값: 없음 — 기다린다")
    assert d["options"] == ["이대로 졸업", "고칠 점 있음(이슈에 적어 주면 라운드 2)"]


def test_parse_unclosed_paren_in_preamble_keeps_options():
    """#824 — 본문의 짝 없는 `(`(깨진 글자 인용)가 뒤 보기 표지를 전부 괄호
    짝으로 삼키지 않는다(log 2547 형태). 띄어 쓴 경계에서 괄호 추적을 놓는다."""
    d = tracker.parse_decision(
        '[결정 필요] 안내 추가 — 노출 예 "Throughput (ë¡ê·¸ë³ ì…" · 선택지'
        " 1) 별도 이슈 2) 지금 넣는다 3) 안 넣는다 · 기본값(답 없으면): 1")
    assert d["options"] == ["별도 이슈", "지금 넣는다", "안 넣는다"]
    assert d["default_opt"] == 1


def test_parse_per_question_default_list_is_free_form():
    """#1222 — 물음 여럿을 한 줄에 적고 기본값 절이 물음별 기본값을 번호로
    나열하면(1215.4 원문) 그 나열이 단추가 된다. 단추 A·개인·ux 만 은 고를
    보기가 아니라 세 물음의 답 묶음이다 — 자유답변형으로 떨어뜨린다."""
    d = tracker.parse_decision(
        "[결정 필요] UX 에이전트 설계 승인 — 1) 접근: A 에이전트+프로필(권고)"
        " / B 스킬이 감싼다 / C 메인 세션 역할 · 2) 자리: 개인 ~/.claude/agents"
        "(권고, 팀 공개는 시범 뒤) / 관제소 플러그인 claude-plugin/agents ·"
        " 3) 관제소에서 띄우는 태그: ux 만(권고, ui 22건엔 결함 수리가 섞임)"
        " / ux+ui · 기본값(답 없으면): 1) A 2) 개인 3) ux 만 — 설계 8절")
    assert d["title"] == "UX 에이전트 설계 승인"
    assert d["options"] == []
    assert d["default_opt"] is None
    assert d["default_note"] == "1) A 2) 개인 3) ux 만 — 설계 8절"


def test_parse_default_number_echo_is_not_a_list():
    """`기본값: 1) 그대로` 처럼 번호 하나를 풀어 쓴 기본값은 나열이 아니다 —
    #1222 가드가 이 정상 결정까지 자유답변형으로 무너뜨리면 안 된다."""
    d = tracker.parse_decision(
        "[결정 필요] 옛 경로 — 1) 그대로 2) 지운다 · 기본값(답 없으면): 1) 그대로")
    assert d["options"] == ["그대로", "지운다"]
    assert d["default_opt"] == 1


def test_parse_recommend_tail_not_in_last_label():
    """#824 — 마지막 보기 뒤 `· 추천 1` 이 라벨에 섞이던 자리(803.2~803.4)."""
    d = tracker.parse_decision(
        "[결정 필요] 143 을 주간에도 쓸까 — 1) 주간 허용 2) 머지만 3) 야간만"
        "(효과 거의 없음) · 추천 1 · 기본값: 없음 — 기다린다")
    assert d["options"] == ["주간 허용", "머지만", "야간만(효과 거의 없음)"]


def test_parse_em_dash_inside_parenthetical_not_title_boundary():
    """실데이터 원문 그대로(log 219, 자체 표시 '무시해도 됨' 스모크 로그) —
    괄호 안 em-dash 에서 제목이 먼저 끊기던 자리."""
    d = tracker.parse_decision("[결정 필요] (스모크 시험 — 무시해도 됨) 알림 경로 확인용")
    assert d["title"] == "(스모크 시험 — 무시해도 됨) 알림 경로 확인용"


def test_real_corpus_parses_without_pollution():
    """실데이터 전수 불변식 — 값은 입력에서 파생되므로 자가 무효화가 없다.

    선택지에 기본값 절 잔재가 섞이면 폰에서 버튼 레이블이 지저분해지고,
    제목이 비면 목록에서 그 결정을 못 고른다."""
    c = _live_corpus_conn()
    try:
        texts = [r["text"] for r in c.execute(
            "SELECT text FROM issue_log WHERE text LIKE ?",
            (tracker.DECISION_PREFIX + "%",))]
    finally:
        c.close()
    assert len(texts) >= 100, "표본이 너무 적다"
    for raw in texts:
        d = tracker.parse_decision(raw)
        assert d["title"].strip(), f"제목이 비었다: {raw[:70]}"
        for o in d["options"]:
            # 낱말이 아니라 **절**을 잰다(이슈 #1326) — 「발사문 결정마다 기본값 의무」 같은 문장 속
            # 낱말은 선택지의 정당한 글이다. 절의 꼴은 `tracker.default_clause_leaked` 머리말.
            assert not tracker.default_clause_leaked(o), f"선택지에 기본값 절이 샜다: {o[:50]}"


# --- Task 3: 로그 등록 → 결정 행 생성 (issues.decision_from_log) ---------

def test_log_with_decision_prefix_creates_row(conn):
    import issues
    iid = _issue(conn)
    lid = tracker.add_log(conn, iid, REAL_A)
    did = issues.decision_from_log(conn, iid, lid, REAL_A)
    assert did is not None
    row = tracker.get_decision(conn, did)
    assert row["log_id"] == lid
    assert row["title"] == "납품 WAR 의 docs-dist 가 전 브랜드 무필터"
    assert row["state"] == "open"


def test_plain_log_creates_no_decision(conn):
    import issues
    iid = _issue(conn)
    lid = tracker.add_log(conn, iid, "[진행] 그냥 기록")
    assert issues.decision_from_log(conn, iid, lid, "[진행] 그냥 기록") is None
    assert tracker.decisions(conn, iid) == []


def test_decision_from_log_does_not_stamp_issue_number_as_carried_from(conn):
    """최종 리뷰 finding 4 — `(#7 이월)` 접두가 파싱하는 값은 **이슈 번호**
    인데, `carried_from` 칸은 다른 두 자리(`_carry_decisions`·
    `_fold_carry_chains`)가 전부 **결정 행 id** 로 채운다. `decision_from_
    log` 가 이슈 번호를 그대로 그 칸에 넣으면 두 의미가 섞인 값이 영구히
    박힌다 — 여기서는 아예 NULL 로 남기고, 접을 상대는 `_fold_carry_chains`
    가 본문을 다시 파싱해 찾는다."""
    import issues
    iid = _issue(conn)
    text = f"{tracker.DECISION_PREFIX} (#7 이월) 넘어온 질문"
    lid = tracker.add_log(conn, iid, text)
    did = issues.decision_from_log(conn, iid, lid, text)
    assert tracker.get_decision(conn, did)["carried_from"] is None


def test_decision_from_log_is_idempotent(conn):
    """같은 로그로 두 번 부르면 행이 하나여야 한다 — 백필·재시도 안전."""
    import issues
    iid = _issue(conn)
    lid = tracker.add_log(conn, iid, REAL_A)
    a = issues.decision_from_log(conn, iid, lid, REAL_A)
    b = issues.decision_from_log(conn, iid, lid, REAL_A)
    assert a == b
    assert len(tracker.decisions(conn, iid)) == 1


# --- Task 3 검증: notified_at 은 실제 도달했을 때만 선다. `notify.emit_detail`
# 은 게이트에 막히면 (False, 사유) 를 내지만, 게이트를 지나고도 발행 자체가
# 실패하면 (False, "") 를 낸다 — 사유 문자열이 아니라 **pushed 불리언**으로
# 판단해야 두 경우가 모두 안전하다(브리프 handle_log 코드가 `if pushed:` 로
# 짜여 있는 이유). 여기서는 emit_detail 을 스텁으로 갈아 두 방향을 직접 잰다.

def test_handle_log_quiet_gate_does_not_stamp_notified(conn, monkeypatch):
    """조용시간 등으로 막힌 알림은 notified_at 을 안 남겨야 한다 — 안 그러면
    자는 동안 1시간 자동 확정 타이머(Task 10)가 돌아 아침에 다 확정돼 있다."""
    import issues
    monkeypatch.setattr(issues.notify, "emit_detail",
                        lambda *a, **kw: (False, "quiet"))
    iid = _issue(conn)
    issues.handle_log(iid, {"text": [REAL_A], "back": [""]})
    did = tracker.decisions(conn, iid)[0]["id"]
    assert tracker.get_decision(conn, did)["notified_at"] is None


def test_handle_log_real_delivery_stamps_notified(conn, monkeypatch):
    """게이트를 지나 실제로 나간 알림은 notified_at 을 남긴다."""
    import issues
    monkeypatch.setattr(issues.notify, "emit_detail",
                        lambda *a, **kw: (True, ""))
    iid = _issue(conn)
    issues.handle_log(iid, {"text": [REAL_A], "back": [""]})
    did = tracker.decisions(conn, iid)[0]["id"]
    assert tracker.get_decision(conn, did)["notified_at"] is not None


# --- 리뷰 라운드 1: decision_from_log 의 사전 조회는 check-then-act다. WAL
# 에서 두 커넥션이 둘 다 사전 조회를 통과한 뒤 하나만 idx_decision_log 를
# 통과하는 경합이 가능하다 — handle_log 경로에서는 log_id 가 그 호출 안에서
# 갓 만들어져 아무도 못 겨루지만, Task 12 백필은 여러 로그를 훑으며 같은
# 함수를 재호출하므로 "대부분 안전"으로는 부족하다(R8 이 이미 세운 원칙:
# 코드가 못 지키는 성질을 docstring 이 주장하면 안 된다 — 그래서 성질을
# 채웠다).

def test_decision_from_log_recovers_when_race_lost(conn, monkeypatch):
    """조회와 INSERT 사이에 다른 커넥션이 끼면 UNIQUE 가 진 쪽을 막는다.
    그때 예외를 던지면 백필이 중간에 죽는다 — 상대가 만든 행을 돌려줘야 한다.

    스텁이 상태를 갖는 이유: `monkeypatch.setattr` 은 모듈 전역 이름을
    바꾸므로, `decision_from_log` 안에서 두 번 불리는 `_existing_decision_id`
    (① 사전 조회 ② 경합 복구 재조회)가 **똑같이** blind 된다. 둘 다 계속
    None 을 내면 복구 분기가 `have is None` 으로 다시 raise 해 버려, 이
    테스트가 실제로 재려는 성질("복구가 상대 행을 진짜로 찾아 돌려준다")을
    아예 못 지나가 보지도 못한 채 실패한다 — 복구 재조회 로직 자체가 검증
    대상이라 인라인 SQL 로 우회해 비켜가지 않고, 대신 **첫 호출(=사전 조회,
    WAL 에서 상대 커밋이 아직 안 보이는 순간)만 None 으로 흉내내고 둘째
    호출(=복구 재조회, 커밋 이후 시점)은 진짜 함수로 넘겨** 실존하는 상대
    행을 스스로 찾게 했다."""
    import issues
    iid = _issue(conn)
    lid = tracker.add_log(conn, iid, REAL_A)
    # "상대 커넥션"을 같은 conn 으로 흉내낸다 — 결과(행이 먼저 있다)는
    # 두 커넥션이든 한 커넥션이든 add_decision 관점에서 같다(UNIQUE 는
    # 커넥션을 안 가린다).
    winner = tracker.add_decision(conn, iid, log_id=lid, title="상대", body="b")
    real = issues._existing_decision_id
    calls = []

    def _stub(c, l):
        calls.append(1)
        return None if len(calls) == 1 else real(c, l)

    monkeypatch.setattr(issues, "_existing_decision_id", _stub)
    assert issues.decision_from_log(conn, iid, lid, REAL_A) == winner
    assert len(calls) == 2              # 사전 조회 1 + 복구 재조회 1


# --- Task 4 회귀: 대괄호 휴리스틱 폐기(#404). 판정 원천이 issue_decision.state
# 로 바뀌므로, 두 실사례(#385 세션 경유 응답 · #304 무관 로그)가 옳게 갈리고
# 부분 응답이 나머지를 삼키지 않는지, 옛 소비자가 기대하는 별칭이 살아
# 있는지를 잰다.

def test_partial_answer_leaves_the_rest_open(conn):
    """#399 재현 — 결정 4건 중 2번만 답하면 나머지 3건이 남아야 한다.
    옛 판정은 사람 로그 한 줄이 앞의 전부를 삼켰다."""
    iid = _issue(conn)
    ids = [tracker.add_decision(conn, iid, title=f"결정 {i}", body="b",
                                options=["가", "나"]) for i in range(4)]
    tracker.answer_decision(conn, ids[1], answer="1", answer_opt=1, by="user")
    left = [r["id"] for r in tracker.unanswered_decisions(conn, iid)]
    assert left == [ids[0], ids[2], ids[3]]


def test_session_relayed_answer_resolves(conn):
    """#385 재현 — 사용자가 대화로 답하고 세션이 옮겨 적으면 해소여야 한다.
    옛 판정은 `[` 로 시작한다는 이유로 영원히 미응답이라 말했다."""
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"], default_opt=1)
    tracker.add_log(conn, iid, "[기본값 적용] 사용자 '권장대로'")
    tracker.answer_decision(conn, did, answer="권장대로", answer_opt=1,
                            by="user-via-session")
    assert tracker.unanswered_decisions(conn, iid) == []


def test_unrelated_log_does_not_close_decisions(conn):
    """#304 재현 — 오입력 `--help` 한 줄이 앞의 결정을 닫으면 안 된다."""
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b")
    tracker.add_log(conn, iid, "--help")
    assert [r["id"] for r in tracker.unanswered_decisions(conn, iid)] == [did]


def test_unanswered_rows_carry_text_and_at_aliases(conn):
    """기존 소비자 4곳이 e["text"]·e["at"] 로 읽는다 — 별칭이 빠지면
    close 게이트 메시지가 KeyError 로 죽는다."""
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="t", body="본문 원문")
    r = tracker.unanswered_decisions(conn, iid)[0]
    assert r["text"] == "본문 원문"
    assert r["at"]


# --- Task 5: 답 API — decisions.handle_answer · handle_reopen (이슈 #404).
# 빈 답·범위 밖 선택지는 400 으로 거절한다 — #177 의 `처리방향: 이번ㅇ` 같은
# 오타 제출이 아무 방어 없이 저장된 실사례가 그 근거다.

def test_answer_by_option_number(conn):
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    code, _b, _loc = dmod.handle_answer(did, {"opt": ["2"]})
    assert code in (200, 302)
    row = tracker.get_decision(conn, did)
    assert row["answer_opt"] == 2 and row["answered_by"] == "user"


def test_answer_rejects_blank(conn):
    """#177 의 `처리방향: 이번ㅇ` 같은 오타 제출이 결정을 닫으면 안 된다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b")
    code, _b, _loc = dmod.handle_answer(did, {"text": ["   "]})
    assert code == 400
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_answer_rejects_out_of_range_option(conn):
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    code, _b, _loc = dmod.handle_answer(did, {"opt": ["5"]})
    assert code == 400
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_answer_rejects_non_numeric_option(conn):
    """리뷰 라운드 1 Minor — `isdigit()` 이던 시절엔 `'①'`·`'²'` 같은
    유사숫자가 이 문턱을 통과해 `int()` 에서 처리 안 된 `ValueError` 로
    500 이 났다. 평범한 비숫자 문자열도 같은 400 문턱에서 막히는지 잰다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    code, _b, _loc = dmod.handle_answer(did, {"opt": ["abc"]})
    assert code == 400
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_answer_rejects_zero_option(conn):
    """0 은 `isdecimal()` 을 통과하지만 어떤 선택지도 가리키지 않는다 —
    범위 밖 400 이 위쪽 경계(`test_answer_rejects_out_of_range_option`)뿐
    아니라 아래쪽 경계도 잡는지 확인한다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    code, _b, _loc = dmod.handle_answer(did, {"opt": ["0"]})
    assert code == 400
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_answer_rejects_overlong_option_number(conn):
    """리뷰 라운드 2 Important — `isdecimal()` 은 길이를 안 본다. 4300자리를
    넘기면 `int()` 가 거절한다(파이썬 3.11+). 안 접으면 400 이어야 할
    자리가 500 으로 샌다(콘솔 공용 핸들러는 traceback 조차 안 남긴다)."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    code, _b, _loc = dmod.handle_answer(did, {"opt": ["9" * 4301]})
    assert code == 400
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_answer_rejects_homoglyph_digit_option(conn):
    """`'①'.isdigit()` 은 True 지만 int() 가 거절한다 — isdecimal() 로 막는
    자리다.

    **`code == 400` 만 재면 이 그물은 안 문다**: 라운드 2 의 overlong
    try/except 가 생긴 뒤로는 `isdigit()` 로 되돌려도 `int('①')` 가 던진
    ValueError 를 그 try/except 가 받아 여전히 400(다만 "너무 길다"라는
    엉뚱한 메시지)을 낸다 — 실측(아래 라운드 2 리포트)으로 확인했다.
    그래서 메시지까지 못박아 isdecimal() 문턱 자체가 실제로 걸렸는지를
    가른다 — try/except 가 낸 400 과는 문구가 다르다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    code, body, _loc = dmod.handle_answer(did, {"opt": ["①"]})
    assert (code, body) == (400, "선택지 번호가 숫자가 아니다")
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_answer_via_session_marks_source(conn):
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    dmod.handle_answer(did, {"opt": ["1"], "via": ["session"],
                             "text": ["권장대로"]})
    row = tracker.get_decision(conn, did)
    assert row["answered_by"] == "user-via-session"
    assert row["answer"] == "권장대로"


def test_answer_via_session_default_marks_source_and_log_tag(conn):
    """세 번째 출처 — 세션이 사람 답 없이 기본값으로 진행했을 때다. 브리프의
    6종은 `user`·`user-via-session` 만 재고 이 갈래는 안 지난다: `tag =
    "[기본값 적용]" if by == "session-default" else "[결정]"` 분기와
    ANSWER_SOURCES 세 값 전부가 실제로 구분되는지는 이 테스트가 잰다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="배포 승인", body="b",
                               options=["진행", "보류"], default_opt=1)
    dmod.handle_answer(did, {"opt": ["1"], "via": ["session-default"]})
    row = tracker.get_decision(conn, did)
    assert row["answered_by"] == "session-default"
    texts = [r["text"] for r in tracker.logs(conn, iid)]
    assert any(t.startswith("[기본값 적용]") for t in texts)


def test_reopen_restores_open(conn):
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"], default_opt=1)
    tracker.answer_decision(conn, did, answer="1", answer_opt=1,
                            by="default-auto")
    code, _b, _loc = dmod.handle_reopen(did, {})
    assert code in (200, 302)
    assert tracker.get_decision(conn, did)["state"] == "open"


# --- 최종 리뷰 finding 2 — 상태를 안 가리는 답/되살림, 종결 행에도 폼을
# 그리는 all·expired 보기.

def test_answer_rejects_carried_row(conn):
    """이월된 부모 행에 답하면 부모는 답이 찍히는데 자식의 사본은 여전히
    open 이라 같은 질문이 두 상태로 산다 — 409 로 막고 이월처를 가리킨다."""
    import decisions as dmod
    import issues
    parent = _issue(conn)
    child = _issue(conn)
    did = tracker.add_decision(conn, parent, title="넘어갈 질문", body="b",
                               options=["가", "나"])
    pending = tracker.unanswered_decisions(conn, parent)
    issues._carry_decisions(conn, parent, child, pending)
    code, body, _loc = dmod.handle_answer(did, {"opt": ["1"]})
    assert code == 409
    moved = tracker.get_decision(conn, did)["carried_to"]
    ref = tracker.get_decision(conn, moved)
    assert f'{ref["issue_id"]}.{ref["seq"]}' in body
    assert tracker.get_decision(conn, did)["state"] == "carried"


def test_reopen_rejects_carried_row(conn):
    """되돌림도 같은 이유로 막는다 — carried 는 이월된 자리에서 되돌려야
    한다."""
    import decisions as dmod
    import issues
    parent = _issue(conn)
    child = _issue(conn)
    did = tracker.add_decision(conn, parent, title="t", body="b")
    pending = tracker.unanswered_decisions(conn, parent)
    issues._carry_decisions(conn, parent, child, pending)
    code, _body, _loc = dmod.handle_reopen(did, {})
    assert code == 409
    assert tracker.get_decision(conn, did)["state"] == "carried"


def test_reopen_rejects_expired_on_done_issue(conn):
    """만료된 결정을 되돌려도 이슈가 이미 닫혀 있으면 답할 자리가 없다 —
    열린 결정이 닫힌 이슈에 붙는 사고를 막는다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b")
    tracker.set_decision_state(conn, did, "expired")
    tracker.update(conn, iid, state="done")
    code, _body, _loc = dmod.handle_reopen(did, {})
    assert code == 409
    assert tracker.get_decision(conn, did)["state"] == "expired"


def test_reopen_allows_expired_on_open_issue(conn):
    """이슈가 아직 열려 있으면 만료된 결정도 정상적으로 되돌아간다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b")
    tracker.set_decision_state(conn, did, "expired")
    code, _body, _loc = dmod.handle_reopen(did, {})
    assert code in (200, 302)
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_reopen_rejects_dropped_on_done_issue(conn):
    """폐기된 결정도 만료와 같은 잣대 — 이슈가 닫혀 있으면 되돌리지 않는다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b")
    tracker.set_decision_state(conn, did, "dropped")
    tracker.update(conn, iid, state="done")
    code, _body, _loc = dmod.handle_reopen(did, {})
    assert code == 409
    assert tracker.get_decision(conn, did)["state"] == "dropped"


def test_all_view_hides_answer_form_but_shows_the_answer(conn):
    """`all` 보기의 답변된 행은 버튼이 없다(다시 못 누른다) — 그래도 답은
    그대로 보인다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
    html = dmod.render_page("tok", {"f": ["all"]})
    assert f'name="opt"' not in html.split(f'id="d{did}"')[1].split(
        "</div></div>")[0]
    assert "1) 가" in html


def test_open_view_is_a_list_and_all_view_keeps_open_forms(conn):
    """`f=""`(열림) 보기는 목록만이다(이슈 #2403 판단 1) — 답 폼이 없다. 「전체」 보기의 열린 행은 readonly 가 아니라 답 폼
    그대로다(판단 6 — 그 보기는 바꾸지 않는다)."""
    import decisions as dmod
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"])
    html = dmod.render_page("tok", {})
    assert 'name="opt"' not in html and 'class="dfree"' not in html
    html = dmod.render_page("tok", {"f": ["all"]})
    assert 'name="opt"' in html
    assert 'class="dfree"' in html


def test_answer_writes_log_line(conn):
    """사람이 로그만 훑어도 무슨 일이 있었는지 읽혀야 한다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="메일 발송", body="b",
                               options=["보낸다", "안 보낸다"])
    dmod.handle_answer(did, {"opt": ["1"]})
    texts = [r["text"] for r in tracker.logs(conn, iid)]
    assert any("[결정]" in t and "보낸다" in t for t in texts)


def test_via_session_log_keeps_the_users_words(conn):
    """리뷰 라운드 1 Important — 대화 답을 세션이 옮겨 적으면 **그 말**이
    로그에 남아야 한다. `opt`+`text` 가 함께 오면(`user-via-session` 의
    정본 모양) `_answer_label` 이 opt 를 우선해 선택지 레이블만 냈었다 —
    선택지 레이블만 남으면 로그만 읽는 사람은 무슨 말을 들었는지 모른다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="메일 발송", body="b",
                               options=["보낸다", "안 보낸다"])
    dmod.handle_answer(did, {"opt": ["1"], "via": ["session"],
                             "text": ["권장대로"]})
    texts = [r["text"] for r in tracker.logs(conn, iid)]
    assert any("권장대로" in t and "보낸다" in t for t in texts)


# --- Task 5 자체 검증: 브리프의 6종 밖에서 컨트롤러가 명시 요구한 세 가지
# (라우트가 실제로 핸들러에 닿는가 · 답이 유령 결정 행을 만드는가 · URL 의
# 비십진/거대 id 가 500 이 아니라 404 인가)를 가정하지 않고 잰다.

def test_answer_and_reopen_routes_reach_handlers_through_http(monkeypatch):
    """`decisions.handle_answer` 를 직접 부르면 console.py 디스패치를 안
    지난다 — 라우팅 등록을 깜빡 빠뜨려도 그 그물은 초록이다. `LiveConsole`
    (tests/helpers.py)로 실 소켓을 태워야 등록 여부를 잰다."""
    import console
    from helpers import LiveConsole
    conn = tracker.connect()
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    conn.close()
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, loc, _ = c.post(f"/decisions/{did}/answer", {"opt": ["1"]},
                              token="tok")
        assert (code, loc) == (302, f"/decisions?d={did}")
        conn = tracker.connect()
        assert tracker.get_decision(conn, did)["state"] == "answered"
        conn.close()
        code2, loc2, _ = c.post(f"/decisions/{did}/reopen", {}, token="tok")
        assert (code2, loc2) == (302, f"/decisions?d={did}")
    conn = tracker.connect()
    assert tracker.get_decision(conn, did)["state"] == "open"
    conn.close()


def test_answer_route_rejects_without_token(monkeypatch):
    """토큰 게이트는 파서·핸들러보다 먼저 갈린다(batch 의 같은 그물과 같은
    이유) — 없으면 답이 새지 않는다는 걸 실 소켓으로 잰다."""
    import console
    from helpers import LiveConsole
    conn = tracker.connect()
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b")
    conn.close()
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, _loc, _ = c.post(f"/decisions/{did}/answer", {"text": ["답"]})
    assert code == 403
    conn = tracker.connect()
    assert tracker.get_decision(conn, did)["state"] == "open"
    conn.close()


def test_answer_does_not_create_new_decision_row(conn):
    """`handle_answer` 가 남기는 `[결정]` 로그는 `[결정 필요]` 접두가 아니라
    `issues.decision_from_log` 의 문턱을 안 넘는다 — 답하는 행위 자체가 새
    결정 행을 낳으면 대기함이 무한 증식한다. 가정하지 않고 행 수로 잰다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    before = len(tracker.decisions(conn, iid))
    dmod.handle_answer(did, {"opt": ["1"]})
    after = len(tracker.decisions(conn, iid))
    assert before == after == 1


def test_absurd_decision_id_is_404_not_500():
    """`batch.parse_batch_path` 가 남긴 것과 같은 교훈 — `isdecimal()` 은
    앞단 거름망일 뿐이고 5000 자리 숫자는 `int()` 에서 ValueError 다."""
    import decisions as dmod
    assert dmod.parse_decision_path(
        "/decisions/" + "9" * 5000 + "/answer") == (None, "")


def test_huge_decision_id_in_url_is_404_through_http(monkeypatch):
    """단위 테스트(위)뿐 아니라 실 라우트로도 확인한다 — `int(u.path.split
    ("/")[2])` 를 안 감쌌으면 여긴 500 이었을 자리다."""
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, _loc, _ = c.post("/decisions/" + "9" * 5000 + "/answer",
                               {"opt": ["1"]}, token="tok")
    assert code == 404


# --- Task 6: CLI 주소 해석 · 일괄 기본값 · 읽기 API (이슈 #404) -------------

def test_addr_parse():
    import decisions as dmod
    assert dmod.parse_addr("404.2") == (404, 2)
    assert dmod.parse_addr("#404.2") == (404, 2)
    assert dmod.parse_addr("404") == (404, None)
    with pytest.raises(ValueError):
        dmod.parse_addr("사백사")


def test_confirm_default_answers_only_numeric_defaults(conn):
    """서술형 기본값('없음(…)')은 자동 확정 대상이 아니다 — `confirm_default`
    단위에서도 빠진다(이슈 #404 Ruling R20 — `apply_all_defaults` 는 실제로
    안 도는 죽은 코드라 폐기, 이 가드를 실제로 도는 코드 위로 옮겨 고정)."""
    import decisions as dmod
    iid = _issue(conn)
    a = tracker.add_decision(conn, iid, title="숫자 기본값", body="b",
                             options=["가", "나"], default_opt=2)
    b = tracker.add_decision(conn, iid, title="서술 기본값", body="b",
                             options=["가", "나"], default_note="없음(위험)")
    assert dmod.confirm_default(conn, tracker.get_decision(conn, a),
                                by="user") is True
    assert dmod.confirm_default(conn, tracker.get_decision(conn, b),
                                by="user") is False
    assert tracker.get_decision(conn, a)["state"] == "answered"
    assert tracker.get_decision(conn, b)["state"] == "open"


def test_decisions_api_lists_pending(conn):
    import issues
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="열린 것", body="b",
                               options=["가", "나"])
    other = tracker.add_decision(conn, iid, title="닫힌 것", body="b")
    tracker.answer_decision(conn, other, answer="x", by="user")
    code, payload = issues.handle_decisions_api({"pending": ["1"]})
    assert code == 200
    rows = json.loads(payload)
    assert [r["id"] for r in rows] == [did]
    assert rows[0]["addr"] == f"{iid}.1"


def test_decisions_api_gives_picked_option_with_note(conn):
    """보기를 고르고 글을 붙인 답은 `answer` 가 글뿐이다 — 고른 번호(`answer_opt`)가 없으면 세션이 자유 글로 읽는다(#20110)."""
    import issues
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="승인", body="b", options=["이대로", "고친다"])
    tracker.answer_decision(conn, did, answer="단추는 하나로", answer_opt=1, by="user")
    free = tracker.add_decision(conn, iid, title="자유", body="b", options=["가", "나"])
    tracker.answer_decision(conn, free, answer="글만", by="user")
    rows = json.loads(issues.handle_decisions_api({"issue": [str(iid)]})[1])
    got = {r["id"]: (r["answer"], r["answer_opt"]) for r in rows}
    assert got == {did: ("단추는 하나로", 1), free: ("글만", None)}


# --- Task 6 자체 검증: 브리프의 3종 밖에서 컨트롤러가 명시 요구한 것 —
# `issues.handle_decisions_api` 를 직접 부르는 위 테스트는 console.py 의
# 라우팅 등록을 한 줄도 안 지난다(`tests/helpers.py` LiveConsole 머리말과
# 같은 교훈 — Task 5 가 같은 사각을 `/decisions/<did>/answer` 에서 잡았다).
# 등록을 빠뜨려도 위 테스트는 초록이었을 자리라, 실 소켓으로 따로 잰다.

def test_decisions_api_route_reaches_handler_through_http(monkeypatch):
    """실 소켓으로 `/api/decisions?pending=1` 을 GET 해 라우팅 등록과 헤더
    토큰 계약을 함께 잰다 — 200 하나만 보면 빈 배열도 200 이라 속는다."""
    import console
    from helpers import LiveConsole
    conn = tracker.connect()
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="열린 것", body="b",
                               options=["가", "나"])
    other = tracker.add_decision(conn, iid, title="닫힌 것", body="b")
    tracker.answer_decision(conn, other, answer="x", by="user")
    conn.close()
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        import urllib.request
        req = urllib.request.Request(
            c.base + "/api/decisions?pending=1",
            headers={"X-Watchdog-Token": "tok"})
        with urllib.request.urlopen(req, timeout=10) as r:
            status, body = r.status, r.read().decode("utf-8")
    assert status == 200
    rows = json.loads(body)
    assert [r["id"] for r in rows] == [did]
    assert rows[0]["addr"] == f"{iid}.1"


def test_decisions_api_route_rejects_without_token(monkeypatch):
    """`/api/issues` 이웃과 같은 게이트 — 토큰 없이는 목록이 새지 않는다."""
    import urllib.error
    import urllib.request

    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        req = urllib.request.Request(c.base + "/api/decisions")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                status = r.status
        except urllib.error.HTTPError as e:
            status = e.code
    assert status == 403


# --- Task 6 리뷰 라운드 1 수리(2026-09-08) — 두 "일괄 기본값" 구현이 갈리던
# 자리(파인딩 1)와, `bin/issue-answer --all-default` 가 부분 실패에도 종료
# 코드 0 을 내던 자리(파인딩 2). 실제로 배송되는 `_run_all_default`(HTTP 루프)
# 는 이 라운드 전까지 그물이 하나도 없었다. 아래는 그 실물을 라이브 콘솔에
# 태워 잰다. (Task 10 — `apply_all_defaults` 자체는 죽은 코드라 폐기됐고
# 파인딩 1 의 가드는 `decisions.confirm_default` 로 옮겨 아래에서 잰다.)

def test_confirm_default_skips_out_of_range_default(conn):
    """범위 밖 기본값을 확정하면 답이 빈 결정이 남는다. HTTP 경로
    (`decisions.handle_answer`)는 같은 입력을 400 으로 거절한다 — 두 경로가
    갈리면 어느 문으로 들어왔느냐가 결과를 바꾸게 된다."""
    import decisions as dmod
    iid = _issue(conn)
    bad = tracker.add_decision(conn, iid, title="범위 밖", body="b",
                               options=["가", "나"])
    conn.execute("UPDATE issue_decision SET default_opt=5 WHERE id=?", (bad,))
    conn.commit()
    assert dmod.confirm_default(conn, tracker.get_decision(conn, bad),
                                by="user") is False
    assert tracker.get_decision(conn, bad)["state"] == "open"


def _load_issue_answer_cli():
    """`bin/issue-answer` 를 모듈로 읽어 온다 — `test_issue_new_cli.py` 의
    `_load()` 와 같은 이유(하이픈 파일명은 평범한 import 가 안 되고, 실제로
    배송되는 스크립트 그 자체를 재야 회귀를 잡는다)."""
    import importlib.machinery
    import importlib.util
    import os
    import sys as _sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "bin", "issue-answer")
    spec = importlib.util.spec_from_loader(
        "issue_answer_cli", importlib.machinery.SourceFileLoader(
            "issue_answer_cli", path))
    mod = importlib.util.module_from_spec(spec)
    _sys.modules["issue_answer_cli"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_all_default_cli_answers_only_the_numeric_default_row(monkeypatch):
    """실제로 배송되는 `_run_all_default`(`bin/issue-answer --all-default`)를
    라이브 콘솔에 대고 돌린다 — 숫자 기본값 1건·서술 기본값 1건·기본값 없는
    열린 결정 1건을 섞어, 정확히 그 숫자 기본값 건만 확정되는지 확인한다.
    (리뷰 파인딩 1의 두 번째 절반: 이 실물 경로엔 여태 그물이 없었다.)"""
    import console
    from helpers import LiveConsole
    conn = tracker.connect()
    iid = _issue(conn)
    numeric = tracker.add_decision(conn, iid, title="숫자 기본값", body="b",
                                   options=["가", "나"], default_opt=2)
    narrative = tracker.add_decision(conn, iid, title="서술 기본값", body="b",
                                     options=["가", "나"],
                                     default_note="없음(위험)")
    plain = tracker.add_decision(conn, iid, title="기본값 없음", body="b",
                                 options=["가", "나"])
    conn.close()
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        cli = _load_issue_answer_cli()
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        monkeypatch.setenv("WATCHDOG_TOKEN", "tok")     # 조회(GET)는 도우미가 토큰을 찾는다
        failed = cli._run_all_default(iid, ("tok", c.base))
    assert failed == 0
    conn = tracker.connect()
    assert tracker.get_decision(conn, numeric)["state"] == "answered"
    assert tracker.get_decision(conn, narrative)["state"] == "open"
    assert tracker.get_decision(conn, plain)["state"] == "open"
    conn.close()


def test_all_default_cli_exits_nonzero_on_partial_failure(monkeypatch):
    """서버가 거절하는 행(범위 밖 기본값)이 섞이면 나머지가 적용돼도 종료
    코드는 0 이면 안 된다 — 종료코드만 보는 호출자가 "적용됐다"로 읽는다
    (리뷰 파인딩 2). `main()` 을 실 argv 로 태워 `sys.exit` 까지 확인한다."""
    import console
    from helpers import LiveConsole
    conn = tracker.connect()
    iid = _issue(conn)
    ok_row = tracker.add_decision(conn, iid, title="정상", body="b",
                                  options=["가", "나"], default_opt=1)
    bad_row = tracker.add_decision(conn, iid, title="범위 밖", body="b",
                                   options=["가", "나"])
    conn.execute("UPDATE issue_decision SET default_opt=5 WHERE id=?",
                (bad_row,))
    conn.commit()
    conn.close()
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        cli = _load_issue_answer_cli()
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
        with pytest.raises(SystemExit) as exc:
            cli.main(["issue-answer", str(iid), "--all-default"])
    assert exc.value.code and "실패" in str(exc.value.code)
    conn = tracker.connect()
    assert tracker.get_decision(conn, ok_row)["state"] == "answered"
    assert tracker.get_decision(conn, bad_row)["state"] == "open"
    conn.close()


def test_post_form_treats_plaintext_308_as_failure_not_success(monkeypatch):
    """평문 포트의 308 은 성공이 아니다(이슈 #732 A1) — 콘솔 핸들러는 302 만
    내므로(`_post_form` docstring), 308 은 https 콘솔이 평문 포트로 잘못
    갔다는 신호다. 301·302·303 은 그대로 성공이다."""
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(308)
            self.send_header(
                "Location", "https://192.0.2.8:8097/decisions/1/answer")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv(
            "WATCHDOG_OPS", f"http://127.0.0.1:{srv.server_address[1]}")
        cli = _load_issue_answer_cli()
        ok, err = cli._post_form("/decisions/1/answer", ("tok", os.environ["WATCHDOG_OPS"]), {"opt": "1"})
    finally:
        srv.shutdown()
        srv.server_close()
    assert ok is False
    assert "308" in err


# --- Task 7: `/decisions` 대기함 화면(브리프 Step 1) — LiveConsole 을 쓰는
# 이유는 렌더 함수를 직접 부르면 do_GET 의 라우팅 분기를 한 줄도 안 지나서,
# 경로를 안 이어도 초록이 나기 때문이다.

def test_decisions_page_serves_200():
    from helpers import LiveConsole
    with LiveConsole() as c:
        code, body = c.get("/decisions")
    assert code == 200
    assert "결정" in body


def test_decisions_page_groups_by_issue(conn):
    import decisions as dmod
    iid = _issue(conn, "그룹 대상 이슈")
    tracker.add_decision(conn, iid, title="첫 질문", body="b",
                         options=["가", "나"], default_opt=1)
    tracker.add_decision(conn, iid, title="둘째 질문", body="b",
                         options=["다", "라"])
    html = dmod.render_page("tok", {})
    # 이슈마다 한 줄 — 첫 줄은 물은 차례 첫 결정 제목과 「외 n건」, 이슈 제목은 줄 툴팁(이슈 #2403 판단 2)
    assert html.count('class="row dl-row"') == 1
    assert f'title="#{iid} 그룹 대상 이슈"' in html
    assert '<span class="dl-tt">첫 질문</span><span class="dl-more">외 1건</span>' in html and "둘째 질문" not in html
    html = dmod.render_page("tok", {"f": ["all"]})
    assert "그룹 대상 이슈" in html
    assert "첫 질문" in html and "둘째 질문" in html


def test_decisions_page_renders_option_buttons(conn):
    import decisions as dmod
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="t", body="b",
                         options=["보낸다", "안 보낸다"])
    html = dmod.render_page("tok", {"f": ["all"]})       # 열림 보기는 목록만(이슈 #2403) — 답 폼은 「전체」 보기
    assert 'name="opt" value="1"' in html
    assert "보낸다" in html and "안 보낸다" in html


def test_decisions_page_shows_revert_zone(conn):
    """자동 확정분은 7일간 되돌릴 수 있어야 한다 — 짧은 기한의 안전판.

    기본(열림) 보기에서는 한 줄 링크로 접는다(이슈 #570). 처리가 끝난 결정이
    열린 결정 아래에 카드로 서면 아직 답할 것처럼 읽힌다 — 되돌림 폼은
    「세션이 정한 것」 칩 보기에만 둔다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="자동 확정된 것", body="b",
                               options=["가", "나"], default_opt=1)
    # 되돌릴 것이 없으면 줄 자체를 안 낸다
    assert '?f=revert">세션이 정한 것 ' not in dmod.render_page("tok", {})
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1,
                            by="default-auto")
    html = dmod.render_page("tok", {})
    assert f"/decisions/{did}/reopen" not in html
    assert "자동 확정된 것" not in html
    # 칩도 같은 href 를 달고 있어 href 만 재면 줄이 없어도 초록이다 — 문구째 잰다
    line = f'<a href="/decisions?f=revert">세션이 정한 것 1건</a>(최근 {dmod.REVERT_DAYS}일)'
    assert line in html
    # 열린 결정이 하나도 없으면 빈 상태 문구 뒤에 선다
    assert html.index("대기 중인 결정 없음") < html.index(line)
    revert_html = dmod.render_page("tok", {"f": ["revert"]})
    assert f"/decisions/{did}/reopen" in revert_html
    assert line not in revert_html


def test_세션이_정한_갈림길도_되돌림_구역에_선다(conn):
    """`session-decided`(이슈 #457)는 귀결 다섯 중 **유일하게** 화면에서
    되돌릴 길이 없었다.

    이 구역의 자격은 "사람이 그 자리에서 안 골랐다" 하나다 — `default-auto`
    가 여기 있는 이유가 그것이고, 세션 판단은 정확히 같은 성질이다.
    `handle_reopen` 은 `answered → open` 을 이미 허락하므로 없던 건 능력이
    아니라 이 목록이었다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="스스로 정한 길", body="b",
                               options=["이 길", "저 길"])
    tracker.answer_decision(conn, did, answer="이 길", answer_opt=1,
                            by="session-decided")
    # 되돌림 폼은 칩 보기에 선다 — 기본 보기는 한 줄 링크로 접는다(이슈 #570)
    html = dmod.render_page("tok", {"f": ["revert"]})
    assert f"/decisions/{did}/reopen" in html, "되돌림 버튼이 없다"
    assert "스스로 정한 길" in html
    # 기본 보기의 줄도 이 결정을 센다 — 자격이 두 보기에서 갈리면 안 된다
    assert "세션이 정한 것 1건" in dmod.render_page("tok", {})
    # 세션이 정한 것을 답이 없어 된 것으로 세우면 기록이 거짓말한다
    assert 'data-group="small"' in html and 'data-group="auto"' not in html


def test_decisions_page_link_line_sits_under_the_open_cards(conn):
    """열린 결정이 있어도 줄은 선다(리뷰 I2 M14) — pytest 가 열린 결정 0건 화면만
    재던 탓에 「열린 결정이 없을 때만 낸다」로 좁히는 변이가 살아남았다. 라이브
    모양은 열린 14 + 되돌림 24 라 그쪽이 오히려 기본이다."""
    import decisions as dmod
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="아직 답할 결정", body="b",
                         options=["가", "나"])
    for i in range(2):
        did = tracker.add_decision(conn, iid, title=f"자동 확정 {i}", body="b",
                                   options=["가", "나"], default_opt=1)
        tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1,
                                by="default-auto")
    html = dmod.render_page("tok", {})
    line = f'<a href="/decisions?f=revert">세션이 정한 것 2건</a>(최근 {dmod.REVERT_DAYS}일)'
    assert line in html
    assert html.index("아직 답할 결정") < html.index(line)
    assert 'class="ev-row' not in html


def test_decisions_page_hides_expired_by_default(conn):
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="만료된 것", body="b")
    tracker.set_decision_state(conn, did, "expired")
    assert "만료된 것" not in dmod.render_page("tok", {})
    assert "만료된 것" in dmod.render_page("tok", {"f": ["expired"]})


def test_decisions_page_has_fresh_root(conn):
    """칩 줄과 목록은 뿌리 `<div data-fresh-root>` 하나에 들고 스크립트는 그 밖에 선다 — 뒤로 되살아난 뒤 셸 신선도가
    뿌리만 갈아 끼운다(이슈 #20200 판 1). 갈아 끼운 뿌리 안의 스크립트는 돌지 않으니 밖에 둬야 한다."""
    import html.parser
    import decisions as dmod
    import ui

    class Root(html.parser.HTMLParser):
        def __init__(self):
            super().__init__()
            self.depth, self.roots, self.inside, self.scripts_out = 0, 0, [], 0

        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            if self.depth:
                if tag == "div":
                    self.depth += 1
                self.inside.append((tag, a.get("class") or ""))
            elif tag == "div" and "data-fresh-root" in a:
                self.roots += 1
                self.depth = 1
            elif tag == "script":
                self.scripts_out += 1

        def handle_endtag(self, tag):
            if self.depth and tag == "div":
                self.depth -= 1

    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="뿌리 질문", body="b", options=["가", "나"])
    for q in ({}, {"f": ["all"]}):
        page = dmod.render_page("tok", q)
        p = Root()
        p.feed(page)
        assert p.roots == 1, q
        assert ("div", "chips") in p.inside, q                     # 거르기 칩 줄이 뿌리 안
        assert not any(t == "script" for t, _ in p.inside), q       # 스크립트는 뿌리 밖
        assert "뿌리 질문" in page
    assert p.scripts_out >= 1 and str(ui.DECIDE_JS) in page         # 「전체」 보기는 답 폼 스크립트를 싣는다


def test_decisions_registered_in_four_places():
    """등재 4곳 중 하나만 빠져도 화면이 조용히 안 보인다.

    SUBNAV 위치는 `any(...)` 로만 잰다(정확한 자리는 안 잰다) — Ruling
    R13 이 스펙의 "/verdict 바로 뒤" 를 "/plan 과 /merge 사이" 로 옮겼다
    (그때는 인접 계약 셋이 그 자리를 막아서였다. 그 뒤 판정이 이슈 #442 로
    접히며 계약은 둘로 줄었지만 이 화면 자리는 그대로 둔다 — 옮길 이유가
    사라졌다고 옮기면 손가락 기억만 흔든다). 위치가 아니라 **등재 여부**가
    이 테스트의 몫이다."""
    import issues
    import ui
    assert any(p == "/decisions" for p, _l, _ic in ui.SUBNAV["/issues"])
    assert ui.HOTKEY_DEFAULTS["/decisions"] == "u"
    assert "/decisions" in issues.BACKS
    import decisions as dmod
    assert 'active="/decisions"' in open(dmod.__file__, encoding="utf-8").read() \
        or '"/decisions"' in open(dmod.__file__, encoding="utf-8").read()


# --- Task 8: 이슈 상세 결정 카드 + 목록·홈 배지(브리프 Step 1) ---------------
# 목록 렌더는 행마다 쿼리하지 않도록
# tracker.open_decision_counts 한 번으로 이슈 id → 열린 결정 수를 받는다.

def test_issue_detail_shows_decision_card(conn):
    import issues
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="상세에 뜰 질문", body="b",
                         options=["가", "나"])
    html = issues.decision_card("tok", iid, "/issues")
    assert "상세에 뜰 질문" in html
    assert 'name="opt" value="1"' in html


def test_decision_card_empty_when_none(conn):
    import issues
    assert issues.decision_card("tok", _issue(conn), "/issues") == ""


def test_issue_list_row_shows_decision_badge(conn):
    """79개 이슈에 116건이 열려 있는데 목록에 표시가 없었다."""
    import re
    import flow_view
    iid = _issue(conn, "배지 대상")
    tracker.add_decision(conn, iid, title="t", body="b")
    tracker.add_decision(conn, iid, title="t2", body="b")
    html = flow_view.render_page("tok")
    assert "결정 2건 답 기다림" in re.sub(r"(?s)<(script|style)\b.*?</\1>", "", html)


def test_issue_list_row_shows_no_badge_when_no_open_decisions(conn):
    """빈 것은 부재이지 0이 아니다 — 결정 없는 이슈는 배지 자체가 없어야
    한다(브리프 밖 컨텍스트 4항). SUBNAV 의 `/decisions` 탭 라벨도 글자
    그대로 "결정"이라, 숫자가 붙은 모양(`결정 <n>`)으로만 배지를 잰다."""
    import re
    import flow_view
    _issue(conn, "결정 없는 이슈")
    html = re.sub(r"(?s)<(script|style)\b.*?</\1>", "", flow_view.render_page("tok"))   # 실린 스크립트 주석의 「결정 27」은 뺀다
    assert "결정 없는 이슈" in html and not re.search(r"결정 \d", html)


def test_open_decision_counts_only_counts_open_state(conn):
    """answered·expired·dropped·carried 는 세지 않는다(브리프 밖 컨텍스트
    3항) — 세면 배지가 사람을 답할 것 없는 화면으로 보낸다."""
    iid = _issue(conn)
    open_did = tracker.add_decision(conn, iid, title="열림", body="b")
    for state, title in (("answered", "답변됨"), ("expired", "만료"),
                         ("dropped", "폐기"), ("carried", "이월")):
        did = tracker.add_decision(conn, iid, title=title, body="b")
        if state == "answered":
            tracker.answer_decision(conn, did, answer="a", by="user")
        else:
            tracker.set_decision_state(conn, did, state)
    assert tracker.open_decision_counts(conn) == {iid: 1}
    assert tracker.get_decision(conn, open_did)["state"] == "open"


def test_decision_card_and_head_pill_exclude_answered(conn):
    """머리 알약·카드 둘 다 open_decisions(= state='open' 조회)에서 나온다
    — 답이 난 결정으로 부풀면 안 된다."""
    import issues
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="답변됨", body="b")
    tracker.answer_decision(conn, did, answer="a", by="user")
    assert issues.decision_card("tok", iid, "/issues") == ""
    code, html = issues.render_issue_detail("tok", iid)
    assert code == 200
    # 머리 알약만 잰다 — 타임라인의 답 줄(「결정 1건 답함」, 이슈 #1081)은 답이 난 기록이라 선다.
    assert '<span class="pill warn">결정 1</span>' not in html
    assert "결정 1건 답함" in html


def test_decision_card_sits_above_log_card(conn):
    """결정은 답을 기다리는 것이고 로그는 읽는 것이라, 답할 것이 먼저
    보여야 한다(issues.decision_card 의 docstring 그대로)."""
    import issues
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="순서 확인용 결정", body="b")
    code, html = issues.render_issue_detail("tok", iid)
    assert code == 200
    # 기록은 시간순 타임라인이다(이슈 #1081) — 결정 대기 카드는 그 위에 카드로 남는다.
    assert "결정 대기" in html and '<div class="tl"' in html
    assert html.index("결정 대기") < html.index('<div class="tl"')


def test_issue_detail_route_serves_decision_card_through_http():
    """렌더 함수를 직접 부르면 do_GET 의 라우팅 분기를 안 지난다 — 위
    test_decisions_page_serves_200 과 같은 논거로 실제 소켓을 지나간다."""
    from helpers import LiveConsole
    conn = tracker.connect()
    try:
        iid = _issue(conn, "HTTP 경유 확인")
        tracker.add_decision(conn, iid, title="http 로 보이는 질문", body="b")
    finally:
        conn.close()
    with LiveConsole() as c:
        code, body = c.get(f"/issues/{iid}")
    assert code == 200
    assert "결정 대기" in body and "http 로 보이는 질문" in body


def test_work_tab_decision_count_calls_do_not_grow_with_issues(conn, monkeypatch):
    """행마다 tracker.decisions 를 부르면 이슈 수만큼 쿼리가 는다(N+1) —
    open_decision_counts 부름 수는 이슈가 1건이든 6건이든 같아야 한다."""
    import flow_view
    calls = []
    real = tracker.open_decision_counts

    def _counting(c, *, pending_only=False):
        calls.append(pending_only)
        return real(c, pending_only=pending_only)

    monkeypatch.setattr(tracker, "open_decision_counts", _counting)
    seen = []
    for n in (1, 5):
        for i in range(n):
            iid = _issue(conn, f"이슈 {n}-{i}")
            tracker.add_decision(conn, iid, title=f"물음 {i}", body="b")
        calls.clear()
        html = flow_view.render_page("tok")
        seen.append(sorted(calls))
    assert seen[0] == seen[1] and len(seen[0]) <= 4, seen          # 넷째는 「끝남」 묶음(`flow.closed_ids` — 결정이 남은 이슈를 뺀다)
    assert "결정 0건" not in html   # 이슈당 결정 1건 — "0" 이 찍히면 부재 계약 위반


def test_revert_zone_reads_only_recent_unpicked_answers(conn, monkeypatch):
    """되돌림 구역은 답한 결정을 모두 읽어 거르지 않는다(이슈 #20668) — 최근에 사람 없이 확정된 것만 SQL 이 고른다."""
    import decisions as dmod
    iid = _issue(conn)
    dids = {}
    for by in ("user", *tracker.UNPICKED_BY):
        for age in ("new", "old"):
            did = dids[by, age] = tracker.add_decision(conn, iid, log_id=None, title=f"{by} {age}", body="", options=["가", "나"])
            tracker.answer_decision(conn, did, answer="가", answer_opt=1, by=by)
            if age == "old":
                conn.execute("UPDATE issue_decision SET answered_at='2001-01-01 00:00:00' WHERE id=?", (did,))
    conn.commit()
    got = tracker.unpicked_answers(conn, dmod._cutoff_iso(dmod.REVERT_DAYS))
    assert {r["id"] for r in got} == {dids[by, "new"] for by in tracker.UNPICKED_BY}
    real = tracker.decisions
    monkeypatch.setattr(tracker, "decisions", lambda c, i=None, *, state=None: (
        pytest.fail("답한 결정을 모두 읽었다") if i is None and state == "answered" else real(c, i, state=state)))
    html = dmod.render_page("tok", {"f": ["revert"]})
    assert all((f"/decisions/{did}/reopen" in html) == (did in {r["id"] for r in got}) for did in dids.values())


def test_revert_filter_shows_revert_zone_only(conn):
    """「세션이 정한 것」 칩이 열린 결정 카드를 감추고 저녁 한 장만 남겨야
    한다 — 예전엔 rows 가 "열림"과 같아 칩을 눌러도 화면이 그대로였다
    (브리프 밖 컨텍스트 5항, 이슈 #404 Task 7 잔재)."""
    import decisions as dmod
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="열린 결정", body="b",
                         options=["가", "나"])
    did = tracker.add_decision(conn, iid, title="자동 확정된 것", body="b",
                               options=["가", "나"], default_opt=1)
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1,
                            by="default-auto")
    open_html = dmod.render_page("tok", {})
    revert_html = dmod.render_page("tok", {"f": ["revert"]})
    assert open_html != revert_html
    assert "열린 결정" in open_html
    assert "열린 결정" not in revert_html
    assert f"/decisions/{did}/reopen" in revert_html


# 오늘 화면 결정 타일 셋(`test_today_decisions_tile_*`)은 오늘 화면과 함께 걷었다(#2348 판 4).


# --- Task 9: 화면 내 단축키 (이슈 #404, Ruling R14) -------------------------
# 키 처리 자체는 ui.KEYS_JS 가 진다(tests/test_keys.py) — 여기는 그 스크립트가
# 찾는 정적 표식(.drow · tabindex="-1" · form.def · form.rev)이 실제로 실리는지
# 만 잰다. `data-did` 는 쓰지 않는다 — R14 가 대체한 task-9-brief.md 의 옛
# 설계(Step 3)에 있던 이름이고, test_data_hk_is_unique_to_keys_js 가 KEYS_JS
# 밖의 data-hk 도 함께 금지해 두 번째 구현을 못 심게 막는다.

def test_decisions_page_declares_row_hotkey_markup(conn):
    """열린 결정 행 — j/k 가 잡을 `.drow`, 포커스 대상이 되는 tabindex="-1",
    `d` 가 찾는 `form.def`(기본값이 숫자로 있을 때만)."""
    import decisions as dmod
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="t", body="b",
                         options=["가", "나"], default_opt=1)
    # 열림 보기는 목록만(이슈 #2403 판단 40) — 줄은 `a.row` 링크라 j/k 가 걷고 Enter 가 연다. 숫자 키·`d` 가 찾을 폼은 없다
    html = dmod.render_page("tok", {})
    assert f'<a class="row dl-row" href="/issues/{iid}/talk#dec"' in html
    assert '<form class="def"' not in html and 'name="opt"' not in html
    html = dmod.render_page("tok", {"f": ["all"]})
    assert 'class="row drow" id="d' in html
    assert 'tabindex="-1"' in html
    assert '<form class="def"' in html


def test_decisions_page_revert_row_declares_hotkey_markup(conn):
    """저녁 한 장의 판에 되돌림 폼(`form.rev`)이 있다 — 「다시 묻게 하기」."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="자동 확정된 것", body="b",
                               options=["가", "나"], default_opt=1)
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1,
                            by="default-auto")
    html = dmod.render_page("tok", {"f": ["revert"]})
    assert f'<form class="rev" action="/decisions/{did}/reopen"' in html


def test_issue_detail_decision_card_rows_carry_drow(conn):
    """이슈 상세 결정 카드는 `_decision_row` 를 그대로 재사용한다(issues.py
    decision_card) — 화면이 갈려도 같은 표식으로 행을 찾아야 단축키가
    두 표면에서 똑같이 먹는다."""
    import issues
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="상세 결정", body="b",
                         options=["가", "나"])
    html = issues.decision_card("tok", iid, "/issues")
    assert 'class="row drow" id="d' in html
    assert 'tabindex="-1"' in html


# --- 리뷰 라운드 1 수리(2026-09-08) — R15: 알림 딥링크 ?d= 가 그 행에
# autofocus. R16 은 test_keys.py 에서 다룬다(문자열 그물 강화). ------------

def test_decisions_page_autofocuses_the_row_named_by_d(conn):
    """알림 딥링크 `/decisions?d=<id>`(스펙 §8.1, Ruling R15) — 그 행에만
    `autofocus`. 브라우저가 로드 시 그 행으로 스크롤·포커스한다(JS 0줄) —
    `.row:focus-within` 강조 링도, j/k 시작점도 공짜로 따라온다."""
    import decisions as dmod
    iid = _issue(conn)
    a = tracker.add_decision(conn, iid, title="첫째", body="b",
                             options=["가", "나"])
    b = tracker.add_decision(conn, iid, title="둘째", body="b",
                             options=["다", "라"])
    # 열린 결정을 가리키는 열림 보기 `?d=` 는 대화 결정 카드로 넘어간다(이슈 #2403 판단 7) — 행 초점은 「전체」 보기에 남는다
    assert dmod.focus_redirect({"d": [str(b)]}) == f"/issues/{iid}/talk#dec-{b}"
    html = dmod.render_page("tok", {"f": ["all"], "d": [str(b)]})
    assert html.count("autofocus") == 1
    tag_b = html[html.index(f'id="d{b}"'):html.index(f'id="d{b}"') + 200]
    assert "autofocus" in tag_b
    tag_a = html[html.index(f'id="d{a}"'):html.index(f'id="d{a}"') + 200]
    assert "autofocus" not in tag_a


def test_decisions_page_ignores_d_for_a_row_not_rendered(conn):
    """이미 답변됐거나 다른 필터에 있는 결정을 가리키는 옛 알림 링크는
    조용히 무시한다(에러 아님) — 렌더된 행 중엔 없는 id."""
    import decisions as dmod
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="열림", body="b",
                         options=["가", "나"])
    html = dmod.render_page("tok", {"d": ["999999"]})
    assert "autofocus" not in html


def test_decisions_page_ignores_non_numeric_d(conn):
    """`isdecimal()` 거름망 밖(글자·음수·소수) 은 400 이 아니라 그냥
    포커스 없이 렌더 — 이 화면은 GET 전용 조회라 딥링크가 에러 화면을
    낼 이유가 없다."""
    import decisions as dmod
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="열림", body="b",
                         options=["가", "나"])
    html = dmod.render_page("tok", {"d": ["abc"]})
    assert "autofocus" not in html


def test_decisions_page_renders_no_autofocus_without_d(conn):
    import decisions as dmod
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="열림", body="b",
                         options=["가", "나"])
    html = dmod.render_page("tok", {})
    assert "autofocus" not in html


# --- Task 10: 기본값 자동 적용(1h) + 야간 정지(이슈 #404) -------------------
#
# 시각은 전부 주입한다. **절대 날짜를 하드코딩하지 않는다** — 달력이 도달하면
# 게이트가 빨개진다(브리프 지시).

def _ago(minutes):
    return (datetime.datetime.now()
            - datetime.timedelta(minutes=minutes)).isoformat(timespec="seconds")


def _today_at(hhmm):
    """오늘의 그 시각. 조용시간(기본 22:00~07:30) 밖 시각을 주입해, 그물이
    밤에 돌아도 거짓 RED 를 내지 않게 한다."""
    h, m = hhmm.split(":")
    return datetime.datetime.now().replace(
        hour=int(h), minute=int(m), second=0,
        microsecond=0).isoformat(timespec="seconds")


NOON = "12:00"        # 어떤 조용시간 설정에도 안 걸리는 낮 시각


def test_auto_apply_needs_notified_at(conn):
    """조용시간에 막힌 결정은 타이머가 시작조차 안 한다 — 자는 동안
    쌓인 것이 아침에 다 확정돼 있으면 안 된다."""
    import batch
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"], default_opt=1)
    # notified_at 을 박지 않는다(= 알림이 막혔다)
    assert batch.apply_decision_defaults() == 0
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_auto_apply_after_one_hour(conn):
    import batch
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"], default_opt=2)
    tracker.mark_decision_notified(conn, did, at=_ago(61))
    assert batch.apply_decision_defaults() == 1
    row = tracker.get_decision(conn, did)
    assert row["state"] == "answered"
    assert row["answer_opt"] == 2
    assert row["answered_by"] == "default-auto"


def test_auto_apply_waits_until_deadline(conn):
    import batch
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, did, at=_ago(30))
    assert batch.apply_decision_defaults() == 0
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_auto_apply_skips_narrative_default(conn):
    """'없음(자원·위험 커…)' 은 영구 제외 — 되돌리기 어려운 행동이 몰려 있다."""
    import batch
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"],
                               default_note="없음(자원·위험 커 미실행 유지)")
    tracker.mark_decision_notified(conn, did, at=_ago(999))
    assert batch.apply_decision_defaults() == 0
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_auto_apply_writes_log(conn):
    import batch
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="자동 확정될 것", body="b",
                               options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, did, at=_ago(61))
    batch.apply_decision_defaults()
    assert any("[기본값 적용]" in r["text"] for r in tracker.logs(conn, iid))


def test_apply_decision_defaults_preserves_human_answer_on_race(conn, monkeypatch):
    """R19 경합: 타이머의 SELECT 와 UPDATE 사이에 사람이 먼저 답하면 사람
    답이 이긴다. `tracker.decisions` 가 낸 stale 행(state='open' 스냅샷)을
    그대로 확정하면 안 된다 — `expect_state='open'` 조건부 UPDATE 가 막는다."""
    import batch
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="경합", body="b",
                               options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, did, at=_ago(61))
    stale_row = tracker.get_decision(conn, did)   # 타이머의 SELECT 스냅샷
    # 사람이 타이머의 SELECT 뒤, UPDATE 전에 먼저 답한다.
    tracker.answer_decision(conn, did, answer="나) 나", answer_opt=2, by="user")

    orig_decisions = tracker.decisions

    def fake_decisions(c, issue_id=None, *, state=None):
        if state == "open":
            return [stale_row]
        return orig_decisions(c, issue_id, state=state)
    monkeypatch.setattr(tracker, "decisions", fake_decisions)

    assert batch.apply_decision_defaults() == 0
    row = tracker.get_decision(conn, did)
    assert row["answered_by"] == "user" and row["answer_opt"] == 2
    assert not any("[기본값 적용]" in r["text"] for r in tracker.logs(conn, iid))


def test_handle_answer_only_open(conn):
    """`only_open` 은 열려 있을 때만 저장한다(이슈 #20790, 폰 알림에서 누른 답). 기본 호출은 지금처럼 덮는다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"], default_opt=1)
    assert dmod.handle_answer(did, {"opt": ["1"]}, only_open=True)[0] == 200
    n = len(tracker.logs(conn, iid))
    code, msg, loc = dmod.handle_answer(did, {"opt": ["2"]}, only_open=True)
    assert (code, loc) == (409, None) and "이미" in msg
    assert tracker.get_decision(conn, did)["answer_opt"] == 1 and len(tracker.logs(conn, iid)) == n
    assert dmod.handle_answer(did, {"opt": ["2"]})[0] == 200
    assert tracker.get_decision(conn, did)["answer_opt"] == 2


def test_handle_answer_only_open_is_decided_by_the_write(conn, monkeypatch):
    """읽을 때는 열려 있었는데 쓰기 전에 다른 답이 왔다 — 덮지 않고, 로그도 재개도 없다."""
    import batch
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"], default_opt=1)
    real, resumed = dmod._read_answer, []

    def late(*a, **kw):
        tracker.answer_decision(conn, did, answer="먼저 온 답", by="user")
        return real(*a, **kw)
    monkeypatch.setattr(dmod, "_read_answer", late)
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **kw: resumed.append(a))
    n = len(tracker.logs(conn, iid))
    assert dmod.handle_answer(did, {"opt": ["1"]}, only_open=True)[0] == 409
    assert tracker.get_decision(conn, did)["answer"] == "먼저 온 답" and resumed == [] and len(tracker.logs(conn, iid)) == n


def test_answer_decision_expect_state_rejects_stale_write(conn):
    """`answer_decision(..., expect_state="open")` 은 이미 답해진 행에서
    False 를 내고 행을 건드리지 않는다."""
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    tracker.answer_decision(conn, did, answer="사람 답", answer_opt=1, by="user")
    ok = tracker.answer_decision(conn, did, answer="덮어쓰기 시도",
                                 answer_opt=2, by="default-auto",
                                 expect_state="open")
    assert ok is False
    row = tracker.get_decision(conn, did)
    assert row["answer_opt"] == 1 and row["answered_by"] == "user"


def test_wake_quiet_uses_dated_dedup_key(conn):
    """옛 재알림은 quiet 행에 dedup 으로 막혀 영영 안 갔다(독립 리뷰 I1).
    날짜를 키에 넣어 다음 날은 반드시 다시 시도한다."""
    import batch
    keys = []

    def fake_emit(kind, title, **kw):
        keys.append(kw.get("dedup", ""))
        return (True, "")

    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"])
    batch.wake_quiet_decisions(now=_today_at(NOON), emit_fn=fake_emit)
    assert keys and "decision_wake:" in keys[0]
    assert datetime.date.today().isoformat() in keys[0]


def test_wake_marks_notified_only_when_delivered(conn):
    import batch
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b")
    batch.wake_quiet_decisions(now=_today_at(NOON),
                               emit_fn=lambda *a, **k: (False, "quiet"))
    assert tracker.get_decision(conn, did)["notified_at"] in (None, "")
    batch.wake_quiet_decisions(now=_today_at(NOON),
                               emit_fn=lambda *a, **k: (True, ""))
    assert tracker.get_decision(conn, did)["notified_at"]


def test_wake_is_silent_during_quiet_hours(conn):
    """조용시간엔 밀지 않는다. 밀어 봐야 quiet 로 막히고, 그 행이 같은 날짜
    키의 다음 시도를 dedup 으로 막아 영영 안 가게 만든다(독립 리뷰 I1)."""
    import batch
    calls = []
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="t", body="b")
    n = batch.wake_quiet_decisions(
        now=_today_at("23:30"),
        emit_fn=lambda *a, **k: (calls.append(1), (True, ""))[1])
    assert n == 0 and calls == []


def test_warn_fires_once_before_deadline(conn):
    import batch
    sent = []
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, did, at=_ago(46))
    n1 = batch.warn_decision_defaults(
        emit_fn=lambda *a, **k: (sent.append(1), (True, ""))[1])
    n2 = batch.warn_decision_defaults(
        emit_fn=lambda *a, **k: (sent.append(1), (True, ""))[1])
    assert n1 == 1 and n2 == 0        # 예고는 결정당 1회


def test_warn_dedup_resets_after_reopen(conn):
    """최종 리뷰 finding 3 — 자동 확정분을 되돌리면 두 번째 라운드도 45분
    예고를 받는다. 예전엔 dedup 키가 결정 id 하나뿐이라 두 번째 라운드는
    예고 없이 조용히 다시 자동 확정됐다."""
    import batch
    sent = []
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, did, at=_ago(46))
    n1 = batch.warn_decision_defaults(
        emit_fn=lambda *a, **k: (sent.append(1), (True, ""))[1])
    assert n1 == 1
    # 시간이 더 흘러 자동 확정 문턱을 넘겼다고 가정한다 — `mark_decision_
    # notified` 는 `notified_at IS NULL` 일 때만 쓰므로(첫 도달 전용), 이미
    # 찍힌 값을 미는 건 raw UPDATE 로 한다.
    conn.execute("UPDATE issue_decision SET notified_at=? WHERE id=?",
                (_ago(61), did))
    conn.commit()
    assert batch.apply_decision_defaults() == 1
    assert tracker.get_decision(conn, did)["state"] == "answered"
    tracker.reopen_decision(conn, did)
    assert tracker.get_decision(conn, did)["state"] == "open"
    # 1회차와 다른 시각을 쓴다 — 초 단위로 반올림되는 `_ago()` 가 같은 초
    # 안에서 두 번 불리면 문자열이 우연히 같아져 새 라운드인데도 옛 dedup
    # 키와 겹칠 수 있다.
    tracker.mark_decision_notified(conn, did, at=_ago(50))
    n2 = batch.warn_decision_defaults(
        emit_fn=lambda *a, **k: (sent.append(1), (True, ""))[1])
    assert n2 == 1        # 되돌린 뒤 두 번째 라운드도 예고를 받는다


def test_wake_dedup_resets_after_reopen_same_day(conn):
    """최종 리뷰 finding 3 — 되돌린 결정은 같은 날에도 다시 깨운다(spec
    §8.2 "되돌리면 알림부터 다시"). 옛 dedup 키는 결정 id + 날짜뿐이라
    되돌린 뒤 같은 날의 두 번째 깨움이 dedup 원장에 씹혔다. `default_opt`
    없는(=`decision_warn` 이 안 도는) 결정으로 재는 게 핵심이다 — 라운드
    마커가 `decision_warn` 개수였다면 이 경로는 영원히 라운드 0에 갇힌다."""
    import batch
    keys = []

    def fake_emit(kind, title, **kw):
        keys.append(kw.get("dedup", ""))
        return (True, "")

    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b")
    n1 = batch.wake_quiet_decisions(now=_today_at(NOON), emit_fn=fake_emit)
    assert n1 == 1
    tracker.reopen_decision(conn, did)
    assert tracker.get_decision(conn, did)["notified_at"] in (None, "")
    n2 = batch.wake_quiet_decisions(now=_today_at(NOON), emit_fn=fake_emit)
    assert n2 == 1
    assert keys[0] != keys[1]        # 라운드 마커가 갈라 서로 다른 dedup 키


# --- Task 2: 묵은 결정을 하루 상한으로 나눠 깨운다 (이슈 #659) ---

def _stale_decision(conn, iid, **kw):
    """백필 산물과 같은 모양의 결정 — 로그가 결정보다 훨씬 오래됐다.

    `_decision_is_backfilled` 는 로그와 결정의 생성 시차가 60초 이상이면
    백필로 본다. `tracker.add_log` 는 `at` 을 안 받으므로 raw UPDATE 로 민다.
    """
    lid = tracker.add_log(conn, iid, "[결정 필요] 묵은 질문")
    conn.execute("UPDATE issue_log SET at=? WHERE id=?", (_ago(600), lid))
    conn.commit()
    return tracker.add_decision(conn, iid, log_id=lid, title="묵은",
                                body="b", options=["가", "나"], **kw)


def test_wake_reaches_stale_decisions(conn):
    """이슈 #659 — 백필 결정이 첫 알림을 받는다. 예전엔 무조건 제외돼
    `notified_at` 이 영영 비었고, 그래서 예고·확정 레인에서도 빠졌다."""
    import batch
    iid = _issue(conn)
    did = _stale_decision(conn, iid)
    batch.wake_quiet_decisions(now=_today_at(NOON),
                               emit_fn=lambda *a, **k: (True, ""))
    assert tracker.get_decision(conn, did)["notified_at"]


def test_wake_caps_stale_decisions_per_day(conn):
    """09-08 이 막으려던 것은 그대로 막는다 — 묵은 결정이 한 tick 에
    무더기로 깨어나면 한 시간 뒤 무더기 확정이 된다."""
    import batch
    iid = _issue(conn)
    dids = [_stale_decision(conn, iid)
            for _ in range(batch.STALE_DECISION_WAKE_PER_DAY + 2)]
    batch.wake_quiet_decisions(now=_today_at(NOON),
                               emit_fn=lambda *a, **k: (True, ""))
    woken = sum(1 for d in dids if tracker.get_decision(conn, d)["notified_at"])
    assert woken == batch.STALE_DECISION_WAKE_PER_DAY


def test_wake_caps_stale_decisions_at_a_literal_ceiling(conn):
    """상한 assert 가 상수를 그대로 베끼면(픽스처 개수도 assert 값도
    `STALE_DECISION_WAKE_PER_DAY` 로 만들면) 상수를 50 으로 올려도 양쪽이
    같이 올라가 항상 통과한다(최종 리뷰 finding 3) — 09-08 이 막으려던
    무더기 확정이 실제로 되살아나도 그물이 안 잡는다. spec 검증표의
    리터럴을 문자 그대로 박는다: 묵은 결정 13건 픽스처로 하루 tick 1회
    실행 시 깨움은 3건을 넘지 않는다. 위 `test_wake_caps_stale_decisions_
    per_day` 의 상수 유도 assert 는 상수와 함께 움직이는 회귀 방지용으로
    남겨 두고, 상한값 자체를 고정하는 쪽은 이 테스트가 진다."""
    import batch
    iid = _issue(conn)
    dids = [_stale_decision(conn, iid) for _ in range(13)]
    batch.wake_quiet_decisions(now=_today_at(NOON),
                               emit_fn=lambda *a, **k: (True, ""))
    woken = sum(1 for d in dids if tracker.get_decision(conn, d)["notified_at"])
    assert woken <= 3


def test_wake_cap_does_not_throttle_live_decisions(conn):
    """상한은 묵은 결정에만 걸린다 — 실시간 결정은 지금처럼 즉시 깨운다."""
    import batch
    iid = _issue(conn)
    for _ in range(batch.STALE_DECISION_WAKE_PER_DAY + 2):
        _stale_decision(conn, iid)
    live = tracker.add_decision(conn, iid, title="실시간", body="b",
                                options=["가", "나"])
    batch.wake_quiet_decisions(now=_today_at(NOON),
                               emit_fn=lambda *a, **k: (True, ""))
    assert tracker.get_decision(conn, live)["notified_at"]


# --- Task 3: 레인을 가로지르는 불변식 그물 (이슈 #659) ---
#
# 레인별 테스트는 사고 당시에도 전부 초록이었다 — 결정 13건은 레인 *사이*로
# 샜다. 종착은 둘이고 그중 하나에 실리면 된다: 기본값으로 확정되거나,
# `_decision_blocks_launch` 가 참이 되어 발사를 막고 사람에게 넘어가거나.

def test_every_open_decision_reaches_a_terminal_state(conn):
    """열린 결정은 유한 시간 안에 두 갈래 중 하나에 실린다(이슈 #659) —
    기본값으로 확정되거나, 발사 차단이 걸려 사람에게 에스컬레이션되거나.

    레인별 테스트는 각자 초록인데 백필 결정 13건이 네 레인 모두에서 빠져
    9~17일 멈춰 있었다(2026-09-18 실측). 이 그물은 레인을 하나씩 보지 않고
    가로질러 본다 — 어느 레인도 안 잡는 행이 생기면 RED.

    Fix round 1: 시각은 한 기준에서만 파생한다. 처음 버전은 `_ago(61)`
    (실제 벽시계)을 `now=_today_at(NOON)`(고정 시각)과 섞어 써서
    `_decision_deadline_passed` 의 비교가 `(12:00 − 실제현재) + 61분` 으로
    어긋났다 — 오후에 스위트를 돌리면 확정도 차단도 안 걸려 결정론적으로
    깨졌다(독립 리뷰 실측). `_daytime_notify_clock`(이 파일 conftest, 알림
    quiet 게이트가 2026-08-27 22:02 에 21시대 초록·22시대 20 failed 를 낸
    사고를 막는 고정 시계)와 같은 급의 함정이라 같은 방식으로 막는다.
    발사 차단도 술어(`_decision_blocks_launch`)만 부르지 않고 그 술어를
    실제로 소비하는 `hold_undecided_issues` 레인을 직접 돌린다 — 둘이
    갈라져도 그물이 안 빨개지는 사고(R20)를 막는다.

    Fix round 2(최종 리뷰 finding 2): 라운드마다 날짜를 하루씩 미룬다.
    하루 상한 집계(`batch.py` 의 `substr(notified_at,1,10)=오늘`)는
    `notified_at` 의 날짜로 "오늘"을 센다 — 열 라운드를 전부 같은 순간에
    돌리면 매 라운드가 `notified_at` 을 "오늘"로 다시 써서 상한이 라운드
    사이에서 절대 안 풀렸다. 묵은 결정도 `STALE_DECISION_WAKE_PER_DAY + 2`
    건을 만들어 상한이 실제로 걸리게 한다 — 픽스처가 상한 미만이면
    Task 2(상한)와 이 그물이 한 번도 부딪히지 않는다. 시각은 여전히 한
    기준(`base`)에 날짜 오프셋만 더해 파생한다 — 실제 벽시계는 계속
    안 섞는다(Fix round 1 이 막은 그 함정의 재발 방지).
    """
    import batch
    iid = _issue(conn)
    live = tracker.add_decision(conn, iid, title="실시간", body="b",
                                options=["가", "나"], default_opt=1)
    stale_ids = [_stale_decision(conn, iid, default_opt=2)
                for _ in range(batch.STALE_DECISION_WAKE_PER_DAY + 2)]
    bare = tracker.add_decision(conn, iid, title="기본값 미지정", body="b",
                                options=["가", "나"])
    # 경계 결정(이슈 #1474)은 기본값이 있어도 확정 갈래에서 빠진다 — 차단 갈래가 받아야 한다.
    boundary = tracker.add_decision(conn, iid, title="이번 판 합격선", body="b",
                                    options=["가", "나"], default_opt=1)

    ok = lambda *a, **k: (True, "")
    base = batch._parse_now(_today_at(NOON))
    # 하루 상한(`STALE_DECISION_WAKE_PER_DAY`)건씩 묵은 결정을 나눠 깨우니
    # 다 드는 데 최소 ceil(개수/상한) 라운드가 필요하다 — 올림 + 이틀 여유.
    rounds = -(-len(stale_ids) // batch.STALE_DECISION_WAKE_PER_DAY) + 2
    for i in range(rounds):
        now_dt = base + datetime.timedelta(days=i)
        now_s = now_dt.isoformat(timespec="seconds")
        batch.wake_quiet_decisions(now=now_s, emit_fn=ok)
        # 알림 받은 행의 기한을 넘긴다 — `mark_decision_notified` 는 첫 도달
        # 전용이라 이미 찍힌 값을 미는 건 raw UPDATE 로 한다. 이번 라운드의
        # `now_dt` 기준에서만 뺀다 — 실제 벽시계는 여전히 안 섞는다.
        past = (now_dt - datetime.timedelta(minutes=61)).isoformat(
            timespec="seconds")
        conn.execute("UPDATE issue_decision SET notified_at=?"
                     " WHERE notified_at IS NOT NULL", (past,))
        conn.commit()
        batch.warn_decision_defaults(now=now_s, emit_fn=ok)
        batch.apply_decision_defaults(now=now_s)
        # 발사 차단 레인도 같은 tick 에서 실제로 돌린다(확정 뒤 순서 —
        # `batch.py` 진입점 주석과 같은 이유: 앞에 두면 방금 확정될 결정이
        # 아직 열려 있어 내림·되돌림이 한 tick 안에서 왕복한다).
        batch.hold_undecided_issues(now=now_s, emit_fn=ok)

    # 두 갈래 중 하나에는 반드시 실려야 한다 — 확정됐거나(state != open),
    # 발사 차단이 걸려 사람에게 에스컬레이션됐거나. `now_dt` 는 마지막
    # 라운드 값 그대로 — 시뮬레이션이 도달한 "지금" 기준으로 판정한다.
    stranded = []
    for r in tracker.decisions(conn, iid, state="open"):
        if not batch._decision_blocks_launch(conn, r, now_dt):
            stranded.append(r["seq"])
    assert stranded == [], f"확정도 차단도 안 걸린 결정 seq: {stranded}"
    # 기본값이 있던 것들은 실제로 확정까지 갔다
    for did in (live, *stale_ids):
        assert tracker.get_decision(conn, did)["state"] != "open"
    # 기본값 없는 것은 열려 있되 차단으로 사람에게 넘어갔다
    bare_row = tracker.get_decision(conn, bare)
    assert batch._decision_blocks_launch(conn, bare_row, now_dt)
    assert batch._decision_blocks_launch(conn, tracker.get_decision(conn, boundary), now_dt)
    # 술어뿐 아니라 실제 레인(hold_undecided_issues)이 이슈의 발사를
    # 막았는지까지 확인한다 — 술어와 소비자가 갈라지면 여기서 잡힌다.
    import launchgate
    assert launchgate.decision_blocked(conn, tracker.get(conn, iid))


# --- Task 10 Fix round 1 — 닫힌·삭제된 이슈의 결정은 알림도 확정도 안 한다 ---
#
# `wake_quiet_decisions` 만 이슈 생사를 가렸고 `warn_decision_defaults`·
# `apply_decision_defaults` 는 안 가려서, 닫힌 이슈 이름으로 예고 push 가 나가고
# 그 이슈에 `[기본값 적용]` 로그가 쌓이는 결함이었다(리뷰 파인딩 1). 이 셋은 닫힌
# 이슈를 계속 건너뛴다 — 닫힌 이슈에 열린 채 남은 결정의 정리는 아래
# `settle_closed_issue_decisions`(이슈 #570) 한 곳이 진다.

def test_apply_decision_defaults_skips_closed_issue(conn):
    import batch
    iid = _issue(conn, state="done")
    did = tracker.add_decision(conn, iid, title="닫힌 이슈의 결정", body="b",
                               options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, did, at=_ago(61))
    assert batch.apply_decision_defaults() == 0
    row = tracker.get_decision(conn, did)
    assert row["state"] == "open"
    assert not any("[기본값 적용]" in r["text"] for r in tracker.logs(conn, iid))


def test_warn_decision_defaults_skips_closed_issue(conn):
    import batch
    iid = _issue(conn, state="done")
    did = tracker.add_decision(conn, iid, title="닫힌 이슈의 결정", body="b",
                               options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, did, at=_ago(46))
    sent = []
    n = batch.warn_decision_defaults(
        emit_fn=lambda *a, **k: (sent.append(1), (True, ""))[1])
    assert n == 0 and sent == []


def test_decision_defaults_skip_deleted_issue(conn):
    """이슈 행이 없어졌어도(고아 결정 행) 확정·예고 둘 다 건너뛴다.

    `tracker.delete` 는 최종 리뷰 finding 5 이후 이슈를 지울 때 그 결정
    행도 함께 지운다 — 정상 경로(`tracker.delete`)로는 이제 고아가 안
    생긴다. 그래도 `_decision_issue_live` 방어 자체는 살아 있어야 한다
    (이 스키마 이전에 이미 생긴 낡은 고아·다른 경로의 이슈 행 삭제에 대한
    방어선) — 여기서는 이슈 행만 raw SQL 로 지워 그 상황을 시늉한다."""
    import batch
    a_iid = _issue(conn)
    a_did = tracker.add_decision(conn, a_iid, title="고아(확정 대상)", body="b",
                                 options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, a_did, at=_ago(61))
    conn.execute("DELETE FROM issue WHERE id=?", (a_iid,))
    conn.commit()

    w_iid = _issue(conn)
    w_did = tracker.add_decision(conn, w_iid, title="고아(예고 대상)", body="b",
                                 options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, w_did, at=_ago(46))
    conn.execute("DELETE FROM issue WHERE id=?", (w_iid,))
    conn.commit()

    assert batch.apply_decision_defaults() == 0
    assert tracker.get_decision(conn, a_did)["state"] == "open"

    sent = []
    n = batch.warn_decision_defaults(
        emit_fn=lambda *a, **k: (sent.append(1), (True, ""))[1])
    assert n == 0 and sent == []


# --- 이슈 #570 — 닫힌·삭제된 이슈에 열린 채 남은 결정은 기한이 지나면 정리한다 ---
#
# 위 셋의 건너뛰기만 있으면 그 결정은 `state='open'` 으로 영영 남아 홈 신호 띠·
# 「나를 기다리는 것」·`/decisions`·이슈 상세에 답할 결정처럼 선다(2026-09-15
# 라이브 실측 4건). 알림이 간 결정은 사람이 기본값을 봤으니 기한 뒤 확정하고(숫자
# 기본값이 없으면 만료), 알림이 한 번도 안 간 결정은 확정 없이 만료한다.

def _settle():
    import batch
    return batch.settle_closed_issue_decisions()


def _in(minutes):
    return (datetime.datetime.now()
            + datetime.timedelta(minutes=minutes)).isoformat(timespec="seconds")


def test_settle_confirms_notified_numeric_default_after_deadline(conn):
    """알림이 간 결정은 열린 이슈와 같은 규칙(`decisions.confirm_default`)으로
    확정한다 — 확정 규칙은 한 곳뿐이다(R20)."""
    iid = _issue(conn, state="done")
    did = tracker.add_decision(conn, iid, title="닫힌 이슈의 결정", body="b",
                               options=["가", "나"], default_opt=2)
    tracker.mark_decision_notified(conn, did, at=_ago(61))
    assert _settle() == (1, 0)
    row = tracker.get_decision(conn, did)
    assert (row["state"], row["answered_by"], row["answer_opt"]) == (
        "answered", "default-auto", 2)
    assert any("[기본값 적용] 닫힌 이슈의 결정" in r["text"]
               for r in tracker.logs(conn, iid))


def test_settle_expires_notified_decision_it_cannot_confirm(conn):
    """기본값이 없거나(서술형) 범위 밖이면 확정할 답이 없다 — 만료한다."""
    iid = _issue(conn, state="done")
    free = tracker.add_decision(conn, iid, title="서술형 결정", body="b",
                                options=["가", "나"])
    bad = tracker.add_decision(conn, iid, title="범위 밖 기본값", body="b",
                               options=["가", "나"], default_opt=5)
    for did in (free, bad):
        tracker.mark_decision_notified(conn, did, at=_ago(61))
    assert _settle() == (0, 2)
    assert tracker.get_decision(conn, free)["state"] == "expired"
    assert tracker.get_decision(conn, bad)["state"] == "expired"
    texts = [r["text"] for r in tracker.logs(conn, iid)]
    assert "[결정 만료] 서술형 결정 — 이슈가 닫혀 답을 받지 못했다" in texts
    assert sum(t.startswith("[결정 만료] ") for t in texts) == 2
    assert not any("[기본값 적용]" in t for t in texts)


def test_settle_leaves_notified_decision_before_deadline(conn):
    """알림 받은 사람이 답할 시간은 이슈가 닫혀도 준다 — 경계는
    `DECISION_AUTO_MINUTES`(60분)다. 30분과 61분만 재면 기한을 45분으로 당기는
    변이가 살아남는다(리뷰 I2 M5)."""
    iid = _issue(conn, state="done")
    young = tracker.add_decision(conn, iid, title="59분 전 알린 결정", body="b",
                                 options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, young, at=_ago(59))
    assert _settle() == (0, 0)
    assert tracker.get_decision(conn, young)["state"] == "open"
    ripe = tracker.add_decision(conn, iid, title="60분 전 알린 결정", body="b",
                                options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, ripe, at=_ago(60))
    assert _settle() == (1, 0)
    assert tracker.get_decision(conn, ripe)["state"] == "answered"
    assert tracker.get_decision(conn, young)["state"] == "open"


def test_settle_expires_unnotified_decision_an_hour_after_it_was_made(conn):
    """알림이 한 번도 안 간 결정은 사람이 기본값을 본 적이 없다 — 기본값이 있어도
    확정하지 않고 만료한다. 등록 직후는 건드리지 않는다: `issues.handle_log` 는
    행을 만든 **뒤에** push 하고 `notified_at` 을 박으므로, 그 틈에 tick 이 끼면
    방금 알림 갈 결정을 만료시킨다.

    경계는 여기서도 60분이다 — 5분과 61분만 재면 여유를 45분·10분으로 줄이는
    변이가 살아남는다(리뷰 I2 M6·M7). 만료 로그도 이 갈래에서 단언한다(M31):
    첫 배포가 실제로 만료시키는 라이브 3건이 바로 이 갈래다."""
    iid = _issue(conn, state="done")
    old = tracker.add_decision(conn, iid, title="옛 결정", body="b",
                               options=["가", "나"], default_opt=1, at=_ago(61))
    edge = tracker.add_decision(conn, iid, title="59분 전 등록된 결정", body="b",
                                options=["가", "나"], default_opt=1, at=_ago(59))
    new = tracker.add_decision(conn, iid, title="방금 등록된 결정", body="b",
                               options=["가", "나"], default_opt=1, at=_ago(5))
    assert _settle() == (0, 1)
    assert tracker.get_decision(conn, old)["state"] == "expired"
    assert tracker.get_decision(conn, edge)["state"] == "open"
    assert tracker.get_decision(conn, new)["state"] == "open"
    texts = [r["text"] for r in tracker.logs(conn, iid)]
    assert "[결정 만료] 옛 결정 — 이슈가 닫혀 답을 받지 못했다" in texts
    assert not any("[기본값 적용]" in t for t in texts)


def test_settle_gives_a_reopened_decision_a_fresh_hour(conn):
    """되돌림(`tracker.reopen_decision`)은 `notified_at` 을 지운다 — 등록 시각만
    기점으로 보면 오래된 결정을 되돌린 **바로 다음 tick** 에 다시 만료시킨다.
    기점은 등록과 마지막 되돌림 중 늦은 쪽이고, 유예이지 면제가 아니다.

    **결정 id 와 이슈 id 를 일부러 어긋나게 심는다**(리뷰 I2 M2) — 테스트마다 빈
    DB 라 둘 다 1 이 되기 쉽고, 그러면 되돌림 조회가 `issue_id` 로 빗나가도 우연히
    초록이다. 라이브는 결정 214 가 이슈 #543 에 달리는 식이라 그 우연이 없다."""
    import batch
    filler = _issue(conn, "id 를 밀어 두는 이슈")
    for i in range(3):
        tracker.add_decision(conn, filler, title=f"채움 {i}", body="b")
    iid = _issue(conn, "되돌린 결정의 이슈", state="done")
    did = tracker.add_decision(conn, iid, title="되돌린 결정", body="b",
                               options=["가", "나"], default_opt=1, at=_ago(600))
    assert did != iid, "id 가 같으면 이 테스트가 기점 조회 변이를 못 잡는다"
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1,
                            by="default-auto")
    tracker.reopen_decision(conn, did)
    assert _settle() == (0, 0)
    assert tracker.get_decision(conn, did)["state"] == "open"
    assert batch.settle_closed_issue_decisions(now=_in(61)) == (0, 1)
    assert tracker.get_decision(conn, did)["state"] == "expired"


def _reopen_event_at(conn, iid, did, at):
    """옛 되돌림 이벤트를 심는다 — `tracker.reopen_decision` 은 늘 지금으로
    남겨서, 기점이 **마지막** 되돌림인지 재려면 과거 이벤트가 따로 필요하다."""
    conn.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
                 " VALUES(?,?,?,?,?)", (at, "decision_reopen", iid, "", str(did)))
    conn.commit()


def test_settle_reopen_base_reads_only_this_decisions_latest(conn):
    """기점은 **이 결정의 마지막** 되돌림이다(리뷰 I2 M3·M4).

    `detail` 조건이 빠지면 남의 결정을 되돌릴 때마다 닫힌 이슈의 결정이 되살아나
    영영 안 정리되고, 마지막이 아니라 처음 되돌림을 보면(MIN) 두 번째 되돌림 직후의
    유예가 사라진다."""
    iid = _issue(conn, "닫힌 이슈", state="done")
    old = tracker.add_decision(conn, iid, title="오래 전 되돌린 결정", body="b",
                               options=["가", "나"], at=_ago(600))
    _reopen_event_at(conn, iid, old, _ago(300))
    live = _issue(conn, "살아 있는 이슈")
    other = tracker.add_decision(conn, live, title="남의 결정", body="b",
                                 options=["가", "나"], at=_ago(600))
    tracker.reopen_decision(conn, other)          # 방금 — 남의 것이다
    assert _settle() == (0, 1)
    assert tracker.get_decision(conn, old)["state"] == "expired"

    fresh = tracker.add_decision(conn, iid, title="두 번 되돌린 결정", body="b",
                                 options=["가", "나"], at=_ago(600))
    _reopen_event_at(conn, iid, fresh, _ago(300))
    tracker.reopen_decision(conn, fresh)          # 방금 — 유예가 다시 산다
    assert _settle() == (0, 0)
    assert tracker.get_decision(conn, fresh)["state"] == "open"


def test_settle_leaves_decisions_of_live_issues_alone(conn):
    """열린 이슈의 결정은 깨움·예고·확정·발사 차단의 몫이다.

    **살아 있음은 `open` 이 아니라 `done` 이 아님이다**(리뷰 I2 M26). 기본값 없는
    결정이 막아 `hold_undecided_issues` 가 발사를 막은 이슈에서 결정을 만료시키면
    다음 tick 이 "막던 결정이 정리됐다"며 답도 없이 발사한다. `hold` 는 사람이 세운
    보류다. `doing` 은 지금 도는 세션의 질문이다."""
    for state in ("open", "hold", "doing"):
        iid = _issue(conn, f"{state} 이슈", state=state)
        notified = tracker.add_decision(conn, iid, title=f"{state} 알린 서술형",
                                        body="b", options=["가", "나"])
        tracker.mark_decision_notified(conn, notified, at=_ago(61))
        quiet = tracker.add_decision(conn, iid, title=f"{state} 안 알린 결정",
                                     body="b", options=["가", "나"],
                                     default_opt=1, at=_ago(61))
        assert _settle() == (0, 0), state
        assert tracker.get_decision(conn, notified)["state"] == "open"
        assert tracker.get_decision(conn, quiet)["state"] == "open"


def test_settle_expires_decisions_of_deleted_issue_without_log(conn):
    """이슈 행이 없어진 고아 결정 — 확정하면 없는 이슈에 로그가 붙으니 만료만 하고
    로그는 남기지 않는다(이슈 행만 raw DELETE 로 지우는 시늉은 위
    `test_decision_defaults_skip_deleted_issue` 와 같다)."""
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="고아 결정", body="b",
                               options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, did, at=_ago(61))
    conn.execute("DELETE FROM issue WHERE id=?", (iid,))
    conn.commit()
    assert _settle() == (0, 1)
    assert tracker.get_decision(conn, did)["state"] == "expired"
    assert not any(t in r["text"] for r in tracker.logs(conn, iid)
                   for t in ("[결정 만료]", "[기본값 적용]"))


def test_settle_never_overwrites_a_human_answer(monkeypatch, conn):
    """행을 읽은 뒤 UPDATE 전에 사람이 답하면 그 답이 이긴다(R19 와 같은 경합급
    방어) — 낡은 행 목록을 쥔 tick 을 시늉한다."""
    import batch
    iid = _issue(conn, state="done")
    did = tracker.add_decision(conn, iid, title="경합", body="b",
                               options=["가", "나"], at=_ago(61))
    stale = tracker.decisions(conn, state="open")
    tracker.answer_decision(conn, did, answer="2) 나", answer_opt=2, by="user")
    monkeypatch.setattr(batch.tracker, "decisions",
                        lambda c, issue_id=None, *, state=None: stale)
    assert batch.settle_closed_issue_decisions() == (0, 0)
    row = tracker.get_decision(conn, did)
    assert (row["state"], row["answered_by"]) == ("answered", "user")
    assert not any("[결정 만료]" in r["text"] for r in tracker.logs(conn, iid))


def test_the_batch_tick_settles_closed_issue_decisions():
    """`__main__` 에 안 걸리면 이 정리는 영원히 안 돈다(import 로는 그 블록이
    안 돈다 — 원본을 읽어서 잰다, `test_decision_hold.py` 배선 그물과 같다)."""
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "batch.py"), encoding="utf-8").read()
    main = src.split('if __name__ == "__main__":', 1)[1]
    call = "_settled, _expired = settle_closed_issue_decisions(_now_arg)"
    assert any(line.strip().startswith(call) for line in main.splitlines()), \
        "부분 문자열만 재면 주석 처리된 호출도 통과한다(리뷰 I2 M36)"


def test_delete_removes_orphan_decision_rows(conn):
    """최종 리뷰 finding 5 — `tracker.delete` 는 그 이슈의 결정 행도
    지운다. 안 지우면 그 행이 `/decisions` 에 '이슈 #N' 404 링크로 영원히
    남고 `open_decision_counts` 배지도 유령을 센다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="지워질 이슈의 결정", body="b",
                               options=["가", "나"])
    assert tracker.delete(conn, iid) is True
    assert tracker.decisions(conn, iid) == []
    assert tracker.get_decision(conn, did) is None
    html = dmod.render_page("tok", {"f": ["all"]})
    assert "지워질 이슈의 결정" not in html


# --- Task 11 — 이월을 행 이월로: 로그 복제 중단, carried_from/to 로 사슬 ---
#
# `_carry_decisions` 의 시그니처는 4인자(conn, iid, kid_id, pending) 그대로다
# (Ruling R17) — `pending` 은 게이트가 이미 읽은 `tracker.unanswered_decisions`
# 결과라, 여기서 다시 조회하면 게이트가 본 집합과 이월하는 집합이 어긋날 수
# 있다. 브리프 원안(3인자, 자체 조회)은 실제 시그니처와 달라 그대로 못 쓴다.

def test_carry_moves_rows_not_just_logs(conn):
    import issues
    parent = _issue(conn, "부모")
    child = _issue(conn, "후속")
    a = tracker.add_decision(conn, parent, title="넘어갈 질문", body="b",
                             options=["가", "나"], default_opt=1)
    pending = tracker.unanswered_decisions(conn, parent)
    n = issues._carry_decisions(conn, parent, child, pending)
    assert n == 1
    assert tracker.get_decision(conn, a)["state"] == "carried"
    moved = tracker.decisions(conn, child, state="open")
    assert len(moved) == 1
    assert moved[0]["title"] == "넘어갈 질문"
    assert moved[0]["carried_from"] == a
    assert moved[0]["default_opt"] == 1
    assert tracker.get_decision(conn, a)["carried_to"] == moved[0]["id"]


def test_carry_leaves_a_log_trail(conn):
    """사람이 로그만 훑어도 어디로 갔는지 읽혀야 한다."""
    import issues
    parent = _issue(conn)
    child = _issue(conn)
    tracker.add_decision(conn, parent, title="t", body="b")
    pending = tracker.unanswered_decisions(conn, parent)
    issues._carry_decisions(conn, parent, child, pending)
    assert any("이월" in r["text"] for r in tracker.logs(conn, parent))


def test_carry_does_not_double_create(conn):
    """사전 스캔이 잡은 충돌(Ruling R3) — 이월 로그도 `[결정 필요]` 로
    시작해, log_id 로 안 묶으면 백필이 그 로그를 훑어 같은 질문의 두 번째
    행을 만든다. 이 테스트는 carry 자체가 애초에 두 번 만들지 않는지를
    잰다."""
    import issues
    parent = _issue(conn)
    child = _issue(conn)
    tracker.add_decision(conn, parent, title="t", body="b")
    pending = tracker.unanswered_decisions(conn, parent)
    issues._carry_decisions(conn, parent, child, pending)
    assert len(tracker.decisions(conn, child)) == 1


def test_carry_binds_log_id_so_reparse_is_idempotent(conn):
    """Ruling R3 의 등가 보장 — `decisions.backfill`(Task 12)이 아직 없어
    그 경로로는 못 잰다(브리프 교정 5). 대신 이월 로그를
    `decision_from_log` 로 다시 파싱해도 행이 하나인지로 같은 방어를
    확인한다 — `test_decision_from_log_is_idempotent` 와 같은 모양."""
    import issues
    parent = _issue(conn)
    child = _issue(conn)
    tracker.add_decision(conn, parent, title="t", body="b")
    pending = tracker.unanswered_decisions(conn, parent)
    issues._carry_decisions(conn, parent, child, pending)
    carry_log = next(r for r in tracker.logs(conn, child)
                     if r["text"].startswith(tracker.DECISION_PREFIX))
    again = issues.decision_from_log(
        conn, child, carry_log["id"], carry_log["text"])
    assert again is not None
    assert len(tracker.decisions(conn, child)) == 1


# --- Task 11 Fix round 1 — Ruling R22: 조건부 claim 으로 사람 답을 안 덮는다 ---
#
# 리뷰 Important 2건: ① carry UPDATE 가 `state='open'` 가드 없이 무조건
# 덮어써 게이트 읽기와 이월 쓰기 사이 사람 답을 지울 수 있었다(R19 가 타이머
# 에 닫은 것과 같은 경합급) ② `issues.py` 에서 `issue_decision` 에 직접 SQL
# 을 쏘는 유일한 자리였다 — 다른 모든 결정 상태 전이는 tracker.py 헬퍼를
# 거친다. `tracker.claim_decision_carried`(조건부 확정) +
# `tracker.link_decision_carried`(주소 결속) 둘로 나눠 두 문제를 한 설계로
# 해결한다.

def test_claim_decision_carried_fails_on_answered_row(conn):
    """이미 사람이 답한 행은 claim 이 실패하고 손대지 않는다."""
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b")
    tracker.answer_decision(conn, did, answer="사람 답", by="user")
    assert tracker.claim_decision_carried(conn, did) is False
    row = tracker.get_decision(conn, did)
    assert row["state"] == "answered"
    assert row["answer"] == "사람 답"
    assert row["carried_to"] is None


def test_claim_decision_carried_succeeds_on_open_row(conn):
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b")
    assert tracker.claim_decision_carried(conn, did) is True
    assert tracker.get_decision(conn, did)["state"] == "carried"


def test_carry_skips_a_row_answered_between_gate_read_and_carry(conn):
    """게이트가 `unanswered_decisions` 로 pending 을 읽은 뒤, `_carry_decisions`
    가 실제로 도는 사이 사람이 그중 한 건에 답하면 — 그 답을 이월이 덮으면
    안 된다. 나머지 미응답 한 건만 옮기고, 반환값·부모 트레일 로그도 실제
    옮긴 수(1)를 따른다."""
    import issues
    parent = _issue(conn)
    child = _issue(conn)
    a = tracker.add_decision(conn, parent, title="답변됨", body="b")
    b = tracker.add_decision(conn, parent, title="미응답", body="b")
    pending = tracker.unanswered_decisions(conn, parent)   # 게이트의 읽기
    tracker.answer_decision(conn, a, answer="사람 답", by="user")  # 그 사이 답
    n = issues._carry_decisions(conn, parent, child, pending)
    assert n == 1
    answered = tracker.get_decision(conn, a)
    assert answered["state"] == "answered"
    assert answered["answer"] == "사람 답"
    assert answered["carried_to"] is None
    moved = tracker.decisions(conn, child, state="open")
    assert len(moved) == 1
    assert moved[0]["title"] == "미응답"
    assert moved[0]["carried_from"] == b
    par_logs = [r["text"] for r in tracker.logs(conn, parent)]
    assert any(t == f"[결정 이월] 미응답 1건 → #{child}" for t in par_logs)


# --- Task 12 — 백필: 옛 `[결정 필요]` 로그를 결정 행으로(이슈 #404) ---
#
# 실데이터 144건(브리프의 "136건"은 Task 2 측정치보다 낡았다 — Task 12
# 브리프 교정). `decisions.backfill(conn)` 은 `dry_run` 인자를 받지 않는다
# (R18) — 세어만 보는 건 CLI 가 sqlite3 backup API 로 뜬 임시 사본에 이
# 함수를 실제로 돌려서 만든다.

def test_backfill_is_idempotent(conn):
    import decisions as dmod
    iid = _issue(conn)
    tracker.add_log(conn, iid, REAL_A)
    a = dmod.backfill(conn)
    before = [tuple(r) for r in tracker.decisions(conn, iid)]
    b = dmod.backfill(conn)
    after = [tuple(r) for r in tracker.decisions(conn, iid)]
    assert a["created"] == 1
    assert b["created"] == 0
    assert len(tracker.decisions(conn, iid)) == 1
    # 재실행이 이미 있는 행의 어떤 칼럼도 안 바꿔야 한다 — 카운트만 보면
    # answered_at 이 재실행 시각으로 갱신되는 회귀를 놓친다.
    assert before == after


def test_backfill_expires_decisions_on_closed_issues(conn):
    """닫힌 이슈에 남은 결정은 대기함에 뜨면 안 된다(사용자 결정)."""
    import decisions as dmod
    iid = _issue(conn, "닫힌 이슈", state="done")
    tracker.add_log(conn, iid, REAL_A)
    dmod.backfill(conn)
    assert tracker.decisions(conn, iid)[0]["state"] == "expired"


def test_backfill_expires_orphan_decisions(conn):
    """이슈 행 자체가 지워졌어도 `issue_log` 는 남는다(tracker.delete 는
    로그를 안 지운다) — 답할 창구가 없는 고아는 열림이 아니라 만료다
    (Ruling R21b)."""
    import decisions as dmod
    iid = _issue(conn, "지워질 이슈")
    tracker.add_log(conn, iid, REAL_A)
    assert tracker.delete(conn, iid) is True
    stats = dmod.backfill(conn)
    assert stats["expired"] == 1
    assert tracker.decisions(conn, iid)[0]["state"] == "expired"


def test_backfill_marks_heuristically_answered(conn):
    """옛 휴리스틱상 답이 있던 것은 answered(by=backfill) 로 접는다."""
    import decisions as dmod
    iid = _issue(conn)
    tracker.add_log(conn, iid, REAL_A)
    tracker.add_log(conn, iid, "처리방향: 1번으로 가자")
    dmod.backfill(conn)
    row = tracker.decisions(conn, iid)[0]
    assert row["state"] == "answered"
    assert row["answered_by"] == "backfill"


def test_backfill_folds_carry_chain_to_newest(conn):
    """(#N 이월) 복제 44건이 사슬로 접혀 대기함에 하나만 남아야 한다."""
    import decisions as dmod
    old = _issue(conn, "옛 이슈")
    new = _issue(conn, "새 이슈")
    tracker.add_log(conn, old, "[결정 필요] 같은 질문 — 1) 가 2) 나 · 기본값(답 없으면): 1")
    tracker.add_log(conn, new, f"[결정 필요] (#{old} 이월) 같은 질문 — 1) 가 2) 나 · 기본값(답 없으면): 1")
    stats = dmod.backfill(conn)
    assert tracker.decisions(conn, old)[0]["state"] == "carried"
    assert tracker.decisions(conn, new)[0]["state"] == "open"
    assert tracker.decisions(conn, old)[0]["carried_to"] == tracker.decisions(conn, new)[0]["id"]
    assert tracker.decisions(conn, new)[0]["carried_from"] == tracker.decisions(conn, old)[0]["id"]
    assert stats["carried"] == 1
    assert stats["open"] == 1


def test_backfill_never_sets_notified_at(conn):
    """백필분이 자동 확정 대상이 되면 옛 결정이 무더기로 확정된다."""
    import decisions as dmod
    iid = _issue(conn)
    tracker.add_log(conn, iid, REAL_A)
    dmod.backfill(conn)
    assert tracker.decisions(conn, iid)[0]["notified_at"] in (None, "")


def test_carry_binds_log_id_so_backfill_skips(conn):
    """Task 11 의 이월 로그는 log_id 로 결정 행과 이미 묶여 있다 — 백필이
    그 로그를 다시 훑어도 같은 질문의 두 번째 행을 만들면 안 된다(R3)."""
    import decisions as dmod
    import issues
    parent = _issue(conn, "부모")
    child = _issue(conn, "후속")
    tracker.add_decision(conn, parent, title="넘어갈 질문", body="b",
                         options=["가", "나"], default_opt=1)
    pending = tracker.unanswered_decisions(conn, parent)
    issues._carry_decisions(conn, parent, child, pending)
    stats = dmod.backfill(conn)
    assert stats["created"] == 0
    assert len(tracker.decisions(conn, child)) == 1


# --- Task 12 Fix round 1 — R23: 조건부 상태 확정 + dry-run 사본 그물 ---

def _load_backfill_cli():
    """`bin/backfill-decisions` 를 모듈로 읽어 온다 — `_load_issue_answer_cli`
    와 같은 이유(하이픈 파일명은 평범한 import 가 안 된다). 이 모듈은 최상단
    에서 `import decisions`·`import tracker` 를 하는데, 둘 다 이미
    `sys.modules` 에 있어(conftest·이 파일이 먼저 불렀다) 재실행이 아니라
    캐시된 같은 객체를 그대로 쓴다 — `monkeypatch.setattr(tracker, ...)` 가
    이 모듈이 보는 `tracker` 에도 그대로 반영되는 이유다."""
    import importlib.machinery
    import importlib.util
    import sys as _sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "bin", "backfill-decisions")
    spec = importlib.util.spec_from_loader(
        "backfill_decisions_cli", importlib.machinery.SourceFileLoader(
            "backfill_decisions_cli", path))
    mod = importlib.util.module_from_spec(spec)
    _sys.modules["backfill_decisions_cli"] = mod
    spec.loader.exec_module(mod)
    return mod


def _dryrun_tmp_leftovers():
    return set(glob.glob(os.path.join(tempfile.gettempdir(), "backfill-dryrun-*")))


def test_dry_run_copy_cleans_up_on_backup_failure(tmp_path):
    """`backup()` 이 실패하면 임시 사본이 디스크에 남으면 안 된다(Fix round 1,
    독립 리뷰 Important 1). 이전엔 `_dry_run_copy` 가 예외를 던지면 호출자의
    `try/finally _cleanup` 이 시작도 못 해(대입문이 try 밖에 있었다) 사본이
    남았다. C 확장 타입(`sqlite3.Connection`)은 monkeypatch 로 메서드를 못
    갈아 끼우므로, 진짜 sqlite3 실패(파일이 DB 형식이 아님)로 재현한다 —
    `backup()` 은 대상을 실제로 읽어야 해 이 시점에야 터진다(connect 자체는
    lazy 라 안 터진다)."""
    cli = _load_backfill_cli()
    bad_db = tmp_path / "not-a-db.db"
    bad_db.write_bytes(b"not a sqlite file at all")
    before = _dryrun_tmp_leftovers()
    with pytest.raises(sqlite3.DatabaseError):
        cli._dry_run_copy(str(bad_db))
    after = _dryrun_tmp_leftovers()
    assert after == before


def test_dry_run_cli_prints_stats_and_leaves_no_copy(tmp_path, monkeypatch, capsys):
    """`--dry-run` 은 다섯 통계를 찍고, 임시 사본을 안 남기고, 원본을 안
    건드린다(Fix round 1 회귀 방지 — happy path)."""
    cli = _load_backfill_cli()
    src_path = str(tmp_path / "src.db")
    conn = tracker.connect(src_path)
    iid = _issue(conn)
    tracker.add_log(conn, iid, REAL_A)
    before_logs = [tuple(r) for r in
                   conn.execute("SELECT * FROM issue_log ORDER BY id")]
    conn.close()

    monkeypatch.setattr(tracker, "DB_PATH", src_path)
    before = _dryrun_tmp_leftovers()
    rc = cli.main(["backfill-decisions", "--dry-run"])
    after = _dryrun_tmp_leftovers()
    out = capsys.readouterr().out

    assert rc == 0
    for k in ("created", "open", "expired", "answered", "carried"):
        assert f"{k}:" in out
    assert after == before          # 임시 사본이 안 남았다

    conn = tracker.connect(src_path)
    after_logs = [tuple(r) for r in
                  conn.execute("SELECT * FROM issue_log ORDER BY id")]
    n_decisions = conn.execute(
        "SELECT COUNT(*) c FROM issue_decision").fetchone()["c"]
    conn.close()
    assert after_logs == before_logs      # 원본 로그가 안 바뀌었다
    assert n_decisions == 0               # backfill 은 사본에만 썼다 — 원본엔 결정 행 0


def test_backfill_preserves_a_users_answer_that_races_the_answer_step(conn, monkeypatch):
    """휴리스틱 답변 확정 단계 사이 사람이 먼저 답하면 그 답을 덮으면 안
    된다(Fix round 1, R23-2 — R19/R22 급 경합). `issues.decision_from_log`
    를 감싸 행이 만들어진 직후 사람이 답을 단 것처럼 흉내 낸다 — 실제
    라이브에서는 백필이 수백 건을 훑는 동안 콘솔에서 사람이 답할 창이
    실재한다."""
    import decisions as dmod
    import issues
    iid = _issue(conn)
    tracker.add_log(conn, iid, REAL_A)
    # 휴리스틱이 '답변됨'으로 보게 만드는 후속 로그 — 이게 없으면 애초에
    # answer_decision 호출 자체가 안 걸려 경합을 못 잰다.
    tracker.add_log(conn, iid, "처리방향: 1번으로 가자")

    real = issues.decision_from_log

    def racer(c, i, lid, text):
        did = real(c, i, lid, text)
        if did is not None:
            tracker.answer_decision(c, did, answer="사람 답", by="user")
        return did

    monkeypatch.setattr(issues, "decision_from_log", racer)
    stats = dmod.backfill(conn)

    row = tracker.decisions(conn, iid)[0]
    assert row["answer"] == "사람 답"
    assert row["answered_by"] == "user"
    assert stats["answered"] == 0   # 백필의 성과가 아니다 — 사람이 이겼다
    assert stats["open"] == 1       # open 버킷으로 센다(위 backfill docstring)


def test_backfill_preserves_a_users_answer_that_races_the_expire_step(conn, monkeypatch):
    """만료 확정 단계에서도 같은 경합 방어가 걸려야 한다 — 휴리스틱은 못
    잡고(후속 로그가 없다) 이슈가 닫혀 있어 3단(만료)까지 가는 행에, 그
    직전 사람이 직접 답을 다는 경우."""
    import decisions as dmod
    import issues
    iid = _issue(conn, "닫힌 이슈", state="done")
    tracker.add_log(conn, iid, REAL_A)

    real = issues.decision_from_log

    def racer(c, i, lid, text):
        did = real(c, i, lid, text)
        if did is not None:
            tracker.answer_decision(c, did, answer="사람 답", by="user")
        return did

    monkeypatch.setattr(issues, "decision_from_log", racer)
    stats = dmod.backfill(conn)

    row = tracker.decisions(conn, iid)[0]
    assert row["answer"] == "사람 답"
    assert row["answered_by"] == "user"
    assert stats["expired"] == 0
    assert stats["open"] == 1


def test_session_decided_출처가_등록돼_있다():
    """`session` 과 갈린 값이어야 한다 — 그건 사용자 답의 대리기록이라 정반대다."""
    import decisions
    assert decisions.ANSWER_SOURCES["session-decided"] == "session-decided"
    assert decisions.ANSWER_SOURCES["session"] == "user-via-session"


def test_session_decided_로_답해도_KeyError_가_안_난다(tmp_path, monkeypatch):
    """`src` 딕셔너리는 `{...}[by]` 직접 인덱싱이다 — 값이 없으면 500 으로 터진다."""
    import decisions
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(tmp_path / "t.db"))
    import importlib
    import tracker
    importlib.reload(tracker)
    conn = tracker.connect()
    iid = tracker.create(conn, "결정이 붙을 이슈", size="M")
    did = tracker.add_decision(conn, iid, title="어느 길로", body="",
                               options=["이쪽", "저쪽"])
    conn.close()
    code, err, loc = decisions.handle_answer(
        did, {"opt": ["1"], "via": ["session-decided"]})
    assert code == 200, err
    conn = tracker.connect()
    row = tracker.get_decision(conn, did)
    logs = [r["text"] for r in tracker.logs(conn, iid)]
    conn.close()
    assert row["answered_by"] == "session-decided"
    assert any("세션이 스스로 정했다" in t for t in logs)


# ── 최근 등록이 위 (이슈 #477 1항) ──────────────────────────────────────

def _set_created(conn, did, at):
    conn.execute("UPDATE issue_decision SET created=? WHERE id=?", (at, did))
    conn.commit()


def test_결정_목록은_최근_등록한_이슈_묶음이_위에_선다(conn):
    """묶음 정렬 키는 **이슈 id 가 아니라 그 묶음의 최근 등록 시각**이다.

    id 로 세우면 오래된 이슈에 오늘 달린 결정이 화면 바닥으로 내려간다 —
    사람이 답할 게 생긴 곳이 정확히 거기인데."""
    import decisions as dmod
    old_i = _issue(conn, "먼저 열린 이슈")
    new_i = _issue(conn, "나중에 열린 이슈")
    a = tracker.add_decision(conn, old_i, title="오늘 달린 질문", body="b")
    b = tracker.add_decision(conn, new_i, title="어제 달린 질문", body="b")
    _set_created(conn, a, "2026-09-12T10:00:00")
    _set_created(conn, b, "2026-09-11T10:00:00")
    html = dmod.render_page("tok", {})
    # **제목 문자열로 재지 않는다** — 콘솔 껍데기의 「새 이슈」 버튼처럼 화면
    # 크롬에 같은 글자가 이미 있어서, 제목으로 index 를 재면 카드가 아니라
    # 버튼 위치를 재고 통과·실패가 뒤집힌다(이 테스트가 실제로 그랬다).
    # 목록 줄의 주소는 이슈당 한 번뿐이라 흔들릴 자리가 없다(열림 보기는 목록만 — 이슈 #2403, 정렬은 그대로).
    old_at = html.index(f'href="/issues/{old_i}/talk#dec"')
    new_at = html.index(f'href="/issues/{new_i}/talk#dec"')
    assert old_at < new_at, "id 가 작아도 최근 등록 묶음이 위여야 한다"


def test_한_이슈_안에서도_최근_결정이_위에_선다(conn):
    import decisions as dmod
    iid = _issue(conn, "묶음 안 정렬")
    a = tracker.add_decision(conn, iid, title="먼저 물은 것", body="b")
    b = tracker.add_decision(conn, iid, title="나중에 물은 것", body="b")
    _set_created(conn, a, "2026-09-12T09:00:00")
    _set_created(conn, b, "2026-09-12T18:00:00")
    # 결정 행이 서는 「전체」 보기(열림 보기는 이슈마다 한 줄 — 이슈 #2403)
    html = dmod.render_page("tok", {"f": ["all"]})
    assert html.index("나중에 물은 것") < html.index("먼저 물은 것")


def test_저장_계층의_오름차순_계약은_그대로다(conn):
    """`tracker.decisions` 를 뒤집지 않았다는 확인 — 만료 스윕·백필·CLI 가
    "seq 오름차순 = 등록 순서" 를 전제로 돈다. 화면만 뒤집는다."""
    iid = _issue(conn)
    tracker.add_decision(conn, iid, title="1", body="b")
    tracker.add_decision(conn, iid, title="2", body="b")
    assert [r["seq"] for r in tracker.decisions(conn, iid)] == [1, 2]


def test_되돌림_구역은_최근_확정이_위에_선다(conn):
    """여기 키는 등록이 아니라 **확정 시각**이다 — 고르는 기준이 "언제
    자동으로 확정됐나" 라서."""
    import decisions as dmod
    iid = _issue(conn)
    a = tracker.add_decision(conn, iid, title="먼저 확정된 것", body="b",
                             options=["가", "나"], default_opt=1)
    b = tracker.add_decision(conn, iid, title="나중에 확정된 것", body="b",
                             options=["가", "나"], default_opt=1)
    now = datetime.datetime.now()
    tracker.answer_decision(conn, a, answer="1) 가", answer_opt=1,
                            by="default-auto",
                            at=(now - datetime.timedelta(hours=5)
                                ).strftime("%Y-%m-%dT%H:%M:%S"))
    tracker.answer_decision(conn, b, answer="1) 가", answer_opt=1,
                            by="default-auto",
                            at=now.strftime("%Y-%m-%dT%H:%M:%S"))
    html = dmod.render_page("tok", {"f": ["revert"]})
    assert html.index("나중에 확정된 것") < html.index("먼저 확정된 것")


def test_add_decision_appends_status_quo_option(conn):
    """설계 §4 ① — 「현 상태 유지」는 선택지 끝에 항상 붙는다."""
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    opts = tracker.decision_options(tracker.get_decision(conn, did))
    assert opts == ["가", "나", tracker.STATUS_QUO_LABEL]


def test_add_decision_leaves_default_opt_untouched(conn):
    """`default_opt` 는 자동확정용 값이자 **에스컬레이션 스위치**다 —
    `_decision_blocks_launch` 의 조건 ②가 「없다」이고, 없어야 기한 뒤 자동 발사를
    막아 사람에게 넘긴다. 전부에 박으면 그 경로가 꺼진다."""
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    assert tracker.get_decision(conn, did)["default_opt"] in (None, 0)


def test_add_decision_keeps_explicit_default(conn):
    """등록자가 번호를 줬으면 그대로 둔다."""
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"], default_opt=1)
    row = tracker.get_decision(conn, did)
    assert row["default_opt"] == 1
    assert tracker.decision_options(row)[-1] == tracker.STATUS_QUO_LABEL


def test_add_decision_does_not_duplicate_status_quo(conn):
    """이월은 부모 선택지를 그대로 넘긴다(`issues._carry_decisions`) —
    부모에 이미 붙은 라벨이 자식에서 두 번 붙으면 안 된다. 마이그레이션이
    만든 변형 라벨(「현 상태 유지 — …」)도 같은 계열로 본다."""
    iid = _issue(conn)
    carried = tracker.add_decision(
        conn, iid, title="이월본", body="b",
        options=["가", f"{tracker.STATUS_QUO_PREFIX} — 셋 다 현 상태 유지"],
        default_opt=2)
    opts = tracker.decision_options(tracker.get_decision(conn, carried))
    assert len(opts) == 2
    assert sum(o.startswith(tracker.STATUS_QUO_PREFIX) for o in opts) == 1


def test_migrate_status_quo_promotes_prose_default(conn):
    """설계 §4 ① — 산문 기본값을 라벨에 병기해 선택지로 올린다.
    의미를 잃지 않으면서 `confirm_default` 의 번호 가드를 통과한다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"], default_opt=1)
    # 산문 기본값만 있고 번호는 빈 옛 행의 모양으로 되돌린다
    conn.execute("UPDATE issue_decision SET options=?, default_opt=NULL,"
                 " default_note=? WHERE id=?",
                 (json.dumps(["가", "나"], ensure_ascii=False),
                  "셋 다 현 상태 유지", did))
    conn.commit()

    assert dmod.migrate_status_quo_defaults(conn, [did]) == 1
    row = tracker.get_decision(conn, did)
    opts = tracker.decision_options(row)
    assert opts[-1] == f"{tracker.STATUS_QUO_PREFIX} — 셋 다 현 상태 유지"
    assert row["default_opt"] == 3


def test_migrate_status_quo_is_idempotent(conn):
    """두 번 돌려도 선택지가 두 번 붙지 않는다. 산문을 공집합이 아닌 값으로
    두어야 prefix 가드가 정말 동작하는지 테스트할 수 있다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가"], default_opt=1)
    conn.execute("UPDATE issue_decision SET options=?, default_opt=NULL,"
                 " default_note=? WHERE id=?",
                 (json.dumps(["가"], ensure_ascii=False), "다음 판으로 미룬다", did))
    conn.commit()

    assert dmod.migrate_status_quo_defaults(conn, [did]) == 1
    row = tracker.get_decision(conn, did)
    assert row["default_opt"] == 2
    assert dmod.migrate_status_quo_defaults(conn, [did]) == 0
    assert len(tracker.decision_options(tracker.get_decision(conn, did))) == 2


def test_migrate_status_quo_handles_zero_options(conn):
    """실제 운영 대상 중 하나(d142)가 빈 선택지로 시작한다. 마이그레이션 후
    유일한 선택지가 그 도메인의 기본값이어야 하고, default_opt 는 1 을 가리켜야 한다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="t", body="b", options=[])
    # 빈 선택지 행의 모양으로 되돌린다
    conn.execute("UPDATE issue_decision SET options=?, default_opt=NULL,"
                 " default_note=? WHERE id=?",
                 (json.dumps([], ensure_ascii=False), "확정 전에는 티켓을 안 만든다", did))
    conn.commit()

    assert dmod.migrate_status_quo_defaults(conn, [did]) == 1
    row = tracker.get_decision(conn, did)
    opts = tracker.decision_options(row)
    assert len(opts) == 1
    assert opts[0] == f"{tracker.STATUS_QUO_PREFIX} — 확정 전에는 티켓을 안 만든다"
    assert row["default_opt"] == 1


# 이슈 #1733 — 묶음 물음 이름 속 낱말 「기본값」. 넓은 기본값 규칙이 `2) 상속 스위치 기본값:` 에서 먼저 걸려 글을 거기서
# 자르면, 검사는 「묶음으로 읽히지 않는다」 류로 거절하고 원인(이름 속 낱말)은 짚지 못한다(#1728 1회차 실측).
_NAME_HAS_DEFAULT = (
    "[결정 필요] 팝업 화면 설계서 승인 — 메뉴에 없는 팝업 화면 설계서를 다 썼고 계획으로 넘어가기 전에 승인받는다"
    " — 1) 승인: 이대로 승인 — 계획으로 넘어간다 (권장) / 고칠 곳을 적는다 — 덧붙일 글대로 고치고 다시 묻는다"
    " · 2) 상속 스위치 기본값: 꺼짐 — 새 팝업은 부모 권한을 물려받지 않는다 (권장)"
    " / 켜짐 — 새 팝업이 부모 권한을 그대로 물려받는다 · 기본값(답 없으면): 없음 — 기다린다")


def test_bundle_question_name_containing_default_word():
    import decisions
    d = tracker.parse_decision(_NAME_HAS_DEFAULT)
    assert d["default_note"] == "없음 — 기다린다" and d["default_opt"] is None
    assert decisions.lint_decision(_NAME_HAS_DEFAULT) == []
    row = {"body": _NAME_HAS_DEFAULT, "title": d["title"], "default_note": d["default_note"],
           "options": json.dumps(d["options"], ensure_ascii=False), "default_opt": None}
    b = decisions.parse_bundle(row)
    assert [s["label"] for s in b["subs"]] == ["승인", "상속 스위치 기본값"]
    assert [len(s["opts"]) for s in b["subs"]] == [2, 2]


def test_default_clause_without_separator_still_falls_back():
    """구분자 뒤 꼴이 없으면 옛 넓은 규칙으로 간다 — 라이브 1152.1 꼴(`셋의 기본값(답 없으면):`)이 메모를 잃지 않는다."""
    d = tracker.parse_decision("[결정 필요] 묶음 — 1) 가 2) 나 · 열린 결정 셋의 기본값(답 없으면): 둘 다 그대로")
    assert d["default_note"] == "둘 다 그대로"


def test_decisions_has_row_find_bar_and_row_attrs(conn):
    """필터 칸(#20485 6-1, 판단 56) — 칩 줄 끝 칸, 칩 `data-keepq`, 목록 뿌리, 행 속성, 보기마다 같은 칸."""
    import decisions as dmod
    import re as _re
    iid = _issue(conn, "결정 이슈 <i>")
    did = tracker.add_decision(conn, iid, title="첫 질문", body="b", options=["가", "나"], default_opt=1)
    tracker.add_decision(conn, iid, title="둘째 질문", body="b", options=["다", "라"])
    html = dmod.render_page("tok", {"q": ["첫"]})
    chips = html[html.index('<div class="chips" data-dl-tools data-viewbar data-app-name-room>'):html.index('<div data-wd-rows>')]
    assert 'placeholder="이슈 번호·물음 필터"' in chips and 'data-unit="결정"' in chips and 'value="첫"' in chips
    assert chips.count("data-keepq") == len(dmod._FILTERS) and 'data-fk="find"' in html
    assert 'data-wd-total-all="1"' in chips
    m = _re.search(r'<a class="row dl-row"[^>]*data-title="([^"]*)" data-ids="(\d+)" data-at="(\d+)"', html)
    assert m and m.group(1) == f"첫 질문 #{iid} 결정 이슈 &lt;i&gt;"
    assert m.group(2) == str(iid) and m.group(3) == str(did)
    assert html.index('<div data-wd-rows>') < html.index("dl-row") < html.index("data-wd-fzero")
    for f in ("all", "expired", "revert"):
        h = dmod.render_page("tok", {"f": [f]})
        assert 'data-wd-fbox' in h and ('<div data-wd-rows data-wd-paged>' if f == "all" else '<div data-wd-rows>') in h
    # 기록 보기는 이슈 묶음 카드 하나가 한 건이다
    allh = dmod.render_page("tok", {"f": ["all"]})
    c = _re.search(r'<div class="card dz" data-iid="%d" data-title="([^"]*)" data-ids="%d" data-at="g%d"' % (iid, iid, iid), allh)
    assert c and c.group(1).startswith(f"#{iid} 결정 이슈 &lt;i&gt;") and "첫 질문" in c.group(1) and "둘째 질문" in c.group(1)


def test_decisions_zero_line_stays_hidden_when_opened_with_q(conn):
    """서버는 q 로 거르지 않는다 — `?q=` 로 열어도 0건 줄은 숨은 채다(스크립트가 거른 뒤에 편다)."""
    import decisions as dmod
    iid = _issue(conn, "결정 이슈")
    tracker.add_decision(conn, iid, title="첫 질문", body="b", options=["가", "나"], default_opt=1)
    h = dmod.render_page("tok", {"q": ["없는글"]})
    z = h[h.index("data-wd-fzero"):][:200]
    assert " hidden>" in z and "에 맞는" not in z and 'value="없는글"' in h


def _many_issues(conn, n, *, state="answered"):
    """이슈 n개에 답한 결정 하나씩 — 등록 시각이 차례대로라 뒤에 만든 것이 최근이다. [(이슈, 결정)]"""
    out = []
    for i in range(n):
        iid = _issue(conn, f"묶음 {i:03d}")
        did = tracker.add_decision(conn, iid, title=f"물음 {i:03d}", body="b", options=["가", "나"], default_opt=1)
        conn.execute("UPDATE issue_decision SET created=?, state=?, answer='1) 가', answered_by='user' WHERE id=?",
                     (f"2026-12-01T{i // 60:02d}:{i % 60:02d}:00", state, did))
        out.append((iid, did))
    conn.commit()
    return out


def _cards_of(html):
    import re as _re
    return [int(i) for i in _re.findall(r'<div class="card dz" data-iid="(\d+)"', html)]


def test_all_view_draws_one_page_of_issues(conn, monkeypatch):
    """「전체」 보기는 최근 이슈부터 한 쪽만 짓는다(이슈 #20589) — 나머지는 HTML 에 없고, 쪽 줄이 이전·다음을 잇는다."""
    import decisions as dmod
    monkeypatch.setattr(dmod, "ALL_PAGE", 5)
    seed = _many_issues(conn, 12)
    newest = [iid for iid, _d in reversed(seed)]
    p1 = dmod.render_page("tok", {"f": ["all"]})
    assert _cards_of(p1) == newest[:5]
    assert 'data-wd-total="12" data-q=""' in p1 and 'data-wd-total-all="12"' in p1
    assert 'href="/decisions?f=all&amp;page=2" rel="next"' in p1 and 'rel="prev"' not in p1 and "1–5" in p1
    p2 = dmod.render_page("tok", {"f": ["all"], "page": ["2"]})
    assert _cards_of(p2) == newest[5:10]
    assert 'href="/decisions?f=all" rel="prev"' in p2 and 'href="/decisions?f=all&amp;page=3" rel="next"' in p2
    p3 = dmod.render_page("tok", {"f": ["all"], "page": ["99"]})          # 범위 밖은 끝 쪽
    assert _cards_of(p3) == newest[10:] and 'rel="next"' not in p3
    assert _cards_of(dmod.render_page("tok", {"f": ["all"], "page": ["x"]})) == newest[:5]


def test_all_view_opens_the_page_of_the_linked_decision(conn, monkeypatch):
    """알림 링크 `&d=<id>` 의 행은 첫 장에 있다 — 쪽 번호가 있거나 글을 쳤으면 주소에 남은 `d` 가 쪽을 옮기지 않는다."""
    import decisions as dmod
    monkeypatch.setattr(dmod, "ALL_PAGE", 5)
    seed = _many_issues(conn, 12)
    iid, did = seed[0]                                                    # 가장 오래된 것 = 끝 쪽
    h = dmod.render_page("tok", {"f": ["all"], "d": [str(did)]})
    assert iid in _cards_of(h) and f'id="d{did}" tabindex="-1" autofocus' in h and h.count(" autofocus") == 1
    assert "11–12" in h and "&amp;d=" not in h[h.index("pgl"):]            # 쪽 줄은 초점을 잇지 않는다
    assert iid not in _cards_of(dmod.render_page("tok", {"f": ["all"], "d": [str(did)], "page": ["1"]}))
    q = dmod.render_page("tok", {"f": ["all"], "d": [str(did)], "q": ["물음"]})
    assert _cards_of(q) == [i for i, _d in reversed(seed)][:5]
    assert _cards_of(dmod.render_page("tok", {"f": ["all"], "d": ["99999"]})) == [i for i, _d in reversed(seed)][:5]


def test_all_view_filter_covers_every_page(conn, monkeypatch):
    """필터 칸은 목록 전체를 거른다 — 첫 쪽에 없는 이슈도 번호·물음으로 걸리고, 쪽 줄이 글을 잇는다."""
    import decisions as dmod
    monkeypatch.setattr(dmod, "ALL_PAGE", 5)
    seed = _many_issues(conn, 12)
    old = seed[0][0]
    by_title = dmod.render_page("tok", {"f": ["all"], "q": [" 물음 000 "]})
    assert _cards_of(by_title) == [old] and 'data-wd-total="1" data-q="물음 000"' in by_title
    assert 'data-wd-total-all="12"' in by_title and 'rel="next"' not in by_title
    assert old in _cards_of(dmod.render_page("tok", {"f": ["all"], "q": [f"#{old}"]}))
    many = dmod.render_page("tok", {"f": ["all"], "q": ["물음 0"]})
    assert 'href="/decisions?f=all&amp;q=%EB%AC%BC%EC%9D%8C%200&amp;page=2" rel="next"' in many
    zero = dmod.render_page("tok", {"f": ["all"], "q": ["없는<b>글"]})
    root = zero[zero.index("<div data-wd-rows data-wd-paged>"):]
    assert 'data-wd-total="0" data-q="없는&lt;b&gt;글"' in root and "「없는&lt;b&gt;글」에 맞는 결정이 없다" in root
    assert "대기 중인 결정 없음" not in zero and "맞는 것 0건" in root and zero.count("data-wd-fzero") == by_title.count("data-wd-fzero")


def test_all_view_reads_details_for_the_shown_page_only(conn, monkeypatch):
    """답 그림·함께 남긴 글·이월 주소는 그 쪽 행만 읽는다 — 다시 전부 읽으면 여는 데 걸리는 시간이 돌아온다."""
    import decisions as dmod
    monkeypatch.setattr(dmod, "ALL_PAGE", 5)
    _many_issues(conn, 12)
    seen = {}
    for name in ("gone_map", "context_lines"):
        real = getattr(dmod, name)
        monkeypatch.setattr(dmod, name, lambda c, rs, _n=name, _r=real: (seen.__setitem__(_n, len(rs)), _r(c, rs))[1])
    dmod.render_page("tok", {"f": ["all"]})
    assert seen["gone_map"] == 5 and seen["context_lines"] <= 5


def test_decisions_revert_row_has_find_attrs(conn):
    import decisions as dmod
    iid = _issue(conn, "되돌림 이슈")
    did = tracker.add_decision(conn, iid, title="자동 질문", body="b", options=["가", "나"], default_opt=1)
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="default-auto")
    h = dmod.render_page("tok", {"f": ["revert"]})
    assert f'data-ids="{iid}" data-at="{did}"' in h and "자동 질문" in h.split('data-title="')[1].split('"')[0]


# ── 「답 고치기」(이슈 #20683) — 7일 안의 답은 앞 보기와 글을 들고 다시 연다

def _aged(conn, did, days):
    at = (datetime.datetime.now() - datetime.timedelta(days=days)).isoformat(timespec="seconds")
    conn.execute("UPDATE issue_decision SET answered_at=? WHERE id=?", (at, did))
    conn.commit()


def test_prev_pick_opt_bundle_free(conn):
    import decisions as dmod
    iid = _issue(conn)

    def answered(body, options, form, files=()):
        did = tracker.add_decision(conn, iid, title="물음", body=body, options=options)
        code, why, _loc = dmod.handle_answer(did, form, files)
        assert code == 200, why
        return dmod.prev_pick(tracker.get_decision(conn, did))

    one = ["가", "나", tracker.STATUS_QUO_LABEL]
    png = [{"filename": "a.png", "data": b"\x89PNG\r\n\x1a\n" + b"0" * 32}]
    assert answered("b", one, {"opt": "2"}) == {"sel": {"opt": "2"}, "text": ""}
    assert answered("b", one, {"opt": "1", "text": "덧붙인 글"}) == {"sel": {"opt": "1"}, "text": "덧붙인 글"}
    assert answered("b", one, {"opt": "3", "sq": "1"}) == {"sel": {"sq": "3"}, "text": ""}
    assert answered("b", one, {"text": "보기 대신 이 글"}) == {"sel": None, "text": "보기 대신 이 글"}
    assert answered("b", one, {"opt": "2"}, png) == {"sel": {"opt": "2"}, "text": ""}
    assert answered("b", one, {"text": "글과 그림"}, png) == {"sel": None, "text": "글과 그림"}
    assert answered("b", one, {}, png) == {"sel": None, "text": ""}                 # 파일만 — 서버가 넣은 글은 사람 글이 아니다
    def bundle(form):
        import issues
        line = f"{tracker.DECISION_PREFIX} 옮길 때 — 1) 언제: A 밤에 / B 낮에 · 2) 누가: A 세션이 / B 사람이"
        did = issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, line), line)
        conn.commit()
        code, why, _loc = dmod.handle_answer(did, form)
        assert code == 200, why
        return dmod.prev_pick(tracker.get_decision(conn, did))

    assert bundle({"b0": "0", "b1": "1"}) == {"sel": {"b0": "0", "b1": "1"}, "text": ""}
    assert bundle({"b0": "1", "b1": "0", "note": "여기만 고쳐"}) == {"sel": {"b0": "1", "b1": "0"}, "text": "여기만 고쳐"}
    assert bundle({"text": "1) 언제: 둘 다"}) == {"sel": None, "text": "1) 언제: 둘 다"}
    # 제안대로 보낸 답 — 서버가 적은 꼴 그대로 읽는다
    did = tracker.add_decision(conn, iid, title="제안", body="b", options=["가", "나"], default_opt=2)
    code, _obj, _loc = dmod.handle_accept_proposals(iid, {"d": [f"{did}:2"]})
    assert code == 200
    assert dmod.prev_pick(tracker.get_decision(conn, did)) == {"sel": {"opt": "2"}, "text": ""}
    # 저장된 글에서 보기를 못 읽으면 글 전부를 둔다
    did = tracker.add_decision(conn, iid, title="옛", body="b", options=["가", "나"])
    tracker.answer_decision(conn, did, answer="옮겨 적은 답", answer_opt=9, by="user")
    assert dmod.prev_pick(tracker.get_decision(conn, did)) == {"sel": None, "text": "옮겨 적은 답"}


def _talk_html(conn, iid):
    import talkview
    code, html = talkview.render_flow(conn, iid, sid="", token="t", agents={}, registry=[])
    assert code == 200
    return html


def test_fix_button_places(conn, monkeypatch):
    import decisions as dmod
    iid = _issue(conn)
    ids = [tracker.add_decision(conn, iid, title=f"물음 {n}", body="b", options=["가", "나"]) for n in ("하나", "둘", "셋")]
    dmod.handle_answer(ids[0], {"opt": "1"})                            # 보기만 — 대화 「결정 답함」 줄
    dmod.handle_answer(ids[1], {"opt": "2", "text": "내 글"})            # 글 — 내 말풍선
    dmod.handle_answer(ids[2], {"opt": "1"})
    _aged(conn, ids[2], 8)

    def forms(html):
        return {i for i in ids if f"/decisions/{i}/reopen" in html}

    page = dmod.render_page("tok", {"f": ["all"]})
    talk = _talk_html(conn, iid)
    assert forms(page) == {ids[0], ids[1]} == forms(talk)
    assert page.count(">답 고치기</button>") == 2 and talk.count(">답 고치기</button>") == 2
    assert f'/decisions/{ids[2]}/reopen' not in dmod.render_page("tok", {"f": ["revert"]})

    # 승인으로 적힌 답은 확인 글이 내려가는 요청을 말한다, 파일이 있던 답은 파일이 다시 오지 않는다고 말한다
    assert dmod.FIX_NOTE_OK not in page and dmod.FIX_NOTE_FILES not in page
    conn.execute("INSERT INTO launch_ok(did, issue_id, kind, at) VALUES(?,?,?,?)", (ids[0], iid, "merge", "2026-12-24T00:00:00"))
    conn.execute("UPDATE issue_decision SET answer=answer || ? WHERE id=?",
                 (dmod.answer_files_suffix([], [("a.txt", 1, "/x/a.txt")]), ids[1]))
    conn.commit()
    page = dmod.render_page("tok", {"f": ["all"]})
    assert f'data-note="{dmod.FIX_NOTE} {dmod.FIX_NOTE_OK}"' in page
    assert f'data-note="{dmod.FIX_NOTE} {dmod.FIX_NOTE_FILES}"' in page

    def fix(did):
        return {"fix": [tracker.get_decision(conn, did)["answered_at"]]}

    # 팀 서버에 간 결정 — 단추도 없고 POST 도 거절
    with monkeypatch.context() as m:        # `undo()` 는 `conn` 의 DB 자리까지 되돌린다
        m.setattr(tracker, "team_lock_check", lambda c, i: (lambda table="issue", row_id=None: True))
        assert forms(dmod.render_page("tok", {"f": ["all"]})) == set() == forms(_talk_html(conn, iid))
        for form in ({}, fix(ids[0])):
            assert dmod.handle_reopen(ids[0], form)[0] == 400

    # 「답 고치기」 폼에서 온 요청만 7일과 닫힌 이슈를 가린다
    code, why, _loc = dmod.handle_reopen(ids[2], fix(ids[2]))
    assert code == 409 and "7일" in why
    tracker.update(conn, iid, state="done")
    assert forms(dmod.render_page("tok", {"f": ["all"]})) == set() == forms(_talk_html(conn, iid))
    code, why, _loc = dmod.handle_reopen(ids[0], fix(ids[0]))
    assert code == 409 and "닫혀" in why
    assert [tracker.get_decision(conn, i)["state"] for i in ids] == ["answered"] * 3


def test_plain_reopen_ignores_issue_state_and_age(conn):
    """되돌림 구역의 「되돌림」과 `issue-answer --reopen` 은 닫힌 이슈와 7일 지난 답도 연다 — 자동 확정은 대부분 닫힌 이슈에 남고, 그것을 사람이
    뒤집는 길이 여기뿐이다. 「답 고치기」의 거절이 이 길을 막지 않는다."""
    import decisions as dmod
    iid = _issue(conn)
    shut, old = (tracker.add_decision(conn, iid, title=t, body="b", options=["가", "나"], default_opt=1) for t in ("자동", "오래된"))
    for did, by in ((shut, "default-auto"), (old, "user")):
        tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by=by)
    _aged(conn, old, 30)
    tracker.update(conn, iid, state="done")
    assert f"/decisions/{shut}/reopen" in dmod.render_page("tok", {"f": ["revert"]})
    for did in (shut, old):
        assert dmod.handle_reopen(did, {})[0] == 200
        assert tracker.get_decision(conn, did)["state"] == "open"


def test_stale_fix_form_changes_nothing(conn):
    """묵은 화면의 「답 고치기」 — 이미 열려 있으면 리다이렉트 없는 200(스크립트가 초안을 두고 카드로 간다), 그새 다른 답이 났으면 409 다."""
    import decisions as dmod
    iid = _issue(conn)
    did = tracker.add_decision(conn, iid, title="물음", body="b", options=["가", "나"])
    dmod.handle_answer(did, {"opt": "1"})
    _aged(conn, did, 1)
    form = {"fix": [tracker.get_decision(conn, did)["answered_at"]]}
    assert dmod.handle_reopen(did, form)[0] == 200
    n = len(tracker.logs(conn, iid))
    code, why, loc = dmod.handle_reopen(did, form)
    assert (code, loc) == (200, None) and "열려" in why and len(tracker.logs(conn, iid)) == n
    dmod.handle_answer(did, {"opt": "2"})
    code, why, loc = dmod.handle_reopen(did, form)
    assert (code, loc) == (409, None) and "바뀌" in why
    assert tracker.get_decision(conn, did)["answer_opt"] == 2


def test_fix_form_fills_only_what_a_person_answered(conn):
    """세션이 정한 답과 기본값 적용은 단추만 두고 고른 것을 싣지 않는다 — 사람이 고른 적 없는 보기가 「이어 쓰는 중」으로 서지 않게."""
    import html

    import decisions as dmod
    iid = _issue(conn)
    for by in ("user", "user-via-session", *tracker.UNPICKED_BY):
        did = tracker.add_decision(conn, iid, title=by, body="b", options=["가", "나"])
        tracker.answer_decision(conn, did, answer="2) 나", answer_opt=2, by=by)
        form = dmod.fix_form("tok", tracker.get_decision(conn, did), "글")
        assert (json.loads(html.unescape(form.split('data-pick="')[1].split('"')[0])) is None) == (by in tracker.UNPICKED_BY), by
        assert ">답 고치기</button>" in form


def test_prev_pick_keeps_the_words_when_two_picks_fit(conn):
    """열쇠 없는 묶음에서 「가」에 덧붙인 글과 「가 — 나」라는 보기가 같은 글로 저장된다 — 어느 것인지 모르니 보기를 안 읽고 글 전부를 둔다."""
    import decisions as dmod
    b = {"subs": [{"n": 1, "label": "언제", "opts": [{"key": "", "text": t, "rec": False, "note": ""} for t in ("밤", "밤 — 늦게", "낮")]}]}
    row = {"answer": "1) 언제: 밤 — 늦게", "answer_opt": None, "options": None}
    with pytest.MonkeyPatch.context() as m:
        m.setattr(dmod, "parse_bundle", lambda r: b)
        m.setattr(tracker, "decision_options", lambda r: [])
        assert dmod.prev_pick(row) == {"sel": None, "text": "1) 언제: 밤 — 늦게"}
        assert dmod.prev_pick(dict(row, answer="1) 언제: 낮 — 늦게")) == {"sel": {"b0": "2"}, "text": "늦게"}
