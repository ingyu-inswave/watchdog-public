"""#703 — 칩 계산식(spec §4.1). 판정 순서가 곧 계약이다."""
import tracker


def _row(**kw):
    base = {"id": 1, "state": "open", "owner": "", "tags": ""}
    base.update(kw)
    return base


def test_hold_is_mine_even_when_owner_empty():
    """실측 12/12 — hold 는 전부 owner='' 다. owner 를 먼저 보면 이 12건이
    ⬜ 로 서서 판정 큐가 43에서 55로 부푼다."""
    assert tracker.triage_chip(_row(state="hold"), [], []) == ("mine", "보류")


def test_owner_empty_is_untriaged():
    assert tracker.triage_chip(_row(), [], []) == ("untriaged", "")


def test_open_decision_is_mine():
    chip, reason = tracker.triage_chip(
        _row(owner="claude"), [{"title": "N 기본값 2 가 맞나"}], [])
    assert chip == "mine"
    assert "N 기본값 2 가 맞나" in reason


def test_open_dep_is_wait():
    assert tracker.triage_chip(_row(owner="claude"), [], [367]) == ("wait", "#367 대기")


def test_wait_push_tag_is_wait():
    chip, reason = tracker.triage_chip(_row(owner="claude", tags="wait:push"), [], [])
    assert (chip, reason) == ("wait", "push 대기")


def test_wait_merge_tag_is_wait():
    chip, reason = tracker.triage_chip(_row(owner="claude", tags="wait:merge"), [], [])
    assert (chip, reason) == ("wait", "머지 대기")


def test_owner_me_is_mine():
    assert tracker.triage_chip(_row(owner="me"), [], []) == ("mine", "내가 함")


def test_owner_claude_clean_is_ready():
    assert tracker.triage_chip(_row(owner="claude"), [], []) == ("ready", "")


# --- 순서 경계 ---

def test_hold_beats_open_dep():
    """hold + 열린 dep → 🙋(보류)가 이긴다. 규칙 1 이 맨 위다."""
    assert tracker.triage_chip(_row(state="hold"), [], [367]) == ("mine", "보류")


def test_decision_beats_dep():
    """열린 결정은 사람이 지금 답할 수 있다 — 의존보다 위다."""
    chip, _ = tracker.triage_chip(_row(owner="claude"), [{"title": "질문"}], [367])
    assert chip == "mine"


def test_dep_beats_owner_me():
    """의존이 안 풀린 동안은 사람이 직접 해도 못 한다 — ⛔ 가 이긴다."""
    assert tracker.triage_chip(_row(owner="me"), [], [367]) == ("wait", "#367 대기")


def test_untriaged_beats_decision():
    """판정 전이면 결정이 있어도 ⬜ 다 — 먼저 할 일은 판정이다."""
    assert tracker.triage_chip(_row(), [{"title": "질문"}], []) == ("untriaged", "")


def test_multiple_deps_names_the_first():
    chip, reason = tracker.triage_chip(_row(owner="claude"), [], [367, 375])
    assert chip == "wait"
    assert "#367" in reason


def test_chip_vocabulary_is_closed():
    """어휘를 늘리면 화면·배치가 모르는 값을 만난다."""
    assert tracker.CHIPS == ("ready", "wait", "mine", "untriaged")
    assert set(tracker.CHIP_LABEL) == set(tracker.CHIPS)
    assert set(tracker.CHIP_ICON) == set(tracker.CHIPS)


def test_end_kind_vocabulary_is_closed():
    assert tracker.END_KINDS == ("완료", "절단", "인계")
