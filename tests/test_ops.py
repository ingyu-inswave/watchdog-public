"""핵심 동작 목록(`ops`, ⑧)의 허용 목록 계약 — 등록 안 된 이름은 KeyError 다.

옛 `test_ops_catalog` 의 일반 건 둘이다. 그 파일의 나머지(home 동작 다섯)는 판 C 가
개인 플러그인 트리의 home 플러그인 `tests/test_home_ops.py` 로 옮겼다."""
import pytest

import ops


def test_unknown_op_raises():
    with pytest.raises(KeyError):
        ops.get("rm-rf-root", params={})            # 허용목록 밖


def test_wg_bounce_removed():
    # 자기차단 토글은 제거됨 — 공유기 재부팅(home 의 router-reboot)으로 대체
    with pytest.raises(KeyError):
        ops.get("wg-bounce", params={})


import console  # noqa: E402
import ui  # noqa: E402


def test_call_op_with_params_gets_them_bound(monkeypatch):
    seen = []
    monkeypatch.setitem(ops.CATALOG, "x-p", {
        "tier": "soft", "params": {"key": "track"},
        "call": lambda key: seen.append(key) or ("/x", 0),
        "precheck": lambda key: "" if key == "a" else "아니다"})
    op = ops.get("x-p", {"key": "a"})
    assert op["call"]() == ("/x", 0) and seen == ["a"] and op["precheck"]() == ""
    assert ops.get("x-p", {"key": "b"})["precheck"]() == "아니다"
    with pytest.raises(ValueError):
        ops.get("x-p", {"key": "a b"})


def test_go_may_be_a_function_of_the_output():
    ops.check({"x-g": {"tier": "soft", "call": lambda: ("/a", 0), "go": lambda out: out}})
    with pytest.raises(ValueError, match="go"):
        ops.check({"x-h": {"tier": "soft", "call": lambda: ("/a", 0), "go": 3}})


@pytest.mark.parametrize("out, code", [("/retention/clean/a/b", 303), ("//evil.example/", 200)])
def test_handle_op_follows_go_function_only_inside(monkeypatch, out, code):
    monkeypatch.setattr(console, "_read_token", lambda: "T")
    monkeypatch.setitem(ops.CATALOG, "x-g", {"tier": "soft", "call": lambda: (out, 0), "go": lambda o: o})
    got, body = console.handle_op("T", "x-g", {}, False)
    assert got == code and (body == ui.url(out) if code == 303 else "실행됨" in body)


@pytest.mark.parametrize("out", ["/x\n", "/a\tb"])
def test_handle_op_go_control_chars_fall_back_to_done_page(monkeypatch, out):
    monkeypatch.setattr(console, "_read_token", lambda: "T")
    monkeypatch.setitem(ops.CATALOG, "x-g", {"tier": "soft", "call": lambda: (out, 0), "go": lambda o: o})
    got, body = console.handle_op("T", "x-g", {}, False)
    assert got == 200 and "실행됨" in body


def test_handle_op_go_function_raising_falls_back_to_done_page(monkeypatch):
    def boom(o):
        raise RuntimeError("x")
    monkeypatch.setattr(console, "_read_token", lambda: "T")
    monkeypatch.setitem(ops.CATALOG, "x-g", {"tier": "soft", "call": lambda: ("/a", 0), "go": boom})
    got, body = console.handle_op("T", "x-g", {}, False)
    assert got == 200 and "실행됨" in body
