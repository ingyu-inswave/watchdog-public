"""실물 점검 `probe.py` 의 시험 — 실행 파일 없이 되는 것: 점검 표, 결과와 종료 코드, 가짜 모델, 치우기.

실물에 대고 도는 것은 `probe.py` 자체이고, `apirun-opencode` 가 그 종료 코드로 쓰는 판을 가르는 것은 `test_ar_opencode.py` 에 있다."""
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

import pytest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PLUGIN)

import probe  # noqa: E402

SPEC = os.path.join(os.path.dirname(os.path.dirname(PLUGIN)), "specs", "2026-12-22-inhouse-llm-20627-design.md")


def test_every_row_of_the_spec_table_has_a_check():
    if not os.path.isfile(SPEC):
        pytest.skip("설계서가 이 나무에 없다")
    with open(SPEC, encoding="utf-8") as f:
        section = f.read().split("### 3.2 ", 1)[1].split("### ", 1)[0]
    rows = [ln.split("|")[1].strip() for ln in section.splitlines() if ln.startswith("|") and not ln.startswith("|---")][1:]
    assert len(rows) >= 14
    assert [n for n, _fn in probe.CHECKS] == rows


def test_checks_beyond_the_table_say_so_and_run_with_the_rest(tmp_path, monkeypatch):
    """감독이 표에 없는 OpenCode 동작에도 기댄다. 그 점검은 표의 줄로 안 보이게 이름표를 달고, 함께 돈다."""
    names = [n for n, _fn in probe.BEYOND]
    assert [n for n in names if not n.startswith("표 밖: ")] == [] and len(names) == 8
    assert probe.every() == probe.CHECKS + probe.BEYOND
    seen = []
    monkeypatch.setattr(probe, "prepare", lambda *a: None)
    monkeypatch.setattr(probe, "run_checks", lambda checks, ctx, **kw: seen.extend(checks) or [(n, True, "") for n, _fn in checks])
    assert probe.main(["--opencode", sys.executable, "--scratch", str(tmp_path / "s")]) == 0
    assert seen == probe.every()


def check_of(ok=True, boom=None, wait=0):
    def fn(ctx):
        if wait:
            ctx.until(lambda: False, "안 오는 것", wait)
        if boom:
            raise boom
        if not ok:
            raise probe.Fail("졌다")
        return "됐다"
    return fn


def test_run_checks_reports_each_check_in_order():
    ctx = probe.Ctx()
    got = probe.run_checks([("가", check_of()), ("나", check_of(ok=False)), ("다", check_of(boom=KeyError("x")))], ctx)
    assert got[0] == ("가", True, "됐다") and got[1] == ("나", False, "졌다") and got[2][:2] == ("다", False)
    assert "KeyError" in got[2][2] and ctx.stop.is_set()


def test_check_past_the_deadline_fails_and_lets_go():
    ctx = probe.Ctx()
    t0 = time.monotonic()
    got = probe.run_checks([("느림", check_of(wait=30)), ("빠름", check_of())], ctx, deadline=0.4)
    assert time.monotonic() - t0 < 3 and got[0][:2] == ("느림", False) and got[1][:2] == ("빠름", True)
    with pytest.raises(probe.Fail):
        ctx.until(lambda: False, "끝난 뒤의 기다림", 30)


def test_checks_run_in_parallel():
    ctx = probe.Ctx()
    t0 = time.monotonic()
    got = probe.run_checks([(str(i), lambda c: time.sleep(0.3)) for i in range(4)], ctx, deadline=5, parallel=4)
    assert time.monotonic() - t0 < 1 and all(ok for _n, ok, _m in got)


@pytest.mark.parametrize("results, code", [
    ([("가", True, "")], 0), ([("가", True, ""), ("나", False, "왜")], 1), ([], 1)])
def test_exit_code(results, code):
    out = io.StringIO()
    assert probe.report(results, notes=[], out=out) == code
    lines = out.getvalue().splitlines()
    assert len(lines) == len(results) + 1 and lines[-1].startswith(f"점검 {len(results)}개")


def test_report_says_what_was_not_measured():
    out = io.StringIO()
    probe.report([("가", False, "여러\n줄")], out=out)
    text = out.getvalue()
    assert "실패  가 — 여러 줄" in text and all(f"안 잼  {what}" in text for what, _why in probe.NOT_MEASURED)


def msg(role, text):
    return {"role": role, "content": text}


@pytest.mark.parametrize("messages, model, want", [
    ([msg("user", "RUN echo a # t")], "small", ("tool", "shell", {"command": "echo a # t", "description": "probe"})),
    ([msg("user", "BGRUN echo a # t")], "small",
     ("tool", "shell", {"command": "echo a # t", "description": "probe", "background": True})),
    ([msg("user", "RUN echo a"), msg("tool", "a")], "small", ("say", "끝났다")),
    ([msg("user", "RUN echo a"), msg("tool", "a"), msg("user", "STEER")], "small", ("say", "끝났다")),
    ([msg("user", "SUBRUN 일 tag-x")], "small", ("tool", "subagent", {"agent": "general", "description": "sub", "prompt": "일 tag-x"})),
    ([msg("user", [{"type": "text", "text": "SLOW tag"}])], "small", ("slow",)),
    ([msg("system", "s")], "small", ("say", "끝났다")),
    ([msg("user", "일꾼아 tag-sub-1 #")], probe.HELPER_UP, ("say", "일꾼 답 tag-sub-1")),
])
def test_fake_model_plan(messages, model, want):
    assert probe.plan_reply({"model": model, "messages": messages, "tools": [{}]}) == want


def test_fake_model_serves_a_stream_and_keeps_a_log():
    m = probe.FakeModel()
    try:
        body = {"model": "small", "tools": [{}], "messages": [msg("system", probe.CTX_MARK), msg("user", "RUN ls tag-1")]}
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{m.port}/v1/chat/completions",
                                                           json.dumps(body).encode()), timeout=10) as r:
            events = [json.loads(x[6:]) for x in r.read().decode().splitlines() if x.startswith("data: {")]
    finally:
        m.close()
    assert events[0]["choices"][0]["delta"]["tool_calls"][0]["function"]["name"] == "shell"
    assert events[-1]["usage"]["prompt_tokens_details"]["cached_tokens"] == probe.USAGE["cached"]
    got, = m.requests("tag-1")
    assert probe.CTX_MARK in got["system"] and got["model"] == "small" and m.requests("tag-2") == []


def test_expected_cost_prices_cached_input_apart():
    assert probe.expected_cost() == pytest.approx((6000 * 3.0 + 4000 * 0.3 + 500 * 15.0) / 1e6)


def test_scratch_env_carries_nothing_of_the_live_console(tmp_path):
    base = {"PATH": "/usr/bin", "WATCHDOG_HOME": "/live", "WATCHDOG_TOKEN": "x", "CLAUDE_CONFIG_DIR": "/c", "OPS_SVC_PORT": "1",
            "COPY_X": "1", "ANTHROPIC_API_KEY": "k", "XDG_RUNTIME_DIR": "/run/user/1", "HOME": "/was/home"}
    env = probe.scratch_env(str(tmp_path), base, port=9)
    assert env["WATCHDOG_HOME"] == f"{tmp_path}/wd" and env["HOME"] == f"{tmp_path}/user" and env["XDG_RUNTIME_DIR"] == "/run/user/1"
    assert env["OPS_SVC_PORT"] == "9" and not {"WATCHDOG_TOKEN", "COPY_X", "ANTHROPIC_API_KEY"} & set(env)
    for k, v in env.items():
        if k.startswith(("WATCHDOG_", "CLAUDE")) and k != "WATCHDOG_OPS":
            assert v.startswith(str(tmp_path)), k
    assert env["PATH"].startswith(f"{tmp_path}/bin:")


def test_site_toml_is_a_usable_place(tmp_path, monkeypatch):
    import ar_conf
    (tmp_path / "site.toml").write_text(probe.site_toml(1234), encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(tmp_path / "site.toml"))
    place, = ar_conf.places()
    assert place.why_off == "" and place.models == ("small", "big", "helper") and place.price == probe.PRICE
    assert probe.HELPER == "probe/helper" and "probe/helper" in ar_conf.model_names()


def test_the_scratch_console_can_launch_every_check(tmp_path):
    """점검의 관제소는 플러그인을 켜고, 모델을 안 고른 세션을 띄우고, 점검이 다 떠도 자리와 하루 금액에 안 막힌다."""
    (tmp_path / "site.toml").write_text(probe.site_toml(1234), encoding="utf-8")
    code = (f"import sys\nsys.path[:0] = [{probe.PLUGIN_DIR!r}, {probe.CODE_ROOT!r}]\nimport probe, driver, ar_set\nprobe.open_console()\n"
            "print(driver.get('api').models().default, ar_set.value('api.slots'), ar_set.value('api.daily_usd'))")
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, env=probe.scratch_env(str(tmp_path)))
    name, slots, usd = (p.stdout.split() or ["", 0, 0])[:3]
    assert name == "probe/small" and int(slots) >= 2 * len(probe.every()) and int(usd) >= 10, p.stderr[-600:]


def test_cleanup_kills_what_names_the_scratch_and_removes_it(tmp_path):
    scratch = tmp_path / "run-1-x"
    (scratch / "locked").mkdir(parents=True)
    (scratch / "locked" / "f").write_text("x")
    os.chmod(scratch / "locked", 0o500)
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", str(scratch)])
    try:
        probe.cleanup(str(scratch))
        assert p.wait(5) == -9 and not scratch.exists()
    finally:
        p.kill()
        p.wait()


def test_new_scratch_removes_what_a_dead_probe_left(tmp_path):
    base = tmp_path / "base"
    dead = subprocess.Popen(["true"])
    dead.wait()
    (base / f"run-{dead.pid}-old").mkdir(parents=True)
    (base / f"run-{os.getpid()}-live").mkdir()
    got = probe.make_scratch(str(base))
    assert os.path.isdir(got) and re.fullmatch(rf"run-{os.getpid()}-.+", os.path.basename(got))
    assert sorted(os.listdir(base)) == sorted([os.path.basename(got), f"run-{os.getpid()}-live"])


def test_main_without_a_binary_fails(tmp_path, capsys):
    assert probe.main(["--opencode", str(tmp_path / "none"), "--scratch", str(tmp_path / "s")]) == 1
    assert "실행 파일이 없다" in capsys.readouterr().err and not (tmp_path / "s").exists()


def test_failed_preparation_fails_every_row_and_leaves_nothing(tmp_path, monkeypatch, capsys):
    def no(*a):
        raise probe.Fail("bwrap 이 없다")
    monkeypatch.setattr(probe, "prepare", no)
    assert probe.main(["--opencode", sys.executable, "--scratch", str(tmp_path / "s")]) == 1
    out = capsys.readouterr().out
    assert out.count("실패  ") == len(probe.every()) and "bwrap 이 없다" in out and not (tmp_path / "s").exists()
