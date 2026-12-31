"""`typingmark.py`(이슈 #20877 설계 4절) — 글 쓰는 중 때 하나, `GET /fresh?typing=1`, 그 신호를 싣는 문서 셋."""
import json
import os

import pytest

import console
import desk
import stageshell
import typingmark
import ui
from helpers import LiveConsole


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


def _put(text):
    os.makedirs(os.path.dirname(typingmark.path()), exist_ok=True)
    with open(typingmark.path(), "w", encoding="utf-8") as f:
        f.write(text)


def test_path_is_under_the_update_state_dir(home):
    assert typingmark.path() == str(home / "update" / "typing.json")


def test_fresh_for_ten_minutes_only():
    assert typingmark.FRESH_S == 600
    assert typingmark.recent(now=1000) is False           # 표시 없음
    typingmark.mark(now=1000)
    assert typingmark.recent(now=1000) is True
    assert typingmark.recent(now=1599) is True
    assert typingmark.recent(now=1600) is False
    assert typingmark.recent(now=999) is False            # 앞날 시각


def test_signals_within_ten_seconds_do_not_write_again():
    typingmark.mark(now=1000)
    typingmark.mark(now=1009)
    with open(typingmark.path(), encoding="utf-8") as f:
        assert json.load(f) == {"at": 1000}
    typingmark.mark(now=900)                               # 시계가 뒤로 갔으면 새로 적는다
    assert typingmark.recent(now=901) is True


def test_file_holds_only_the_time_and_leaves_no_temp_file():
    typingmark.mark(now=1000)
    typingmark.mark(now=1020)
    with open(typingmark.path(), encoding="utf-8") as f:
        assert json.load(f) == {"at": 1020}
    assert os.listdir(os.path.dirname(typingmark.path())) == ["typing.json"]


def test_default_now_is_the_wall_clock():
    typingmark.mark()
    assert typingmark.recent() is True


@pytest.mark.parametrize("text", ["", "{", "[]", "3", "{}", '{"at": "어제"}', '{"at": null}', '{"at": 1e999}',
                                  '{"at": NaN}', '{"at": 1' + "0" * 400 + "}", "[" * 100000])
def test_broken_file_reads_as_not_typing(text):
    _put(text)
    assert typingmark.recent(now=1000) is False


def test_mark_never_raises_when_it_cannot_write(home):
    home.mkdir(parents=True)
    (home / "update").write_text("폴더 자리에 파일")
    typingmark.mark(now=1000)
    assert typingmark.recent(now=1000) is False


# ── GET /fresh?typing=1 ──────────────────────────────────────────────

def _ops(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()
    except FileNotFoundError:
        return []


def test_fresh_typing_marks_answers_empty_204_and_stays_out_of_ops_log(tmp_path, monkeypatch):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    with LiveConsole() as c:
        assert c.get("/fresh?typing=1") == (204, "")
        assert typingmark.recent() is True
        assert _ops(log) == []


def test_fresh_without_typing_is_as_before(tmp_path, monkeypatch):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    with LiveConsole() as c:
        code, body = c.get("/fresh?since=0&boot=x")
        assert code == 200 and "seq" in json.loads(body)
    assert typingmark.recent() is False
    assert len(_ops(log)) == 1 and "/fresh" in _ops(log)[0]


# ── 싣는 문서 ────────────────────────────────────────────────────────

def test_shell_bundle_carries_typing_js_once():
    assert ui.TYPING_JS in ui.SHELL_JS_PARTS
    body = ui.shell_asset(ui.SHELL_JS_URL.rsplit("/", 1)[1])[0].decode()
    assert body.count("window.wdTyping=function") == 1


def test_shell_documents_carry_typing_js_once_before_the_call_script(monkeypatch):
    monkeypatch.setattr(ui, "call_on", lambda: True)      # 통화는 실릴 때 앞 통화를 이어받기도 한다 — 그보다 앞에 서야 한다
    tag = f'<script src="{ui.addr(ui.TYPING_JS_URL)}"></script>'
    call = f'<script src="{ui.addr(ui.CALL_JS_URL)}"></script>'
    for doc in (desk.render_shell("/issues", stamp=("b", 1)), stageshell.render_shell("/issues", stamp=("b", 1))):
        assert doc.count(tag) == 1 and doc.index(tag) < doc.index(call)
        assert ui.SHELL_JS_URL not in doc
