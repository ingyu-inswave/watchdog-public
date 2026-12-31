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
             "/meetings": "회의록", "/meetings#rec": "회의록", "/meetings/20261229-150000-a": "회의록", "/meetingsx": "관제소",
             "/retention": "보존", "/todos": "할 일", "/webpush": "웹 푸시",
             "/team": "팀 연결", "/settings#relay-card": "설정", "/update": "업데이트", "/zzz": "관제소",
             "/assist/meet": "지난번 이야기", "/assist/meet/ev1": "지난번 이야기", "/assist/meeting": "관제소"}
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


def test_scrub_keeps_digit_only_eight():
    """숫자만 8자리(날짜 `20261215`)는 사람 글이라 남긴다 — 내부 id 는 a~f 글자가 하나 이상인 8자리다(이슈 #20424)."""
    assert ns.scrub("20261215 밤 배치") == "20261215 밤 배치"
    assert ns.scrub("세션 1234567a 입력 대기") == "세션 입력 대기"
    t, b = _shape("alert", "x", "배치 실패", "20261215 밤 배치가 멈췄다", "https://h/batch")
    assert b == "20261215 밤 배치가 멈췄다\n→ 배치"


def test_issue_ref_skips_report_number():
    """제목 첫 `#N` 이 리포트·머지 요청 번호면 건너뛰고 다음 이슈 `#N` 을 대상으로 삼는다(이슈 #20424)."""
    t, b = _shape("result", "x", "리포트 #2000480 붙임: #20424 알림 꼴 손질", "", "https://h/issues/20424/report/2000480")
    assert t == "결과 · #20424"
    assert ns.issue_ref("머지 요청 #2839 실패") is None
    assert ns.issue_ref("큐 2839(#20223 브랜치)").group(1) == "20223"
    assert ns.issue_ref("결정 #20007.3 답").group(1) == "20007"        # 결정 번호의 앞 수는 이슈다
    assert ns.issue_ref("PR#12 열림") is None
    import notify
    assert notify._first_ref("리포트 #2000480 붙임: #20424 끝") == 20424


def test_shape_multiline_gist_is_one_line():
    """호출부 요지가 여러 줄이어도 본문은 「요지 한 줄 + 갈 곳 줄」 두 줄이다(이슈 #20424)."""
    t, b = _shape("alert", "x", "t", "", "https://h/issues/7", about="예약 글",
                  gist="예약한 글을 못 보냈다 — 연결 끊김\n\n재시도 3회 실패\n")
    assert b == "예약한 글을 못 보냈다 — 연결 끊김 · 재시도 3회 실패\n→ 이슈"


def test_shape_note_reads_issue_title_once():
    """`shape_note` 의 이슈 제목 질의는 `notify._issue_title` 한 곳이고, 제목을 받았으면 질의하지 않는다(이슈 #20424)."""
    import inspect
    import notify

    class Conn:
        def __init__(self):
            self.n = 0

        def execute(self, sql, args=()):
            assert "FROM issue" in sql
            self.n += 1

            class Row:
                def fetchone(self_):
                    return ("알림 꼴 손질",)
            return Row()

    assert inspect.getsource(notify).count("SELECT title FROM issue") == 1
    note = {"lane": "result", "kind": "report_done", "title": "#20424 끝", "body": "", "url": "https://h/issues/20424"}
    c = Conn()
    got = notify.shape_note(dict(note), conn=c)
    assert c.n == 1 and got["title"].endswith("#20424 알림 꼴 손질")
    c = Conn()
    got = notify.shape_note(dict(note), conn=c, issue_title="받은 제목")
    assert c.n == 0 and got["title"].endswith("#20424 받은 제목")


def test_scrub_drops_paren_left_empty_by_id():
    """id 를 지운 자리에 남는 빈 괄호(「(잡 )」·「( )」)는 괄호째 걷는다 — 사람 글이 함께 든 괄호는 둔다(이슈 #20460)."""
    assert ns.scrub("세션(잡 41e2043d)이 12-16 09:18 뒤로 없다") == "세션이 12-16 09:18 뒤로 없다"
    assert ns.scrub("세션 (41e2043d) 발사") == "세션 발사"
    assert ns.scrub("세션(잡: n12345) 거둠") == "세션 거둠"
    assert ns.scrub("회의(오후 3시) 세션 a45f1d94") == "회의(오후 3시) 세션"
    assert ns.scrub("세션(잡 41e2043d, 3분 전)") == "세션(잡 , 3분 전)"
    assert ns.scrub("빈 괄호 () 그대로") == "빈 괄호 () 그대로"
    assert ns.scrub("(잡 오후)") == "(잡 오후)"


def test_shape_gist_lines_stay_lines():
    """부른 쪽이 줄 묶음(tuple·list)을 주면 줄마다 다듬어 그대로 세운다(이슈 #20795) — 빈 줄은 빼고, 줄마다 60자, 다섯 줄까지."""
    for lines in (("가\n나", " ", "다" * 70, "라", "마", "바", "사"), ["가\n나", " ", "다" * 70, "라", "마", "바", "사"]):
        body = ns.shape("ask", "quiet_digest", "제목", "", "/issues", gist=lines, heads={"ask": "답 필요"})[1]
        assert body == "\n".join(["가 · 나", "다" * 60 + "…", "라", "마", "바", "→ 이슈 목록"])

