import os, sys
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다
import report


def _row(**kw):
    base = {"id": 1, "title": "t", "state": "open", "kind": "normal",
            "requester": "", "promised": None, "due": None, "updated":
            "2026-08-13T09:00:00", "done_at": None, "prio": "normal"}
    base.update(kw)
    return base


def test_four_blocks_and_boundaries():
    rows = [
        _row(id=1, title="끝냄", state="done", done_at="2026-08-08T10:00:00"),
        _row(id=2, title="옛완료", state="done", done_at="2026-08-05T10:00:00"),
        _row(id=3, title="하는중", state="doing", promised="2026-08-15"),
        _row(id=4, title="대기", requester="김책임", due="2026-08-20", kind="dated"),
        _row(id=5, title="막힘", state="hold"),
        _row(id=6, title="정체", updated="2026-07-01T09:00:00"),
    ]
    subject, body = report.build_report(rows, {5: "본부장 회신 대기"}, "2026-08-13")
    assert subject == "주간 업무 현황 (8/13)"
    assert "끝냄" in body and "옛완료" not in body          # 7일 경계
    assert "하는중" in body and "2026-08-15" in body
    assert "김책임" in body and "[4주+]" in body            # 정체 표식
    assert "본부장 회신 대기" in body                        # 막힘 사유


def test_a_reservation_stands_with_the_held_ones_and_says_its_date():
    """기다림 인계는 이제 보류를 안 쓴다(이슈 #20018) — 예약 이슈는 「진행 중」·「대기열」이 아니라 보류가 서던 묶음에 선다."""
    body = ("<!-- 이정표:시작 -->\n## 판 장부\n\n### 판 1/1 — 지켜보기\n크기: M\n상태: 기다림 2026-08-20 — 이레 뒤\n\n"
            "<!-- 이정표:끝 -->\n")
    rows = [_row(id=3, title="하는중", state="doing"), _row(id=5, title="사람이 멈춤", state="hold"),
            _row(id=7, title="날짜를 기다림", state="doing", body=body), _row(id=8, title="열린 예약", body=body)]
    _, text = report.build_report(rows, {7: "마지막 기록"}, "2026-08-13")
    blocks = {b.split("\n")[0]: b for b in text.split("\n\n")}
    assert "#3 " in blocks["## 진행 중"] and "#7 " not in blocks["## 진행 중"]
    assert blocks["## 대기열(순서대로)"].strip().endswith("없음.")
    held = blocks["## 막힘"].strip().split("\n")[1:]
    assert held == ["- [일반] #5 사람이 멈춤", "- [일반] #7 날짜를 기다림 — 예약 08-20 · 마지막 기록",
                    "- [일반] #8 열린 예약 — 예약 08-20"]


def test_empty_blocks_say_none():
    subject, body = report.build_report([], {}, "2026-08-13")
    assert body.count("없음.") == 4


def test_queue_sort_kind_beats_id_and_due():
    """대기열 정렬은 kind 우선(KIND_ORDER) — id·마감이 반대로 걸려도 kind 가
    이겨야 한다.

    옛 assert(`body.index("대기") < body.index("정체")`)는 "대기"가 블록 제목
    "## 대기열(순서대로)"의 부분 문자열이라 어떤 행보다도 먼저 걸려, 정렬을
    통째로 없애도 통과했다(뮤테이션으로 확인 — fix report 참고). 이 테스트는
    ① 헤더와 겹치지 않는 완전한 행 접두("- [라벨] #id ")로 앵커하고, ② id 는
    작고 마감은 이른 normal 행과 id 는 크고 마감은 늦은 dated 행을 반대로
    배치해 kind 신호를 단독으로 격리한다 — id·마감 순으로만 정렬해도 우연히
    통과할 수 없다."""
    rows = [
        _row(id=2, title="이른마감", kind="normal", due="2026-08-14"),
        _row(id=7, title="늦은마감", kind="dated", due="2026-08-25"),
    ]
    _, body = report.build_report(rows, {}, "2026-08-13")
    idx_dated = body.index("- [기한] #7 ")
    idx_normal = body.index("- [일반] #2 ")
    assert idx_dated < idx_normal


def test_done_boundary_seven_days_ago_included():
    """완료 7일 경계는 포함(>=) — 정확히 7일 전이면 빠지면 안 된다."""
    rows = [_row(id=9, title="정확히7일전", state="done",
                 done_at="2026-08-06T10:00:00")]
    _, body = report.build_report(rows, {}, "2026-08-13")
    assert "정확히7일전" in body
