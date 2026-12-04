"""판 C 의 등록 자리 둘(⑧ 동작 목록, ⑨ 프롬프트 조각)과 알림 단추(note 의 actions)의 계약."""
import ast
import json
import os
import pathlib
import subprocess
import sys

import pytest

import config
import dispatch
import notify
import ops
import plugin_registry
import prompt_pieces


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(ops, "CATALOG", {})
    monkeypatch.setattr(prompt_pieces, "PIECES", {})


def _hard(name="x-reboot", **kw):
    return {name: {"tier": "hard", "call": lambda: ("ok", 0), **kw}}


def test_ops_slot_rejects_name_clash(tmp_path, monkeypatch, capsys):
    with pytest.raises(ValueError, match="겹친다"):
        ops.check({"relay-start": {"tier": "soft", "argv": ["true"]}})
    ops.add(_hard())
    with pytest.raises(ValueError, match="겹친다"):
        ops.check(_hard())          # 같은 이름을 다른 spec 으로
    # 등록부를 지나도 같다 — 둘째 플러그인이 핵심 이름이나 앞 플러그인 이름을 쓰면 그 묶음 전체가 안 들어간다.
    for name, body in (("pa", "reg.op('dup-op', {'tier': 'soft', 'argv': ['true']})"),
                       ("pb", "reg.op('dup-op', {'tier': 'hard', 'argv': ['false']})\n"
                              "    reg.op('pb-only', {'tier': 'soft', 'argv': ['true']})"),
                       ("pc", "reg.op('relay-stop', {'tier': 'soft', 'argv': ['true']})")):
        d = tmp_path / "pl" / name
        d.mkdir(parents=True)
        (d / "plugin.py").write_text(f"def register(reg):\n    {body}\n", encoding="utf-8")
    monkeypatch.setattr(plugin_registry, "_HEADLESS", {})
    monkeypatch.setattr(plugin_registry, "_APPLIED", set())
    env = {"WATCHDOG_PLUGINS": "pa,pb,pc", "WATCHDOG_PLUGIN_PATH": str(tmp_path / "pl")}
    done = plugin_registry.load_headless(("ops",), env=env, plugins_dir=str(tmp_path / "empty"))
    assert done == [("pa", "ops")]
    assert ops.get("dup-op", {})["argv"] == ["true"] and "pb-only" not in ops.CATALOG
    assert ops.get("relay-stop", {"track": "t"})["argv"][-2:] == ["stop", "t"]
    err = capsys.readouterr().err
    assert "pb" in err and "pc" in err and err.count("겹친다") == 2


def test_ops_slot_rejects_spec_without_exactly_one_run():
    with pytest.raises(ValueError, match="정확히 하나"):
        ops.check({"x": {"tier": "soft"}})
    with pytest.raises(ValueError, match="정확히 하나"):
        ops.check({"x": {"tier": "soft", "argv": ["a"], "call": lambda: ("", 0)}})
    with pytest.raises(ValueError, match="tier"):
        ops.check({"x": {"tier": "maybe", "argv": ["a"]}})


def test_registered_call_op_runs_through_dispatch():
    ops.add(_hard())
    op = dispatch.resolve("x-reboot", {})
    # 확인 화면의 돌아갈 경로는 spec 이 줄 때만 실린다 — 기본값이 있으면 출발 화면을 모르는
    # 동작(감시 알림이 여는 것)의 history.back() 갈래가 사라진다(#760 G6-21).
    assert op["tier"] == "hard" and "back" not in op
    assert dispatch.run_op(op) == ("ok", 0)
    with pytest.raises(KeyError):
        dispatch.resolve("router-reboot", {})      # 등록 전에는 없다(home 플러그인 몫)


def test_keyerror_inside_plugin_functions_is_not_unregistered():
    """플러그인의 argv 함수·검증 함수 안의 KeyError 가 「미등록 동작」으로 접히면 안 된다 — 콘솔 `/op` 는
    KeyError 를 404 「미등록」으로, 폰 subexec 는 「❓ 미등록」으로 읽는다. 등록된 동작의 결함은 결함으로 올린다."""
    def bad_validator(raw):
        return {}[raw]
    ops.add({"argv-boom": {"tier": "soft", "argv_fn": lambda slot: [{}["x"]], "params": {"slot": "int"}},
             "check-boom": {"tier": "soft", "argv_fn": lambda acct: ["echo", acct],
                            "params": {"acct": bad_validator}}})
    for name, params in (("argv-boom", {"slot": "1"}), ("check-boom", {"acct": "a"})):
        with pytest.raises(RuntimeError, match=name) as e:
            dispatch.resolve(name, params)
        assert isinstance(e.value.__cause__, KeyError)
    with pytest.raises(KeyError):
        dispatch.resolve("no-such-op", {})        # 미등록만 KeyError 다


def test_plugin_param_validator_runs_in_get():
    def acct(raw):
        if raw not in ("a", "b"):
            raise ValueError("계정 아님")
        return raw
    ops.add({"sw": {"tier": "hard", "argv_fn": lambda acct: ["echo", acct],
                    "params": {"acct": acct}, "back": "/infra/claude"}})
    assert ops.get("sw", {"acct": "a"})["argv"] == ["echo", "a"]
    assert ops.get("sw", {"acct": "a"})["back"] == "/infra/claude"
    with pytest.raises(ValueError, match="계정 아님"):
        ops.get("sw", {"acct": "../x"})


def test_relay_ops_stay_in_core_without_plugins():
    assert ops.tier_of("relay-answer") == "soft"
    assert ops.get("relay-stop", {"track": "t1"})["argv"][-2:] == ["stop", "t1"]


def test_prompt_piece_default_is_bin_notify():
    line = prompt_pieces.notify_cmd("병합 끝", url="https://h/issues/1")
    assert line == '{wd_bin}/notify "병합 끝" --url "https://h/issues/1"'      # 실행기가 채운다(이슈 #1153)
    assert prompt_pieces.fill_machine(line) == f'{config.CLI_BIN}/notify "병합 끝" --url "https://h/issues/1"'
    assert prompt_pieces.notify_cmd("x", alert=True).endswith(" --prio 4")


def test_prompt_piece_registered_replaces_line_and_fill_uses_it():
    prompt_pieces.add([("notify_cmd", lambda msg, url="", alert=False:
                        f"say {'--alert' if alert else '--link ' + url} {msg}")])
    assert prompt_pieces.notify_cmd("m", url="u") == "say --link u m"
    text = 'a {notify_cmd|alert|"<한 줄>"} b {notify_cmd|link=https://h/x|"끝"} c {notify_cmd||"평"}'
    assert prompt_pieces.fill(text) == 'a say --alert "<한 줄>" b say --link https://h/x "끝" c say --link  "평"'


def test_prompt_piece_failure_falls_back_to_default(capsys):
    prompt_pieces.add([("notify_cmd", lambda *a, **k: 1 / 0)])
    assert prompt_pieces.notify_cmd("m").startswith("{wd_bin}/notify")
    assert "조각 실패" in capsys.readouterr().err


_WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_FILL_CODE = ("import json, prompt_pieces\n"
              "print(json.dumps(prompt_pieces.fill_machine(prompt_pieces.fill('{wd_bin}/x {wd_dir}/y'))))\n")


def _child(code, tmp_path, site_text):
    """자식 프로세스에서 `config` 를 새로 싣는다 — 위치 상수는 import 때 정해진다."""
    site = tmp_path / "site.toml"
    site.write_text(site_text, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "OPS_SVC_", "PYTEST_"))}
    env.update(HOME=str(tmp_path), WATCHDOG_SITE=str(site))
    p = subprocess.run([sys.executable, "-c", code], cwd=_WD, env=env,
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_fill_uses_cli_bin_from_site(tmp_path):
    """`{wd_bin}` 은 `CLI_BIN`, `{wd_dir}` 은 `DEPLOY_DIR`(없으면 `WD_DIR`)로 채운다 — 실행기의 `fill_machine`(이슈 #1153)."""
    got = _child(_FILL_CODE, tmp_path,
                 f'[paths]\ncli_bin = "{tmp_path}/b"\ndeploy_dir = "{tmp_path}/d"\n')
    assert got == f"{tmp_path}/b/x {tmp_path}/d/y"
    got = _child(_FILL_CODE, tmp_path, f'[paths]\ncli_bin = "{tmp_path}/b"\n')
    assert got == f"{tmp_path}/b/x {_WD}/y"


def test_fill_leaves_other_braces():
    text = "{notify_cmd||a} {wd_binx} {iid} {} {wd_bin"
    out = prompt_pieces.fill(text)
    assert out == '{wd_bin}/notify "a" {wd_binx} {iid} {} {wd_bin'   # 기계 자리표시는 남긴다(이슈 #1153)
    # 실행기 채우기도 다른 중괄호는 그대로 둔다 — 모르는 `{wd_…}` 만 거절이다
    assert prompt_pieces.fill_machine("{iid} {} {wd_bin") == "{iid} {} {wd_bin"


def test_default_notify_uses_cli_bin():
    assert prompt_pieces._default_notify("m") == '{wd_bin}/notify "m"'
    assert prompt_pieces.fill_machine(prompt_pieces._default_notify("m", url="u", alert=True)) == \
        f'{config.CLI_BIN}/notify "m" --url "u" --prio 4'


def test_prompt_piece_rejects_unknown_slot_and_clash():
    with pytest.raises(ValueError, match="모르는"):
        prompt_pieces.check([("phone", print)])
    prompt_pieces.add([("notify_cmd", print)])
    with pytest.raises(ValueError, match="겹친다"):
        prompt_pieces.check([("notify_cmd", repr)])


# ── 조각 쓰기(Task 6, 결정 947.23) — 발사 프롬프트의 알림 줄은 조각에서 온다 ─────────────────

_WD = pathlib.Path(__file__).resolve().parent.parent


def _is_test_file(p):
    """플러그인 트리의 테스트 파일 — `tests/` 아래, 또는 패키지 안의 `test_*.py`·`conftest.py`(meetings 의 `spk/`)."""
    rel = p.relative_to(_WD)
    return "tests" in rel.parts or p.name.startswith("test_") or p.name == "conftest.py"


def _scanned_files():
    """핵심 최상위 `*.py` 와 팀 플러그인 트리 `plugins/**/*.py`(테스트 제외) — 판 E 가 `plugins/*/*.py` 에서 넓혔다.
    `plugins/meetings/spk/` 처럼 플러그인 안 하위 패키지의 생산 코드도 그물 안이다."""
    return sorted(_WD.glob("*.py")) + sorted(p for p in (_WD / "plugins").rglob("*.py")
                                             if "__pycache__" not in p.parts and not _is_test_file(p))


def _phone_say_constants(path):
    """docstring 이 아닌 문자열 상수 중 phone-say 가 든 것의 행 번호(주석·docstring 은 저절로 빠진다)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docs.add(id(first.value))
    return [n.lineno for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in docs and "phone-say" in n.value]


def test_issue_prompts_have_no_phone_say():
    """핵심 최상위와 팀 플러그인(`plugins/**/`)의 생산 코드는 phone-say 를 모른다 — 알림 줄은
    `prompt_pieces.notify_cmd`(f-문자열)나 표식 `{notify_cmd|…}`(배치 payload)로 쓴다. phone-say 는
    개인 플러그인 home 이 조각으로 등록한다."""
    files = _scanned_files()
    assert any(p.name == "issues.py" for p in files) and any(p.name == "gjobs.py" for p in files)
    assert any(p.relative_to(_WD).as_posix() == "plugins/meetings/spk/audio_ingest.py" for p in files)
    assert not any(_is_test_file(p) for p in files if p.parent != _WD)
    hits = [f"{p.relative_to(_WD)}:{ln}" for p in files for ln in _phone_say_constants(p)]
    assert hits == [], f"phone-say 를 박은 문자열 상수: {hits} — prompt_pieces.notify_cmd 나 표식으로"


def _issue_row(title="애매한 요청"):
    import tracker
    conn = tracker.connect()
    iid = tracker.create(conn, title, size="M")
    row = tracker.get(conn, iid)
    conn.close()
    return row


def test_issue_prompt_uses_registered_piece():
    """재해석 프롬프트의 알림 줄 — 조각을 안 꽂으면 핵심 기본(`bin/notify --url`), 꽂으면 그 조각의 줄이다.
    병합과 위임 제안 프롬프트도 같은 조각을 거친다(위임 제안은 주소 없는 경보라 `alert=True`)."""
    import issues
    from config import OPS_SVC_BASE
    row = _issue_row()
    iid = row["id"]
    p = prompt_pieces.fill_machine(issues.reinterpret_prompt(row))   # 세션이 받는 꼴(이슈 #1153)
    assert (f'{config.CLI_BIN}/notify "재해석 등록: #{iid} → #<NEW>" '
            f'--url "{OPS_SVC_BASE}/issues/<NEW>"') in p
    owner = prompt_pieces.fill_machine(issues.owner_propose_prompt([row]))
    assert f'{config.CLI_BIN}/notify "위임 제안 N건" --prio 4' in owner

    seen = []

    def piece(msg, url="", alert=False):
        seen.append((msg, url, alert))
        return f"SAY[{url}|{alert}] {msg}"

    prompt_pieces.add([("notify_cmd", piece)])
    p = issues.reinterpret_prompt(row)
    assert f"SAY[{OPS_SVC_BASE}/issues/<NEW>|False] 재해석 등록: #{iid} → #<NEW>" in p
    assert "bin/notify" not in p
    assert "SAY[|True] 위임 제안 N건" in issues.owner_propose_prompt([row])
    merged = issues.merge_prompt([row, _issue_row("둘째")])
    assert f"SAY[{OPS_SVC_BASE}/issues/<NEW>|False] 이슈 병합: " in merged
    # 조각의 재해석은 새 번호가 아니라 조정 이슈를 가리킨다
    import tracker
    conn = tracker.connect()
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    fid = tracker.create(conn, "조각", size="S", parent_id=cid)
    frag = tracker.get(conn, fid)
    conn.close()
    assert (f"SAY[{OPS_SVC_BASE}/issues/{cid}|False] 재해석 발견 등록: #{fid} → 조정 #{cid}"
            in issues.reinterpret_prompt(frag))
    assert {s[2] for s in seen} == {False, True}


def test_registry_collects_ops_and_pieces_through_headless(tmp_path, monkeypatch):
    d = tmp_path / "pl" / "hm"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(
        "def register(reg):\n"
        "    reg.op('hm-op', {'tier': 'soft', 'argv': ['true']})\n"
        "    reg.prompt_piece('notify_cmd', lambda msg, url='', alert=False: 'P ' + msg)\n",
        encoding="utf-8")
    monkeypatch.setattr(plugin_registry, "_HEADLESS", {})
    monkeypatch.setattr(plugin_registry, "_APPLIED", set())
    env = {"WATCHDOG_PLUGINS": "hm", "WATCHDOG_PLUGIN_PATH": str(tmp_path / "pl")}
    done = plugin_registry.load_headless(("ops", "pieces"), env=env,
                                         plugins_dir=str(tmp_path / "empty"))
    assert ("hm", "ops") in done and ("hm", "pieces") in done
    assert ops.tier_of("hm-op") == "soft"
    assert prompt_pieces.notify_cmd("z") == "P z"


def test_emit_detail_actions_ride_the_note(monkeypatch):
    from helpers import notices_to_phone
    notices_to_phone()          # 복구(`watch_ok`)는 통지라 기본은 폰 보류다 — 여기는 단추가 note 에 실리는지를 잰다
    seen = []
    monkeypatch.setattr(notify, "_dispatch", lambda note: seen.append(note) or True)
    acts = [{"action": "http", "label": "ntfy-restart", "url": "u"}]
    notify.emit_detail("watch_fail", "🔴 ntfy", body="d", actions=acts)
    notify.emit_detail("watch_ok", "✅ 복구: ntfy", body="d")
    notify.emit_detail("watch_ok", "✅ 복구: ntfy2", body="d", actions=[])
    assert seen[0]["actions"] == acts and "actions" not in seen[1]
    # 빈 목록도 「단추 없음」이라는 뜻이다 — 진릿값으로 거르면 「이슈 열기」 단추가 붙는다.
    assert seen[2]["actions"] == []


def test_ntfy_note_with_actions_carries_only_those_buttons(monkeypatch):
    import publish
    sent = []
    monkeypatch.setattr(publish, "publish", lambda p: sent.append(p) or True)
    acts = [{"action": "view", "label": "slot-down 1", "url": "v"}]
    publish.send_note({"kind": "watch_fail", "title": "🔴 x", "body": "d", "url": "https://h/infra",
                       "prio": 5, "tags": ["rotating_light"], "actions": acts})
    publish.send_note({"kind": "watch_ok", "title": "✅ 복구: x", "body": "d", "url": "https://h/infra",
                       "prio": 3, "tags": ["white_check_mark"], "actions": []})
    publish.send_note({"kind": "other", "title": "t", "body": "", "url": "https://h/i/1",
                       "prio": 3, "tags": []})
    assert sent[0]["actions"] == acts and sent[0]["priority"] == 5
    assert "actions" not in sent[1]
    assert sent[2]["actions"][0]["label"] == "이슈 열기"


def test_reg_op_and_piece_reject_same_name_twice_in_one_plugin():
    reg = plugin_registry.Reg("hm")
    reg.op("a-op", {"tier": "soft", "argv": ["true"]})
    with pytest.raises(ValueError, match="겹친다"):
        reg.op("a-op", {"tier": "soft", "argv": ["false"]})
    reg.prompt_piece("notify_cmd", print)
    with pytest.raises(ValueError, match="겹친다"):
        reg.prompt_piece("notify_cmd", repr)


def test_ntfy_note_actions_are_capped_at_three(monkeypatch):
    import publish
    sent = []
    monkeypatch.setattr(publish, "publish", lambda p: sent.append(p) or True)
    acts = [{"action": "view", "label": f"b{i}", "url": "v"} for i in range(5)]
    publish.send_note({"kind": "watch_fail", "title": "x", "body": "", "url": "",
                       "prio": 4, "tags": [], "actions": acts})
    assert [a["label"] for a in sent[0]["actions"]] == ["b0", "b1", "b2"]


# 판 C 가 config 에서 내보낸 개인·플러그인 상수. home 15(결정 947.24~947.26 — 정의는 `homeconf`. 그중 백업·TLS
# 넷은 이슈 #1051 에 핵심 `selfcheck` 로 갔다 — 여기서 재는 것은 config 에 되살아나지 않는다는 것뿐이다),
# Claude 계정 4(`claude_usage`), ntfy 발행 주소 1(`plugins/ntfy/publish.py`).
_HOME_CONSTANTS = ("LIGX1_SSH", "WG_HANDSHAKE_MAX_SEC", "WG_KEY_PEERS", "DISK_PCT_MAX",
                   "NTFY_HEALTH_URL", "BACKUP_SERVICE_UNIT", "BACKUP_TIMER_UNIT",
                   "BACKUP_MAX_AGE_SEC", "TLS_WARN_DAYS", "STATE_PATH",
                   "INFRA_HOSTS", "SLOT_SSH", "IPTIME_BASE", "IPTIME_USER", "IPTIME_PW_FILE",
                   "CLAUDE_ACCOUNTS_DIR", "CLAUDE_HOME_CREDS", "CLAUDE_HOME_STATE", "CLAUDE_SWITCH_LOG",
                   "NTFY_BASE")


def test_config_has_no_home_constants():
    """핵심 config 에 집·VPN·개인 머신 상수(와 Claude 계정, ntfy 발행 주소)가 되살아나지 않는다 — 정의는
    각 플러그인에 있다. 글자로 잰다(이름이 주석에 남은 것은 괜찮고, 대입문이 있으면 빨강)."""
    import re
    import config
    with open(config.__file__, encoding="utf-8") as f:
        src = f.read()
    back = [n for n in _HOME_CONSTANTS if re.search(rf"^{n}\s*=", src, re.M)]
    assert back == [], f"config.py 에 플러그인 상수가 있다: {back} — 그 플러그인으로(home 은 homeconf.py)"
    assert not [n for n in _HOME_CONSTANTS if hasattr(config, n)]
