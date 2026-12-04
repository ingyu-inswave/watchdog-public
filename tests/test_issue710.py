"""#710 — 분류기의 「안 함」 제안과 오래 멈춘 건의 「안 함」 preselect.

두 갈래가 한 자리(`tracker.verdict_preselect`)로 모인다. 하나는 **저장되는
판단**(AI 가 낸 `owner_hint='drop'`), 다른 하나는 **계산되는 사실**(마지막
활동 이후 `IDLE_DROP_DAYS` 일). 그물의 무게중심도 그 경계에 둔다 — 계산 쪽이
컬럼으로 굳으면 활동이 생겨도 「안 함」이 안 풀린다.
"""
import sqlite3

import console  # noqa: F401 — 콘솔 import 가 플러그인 디렉터리(google)를 sys.path 에 얹는다(판 G)
import issue_triage
import issues
import today
import tracker


class _NoClose:
    """`today._triage_card` 는 자기가 연 커넥션을 닫는다 — 테스트가 계속
    쓸 커넥션이라 닫히면 안 된다. `sqlite3.Connection.close` 는 읽기
    전용 속성이라 monkeypatch 가 안 먹어서 얇은 대리자를 둔다."""

    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def close(self):
        pass


def _mk(conn, **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, kw.pop("title", "이슈"),
                              size=kw.pop("size", "M"), **kw)
    finally:
        tracker.clear_src()


def _log_at(conn, iid, at, text="손댐"):
    """활동 한 줄을 **원하는 시각으로** 심는다 — `tracker.add_log` 는 늘
    `_now()` 를 박아서 '14일 전'을 만들 수 없다."""
    conn.execute("INSERT INTO issue_log (issue_id, at, text) VALUES (?,?,?)",
                 (iid, at, text))
    conn.commit()


def _ago(days):
    import datetime
    return (datetime.datetime.fromisoformat(tracker._now()[:19])
            - datetime.timedelta(days=days)).isoformat(timespec="seconds")


# ── 제안 값 목록 ──────────────────────────────────────────────────────

def test_hint_list_is_not_owner_list(conn):
    """'drop' 은 제안에만 있다. OWNERS 에 새면 `owner` 컬럼에 저장된다."""
    assert "drop" in tracker.HINTS
    assert "drop" not in tracker.OWNERS


def test_owner_drop_is_rejected_by_update(conn):
    """거절은 False 다(update 의 계약 — 사유 문자열이 아니다)."""
    iid = _mk(conn)
    assert tracker.update(conn, iid, owner="drop") is False, \
        "owner='drop' 이 저장되면 claude_queue·위임 화면이 모르는 값을 만난다"
    assert tracker.get(conn, iid)["owner"] == ""


def test_set_owner_hint_takes_drop(conn):
    iid = _mk(conn)
    assert tracker.set_owner_hint(conn, iid, "drop") is None
    assert tracker.get(conn, iid)["owner_hint"] == "drop"


def test_set_owner_hint_rejects_unknown(conn):
    iid = _mk(conn)
    reason = tracker.set_owner_hint(conn, iid, "maybe")
    assert reason and "maybe" in reason
    assert tracker.get(conn, iid)["owner_hint"] == "", "거절했는데 저장됐다"


# ── 분류기 파싱 ───────────────────────────────────────────────────────

def test_parse_accepts_drop():
    sug = issue_triage.parse_suggestion(
        '{"size":"S","owner_hint":"drop","deps":[],"reason":"부모가 흡수"}')
    assert sug and sug["owner_hint"] == "drop"


def test_parse_still_rejects_garbage_hint():
    assert issue_triage.parse_suggestion(
        '{"size":"S","owner_hint":"nobody","deps":[],"reason":"x"}') is None


def test_parse_keeps_empty_hint_passthrough():
    sug = issue_triage.parse_suggestion(
        '{"size":"S","owner_hint":"","deps":[],"reason":"x"}')
    assert sug is not None and sug["owner_hint"] == ""


def test_prompt_documents_drop():
    """프롬프트가 drop 을 안 말하면 모델은 영원히 그 값을 안 낸다 —
    파싱만 넓히고 프롬프트를 빠뜨리는 것이 이 변경의 가장 쉬운 반쪽이다.

    **통짜 `"drop" in SYSTEM_PROMPT` 는 fail-open 이다**(변이 실측
    2026-09-21): 스키마 줄에서 drop 을 지워도 아래 설명 산문에 남은
    "drop" 에 걸려 초록이 났다. 출력 형식을 정하는 **그 줄**을 잰다."""
    line = next(l for l in issue_triage.SYSTEM_PROMPT.splitlines()
                if l.lstrip().startswith('{"size"'))
    assert '"claude|me|drop"' in line, line
    # 기준 문장도 함께 — 값만 열어 두고 언제 쓰는지를 안 말하면 모델이
    # 값어치 판단으로 drop 을 남발한다.
    assert "근거가 본문에 있을 때만" in issue_triage.SYSTEM_PROMPT


# ── 멈춤 계산 ─────────────────────────────────────────────────────────

def test_idle_falls_back_to_created(conn):
    iid = _mk(conn)
    conn.execute("UPDATE issue SET created=?, updated=? WHERE id=?",
                 (_ago(9), _ago(9), iid))
    conn.commit()
    assert tracker.idle_days_map(conn, [iid])[iid] == 9


def test_idle_counts_from_last_log(conn):
    iid = _mk(conn)
    conn.execute("UPDATE issue SET created=?, updated=? WHERE id=?",
                 (_ago(40), _ago(40), iid))
    conn.commit()
    _log_at(conn, iid, _ago(3))
    assert tracker.idle_days_map(conn, [iid])[iid] == 3


def test_idle_ignores_classifier_logs(conn):
    """분류기가 오늘 남긴 줄이 멈춤을 0 으로 되돌리면 「안 함」은 영원히
    안 선다 — 기계가 제 손으로 신선도를 되살리는 꼴이다."""
    iid = _mk(conn)
    conn.execute("UPDATE issue SET created=?, updated=? WHERE id=?",
                 (_ago(30), _ago(30), iid))
    conn.commit()
    _log_at(conn, iid, tracker._now(), "[분류 제안] 크기 M · 담당 제안 claude — x")
    _log_at(conn, iid, tracker._now(), "[분류 실패] 출력을 못 읽었다")
    assert tracker.idle_days_map(conn, [iid])[iid] == 30


def test_idle_sees_form_edits(conn):
    """편집 폼(`tracker.update`)은 로그를 **한 줄도** 안 남긴다 — 그 손댐이
    안 보이면 어제 고친 이슈에 「안 함」이 미리 찍힌다.

    머지 전 리뷰 I1 · 라이브 실측 2026-09-21: 문턱에 걸린 7건 중 5건
    (#360·#362·#363·#364·#373)이 이 오검출이었다. 다섯 다 `updated` 가
    이틀 전이고 `issue_log` 에는 분류기 줄 하나뿐이었다."""
    iid = _mk(conn)
    conn.execute("UPDATE issue SET created=?, updated=? WHERE id=?",
                 (_ago(40), _ago(40), iid))
    conn.commit()
    assert tracker.idle_days_map(conn, [iid])[iid] == 40
    tracker.update(conn, iid, prio="high")
    assert tracker.idle_days_map(conn, [iid])[iid] == 0


def test_idle_takes_the_newest_of_three_axes(conn):
    """로그가 `updated` 보다 최근이면 로그가 이긴다 — 최댓값이지 우선순위가
    아니다."""
    iid = _mk(conn)
    conn.execute("UPDATE issue SET created=?, updated=? WHERE id=?",
                 (_ago(40), _ago(20), iid))
    conn.commit()
    _log_at(conn, iid, _ago(5))
    assert tracker.idle_days_map(conn, [iid])[iid] == 5


def test_idle_empty_ids(conn):
    assert tracker.idle_days_map(conn, []) == {}


def test_idle_is_one_query_for_many_rows(conn):
    """행마다 쿼리하면 목록이 행 수에 비례해 느려진다(open_blockers_map
    과 같은 계약). 쿼리 수를 직접 센다."""
    ids = [_mk(conn, title=f"이슈{i}") for i in range(5)]
    seen = []
    conn.set_trace_callback(seen.append)
    try:
        got = tracker.idle_days_map(conn, ids)
    finally:
        conn.set_trace_callback(None)
    assert len(got) == 5
    assert len([q for q in seen if "issue_log" in q]) == 1, seen


# ── preselect 우선순위 ────────────────────────────────────────────────

def test_preselect_none_when_nothing(conn):
    iid = _mk(conn)
    assert tracker.verdict_preselect(dict(tracker.get(conn, iid)), 0) == ""


def test_preselect_uses_stored_hint(conn):
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "me")
    assert tracker.verdict_preselect(dict(tracker.get(conn, iid)), 0) == "me"


def test_preselect_drop_hint(conn):
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "drop")
    assert tracker.verdict_preselect(dict(tracker.get(conn, iid)), 0) == "drop"


def test_idle_threshold_beats_hint(conn):
    """멈춤과 제안은 **다른 질문**에 답한다 — 분류기는 '하면 누가 하나'
    만 답하고 '할 것인가' 는 못 답한다. 사람이 몇 주째 답을 안 한 쪽을
    먼저 묻는다(사용자 결정 2026-09-21)."""
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "claude")
    row = dict(tracker.get(conn, iid))
    assert tracker.verdict_preselect(row, tracker.IDLE_DROP_DAYS) == "drop"
    assert tracker.verdict_preselect(row, tracker.IDLE_DROP_DAYS - 1) == "claude"


def test_preselect_without_idle_material(conn):
    """재료가 없을 때 「안 함」을 찍는 것이 가장 나쁜 실패다."""
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "claude")
    assert tracker.verdict_preselect(dict(tracker.get(conn, iid)), None) == "claude"


def test_preselect_ignores_unknown_stored_hint(conn):
    iid = _mk(conn)
    conn.execute("UPDATE issue SET owner_hint='maybe' WHERE id=?", (iid,))
    conn.commit()
    assert tracker.verdict_preselect(dict(tracker.get(conn, iid)), 0) == ""


# ── 상세 화면 제안 카드 ───────────────────────────────────────────────

def test_detail_card_does_not_delegate_a_drop_hint(conn):
    """「안 함」 제안이 「클로드에게 위임」으로 둔갑하면 안 된다.

    머지 전 리뷰 I2: `_propose_card` 가 `owner_hint` **값을 안 보고** 늘
    위임 문구와 [위임 확정] 버튼을 냈다. 알림 딥링크로 상세에 바로 들어온
    사람이 그 버튼을 누르면 AI 가 접자고 한 이슈가 `owner='claude'` 로
    확정돼 위임 큐에 들어간다."""
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "drop")
    html = issues._propose_card("tok", dict(tracker.get(conn, iid)), "/issues")
    assert "안 함" in html
    assert "위임 확정" not in html
    assert "클로드에게 위임" not in html
    assert f'/issues/{iid}/owner' not in html, "owner 확정 폼이 남아 있다"


def test_detail_card_still_delegates_a_claude_hint(conn):
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "claude")
    html = issues._propose_card("tok", dict(tracker.get(conn, iid)), "/issues")
    assert "클로드에게 위임" in html and "위임 확정" in html


def test_detail_card_wording_for_me_hint(conn):
    """종전 문구는 hint 와 무관하게 "클로드에게 위임" 이라 me 제안에서
    틀린 말을 했다."""
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "me")
    html = issues._propose_card("tok", dict(tracker.get(conn, iid)), "/issues")
    assert "클로드에게 위임" not in html
    assert "직접 처리" in html


# ── 화면 ──────────────────────────────────────────────────────────────

def _radio(html, value):
    """그 라디오가 checked 인가. 통짜 `in` 은 다른 라디오의 checked 에
    걸린다(test_triage_row._verdict_form 과 같은 논거)."""
    i = html.index(f'value="{value}"')
    return html[i:i + 40].startswith(f'value="{value}" checked')


def test_row_preselects_drop_when_idle(conn):
    iid = _mk(conn)
    rows = [dict(tracker.get(conn, iid))]
    html = issues.issue_rows(rows, "tok", "/issues",
                             idle={iid: tracker.IDLE_DROP_DAYS})
    assert _radio(html, "drop")
    assert not _radio(html, "claude")
    assert f"{tracker.IDLE_DROP_DAYS}일 멈춤" in html, "왜 찍혔는지를 같은 줄에서 말해야 한다"


def test_row_no_idle_pill_below_threshold(conn):
    iid = _mk(conn)
    rows = [dict(tracker.get(conn, iid))]
    html = issues.issue_rows(rows, "tok", "/issues",
                             idle={iid: tracker.IDLE_DROP_DAYS - 1})
    assert "일 멈춤" not in html
    assert not _radio(html, "drop")


def test_no_idle_pill_on_done_rows(conn):
    """판정할 수 없는 행에 「멈춤」만 뜨면 안 된다.

    라이브 실측(2026-09-21, 폰 390): owner 만 보고 알약을 붙였더니 알약
    36개에 preselect 7개가 됐다 — 나머지 29개는 `owner=''` 로 남은 **완료
    행**(#703 이전에 닫혀 판정 칸이 아예 안 서는 581건)이었다. 알약 조건은
    판정 칸 조건과 **같아야** 한다."""
    iid = _mk(conn)
    tracker.update(conn, iid, state="done")
    html = issues.issue_rows([dict(tracker.get(conn, iid))], "tok", "/issues",
                             idle={iid: tracker.IDLE_DROP_DAYS + 5})
    assert "일 멈춤" not in html
    assert "/verdict" not in html, "완료 행에 판정 칸이 서면 전제가 깨진 것이다"


def test_no_idle_pill_in_merge_mode(conn):
    """병합 모드엔 판정 칸이 없다 — 설명할 preselect 가 없으면 알약도 없다."""
    iid = _mk(conn)
    html = issues.issue_rows([dict(tracker.get(conn, iid))], "tok", "/issues",
                             merge=True, idle={iid: tracker.IDLE_DROP_DAYS})
    assert "일 멈춤" not in html


def test_row_hint_pill_says_which(conn):
    """"제안" 한 단어로는 claude 제안과 「안 함」 제안을 못 가른다."""
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "drop")
    html = issues.issue_rows([dict(tracker.get(conn, iid))], "tok", "/issues")
    assert "제안 안 함" in html


def test_old_caller_without_idle_unchanged(conn):
    """idle 을 안 넘기는 옛 호출자는 종전대로 제안만 본다."""
    iid = _mk(conn)
    tracker.set_owner_hint(conn, iid, "claude")
    html = issues.issue_rows([dict(tracker.get(conn, iid))], "tok", "/issues")
    assert _radio(html, "claude")
    assert "일 멈춤" not in html


def test_both_screens_preselect_the_same(conn, monkeypatch):
    """`/` 와 `/issues` 가 같은 이슈에 다른 갈래를 찍으면 안 된다.

    두 화면은 재료를 **각자** 일괄조회한다(today.py 가 그 중복을 주석으로
    이미 못박았다). 한쪽에만 idle 을 물리는 것이 이 변경의 가장 흔한
    반쪽이라, 렌더 결과를 직접 맞대 본다."""
    iid = _mk(conn)
    conn.execute("UPDATE issue SET created=?, updated=? WHERE id=?",
                 (_ago(tracker.IDLE_DROP_DAYS + 1),
                  _ago(tracker.IDLE_DROP_DAYS + 1), iid))
    conn.commit()
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: _NoClose(conn))
    monkeypatch.setattr(tracker, "triage",
                        lambda c: {"오늘": [dict(tracker.get(c, iid))]})
    monkeypatch.setattr(tracker, "backlog_count", lambda c, claimed: 0)
    monkeypatch.setattr(today, "_TRIAGE_SECTIONS", (("오늘", "오늘 할 일"),))
    home = today._triage_cards("tok")
    listed = issues.issue_rows(
        [dict(tracker.get(conn, iid))], "tok", "/issues",
        idle=tracker.idle_days_map(conn, [iid]))
    assert _radio(home, "drop"), "오늘 화면이 멈춤을 안 본다"
    assert _radio(listed, "drop")
