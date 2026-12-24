"""음성 메시지 라우트(이슈 #20346) — 올리기·조작·소리를 진짜 소켓으로 지나가며 잰다. 받아쓰기는 돌지 않는다(일만 선다)."""
import json
import re

import pytest

import chatstt
import console
import plugin_registry
import sessionchat_data as sd
import tracker
import voicefile
from helpers import LiveConsole
from test_chatstt import ONCE, WEBM, Stt
from test_sessionchat_routes import _multipart, _post
from test_talk_media_routes import _get

SOUND = b"\x1a\x45\xdf\xa3" + bytes(range(256)) * 300        # 한 번에 읽는 조각(64KB)보다 길다


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: (sd.live(), ""))
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setitem(plugin_registry.PROVIDERS, "stt", Stt())
    conn = tracker.connect()
    iid = sd.issue_with_session(conn)
    with LiveConsole() as c:
        yield c, conn, iid
    conn.close()


def _up(c, iid, audio=WEBM, token="tok", **kw):
    fields = {"token": token, "dur": "10", "then": "send", "sid": "", "once": ONCE, **kw}
    body, ctype = _multipart(fields, [("audio", "blob", audio)])
    st, h, out = _post(c.base, f"/issues/{iid}/sessionchat/voice", body, ctype)
    assert h["Content-Type"].startswith("application/json")
    return st, json.loads(out)


def _op(c, iid, op, cid, token="tok"):
    st, _h, out = _post(c.base, f"/issues/{iid}/sessionchat/voice/{op}", f"token={token}&id={cid}".encode(),
                        "application/x-www-form-urlencoded")
    return st, json.loads(out)


def _n(conn):
    return conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0]


def test_upload_drop_undo_delete_over_the_wire(live):
    c, conn, iid = live
    st, obj = _up(c, iid)
    assert st == 200 and set(obj) == {"ok", "state", "mid", "chat_id", "eta"} and obj["state"] == "stt"
    assert re.fullmatch(r"c[0-9a-f]{8}", obj["mid"])
    cid = obj["chat_id"]
    assert _up(c, iid)[1]["again"] is True and _n(conn) == 1
    assert _op(c, iid, "drop", cid)[1]["drop"] is True
    assert _op(c, iid, "undo", cid) == (200, {"ok": True, "state": "stt", "chat_id": cid})
    assert _op(c, iid, "again", cid)[0] == 409
    assert _op(c, iid, "delete", cid) == (200, {"ok": True, "deleted": cid})
    assert _n(conn) == 0 and voicefile.find(iid, cid) is None
    assert _op(c, iid, "nope", cid)[0] == 404                             # 없는 조작은 조작 라우트의 JSON 404


def test_upload_refusals_leave_nothing(live, monkeypatch):
    c, conn, iid = live
    assert _up(c, iid, token="bad") == (403, {"error": "토큰 불일치"})
    assert _op(c, iid, "drop", 1, token="bad")[0] == 403
    assert _up(c, iid, dur="0")[0] == 400 and _up(c, iid, audio=b"RIFF")[0] == 400
    assert _up(c, 99999)[0] == 404
    st, _h, out = _post(c.base, f"/issues/{iid}/sessionchat/voice", b"token=tok", "application/x-www-form-urlencoded")
    assert st == 400 and "error" in json.loads(out)
    monkeypatch.setitem(plugin_registry.PROVIDERS, "stt", Stt(up=False))
    assert _up(c, iid) == (503, {"error": chatstt.NO_STT})
    assert _n(conn) == 0


def test_body_cap_is_the_recording_cap_plus_the_form(live, monkeypatch):
    c, conn, iid = live
    path = f"/issues/{iid}/sessionchat/voice"
    assert console.post_max_bytes(path, "multipart/form-data") == 10 * 1024 * 1024 + 64 * 1024
    assert console.post_max_bytes(path + "/drop") == console.MAX_POST_BYTES
    monkeypatch.setattr(chatstt, "MAX_BYTES", 1024)
    st, obj = _up(c, iid, audio=WEBM + b"\0" * (70 * 1024))
    assert st == 413 and obj["error"] and _n(conn) == 0


def test_voice_paths_split_between_the_two_routes():
    name = lambda p: console.POST_ROUTES.resolve("POST", p).name        # noqa: E731 — 겹치면 resolve 가 던진다
    assert name("/issues/3/sessionchat/voice") == "/issues/<id>/sessionchat/voice"
    assert name("/issues/3/sessionchat/voice/drop") == "/issues/<id>/sessionchat/<op>"
    assert name("/issues/3/sessionchat/mark") == "/issues/<id>/sessionchat/mark"
    assert console.sessionchat_voice_ids("/issues/٣/sessionchat/voice") is None


def test_sound_full_range_and_missing(live):
    c, conn, iid = live
    cid = _up(c, iid, audio=SOUND)[1]["chat_id"]
    path, n = f"/issues/{iid}/sessionchat/voice/{cid}", len(SOUND)
    full, part, over = _get(c, path), _get(c, path, {"Range": "bytes=100-199"}), _get(c, path, {"Range": f"bytes={n}-"})
    assert full[0] == 200 and full[2] == SOUND
    assert part[0] == 206 and part[2] == SOUND[100:200] and part[1]["Content-Range"] == f"bytes 100-199/{n}"
    assert over[0] == 416 and over[1]["Content-Range"] == f"bytes */{n}"
    for r in (full, part):
        assert r[1]["Content-Type"] == "audio/webm" and r[1]["Cache-Control"] == "no-store"
        assert r[1]["X-Content-Type-Options"] == "nosniff" and r[1]["Accept-Ranges"] == "bytes"
    other = tracker.create(conn, "남의 이슈", size="S")
    assert _get(c, f"/issues/{other}/sessionchat/voice/{cid}")[0] == 404
    assert _get(c, f"/issues/{iid}/sessionchat/voice/99999")[0] == 404
    before = conn.execute("PRAGMA data_version").fetchone()[0]
    _get(c, path)
    assert conn.execute("PRAGMA data_version").fetchone()[0] == before    # GET 은 쓰지 않는다
    voicefile.remove(iid, cid)
    assert _get(c, path)[0] == 404
