"""`web/photosend.js`(이슈 #20792) — 사진 안의 찍은 때와 방향 읽기, 줄이는 크기, 손대지 않고 보낼 것 고르기, 그리고 한 장씩 올리며 다시 하는
차례. 그림을 여는 것은 브라우저의 몫이라 여기서는 그대로 보내는 JPEG 만 쓴다(굽기는 라이브에서 잰다). node 가 없으면 건너뛴다."""
import base64
import json
import struct

import ui
from test_sessionchat_js import _node

SHOT = b"2027:01:04 15:02:33\0"


def tiff(le, at=SHOT, turn=None):
    """IFD0(방향, EXIF 자리)와 EXIF 표(DateTimeOriginal) 하나씩."""
    e = "<" if le else ">"
    rows = ([struct.pack(e + "HHIHH", 0x0112, 3, 1, turn, 0)] if turn else []) + ([None] if at else [])
    exif = 8 + 2 + 12 * len(rows) + 4
    if at:
        rows[-1] = struct.pack(e + "HHII", 0x8769, 4, 1, exif)
    out = (b"II*\0" if le else b"MM\0*") + struct.pack(e + "I", 8) + struct.pack(e + "H", len(rows)) + b"".join(rows) + bytes(4)
    if at:
        out += struct.pack(e + "H", 1) + struct.pack(e + "HHII", 0x9003, 2, len(at), exif + 18) + bytes(4) + at
    return out


def jpeg(w=1200, h=900, exif=None, fill=b""):
    app1 = b"" if exif is None else b"\xff\xe1" + struct.pack(">H", 8 + len(exif)) + b"Exif\0\0" + exif
    return (b"\xff\xd8\xff\xe0\x00\x10JFIF\0" + bytes(9) + app1 + b"\xff\xc0\x00\x11\x08" + struct.pack(">HH", h, w) + bytes(10)
            + b"\xff\xda\x00\x02" + fill + b"\xff\xd9")


def heic(exif):
    return b"\0\0\0\x18ftypheic" + bytes(12) + b"infeExif elsewhere" + b"\0\0\0\x06Exif\0\0" + exif


def _run(body, **data):
    """`body` 의 `F` 에 바이트(`Uint8Array`)와 값이 든다. `return` 한 것을 낸다."""
    pack = {k: {"b": base64.b64encode(v).decode()} if isinstance(v, bytes) else v for k, v in data.items()}
    return _node("var window = globalThis;\n" + ui.FEEL_JS + "\n" + ui.PHOTOSEND_JS + "\nvar S = window.WdPhotoSend, P = S.pure, F = " + json.dumps(pack)
                 + ";\nObject.keys(F).forEach(function(k){ if(F[k] && F[k].b)F[k] = new Uint8Array(Buffer.from(F[k].b, 'base64')); });\n"
                 "function file(b, at){ var f = new Blob([b]); f.lastModified = at; return f; }\n"
                 "(async function(){" + body + "})().then(function(v){ console.log(JSON.stringify(v)); process.exit(0); }, function(e){ console.error(e); process.exit(1); });")


def test_taken_at_reads_both_byte_orders_and_falls_back_to_the_file():
    got = _run("var t = new Date(2026, 4, 6, 7, 8, 9).getTime(), out = {};"
               "for (var k of Object.keys(F)) out[k] = await S.takenAt(file(F[k], t)); return out;",
               little=jpeg(exif=tiff(True)), big=jpeg(exif=tiff(False, turn=6)), none=jpeg(), heic=heic(tiff(False)),
               zero=jpeg(exif=tiff(True, at=b"0000:00:00 00:00:00\0")), nodate=jpeg(exif=tiff(True, at=b"2027:02:31 10:00:00\0")),
               cut=jpeg(exif=tiff(True))[:60], short=b"\xff\xd8", empty=b"")
    shot, own = "2027-01-04T15:02:33", "2026-05-06T07:08:09"
    assert got == {"little": shot, "big": shot, "heic": shot, "none": own, "zero": own, "nodate": own, "cut": own, "short": own, "empty": own}


def test_the_turn_mark_is_read_and_junk_means_none():
    got = _run("var out = {}; for (var k of Object.keys(F)) out[k] = P.exif(F[k]).turn; return out;",
               six=jpeg(exif=tiff(True, turn=6)), eight=jpeg(exif=tiff(False, at=None, turn=8)), none=jpeg(exif=tiff(True)), junk=jpeg(exif=tiff(True, turn=99)))
    assert got == {"six": 6, "eight": 8, "none": 1, "junk": 1}


def test_fit_keeps_the_long_edge():
    assert _run("return [[4000,3000],[3000,4000],[1200,900],[3000,3000],[9000,2]].map(function(x){ return P.fit(x[0], x[1]); });") == [
        [3000, 2250], [2250, 3000], [1200, 900], [3000, 3000], [3000, 1]]


def test_only_a_ready_jpeg_goes_untouched():
    got = _run("var out = {}; for (var k of Object.keys(F)) out[k] = P.plain(F[k]); return out;",
               ready=jpeg(exif=tiff(True, turn=1)), wide=jpeg(w=3001), turned=jpeg(exif=tiff(True, turn=3)), png=b"\x89PNG\r\n\x1a\n" + bytes(40),
               heic=heic(tiff(True)), heavy=jpeg(fill=bytes(10 * 1024 * 1024)))
    assert got == {"ready": True, "wide": False, "turned": False, "png": False, "heic": False, "heavy": False}


_SEND = """
  var CALLS = [], steps = [], say = F.say.slice();
  setTimeout = (function(real){ return function(f, ms){ return real(f, ms > 100000 ? ms : 0); }; })(setTimeout);
  fetch = async function(u, o){
    CALLS.push([u.replace(/[0-9a-f]{32}/, function(x){ ids.add(x); return '<' + Array.from(ids).indexOf(x) + '>'; }), typeof o.body === 'string' ? JSON.parse(o.body) : o.body.size, o.headers['X-Watchdog-Token']]);
    var s = say.length ? say.shift() : 200;
    if(s === 0)throw new TypeError('net');
    if(s === 'html')return new Response('<html>로그인</html>', {status: 200});
    if(Array.isArray(s))return new Response(JSON.stringify(s[1]), {status: s[0]});
    return new Response(JSON.stringify(s === 200 ? {ok: true, go: '/meetings/m', line: '회의록에 붙었다'} : {error: 'x'}), {status: s});
  };
  var ids = new Set(), t = new Date(2027, 0, 4, 9, 0, 0).getTime(), two = [file(F.a, t), file(F.a, t)];
  function go(fs, to){ return S.send(fs, {to: to || 'meet:m', src: 'file', token: 'k', onStep: function(i, n){ steps.push(i + '/' + n); }}); }
"""


def _send(body, *say):
    return _run(_SEND + body, a=jpeg(exif=tiff(True)), say=list(say))


def test_send_goes_one_by_one_and_retries_the_same_id():
    got = _send("return [await go(two), CALLS, steps];", 0, 500, 200)
    size, at = len(jpeg(exif=tiff(True))), "?at=2027-01-04T15%3A02%3A33"
    assert got[0] == {"ok": True, "go": "/meetings/m", "line": "회의록에 붙었다"} and got[2] == ["1/2", "2/2"]
    assert got[1] == [[f"/app/share/photo/<0>/1{at}", size, "k"]] * 3 + [
        [f"/app/share/photo/<0>/2{at}", size, "k"], ["/app/share/photo/<0>", {"to": "meet:m", "src": "file"}, "k"]]


def test_a_refusal_stops_at_once_and_says_why():
    refused = [413, {"error": "many", "message": "사진은 하루 200장까지 받는다"}]
    assert _send("return [await go(two), CALLS.length];", refused) == [{"ok": False, "why": "사진은 하루 200장까지 받는다"}, 1]
    assert _send("return [await go(two), CALLS.length];", [403, {"error": "토큰 불일치"}]) == [{"ok": False, "why": "토큰 불일치"}, 1]
    assert _send("return [await go(two), CALLS.length];", 0, 0, 0) == [{"ok": False, "why": "지금 관제소에 안 닿는다"}, 3]
    assert _send("return (await go(two)).why;", "html") == "관제소가 받지 못했다"


def test_pressing_again_resumes_the_same_set_and_a_new_pick_starts_over():
    """답만 못 들은 채 다시 누르면 같은 id 의 「넣기」만 다시 간다. 자리나 고른 것이 바뀌면 새 묶음이다."""
    got = _send("var a = await go(two), n = CALLS.length, b = await go(two); return [a.ok, CALLS.slice(n).map(function(c){ return c[0]; }), b.ok];", 200, 200, 0, 0, 0)
    assert got == [False, ["/app/share/photo/<0>"], True]
    got = _send("await go(two); await go(two, 'memo'); await go(two.slice(0, 1), 'memo'); return ids.size;", 200, 200, 0, 0, 0, 200, 200, 0, 0, 0)
    assert got == 3
    got = _send("await go(two); await go(two); return ids.size;", [410, {"error": "gone", "message": "지운 사진 묶음이다"}])
    assert got == 2, "지운 묶음의 id 로는 다시 못 올린다"


def test_stop_ends_before_the_next_shot_and_before_the_commit():
    got = _send("var n = 0; var r = await S.send(two, {to: 'memo', src: 'share', token: 'k', stop: function(){ return n++ > 0; }}); return [r, CALLS.length];")
    assert got == [{"ok": False, "why": ""}, 1]
    got = _send("var n = 0; var r = await S.send(two, {to: 'memo', src: 'share', token: 'k', stop: function(){ return n++ > 1; }}); return [r.ok, CALLS.length];")
    assert got == [False, 2], "다 올린 뒤에도 「넣기」를 안 부른다"


def test_the_commit_is_announced_once_and_only_after_the_shots():
    got = _send("var seen = []; await S.send(two, {to: 'memo', src: 'share', token: 'k', onCommit: function(){ seen.push(CALLS.length); }}); return [seen, CALLS.length];")
    assert got == [[2], 3]


def test_what_cannot_be_a_photo_is_said_before_sending():
    got = _send("return [await go([]), await go(new Array(21).fill(two[0])), await go([file(new Uint8Array([1, 2, 3]), t)]), CALLS.length];")
    assert [g["why"] for g in got[:3]] == ["고른 사진이 없다", "사진은 한 번에 20장까지 받는다", "사진 1: 그림이 아니거나 깨져 읽지 못한다"] and got[3] == 0
