import re
import config
import ui


def _render(path, **kw):
    ui.set_request_path(path)
    try:
        return ui.page("제목", "<p>본문</p>", **kw)
    finally:
        ui.set_request_path(None)


def _body(h):
    return re.search(r"<body[^>]*>", h).group(0)


def test_level_two_carries_attrs_and_back_button():
    h = _render("/merge/40/gate", active="/merge")
    assert ' data-stage="2" data-parent="/merge" data-stage-name="제목"' in _body(h)
    top = h[h.index('<div class="top"'):]
    assert top.index('class="stg-back"') < top.index("<h1>")
    assert 'href="/merge" data-stage-back aria-label="뒤로 — 머지 큐"' in top


def test_root_has_empty_parent_and_no_button():
    h = _render("/issues", active="/issues")
    assert ' data-stage="1" data-parent=""' in _body(h)
    assert 'class="stg-back"' not in h


def test_no_button_in_panel_or_slot_but_attrs_stay():
    ui.set_slot(True)
    try:
        h = _render("/issues/12/report/3", active="/issues")
    finally:
        ui.set_slot(False)
    assert 'data-stage="3"' in _body(h) and 'class="stg-back"' not in h
    h = _render("/issues/12/report/3", active="/issues", chrome=False)
    assert 'data-stage="3"' in _body(h) and 'class="stg-back"' not in h


def test_outside_request_is_unchanged():
    assert "data-stage" not in ui.page("x", "")


def test_stage_attrs_and_back_button_under_relay_prefix():
    config.set_request_base("/watchdog/c/alice")
    try:
        h = _render("/issues/12", active="/issues")
    finally:
        config.set_request_base(None)
    assert 'data-parent="/issues"' in _body(h)                      # 접두 없음
    assert 'href="/watchdog/c/alice/issues" data-stage-back' in h  # 접두 있음
