"""세션 쪽 플러그인 `claude-plugin/`(5단계 판 B, 이슈 #1106) — 모양, 훅 배치, 관제소 없는 머신, 그물.

플러그인은 관제소 트리 안에 있어 발행본에 그대로 실린다. 발행 레포 루트의 `.claude-plugin/marketplace.json` 이
`./claude-plugin` 을 가리키는 디렉터리 마켓플레이스다(결정 1103.2). `claude plugin` 관리 명령은 늘
`CLAUDE_CONFIG_DIR=<tmp_path>` 로 격리해 돌린다 — 사용자의 실제 설정을 건드리지 않는다.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

import pytest

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(WD, "claude-plugin")
MARKET = os.path.join(WD, ".claude-plugin", "marketplace.json")
MANIFEST = os.path.join(PLUGIN, ".claude-plugin", "plugin.json")


def _claude():
    """claude CLI 자리 — PATH, 없으면 사용자 설치 자리. 둘 다 없으면 빈 값."""
    found = shutil.which("claude")
    if found:
        return found
    alt = os.path.expanduser("~/.local/bin/claude")
    return alt if os.access(alt, os.X_OK) else ""


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ── 모양(Task 1) ─────────────────────────────────────────────────────────────

def test_plugin_validates(tmp_path):
    """마켓 파일과 플러그인 매니페스트의 모양 — JSON 은 늘 재고, `claude plugin validate` 는 CLI 가 있을 때만."""
    market = _load(MARKET)
    assert market["name"] == "watchdog"
    assert market["owner"]["name"]
    rows = market["plugins"]
    assert [r["name"] for r in rows] == ["watchdog"]
    assert rows[0]["source"] == "./claude-plugin"
    assert os.path.isdir(os.path.join(os.path.dirname(os.path.dirname(MARKET)),
                                      rows[0]["source"]))
    man = _load(MANIFEST)
    assert man["name"] == "watchdog"
    # 원본 트리의 버전은 개발 표식이다 — 발행·배포가 찍는다(결정 1103.3, 판 C·E). 발행본(이 파일이 발행
    # 트리 사본의 pytest 와 발행 레포 CI 에서도 돈다)은 `bin/publish` 가 찍은 `0.<YYYYMMDD>.<커밋 수>` 다.
    assert re.fullmatch(r"0\.0\.0-dev|0\.\d{8}\.\d+", man["version"]), man["version"]

    exe = _claude()
    if not exe:
        pytest.skip("claude CLI 없음 — JSON 모양만 쟀다")
    env = dict(os.environ, CLAUDE_CONFIG_DIR=str(tmp_path / "cfg"))
    for target in (WD, PLUGIN):
        p = subprocess.run([exe, "plugin", "validate", "--json", target], capture_output=True,
                           text=True, env=env, cwd=str(tmp_path), timeout=120)
        out = p.stdout + p.stderr
        assert p.returncode == 0, out
        try:
            rep = json.loads(p.stdout)
        except ValueError:
            # `--json` 이전 CLI — 글 출력에 경고 0 을 잰다(그 판엔 디렉터리 점검 절이 없다).
            assert "Validation passed" in out and "warning" not in out.lower(), out
            continue
        assert rep["success"], out
        # 경고도 0 이어야 한다 — 따옴표 없는 `${CLAUDE_PLUGIN_ROOT}` 같은 것이 여기서 잡힌다(hooks.json
        # 은 contents 쪽). `directory` 는 공개 카탈로그 제출 점검이라(아이콘·README·LICENSE) 재지 않는다
        # — 이 플러그인은 제출하지 않고 우리 마켓으로만 나간다(이슈 #1230).
        # `bin/` 경고(claude.ai 가 bin/ 에 파일 있는 플러그인을 거절한다)는 뺀다 — Claude Code 는 싣고, 이 플러그인은
        # claude.ai 에 올리지 않는다(우리 마켓으로만 나간다). 검증기가 2026-12 에 더한 경고다.
        for part in [rep["manifest"], *rep["contents"]]:
            warns = [w for w in part["warnings"] if not (w.get("path") == "bin" and "claude.ai" in w.get("message", ""))]
            assert not part["errors"] and not warns, json.dumps(part, ensure_ascii=False)


# ── 훅(Task 3) ───────────────────────────────────────────────────────────────

HOOKS_JSON = os.path.join(PLUGIN, "hooks", "hooks.json")
SID = "0f0e0d0c-1111-4222-8333-944455556666"
# 옛 개인 settings.json 의 배치(판 B Task 0 실측 표) — (이벤트, matcher, 스크립트, 인자, timeout, asyncRewake).
# 플러그인은 이 줄들을 그대로 싣는다. 판 C 가 settings.json 의 같은 줄을 빼므로 여기가 정본이 된다.
SETTINGS_LAYOUT = sorted([
    ("SessionStart", None, "session-issue-context.py", "2", 5, False),       # 멈춤 문의 판 번호(이슈 #20676)
    ("SessionStart", None, "code-inbox.py", "", 5, False),
    ("CwdChanged", None, "code-inbox.py", "", 5, False),
    ("PostToolUse", None, "code-inbox-gate.sh", "", 5, False),
    ("UserPromptSubmit", None, "code-inbox-gate.sh", "", 5, False),
    ("PreToolUse", "Bash", "worktree-archive-guard.py", "", 15, False),
    ("Stop", None, "code-inbox-gate.sh", "", 5, False),
    ("Stop", None, "code-inbox.py", "--wait", 43200, True),
    # 이슈 #1992 — 옛 settings.json 에는 없던 두 줄(권한 요청 폰 답, heredoc 안 `$$(` 막기)
    ("PreToolUse", "Bash", "heredoc-dollar-guard.py", "", 5, False),
    ("PermissionRequest", None, "perm-ask.py", "", 259260, False),
    # 이슈 #2112 판 2 — 멈춤 문(매처 없음: 서브에이전트·모든 도구). 작업 허가를 기다리는 자리라 시한이 사흘이다(이슈 #20676)
    ("PreToolUse", None, "session-stop-gate.sh", "", 259200, False),
    # 이슈 #2294 판 D — 팀 규칙 한 겹(새 세션·/clear·압축 뒤, subagent)
    ("SessionStart", "startup|clear|compact", "team-rules.py", "", 5, False),
    ("SubagentStart", None, "team-rules.py", "", 5, False),
    # 이슈 #20153 — 대화 글로만 물은 턴을 결정 카드로 되돌린다
    ("Stop", None, "ask-card.py", "", 10, False),
    ("Stop", None, "said-gate.py", "", 10, False),          # 처리를 안 남긴 사람 말(이슈 #20836)
    # 이슈 #20339 — 모델을 안 적은 subagent 호출에 설정 모델을 채운다
    ("PreToolUse", "Agent|Task", "subagent-model.py", "", 5, False),
    # 이슈 #20765 — 환경변수 출력의 비밀값 가리기(앞: 실패한 명령도 가려지게, 뒤: 가리기)
    ("PreToolUse", "Bash", "env-mask.sh", "", 5, False),
    ("PostToolUse", "Bash", "env-mask.sh", "", 15, False),
], key=repr)
_SCRIPT_RE = re.compile(r'"\$\{CLAUDE_PLUGIN_ROOT\}/hooks/([\w.-]+)"')


def _hook_rows():
    """hooks.json → [(이벤트, matcher, 스크립트, 인자, timeout, asyncRewake, 명령)]."""
    rows = []
    for ev, groups in _load(HOOKS_JSON)["hooks"].items():
        for g in groups:
            for h in g["hooks"]:
                cmd = h["command"]
                scripts = _SCRIPT_RE.findall(cmd)
                assert scripts, cmd
                tail = cmd.rsplit('"', 1)[1].strip()
                rows.append((ev, g.get("matcher"), scripts[-1], tail, h.get("timeout"),
                             bool(h.get("asyncRewake")), cmd))
    return rows


def test_hooks_json_matches_settings_layout():
    rows = _hook_rows()
    assert sorted((r[:6] for r in rows), key=repr) == SETTINGS_LAYOUT
    for *_, cmd in rows:
        # `${CLAUDE_PLUGIN_ROOT}` 는 늘 따옴표 안이다(validate 경고 — 공백 든 경로에서 낱말이 갈린다).
        assert "${CLAUDE_PLUGIN_ROOT}" not in cmd.replace('"${CLAUDE_PLUGIN_ROOT}/', "")
        for name in _SCRIPT_RE.findall(cmd):
            assert os.path.isfile(os.path.join(PLUGIN, "hooks", name)), name


def _no_console_env(tmp_path, *, unset_tree):
    """관제소가 없는 머신 — HOME 은 비었고, PATH 에는 python3·bash·git·dirname 만 있고 `watchdog` 가 없다.
    `unset_tree` 면 `WATCHDOG_TREE` 키 자체가 없어 PATH·홈 갈래로 찾고, 아니면 빈 값(「없음」 명시)이다.
    git 을 싣는 이유: 없으면 가드가 git 호출에서 예외로 접혀(fail-open) 「관제소 없음」 갈래를 안 재고도 초록이 된다."""
    pbin = tmp_path / "pbin"
    pbin.mkdir(exist_ok=True)
    for exe in ("python3", "bash", "git", "dirname"):
        link = pbin / exe
        if not link.exists():
            link.symlink_to(shutil.which(exe) if exe != "python3" else os.path.realpath(sys.executable))
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("WATCHDOG_", "CLAUDE_WT_", "CODE_INBOX"))}
    env.update(PATH=str(pbin), HOME=str(home), CLAUDE_PLUGIN_ROOT=PLUGIN,
               CLAUDE_CODE_SESSION_ID=SID, CODE_INBOX_WAIT_MAX="5")
    if not unset_tree:
        env["WATCHDOG_TREE"] = ""
    assert shutil.which("watchdog", path=env["PATH"]) is None
    return env


def _payload(ev, cwd, wt):
    data = {"hook_event_name": ev, "session_id": SID, "cwd": cwd}
    if ev == "PreToolUse":
        # 가드가 관제소가 있으면 막았을 명령이다 — 백업 없는 진짜 연결 워크트리와 대상을 못 읽는 세그먼트.
        # 관제소가 없으면 목록을 읽는 자리에서 조용히 끝나야 한다.
        data.update(tool_name="Bash",
                    tool_input={"command": f"git worktree remove {wt}; git worktree remove $(ls)"})
    if ev == "CwdChanged":
        data["new_cwd"] = cwd
    return json.dumps(data)


@pytest.mark.parametrize("unset_tree", [True, False], ids=["path-miss", "tree-empty"])
def test_hook_exits_zero_without_console(tmp_path, unset_tree):
    """팀 규칙 훅 밖의 모든 줄이 관제소 없는 머신에서 출력 없이 0 — 세션을 막지 않는다(공통 계약)."""
    env = _no_console_env(tmp_path, unset_tree=unset_tree)
    _repo, wt = _repo_with_worktree(tmp_path)
    # 대기 중인 우편 — 빠른 문(`code-inbox-gate.sh`)이 그냥 끊지 않고 `code-inbox.py` 를 exec 하게 한다.
    inbox = tmp_path / "inbox"
    pending = inbox / SID / "pending"
    pending.mkdir(parents=True)
    (pending / "m1.json").write_text("{}", encoding="utf-8")
    env["WATCHDOG_CODE_INBOX"] = str(inbox)
    for ev, _m, _s, _a, _t, _r, cmd in _hook_rows():
        if _s == "team-rules.py":
            # 팀 규칙 훅은 관제소 없이도 규칙을 내는 것이 계약이다(spec 3.6) — 이 공통 계약(관제소가 없으면 출력 없이 0)에서 빠진다
            continue
        p = subprocess.run(["bash", "-c", cmd], input=_payload(ev, str(tmp_path), wt), env=env,
                           capture_output=True, text=True, cwd=str(tmp_path), timeout=30)
        assert (p.returncode, p.stdout, p.stderr) == (0, "", ""), (ev, cmd, p.stdout, p.stderr)
    # 우편함은 그대로이고 where 기록도 없다(관제소 몫). 홈 아래 상태 자리도 만들지 않는다.
    assert sorted(os.listdir(inbox)) == [SID] and os.listdir(pending) == ["m1.json"]
    assert not (tmp_path / "home" / ".watchdog").exists()


# ── 팀 규칙 한 겹(이슈 #2294 판 D 작업 3) ──────────────────────────────────────

TEAM_RULES = os.path.join(PLUGIN, "rules", "team-rules.md")
_TR_VER = "0.20261205.7"


def _team_rules_copy(tmp_path, text="규칙 하나\n규칙 둘\n"):
    """임시 플러그인 사본 — 진짜 훅 스크립트, 채운 규칙 글, 판이 찍힌 매니페스트."""
    root = tmp_path / "plug"
    (root / "hooks").mkdir(parents=True)
    (root / "rules").mkdir()
    (root / ".claude-plugin").mkdir()
    shutil.copy(_hook("team-rules.py"), root / "hooks" / "team-rules.py")
    (root / "rules" / "team-rules.md").write_text(text, encoding="utf-8")
    (root / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"name": "watchdog", "version": _TR_VER}), encoding="utf-8")
    return root


def _run_team_rules(script, stdin, **extra):
    env = {k: v for k, v in os.environ.items() if k != "WATCHDOG_TEAM_RULES"}
    env.update(extra)
    return subprocess.run([sys.executable, str(script)], input=stdin, env=env,
                          capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize("ev", ["SessionStart", "SubagentStart"])
def test_team_rules_hook_emits_for_both_events(tmp_path, ev):
    """두 자리 모두 JSON 한 덩이 — 첫 줄이 판을 밝히고 규칙 글이 따른다(spec 3.6)."""
    root = _team_rules_copy(tmp_path)
    p = _run_team_rules(root / "hooks" / "team-rules.py",
                        json.dumps({"hook_event_name": ev, "session_id": SID}))
    assert (p.returncode, p.stderr) == (0, ""), p.stderr
    assert len(p.stdout.strip().splitlines()) == 1, p.stdout
    out = json.loads(p.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == ev
    ctx = out["additionalContext"]
    assert ctx.splitlines()[0] == f"관제소 팀 규칙(플러그인 {_TR_VER})"
    assert "규칙 하나\n규칙 둘" in ctx


def test_team_rules_hook_silent_cases(tmp_path):
    """끄기·규칙 없음·못 읽는 입력·다른 이벤트 — 출력 없이 0."""
    root = _team_rules_copy(tmp_path)
    script = root / "hooks" / "team-rules.py"
    ok = json.dumps({"hook_event_name": "SessionStart"})
    cases = [
        (ok, {"WATCHDOG_TEAM_RULES": "off"}),
        (ok, {"WATCHDOG_TEAM_RULES": " OFF "}),
        ("not json", {}),
        ("", {}),
        (json.dumps({"hook_event_name": "Stop"}), {}),
        (json.dumps(["SessionStart"]), {}),
    ]
    for stdin, extra in cases:
        p = _run_team_rules(script, stdin, **extra)
        assert (p.returncode, p.stdout, p.stderr) == (0, "", ""), (stdin, extra, p.stdout, p.stderr)
    os.remove(root / "rules" / "team-rules.md")
    p = _run_team_rules(script, ok)
    assert (p.returncode, p.stdout, p.stderr) == (0, "", "")


def test_team_rules_hook_silent_while_placeholder(tmp_path):
    """규칙 글이 아직 빈 틀(표지 줄이 남음)이면 훅은 아무것도 내지 않는다(계획 8절 갈림 ③)."""
    root = _team_rules_copy(tmp_path, "머리 문장\n\n<!-- 후보표 결정 뒤 채운다(이슈 #2294 판 D 작업 6) -->\n")
    for ev in ("SessionStart", "SubagentStart"):
        p = _run_team_rules(root / "hooks" / "team-rules.py", json.dumps({"hook_event_name": ev}))
        assert (p.returncode, p.stdout, p.stderr) == (0, "", "")


def test_team_rules_subagent_gets_short_text(tmp_path):
    """subagent 짧은 판(이슈 #20340) — 파일이 있으면 SubagentStart 만 그 글을 싣고 머리 줄에 밝힌다. 세션 시작은 온 판이다."""
    root = _team_rules_copy(tmp_path)
    (root / "rules" / "team-rules-subagent.md").write_text("짧은 규칙\n", encoding="utf-8")
    script = root / "hooks" / "team-rules.py"
    sub = json.loads(_run_team_rules(script, json.dumps({"hook_event_name": "SubagentStart"})).stdout)
    ctx = sub["hookSpecificOutput"]["additionalContext"]
    assert ctx.splitlines()[0] == f"관제소 팀 규칙(플러그인 {_TR_VER}, subagent 짧은 판)"
    assert "짧은 규칙" in ctx and "규칙 하나" not in ctx
    main = json.loads(_run_team_rules(script, json.dumps({"hook_event_name": "SessionStart"})).stdout)
    ctx = main["hookSpecificOutput"]["additionalContext"]
    assert ctx.splitlines()[0] == f"관제소 팀 규칙(플러그인 {_TR_VER})"
    assert "규칙 하나" in ctx and "짧은 규칙" not in ctx


def test_team_rules_repo_subagent_text():
    """저장소의 subagent 짧은 판 — 온 판보다 훨씬 짧고, subagent 가 지킬 것(바깥 안 바꿈·BLOCKED·한국어·리뷰어 안 부름)이 있다."""
    p = _run_team_rules(_hook("team-rules.py"), json.dumps({"hook_event_name": "SubagentStart"}))
    assert (p.returncode, p.stderr) == (0, ""), p.stderr
    ctx = json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]
    assert ctx.splitlines()[0].endswith(", subagent 짧은 판)")
    with open(TEAM_RULES, encoding="utf-8") as f:
        full = f.read()
    assert len(ctx) < len(full) / 3, len(ctx)
    for word in ("controller", "BLOCKED", "한국어", "리뷰어", "claude.ai"):
        assert word in ctx, word


def test_team_rules_repo_text_is_filled_and_emitted():
    """저장소의 규칙 글은 채워졌다(작업 6, 결정 2294.21~35) — 진짜 훅이 세션 시작에 머리 문장부터 싣고,
    관제소 흐름이 부르는 이름(독립 확인·합격선·완료/절단/인계·watchdog:code-reviewer)이 글에 있다."""
    with open(TEAM_RULES, encoding="utf-8") as f:
        text = f.read()
    assert "후보표 결정 뒤 채운다" not in text
    p = _run_team_rules(_hook("team-rules.py"), json.dumps({"hook_event_name": "SessionStart"}))
    assert (p.returncode, p.stderr) == (0, ""), p.stderr
    ctx = json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]
    assert ctx.splitlines()[0].startswith("관제소 팀 규칙(플러그인 ")
    assert ctx.splitlines()[2].startswith("이 규칙은 관제소 흐름이 기대는 최소다.")
    for word in ("독립 확인", "합격선", "완료", "절단", "인계", "watchdog:code-reviewer", "외부 영향"):
        assert word in ctx, word


def test_team_rules_text_under_8000():
    """머리 줄을 더한 주입 글이 8,000자 이하 — 훅 출력 10,000자 상한 아래에 여유를 둔다(spec 3.6)."""
    with open(TEAM_RULES, encoding="utf-8") as f:
        text = f.read()
    assert len("관제소 팀 규칙(플러그인 0.0.0-dev)") + 2 + len(text.strip()) <= 8000


def test_no_claude_md_at_plugin_root():
    """플러그인 뿌리의 CLAUDE.md 는 실리지 않고 validate 가 경고한다 — 규칙은 훅이 싣는다(spec 3.6)."""
    assert not os.path.exists(os.path.join(PLUGIN, "CLAUDE.md"))


def test_session_start_has_team_rules_matcher():
    """팀 규칙은 새 세션·/clear·압축 뒤(재개·갈래는 앞 대화에 이미 있다)와 subagent 시작에 싣는다."""
    hooks = _load(HOOKS_JSON)["hooks"]
    assert any(g.get("matcher") == "startup|clear|compact"
               and any("team-rules.py" in h["command"] for h in g["hooks"])
               for g in hooks["SessionStart"])
    assert "SubagentStart" in hooks
    assert any("team-rules.py" in h["command"] for g in hooks["SubagentStart"] for h in g["hooks"])


def _console_env(tree, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_WT_", "CODE_INBOX"))}
    env.update(WATCHDOG_TREE=str(tree), CLAUDE_PLUGIN_ROOT=PLUGIN, CLAUDE_CODE_SESSION_ID=SID)
    env.update(extra)
    return env


def _hook(name):
    return os.path.join(PLUGIN, "hooks", name)


def _fake_tree(tmp_path, config_src, name="tree"):
    """관제소 트리로 인정되는 최소 꼴 — `config.py` 와 실행 파일 `bin/watchdog`(부른 인자를 찍는 가짜 디스패처)."""
    tree = tmp_path / name
    (tree / "bin").mkdir(parents=True)
    (tree / "config.py").write_text(config_src, encoding="utf-8")
    disp = tree / "bin" / "watchdog"
    disp.write_text('#!/bin/sh\necho "DISPATCH $*"\n', encoding="utf-8")
    disp.chmod(0o755)
    return tree


def test_session_context_hook_uses_tree_attach(tmp_path):
    """관제소 트리의 `bin/issue-attach` 출력이 SessionStart 주입문이 된다(옛 훅과 같은 모양)."""
    tree = _fake_tree(tmp_path, "MERGE_REPOS = {}\n")
    att = tree / "bin" / "issue-attach"
    att.write_text("#!/bin/sh\necho '★ #378 [open] 시험 이슈 (attach)'\n", encoding="utf-8")
    att.chmod(0o755)
    p = subprocess.run([sys.executable, _hook("session-issue-context.py")], input="{}",
                       env=_console_env(tree), capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "SessionStart"
    assert "#378" in out["additionalContext"] and "--end <완료|절단|인계>" in out["additionalContext"]
    # 실행 파일이 아니면 조회하지 않는다.
    att.chmod(0o644)
    p = subprocess.run([sys.executable, _hook("session-issue-context.py")], input="{}",
                       env=_console_env(tree), capture_output=True, text=True, timeout=30)
    assert (p.returncode, p.stdout) == (0, "")


def test_code_inbox_hook_claims_with_console(tmp_path):
    """관제소 트리(이 트리)의 `codeinbox` 로 우편을 집는다 — 빠른 문을 지나 PostToolUse 맥락에 붙는다."""
    inbox = tmp_path / "inbox"
    env = _console_env(WD, WATCHDOG_CODE_INBOX=str(inbox))
    probe = ("import sys; sys.path.insert(0, sys.argv[1]); import codeinbox; "
             "codeinbox.post(sys.argv[2], '[관제소 /code 코멘트] 플러그인 우편', 's', {})")
    subprocess.run([sys.executable, "-c", probe, WD, SID], env=env, check=True, timeout=30)
    ev = json.dumps({"hook_event_name": "PostToolUse", "session_id": SID})
    p = subprocess.run(["bash", _hook("code-inbox-gate.sh")], input=ev, env=env,
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PostToolUse" and "플러그인 우편" in out["additionalContext"]
    p = subprocess.run(["bash", _hook("code-inbox-gate.sh")], input=ev, env=env,
                       capture_output=True, text=True, timeout=30)
    assert (p.returncode, p.stdout) == (0, "")


def _git(*args, cwd):
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, timeout=30)


def _repo_with_worktree(tmp_path):
    repo, wt = tmp_path / "repo", tmp_path / "wt"
    repo.mkdir()
    _git("init", "-q", "-b", "develop", cwd=repo)
    _git("-c", "user.email=t@t.test", "-c", "user.name=t", "commit", "-q", "--allow-empty",
         "-m", "init", "--no-verify", cwd=repo)
    _git("worktree", "add", "-q", str(wt), "-b", "feat", cwd=repo)
    return repo, wt


def _guard(tree, cmd, archive):
    env = _console_env(tree, CLAUDE_WT_ARCHIVE_DIR=str(archive))
    data = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
    p = subprocess.run([sys.executable, _hook("worktree-archive-guard.py")], input=data, env=env,
                       capture_output=True, text=True, timeout=30, cwd=tempfile.gettempdir())
    assert p.returncode == 0, p.stderr
    if not p.stdout.strip():
        return None
    return json.loads(p.stdout)["hookSpecificOutput"]


@pytest.mark.parametrize("config_src, fires, base", [
    ("MERGE_REPOS = {{'x': {{'path': {repo!r}, 'base': 'develop'}}}}\n", True, "develop"),
    ("MERGE_REPOS = {{}}\n", False, None),                        # 지킬 저장소가 없다 — 조용
    ("MERGE_REPOS = {{'o': {{'path': {other!r}, 'base': 'main'}}}}\n", False, None),  # 목록 밖
    ("raise RuntimeError('깨진 설정')\n", True, None),             # 못 읽었다 — 전면 발화, base 안 지어냄
], ids=["listed", "no-rows", "outside", "broken-config"])
def test_guard_reads_repos_from_console_config(tmp_path, config_src, fires, base):
    """저장소 목록은 박힌 값이 아니라 관제소 `config.MERGE_REPOS` 다(공통 계약). 안내 명령은 찾은 트리의
    `worktree_archive.py` 를 가리키고, 그 저장소의 base 를 붙인다."""
    repo, wt = _repo_with_worktree(tmp_path)
    tree = _fake_tree(tmp_path, config_src.format(repo=str(repo), other=str(tmp_path / "other")))
    archive = tmp_path / "archive"
    (wt / "memo.txt").write_text("커밋 안 한 메모", encoding="utf-8")      # 잃을 것이 있어야 훅이 말한다(#20613)
    out = _guard(tree, f"git worktree remove {wt}", archive)
    if not fires:
        assert out is None
        return
    assert out["permissionDecision"] == "deny"
    reason = out["permissionDecisionReason"]
    assert f"python3 {os.path.realpath(tree)}/worktree_archive.py {wt}" in reason
    assert (f"--base {base}" in reason) if base else ("--base" not in reason)
    # 그것을 담은 지금 시점의 백업이 있으면 통과한다.
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(wt), capture_output=True,
                         text=True, check=True).stdout.strip()
    (archive / "a" / "untracked").mkdir(parents=True)
    (archive / "a" / "untracked" / "memo.txt").write_text("커밋 안 한 메모", encoding="utf-8")
    (archive / "a" / "meta.json").write_text(json.dumps({"branch": "feat", "sha": sha}),
                                            encoding="utf-8")
    assert _guard(tree, f"git worktree remove {wt}", archive) is None


def test_guard_skips_config_for_plain_commands(tmp_path):
    """지우는 세그먼트가 없으면 관제소 config 를 싣지 않는다 — Bash 호출마다 도는 자리다."""
    tree = _fake_tree(tmp_path, "raise SystemExit('config 를 실었다')\n")
    assert _guard(tree, "git status && ls", tmp_path / "archive") is None


# ── handoff-relay·ctx(Task 4) ────────────────────────────────────────────────

def _load_lib(name, env):
    """플러그인 lib/ 모듈을 `env` 로 새로 싣는다 — 자리 상수가 import 때 정해진다."""
    import importlib.util
    saved = {k: os.environ.get(k) for k in env}
    os.environ.update({k: v for k, v in env.items() if v is not None})
    for k, v in env.items():
        if v is None:
            os.environ.pop(k, None)
    try:
        spec = importlib.util.spec_from_file_location(f"plugin_{name}_t",
                                                      os.path.join(PLUGIN, "lib", f"{name}.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_relay_console_paths_follow_tree():
    """관제소 자리: 트리가 없으면 비고, 있으면 그 트리의 `bin/relay-guard` 다 — relay 가 관제소에 닿는 길은 그 CLI
    하나다(이슈 #1159 Task 12 — relay 는 tracker 를 싣지 않는다, 배포 사본 자리도 더 보지 않는다)."""
    relay = _load_lib("relay", {"WATCHDOG_TREE": ""})
    assert relay.GUARD_CLI == ""
    relay = _load_lib("relay", {"WATCHDOG_TREE": WD})
    assert relay.GUARD_CLI == os.path.join(os.path.realpath(WD), "bin", "relay-guard")
    assert not hasattr(relay, "WATCHDOG_DIRS") and not hasattr(relay, "ATTACH_CLI")


@pytest.mark.parametrize("cmd", ["handoff-relay", "ctx"])
def test_plugin_bin_runs_through_symlink(tmp_path, cmd):
    """`bin/` 의 두 명령은 심링크로 불려도 lib/ 를 찾는다(세션 PATH 에 실린다 — 측정 요약)."""
    link = tmp_path / cmd
    link.symlink_to(os.path.join(PLUGIN, "bin", cmd))
    p = subprocess.run([str(link), "--help"], capture_output=True, text=True, timeout=30,
                       env=dict(os.environ, WATCHDOG_TREE=""))
    assert p.returncode == 0 and "usage:" in p.stdout, p.stderr


# ── 발사 프롬프트의 도구 글자(Task 5) ──────────────────────────────────────────

# 발사 프롬프트 원본(측정 요약 「발사 프롬프트가 부르는 것」의 핵심 몫). 프로젝트 플러그인의 휴일 가드 줄은
# 그 플러그인 몫이라 여기서 재지 않는다(공통 계약).
LAUNCH_SOURCES = ("issues.py", "prompt_pieces.py", "batch.py", "coord.py", "steward.py",
                  "merge_worker.py")
_TOOL_LITERAL = re.compile(r"\.claude/tools/|\.claude/bin/")


def test_launch_prompts_have_no_tool_literal(monkeypatch):
    """발사문 원본에 세션 도구의 자리 글자가 없다 — 컨텍스트 측정은 `{wd_ctx}`(`config.CTX_CMD`)로 채운다."""
    import glob

    import config
    import issues
    import prompt_pieces

    paths = [os.path.join(WD, f) for f in LAUNCH_SOURCES]
    paths += sorted(glob.glob(os.path.join(WD, "prompts", "*.md")))
    hits = []
    for path in paths:
        with open(path, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if _TOOL_LITERAL.search(line):
                    hits.append(f"{os.path.relpath(path, WD)}:{n}")
    assert not hits, hits

    # 기본값은 플러그인 명령이다(루트 conftest 가 사이트 설정 없음으로 고정한다).
    assert config.CTX_CMD == "ctx --json"
    assert prompt_pieces.fill("{wd_ctx}") == "{wd_ctx}"            # 콘솔은 남기고(이슈 #1153)
    assert prompt_pieces.fill_machine("{wd_ctx}") == "ctx --json"   # 실행기가 채운다
    # 갈래 셋(조사 · 설계 — plan 권한과 design 방향 · 나머지)이 각자 측정 줄을 싣는다.
    kinds = {"do": {}, "probe": {"mode": "probe"}, "design": {"mode": "design"},
             "plan-mode": {"perm_mode": "plan"}}
    for name, kw in kinds.items():
        text = prompt_pieces.fill_machine(issues.followup_block(7, 70, False, **kw))
        assert "측정은 `ctx --json`(감 추정 금지)." in text, name
        assert "{wd_ctx}" not in text and "ctx.py" not in text, name
    # 사이트 값은 글자 그대로 나간다 — 사용자 site.toml 이 판 전 글자를 지키는 길이다.
    monkeypatch.setattr(config, "CTX_CMD", "python3 /opt/x/ctx.py --json")
    text = prompt_pieces.fill_machine(issues.followup_block(7, 70, False))
    assert "측정은 `python3 /opt/x/ctx.py --json`(감 추정 금지).\n" in text


# ── 발행(Task 7) ─────────────────────────────────────────────────────────────

def test_plugin_is_in_publish_tree():
    """플러그인과 마켓 파일은 발행 트리에 든다 — 제외 목록에 걸리지 않는다(결정 1103.2)."""
    import pubgate
    rels = {rel for _abs, rel in pubgate.files(WD, pubgate.console_exclude())}
    assert ".claude-plugin/marketplace.json" in rels
    want = {os.path.relpath(os.path.join(dp, f), WD).replace(os.sep, "/")
            for dp, dns, fns in os.walk(PLUGIN)
            for f in fns if "__pycache__" not in dp}
    assert want and want <= rels, sorted(want - rels)
    spec = pubgate.archive_pathspec("tools/watchdog")
    for p in (".claude-plugin", "claude-plugin"):
        assert f":(exclude)tools/watchdog/{p}" not in spec


# ── 그물(Task 8) ─────────────────────────────────────────────────────────────

# 결정 1103.13 — 플러그인 자산의 홈 아래 Claude 설정 자리는 이 둘만 받는다. 나머지 설정 아래 자리, 절대 홈 경로,
# 사설 대역 주소(10.85 대역)는 0 이다.
HOME_ALLOWED = ("/projects", "/jobs")
_CLAUDE_DIR = re.compile(r"\.claude(?![-\w])")
# 결정 1103.13 의 예외 하나 — 저장소 상대 워크트리 자리 `<저장소 뿌리>/.claude/worktrees/`(Claude Code `EnterWorktree`
# 가 받는 자리, `handoff-relay restore` 가 짓는다)는 홈 설정 자리가 아니다. 그 줄에 홈 표지가 하나라도 있으면 예외가
# 아니다 — `~/.claude/worktrees` 는 여전히 걸린다. `HOME_ALLOWED` 에 넣지 않는다(그 둘은 CLAUDE_CONFIG_DIR 검사도 먹인다).
_REPO_WORKTREES = re.compile(r"""(?:/|["'],\s*["'])worktrees\b""")
_HOME_MARK = re.compile(r"~|\$HOME|\bHOME\b|expanduser|Path\.home")


def _home_claude_hits(line):
    """한 줄에서 허용 밖 `.claude` 자리 — 걸린 조각 목록(빈 목록이면 통과)."""
    hits = []
    for m in _CLAUDE_DIR.finditer(line):
        rest = line[m.end():]
        if rest.startswith(HOME_ALLOWED):
            continue
        if _REPO_WORKTREES.match(rest) and not _HOME_MARK.search(line):
            continue
        hits.append(line[max(0, m.start() - 12):m.end() + 12])
    return hits
_HOME_ABS = re.compile("/" + "home" + "/")
_PRIV_NET = re.compile(r"(?<![\d.])10\." + "85" + r"\.")
_CODE_EXT = (".py", ".sh")


def _plugin_files():
    roots = [PLUGIN, os.path.dirname(MARKET)]
    for root in roots:
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d != "__pycache__"]
            for f in sorted(fns):
                yield os.path.join(dp, f)


def _is_code(path):
    return path.endswith(_CODE_EXT) or os.path.basename(os.path.dirname(path)) == "bin"


def test_home_path_net_allows_only_repo_relative_worktrees():
    """예외의 양쪽 — 저장소 상대 워크트리 자리는 통과, 같은 자리라도 홈 표지가 붙으면 걸린다."""
    for ok in ('WORKTREES_SUBDIR = os.path.join(".claude", "worktrees")',
               "자리는 `<메인 뿌리>/.claude/worktrees/<새 브랜치>`",
               'p = os.path.join(root, ".claude", "worktrees", name)',
               'JOBS = os.path.join(CFG, ".claude/jobs")'):
        assert _home_claude_hits(ok) == [], ok
    for bad in ('os.path.expanduser("~/.claude/worktrees")',
                '"~/.claude/worktrees"',
                'os.path.join(os.environ["HOME"], ".claude", "worktrees")',
                'pathlib.Path.home() / ".claude/worktrees"',
                'cd $HOME/.claude/worktrees',
                'os.path.join(root, ".claude", "settings.json")',
                '<뿌리>/.claude/worktreesx'):
        assert _home_claude_hits(bad), bad


def test_plugin_assets_have_no_home_paths(tmp_path):
    hits, cfg_missing = [], []
    for path in _plugin_files():
        rel = os.path.relpath(path, WD)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        for n, line in enumerate(text.splitlines(), 1):
            if _HOME_ABS.search(line) or _PRIV_NET.search(line):
                hits.append(f"{rel}:{n}")
            hits += [f"{rel}:{n} {h!r}" for h in _home_claude_hits(line)]
        uses = any(".claude" + a in text for a in HOME_ALLOWED)
        if _is_code(path) and uses and "CLAUDE_CONFIG_DIR" not in text:
            cfg_missing.append(rel)
    assert not hits, hits
    assert not cfg_missing, f"jobs·projects 를 쓰는 코드가 CLAUDE_CONFIG_DIR 을 안 본다: {cfg_missing}"

    # 두 자리를 쓰는 코드는 CLAUDE_CONFIG_DIR 이 있으면 그 아래를 본다 — 실어서 잰다.
    cfg = str(tmp_path / "cfg")
    relay = _load_lib("relay", {"CLAUDE_CONFIG_DIR": cfg, "WATCHDOG_TREE": ""})
    ctx = _load_lib("ctx", {"CLAUDE_CONFIG_DIR": cfg})
    assert relay.JOBS_DIR == os.path.join(cfg, "jobs")
    assert relay.PROJECTS_DIR == os.path.join(cfg, "projects")
    assert ctx.PROJECTS == os.path.join(cfg, "projects")
    relay = _load_lib("relay", {"CLAUDE_CONFIG_DIR": None, "WATCHDOG_TREE": ""})
    ctx = _load_lib("ctx", {"CLAUDE_CONFIG_DIR": None})
    assert relay.JOBS_DIR == os.path.expanduser(os.path.join("~", ".claude", "jobs"))
    assert ctx.PROJECTS == os.path.expanduser(os.path.join("~", ".claude", "projects"))


SAMPLE_TOKEN = "plugin-net-sample-token-7f3c9a"


def test_plugin_never_prints_token(tmp_path):
    """견본 토큰을 홈 아래 `.watchdog/token` 자리에 두고, 관제소가 있는 머신(이 트리)에서 훅 여덟 줄과 두 명령을
    돌린다 — 어느 출력에도 그 값이 없다. 관제소 CLI(`issue-attach`)는 닫힌 포트로 돌려 실패 갈래까지 잰다."""
    home = tmp_path / "home"
    (home / ".watchdog").mkdir(parents=True)
    (home / ".watchdog" / "token").write_text(SAMPLE_TOKEN + "\n", encoding="utf-8")
    repo, wt = _repo_with_worktree(tmp_path)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("CLAUDE_WT_", "CODE_INBOX")) and k != "WATCHDOG_TOKEN"}
    env.update(HOME=str(home), WATCHDOG_TREE=WD, CLAUDE_PLUGIN_ROOT=PLUGIN, CLAUDE_CODE_SESSION_ID=SID,
               WATCHDOG_OPS="http://127.0.0.1:9", WATCHDOG_TRACKER_DB=str(tmp_path / "tracker.db"),
               CODE_INBOX_WAIT_MAX="1", XDG_STATE_HOME=str(tmp_path / "state"),
               HANDOFF_RELAY_CLAUDE="/bin/false", CLAUDE_CONFIG_DIR=str(tmp_path / "cfg"))
    outs = []
    for ev, _m, _s, _a, _t, _r, cmd in _hook_rows():
        p = subprocess.run(["bash", "-c", cmd], input=_payload(ev, str(repo), wt), env=env,
                           capture_output=True, text=True, cwd=str(repo), timeout=60)
        outs.append((cmd, p.stdout + p.stderr))
    bins = os.path.join(PLUGIN, "bin")
    for argv in ([os.path.join(bins, "handoff-relay"), "measure", "--cwd", str(repo)],
                 [os.path.join(bins, "handoff-relay"), "--dry-run", "--cwd", str(repo)],
                 [os.path.join(bins, "ctx"), "--json", SID]):
        p = subprocess.run(argv, env=env, capture_output=True, text=True, cwd=str(repo), timeout=60)
        outs.append((" ".join(argv[1:]), p.stdout + p.stderr))
    # 관제소 CLI 가 실제로 불려 토큰을 읽는 갈래를 지났는지 — 붙이기 CLI 를 직접 한 번 돌려 둔다.
    p = subprocess.run([os.path.join(WD, "bin", "issue-attach")], env=env, capture_output=True,
                       text=True, cwd=str(repo), timeout=60)
    outs.append(("issue-attach", p.stdout + p.stderr))
    leaked = [name for name, out in outs if SAMPLE_TOKEN in out]
    assert not leaked, leaked


def test_relay_memory_pointers_under_config_dir(tmp_path):
    """⏸ 줄 찾기는 설정 디렉터리의 `projects` 아래를 보고, 경로는 그 설정 디렉터리 기준으로 적는다."""
    mem = tmp_path / "cfg" / "projects" / "-x" / "memory"
    mem.mkdir(parents=True)
    (mem / "MEMORY.md").write_text("- ⏸ i9-wt 재개\n- 다른 줄\n", encoding="utf-8")
    relay = _load_lib("relay", {"CLAUDE_CONFIG_DIR": str(tmp_path / "cfg"), "WATCHDOG_TREE": ""})
    assert relay._memory_pointers("i9-wt") == [("projects/-x/memory/MEMORY.md", "- ⏸ i9-wt 재개")]


# ── 관제소 찾기 — 비로그인 셸(리뷰 Important 2) ────────────────────────────────

def _wdtree():
    import importlib.util
    spec = importlib.util.spec_from_file_location("plugin_wdtree_t", os.path.join(PLUGIN, "lib", "wdtree.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _local_bin_link(home, tree):
    """홈 아래 `.local/bin/watchdog` → 트리의 `bin/watchdog` 링크(배포·설치가 까는 자리)."""
    lb = home / ".local" / "bin"
    lb.mkdir(parents=True, exist_ok=True)
    (lb / "watchdog").symlink_to(tree / "bin" / "watchdog")


def test_wdtree_finds_tree_without_local_bin_on_path(tmp_path):
    """PATH 에 홈 아래 `.local/bin` 이 없는 셸에서도 그 자리의 링크로 트리를 찾는다. PATH 앞쪽의 트리 아닌
    `watchdog`(이 플러그인의 심처럼 실제 자리가 트리가 아닌 것)는 건너뛴다."""
    wdtree = _wdtree()
    tree = _fake_tree(tmp_path, "")
    home = tmp_path / "home"
    _local_bin_link(home, tree)
    env = {"HOME": str(home), "PATH": os.path.join(PLUGIN, "bin") + os.pathsep + "/usr/bin:/bin"}
    assert wdtree.tree(env) == os.path.realpath(tree)
    # 트리가 아닌 디렉터리의 `watchdog` 만 있으면 못 찾는다(관제소 없음).
    (home / ".local" / "bin" / "watchdog").unlink()
    assert wdtree.tree(env) == ""
    # `config.py` 만 있고 `bin/watchdog` 가 없는 트리는 인정하지 않는다.
    os.unlink(tree / "bin" / "watchdog")
    assert wdtree.tree({"WATCHDOG_TREE": str(tree)}) == ""


def _shim(env, *args):
    return subprocess.run([os.path.join(PLUGIN, "bin", "watchdog"), *args], capture_output=True,
                          text=True, env=env, timeout=30)


def test_watchdog_shim_execs_tree_dispatcher(tmp_path):
    """세션 PATH 의 `watchdog` 심은 찾은 트리의 디스패처로 인자를 그대로 넘긴다 — PATH 에 심 자신만 있고
    홈 아래 `.local/bin` 이 PATH 에 없는 비로그인 셸 꼴로 잰다."""
    tree = _fake_tree(tmp_path, "")
    home = tmp_path / "home"
    _local_bin_link(home, tree)
    env = {k: v for k, v in os.environ.items() if k != "WATCHDOG_TREE"}
    env.update(HOME=str(home), PATH=os.path.join(PLUGIN, "bin") + os.pathsep + "/usr/bin:/bin")
    p = _shim(env, "url", "a b")
    assert (p.returncode, p.stdout) == (0, "DISPATCH url a b\n"), p.stderr


def test_watchdog_shim_without_console_hints(tmp_path):
    """관제소가 없으면 심은 0 이 아닌 값(127)과 한 줄 안내로 끝난다 — 출력(stdout)은 비어 `$(watchdog url)` 이
    엉뚱한 글자를 받지 않는다."""
    home = tmp_path / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if k != "WATCHDOG_TREE"}
    env.update(HOME=str(home), PATH=os.path.join(PLUGIN, "bin") + os.pathsep + "/usr/bin:/bin")
    p = _shim(env, "url")
    assert p.returncode == 127 and p.stdout == "", (p.returncode, p.stdout)
    assert len(p.stderr.strip().splitlines()) == 1 and "관제소" in p.stderr
