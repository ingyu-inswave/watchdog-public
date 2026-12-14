"""알림 꼴 하나(이슈 #20415 판 3) — `notifshape` 순수 함수."""
import notifshape as ns

BASE = "https://h"
HEADS = {"ask": "답 필요", "alert": "이상", "result": "결과", "log": "기록"}


def _shape(*a, **kw):
    kw.setdefault("heads", HEADS)
    kw.setdefault("base", BASE)
    return ns.shape(*a, **kw)


def test_shape_issue_title_from_lookup():
    t, b = _shape("ask", "decision", "할 일 · 결정 필요: #20007 [관제소 화면] 검색",
                  "공개 레포 발행이 가끔 실패한다\n둘째 줄", "https://h/decisions?d=20007.3",
                  issue_id=20007, issue_title="[관제소 화면] 검색·필터 꼴")
    assert t == "답 필요 · #20007 [관제소 화면] 검색·필터 꼴"
    assert b == "결정 필요 — 공개 레포 발행이 가끔 실패한다\n→ 결정 카드"


def test_shape_blocked_scrubs_session_id():
    t, b = _shape("ask", "blocked", "세션 막힘: #20018 진단", "c9e2d90d 입력 대기",
                  "https://h/issues/20018", issue_id=20018, issue_title="진단")
    assert t == "답 필요 · #20018 진단"
    assert b == "세션 막힘 — 입력 대기\n→ 이슈"


def test_shape_empty_title_falls_back_to_place_name():
    for title in ("", "🔴", "⛔ "):
        t, b = _shape("ask", "x", title, "내용", "https://h/decisions?d=1")
        assert t == "답 필요 · 결정 카드", title          # 끝이 「답 필요 · 」로 매달리지 않는다
        assert b == "내용\n→ 결정 카드"


def test_shape_given_about_gist_win():
    t, b = _shape("alert", "merge_fail", "이상 · 머지 게이트 빨강 #2294", "긴 본문",
                  "https://h/merge?repo=watchdog", about="머지 게이트 빨강 #2294", gist="전체 시험 1건 실패")
    assert t == "이상 · 머지 게이트 빨강 #2294"
    assert b == "전체 시험 1건 실패\n→ 머지 요청"


def test_shape_given_values_are_kept():
    """호출부가 준 칸은 지우지 않는다 — 내부 id 지우기는 칸 없는 호출부의 그물이다(명령 속 id 는 사람 할 일)."""
    t, b = _shape("alert", "x", "t", "", "https://h/batch", about="세션 c9e2d90d", gist="claude attach a45f1d94")
    assert t == "이상 · 세션 c9e2d90d"
    assert b == "claude attach a45f1d94\n→ 배치"


def test_shape_no_issue_uses_title_as_about():
    t, b = _shape("alert", "batch", "⛔ 배치 실패", "게이트 미리 돌리기: 종료 1\n…", "https://h/batch")
    assert t == "이상 · 배치 실패"
    assert b == "게이트 미리 돌리기: 종료 1\n→ 배치"


def test_shape_issue_without_lookup_uses_number_only():
    t, b = _shape("result", "report", "리포트 도착: #7 뭔가", "", "https://h/issues/7/report/1", issue_id=7)
    assert t == "결과 · #7"
    assert b.endswith("→ 리포트")


def test_shape_empty_gist_is_arrow_only():
    t, b = _shape("log", "other", "그냥 제목", "그냥 제목", "https://h/notifications")
    assert t == "기록 · 그냥 제목"
    assert b == "→ 알림함"


def test_shape_cuts():
    t, b = _shape("alert", "x", "가" * 50, "나" * 70, "")
    assert t == "이상 · " + "가" * 40 + "…"
    assert b.split("\n")[0] == "나" * 60 + "…"
    t, b = _shape("alert", "x", "t", "", "", about="가" * 41, gist="나" * 61)
    assert len(t.split(" · ", 1)[1]) == 41 and len(b.split("\n")[0]) == 61


def test_place_of_table():
    cases = {"/decisions?d=1": "결정 카드", "/perm/ab12": "권한 요청", "/merge?repo=x": "머지 요청",
             "/infra/check": "점검", "/infra": "인프라", "/batch": "배치", "/issues/5/report/200": "리포트",
             "/issues/5/talk": "대화", "/issues/5": "이슈", "/issues": "이슈 목록", "/issues?due=1": "이슈 목록",
             "/notifications#n3": "알림함",
             "/retention": "보존", "/todos": "할 일", "/webpush": "웹 푸시",
             "/team": "팀 연결", "/settings#relay-card": "설정", "/zzz": "관제소"}
    for path, name in cases.items():
        assert ns.place_of(BASE + path, BASE) == name, path
        assert ns.place_of(path, BASE) == name, path        # 상대 경로도 관제소 안
    assert ns.place_of("https://elsewhere.example/x", BASE) == "링크"
    assert ns.place_of("", BASE) == "관제소"


def test_scrub_ids():
    assert ns.scrub("claude attach a45f1d94") == "claude attach"
    assert ns.scrub("수리 세션 17c51089 발사") == "수리 세션 발사"
    assert ns.scrub("n12345 거둠") == "거둠"
    for keep in ("#20018", "2026-12-14", "deadbeefcafe"):
        assert ns.scrub(keep) == keep


def test_strip_lead_matches_old_rule():
    for s in ("🧭 x", "⏸ x", "■ x", "​ x"):
        assert ns.strip_lead(s) == "x"
    assert ns.strip_lead("#2393 내 글") == "#2393 내 글"


def test_issue_title_prefix_cut_only_at_boundary():
    """이슈 제목 앞부분 떼기는 잘린 제목(끝·「…」·구두점)일 때만 — 낱말 가운데서 끊지 않는다."""
    t, b = ns.shape("ask", "decision", "#20018 시안이 나왔다 — 보고 골라 주세요", "", "https://h/issues/20018",
                 issue_id=20018, issue_title="시안 고르기")
    assert b.startswith("시안이 나왔다")
    t, b = ns.shape("ask", "decision", "#20018 시안 고르기 화면… — 골라 주세요", "", "https://h/issues/20018",
                 issue_id=20018, issue_title="시안 고르기 화면 다시 짜기")
    assert b.startswith("골라 주세요")
