"""공개 게이트 `pubgate.py`(4단계 판 B, 결정 1083.6~1083.9).

이 파일도 발행 트리라 게이트 셋 어디에도 걸리지 않아야 한다 — 비밀 견본, 사설 IP, 신원 값, 고객사 이름은
모두 조각을 이어 짓는다(`"ATA" "TT…"`, `".".join(...)`). 고객사 이름 견본은 지어낸 이름이다.
"""
import ast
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
# 발행 트리에서 빠진 자리를 막는 표지 — 있는지 재는 부름(`os.path.exists·isfile·isdir`, `Path.exists·is_file·is_dir`,
# `in_work_checkout()`)과 건너뛰기(`pytest.skip`·`skipif`). 모듈 전체 글이 아니라 그 자리를 읽는 함수에서 찾는다 — 모듈
# 어딘가의 `skip` 낱말을 표지로 읽던 그물이 함수 하나의 무방비 읽기를 놓쳤다(이슈 #20360, #20359 의 `test_pc_cli`).
_EXIST_CALLS = ("exists", "isfile", "isdir", "is_file", "is_dir", "in_work_checkout")
_SKIP = re.compile(r"\bskip(if)?\b")
_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _call_name(n):
    return ast.unparse(n.func).split(".")[-1] if isinstance(n, ast.Call) else ""


class _Guards:
    """한 시험 모듈에서 줄 하나가 발행 제외 자리 없이도 안 터지게 막혔는지 잰다. 막힘은 넷 가운데 하나다.

    ① 모듈 수준 표지 — `pytestmark = …skipif…`, 모듈 수준 `pytest.skip(…, allow_module_level=True)`.
    ② 그 줄을 품은 함수의 표지 — 건너뛰기 마커(`@pytest.mark.skipif(…)`, `needs_js = pytest.mark.skipif(…)` 를 꽂은 것),
       있는지 재는 부름(함수 안 어디든 — 경로를 지은 뒤 재는 꼴이 보통이다), 그 줄보다 앞선 `skip`(뒤에 오는 `skip` 은
       읽기가 먼저 터진다 — 그 줄을 품은 `try` 의 `except` 안이면 센다), 그 표지를 든 같은 모듈 헬퍼 부름.
    ③ 함수에 표지가 없어도 같은 모듈에서 그 함수를 부르는 자리가 모두 막혔다(`gate_marks_declared` 가 재고 부르는 헬퍼).
    ④ 모듈 수준 상수(`_PATH = join(…)`)면 그 이름을 쓰는 자리가 모두 막혔다."""

    def __init__(self, tree):
        self.tree = tree
        self.top = tree.body
        self.funcs = {n.name: n for n in self.top if isinstance(n, _FUNCS)}
        self.all_funcs = [n for n in ast.walk(tree) if isinstance(n, _FUNCS)]
        self.markers = {t.id for st in self.top if isinstance(st, ast.Assign) and _SKIP.search(ast.unparse(st.value))
                        for t in st.targets if isinstance(t, ast.Name)}
        self.module_guard = any(self._module_guard(st) for st in self.top)

    @staticmethod
    def _module_guard(st):
        if isinstance(st, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in st.targets):
            return bool(_SKIP.search(ast.unparse(st.value)))
        if isinstance(st, (*_FUNCS, ast.ClassDef)):
            return False
        return any(_call_name(n) == "skip" and any(k.arg == "allow_module_level" for k in n.keywords)
                   for n in ast.walk(st) if isinstance(n, ast.Call))

    @staticmethod
    def _span(f):
        return min([f.lineno] + [d.lineno for d in f.decorator_list]), f.end_lineno

    def _enclosing(self, line):
        hit = [f for f in self.all_funcs if self._span(f)[0] <= line <= self._span(f)[1]]
        return min(hit, key=lambda f: f.end_lineno - f.lineno) if hit else None

    def _skip_marked(self, f):
        return any(_SKIP.search(ast.unparse(d)) or (isinstance(d, ast.Name) and d.id in self.markers)
                   for d in f.decorator_list)

    def _own_kind(self, f):
        calls = [_call_name(n) for n in ast.walk(f) if isinstance(n, ast.Call)]
        if any(c in _EXIST_CALLS for c in calls):
            return "exist"
        return "skip" if self._skip_marked(f) or "skip" in calls else None

    @staticmethod
    def _in_handler(f, call, line):
        for t in ast.walk(f):
            if isinstance(t, ast.Try) and t.body[0].lineno <= line <= t.body[-1].end_lineno:
                if any(h.lineno <= call.lineno <= h.end_lineno for h in t.handlers):
                    return True
        return False

    def _local(self, f, line):
        if self._skip_marked(f):
            return True
        for n in ast.walk(f):
            if not isinstance(n, ast.Call):
                continue
            name = _call_name(n)
            if name in _EXIST_CALLS:
                return True
            if name == "skip" and (n.lineno <= line or self._in_handler(f, n, line)):
                return True
            if isinstance(n.func, ast.Name) and n.func.id in self.funcs and self.funcs[n.func.id] is not f:
                kind = self._own_kind(self.funcs[n.func.id])
                if kind == "exist" or (kind == "skip" and n.lineno <= line):
                    return True
        return False

    def guarded(self, line, depth=0):
        if self.module_guard:
            return True
        if depth > 6:
            return False
        f = self._enclosing(line)
        if f is None:
            return self._module_level(line, depth)
        if self._local(f, line):
            return True
        if self.funcs.get(f.name) is not f:
            return False
        sites = [n.lineno for n in ast.walk(self.tree)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == f.name]
        return bool(sites) and all(self.guarded(ln, depth + 1) for ln in sites)

    def _module_level(self, line, depth):
        st = next((s for s in self.top if s.lineno <= line <= s.end_lineno), None)
        if not isinstance(st, ast.Assign):
            return False
        names = {t.id for t in st.targets if isinstance(t, ast.Name)}
        if not names:
            return False
        uses = [n for n in ast.walk(self.tree)
                if isinstance(n, ast.Name) and n.id in names and isinstance(n.ctx, ast.Load)]
        for u in uses:
            if self._enclosing(u.lineno) is not None:
                if not self.guarded(u.lineno, depth + 1):
                    return False
                continue
            use_st = next(s for s in self.top if s.lineno <= u.lineno <= s.end_lineno)
            if not any(_call_name(n) in _EXIST_CALLS for n in ast.walk(use_st) if isinstance(n, ast.Call)):
                return False
        return True


def _excluded_refs(path, tree=None):
    """시험 모듈이 관제소 디렉터리·시험 자리에서 이어 짓는 경로 가운데 `PUBLISH_EXCLUDE` 에 드는 것 → [(줄, 경로)]."""
    ex = [e.rstrip("/") for e in pubgate.PUBLISH_EXCLUDE]
    if tree is None:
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


def _unguarded_refs(path):
    """`_excluded_refs` 가운데 그 줄을 품은 함수(또는 모듈 수준 표지·부르는 자리)가 막지 않은 것 → [(줄, 경로)]."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    refs = _excluded_refs(path, tree)
    if not refs:
        return []
    g = _Guards(tree)
    return [(ln, r) for ln, r in refs if not g.guarded(ln)]


def test_tests_reading_unpublished_paths_skip_without_them():
    """발행 트리에서 빠지는 자리(`PUBLISH_EXCLUDE` — `tests/live/`·`specs/`·`.watchdog/` 등)를 읽는 시험 모듈은 그 자리가
    없을 때 건너뛰는 표지를 그 자리를 읽는 함수에 둔다(`_Guards`). 머지 게이트는 작업 체크아웃에서 돌아 그 파일이 늘
    있고, 수집(`--collect-only`)은 실행 때 여는 파일을 못 본다 — 빠뜨리면 공개 레포 발행의 pytest 만 빨개져 머지마다 발행이 실패한다(이슈 #2379:
    `test_gestures_fixture` 가 `tests/live/gestures_fixture.py` 를 열다 FileNotFoundError, 12-04 19:01·20:19)."""
    bad = []
    for p, rel in pubgate.files(WD, pubgate.console_exclude()):
        name = os.path.basename(rel)
        if not (name.endswith(".py") and (name.startswith("test_") or name in ("conftest.py", "helpers.py"))):
            continue
        bad += [f"{rel}:{ln} → {r}" for ln, r in _unguarded_refs(p)]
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


def _unguarded_lines(tmp_path, src):
    f = tmp_path / "test_x.py"
    f.write_text(src, encoding="utf-8")
    return [ln for ln, _r in _unguarded_refs(f)]


_DECL = "os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.watchdog', 'repo.toml')"


def test_skip_in_another_function_is_not_a_guard(tmp_path):
    """다른 함수의 skip 은 표지가 아니다 — 모듈 어딘가의 `skip` 낱말로 「막았다」고 읽으면 #20359 의 `test_pc_cli` 처럼
    함수 하나가 발행 트리에서 FileNotFoundError 로 진다(이슈 #20360). 같은 함수라도 읽은 뒤에 오는 skip 은 표지가 아니다."""
    assert _unguarded_lines(tmp_path, (
        "import os, pytest\n"
        "def test_a():\n"
        f"    return open({_DECL}).read()\n"
        "def test_b():\n"
        "    pytest.skip('딴 까닭')\n")) == [3]
    # 고치기 전 `test_pc_cli.test_live_playwright_floor_matches_the_live_kind` 의 꼴 — 연 뒤에 skip
    assert _unguarded_lines(tmp_path, (
        "import os, pytest\n"
        "def test_a():\n"
        f"    live = open({_DECL}).read()\n"
        "    if not live:\n"
        "        pytest.skip('선언에 live 종류가 없다')\n")) == [3]


def test_guards_that_cover_the_reading_function_still_pass(tmp_path):
    """지금 통과하는 꼴은 계속 통과한다 — 같은 함수에서 재기, 앞선 skip, `except` 안 skip, 재는 헬퍼(부르기·불리기),
    모듈 수준 `pytestmark`·`skip(allow_module_level=True)`, 상수를 쓰는 함수의 skipif 마커."""
    cases = [
        # 같은 함수에서 지은 뒤 잰다(지금의 test_pc_cli)
        f"def test_a():\n    p = {_DECL}\n    if not os.path.isfile(p):\n        pytest.skip('x')\n    open(p)\n",
        # 앞선 skip
        "def test_a():\n    if not in_work_checkout():\n        pytest.skip('x')\n"
        f"    open({_DECL})\n",
        # 읽기를 품은 try 의 except 안 skip
        f"def test_a():\n    try:\n        open({_DECL})\n    except FileNotFoundError:\n        pytest.skip('x')\n",
        # 읽는 함수가 같은 모듈의 재는 헬퍼를 부른다
        "def _need(p):\n    if not os.path.exists(p):\n        pytest.skip('x')\n"
        f"def test_a():\n    p = {_DECL}\n    _need(p)\n    open(p)\n",
        # 읽는 헬퍼를 재는 함수만 부른다(`gate_marks_declared`·`_declared_claude_marks` 꼴)
        f"def _read():\n    return open({_DECL}).read()\n"
        f"def marks():\n    return _read() if os.path.isfile({_DECL}) else ''\n",
        # 모듈 수준 pytestmark
        f"P = {_DECL}\npytestmark = pytest.mark.skipif(not os.path.isfile(P), reason='x')\n"
        "def test_a():\n    open(P)\n",
        # 모듈 수준 skip(allow_module_level=True)
        f"P = {_DECL}\nif not os.path.exists(P):\n    pytest.skip('x', allow_module_level=True)\n"
        "def test_a():\n    open(P)\n",
        # 상수를 skipif 마커를 꽂은 시험과 그 시험만 부르는 헬퍼가 쓴다(`test_remote_branch_view_contract` 꼴)
        f"P = {_DECL}\nneeds = pytest.mark.skipif(not os.path.isfile(P), reason='x')\n"
        "def _read():\n    return open(P).read()\n@needs\ndef test_a():\n    assert _read()\n",
    ]
    for src in cases:
        assert _unguarded_lines(tmp_path, "import os, pytest\n" + src) == [], src
    # 상수를 쓰는 함수 하나라도 무방비면 그 상수 자리를 짚는다
    assert _unguarded_lines(tmp_path, (
        f"import os, pytest\nP = {_DECL}\nneeds = pytest.mark.skipif(not os.path.isfile(P), reason='x')\n"
        "@needs\ndef test_a():\n    open(P)\ndef test_b():\n    open(P)\n")) == [2]


def test_published_docs_do_not_link_unpublished_files():
    """공개본 문서는 공개본에 없는 파일을 링크하지 않는다(이슈 #20117 — 팀원이 안내서 1~5편의 조정자 안내 링크가 끊긴 것을
    보았다). HTML 이 걸리면 그 조각을 `<!-- 작업 레포만 -->` … `<!-- /작업 레포만 -->` 으로 감싼다."""
    bad = []
    for p, rel in pubgate.files(WD, pubgate.console_exclude()):
        if not rel.endswith((".md", ".html")):
            continue
        text = pubgate.public_text(rel, pubgate.read_text(p) or "")
        bad += [f"{rel}:{ln} → {url}" for ln, url in pubgate.unpublished_links(rel, text)]
        if rel.endswith(".html") and (pubgate.WORK_ONLY_OPEN in text or pubgate.WORK_ONLY_CLOSE in text):
            bad.append(f"{rel} 작업 레포 표지의 짝이 안 맞는다")
    assert not bad, "공개본에 없는 파일로 가는 링크: " + "; ".join(bad)


def test_work_checkout_guides_keep_the_coordinator_link():
    """작업 레포의 안내서 1~6편에는 조정자 안내로 가는 길이 남는다(이슈 #20117). 공개본에는 그 파일이 없다.
    그 길은 시리즈 띠이고 서빙할 때 그린다(`docs_page.guide_band`, 이슈 #1622)."""
    import docs_page
    docs = os.path.join(WD, "docs")
    if not os.path.isfile(os.path.join(docs, "coordinator-guide.html")):
        pytest.skip("공개본 — 조정자 안내가 없다")
    guides = sorted(n for n in os.listdir(docs) if n.startswith("console-guide-"))
    assert len(guides) == 6
    for n in guides:
        assert 'href="/docs/console/coordinator-guide.html"' in docs_page.guide_band(n), n


def test_publish_docs_drops_marked_html_and_unwraps_md_links(tmp_path):
    """HTML 은 표지로 감싼 조각만 빠지고 감싸지 않은 링크는 그물이 짚는다. md 는 빠지는 파일로 가는 링크만 글자로 풀린다."""
    root = _tree(tmp_path, {
        "docs/a.html": '<a href="b.html">둘</a>\n<!-- 작업 레포만 --><a href="coordinator-guide.html">조정</a>'
                       '<!-- /작업 레포만 -->\n<p>끝</p>\n',
        "docs/bad.html": '<p>\n<a href="coordinator-guide.html#x">조정</a>\n',
        "docs/c.md": "[`설계`](../specs/x.md#절) · [용어](../G.md) · [밖](https://example.com/specs/x.md) · "
                     f"[플](../plugins/{pubgate.PROJECT_PLUGINS[0]}/p.py)\n",
        "docs/same.md": "[용어](../G.md)\n"})
    assert pubgate.publish_docs(str(root)) == ["docs/a.html", "docs/c.md"]

    def read(rel):
        return (root / rel).read_text(encoding="utf-8")
    assert read("docs/a.html") == '<a href="b.html">둘</a>\n<p>끝</p>\n'
    assert read("docs/c.md") == "`설계` · [용어](../G.md) · [밖](https://example.com/specs/x.md) · 플\n"
    assert pubgate.unpublished_links("docs/bad.html", read("docs/bad.html")) == [(2, "coordinator-guide.html#x")]
    assert pubgate.unpublished_links("docs/c.md", "x\n[설계](../specs/x.md)\n") == [(2, "../specs/x.md")]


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


# ── 등록 전 빠른 검사 `quick_groups`(이슈 #20102) ──────────────────────────────────

def _quick(tmp_path, items, local=(), team=None, names=(CUSTOMER_HANGUL, CUSTOMER_LATIN)):
    g = pubgate.quick_groups(items, _names_file(tmp_path, *names), local=list(local), team=team)
    return {k: sorted((h.path, h.line, h.rule) for h in v) for k, v in g.items()}


def test_quick_groups_flags_personal_literal_and_identity(tmp_path):
    """일반 규칙(사설 IP)과 신원 값 — 줄 번호까지. 신원 값이 비었으면 신원 규칙은 없다."""
    items = [("a.py", f"x = 1\nHOST = '{PRIV_IP}'\n"), ("b.md", f"by {IDENT}\n")]
    assert _quick(tmp_path, items, local=[IDENT])["리터럴"] == [("a.py", 2, "priv_ip"), ("b.md", 1, pubgate.LOCAL)]
    assert _quick(tmp_path, items)["리터럴"] == [("a.py", 2, "priv_ip")]


def test_quick_groups_flags_customer_name_with_list_rules(tmp_path):
    """고객사 이름은 목록 파일의 규칙 그대로다 — 라틴은 단어 경계, 한글은 앞 글자가 한글이 아닐 때만. 다른 이름을 품은
    파일·한글 낱말 안의 이름은 거르기만 하고 맞지 않는다."""
    items = [("c.py", f"site = '{CUSTOMER_LATIN}'\n"), ("d.md", f"\n{CUSTOMER_HANGUL} 납품\n"),
             ("e.md", f"고{CUSTOMER_HANGUL} · x{CUSTOMER_LATIN}y\n")]
    assert _quick(tmp_path, items)["고객사"] == [("c.py", 1, "customer"), ("d.md", 2, "customer")]


def test_quick_groups_checks_paths_and_binary(tmp_path):
    """경로도 잰다(줄 0) — 바이너리(글 None)는 경로만."""
    items = [(f"docs/{CUSTOMER_LATIN}.md", "깨끗\n"), (f"img/{CUSTOMER_LATIN}.png", None)]
    assert _quick(tmp_path, items)["고객사"] == [(f"docs/{CUSTOMER_LATIN}.md", 0, "customer"),
                                               (f"img/{CUSTOMER_LATIN}.png", 0, "customer")]


def test_quick_groups_clean_text_has_no_hits(tmp_path):
    g = _quick(tmp_path, [("a.py", "x = 'example.com'\nip = '192.0.2.8'\n"), ("b.bin", None)], local=[IDENT])
    assert g == {"리터럴": [], "고객사": []}


def test_quick_groups_team_literal_only_inside_its_plugin(tmp_path):
    """팀 공용 글자는 그 플러그인 디렉터리 안에서만 받는다(`literal_hits` 와 같다)."""
    items = [("plugins/teamy/svc.py", f"U = '{PRIV_IP}'\n"), ("plugins/other/svc.py", f"U = '{PRIV_IP}'\n"),
             ("plugins/teamy-x/svc.py", f"U = '{PRIV_IP}'\n")]
    got = _quick(tmp_path, items, team={"plugins/teamy": frozenset({PRIV_IP})})["리터럴"]
    assert got == [("plugins/other/svc.py", 1, "priv_ip"), ("plugins/teamy-x/svc.py", 1, "priv_ip")]


def test_quick_groups_skips_what_the_gate_walk_skips(tmp_path):
    """게이트 걷기 밖(제외 자리·프로젝트 플러그인·산출물·캐시 이름)은 잡지 않는다 — 빠른 검사는 게이트의 부분이다."""
    bad = f"U = '{PRIV_IP}'\n"
    items = [(e + "x.py" if e.endswith("/") else e, bad) for e in pubgate.console_exclude()]
    items += [("a/__pycache__/x.py", bad), (".claude/worktrees/w/x.py", bad)]
    assert _quick(tmp_path, items)["리터럴"] == []
    assert not pubgate.in_publish_tree("specs/x.md") and pubgate.in_publish_tree("specsx/y.md")


def test_quick_groups_matches_gate_on_same_files(tmp_path, isolated):
    """같은 파일이면 트리 게이트(`literal_hits`·`customer_hits`)와 적중이 같다."""
    files = {"a.py": f"H = '{PRIV_IP}'\n{IDENT}\n", f"n/{CUSTOMER_LATIN}.txt": f"{CUSTOMER_HANGUL}\n",
             "plugins/teamy/plugin.py": f"TEAM_LITERALS = frozenset({{{PRIV_IP!r}}})\n",
             "plugins/teamy/s.py": f"{PRIV_IP}\n", "specs/s.md": f"{PRIV_IP}\n"}
    root = _tree(tmp_path, files)
    names = _names_file(tmp_path, CUSTOMER_HANGUL, CUSTOMER_LATIN)
    ex = pubgate.console_exclude()
    gate = (pubgate.literal_hits(str(root), local=[IDENT], team=pubgate.team_literals(str(root)), exclude=ex)
            + pubgate.customer_hits(str(root), names, exclude=ex))
    team = {"plugins/teamy": pubgate.team_literals_source(files["plugins/teamy/plugin.py"])}
    q = pubgate.quick_groups(sorted(files.items()), names, local=[IDENT], team=team)
    assert sorted(q["리터럴"] + q["고객사"]) == sorted(gate) and gate


def test_quick_groups_missing_customer_list_warns_and_skips(tmp_path, capsys):
    g = pubgate.quick_groups([("a.py", f"{CUSTOMER_LATIN}\n")], str(tmp_path / "none.txt"), local=[])
    assert isinstance(g["고객사"], pubgate.Skipped) and g["리터럴"] == []
    assert "고객사 이름 목록이 없다" in capsys.readouterr().err


def test_customer_names_env_wins_over_site(tmp_path, monkeypatch):
    f = tmp_path / "names.txt"
    f.write_text("x\n")
    monkeypatch.setenv("WATCHDOG_CUSTOMER_NAMES", str(f))
    assert pubgate._site_customer_file() == str(f)
    monkeypatch.setenv("WATCHDOG_CUSTOMER_NAMES", "")
    assert pubgate._site_customer_file() != str(f)


def test_the_ci_lane_waits_for_the_machine_instead_of_being_refused(tmp_path, monkeypatch):
    """맨 pytest 의 전체 시험은 루트 conftest 가 거절한다 — CI 와 새 클론이 부르는 이 레인은 기다려 돈다(이슈 #2669)."""
    seen = []
    monkeypatch.setattr(pubgate, "lane1_runs", lambda wd: [pubgate.Run("core", str(tmp_path), ["tests"], {"X": "1"})])
    monkeypatch.setattr(pubgate.subprocess, "run", lambda argv, cwd, env: seen.append(env) or subprocess.CompletedProcess(argv, 0))
    assert pubgate.run_lane1(str(tmp_path)) == 0
    assert seen[0]["WATCHDOG_FULL_TEST_WAIT"] == "1" and seen[0]["X"] == "1"
