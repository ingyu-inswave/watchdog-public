"""#703 — 끝난 것이 브리핑 두 슬롯(개시·마감)에서 읽힌다(spec §9.1). 옛 `tests/test_end_kind_render.py` 의
브리핑 몫을 판 G 이사 커밋 3 이 옮겼다(`/recent` 목록 몫은 핵심에 남았다).

**write-in 값 함정(컨트롤러 R7)을 피한다.** `_closed_by_end_kind` 단위 테스트는 dict literal 에
`end_kind`/`verdict` 를 직접 써넣고 그 값이 HTML 에 보이는지만 잰다 — `_closed_rows` 가 그 키를
**진짜** 채우는지는 하나도 안 잰다. 그래서 DB 를 직접 써서 실제 배선을 확인하는 테스트를 따로
둔다(`_actually_` 접두)."""
import datetime as dt
import re

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import briefing  # noqa: E402
import tracker  # noqa: E402

# 태그 안의 이벤트 핸들러 속성 전부 — `onclick=` 한 낱말만 재던 탐침은
# `onerror=`·`onmouseover=` 를 통과시켰다(test_briefing.py 의 같은 상수와
# 같은 그물, 4회차 리뷰 Minor).
_ON_ATTR_RE = re.compile(r"<[^>]+\son[a-z]+\s*=")
_HOSTILE = '<script>alert(1)</script><img src=x onerror=1>'


# ── 개시·마감 브리핑 external 격리(test_briefing.py::_isolate_briefing_externals
# 와 같은 계약) — 이 파일은 그 파일과 별도라 conftest 의 project-wide autouse
# 가 안 닿는다. `briefing.collect(...)` 를 부르는 테스트가 실제 휴일 가드
# subprocess·라이브 REPOS·워크트리 아카이브 경로에 매이지 않게 여기서도
# 똑같이 끊는다.
@pytest.fixture(autouse=True)
def _isolate_briefing_externals(tmp_path, monkeypatch):
    monkeypatch.setattr(briefing, "REPOS", ())
    monkeypatch.setattr(briefing, "_run_holiday_guard", lambda: (0, ""))
    monkeypatch.setattr(briefing, "HOLIDAYS_YAML",
                        str(tmp_path / "no-such-holidays.yaml"))
    monkeypatch.setattr(briefing, "WORKTREE_ARCHIVE_DIR",
                        str(tmp_path / "no-such-worktree-archive"))


def test_close_briefing_groups_by_end_kind():
    """절단·인계가 완료와 한 덩어리로 보이면 '오늘 다 끝났다' 로 잘못 읽힌다."""
    rows = [{"id": 1, "title": "가", "at": "18:00", "machine": False,
             "end_kind": "완료", "verdict": "다 닫았다"},
            {"id": 2, "title": "나", "at": "18:10", "machine": False,
             "end_kind": "절단", "verdict": "여기까지"}]
    html = briefing._closed_by_end_kind(rows)
    assert "완료" in html and "절단" in html
    assert html.index("완료") < html.index("절단")   # 완료가 먼저


def test_open_briefing_lists_only_new_untriaged():
    """소급분을 브리핑으로 흘리지 마라 — 43건을 하루 몇 건씩 받으면 몇 주가
    걸린다. 목록에서 한 번에 훑고, 브리핑에는 새로 생긴 것만 싣는다."""
    fresh = [{"id": 710, "title": "어제 생긴 것", "created": "2026-09-19"}]
    html = briefing._untriaged_block(fresh)
    assert "710" in html
    assert briefing._untriaged_block([]).strip() != ""   # 빈 경우도 한 줄은 낸다


def test_closed_by_end_kind_empty_still_has_a_line():
    """수리 라운드 1, 리뷰 finding 4 — 형제 함수 `_untriaged_block([])`
    는 브리프가 준 테스트(바로 위)가 빈 경우를 잰다. `_closed_by_end_kind`
    도 같은 관례("없음" 한 줄은 반드시 낸다)를 갖는데 이쪽은 안 잰
    비대칭이었다 — 리뷰어가 반환을 `""` 로 바꿔도 초록이었다."""
    assert briefing._closed_by_end_kind([]).strip() != ""


# ── 미상 갈래(end_kind 빈 행 — 이 판 이전에 닫힌 것·human 폼 종료 등, 정상) ──

def test_close_briefing_buckets_blank_end_kind_as_unknown():
    """`end_kind` 가 빈 행(옛 `facts.json`·human 폼 종료·`close_parent`·배치로
    닫힌 것 — 전부 정상이다)은 완료로 접지도, 사라지지도 않는다 — 네 번째
    갈래 '미상' 으로 선다(컨트롤러 판정 — 다른 값으로 추측 금지)."""
    rows = [{"id": 9, "title": "옛 이슈", "at": "10:00", "machine": False,
             "end_kind": "", "verdict": ""}]
    html = briefing._closed_by_end_kind(rows)
    assert "미상" in html
    assert "완료" not in html          # 완료로 접지 않는다
    assert "#9" in html or "옛 이슈" in html   # 행 자체는 사라지지 않는다


def test_closed_by_end_kind_escapes_hostile_title_and_verdict():
    """title·verdict 는 세션이 쓴 자유 문자열이다 — 이 파일의 다른 `_esc`
    그물(`test_v2_escapes_...`)은 마감 슬롯에 닫힌 이슈를 하나도 안 두고
    개시 슬롯은 `state='done'` 이슈를 써서(이 판의 producer 가 걸러 낸다)
    이 함수 둘에 닿지 않는다 — 4회차 리뷰가 이미 한 번 잡은 함정("마감만
    재던 그물은 개시 쪽 `_esc` 를 지워도 초록이었다")과 같은 모양이라
    직접 잰다."""
    rows = [{"id": 1, "title": _HOSTILE, "at": "18:00", "machine": False,
             "end_kind": "완료", "verdict": _HOSTILE}]
    html = briefing._closed_by_end_kind(rows)
    assert "<script" not in html and "<img" not in html
    assert _ON_ATTR_RE.search(html) is None


def test_untriaged_block_escapes_hostile_title():
    rows = [{"id": 1, "title": _HOSTILE, "created": "2026-09-20"}]
    html = briefing._untriaged_block(rows)
    assert "<script" not in html and "<img" not in html
    assert _ON_ATTR_RE.search(html) is None


def test_close_briefing_end_kind_bucket_order_is_done_cut_handoff_unknown():
    """네 갈래 전체 순서 — `tracker.END_KINDS` 선언 순 + 미상은 맨 끝."""
    rows = [{"id": 1, "title": "가", "at": "1", "machine": False,
             "end_kind": "인계", "verdict": ""},
            {"id": 2, "title": "나", "at": "2", "machine": False,
             "end_kind": "", "verdict": ""},
            {"id": 3, "title": "다", "at": "3", "machine": False,
             "end_kind": "완료", "verdict": ""},
            {"id": 4, "title": "라", "at": "4", "machine": False,
             "end_kind": "절단", "verdict": ""}]
    html = briefing._closed_by_end_kind(rows)
    order = [html.index("<h3>%s</h3>" % k) for k in ("완료", "절단", "인계", "미상")]
    assert order == sorted(order), html


def test_closed_rows_populates_end_kind_and_verdict_from_db(conn):
    """`briefing._closed_rows` 도 같은 함정이다 — R7 의 메커니즘이 recent.py
    뿐 아니라 여기도 해당한다. DB 에서 진짜 채워지는지 직접 잰다."""
    iid = tracker.create(conn, "마감 배선 확인", size="M")
    tracker.update(conn, iid, end_kind="완료")
    tracker.add_report(conn, iid, "결과", 5, verdict="마감 배선 판정")
    since, until = briefing.window_for(dt.date.today())
    at = since[:10] + "T10:00:00"
    conn.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
                 " VALUES(?,?,?,?,?)", (at, "close", iid, "", ""))
    conn.commit()
    rows = briefing._closed_rows(conn, since, until)
    row = next(r for r in rows if r["id"] == iid)
    assert row["end_kind"] == "완료"
    assert row["verdict"] == "마감 배선 판정"


def test_closed_rows_does_not_guess_end_kind_for_deleted_issue(conn):
    """수리 라운드 1, 리뷰 finding 2 — 「end_kind 는 모르면 모르는 채로
    둔다」는 컨트롤러 판정을 실제로 값을 만드는 분기(`_issue_event_entry`
    의 `issue is None` 갈래)로 잰다. `test_close_briefing_buckets_blank_
    end_kind_as_unknown` 은 dict literal 에 `end_kind: ""` 를 직접 써넣어
    그 분기를 한 줄도 안 지난다 — 리뷰어가 그 분기를 삭제된 이슈에 "완료"
    를 추측해 넣도록 바꿔도 그 테스트는 그대로 초록이었다. 실제 close
    이벤트 + 삭제를 거쳐 `_closed_rows` 로 직접 잰다."""
    iid = tracker.create(conn, "곧 지울 이슈", size="M")
    since, until = briefing.window_for(dt.date.today())
    at = since[:10] + "T10:00:00"
    conn.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
                 " VALUES(?,?,?,?,?)", (at, "close", iid, "", ""))
    conn.commit()
    tracker.delete(conn, iid)
    rows = briefing._closed_rows(conn, since, until)
    row = next(r for r in rows if r["id"] == iid)
    assert row["end_kind"] == ""
    assert "미상" in briefing._closed_by_end_kind(rows)
    assert "완료" not in briefing._closed_by_end_kind(rows)


# ── R6: 소급분은 producer 자체가 거른다(창 필터가 진짜 동작하는지) ─────────

def test_untriaged_new_rows_excludes_backlog_created_before_window(conn):
    """소급분 43건은 안 싣는다 — producer(`_untriaged_new_rows`)를 DB 로
    직접 검증한다. 브리프가 준 `_untriaged_block` 테스트는 이미 걸러진
    리스트를 넘겨 이 조건을 하나도 안 잰다(컨트롤러 R6)."""
    old = tracker.create(conn, "석 달 전 미판정", size="M")
    conn.execute("UPDATE issue SET created=? WHERE id=?",
                 ("2026-06-01T09:00:00", old))
    new = tracker.create(conn, "간밤에 생긴 미판정", size="M")
    conn.execute("UPDATE issue SET created=? WHERE id=?",
                 ("2026-09-20T05:00:00", new))
    conn.commit()
    rows = briefing._untriaged_new_rows(
        conn, "2026-09-19T19:00:00", "2026-09-20T07:10:00")
    ids = {r["id"] for r in rows}
    assert new in ids
    assert old not in ids


def test_untriaged_new_rows_excludes_hold_and_done(conn):
    """owner 만 보면 `triage_chip` 과 어긋난다 — hold 는 사람이 이미 결정한
    것이라 미판정이 아니고, done 은 그 함수가 안 걸러서(화면 호출부 몫) 이
    producer 가 직접 걸러야 한다."""
    since, until = "2026-09-19T19:00:00", "2026-09-20T07:10:00"
    held = tracker.create(conn, "보류로 생성", size="M", state="hold")
    conn.execute("UPDATE issue SET created=? WHERE id=?",
                 ("2026-09-20T05:00:00", held))
    finished = tracker.create(conn, "곧바로 닫힌 미판정", size="M")
    conn.execute("UPDATE issue SET created=?, state='done' WHERE id=?",
                 ("2026-09-20T05:00:00", finished))
    conn.commit()
    ids = {r["id"] for r in briefing._untriaged_new_rows(conn, since, until)}
    assert held not in ids
    assert finished not in ids


def test_untriaged_new_rows_excludes_already_owned_issues(conn):
    """수리 라운드 1, 리뷰 finding 1 — owner 가 이미 정해진 이슈(ready·mine)는
    「오늘 판정할 것」에 서면 안 된다. `chip == "untriaged"` 를 `chip !=
    "mine"` 처럼 느슨하게 바꾸면 ready(owner='claude', 막는 것 없음)·wait
    까지 샌다 — 이 판이 지금까지 쓴 모든 테스트가 `tracker.create` 기본값
    owner='' 만 써서, "이미 담당이 정해진 이슈" 방향은 한 번도 안 재졌다
    (리뷰어가 실측으로 짚었다). owner 는 `tracker.create` 의 owner='claude'
    게이트(웹 출처가 아니면 owner_hint 로 내려간다)를 피하려고 raw SQL 로
    직접 세운다."""
    since, until = "2026-09-19T19:00:00", "2026-09-20T07:10:00"
    claude_owned = tracker.create(conn, "이미 클로드 담당(ready)", size="M")
    conn.execute("UPDATE issue SET owner='claude', created=? WHERE id=?",
                 ("2026-09-20T05:00:00", claude_owned))
    me_owned = tracker.create(conn, "이미 내 담당(mine)", size="M")
    conn.execute("UPDATE issue SET owner='me', created=? WHERE id=?",
                 ("2026-09-20T05:00:00", me_owned))
    conn.commit()
    # 사전 조건 확인 — 이 테스트가 실제로 ready·mine 을 만드는지, 우연히
    # 둘 다 "untriaged" 로 떨어지는 건 아닌지 먼저 잰다.
    assert tracker.triage_chip(tracker.get(conn, claude_owned), [], [])[0] == "ready"
    assert tracker.triage_chip(tracker.get(conn, me_owned), [], [])[0] == "mine"
    ids = {r["id"] for r in briefing._untriaged_new_rows(conn, since, until)}
    assert claude_owned not in ids
    assert me_owned not in ids


# ── 렌더 배선 end-to-end(브리프 이탈 — facts 경로를 실제 구조로 고친 곳) ────

def test_close_render_v2_actually_shows_closed_issues_grouped(conn):
    """`_render_v2` 마감 갈래가 진짜 `facts["done"]["issues_closed"]` 를
    읽는지 — 브리프 스니펫은 없는 최상위 키 `facts["issues_closed"]` 를
    읽어 이 섹션이 항상 빈다(보고서 "브리프 이탈" 절 참고). write-in 값이
    아니라 `collect()` 가 실제로 채운 facts 로 검증한다."""
    day = "2026-09-14"
    since, until = briefing.window_for(dt.date.fromisoformat(day))
    iid = tracker.create(conn, "마감 렌더 배선 확인", size="M")
    tracker.update(conn, iid, end_kind="완료")
    tracker.add_report(conn, iid, "결과", 5, verdict="렌더 배선 판정")
    at = since[:10] + "T10:00:00"
    conn.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
                 " VALUES(?,?,?,?,?)", (at, "close", iid, "", ""))
    conn.commit()
    facts, skipped = briefing.collect("close", day, force=True,
                                      at=since[:10] + "T19:00:00")
    assert skipped is False
    out = briefing._render_v2(facts, None, "no_note").decode("utf-8")
    assert "렌더 배선 판정" in out
    assert out.index("오늘 닫은 것") < out.index("아침 제안의 결말")


def test_open_render_v2_actually_shows_untriaged_from_facts(conn):
    """`_render_v2` 개시 갈래가 진짜 `facts["ahead"]["untriaged_new"]` 를
    읽는지 — end-to-end 로 확인한다(위 마감 갈래와 같은 이유)."""
    day = "2026-09-14"
    iid = tracker.create(conn, "개시 렌더 배선 확인", size="M")
    conn.execute("UPDATE issue SET created=? WHERE id=?",
                 (f"{day}T05:00:00", iid))
    conn.commit()
    facts, skipped = briefing.collect("open", day, force=True,
                                      at=f"{day}T07:10:00")
    assert skipped is False
    out = briefing._render_v2(facts, None, "no_note").decode("utf-8")
    assert "개시 렌더 배선 확인" in out
    assert "오늘 판정할 것" in out
