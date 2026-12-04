"""공개 게이트 `pubgate.py`(4단계 판 B, 결정 1083.6~1083.9).

이 파일도 발행 트리라 게이트 셋 어디에도 걸리지 않아야 한다 — 비밀 견본, 사설 IP, 신원 값, 고객사 이름은
모두 조각을 이어 짓는다(`"ATA" "TT…"`, `".".join(...)`). 고객사 이름 견본은 지어낸 이름이다.
"""
import os
import re
import subprocess
import tarfile

import pytest

import pubgate

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 조각을 이어 지은 견본 — 글자 그대로 적으면 이 파일이 게이트에 걸린다.
PRIV_IP = ".".join(("10", "20", "30", "40"))
GITHUB_TOKEN = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
WEBHOOK = "https://discord" + ".com/api/webhooks/" + "123456789012345678/" + "AbC-dEf_9" * 7
IDENT = "zq" + "identuser"
SECRET_VALUE = "Zq" + "9xVv" * 7                       # 32자 — 관제소 토큰 꼴
CUSTOMER_HANGUL = "가" + "온"                          # 지어낸 고객사 이름
CUSTOMER_LATIN = "Zor" + "ban"
TEAM_PLUGIN = pubgate.PROJECT_PLUGINS[0]                # 팀 허용 목록에 든 플러그인 이름(`plugin_registry.TEAM_PLUGINS`)


def _tree(tmp_path, files):
    root = tmp_path / "tree"
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return root


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """빈 HOME(비밀 값 출처 없음)과 고정 신원 값 — 이 머신의 값을 읽지 않는다."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(pubgate, "local_values", lambda root=None: [IDENT])
    return home


def _names_file(tmp_path, *names):
    f = tmp_path / "customer-names.txt"
    f.write_text("# 고객사 이름 — 한 줄에 하나\n" + "\n".join(names) + "\n", encoding="utf-8")
    return str(f)


def test_ci_mode_skips_identity_and_customers(tmp_path, isolated, capsys):
    """`--ci` 는 비밀 패턴과 일반 규칙만 잰다 — 신원 값, 고객사 이름, 비밀 값 대조는 `--local` 몫이다."""
    wd = isolated / ".watchdog"
    wd.mkdir()
    (wd / "token").write_text(SECRET_VALUE + "\n", encoding="utf-8")
    root = _tree(tmp_path, {"a.txt": f"by {IDENT}\n", "b.txt": f"site {CUSTOMER_LATIN}\n",
                            "c.txt": f"tok = {SECRET_VALUE}\n"})
    names = _names_file(tmp_path, CUSTOMER_LATIN)
    assert pubgate.main(["--ci", str(root)]) == 0
    out = capsys.readouterr().out
    assert "합계 0" in out
    assert pubgate.main(["--local", str(root), "--customer-names", names]) == 1
    out = capsys.readouterr().out
    assert f"{pubgate.LOCAL} · a.txt:1" in out
    assert "customer · b.txt:1" in out
    assert "secret:value · c.txt:1" in out


def test_hits_never_print_matched_text(tmp_path, isolated, capsys):
    """출력은 「규칙 · 파일:줄」뿐이다 — CI 로그는 협업자가 본다. 일치한 글자가 어디에도 실리면 안 된다."""
    wd = isolated / ".watchdog"
    wd.mkdir()
    (wd / "token").write_text(SECRET_VALUE + "\n", encoding="utf-8")
    secrets = (GITHUB_TOKEN, WEBHOOK, PRIV_IP, IDENT, SECRET_VALUE, CUSTOMER_HANGUL, CUSTOMER_LATIN)
    root = _tree(tmp_path, {"s.txt": "\n".join(f"x {v} y" for v in secrets) + "\n"})
    names = _names_file(tmp_path, CUSTOMER_HANGUL, CUSTOMER_LATIN)
    assert pubgate.main(["--local", str(root), "--customer-names", names]) == 1
    cap = capsys.readouterr()
    text = cap.out + cap.err
    for v in secrets:
        assert v not in text, "일치한 글자가 출력에 실렸다"
    lines = [ln for ln in cap.out.splitlines() if not ln.startswith("[pubgate]")]
    assert len(lines) == len(secrets)
    for ln in lines:
        rule, where = ln.split(" · ")
        assert where.startswith("s.txt:") and where.split(":")[1].isdigit()


def test_discord_webhook_url_is_secret(tmp_path):
    """Discord 웹훅 URL(ptb·canary 채널, 옛 discordapp 도메인 포함)은 비밀 패턴이다."""
    tail = "/api/webhooks/" + "123456789012345678/" + "AbC-dEf_9" * 7
    variants = ["https://discord" + ".com" + tail, "https://ptb.discord" + ".com" + tail,
                "https://canary.discord" + ".com" + tail, "https://discordapp" + ".com" + tail]
    root = _tree(tmp_path, {f"w{i}.txt": f"url = {u}\n" for i, u in enumerate(variants)})
    hits = pubgate.secret_hits(str(root), values=False)
    assert sorted(h.path for h in hits) == [f"w{i}.txt" for i in range(len(variants))]
    assert {h.rule for h in hits} == {"secret:discord-webhook"}


def test_local_identity_rule_has_word_boundary(tmp_path, monkeypatch):
    """`USER=dev` 가 `develop` 에 걸리지 않는다 — 신원 값은 앞뒤가 글자가 아닐 때만 맞는다."""
    monkeypatch.setenv("HOME", "/" + "/".join(("srv", "zz")))
    monkeypatch.setenv("USER", "dev")
    monkeypatch.setattr(pubgate.socket, "gethostname", lambda: "")
    monkeypatch.setattr(pubgate, "_git_email", lambda root: "")
    root = _tree(tmp_path, {"a.txt": "git checkout develop\nDevOps devices\n",
                            "b.txt": "ssh dev@host\nowner: dev\n"})
    hits = pubgate.literal_hits(str(root), local=True)
    assert sorted((h.path, h.line) for h in hits if h.rule == pubgate.LOCAL) == [("b.txt", 1), ("b.txt", 2)]


def test_customer_rule_hangul_prefix(tmp_path):
    """한글이 든 이름은 바로 앞 글자가 한글이 아닐 때만 맞는다(낱말 안에 든 두 글자를 안 센다). 라틴 이름은
    쓴 대소문자 그대로, 앞뒤가 영숫자가 아닐 때만 맞는다(결정 1083.9)."""
    name = "신" + "한"
    names = _names_file(tmp_path, name, CUSTOMER_LATIN)
    root = _tree(tmp_path, {
        "in_word.txt": "대" + name + "다\n",              # 낱말 안 — 안 걸린다
        "head.txt": " " + name + "은행\n",                 # 앞이 공백 — 걸린다
        "paren.txt": "(" + name + ")\n",
        "latin_ok.txt": f"[{CUSTOMER_LATIN}] x\n",
        "latin_no.txt": f"{CUSTOMER_LATIN}ville {CUSTOMER_LATIN.lower()} X{CUSTOMER_LATIN}\n",
    })
    hits = pubgate.customer_hits(str(root), names)
    assert sorted(h.path for h in hits) == ["head.txt", "latin_ok.txt", "paren.txt"]
    assert {h.rule for h in hits} == {"customer"}


def test_customer_file_missing_warns_only(tmp_path, isolated, capsys):
    """목록이 없으면 경고만 하고 지나가되, 요약은 진짜 0(「고객사 0」)이 아니라 「고객사 건너뜀(목록 없음)」이다."""
    root = _tree(tmp_path, {"a.txt": f"site {CUSTOMER_LATIN}\n"})
    missing = str(tmp_path / "없는-목록.txt")
    hits = pubgate.customer_hits(str(root), missing)
    assert hits == [] and isinstance(hits, pubgate.Skipped)
    assert "경고" in capsys.readouterr().err
    assert pubgate.main(["--local", str(root), "--customer-names", missing]) == 0
    cap = capsys.readouterr()
    assert "경고" in cap.err and "합계 0" in cap.out
    assert "고객사 건너뜀(목록 없음)" in cap.out and "고객사 0" not in cap.out
    assert pubgate.main(["--local", str(root), "--customer-names", _names_file(tmp_path, "Qq" + "x")]) == 0
    assert "고객사 0 ·" in capsys.readouterr().out


@pytest.mark.parametrize("body", ["", "# 고객사 이름 — 한 줄에 하나\n   # 비워 둠\n\n"], ids=["빈 파일", "주석뿐"])
def test_customer_file_without_names_is_skipped_not_zero(tmp_path, isolated, capsys, body):
    """목록 파일이 있되 이름이 0개면(빈 파일·주석뿐) 대조를 하나도 안 한 것이다 — 「고객사 0」이 아니라
    「고객사 건너뜀(목록 비어 있음)」이고, 없음(「목록 없음」)과도 갈린다(#1961)."""
    root = _tree(tmp_path, {"a.txt": f"site {CUSTOMER_LATIN}\n"})
    names = tmp_path / "빈-목록.txt"
    names.write_text(body, encoding="utf-8")
    hits = pubgate.customer_hits(str(root), str(names))
    assert hits == [] and isinstance(hits, pubgate.Skipped) and hits.reason == "목록 비어 있음"
    assert "경고" in capsys.readouterr().err
    assert pubgate.main(["--local", str(root), "--customer-names", str(names)]) == 0
    out = capsys.readouterr().out
    assert "고객사 건너뜀(목록 비어 있음)" in out and "고객사 0" not in out


def test_skipped_reason_is_per_instance():
    """건너뜀 사유는 인스턴스마다다 — 한쪽 사유가 다른 쪽 요약을 바꾸지 않는다."""
    assert pubgate.group_label("고객사", pubgate.Skipped()) == "고객사 건너뜀(목록 없음)"
    assert pubgate.group_label("고객사", pubgate.Skipped("목록 비어 있음")) == "고객사 건너뜀(목록 비어 있음)"
    assert pubgate.group_label("고객사", []) == "고객사 0"


def test_paths_are_scanned_too(tmp_path, isolated, capsys):
    """파일 내용뿐 아니라 상대경로도 고객사 규칙과 일반 리터럴 규칙으로 잰다 — 경로 일치는 「규칙 · 경로:0」
    이고, 내용이 깨끗해도(바이너리여도) 걸린다. 신원 규칙은 경로에 대지 않는다."""
    names = _names_file(tmp_path, CUSTOMER_LATIN)
    root = _tree(tmp_path, {f"sites/{CUSTOMER_LATIN}/a.txt": "깨끗한 글\n",
                            f"net/{PRIV_IP}/c.txt": "깨끗한 글\n",
                            f"{IDENT}/b.txt": "깨끗한 글\n"})
    (root / "bin").mkdir()
    (root / "bin" / f"{CUSTOMER_LATIN}.dat").write_bytes(b"\0\1")
    assert pubgate.main(["--local", str(root), "--customer-names", names]) == 1
    out = capsys.readouterr().out
    lines = sorted(ln for ln in out.splitlines() if not ln.startswith("[pubgate]"))
    assert lines == [f"customer · bin/{CUSTOMER_LATIN}.dat:0", f"customer · sites/{CUSTOMER_LATIN}/a.txt:0",
                     f"priv_ip · net/{PRIV_IP}/c.txt:0"]
    assert pubgate.main(["--ci", str(root)]) == 1
    assert f"priv_ip · net/{PRIV_IP}/c.txt:0" in capsys.readouterr().out


def test_plugin_target_allows_team_literals_only_inside_plugin(tmp_path, isolated, capsys):
    """플러그인 발행(`--plugin`)은 그 플러그인 `plugin.py` 의 `TEAM_LITERALS` 를 그 플러그인 디렉터리 안에서만
    받는다 — 같은 발행본의 다른 파일(자리 안내 README 등)에서는 일치로 센다."""
    root = _tree(tmp_path, {
        "plugins/teamy/plugin.py": f"TEAM_LITERALS = frozenset({{{PRIV_IP!r}}})\n",
        "plugins/teamy/svc.py": f'URL = "http://{PRIV_IP}:8096/"\n',
        "README.md": f"서버 {PRIV_IP}\n",
    })
    missing = str(tmp_path / "없음.txt")
    assert pubgate.main(["--local", str(root), "--plugin", "teamy", "--customer-names", missing]) == 1
    out = capsys.readouterr().out
    assert "priv_ip · README.md:1" in out
    assert "plugins/teamy/" not in out
    # 받는 글자는 선언한 그 값뿐이다 — 플러그인 안이라도 다른 사설 주소는 걸린다
    other = ".".join(("10", "20", "30", "41"))
    (root / "plugins" / "teamy" / "svc.py").write_text(f'URL = "http://{other}/"\n', encoding="utf-8")
    assert pubgate.main(["--local", str(root), "--plugin", "teamy", "--customer-names", missing]) == 1
    assert "priv_ip · plugins/teamy/svc.py:1" in capsys.readouterr().out
    # frozenset 으로 넘기면 team_root 안에서만 받는다
    hits = pubgate.literal_hits(str(root), local=False, team=frozenset({PRIV_IP}),
                                team_root=str(root / "plugins" / "teamy"))
    assert [(h.path, h.rule) for h in hits if h.path == "README.md"] == [("README.md", "priv_ip")]


def _git(cwd, *args):
    p = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "core.hooksPath=/dev/null", *args],
                       cwd=cwd, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return p.stdout


def test_publish_tree_excludes(tmp_path):
    """제외 목록과 `PROJECT_PLUGINS` 가 발행 트리(`git archive` + `archive_pathspec`)에 없고, 같은 자리를 걷기
    제외(`console_exclude`)도 뺀다."""
    prefix = "tools/" + "watch" + "dog"
    repo = tmp_path / "repo"
    keep = ["console.py", "docs/guide.md", "plugins/ntfy/plugin.py", "tests/test_x.py"]
    drop = [e.rstrip("/") + ("/x.md" if e.endswith("/") else "") for e in pubgate.PUBLISH_EXCLUDE]
    drop += [f"plugins/{p}/plugin.py" for p in pubgate.PROJECT_PLUGINS]
    for rel in keep + drop:
        f = repo / prefix / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x\n", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "init")
    tar = tmp_path / "t.tar"
    p = subprocess.run(["git", "archive", "--format=tar", "-o", str(tar), "HEAD", "--",
                        *pubgate.archive_pathspec(prefix)], cwd=repo, capture_output=True, timeout=60)
    assert p.returncode == 0, p.stderr
    with tarfile.open(tar) as tf:
        got = sorted(n[len(prefix) + 1:] for n in tf.getnames()
                     if n.startswith(prefix + "/") and not n.endswith("/") and tf.getmember(n).isfile())
    assert got == sorted(keep)
    walked = sorted(rel for _p, rel in pubgate.files(str(repo / prefix), pubgate.console_exclude()))
    assert walked == sorted(keep)
    assert "edgesquare" in pubgate.PROJECT_PLUGINS


# 시험 파일 자리나 관제소 디렉터리를 가리키는 이름 — 이 이름에서 이은 경로만 「저장소 안 자리」로 센다(`tmp_path / "live"` 는 아니다).
_ANCHORS = re.compile(r"\b(__file__|WD|HERE|ROOT|TESTS)\b")
# 발행 트리에서 빠진 자리를 이 모듈이 따져 본다는 표지 — 기존 일곱 곳이 쓰는 꼴(`pytest.skip`·`skipif`·`in_work_checkout`·
# `os.path.exists`). 모듈 단위의 거친 표지다 — 어느 자리를 막는지까지는 재지 않는다.
_GUARDS = re.compile(r"\bskip(if)?\b|\bin_work_checkout\b|\bpath\.(exists|isfile|isdir)\(")


def _excluded_refs(path):
    """시험 모듈이 관제소 디렉터리·시험 자리에서 이어 짓는 경로 가운데 `PUBLISH_EXCLUDE` 에 드는 것 → [(줄, 경로)]."""
    import ast
    ex = [e.rstrip("/") for e in pubgate.PUBLISH_EXCLUDE]
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and ast.unparse(n.func).split(".")[-1] in ("join", "Path"):
            parts = [a.value for a in n.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
        elif (isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div) and isinstance(n.right, ast.Constant)
              and isinstance(n.right.value, str)):
            parts = [n.right.value]
        else:
            continue
        rel = "/".join(p.strip("/") for p in parts if p.strip("/"))
        if not rel or not _ANCHORS.search(ast.unparse(n)):
            continue
        # 시험 자리(`dirname(__file__)`)에서 이었으면 `live/…` 가 관제소 기준 `tests/live/…` 다
        if any(c == e or c.startswith(e + "/") for c in (rel, "tests/" + rel) for e in ex):
            out.append((n.lineno, rel))
    return out


def test_tests_reading_unpublished_paths_skip_without_them():
    """발행 트리에서 빠지는 자리(`PUBLISH_EXCLUDE` — `tests/live/`·`specs/`·`.watchdog/` 등)를 읽는 시험 모듈은 그 자리가
    없을 때 건너뛰는 표지를 둔다. 머지 게이트는 작업 체크아웃에서 돌아 그 파일이 늘 있고, 수집(`--collect-only`)은 실행
    때 여는 파일을 못 본다 — 빠뜨리면 공개 레포 발행의 pytest 만 빨개져 머지마다 발행이 실패한다(이슈 #2379:
    `test_gestures_fixture` 가 `tests/live/gestures_fixture.py` 를 열다 FileNotFoundError, 12-04 19:01·20:19)."""
    bad = []
    for p, rel in pubgate.files(WD, pubgate.console_exclude()):
        name = os.path.basename(rel)
        if not (name.endswith(".py") and (name.startswith("test_") or name in ("conftest.py", "helpers.py"))):
            continue
        refs = _excluded_refs(p)
        if refs:
            with open(p, encoding="utf-8") as f:
                if not _GUARDS.search(f.read()):
                    bad += [f"{rel}:{ln} → {r}" for ln, r in refs]
    assert not bad, "발행 트리에 없는 자리를 건너뛰기 표지 없이 읽는다: " + "; ".join(bad)


def test_excluded_refs_sees_join_path_and_div(tmp_path):
    """그물의 눈 — `os.path.join(dirname(__file__), "live", …)`·`Path(__file__).parent / "live"`·`join(WD, "specs", …)` 는
    잡고, `tmp_path / "live"`(저장소 밖)와 발행되는 자리(`tests/data`)는 잡지 않는다."""
    f = tmp_path / "test_x.py"
    f.write_text(
        "import os, pathlib\n"
        "A = os.path.join(os.path.dirname(__file__), 'live', 'seed.py')\n"
        "B = pathlib.Path(__file__).parent / 'live'\n"
        "C = os.path.join(WD, 'specs', 'a.md')\n"
        "def t(tmp_path):\n"
        "    return tmp_path / 'live', os.path.join(os.path.dirname(__file__), 'data', 'x')\n",
        encoding="utf-8")
    assert [ln for ln, _r in _excluded_refs(f)] == [2, 3, 4]


def test_walk_skips_worktree_dir(tmp_path):
    """관제소가 레포 뿌리면 `.claude/worktrees/` 가 트리 안에 생긴다(이슈 #2294 판 A) — 걷기에서 뺀다."""
    (tmp_path / ".claude" / "worktrees" / "w1").mkdir(parents=True)
    (tmp_path / ".claude" / "worktrees" / "w1" / "x.py").write_text("x\n", encoding="utf-8")
    (tmp_path / "keep.py").write_text("x\n", encoding="utf-8")
    assert [rel for _p, rel in pubgate.files(str(tmp_path))] == ["keep.py"]


def test_plugin_dirs_outside_team_helper(tmp_path, isolated):
    """도우미 `plugin_dirs_outside_team` — `plugins/*` 디렉터리 가운데 `plugin_registry.TEAM_PLUGINS` 밖 이름(이름 순).
    파일·캐시 디렉터리·`plugins/` 없음은 빈 칸이다. 상수는 AST 로 읽어도 `plugin_registry` 본체와 같다."""
    import plugin_registry
    assert pubgate.team_plugin_names() == plugin_registry.TEAM_PLUGINS
    assert TEAM_PLUGIN in plugin_registry.TEAM_PLUGINS
    root = _tree(tmp_path, {"plugins/ntfy/plugin.py": "x = 1\n", f"plugins/{TEAM_PLUGIN}/plugin.py": "x = 1\n",
                            "plugins/loose.txt": "디렉터리가 아닌 것\n", "plugins/zeta/__pycache__/x.pyc": "캐시\n"})
    assert pubgate.plugin_dirs_outside_team(str(root)) == ["ntfy", "zeta"]
    only = _tree(tmp_path / "o", {f"plugins/{TEAM_PLUGIN}/plugin.py": "x = 1\n"})
    assert pubgate.plugin_dirs_outside_team(str(only)) == []
    assert pubgate.plugin_dirs_outside_team(str(tmp_path / "no-such-tree")) == []


def test_gate_does_not_refuse_general_plugins(tmp_path, isolated):
    """게이트는 팀 허용 밖 플러그인을 막지 않는다 — 일반 플러그인은 발행본에 실린다(개인 콘솔 팀원 몫)."""
    root = _tree(tmp_path, {"plugins/ntfy/plugin.py": "TEAM_LITERALS = frozenset()\n"})
    groups = pubgate.local_groups(str(root), names_file=_names_file(tmp_path, CUSTOMER_LATIN))
    assert list(groups) == ["비밀", "리터럴", "고객사"]
    assert pubgate.report(groups) == 0


def test_secret_gate_zero_on_secret_scrub_itself():
    """secret-scrub 은 발행 트리 안이다(결정 1083.6) — 제 견본도 조각 조립이라 비밀 패턴 0건이다."""
    d = os.path.join(WD, "secret-scrub")
    assert os.path.isfile(os.path.join(d, "scrub.py"))
    assert pubgate.secret_hits(d, values=False) == []
