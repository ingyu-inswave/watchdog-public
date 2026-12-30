"""#1963 판 3 Task 8 — 보류 풀림 사건과 조각 띄움 막기의 사유(설계 6.5).

이슈 조정자가 자가 승인한 조각은 두 표식(`hold:no-launch`·`위임대기`)이 박혀 저녁 알림에 실린 다음 날 아침에 풀린다. 아침 작업이
표식을 뗄 때(`disposition.release`) 조각이면 이슈 조정자에게 「보류 풀림」 사건을 보내 띄울 때를 알린다 — 사건을
기록했으면 콘솔을 한 번만 찌른다(요약 잡은 콘솔 밖 프로세스다). 풀리기 전의 `coord-launch` 는 `launch_gate` 가
표식을 이름 대어 거절한다."""
import datetime

import pytest

import coord
import disposition
import issues
import ledger
import tracker

TABLE_HEAD = ("| 조각 | 합격선 요약 | 의존 | 파일 영역 | 모델 | 상태 |\n"
              "|---|---|---|---|---|---|\n")
HOLD_TAGS = tracker.norm_tags(f"{tracker.NO_LAUNCH_TAG},{disposition.HOLD_TAG}")


@pytest.fixture(autouse=True)
def _clean_src():
    tracker.clear_src()
    yield
    tracker.clear_src()


def _t(days=0):
    d = datetime.datetime.now() + datetime.timedelta(days=days)
    return d.strftime("%Y-%m-%dT%H:%M:%S")


def _reported(conn, iid):
    """요약이 보낸 날의 `[위임 보고]` 줄(출처 `BATCH_SRC`) — `release` 는 이 줄이 오늘보다 앞선 날이면 푼다."""
    tracker.set_src(disposition.BATCH_SRC, "위임 처분 요약")
    try:
        tracker.add_log(conn, iid, f"{disposition.REPORT_HEAD} {_t()[:10]} 위임 처분 요약에 실었다")
    finally:
        tracker.clear_src()


@pytest.fixture
def coord_issue(conn):
    return tracker.create(conn, "큰 일", size="L", tags=tracker.COORD_TAG)


def _held_fragment(conn, cid, title):
    fid = tracker.create(conn, title, size="M", parent_id=cid, tags=HOLD_TAGS)
    _reported(conn, fid)
    return fid


@pytest.fixture
def two_held_fragments(conn, coord_issue):
    return coord_issue, [_held_fragment(conn, coord_issue, "가 하위 이슈"), _held_fragment(conn, coord_issue, "나 하위 이슈")]


@pytest.fixture
def pokes(monkeypatch):
    got = []
    monkeypatch.setattr(coord, "poke", lambda **k: got.append(1) or True)
    return got


def _events(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM coord_event ORDER BY id")]


# ── 보류 풀림 사건 ─────────────────────────────────────────────────────

def test_release_of_fragment_records_event_and_pokes_once(conn, two_held_fragments, pokes):
    cid, frags = two_held_fragments
    assert disposition.release(conn, _t(days=1)) == frags
    ev = _events(conn)
    assert [(e["kind"], e["coord_issue"], e["frag_issue"]) for e in ev] == [
        ("release", cid, frags[0]), ("release", cid, frags[1])]
    assert ev[0]["text"] == ("위임대기가 풀렸다 — 원장이 「대기」이고 의존이 풀렸으면 "
                             "coord-launch 로 띄운다")
    assert pokes == [1]
    texts = [r["text"] for r in tracker.logs(conn, cid)]
    assert f"{coord.EVENT_LOG_TAG} 하위 이슈 #{frags[0]} 보류 풀림 — 위임대기가 풀렸다 — 원장이 " \
           "「대기」이고 의존이 풀렸으면 coord-launch 로 띄운다" in texts
    assert "보류 풀림" in coord.event_line(ev[0])


def test_release_of_plain_issue_records_no_event(conn, coord_issue, pokes):
    plain = tracker.create(conn, "보통 위임 이슈", size="S", tags=HOLD_TAGS)
    _reported(conn, plain)
    assert disposition.release(conn, _t(days=1)) == [plain]
    assert _events(conn) == [] and pokes == []


def test_mixed_release_pokes_once_for_the_fragment_only(conn, coord_issue, pokes):
    plain = tracker.create(conn, "보통 위임 이슈", size="S", tags=HOLD_TAGS)
    _reported(conn, plain)
    fid = _held_fragment(conn, coord_issue, "가 하위 이슈")
    assert disposition.release(conn, _t(days=1)) == [plain, fid]
    assert [e["frag_issue"] for e in _events(conn)] == [fid] and pokes == [1]


def test_closed_fragment_gets_no_event(conn, two_held_fragments, pokes):
    """`release` 의 `state<>'done'` 거름(판 2 Task 4 Minor)을 사건도 따른다."""
    cid, frags = two_held_fragments
    tracker.update(conn, frags[0], state="done", end_kind="완료")
    assert disposition.release(conn, _t(days=1)) == [frags[1]]
    assert [e["frag_issue"] for e in _events(conn)] == [frags[1]] and pokes == [1]


def test_same_day_and_second_run_send_nothing(conn, two_held_fragments, pokes):
    assert disposition.release(conn, _t()) == []                 # 보고한 날은 안 푼다
    assert _events(conn) == [] and pokes == []
    disposition.release(conn, _t(days=1))
    assert disposition.release(conn, _t(days=2)) == []           # 이미 푼 조각에 두 번 안 보낸다
    assert len(_events(conn)) == 2 and pokes == [1]


def test_event_failure_does_not_block_release(conn, two_held_fragments, pokes, monkeypatch, capsys):
    """사건 기록 실패는 풀기를 막지 않는다 — journal(stderr)에 한 줄을 남긴다(다른 사건 자리와 같은 꼴)."""
    cid, frags = two_held_fragments

    def boom(*a, **k):
        raise RuntimeError("우편 고장")
    monkeypatch.setattr(coord, "record_event", boom)
    assert disposition.release(conn, _t(days=1)) == frags
    assert not ({tracker.NO_LAUNCH_TAG, disposition.HOLD_TAG} & set(tracker.get(conn, frags[0])["tags"].split(",")))
    assert pokes == []
    assert "조정 사건 기록 실패" in capsys.readouterr().err


def test_morning_job_releases_and_pokes(conn, two_held_fragments, pokes):
    """아침 작업 한 번이 풀기와 사건을 함께 낸다. 저녁 알림은 풀지 않는다(이슈 #20794)."""
    disposition.run_digest(conn, _t(days=1), emit=lambda *a, **k: (True, ""))
    assert _events(conn) == []
    ok, line = disposition.run_release(conn, _t(days=1))
    assert ok and "풀림 2" in line, line
    assert [e["kind"] for e in _events(conn)] == ["release", "release"] and pokes == [1]


# ── 띄움 막기의 사유 ───────────────────────────────────────────────────

@pytest.fixture
def held_fragment(conn, coord_issue):
    """원장 「대기」 행과 합격선이 있는 조각 — 표식만 빼면 `launch_gate` 를 지나간다."""
    fid = tracker.create(conn, "가 하위 이슈", size="M", parent_id=coord_issue, tags=HOLD_TAGS)
    tracker.update(conn, coord_issue, body=issues._apply_marked(
        "", ledger.BEGIN, ledger.END, ledger.HEAD,
        TABLE_HEAD + f"| #{fid} | 가 하위 이슈 | — | claude-home:a | opus·high | 대기 |"))
    tracker.update(conn, fid, body=issues.apply_scope("", "가 하위 이슈 합격선"))
    return fid


def _ledger_state(conn, cid, fid, state):
    tracker.update(conn, cid, body=issues._apply_marked(
        "", ledger.BEGIN, ledger.END, ledger.HEAD,
        TABLE_HEAD + f"| #{fid} | 가 하위 이슈 | — | claude-home:a | opus·high | {state} |"))


def test_launch_gate_names_the_hold(conn, held_fragment):
    ok, why, _, _ = coord.launch_gate(conn, held_fragment)
    assert not ok and why == (f"조정 하위 이슈 #{held_fragment} 은 위임대기가 풀리면 띄운다 — 보류 풀림 사건이 온다")


def test_launch_gate_passes_once_released(conn, held_fragment):
    tracker.claim_issue_tag(conn, held_fragment, disposition.HOLD_TAG)
    tracker.claim_issue_tag(conn, held_fragment, tracker.NO_LAUNCH_TAG)
    ok, why, model, effort = coord.launch_gate(conn, held_fragment)
    assert ok and (model, effort) == ("opus", "high"), why


def test_launch_gate_hold_comes_after_parked(conn, held_fragment):
    """순서: 보관 검사 뒤, 조각 판정 앞."""
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?", ("2999-01-01", held_fragment))
    conn.commit()
    assert "보관 중" in coord.launch_gate(conn, held_fragment)[1]


def test_launch_gate_hold_comes_before_fragment_check(conn, held_fragment, coord_issue):
    """위임대기 조각은 원장 판정보다 앞에서 위임대기로 거절된다 — 원장 행이 「계획」이어도 「풀린다」다."""
    _ledger_state(conn, coord_issue, held_fragment, "계획")      # 원장 판정까지 가면 「「대기」만 띄운다」
    ok, why, _, _ = coord.launch_gate(conn, held_fragment)
    assert not ok and why == f"조정 하위 이슈 #{held_fragment} 은 위임대기가 풀리면 띄운다 — 보류 풀림 사건이 온다"


def test_launch_gate_held_non_fragment_is_not_a_fragment(conn):
    """위임대기 표식이 있어도 조정 이슈의 조각이 아니면(보통 「등록만」 이슈) 「조각이 아니다」다 — 보류 풀림 사건이
    오지 않는 이슈에 「조각 … 사건이 오면 띄운다」를 말하면 거짓이다(최종 리뷰 M3)."""
    plain = tracker.create(conn, "보통 위임 이슈", size="S", tags=HOLD_TAGS)
    ok, why, _, _ = coord.launch_gate(conn, plain)
    assert not ok and why == f"#{plain} 는 조정 하위 이슈가 아니다(부모가 조정 이슈가 아니다)", why
    child = tracker.create(conn, "보통 이슈의 자식", size="S", parent_id=plain, tags=HOLD_TAGS)
    ok, why, _, _ = coord.launch_gate(conn, child)
    assert not ok and why == f"#{child} 는 조정 하위 이슈가 아니다(부모가 조정 이슈가 아니다)", why


def test_launch_gate_unheld_fragment_path_unchanged(conn, held_fragment, coord_issue):
    """표식이 없는 조각은 종전 길 그대로 — 원장 판정까지 간다."""
    tracker.claim_issue_tag(conn, held_fragment, disposition.HOLD_TAG)
    tracker.claim_issue_tag(conn, held_fragment, tracker.NO_LAUNCH_TAG)
    _ledger_state(conn, coord_issue, held_fragment, "계획")
    ok, why, _, _ = coord.launch_gate(conn, held_fragment)
    assert not ok and why == f"원장의 #{held_fragment} 상태가 「계획」다 — 「대기」만 띄운다", why


def test_event_label_and_kinds_agree():
    assert set(coord.EVENT_LABEL) == set(tracker.COORD_EVENT_KINDS)
    assert coord.EVENT_LABEL["release"] == "보류 풀림"


# ── 요약의 자가 승인 수 ────────────────────────────────────────────────

def test_digest_counts_self_approval(conn, coord_issue):
    tracker.set_src(disposition.SRC_KIND, disposition.APPROVE_KIND, "cccccccc")
    try:
        tracker.add_log(conn, coord_issue, f"{disposition.HEAD} 자가 승인 안3 → #99 「로그 화면 정렬」")
    finally:
        tracker.clear_src()
    tracker.add_log(conn, coord_issue, f"{disposition.HEAD} 자가 승인 안4 → #98 「흉내」")   # 출처 direct — 안 센다
    d = disposition.digest(conn, _t(days=-1), _t())
    assert d["counts"]["자가 승인"] == 1 and d["items"] == 1
    assert "자가 승인 1" in d["body"].splitlines()[0]
