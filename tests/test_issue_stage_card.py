"""정보 면(`/issues/<n>`)에는 단계 카드가 없다(#20283, 화면 마킹 #20282 「이거 필요없어 보임」).

옛 카드(#20145 판 2 작업 9)는 「이 이슈의 단계」·「이번 회차가 한 일」을 본문 열 맨 앞에 실었다. 같은 단계를 목록 행과
동작 판(`flow_view.render_panel`)이 이미 보이므로 상세에서 걷었다 — 단계 낱말 시험은 동작 판 쪽(`test_workspan_detail.py`)이 잰다."""
import datetime

import pytest

import flow_view as fv
import issues
import merge_queue
import next_view as nv
import sessionlist
import tracker
from helpers import fake_sessions


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    fake_sessions(monkeypatch)
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    monkeypatch.setattr(issues, "repo_facts", lambda conn, row, rows=None: (None, []))


def _mk(conn, title, **kw):
    kw.setdefault("size", "S")
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, title, **kw)
    finally:
        tracker.clear_src()


def test_detail_has_no_stage_card(conn):
    a = _mk(conn, "단계 볼 것")
    tracker.update(conn, a, state="doing")
    code, page = issues.render_issue_detail("tok", a)
    assert code == 200
    assert 'id="stages"' not in page and "id-stage" not in page
    assert fv.RUN_DID not in page
    # 같은 단계는 동작 판이 보인다
    assert fv.LADDER in fv.render_panel("tok", a, now=datetime.datetime.now())[1]


def test_stage_card_and_sink_are_gone():
    assert not hasattr(fv, "stage_card")
    with pytest.raises(TypeError):
        nv.render_head_for(None, 1, token="tok", sink={})


def test_render_head_for_keeps_shape(conn):
    a = _mk(conn, "꼴 그대로")
    line, fold, out = nv.render_head_for(conn, a, token="tok")
    assert isinstance(line, str) and isinstance(fold, str) and isinstance(out, bool)
