"""격리 머리 한 벌(이슈 #20059 판 1, 설계서 4.2) — `isolate.csp`·`isolate.cors_headers`."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import isolate  # noqa: E402

FRONT = "https://h/watchdog/c/a/~t/screen/r/s/"


def test_csp_is_the_design_header_verbatim():
    assert isolate.csp(FRONT) == (
        "sandbox allow-scripts allow-forms allow-modals allow-downloads allow-popups; "
        f"default-src {FRONT} https: 'unsafe-inline' 'unsafe-eval' data: blob:; "
        f"connect-src {FRONT}; frame-src {FRONT} blob:; form-action {FRONT}; base-uri 'none'")


def test_csp_never_allows_same_origin_and_connects_only_to_front():
    csp = isolate.csp(FRONT)
    assert "allow-same-origin" not in csp
    assert f"connect-src {FRONT};" in csp
    assert "allow-top-navigation" not in csp


def test_cors_headers_expose_every_name():
    h = dict(isolate.cors_headers(["Content-Type", "X-A"]))
    assert h["Access-Control-Allow-Origin"] == "*"
    assert h["Access-Control-Expose-Headers"] == "Content-Type, X-A"
    assert isinstance(isolate.cors_headers(("A",)), tuple)
