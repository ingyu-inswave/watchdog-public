"""팀 콘솔 P1(이슈 #1153) Task 5 — 발사·재개·멈춤·대화·우편·탐침이 `work` 를 지난다.

부르는 쪽이 받는 값은 그대로이고, 부를 때마다 `work` 행이 하나 생긴다. 몸통(`_launch_now`
따위)은 가짜로 갈아 끼운다 — 이 파일은 실 ssh·소켓을 타지 않는다."""
import base64
import inspect
import json
import os
import pathlib
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import codeinbox  # noqa: E402
import config  # noqa: E402
import dispatch  # noqa: E402
import peersock  # noqa: E402
import repos  # noqa: E402
import sessionchat  # noqa: E402
import work  # noqa: E402
from helpers import (_REAL_RESUME_CLAUDE, _REAL_RUN_CLAUDE,  # noqa: E402
                     _REAL_STOP_SESSION)

WD = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _real_public(monkeypatch):
    """루트 conftest 가 공개 함수를 스텁으로 막는다 — 여기서는 진짜 공개 함수가 work 를 지나는지를
    재므로 되돌린다. 몸통은 테스트마다 가짜로 막는다(아래 `_launch` 따위)."""
    monkeypatch.setattr(dispatch, "run_claude", _REAL_RUN_CLAUDE)
    monkeypatch.setattr(dispatch, "resume_claude", _REAL_RESUME_CLAUDE)
    monkeypatch.setattr(dispatch, "stop_session", _REAL_STOP_SESSION)

    def _blocked(*a, **kw):
        raise AssertionError("실 subprocess.run 이 불렸다 — 몸통을 가짜로 막아라")
    monkeypatch.setattr(dispatch.subprocess, "run", _blocked)


def _rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM work ORDER BY id")]


def _launch(monkeypatch, ret):
    seen = []

    def fake(**kw):
        seen.append(kw)
        return ret
    monkeypatch.setattr(dispatch, "_launch_now", fake)
    return seen


def test_run_claude_hands_the_ctx_max_to_the_launch(conn, monkeypatch):
    """끊을 선(이슈 #20692)은 준 발사에만 실린다."""
    seen = _launch(monkeypatch, ("n", 0, "backgrounded · abcd1234 · x"))
    dispatch.run_claude("p", 5, ctx_max=40)
    dispatch.run_claude("p", 6)
    assert seen[0]["ctx_max"] == 40 and "ctx_max" not in seen[1]


def test_run_claude_goes_through_work(conn, monkeypatch):
    seen = _launch(monkeypatch, ("n", 0, "backgrounded · abcd1234 · x"))
    got = dispatch.run_claude("프롬프트", 5, cwd="~/w", model="opus", effort="high",
                              skip_perms=True, display="d")
    assert got == ("n", 0, "backgrounded · abcd1234 · x")
    assert seen == [{"prompt": "프롬프트", "seq": 5, "cwd": "~/w", "model": "opus",
                     "once": False, "display": "d", "effort": "high", "skip_perms": True,
                     "perm_mode": None}]
    [r] = _rows(conn)
    assert (r["kind"], r["state"], r["priority"], r["executor_id"]) == ("launch", "done", 1, "local")
    assert json.loads(r["result"]) == {"rc": 0, "out": "backgrounded · abcd1234 · x",
                                       "id8": "abcd1234", "via": "n"}
    assert json.loads(r["payload"])["prompt"] == "프롬프트"
    assert r["issue_id"] is None


def test_once_is_oneshot(conn, monkeypatch):
    _launch(monkeypatch, ("n", 0, "once · x"))
    dispatch.run_claude("p", 3, once=True)
    assert [r["kind"] for r in _rows(conn)] == ["oneshot"]


def test_batch_kind_session(conn, monkeypatch):
    _launch(monkeypatch, ("n", 0, "backgrounded · 0a1b2c3d · x"))
    dispatch.run_claude("p", 3, kind="session")
    [r] = _rows(conn)
    assert (r["kind"], r["priority"]) == ("session", 1)
    assert "kind" not in json.loads(r["payload"])


def test_batch_launch_passes_kind_session():
    """배치 발사(batch.py)만 `kind="session"` 을 준다 — `run_claude` 호출 자리 하나(발사 자리 고르기
    `dispatch.launch_place_open(kind="session")` 는 발사가 아니다, 이슈 #1159 D1)."""
    import ast
    tree = ast.parse((WD / "batch.py").read_text(encoding="utf-8"))
    hits = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "run_claude"
            and any(k.arg == "kind" and isinstance(k.value, ast.Constant) and k.value.value == "session"
                    for k in n.keywords)]
    assert len(hits) == 1


def test_issue_id_from_seq(conn, monkeypatch):
    _launch(monkeypatch, ("n", 0, ""))
    dispatch.run_claude("p", "i1152x3")
    dispatch.run_claude("p", 17)
    dispatch.run_claude("p", "i1152x")
    assert [r["issue_id"] for r in _rows(conn)] == [1152, None, None]


def test_run_claude_rc_nonzero_failed(conn, monkeypatch):
    _launch(monkeypatch, ("n", 2, "boom"))
    assert dispatch.run_claude("p", 3) == ("n", 2, "boom")
    [r] = _rows(conn)
    assert r["state"] == "failed"
    assert json.loads(r["result"]) == {"rc": 2, "out": "boom", "id8": "", "via": "n"}


def test_resume_and_stop_rows(conn, monkeypatch):
    got = {}

    def fake_resume(session_id, prompt, cwd):
        got["resume"] = (session_id, prompt, cwd)
        return (True, "woke", "ssssssss", "")

    def fake_stop(bg_id):
        got["stop"] = bg_id
        return (False, "No job matching")
    monkeypatch.setattr(dispatch, "_resume_now", fake_resume)
    monkeypatch.setattr(dispatch, "_stop_now", fake_stop)
    assert dispatch.resume_claude("s" * 36, "hi", "/srv/x") == (True, "woke")
    assert dispatch.stop_session("0a1b2c3d") == (False, "No job matching")
    assert got == {"resume": ("s" * 36, "hi", "/srv/x"), "stop": "0a1b2c3d"}
    r1, r2 = _rows(conn)
    assert (r1["kind"], r1["state"], r1["priority"]) == ("resume", "done", 1)
    assert (r2["kind"], r2["state"], r2["priority"]) == ("stop", "failed", 0)


def test_post_chat_and_code_mail_rows(conn, tmp_path, monkeypatch):
    posts, mails = [], []
    # 옛 가짜들은 `post(sock, text)` 두 인자만 받는다 — 기본 timeout 이면 넘기지 않는다.
    monkeypatch.setattr(peersock, "post", lambda sock, text: posts.append((sock, text)))
    monkeypatch.setattr(codeinbox, "post",
                        lambda sid, full, short, meta: mails.append((sid, full)) or "m-1")
    assert dispatch.post_chat(str(tmp_path / "s.sock"), "안녕") is None
    assert dispatch.post_code_mail("sid", "전문", "짧게", {"items": 1}) == "m-1"
    assert posts == [(str(tmp_path / "s.sock"), "안녕")]
    assert mails == [("sid", "전문")]
    r1, r2 = _rows(conn)
    assert (r1["kind"], r1["state"], r1["priority"]) == ("chat", "done", 0)
    assert (r2["kind"], r2["state"], r2["priority"]) == ("code_mail", "done", 0)
    assert json.loads(r2["result"]) == {"mid": "m-1"}


def test_post_chat_passes_a_non_default_timeout(conn, monkeypatch):
    seen = {}
    monkeypatch.setattr(peersock, "post", lambda sock, text, **kw: seen.update(kw))
    dispatch.post_chat("/s", "t", timeout=9.0)
    assert seen == {"timeout": 9.0}


def test_post_chat_peer_error_is_unchanged_and_failed(conn, monkeypatch):
    def boom(sock, text):
        raise peersock.PeerError("연결 실패(/s): refused")
    monkeypatch.setattr(peersock, "post", boom)
    with pytest.raises(peersock.PeerError, match="연결 실패"):
        dispatch.post_chat("/s", "t")
    [r] = _rows(conn)
    assert r["state"] == "failed"


def test_post_chat_refused_folds_into_peer_error(conn, monkeypatch):
    def refuse(payload):
        raise work.Refused("자리표시 {wd_bin} 가 남았다")
    monkeypatch.setitem(work._HANDLERS, "chat", refuse)
    with pytest.raises(peersock.PeerError, match=r"^refused: 자리표시"):
        dispatch.post_chat("/s", "t")
    [r] = _rows(conn)
    assert r["state"] == "refused"


def test_repo_probe_handler_reloads(conn, monkeypatch):
    """재기는 처리기(`repos.measure`), 쓰기와 채운 사전 버리기는 기록 몫(이슈 #1159) — 개인 모드에선 같은
    `work.run` 안에서 그 순서로 돈다."""
    calls = []
    measured = {"sha": "s1", "text": "t", "error": "", "trusted": True}
    monkeypatch.setattr(repos, "measure",
                        lambda path, base, mp, **kw: calls.append(("measure", path, base, mp))
                        or measured)
    monkeypatch.setattr(repos, "store_probe",
                        lambda c, eid, key, m: calls.append(("store", eid, key, m)) or {})
    monkeypatch.setattr(config, "repos_reload", lambda: calls.append(("reload",)))
    got = work.run("repo_probe", {"repo_key": "r1", "local_path": "/w/r1", "base": "develop",
                                  "manifest_path": ".watchdog/repo.toml"})
    assert got == measured
    assert calls == [("measure", "/w/r1", "develop", ".watchdog/repo.toml"),
                     ("store", "local", "r1", measured), ("reload",)]
    [r] = _rows(conn)
    assert (r["kind"], r["state"], r["priority"]) == ("repo_probe", "done", 2)


def test_callers_default_to_dispatch():
    """대화·우편의 기본 경로가 dispatch 를 지난다 — 주입한 `post=` 는 그대로 이긴다."""
    assert inspect.signature(sessionchat._send).parameters["post"].default is dispatch.post_chat      # `send` 는 그대로 넘긴다
    for name in ("batch.py", "coord.py", "sessionchat.py"):
        assert "peersock.post" not in (WD / name).read_text(encoding="utf-8"), name
    assert "codeinbox.post(" not in (WD / "codesend.py").read_text(encoding="utf-8")


def test_handlers_registered():
    for kind in ("launch", "session", "oneshot", "resume", "stop", "chat", "code_mail",
                 "repo_probe"):
        assert kind in work._HANDLERS, kind


def test_allow_rules_reach_the_claude_launch(monkeypatch):
    """`run_claude(allow=…)` 의 규칙이 발사 argv 까지 간다(이슈 #20743). 안 주면 페이로드에 칸이 없다."""
    seen = []
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: seen.append(kw) or ("s", 0, ""))
    assert dispatch.run_claude("p", 3, once=True, allow=("Read(//가/**)",))[1] == 0
    assert dispatch.run_claude("p", 4, once=True)[1] == 0
    assert seen[0]["allow"] == ["Read(//가/**)"] and "allow" not in seen[1]


def test_allow_rules_do_not_go_to_another_pc():
    """규칙은 이 PC 의 경로다 — 다른 PC 로 가는 발사에 실리면 뜻이 없어 거절한다."""
    name, rc, out = dispatch.run_claude("p", 3, once=True, allow=["Read(//가/**)"], pc="w1", placed=True)
    assert rc == 2 and "허용 규칙" in out


def test_agent_and_session_id_reach_the_claude_launch(monkeypatch):
    """`run_claude(agent=…, sid=…)`(이슈 #20731) — 발사까지 그대로 가고, 안 주면 페이로드에 칸이 없다."""
    seen = []
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: seen.append(kw) or ("s", 0, ""))
    assert dispatch.run_claude("p", 3, once=True, agent="a", sid="s")[1] == 0 and dispatch.run_claude("p", 4, once=True)[1] == 0
    assert (seen[0]["agent"], seen[0]["sid"]) == ("a", "s") and "agent" not in seen[1] and "sid" not in seen[1]
    rc, out = dispatch.run_claude("p", 3, once=True, agent="a", sid="s", pc="w1", placed=True)[1:]
    assert rc == 2 and "에이전트" in out and len(seen) == 2


def test_shut_reaches_the_claude_launch_and_nowhere_else(monkeypatch, tmp_path):
    """`run_claude(shut=…)`(이슈 #20792) — 발사까지 그대로 가고, 안 주면 칸이 없다. 가둘 수 없는 구동기와 다른 PC 로는 거절이다."""
    import defaults
    import helpers
    import tracker
    seen, rules = [], ["Read(//w/**)"]
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: seen.append(kw) or ("s", 0, ""))
    assert dispatch.run_claude("p", 3, once=True, allow=rules, shut=["/w"])[1] == 0 and dispatch.run_claude("p", 4, once=True, allow=rules)[1] == 0
    assert seen[0]["shut"] == ["/w"] and "shut" not in seen[1]
    for allow in (rules, ["Bash({wd_bin}/x 1)"]):       # 다른 PC 로 갈 수 있는 규칙이어도 폴더는 이 PC 의 것이다
        rc, out = dispatch.run_claude("p", 3, once=True, allow=allow, shut=["/w"], pc="w1", placed=True)[1:]
        assert rc == 2 and "보내지 않는다" in out
    api = helpers.fake_driver(monkeypatch, tmp_path)
    conn = tracker.connect()
    defaults.put(conn, "driver.on", "api")
    conn.close()
    rc, out = dispatch.run_claude("p", 3, once=True, allow=rules, shut=["/w"])[1:]
    assert rc == 2 and "가둔" in out and len(seen) == 2 and api.live() == []
    assert dispatch.shut_for("opus", "/w") is None                  # 다른 구동기로도 뜨는 자리는 안 가두고 띄운다
    conn = tracker.connect()
    defaults.put(conn, "driver.on", "claude")
    conn.close()
    assert dispatch.shut_for(None, "/w", "/r") == ["/w", "/r"]


def test_shut_folders_are_filled_on_this_pc(monkeypatch):
    """재해석의 첨부 폴더는 자리표시로 온다(이슈 #20882) — 이 PC 의 발사도 채운다."""
    import config
    seen = []
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: seen.append(kw) or ("s", 0, ""))
    assert dispatch.run_claude("p", 3, once=True, allow=["Read(//w/**)"], shut=["/tmp/a", "{wd_home}/files/7"])[1] == 0
    assert seen[0]["shut"] == ["/tmp/a", config.wdhome.path() + "/files/7"]


def test_shut_reaches_the_wrapper_argv(monkeypatch):
    """`_launch_now` 가 진짜 argv 에 싣는다."""
    ran = []
    monkeypatch.setattr(dispatch.subprocess, "run", lambda argv, **kw: ran.append(argv) or dispatch.subprocess.CompletedProcess(argv, 0, "once", ""))
    dispatch._launch_now("p", 3, once=True, allow=["Read(//w/**)"], shut=["/w/p", "/w"])
    assert base64.b64decode(ran[0][-1]).decode() == "/w/p\n/w" and "shut" in ran[0]
