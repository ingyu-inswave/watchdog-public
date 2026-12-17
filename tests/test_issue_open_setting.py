"""이슈 #20445 판 1 작업 1 — 설정 「이슈 목록에서 열기」(`issues.open_in`)와 목록 뿌리 표지."""
import defaults
import flow_view
import people
import tracker
import ui


def test_spec_shape():
    s = defaults.spec("issues.open_in")
    assert (s.group, s.kind, s.default, s.scope) == ("ui", "select", "pane", "person")
    assert [v for v, _ in s.options] == ["pane", "window", "page"]
    assert "issues.open_in" in people.PERSON_KEYS


def test_reader_falls_back_to_pane(tmp_path):
    conn = tracker.connect(str(tmp_path / "t.db"))
    assert flow_view.open_in(conn) == "pane"
    tracker.setting_set(conn, "issues.open_in", "window")
    assert flow_view.open_in(conn) == "window"
    tracker.setting_set(conn, "issues.open_in", "bogus")
    assert flow_view.open_in(conn) == "pane"        # 못 읽는 값은 공장값


def test_root_carries_open_in():
    html = flow_view.render_list([], open_in="window")
    assert 'data-open-in="window"' in html.split(">", 1)[0]
    assert "data-open-in" not in flow_view.render_list([]).split(">", 1)[0]


def test_window_root_carries_popout_size(monkeypatch):
    # 따로 창이면 목록 뿌리가 「따로 창 크기」를 든다(web/popout.js `features` 가 읽는다) — 머리 「따로 열기」 단추를 꺼도 선다. 다른 꼴은 그대로
    monkeypatch.setattr(ui, "_POP", {"btn": False, "size": "wide"})
    assert 'data-popout-size="wide"' in flow_view.render_list([], open_in="window").split(">", 1)[0]
    for m in ("pane", "page", None):
        assert "data-popout-size" not in flow_view.render_list([], open_in=m).split(">", 1)[0]
