"""「만든 순」이 비었을 때의 글(이슈 #20619) — 푼 것이 없으면 「필터 지우기」를 세우지 않는다."""
import made_view as mv


def _body(**kw):
    return mv.render_rows({k: [v] for k, v in kw.items()}, today="2026-12-04")[1]


def test_empty_tracker_does_not_blame_a_filter():
    h = _body()
    assert "아직 이슈가 없다" in h and "필터 지우기" not in h and "이 필터에" not in h


def test_empty_tracker_with_a_state_filter_still_offers_the_way_out():
    assert "필터 지우기" in _body(state="hold")
