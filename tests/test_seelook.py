"""seelook — 결정 카드에 단 주소를 올리기 전에 폰 폭으로 열어 보기(이슈 #20827)."""
import functools
import http.server
import json
import os
import runpy
import shutil
import subprocess
import sys
import threading

import pytest

import config
import seelook

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
BASE = "https://192.0.2.9:8097"
KEY = "0123456789abcdef0123456789abcdef"


def test_targets_are_isolated_documents_and_this_machines_ports(monkeypatch):
    monkeypatch.setattr(config, "port_origin", lambda s, h, pc="": f"{s}://{h}" if h == "192.0.2.9:5173" else None)
    text = (f"[결정 필요] 시안을 본다 — 볼 것: 시안 {BASE}/show/{KEY}/ — 볼 것: 캡처 /show/{KEY}/a.png#x. "
            f"— 표는 {BASE}/issues/12 와 {BASE}/code/w/main/blob/a.md 다 — 볼 것: 앱 http://192.0.2.9:5173/x?y=1 — 볼 것: 바깥 https://example.com/ "
            f"— 볼 것: 글 {BASE}/code/w/main/preview/a/index.html — 볼 것: 옛것 http://192.0.2.9:5173/z (사내 전용)")
    assert seelook.targets(text, BASE + "/") == [f"{BASE}/show/{KEY}/", f"{BASE}/show/{KEY}/a.png", "http://192.0.2.9:5173/x?y=1",
                                                 f"{BASE}/code/w/main/preview/a/index.html"]


@pytest.mark.parametrize("tail", ["에서 본다", ")을 본다", "**", " · 리포트", "」", "…", ", 그리고", ":"])
def test_words_after_a_link_are_not_the_link(tail):
    """조사나 괄호가 붙은 주소를 열면 404 라 멀쩡한 카드를 막는다 — 화면의 링크 규칙과 같은 자리에서 끊는다."""
    url = f"{BASE}/show/{KEY}/index.html"
    assert seelook.targets(f"시안은 ({url}{tail}", BASE) == [url]
    assert seelook.targets(f"설명은 {BASE}/show/…/ 와 /show/<열쇠>/ 꼴이다", BASE) == []


def _row(verdict, why=(), notes=()):
    return {"url": f"{BASE}/show/{KEY}/", "verdict": verdict, "why": list(why), "notes": list(notes), "shot": ""}


@pytest.mark.parametrize("got, refused, said", [
    (([_row("ok")], ""), "", ""),
    (([_row("ok", notes=["스크립트 오류: x"])], ""), "", "스크립트 오류: x"),
    (([_row("bad", ["화면이 비었다"])], ""), "화면이 비었다", ""),
    (([_row("unknown", ["HTTP 401"])], ""), "", "HTTP 401"),
    (([], "Playwright 모듈이 없다"), "", "Playwright 모듈이 없다"),
])
def test_only_what_a_person_cannot_see_blocks_the_card(got, refused, said):
    refusal, notes = seelook.gate(f"볼 것: 시안 {BASE}/show/{KEY}/", BASE, opener=lambda urls: got)
    assert (refused in refusal) and bool(refusal) == bool(refused)
    assert said in "\n".join(notes)
    if refusal:
        assert f"{BASE}/show/{KEY}/" in refusal and "--no-look" in refusal


def test_text_without_documents_opens_nothing():
    def never(urls):
        raise AssertionError(urls)
    assert seelook.gate(f"배경 {BASE}/issues/3 — https://example.com", BASE, opener=never) == ("", [])


# ── 두 명령이 올리기 전에 부른다 ─────────────────────────────────────────────

@pytest.fixture
def cli(monkeypatch):
    """콘솔 없이 `issue-ask`·`issue-log` 를 돌린다 → (돌리기, 보낸 경로들). 화면은 늘 빈 것으로 나온다."""
    sent = []

    class _Answer:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return b"[]"

    monkeypatch.setattr(config, "cli_token", lambda: ("t", BASE))
    monkeypatch.setattr(config, "cli_request", lambda name, path, **kw: sent.append(path) or _Answer())
    monkeypatch.setattr(seelook, "look", lambda urls, timeout=0: ([_row("bad", ["화면이 비었다"])], ""))

    def run(name, *args):
        sent.clear()
        monkeypatch.setattr(sys, "argv", [name, *args])
        try:
            runpy.run_path(os.path.join(ROOT, "bin", name), run_name="__main__")
        except SystemExit as e:
            return str(e.code or "")
        return ""
    return run, sent


ASK = ("7", "--title", "시안대로 만들까", "--goal", "목록을 보기 쉽게 한다", "--bg", "목록 시안을 두 가지로 그렸다",
       "--see", f"시안 => {BASE}/show/{KEY}/", "--opt", "가 => 된다", "--opt", "나 => 안 된다", "--pick", "1", "--why", "싸다")


def test_issue_ask_refuses_a_blank_mockup(cli):
    run, sent = cli
    assert "화면이 비었다" in run("issue-ask", *ASK)
    assert not [p for p in sent if p.endswith("/log")]
    assert run("issue-ask", *ASK, "--no-look", "빈 화면을 고르는 결정이다") == ""
    assert [p for p in sent if p.endswith("/log")] == ["/issues/7/log"]


def test_issue_log_looks_only_at_decisions(cli):
    run, sent = cli
    link = f"{BASE}/show/{KEY}/"
    assert run("issue-log", "7", f"[회차 1] 시안 {link}") == "" and sent == ["/issues/7/log"]
    assert "화면이 비었다" in run("issue-log", "7", f"[결정 필요] 시안 {link}") and sent == []
    assert run("issue-log", "7", f"[결정 필요] 시안 {link}", "--no-look", "일부러") == "" and sent == ["/issues/7/log"]
    assert "usage" in run("issue-log", "7", "글", "--no-look") and sent == []


# ── 진짜로 열어 본다 ─────────────────────────────────────────────────────────

PAGES = {
    "good.html": "<h1>시안</h1><iframe src=ok.html width=390 height=300></iframe>",
    "ok.html": "<p>가</p>",
    "late.html": "<div id=a></div><script>setTimeout(()=>{a.textContent='늦게 그린 화면'},2500)</script>",
    "blank.html": "",
    "white.html": "<p style='color:#fff'>안 보이는 글</p>",
    "frame.html": "<h1>시안</h1><iframe src=blank.html width=390 height=600></iframe>",
    "wrote.html": "<h1>시안</h1><iframe id=f sandbox width=390 height=600></iframe><script>f.contentDocument.open()</script>",
    "img.html": "<h1>시안</h1><img src=no.png>",
    "inner.html": "<h1>시안</h1><iframe src='http://127.0.0.2:9/x' width=390 height=600></iframe>",
    "hidden.html": "<h1>시안</h1><iframe src=blank.html style='display:none'></iframe><img src=no.png style='display:none'>",
}


@pytest.mark.skipif(not (os.path.exists(PW) and shutil.which("node")), reason="Playwright·node 가 없다")
def test_capture_look_tells_blank_from_drawn(tmp_path):
    for name, body in PAGES.items():
        (tmp_path / name).write_text(f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>{body}",
                                     encoding="utf-8")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(tmp_path)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_port}"
        r = subprocess.run([sys.executable, seelook.CAPTURE, "look", "--json",
                            *(x for n in [*PAGES, "none.html"] for x in ("--url", f"{base}/{n}"))], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        got = {x["url"].rsplit("/", 1)[1]: x for x in json.loads(r.stdout)}
    finally:
        srv.shutdown()
        srv.server_close()
    assert {n for n, x in got.items() if x["verdict"] == "ok"} == {"good.html", "ok.html", "late.html", "hidden.html"}, got
    assert {n for n, x in got.items() if x["verdict"] == "bad"} == {"blank.html", "white.html", "frame.html", "wrote.html", "img.html",
                                                                   "inner.html", "none.html"}
    why = {n: " ".join(x["why"]) for n, x in got.items()}
    assert "화면이 비었다" in why["blank.html"] and "iframe" in why["frame.html"] and "no.png" in why["img.html"]
    assert "사내 주소" in why["inner.html"] and "404" in why["none.html"]
    assert "srcdoc" in why["wrote.html"]


@pytest.mark.skipif(not (os.path.exists(PW) and shutil.which("node")), reason="Playwright·node 가 없다")
def test_a_page_that_never_ends_leaves_no_browser(tmp_path):
    """안 끝나는 스크립트 — 시한에 node 와 브라우저가 함께 끝난다."""
    page = tmp_path / "loop.html"
    page.write_text("<p>가</p><script>setTimeout(()=>{for(;;);},50)</script>", encoding="utf-8")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    seen = []

    def kids(pid):
        out = subprocess.run(["ps", "-eo", "pid=,ppid="], capture_output=True, text=True).stdout.split()
        tree = dict(zip(map(int, out[::2]), map(int, out[1::2])))
        found = [k for k, v in tree.items() if v == pid]
        return found + [x for k in found for x in kids(k)]
    real = seelook._stop
    try:
        def stop(p):
            seen.extend(kids(p.pid))
            real(p)
        seelook._stop = stop
        got, why = seelook.look([f"http://127.0.0.1:{srv.server_port}/loop.html"], timeout=9)
    finally:
        seelook._stop = real
        srv.shutdown()
        srv.server_close()
    assert got == [] and "9초" in why and len(seen) > 2             # node 와 브라우저가 떠 있었다
    for _ in range(100):
        left = [k for k in seen if os.path.exists(f"/proc/{k}") and open(f"/proc/{k}/stat").read().rsplit(")", 1)[1].split()[0] != "Z"]
        if not left:
            break
        threading.Event().wait(0.1)
    assert left == []
