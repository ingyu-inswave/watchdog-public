"""이슈 #20676 task 9 — 다른 PC 의 세션은 관제소 PC 의 파일 경로를 못 연다. 글이 가리키는 첨부를 먼저 놓고(`issue_file.place`) 경로를 그 PC 의
것으로 바꿔 보낸다. 작업자는 진짜 `errand.py serve` 다(`worker`, 첨부 폴더가 관제소와 다르다)."""
import base64
import contextlib
import fcntl
import hashlib
import json
import os
import re
import threading
import time

import pytest

import chatsched
import dispatch
import errand
import forcerelay
import imgcap
import inbox
import issue_file
import issue_file_view
import mirror
import peersock
import prompt_pieces
import sessionchat
import sessionwake
import tracker
from test_far_acts import RESUME, SOCK, far, road, still, wd, worker  # noqa: F401 — 픽스처
from test_far_callers import chat, fire, row, sched
from test_mirror_read import A, B, Pc, far_row, issue, local_record  # noqa: F401 — 픽스처


def attach(conn, iid, name="메모.log", data=b"hello", note=""):
    fid = issue_file.save(conn, iid, name, data, note)
    return fid, issue_file.path_for(iid, fid)


def there(worker, iid, fid, small=""):
    return worker.home / "files" / str(iid) / small / str(fid)


def puts(road):
    return [(a["path"], a["off"], len(base64.b64decode(a["data"]))) for n, a in road.did if n == "put"]


def test_가리킨_첨부를_놓고_경로만_그_PC_의_것으로_바꾼다(road, worker, conn):
    iid = issue(conn)
    fid, path = attach(conn, iid, data=b"abc" * 100)
    text = f"사람이 적은 {{{{wd_bin}}}} 글 {issue_file.FILES_DIR} 은 그대로\n- 메모.log → {path}\n끝: {path}. 다시"
    got = issue_file.place("w1", text)
    dst = there(worker, iid, fid)
    assert dst.read_bytes() == b"abc" * 100
    assert got == text.replace(path, str(dst))


def test_같은_것이_있으면_다시_안_보낸다(road, worker, conn):
    iid = issue(conn)
    _fid, path = attach(conn, iid)
    issue_file.place("w1", path)
    road.did.clear()
    assert issue_file.place("w1", path) != path
    assert [(off, n) for _p, off, n in puts(road)] == [(0, 0)]


def test_1MB_씩_잘라_보낸다(road, worker, conn):
    iid = issue(conn)
    data = os.urandom((2 << 20) + 500)
    fid, path = attach(conn, iid, data=data)
    issue_file.place("w1", path)
    assert [(off, n) for _p, off, n in puts(road)] == [(0, 0), (0, 1 << 20), (1 << 20, 1 << 20), (2 << 20, 500)]
    assert there(worker, iid, fid).read_bytes() == data


def test_줄인_사본을_가리키면_원본도_놓고_원본_폴더도_바꾼다(road, worker, conn):
    iid, other = issue(conn), issue(conn)
    fid, path = attach(conn, iid, "a.png", b"big" * 10)
    ofid, opath = attach(conn, other, "b.png", b"big2")
    for i, f in ((iid, fid), (other, ofid)):
        os.makedirs(os.path.dirname(issue_file.small_path(i, f)), exist_ok=True)
        with open(issue_file.small_path(i, f), "wb") as h:
            h.write(b"small")
    note = f"원본은 {os.path.dirname(path)} · {os.path.dirname(opath)}/<같은 번호>"
    got = issue_file.place("w1", f"{note}\n- a.png → {issue_file.small_path(iid, fid)}\n- b.png → {issue_file.small_path(other, ofid)}")
    root = str(worker.home / "files")
    assert got == (f"원본은 {root}/{iid} · {root}/{other}/<같은 번호>\n- a.png → {root}/{iid}/small/{fid}\n"
                   f"- b.png → {root}/{other}/small/{ofid}")
    assert there(worker, iid, fid).read_bytes() == b"big" * 10 and there(worker, iid, fid, "small").read_bytes() == b"small"
    assert there(worker, other, ofid).read_bytes() == b"big2"


def test_가리키지_않은_첨부는_안_가고_지운_첨부의_자리는_그대로다(road, worker, conn):
    iid, other = issue(conn), issue(conn)
    fid, path = attach(conn, iid)
    attach(conn, iid, "안 가리킨 것.log")
    attach(conn, other, "남의 것.log")
    gone_fid, gone = attach(conn, other, "지운 것.log")
    issue_file.delete(conn, other, gone_fid)
    got = issue_file.place("w1", f"{path} 옛 기록 {gone}")
    assert got == f"{there(worker, iid, fid)} 옛 기록 {gone}"
    assert {p for p, _o, _n in puts(road)} == {f"{iid}/{fid}"}


def test_본문이_없는_첨부는_이름을_대고_멈춘다(road, conn):
    iid = issue(conn)
    fid, path = attach(conn, iid, "사라진.log")
    os.remove(path)
    with pytest.raises(errand.Refused) as e:
        issue_file.place("w1", path)
    assert "w1" in str(e.value) and "사라진.log" in str(e.value) and f"#{iid}/{fid}" in str(e.value) and not road.did


@pytest.mark.parametrize("how", ["파일", "폴더"])
def test_첨부_폴더_밖을_가리키는_링크는_안_보낸다(road, conn, tmp_path, how):
    iid = issue(conn)
    fid, path = attach(conn, iid, "링크.log")
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / str(fid)).write_bytes(b"secret")
    if how == "파일":
        os.remove(path)
        os.symlink(tmp_path / "secret" / str(fid), path)
    else:
        os.remove(path)
        os.rmdir(os.path.dirname(path))
        os.symlink(tmp_path / "secret", os.path.dirname(path))
    with pytest.raises(errand.Refused) as e:
        issue_file.place("w1", path)
    assert e.value.code == "link" and "링크.log" in str(e.value) and not road.did


def test_작업자가_거절하면_파일과_PC_와_까닭을_댄다(road, conn):
    iid = issue(conn)
    _fid, path = attach(conn, iid, "큰.bin")
    road.say = lambda name, args: ("failed", {"code": "error", "reason": "첨부를 못 놓았다 — 남은 자리가 없다"})
    with pytest.raises(errand.Refused) as e:
        issue_file.place("w1", f"글 {path}")
    assert str(e.value).startswith("w1: 첨부 「큰.bin」") and "남은 자리가 없다" in str(e.value) and str(e.value).count("w1:") == 1
    assert e.value.attach and e.value.code == "error"


def test_닫힌_길은_away_다(road, conn):
    iid = issue(conn)
    _fid, path = attach(conn, iid)
    road.shut()
    road.shut = lambda: None
    with pytest.raises(errand.Refused) as e:
        issue_file.place("w1", path)
    assert e.value.code == "away" and sessionchat.put_off(_peer_error(e.value))


def _peer_error(cause):
    e = peersock.PeerError(f"refused: {cause}")
    e.__cause__ = cause
    return e


def test_화면에는_소켓_머리_없이_까닭을_보인다(road, conn):
    iid = issue(conn)
    _fid, path = attach(conn, iid, "큰.bin")
    road.say = lambda name, args: ("refused", {"code": "digest", "reason": "지문이 다르다"})
    with pytest.raises(errand.Refused) as e:
        issue_file.place("w1", path)
    why = sessionchat.post_why(_peer_error(e.value))
    assert why == str(e.value) and sessionchat.SOCKET_FAIL not in why and not sessionchat.put_off(_peer_error(e.value))


def test_놓다가_모르면_한_번_더_한다(road, conn):
    iid = issue(conn)
    _fid, path = attach(conn, iid)
    said = [None, ("done", {"done": True, "at": 5, "file": f"/w/files/{iid}/{_fid}"})]
    road.say = lambda name, args: said.pop(0)
    assert issue_file.place("w1", path) == f"/w/files/{iid}/{_fid}" and len(road.did) == 2


def test_두_번_모르면_글을_안_보낸다(road, conn):
    iid = issue(conn)
    _fid, path = attach(conn, iid, "큰.bin")
    road.say = lambda name, args: None
    with pytest.raises(errand.Refused) as e:          # 글은 안 갔으니 「모른다」가 아니다
        issue_file.place("w1", path)
    assert len(road.did) == 2 and e.value.code == "away" and "큰.bin" in str(e.value)


@pytest.mark.parametrize("pc", ["", mirror.LOOP])
def test_다른_PC_가_아니면_글_그대로이고_아무것도_안_한다(conn, monkeypatch, pc):
    iid = issue(conn)
    _fid, path = attach(conn, iid)
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("DB 를 열었다"))
    monkeypatch.setattr(errand, "call", lambda *a, **k: pytest.fail("부탁을 보냈다"))
    text = f"글 {path}"
    assert issue_file.place(pc, text) is text and issue_file.far_prompt(pc, text) is text


def test_첨부가_없는_글은_부탁이_없다(conn, monkeypatch):
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("DB 를 열었다"))
    monkeypatch.setattr(errand, "call", lambda *a, **k: pytest.fail("부탁을 보냈다"))
    text = f"글 {issue_file.FILES_DIR}/12 · {issue_file.FILES_DIR}/1/2abc /x{issue_file.FILES_DIR}/1/2"
    assert issue_file.place("w1", text) == text


def test_발사문의_첨부_절은_curl_대신_놓인_자리를_적는다(road, worker, conn):
    iid = issue(conn)
    fid, _path = attach(conn, iid, "로그 {wd_bin}.log", b"x" * 10, note="설명 {wd_dir}")
    block = issue_file_view.prompt_block(iid, tracker.files_for(conn, iid))
    prompt = f"머리\n{block}꼬리 {{wd_bin}}/x"
    got = issue_file.far_prompt("w1", prompt)
    dst = there(worker, iid, fid)
    assert "{wd_curl}" not in got and str(dst) in got and dst.read_bytes() == b"x" * 10
    assert "{{wd_dir}}" in got and "{{wd_bin}}.log" in got and got.startswith("머리\n\n첨부 파일") and got.endswith("꼬리 {wd_bin}/x")
    prompt_pieces.fill_machine(got, {"wd_bin": "/b"})            # 안 채워지는 자리표시가 남지 않는다


def test_첨부_절이_없는_발사문은_그대로다(conn, monkeypatch):
    iid = issue(conn)
    monkeypatch.setattr(errand, "call", lambda *a, **k: pytest.fail("부탁을 보냈다"))
    assert issue_file.far_prompt("w1", "머리 {wd_bin}") == "머리 {wd_bin}"


def test_끝난_뒤_보내기는_누른_때_놓는다(road, worker, conn, monkeypatch, still):
    """넘기는 일은 콘솔의 고리 하나가 차례로 돈다 — 거기서 처음 올리면 다른 세션의 「끝난 뒤」가 함께 선다."""
    iid = far(conn, far_row(A, status="busy"))
    say = road.say
    road.say = lambda name, args: say(name, args) if name == "put" else ("done", {})
    code, got = sessionchat.send(conn, iid, {"sid": [A], "text": ["이것"], "when": ["after"]}, [{"filename": "a.log", "data": b"log"}],
                                 agents={}, agents_err="", agents_all=lambda: ([], ""), resume=RESUME)
    assert (code, got["state"]) == (200, "after")
    f = tracker.files_for(conn, iid)[0]
    assert there(worker, iid, f["id"]).read_bytes() == b"log" and "chat" not in road.names()


def _part(root, *at, age=0):
    p = root.joinpath(*at)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    os.utime(p, (time.time() - age,) * 2)
    return p


def test_받다가_만_조각만_사흘_뒤에_치운다(tmp_path, monkeypatch):
    root = tmp_path / "files"
    monkeypatch.setattr(issue_file, "FILES_DIR", str(root))
    old = errand.KEEP_SEC + 60
    name = ".345.0123456789abcdef.part"
    gone = [_part(root, "12", name, age=old), _part(root, "12", "small", name, age=old)]
    keep = [_part(root, "12", "345", age=old), _part(root, "12", ".346.0123456789abcdef.part"), _part(root, "12", ".tmpabc", age=old),
            _part(root, "12", "x.part", age=old), _part(root, "abc", name, age=old), _part(tmp_path / "out", name, age=old)]
    os.symlink(tmp_path / "out", root / "13")
    held = _part(root, "14", name, age=old)
    with open(held, "rb") as h:
        fcntl.flock(h, fcntl.LOCK_EX)                  # 쓰는 중
        errand._sweep_parts(time.time())
    assert not any(p.exists() for p in gone) and all(p.exists() for p in (*keep, held))


def test_자식의_청소가_조각도_치운다(monkeypatch):
    class Stop(Exception):
        pass
    said, naps = [], [None]

    def nap(_sec):
        if not naps:
            raise Stop
        naps.pop()
    monkeypatch.setattr(errand.time, "sleep", nap)
    monkeypatch.setattr(errand, "_sweep_parts", lambda now: said.append("parts"))

    class Book:
        def sweep(self, now):
            said.append("book")
    with contextlib.suppress(Stop):
        errand._sweeping(Book())
    assert said == ["book", "parts"]


def test_거울의_잡_상태에_폴더가_없으면_거울_기록의_시작_폴더다(wd, local_record):  # noqa: F811
    """다른 PC 의 터미널 세션은 잡 상태가 없다."""
    w1 = Pc("w1").live()
    assert sessionchat.far_job("w1", A) == {"sid": A, "cwd": ""}
    w1.record(A, json.dumps({"cwd": "/w/x"}) + "\n", proj="-w-x")
    assert sessionchat.far_job("w1", A) == {"sid": A, "cwd": "/w/x"}
    w1.put(f"jobs/{A[:8]}/state.json", json.dumps({"sessionId": A, "cwd": "/job"}))
    assert sessionchat.far_job("w1", A) == {"sid": A, "cwd": "/job"}
    w1.put(f"jobs/{B[:8]}/state.json", json.dumps({"sessionId": B}))
    w1.record(B, json.dumps({"cwd": "/w/y"}) + "\n", proj="-w-y")
    assert sessionchat.far_job("w1", bg=B[:8]) == {"sid": B, "cwd": "/w/y"}
    assert sessionchat.far_job("w1", bg="0badc0de") == {"sid": "", "cwd": ""}


@pytest.mark.parametrize("code,later", [*((c, True) for c in dispatch.NOT_NOW), ("digest", False)])
def test_잠깐_뒤면_될_거절은_다음_차례에_다시_한다(road, conn, code, later):
    """배포 뒤 코드를 맞추는 몇 초의 `closing`·`late` 에 저절로 가는 글이 실패로 남지 않는다."""
    far(conn, far_row(A))
    road.say = lambda name, args: ("refused", {"code": code, "reason": "지금은 안 된다"})
    with pytest.raises(peersock.PeerError) as e:
        dispatch.post_chat(SOCK, "글")
    assert sessionchat.put_off(e.value) is later


# ── 보내기와 띄우기의 길목(`dispatch`) ────────────────────────────────────────

def _quiet(road, fail=None):
    """`put` 은 진짜 작업자가, 나머지는 답만. `fail` 이면 `put` 이 그 답이다."""
    say = road.say
    done = {"chat": {}, "resume": {"ok": True, "out": "woke", "id8": A[:8], "stray": ""}}
    road.say = lambda name, args: (fail or say(name, args)) if name == "put" else ("done", done[name])


def test_글보다_첨부가_먼저_간다(road, worker, conn, still):
    iid = far(conn, far_row(A))
    fid, path = attach(conn, iid)
    _quiet(road)
    dispatch.post_chat(SOCK, f"보라 {path}")
    assert road.names() == ["put", "put", "chat"] and road.did[-1][1]["text"] == f"보라 {there(worker, iid, fid)}"


def test_못_놓으면_글이_안_간다(road, worker, conn, still):
    iid = far(conn, far_row(A))
    _fid, path = attach(conn, iid, "큰.bin")
    _quiet(road, ("failed", {"code": "error", "reason": "남은 자리가 없다"}))
    with pytest.raises(peersock.PeerError) as e:
        dispatch.post_chat(SOCK, f"보라 {path}")
    assert road.names() == ["put"] and "큰.bin" in sessionchat.post_why(e.value) and not sessionchat.put_off(e.value)


def test_꺼진_세션을_이을_때도_먼저_놓는다(road, worker, conn, still):
    iid = far(conn, far_row(A))
    fid, path = attach(conn, iid)
    _quiet(road)
    assert RESUME(A, f"보라 {path}", "/w")[0]
    assert road.names() == ["put", "put", "resume"] and road.did[-1][1]["prompt"] == f"보라 {there(worker, iid, fid)}"


def test_이을_때_못_놓으면_안_잇고_닫힌_길이면_다음_차례다(road, worker, conn, still):
    iid = far(conn, far_row(A))
    _fid, path = attach(conn, iid, "큰.bin")
    _quiet(road, ("refused", {"code": "away", "reason": "닿지 않는다"}))
    got = RESUME(A, f"보라 {path}", "/w")
    assert isinstance(got, dispatch.Shut) and "큰.bin" in got[1] and road.names() == ["put"]


# ── 발사문의 첨부 줄은 주소로 알아본다 ──────────────────────────────────────

SOCKET_CURL = "curl --noproxy '*' --unix-socket '/a b/c.sock'"


def _old(iid, block):
    """새 꼴의 첨부 줄을 이미 지어 둔 발사문의 옛 `curl` 꼴로 되돌린다(이슈 #20757 전의 `prompt_block`)."""
    return re.sub(r"\{wd_bin\}/watchdog fetch '(/issues/[^']+)' --out (.*)$",
                  lambda m: f"{{wd_curl}} -s -o {m[2]} '{issue_file_view.OPS_SVC_BASE}{m[1]}'", block, flags=re.M)


def _shape(block, how):
    """첨부 절이 띄우기까지 오는 꼴 — 그대로, 채운 것, 인박스·고친 발사문(채운 뒤 사람 글로 감싼 것)."""
    if how == "그대로":
        return block
    vals = {**prompt_pieces.paths(), **({"wd_curl": SOCKET_CURL} if how == "소켓" else {})}
    filled = prompt_pieces.fill_machine(block, vals)
    return filled if how == "채움" else prompt_pieces.protect(filled)


@pytest.mark.parametrize("form", ["새", "옛"])
@pytest.mark.parametrize("how", ["그대로", "채움", "감쌈", "소켓"])
def test_어느_꼴의_첨부_줄도_놓인_자리가_된다(road, worker, conn, how, form):
    iid = issue(conn)
    fid, _path = attach(conn, iid, "it's {wd_bin}.log", b"x" * 10)
    block = issue_file_view.prompt_block(iid, tracker.files_for(conn, iid))
    if form == "옛":
        block = _old(iid, block)
        assert "{wd_curl} -s -o" in block
    text = f"머리\n{_shape(block, how)}꼬리"
    got = issue_file.far_prompt("w1", text)
    dst = there(worker, iid, fid)
    assert dst.read_bytes() == b"x" * 10 and f"→ {dst}\n" in got and "curl" not in got and "watchdog fetch" not in got and "/issues/" not in got
    assert "내려받아" not in got and got.startswith("머리\n\n첨부 파일(참고자료 — ") and got.endswith("꼬리")
    assert got.count("- it's ") == 1 and "wd_bin" in got and ".log (10B) → " in got                 # 이름은 그대로다


def test_인박스_마크_발사의_첨부_절도_놓인다(road, worker, conn):
    iid = issue(conn)
    fid, _path = attach(conn, iid, "mark-1-1.jpg", b"jpg")
    block = inbox._mark_files_block(conn, iid, tracker.get(conn, iid))
    assert "watchdog fetch" in block
    got = issue_file.far_prompt("w1", prompt_pieces.protect("담은 글" + block))
    assert f"→ {there(worker, iid, fid)}" in got and "watchdog fetch" not in got and road.names().count("put") >= 1


def test_사람의_문장에_든_첨부_주소는_안_건드린다(conn, monkeypatch):
    iid = issue(conn)
    fid, _path = attach(conn, iid)
    monkeypatch.setattr(errand, "call", lambda *a, **k: pytest.fail("부탁을 보냈다"))
    url = f"{issue_file_view.OPS_SVC_BASE}/issues/{iid}/file/{fid}"
    text = (f"{url} 는 뭐지\n내가 curl -s -o x '{url}' 를 쳤다\n- 메모 → curl -s -o x '{url}' 라고 적혀 있었다\n"
            f"- 메모 (1KB) → curl -s -o x 'https://elsewhere.example/issues/{iid}/file/{fid}'\n"
            f"내가 watchdog fetch '/issues/{iid}/file/{fid}' --out x 를 쳤다\n- 메모 → watchdog fetch '/issues/{iid}/file/{fid}' --out x 라고 적혀 있었다")
    assert issue_file.far_prompt("w1", text) == text


def test_지워서_없는_첨부의_줄은_그대로다(conn, monkeypatch):
    iid = issue(conn)
    fid, _path = attach(conn, iid)
    block = issue_file_view.prompt_block(iid, tracker.files_for(conn, iid))
    issue_file.delete(conn, iid, fid)
    monkeypatch.setattr(errand, "call", lambda *a, **k: pytest.fail("부탁을 보냈다"))
    assert issue_file.far_prompt("w1", block) == block


# ── 올리는 동안 콘솔이 죽는다 — 「보냄」으로 잡기 전에 올린다 ───────────────

class Restart(BaseException):
    """콘솔이 다시 뜬다 — 어떤 갈래도 못 잡는다."""


@pytest.fixture
def dies(monkeypatch):
    """`put` 에서 콘솔이 죽는다. 부르면 다시 뜬다."""
    real = errand.call

    def call(pc, name, args, **kw):
        if name == "put":
            raise Restart
        return real(pc, name, args, **kw)
    monkeypatch.setattr(errand, "call", call)
    for memo in (sessionwake._jobs, sessionchat._waking, sessionchat._AFTER_LAST):
        memo.clear()
    return lambda: monkeypatch.setattr(errand, "call", real)


def _later(conn, status="idle"):
    iid = far(conn, far_row(A, status=status))
    fid, path = attach(conn, iid)
    return iid, fid, path


def _answers(road):
    say = road.say
    road.say = lambda name, args: say(name, args) if name == "put" else ("done", {})


def test_끝난_뒤_보내기는_올리다_죽어도_after_로_남는다(road, worker, conn, still, dies):
    iid, fid, path = _later(conn)
    _answers(road)
    cid = chat(conn, iid, "after")
    p = {"iid": iid, "sid": A, "chat_id": cid, "mid": "c0", "body": f"보라 {path}", "give_up": "9999"}
    with pytest.raises(Restart):
        sessionchat.run_after(p)
    assert row(conn, cid)["state"] == "after"
    dies()
    assert sessionchat.run_after(p)[1] == "done" and row(conn, cid)["state"] == "sent"
    assert road.did[-1][1]["text"] == f"보라 {there(worker, iid, fid)}"


def test_올리는_사이_턴이_다시_돌면_끼워_넣지_않는다(road, worker, conn, still, monkeypatch):
    iid, _fid, path = _later(conn)
    monkeypatch.setattr(sessionchat, "_AFTER_LAST", {})
    say = road.say

    def busy(name, args):
        Pc("w1").live(far_row(A, status="busy"))
        return say(name, args)
    road.say = busy
    cid = chat(conn, iid, "after")
    got = sessionchat.run_after({"iid": iid, "sid": A, "chat_id": cid, "mid": "c0", "body": path, "give_up": "9999"})
    assert got[1] == "held" and row(conn, cid)["state"] == "after" and "chat" not in road.names()


def test_첨부_폴더의_자리가_같은_PC_라도_올리는_사이_다시_돈_턴에_안_끼운다(road, worker, conn, still, monkeypatch):
    """두 PC 의 홈 경로가 같으면 놓은 뒤에도 글이 그대로다."""
    iid, _fid, path = _later(conn)
    monkeypatch.setattr(sessionchat, "_AFTER_LAST", {})

    def put(pc, rel, *a):
        Pc("w1").live(far_row(A, status="busy"))
        return f"{issue_file.FILES_DIR.rstrip('/')}/{rel}"
    monkeypatch.setattr(issue_file, "_put", put)
    assert issue_file.place("w1", path) == path
    Pc("w1").live(far_row(A, status="idle"))
    cid = chat(conn, iid, "after")
    got = sessionchat.run_after({"iid": iid, "sid": A, "chat_id": cid, "mid": "c0", "body": path, "give_up": "9999"})
    assert got[1] == "held" and row(conn, cid)["state"] == "after" and "chat" not in road.names()


def test_놓을_첨부가_없으면_다시_볼_것도_없다(conn, monkeypatch):
    monkeypatch.setattr(issue_file, "_put", lambda *a: pytest.fail("올렸다"))
    path = issue_file.path_for(1, 2)
    assert not issue_file.place_ahead(SOCK, "글") and not issue_file.place_ahead("/s.sock", path) and not issue_file.place_ahead(None, path)


def test_예약_발송은_올리다_죽어도_예약으로_남는다(road, worker, conn, still, dies):
    iid, fid, _path = _later(conn)
    _answers(road)
    cid, p = sched(conn, iid)
    conn.execute("UPDATE issue_session_chat SET fids=? WHERE id=?", (str(fid), cid))
    conn.commit()
    with pytest.raises(Restart):
        fire(p, [])
    assert row(conn, cid)["state"] == "sched"
    dies()
    assert fire(p, [])[1] == "done" and row(conn, cid)["state"] == "sent" and str(there(worker, iid, fid)) in road.did[-1][1]["text"]


def test_깨운_뒤_받아_둔_글은_올리다_죽어도_held_로_남는다(road, worker, conn, still, dies):
    iid, _fid, path = _later(conn)
    cid = chat(conn, iid, "held")
    with pytest.raises(Restart):
        sessionwake._forward(conn, A, [(cid, path)], lambda sid: {"sock": SOCK}, dispatch.post_chat, None)
    assert row(conn, cid)["state"] == "held"


def test_넘기는_중_받아_둔_글은_올리다_죽어도_받아_둔_채다(road, worker, conn, still, dies):
    iid, fid, _path = _later(conn)
    cid = tracker.park_chat(conn, iid, "c1", "글", [fid], kind="now")
    with pytest.raises(Restart):
        forcerelay.deliver(conn, iid, sid=A, sock=SOCK, post=dispatch.post_chat, n_new=2)
    assert row(conn, cid)["state"] == "held" and [r["id"] for r in tracker.parked_chats(conn, iid)] == [cid]


# ── 줄인 사본, 조각의 잠금 ─────────────────────────────────────────────────

def test_없는_줄인_사본은_다시_만들어_놓는다(road, worker, conn, monkeypatch):
    iid = issue(conn)
    fid, _path = attach(conn, iid, "a.png", b"big")
    small = issue_file.small_path(iid, fid)

    def remake(i, f, *a, **k):
        os.makedirs(os.path.dirname(small), exist_ok=True)
        with open(small, "wb") as h:
            h.write(b"small")
        return small
    monkeypatch.setattr(imgcap, "small", remake)
    got = issue_file.place("w1", small)
    assert got == str(there(worker, iid, fid, "small")) and there(worker, iid, fid, "small").read_bytes() == b"small"


def test_줄인_사본을_못_만들면_안_보낸다(road, conn, monkeypatch):
    iid = issue(conn)
    fid, _path = attach(conn, iid, "a.png", b"big")
    monkeypatch.setattr(imgcap, "small", lambda *a, **k: None)
    with pytest.raises(errand.Refused, match="a.png"):
        issue_file.place("w1", issue_file.small_path(iid, fid))
    assert not road.did


def test_잠금을_기다리는_사이_이름이_바뀐_조각은_안_자른다(tmp_path, monkeypatch):
    """코드를 바꿔 끼우는 동안의 두 자식 — 앞 자식이 다 받아 이름을 바꾼 파일을 뒤 자식이 비우면 안 된다."""
    monkeypatch.setattr(issue_file, "FILES_DIR", str(tmp_path / "files"))
    data = b"0123456789"
    sha = hashlib.sha256(data).hexdigest()
    part = _part(tmp_path / "files", "12", f".345.{sha[:16]}.part")
    part.write_bytes(data)
    final = part.with_name("345")
    real, waiting, got = fcntl.flock, threading.Event(), []

    def flock(fd, op):
        waiting.set()
        real(fd, op)
    args = {"path": "12/345", "off": 0, "size": 10, "sha256": sha, "data": base64.b64encode(data[:4]).decode()}
    with open(part, "rb") as held:
        real(held, fcntl.LOCK_EX)
        monkeypatch.setattr(errand.fcntl, "flock", flock)
        t = threading.Thread(target=lambda: got.append(errand._put(args)))
        t.start()
        assert waiting.wait(5)
        os.replace(part, final)
    t.join(5)
    assert final.read_bytes() == data and got == [("done", {"done": False, "at": 0})] and not part.exists()
