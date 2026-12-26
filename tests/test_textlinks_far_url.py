"""글 속 `localhost`(이슈 #20676) — 쓴 PC 의 포트이고, 누가 썼는지 모르면 관제소의 같은 포트로 짐작하지 않는다."""
import config
import decisions
import mdrender
import mirror
import pytest
import sessguard
import textlinks
import tracker
import ui
from test_textlinks_far import HERE, W1, _by, far, lab  # noqa: F401 — 관제소와 w1 의 세션 한 벌

URL = "http://localhost:5173/a?b=1&c=2#d"


def test_a_loopback_address_is_the_writers_port(far, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    plain = textlinks.esc(URL)
    assert plain == ui.esc_links(URL) and f'href="{ui.esc(URL)}"' in plain
    with _by(HERE):
        assert textlinks.esc(URL) == plain and mdrender._md_inline(f"[화면]({ui.esc(URL)})") == f'<a href="{ui.esc(URL)}" target="_blank" rel="noopener">화면</a>'
    at = 'href="/wd/offsite/http@w1/localhost:5173/a?b=1&amp;c=2#d"'
    with _by(W1):
        html = textlinks.esc(URL)
        assert at in html and ui.as_written(ui.esc(URL)) in html
        assert at in textlinks.html(ui.esc(URL)) and at in mdrender._md_inline(f"[화면]({ui.esc(URL)})")
        assert textlinks.url_at("https://127.0.0.1") == "/offsite/https@w1/127.0.0.1:443/"
        assert textlinks.url_at("http://[::1]:3/x") == "/offsite/http@w1/[::1]:3/x"
        for other in ("https://example.com/a", "http://192.0.2.8:5173/a"):
            assert textlinks.url_href(other) == other, "주소로 적은 것은 누가 썼든 그 주소다"
        assert at in decisions.see_html([("화면", URL)])
    with _by("cccccccc"):
        for html in (textlinks.esc(URL), mdrender._md_inline(f"[화면]({ui.esc(URL)})"), decisions.see_html([("화면", URL)])):
            assert "href" not in html and "localhost:5173" in html


def test_the_consoles_own_loopback_address_stays(far, monkeypatch):  # noqa: F811
    """관제소 주소가 루프백이어도 작업자의 글이 관제소의 화면을 가리킨 링크는 그대로이고, 바깥으로 낼 때 `localhost` 글자가 관제소의 포트로 안 바뀐다."""
    monkeypatch.setattr(config, "OPS_SVC_BASE", "http://localhost:8097")
    with _by(W1):
        assert textlinks.url_href("http://localhost:8097/issues") == "http://localhost:8097/issues"
        far_html = textlinks.esc(URL)
    with _by("cccccccc"):
        unknown = textlinks.esc(URL)
    for html in (far_html, unknown):
        assert config._rewrite(html.encode(), "https://out.example", "text/html").decode() == html
    assert "/offsite/http/localhost:5173/a" in config._rewrite(textlinks.esc(URL).encode(), "https://out.example", "text/html").decode()


@pytest.mark.parametrize("url", ["http://localhost:8097/issues", "http://[::1]:8097/issues", "http://0.0.0.0:8097/issues"])
def test_another_spelling_of_the_consoles_loopback_address_is_the_console(far, monkeypatch, url):  # noqa: F811
    monkeypatch.setattr(config, "OPS_SVC_BASE", "http://127.0.0.1:8097")
    for who in (_by(W1), _by("cccccccc")):
        with who:
            assert textlinks.url_href(url) == url


def test_alone_the_links_are_the_same_and_ask_nothing(lab, monkeypatch):  # noqa: F811
    lab.session(HERE, "")
    lab.fresh()
    sessguard.has_far()                                   # 「세션 행에 다른 PC 가 있나」는 프로세스에 한 번이다
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("DB 를 열었다"))
    looks, real = [], mirror.pcs
    monkeypatch.setattr(mirror, "pcs", lambda *a, **k: looks.append(1) or real(*a, **k))
    text = f"{URL} https://example.com/a"
    plain, pair = ui.esc_links(text), [("화면", URL)]
    see = decisions.see_html(pair)
    for who in (_by(HERE), _by("cccccccc"), textlinks.by(None), textlinks.by_row({"src_kind": "cli", "src_session": ""})):
        with who:
            assert textlinks.esc(text) == plain and textlinks.html(ui.esc(text)) == plain and decisions.see_html(pair) == see
    assert len(looks) <= 1 and f'href="{ui.esc(URL)}"' in see
