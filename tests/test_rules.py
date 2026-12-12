"""규칙 화면 재기(이슈 #20293 판 1) — 가짜 홈·가짜 저장소는 모두 `tmp_path` 다. 라이브 `~/.claude` 를 읽지 않는다."""
import json
import os
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import claudedirs  # noqa: E402
import config  # noqa: E402
import defaults  # noqa: E402
import rules  # noqa: E402
import slashcmds  # noqa: E402
import tracker  # noqa: E402

LIM = {"limit": 12000, "near": 90, "target": 70}
_REAL_RUN_GIT = rules._run_git

_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
        "GIT_AUTHOR_DATE": "2026-12-01T10:00:00+09:00", "GIT_COMMITTER_DATE": "2026-12-01T10:00:00+09:00"}


def _git(root, *args, env=None):
    subprocess.run(["git", "-C", str(root), "-c", "commit.gpgsign=false", *args], check=True,
                   capture_output=True, env={**os.environ, **_ENV, **(env or {})})


def _repo(root, files):
    """files: {상대 경로: 글} — 쓰고 git init·add·commit 한다."""
    root.mkdir(parents=True, exist_ok=True)
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    return root


@pytest.fixture
def world(tmp_path, monkeypatch):
    """가짜 홈(cfg 는 git 저장소 `cc` 로 등록), 저장소 `aa`(관제소 몫 — 팀 규칙 원문) · `bb`(.claude 가 cfg 안 폴더로 심링크)."""
    home = tmp_path / "home"
    cfg = _repo(home / ".claude", {"CLAUDE.md": "글로벌\n@~/.claude/memory-global/MEMORY.md\n[n](notes/a.md)\n",
                                   "notes/a.md": "노트\n", "memory-global/MEMORY.md": "- [x](x.md)\n",
                                   "memory-global/x.md": "x\n", "memory-global/stray.md": "y\n",
                                   "project-configs/bb/CLAUDE.md": "bb 본체\n[s](../CLAUDE.md)\n",
                                   "project-configs/bb/sub/CLAUDE.md": "깊은 규칙\n"})
    aa = _repo(home / "git" / "aa", {"CLAUDE.md": "aa 규칙\n[d](docs/d.md)\n", "docs/d.md": "[gone](../nope/x.md)\n",
                                     "web/CLAUDE.md": "하위\n", "claude-plugin/rules/team-rules.md": "팀 규칙\n",
                                     ".watchdog/repo.toml": "schema = 1\n"})
    bb = _repo(home / "git" / "bb", {"src/CLAUDE.md": "가" * 12001})
    (bb / ".claude").symlink_to(cfg / "project-configs" / "bb")
    deploy = tmp_path / "deploy"
    (deploy / "claude-plugin" / "rules").mkdir(parents=True)
    (deploy / "claude-plugin" / "rules" / "team-rules.md").write_text("팀 규칙\n", encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_RULES_HOME", str(home))
    monkeypatch.setenv("WATCHDOG_RULES_DEPLOY", str(deploy))
    for k in list(config.MERGE_REPOS):
        monkeypatch.delitem(config.MERGE_REPOS, k)
    for k, label, p in (("aa", "에이", aa), ("bb", "비비", bb), ("cc", "홈", cfg)):
        monkeypatch.setitem(config.MERGE_REPOS, k, {"label": label, "path": str(p), "base": "main", "github": ""})
    monkeypatch.setattr(config, "SELF_REPO", ("aa", ""))
    rules.forget()
    yield {"home": home, "cfg": cfg, "aa": aa, "bb": bb, "deploy": deploy}
    rules.forget()


def _ctx(world):
    return rules.Ctx(str(world["home"]), rules.registry(), LIM)


def test_u16_counts_astral_as_two():
    assert rules.u16("가a") == 2
    assert rules.u16("😀") == 2 and len("😀") == 1
    text = "가" * 24999 + "😀"            # 코드포인트 25,000 · UTF-16 25,001
    assert len(text) == 25000 and rules.u16(text) == 25001
    assert rules.judge(rules.u16(text), rules.MEMORY_LIMIT, "u16", LIM) == "fix"


def test_judge_thresholds():
    lim = LIM
    assert rules.judge(12001, 12000, "cp", lim) == "fix"
    assert rules.judge(12000, 12000, "cp", lim) == "look"
    assert rules.judge(10800, 12000, "cp", lim) == "look"          # 90% 이상
    assert rules.judge(10799, 12000, "cp", lim) == "ok"
    assert rules.judge(17500, 25000, "u16", lim) == "ok"           # 70% 초과여야 살필 것
    assert rules.judge(17501, 25000, "u16", lim) == "look"
    assert rules.judge(5, None, "cp", lim) == "ok"


def test_judge_memory_index_line_count():
    """메모리 목차 줄 — 200줄을 넘으면 길이가 짧아도 고칠 것이다(결정 R3). 200줄 정확히는 길이로만 판다."""
    assert rules.judge(100, rules.MEMORY_LIMIT, "u16", LIM, lines=201) == "fix"
    assert rules.judge(100, rules.MEMORY_LIMIT, "u16", LIM, lines=200) == "ok"
    assert rules.judge(17501, rules.MEMORY_LIMIT, "u16", LIM, lines=200) == "look"
    assert rules.judge(25001, rules.MEMORY_LIMIT, "u16", LIM, lines=3) == "fix"


def test_lost_lines_by_line_count():
    assert rules.lost_lines("x\n" * 200) == []
    got = rules.lost_lines("x\n" * 200 + "둘백한째\n끝\n")
    assert [(d["line"], d["partial"]) for d in got] == [(201, False), (202, False)]
    assert got[0]["text"] == "둘백한째"


def test_lost_lines_by_length_marks_partial():
    head = "가" * 24990 + "\n"                 # 24,991
    got = rules.lost_lines(head + "나" * 20 + "\n" + "다\n")
    assert [(d["line"], d["partial"]) for d in got] == [(2, True), (3, False)]


def test_lost_lines_exact_fill_is_not_partial():
    """앞 줄까지가 한도를 꼭 채우면 다음 줄은 「일부」가 아니라 통째로 안 실린다(결정 R13)."""
    got = rules.lost_lines("가" * 24999 + "\n" + "a\n")
    assert [(d["line"], d["partial"]) for d in got] == [(2, False)]


def test_lost_lines_numbers_lines_like_links():
    """줄은 `"\\n"` 으로만 가른다 — `links` 와 같은 줄 번호(결정 R13). 끝 줄바꿈 뒤 빈 조각은 줄이 아니다(결정 R14)."""
    text = "x\u2028y\n" + "x\n" * 200 + "끝"
    got = rules.lost_lines(text)
    assert [(d["line"], d["text"]) for d in got] == [(201, "x"), (202, "끝")]     # splitlines 면 U+2028 이 줄을 하나 더 만든다
    assert rules.line_count(text) == 202 and rules.line_count("a\nb\n") == 2 and rules.line_count("") == 0


def test_lost_lines_counts_utf16_and_cuts_text():
    """길이는 UTF-16 으로 쌓는다 — 코드포인트로는 안 넘는 줄이 넘는다. 보이는 글은 줄바꿈 뗀 앞 80자."""
    head = "😀" * 12500                       # 코드포인트 12,500 · UTF-16 25,000
    got = rules.lost_lines(head + "\n" + "다" * 100 + "\n")
    assert [(d["line"], d["partial"]) for d in got] == [(1, True), (2, False)]
    assert got[1]["text"] == "다" * 80


def test_strip_code_keeps_line_numbers():
    text = "a\n```\n[x](gone.md)\n```\n<!-- [y](gone.md)\n-->\n`[z](gone.md)` [w](here.md)\n"
    out = rules.strip_code(text)
    assert out.count("\n") == text.count("\n")
    assert "gone.md" not in out and "here.md" in out


def test_links_edge_shapes(tmp_path):
    home = str(tmp_path / "h")
    d = tmp_path / "r"
    (d / "docs").mkdir(parents=True)
    (d / "docs" / "a b.md").write_text("x", encoding="utf-8")
    (d / "ok.md").write_text("x", encoding="utf-8")
    text = ("[1](ok.md#절)\r\n[2](docs/a%20b.md)\r\n[3](missing.md)\r\n[4](/issues/5)\r\n[5](터미널)\r\n"
            "[6](<odd path.md>)\r\n[7](https://x/y.md)\r\n@docs/none.md\r\n@사람\r\n[8](~/no/such.md)\r\n")
    targets, broken = rules.links(str(d / "CLAUDE.md"), text, home)
    assert broken == [{"target": "missing.md", "line": 3}, {"target": "docs/none.md", "line": 8},
                      {"target": "~/no/such.md", "line": 10}]
    assert str(d / "ok.md") in targets and str(d / "docs" / "a b.md") in targets


def test_links_tilde_uses_given_home(tmp_path):
    """`~` 는 넘긴 홈으로 편다 — 프로세스 홈(`expanduser`)이 아니다."""
    home = tmp_path / "h"
    (home / "notes").mkdir(parents=True)
    (home / "notes" / "a.md").write_text("x", encoding="utf-8")
    targets, broken = rules.links(str(tmp_path / "CLAUDE.md"), "[a](~/notes/a.md)\n@~/notes/a.md\n", str(home))
    assert broken == [] and targets == [str(home / "notes" / "a.md")] * 2


def test_links_tilde_unquotes_and_scheme_ignores_case(tmp_path):
    """`~` 대상도 `%20` 을 풀고 `..` 를 접는다, 대문자 스킴(`HTTPS:`)은 링크 파일이 아니다(결정 R13)."""
    home = tmp_path / "h"
    (home / "a b").mkdir(parents=True)
    (home / "a b" / "c.md").write_text("x", encoding="utf-8")
    text = "[a](~/a%20b/c.md)\n[b](~/x/../a%20b/c.md)\n[c](HTTPS://x/y.md)\n"
    targets, broken = rules.links(str(tmp_path / "CLAUDE.md"), text, str(home))
    assert broken == [] and targets == [str(home / "a b" / "c.md")] * 2


def test_links_do_not_resolve_symlinks(tmp_path):
    """링크를 쓴 파일 자리 기준으로 글자 그대로 푼다 — 심링크 너머 자리로 풀면 거짓 경보가 난다(설계 4절)."""
    real = tmp_path / "home-cfg" / "proj"
    real.mkdir(parents=True)
    (real / "CLAUDE.md").write_text("[a](../sib.md)\n", encoding="utf-8")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".claude").symlink_to(real)
    (repo / "sib.md").write_text("x", encoding="utf-8")
    _t, broken = rules.links(str(repo / ".claude" / "CLAUDE.md"), "[a](../sib.md)\n", str(tmp_path))
    assert broken == []


def test_limits_read_the_three_settings():
    conn = tracker.connect()
    try:
        assert rules.limits(conn) == {"limit": 12000, "near": 90, "target": 70}
        tracker.setting_set(conn, "rules.near_ratio", "80")
        assert rules.limits(conn)["near"] == 80
    finally:
        conn.close()


def test_rules_settings_are_registered():
    assert dict(defaults.GROUPS)["rules"] == "규칙 화면"
    assert defaults.choices("rules.claude_md_limit") == (8000, 10000, 12000, 15000)
    assert defaults.factory("rules") == {"rules.claude_md_limit": 12000, "rules.near_ratio": 90,
                                         "rules.memory_index_target": 70, "rules.fix_launch": "launch"}
    assert defaults.choices("rules.fix_launch") == ("launch", "queue")


def test_rules_settings_are_bounded_numbers():
    """수 설정은 폭 있는 숫자 칸이다(결정 R1, 이슈 #20252 꼴) — 보기는 제안이고 폭 안의 다른 수도 받는다."""
    for key in ("rules.claude_md_limit", "rules.near_ratio", "rules.memory_index_target"):
        assert defaults.bounds(key), key
    assert defaults.accepts("rules.claude_md_limit", "11000")
    assert defaults.accepts("rules.near_ratio", "85")
    assert not defaults.accepts("rules.near_ratio", "0")
    assert not defaults.accepts("rules.memory_index_target", "101")


def test_tilde():
    assert rules.tilde("/srv/h/git/x/CLAUDE.md", "/srv/h") == "~/git/x/CLAUDE.md"
    assert rules.tilde("/srv/h", "/srv/h") == "~"
    assert rules.tilde("/srv/hh/x", "/srv/h") == "/srv/hh/x"


def test_registry_keeps_order_and_names(world):
    reg = rules.registry()
    assert list(reg) == ["aa", "bb", "cc"]
    assert reg["aa"] == {"name": "에이", "path": str(world["aa"]), "base": "main"}


def test_owner_follows_realpath_git_top(world):
    c = _ctx(world)
    key, real, rel = c.owner_of(str(world["bb"] / ".claude" / "CLAUDE.md"))
    assert (key, rel) == ("cc", "project-configs/bb/CLAUDE.md")
    assert c.owner_of(str(world["aa"] / "web" / "CLAUDE.md"))[0] == "aa"
    outside = world["home"] / "loose.md"
    outside.write_text("x", encoding="utf-8")
    assert c.owner_of(str(outside))[0] is None


def test_row_carries_owner_code_and_change(world):
    c = _ctx(world)
    r, _t = c.row(str(world["bb"] / ".claude" / "CLAUDE.md"), "repo", "CLAUDE.md", 12000, "cp")
    assert r["owner"] == "cc" and r["code"] == "/code/cc/main/blob/project-configs/bb/CLAUDE.md"
    assert r["path"] == "~/git/bb/.claude/CLAUDE.md" and r["real"] == "~/.claude/project-configs/bb/CLAUDE.md"
    assert r["changed"] == "2026-12-01T10:00" and r["dirty"] is False
    (world["aa"] / "web" / "CLAUDE.md").write_text("바뀜\n", encoding="utf-8")
    r2, _t = c.row(str(world["aa"] / "web" / "CLAUDE.md"), "sub", "web/CLAUDE.md", 12000, "cp")
    assert r2["dirty"] is True and r2["changed"] != "2026-12-01T10:00"


def test_row_shape_and_links(world):
    """줄은 자료 꼴의 칸을 다 든다 — 링크는 실린 자리(심링크 안 풂) 기준이고 대상 목록이 함께 나온다."""
    c = _ctx(world)
    r, targets = c.row(str(world["aa"] / "docs" / "d.md"), "linked", "docs/d.md", None, "cp")
    assert set(r) == {"path", "real", "name", "kind", "chars", "unit", "limit", "pct", "st", "lines", "changed",
                      "dirty", "owner", "owner_name", "code", "tag", "same", "broken", "lost", "error", "rel", "src"}
    assert r["real"] is None and r["owner_name"] == "에이" and r["tag"] is None and r["same"] is False
    assert r["broken"] == [{"target": "../nope/x.md", "line": 1}] and targets == [str(world["aa"] / "nope" / "x.md")]
    assert (r["limit"], r["pct"], r["st"], r["lines"], r["lost"]) == (None, None, "ok", None, [])
    big, _t = c.row(str(world["bb"] / "src" / "CLAUDE.md"), "sub", "src/CLAUDE.md", 12000, "cp")
    assert (big["chars"], big["pct"], big["st"]) == (12001, 100, "fix")
    _r, none = c.row(str(world["aa"] / "docs" / "d.md"), "linked", "docs/d.md", None, "cp", measure_links=False)
    assert none == [] and _r["broken"] == []
    loose = world["home"] / "loose.md"
    loose.write_text("x", encoding="utf-8")
    lr, _t = c.row(str(loose), "linked", "loose.md", None, "cp")
    assert (lr["owner"], lr["owner_name"], lr["code"], lr["dirty"]) == (None, "등록 밖 저장소", None, False)
    assert lr["changed"]


def test_u16_row_fills_lines_and_lost(world):
    """메모리 목차 줄은 늘 줄 수와 안 실리는 줄을 채우고 줄 수로도 판다(결정 R3·R14)."""
    md = world["home"] / "MEMORY.md"
    md.write_text("x\n" * 203, encoding="utf-8")
    c = _ctx(world)
    r, _t = c.row(str(md), "mem", "MEMORY.md", rules.MEMORY_LIMIT, "u16")
    assert (r["chars"], r["lines"], r["st"], len(r["lost"])) == (406, 203, "fix", 3)
    md.write_text("😀\n", encoding="utf-8")
    r, _t = c.row(str(md), "mem", "MEMORY.md", rules.MEMORY_LIMIT, "u16")
    assert (r["chars"], r["lines"], r["st"], r["lost"]) == (3, 1, "ok", [])


def test_unreadable_file_is_a_row_error_not_a_crash(world):
    c = _ctx(world)
    bad = world["aa"] / "bad" / "CLAUDE.md"
    bad.parent.mkdir()
    bad.write_bytes(b"\xff\xfe ok\n")
    r, _t = c.row(str(bad), "sub", "bad/CLAUDE.md", 12000, "cp")
    assert r["error"] is None and r["chars"] > 0                    # 깨진 바이트는 바꿔 읽는다
    gone = world["aa"] / "dangling" / "CLAUDE.md"
    gone.parent.mkdir()
    gone.symlink_to(world["aa"] / "nowhere.md")
    r3, _t = c.row(str(gone), "sub", "dangling/CLAUDE.md", 12000, "cp")
    assert r3["error"].startswith("읽지 못했다") and r3["st"] == "ok"
    assert (r3["changed"], r3["dirty"]) == (None, False)            # 바뀐 때도 모른다 — 「커밋 안 됨」이 아니다


def test_git_facts_fail_softly(world, tmp_path):
    c = rules.Ctx(str(world["home"]), {**rules.registry(), "zz": {"name": "zz", "path": str(tmp_path), "base": "main"}}, LIM)
    f = c.git_facts("zz")
    assert f["ok"] is False and f["err"]
    assert "web/CLAUDE.md" in c.git_facts("aa")["tracked"]


def test_git_status_parses_renames(world):
    (world["aa"] / "web2").mkdir()
    _git(world["aa"], "mv", "web/CLAUDE.md", "web2/CLAUDE.md")
    (world["aa"] / "CLAUDE.md").write_text("바뀜\n", encoding="utf-8")
    assert _ctx(world).git_facts("aa")["dirty"] == {"web2/CLAUDE.md", "CLAUDE.md"}


def test_unchanged_file_is_not_reopened(world, monkeypatch):
    """글에서 나온 값은 (실경로, mtime, 크기)로 기억한다 — 안 바뀐 파일은 다음 재기에서 다시 열지 않는다(결정 R2)."""
    import builtins
    path = str(world["aa"] / "CLAUDE.md")
    _ctx(world).row(path, "repo", "CLAUDE.md", 12000, "cp")
    opened, real_open = [], builtins.open
    monkeypatch.setattr(builtins, "open", lambda f, *a, **k: (opened.append(str(f)), real_open(f, *a, **k))[1])
    r, _t = _ctx(world).row(path, "repo", "CLAUDE.md", 12000, "cp")
    assert opened == [] and r["chars"] == len("aa 규칙\n[d](docs/d.md)\n")
    (world["aa"] / "docs" / "d.md").unlink()       # 대상이 없어지면 글이 그대로여도 끊긴다
    r, _t = _ctx(world).row(path, "repo", "CLAUDE.md", 12000, "cp")
    assert opened == [] and r["broken"] == [{"target": "docs/d.md", "line": 2}]
    rules.forget()
    _ctx(world).row(path, "repo", "CLAUDE.md", 12000, "cp")
    assert opened == [os.path.realpath(path)]


def test_commit_time_follows_new_head(world):
    """커밋 시각은 (저장소, HEAD)로 기억한다 — 새 커밋이 생기면 다시 묻는다."""
    path = str(world["aa"] / "CLAUDE.md")
    assert _ctx(world).row(path, "repo", "CLAUDE.md", 12000, "cp")[0]["changed"] == "2026-12-01T10:00"
    (world["aa"] / "CLAUDE.md").write_text("새 규칙\n", encoding="utf-8")
    _git(world["aa"], "commit", "-q", "-am", "새", env={"GIT_COMMITTER_DATE": "2026-12-05T08:30:00+09:00"})
    r, _t = _ctx(world).row(path, "repo", "CLAUDE.md", 12000, "cp")
    assert (r["changed"], r["dirty"]) == ("2026-12-05T08:30", False)
    web, _t = _ctx(world).row(str(world["aa"] / "web" / "CLAUDE.md"), "sub", "web/CLAUDE.md", 12000, "cp")
    assert web["changed"] == "2026-12-01T10:00"


def _count_logs(monkeypatch, fail=False):
    """`git log` 부름을 센다 — `fail` 이면 log 만 실패로 돌려준다."""
    calls, real_run = [], rules._run_git

    def run(root, *args):
        if "log" in args:
            calls.append(args[-1])
            if fail:
                return False, "", "fatal: 가짜 실패"
        return real_run(root, *args)
    monkeypatch.setattr(rules, "_run_git", run)
    return calls


def test_commit_time_is_one_file_log_remembered_across_measures(world, monkeypatch):
    """커밋 시각은 파일 하나씩 묻고 (뿌리, HEAD, 상대 경로)로 기억한다 — 다음 재기는 다시 묻지 않는다(결정 R15)."""
    calls = _count_logs(monkeypatch)
    path = str(world["aa"] / "CLAUDE.md")
    _ctx(world).row(path, "repo", "CLAUDE.md", 12000, "cp")
    _ctx(world).row(str(world["aa"] / "docs" / "d.md"), "linked", "docs/d.md", None, "cp")
    assert calls == ["CLAUDE.md", "docs/d.md"]
    r, _t = _ctx(world).row(path, "repo", "CLAUDE.md", 12000, "cp")
    assert calls == ["CLAUDE.md", "docs/d.md"] and r["changed"] == "2026-12-01T10:00"


def test_commit_time_failure_is_not_uncommitted_and_asked_once(world, monkeypatch):
    """log 가 실패하면 「커밋 안 됨」이 아니라 mtime 과 거짓이다 — 한 재기 안에서는 한 번만 묻고, 기억하지 않는다."""
    calls = _count_logs(monkeypatch, fail=True)
    path = str(world["aa"] / "CLAUDE.md")
    c = _ctx(world)
    r, _t = c.row(path, "repo", "CLAUDE.md", 12000, "cp")
    c.row(path, "repo", "CLAUDE.md", 12000, "cp")
    assert r["dirty"] is False and r["changed"] and calls == ["CLAUDE.md"]
    _ctx(world).row(path, "repo", "CLAUDE.md", 12000, "cp")
    assert calls == ["CLAUDE.md", "CLAUDE.md"]


def test_untracked_file_is_uncommitted(world):
    """추적 안 되는 파일은 log 가 비어 「커밋 안 됨」이다(status 는 untracked 를 훑지 않는다)."""
    new = world["aa"] / "new" / "CLAUDE.md"
    new.parent.mkdir()
    new.write_text("새\n", encoding="utf-8")
    r, _t = _ctx(world).row(str(new), "sub", "new/CLAUDE.md", 12000, "cp")
    assert r["dirty"] is True and r["changed"]


# ── 겹·문제·measure·캐시(작업 5) ──────────────────────────────────────────


def _probs(part):
    return [(p["kind"], p["st"]) for p in part["problems"]]


def test_common_part(world):
    got = rules.measure("aa", lim=LIM)
    common = got["common"]
    assert [L["id"] for L in common["layers"]] == ["global", "team", "linked"]
    g = common["layers"][0]
    assert [r["name"] for r in g["rows"]] == ["CLAUDE.md", "memory-global/MEMORY.md"]
    assert g["mem"]["orphans"] == ["stray.md"] and g["mem"]["files"] == 2
    team = common["layers"][1]["rows"][0]
    assert team["limit"] == 8000 and team["tag"] == "배포본과 같다" and team["owner"] == "aa"
    assert team["code"] == "/code/aa/main/blob/claude-plugin/rules/team-rules.md"
    assert ("orphan", "look") in _probs(common) and common["fix"] == 0
    # 연결 문서는 한 단 — `@` 로 불러온 전역 메모리 목차는 글로벌 겹에 이미 서서 빠진다
    linked = common["layers"][2]
    assert [r["path"] for r in linked["rows"]] == ["~/.claude/notes/a.md"] and linked["n"] == 1
    assert (common["key"], common["name"], common["error"]) == ("", "공통", None)


def test_repo_part_layers_in_load_order(world):
    part = rules.measure("aa", lim=LIM)["repo"]
    assert [L["id"] for L in part["layers"]] == ["repo", "mem", "sub", "linked", "skills", "gate"]
    assert [r["name"] for r in part["layers"][2]["rows"]] == ["web/CLAUDE.md"]
    linked = part["layers"][3]
    assert linked["n"] == 1
    assert _probs(part) == [("link", "fix")]
    p = part["problems"][0]
    assert (p["line"], p["target"], p["path"]) == (1, "../nope/x.md", "~/git/aa/docs/d.md")
    assert p["sub"] == "1행 · nope/x.md · docs/d.md" and p["id"] == "link:~/git/aa/docs/d.md:1:../nope/x.md"
    assert part["fix"] == 1 and part["look"] == 0
    gate = part["layers"][5]["rows"]
    assert [(r["name"], r["limit"]) for r in gate] == [(".watchdog/repo.toml", None)]


def test_symlinked_repo_rule_and_its_body(world):
    bb = rules.measure("bb", lim=LIM)["repo"]
    top = bb["layers"][0]["rows"]
    assert [r["path"] for r in top] == ["~/git/bb/.claude/CLAUDE.md"] and top[0]["tag"] == "본체는 홈"
    # 실린 자리(~/git/bb/.claude/)에서 ../CLAUDE.md 는 ~/git/bb/CLAUDE.md — 없으므로 진짜 끊긴 링크다
    assert top[0]["broken"] == [{"target": "../CLAUDE.md", "line": 2}]
    assert _probs(bb) == [("over", "fix"), ("link", "fix")]       # src/CLAUDE.md 12,001자 · 위 링크. 저장소 규칙이 있어 missing 없음
    assert bb["problems"][0]["sub"] == "12,001 / 12,000자 · src/CLAUDE.md"
    cc = rules.measure("cc", lim=LIM)["repo"]
    body = [r for r in cc["layers"][2]["rows"] if r["name"] == "bb/CLAUDE.md"]
    # 같은 파일을 claude-home 하위 규칙으로 잴 때는 「다른 등록 저장소의 저장소 규칙 본체」라 링크를 재지 않는다 —
    # project-configs/ 자리에서 풀면 거짓 경보다(설계 4절 「실경로 기준이면 거짓 경보 7건」)
    assert body and body[0]["tag"] == "비비 저장소 규칙 본체" and body[0]["broken"] == []
    assert cc["layers"][0]["rows"][0]["same"] is True and cc["layers"][0]["rows"][0]["tag"] == "글로벌과 같은 파일"
    assert cc["fix"] == 0                                          # 글로벌과 같은 파일은 공통 몫에서만 센다


def test_missing_repo_rule_and_empty_memory(world, monkeypatch, tmp_path):
    dd = _repo(world["home"] / "git" / "dd", {"x/CLAUDE.md": "하위만\n"})
    monkeypatch.setitem(config.MERGE_REPOS, "dd", {"label": "디디", "path": str(dd), "base": "main", "github": ""})
    part = rules.measure("dd", lim=LIM)["repo"]
    miss = [p for p in part["problems"] if p["kind"] == "missing"]
    assert miss and miss[0]["title"] == "저장소 규칙 파일이 없다" and miss[0]["sub"] == "하위 폴더 규칙 1개만 있다"
    mem = [L for L in part["layers"] if L["id"] == "mem"][0]
    assert mem["rows"] == [] and mem["note"] == "이 저장소에서 뜬 세션이 교훈을 적으면 생긴다"


def test_missing_repo_rule_with_no_rule_at_all(world, monkeypatch):
    ee = _repo(world["home"] / "git" / "ee", {"README.md": "x\n"})
    monkeypatch.setitem(config.MERGE_REPOS, "ee", {"label": "이이", "path": str(ee), "base": "main", "github": ""})
    part = rules.measure("ee", lim=LIM)["repo"]
    assert [(p["kind"], p["sub"], p["id"]) for p in part["problems"]] == [("missing", "규칙 파일이 하나도 없다", "missing")]
    assert part["look"] == 1 and part["fix"] == 0


def test_memory_index_over_and_near(world):
    slug = claudedirs.project_slug(str(world["aa"]))
    md = world["cfg"] / "projects" / slug / "memory"
    md.mkdir(parents=True)
    (md / "MEMORY.md").write_text("가" * 18000 + "\n", encoding="utf-8")
    part = rules.measure("aa", lim=LIM)["repo"]
    assert ("memnear", "look") in _probs(part)
    near = [p for p in part["problems"] if p["kind"] == "memnear"][0]
    assert near["title"] == "메모리 목차가 목표 70%를 넘었다" and near["sub"] == "18,001 / 25,000자 · 72%"
    (md / "MEMORY.md").write_text("x\n" * 203, encoding="utf-8")
    rules.forget()
    p = [p for p in rules.measure("aa", lim=LIM)["repo"]["problems"] if p["kind"] == "memidx"][0]
    assert p["st"] == "fix" and p["title"] == "메모리 목차가 읽기 한도를 넘었다" and len(p["lost"]) == 3
    assert p["sub"] == "203줄 · 406 / 25,000자 · 끝 3줄이 안 실린다"     # "x\n" 한 줄이 UTF-16 2


def test_memory_index_over_by_length_has_no_line_count(world):
    slug = claudedirs.project_slug(str(world["aa"]))
    md = world["cfg"] / "projects" / slug / "memory"
    md.mkdir(parents=True)
    (md / "MEMORY.md").write_text("가" * 24999 + "\n" + "나나\n", encoding="utf-8")
    p = [p for p in rules.measure("aa", lim=LIM)["repo"]["problems"] if p["kind"] == "memidx"][0]
    assert p["sub"] == "25,003 / 25,000자 · 끝 1줄이 안 실린다"


def test_project_memory_orphans(world):
    slug = claudedirs.project_slug(str(world["aa"]))
    md = world["cfg"] / "projects" / slug / "memory"
    md.mkdir(parents=True)
    (md / "MEMORY.md").write_text("- [a](a.md)\n", encoding="utf-8")
    (md / "MEMORY-archive.md").write_text("- [b](b.md)\n", encoding="utf-8")
    for n in ("a.md", "b.md", "c.md", "d.md"):
        (md / n).write_text("본문\n", encoding="utf-8")
    part = rules.measure("aa", lim=LIM)["repo"]
    mem = [L for L in part["layers"] if L["id"] == "mem"][0]
    assert mem["mem"] == {"dir": f"~/.claude/projects/{slug}/memory", "files": 4, "orphans": ["c.md", "d.md"]}
    o = [p for p in part["problems"] if p["kind"] == "orphan"][0]
    assert (o["title"], o["sub"], o["where"], o["orphans"]) == ("목차에 없는 메모리 2개", "프로젝트 메모리 2 / 4개", "프로젝트 메모리",
                                                               ["c.md", "d.md"])
    assert o["id"] == f"orphan:~/.claude/projects/{slug}/memory"


def test_near_group_is_one_line(world):
    for i in range(3):
        (world["aa"] / f"n{i}" / "CLAUDE.md").parent.mkdir()
        (world["aa"] / f"n{i}" / "CLAUDE.md").write_text("가" * (10800 + i), encoding="utf-8")
    _git(world["aa"], "add", "-A")
    _git(world["aa"], "commit", "-q", "-m", "near")
    part = rules.measure("aa", lim=LIM)["repo"]
    near = [p for p in part["problems"] if p["kind"] == "near"]
    assert len(near) == 1 and near[0]["title"] == "상한 90% 이상 3개 파일" and len(near[0]["paths"]) == 3
    assert near[0]["paths"][0].endswith("n2/CLAUDE.md")          # (−pct, −chars) 차례 — 셋 다 90% 라 글자 수로 갈린다
    assert near[0]["sub"] == "n2/CLAUDE.md 90% · n1/CLAUDE.md 90% · n0/CLAUDE.md 90%" and near[0]["id"] == "near:aa"
    sub = [r["name"] for r in part["layers"][2]["rows"]]
    assert sub == ["n2/CLAUDE.md", "n1/CLAUDE.md", "n0/CLAUDE.md", "web/CLAUDE.md"]    # (st 차례, −chars)


def test_near_group_names_more_than_three(world):
    for i in range(5):
        (world["aa"] / f"n{i}" / "CLAUDE.md").parent.mkdir()
        (world["aa"] / f"n{i}" / "CLAUDE.md").write_text("가" * (11000 + i), encoding="utf-8")
    _git(world["aa"], "add", "-A")            # 하위 폴더 규칙은 추적 파일에서 찾는다
    _git(world["aa"], "commit", "-q", "-m", "near")
    near = [p for p in rules.measure("aa", lim=LIM)["repo"]["problems"] if p["kind"] == "near"][0]
    assert near["sub"].endswith(" 외 2개") and near["sub"].count(" · ") == 2


def test_team_drift(world):
    (world["deploy"] / "claude-plugin" / "rules" / "team-rules.md").write_text("옛 팀 규칙\n", encoding="utf-8")
    common = rules.measure("aa", lim=LIM)["common"]
    assert ("drift", "look") in _probs(common)
    d = [p for p in common["problems"] if p["kind"] == "drift"][0]
    assert (d["id"], d["title"], d["sub"]) == ("drift", "팀 규칙 배포본이 저장소 원문과 다르다", "team-rules.md")
    assert common["layers"][1]["rows"][0]["tag"] == "배포본과 다르다"


def test_team_rules_without_deploy_reads_the_source(world, monkeypatch):
    monkeypatch.setenv("WATCHDOG_RULES_DEPLOY", "")
    monkeypatch.setattr(config, "DEPLOY_DIR", "")
    team = rules.measure("aa", lim=LIM)["common"]["layers"][1]["rows"]
    assert [(r["path"], r["tag"]) for r in team] == [("~/git/aa/claude-plugin/rules/team-rules.md", "배포 자리를 모른다")]


def test_team_rules_with_unknown_self_repo(world, monkeypatch):
    """관제소 저장소를 못 찾으면(R11) 원문을 못 읽은 것이다 — 주인·링크가 없고 어긋남으로 세지 않는다."""
    monkeypatch.setattr(config, "SELF_REPO", ("", ""))
    (world["deploy"] / "claude-plugin" / "rules" / "team-rules.md").write_text("옛 팀 규칙\n", encoding="utf-8")
    common = rules.measure("aa", lim=LIM)["common"]
    team = common["layers"][1]["rows"][0]
    assert (team["owner"], team["code"], team["tag"]) == (None, None, "원문을 못 읽었다")
    assert "drift" not in [p["kind"] for p in common["problems"]]


def test_repo_errors_three_kinds_keep_common(world, monkeypatch, tmp_path):
    monkeypatch.setitem(config.MERGE_REPOS, "nn", {"label": "엔", "path": str(tmp_path / "gone"), "base": "main"})
    notgit = tmp_path / "plain"
    notgit.mkdir()
    monkeypatch.setitem(config.MERGE_REPOS, "pp", {"label": "피", "path": str(notgit), "base": "main"})
    got = rules.measure("nn", lim=LIM)
    assert got["repo"]["error"]["kind"] == "nopath" and got["common"]["layers"]
    assert got["repo"]["error"]["text"] == f"등록 경로가 없다 — {tmp_path / 'gone'}"
    assert (got["repo"]["layers"], got["repo"]["problems"], got["repo"]["fix"], got["repo"]["look"]) == ([], [], 0, 0)
    pp = rules.measure("pp", lim=LIM)["repo"]["error"]
    assert pp["kind"] == "git" and pp["text"].startswith("git 이 실패했다 — ")
    allv = rules.measure(None, lim=LIM)
    by = {s["key"]: s for s in allv["repos"]}
    assert by["nn"]["error"]["kind"] == "nopath" and by["aa"]["error"] is None and by["aa"]["fix"] == 1
    assert list(by) == ["aa", "bb", "cc", "nn", "pp"] and by["aa"]["name"] == "에이"
    assert by["aa"]["changed"] == "2026-12-01T10:00"
    assert (allv["repo"], allv["skills"]) == (None, None)
    unk = rules.measure("unknown-key", lim=LIM)["repo"]["error"]
    assert unk == {"kind": "nopath", "text": "등록된 폴더 없음"}


def test_perm_error(world, monkeypatch, tmp_path):
    locked = tmp_path / "locked"
    _repo(locked, {"CLAUDE.md": "x\n"})
    os.chmod(locked, 0)
    try:
        monkeypatch.setitem(config.MERGE_REPOS, "ll", {"label": "엘", "path": str(locked), "base": "main"})
        if os.access(locked, os.R_OK):
            pytest.skip("root 로 돌아 권한 시험이 안 된다")
        assert rules.measure("ll", lim=LIM)["repo"]["error"]["kind"] == "perm"
    finally:
        os.chmod(locked, 0o755)


def test_no_repo_scope_is_common_and_skills(world):
    import repos
    got = rules.measure(repos.NO_REPO, lim=LIM)
    assert got["repo"] is None and got["repos"] is None and got["skills"]["id"] == "skills"
    assert rules.measure("", lim=LIM)["skills"]["id"] == "skills"


def _w(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_skills_and_agents_counts(world, tmp_path):
    """스킬은 출처별(플러그인은 이름별), 에이전트는 사용자·저장소·켠 플러그인의 `agents/*.md` 수(결정 R5)."""
    cfg, aa = world["cfg"], world["aa"]
    skill = "---\nname: {0}\ndescription: 설명\n---\n본문\n"
    _w(cfg / "skills" / "s1" / "SKILL.md", skill.format("s1"))
    _w(cfg / "skills" / "s2" / "SKILL.md", skill.format("s2"))
    _w(cfg / "agents" / "a1.md", "에이전트\n")
    _w(cfg / "agents" / "notes.txt", "md 아님\n")
    _w(aa / ".claude" / "skills" / "p1" / "SKILL.md", skill.format("p1"))
    _w(aa / ".claude" / "agents" / "b1.md", "에이전트\n")
    plug = tmp_path / "plugins" / "hk"
    _w(plug / "skills" / "w1" / "SKILL.md", skill.format("w1"))
    _w(plug / "agents" / "c1.md", "에이전트\n")
    _w(plug / "agents" / "c2.md", "에이전트\n")
    _w(cfg / "settings.json", json.dumps({"enabledPlugins": {"hk@mk": True}}))
    _w(cfg / "plugins" / "installed_plugins.json", json.dumps({"version": 2, "plugins": {"hk@mk": [{"installPath": str(plug)}]}}))
    slashcmds.invalidate()
    sk = [L for L in rules.measure("aa", lim=LIM)["repo"]["layers"] if L["id"] == "skills"][0]
    assert sk["skills"] == {"user": 2, "project": 1, "plugin": {"hk": 1}}
    assert sk["agents"] == {"user": 1, "project": 1, "plugin": {"hk": 2}} and sk["rows"] == []
    none = rules.measure("none", lim=LIM)["skills"]
    assert none["skills"] == {"user": 2, "project": 0, "plugin": {"hk": 1}}
    assert none["agents"] == {"user": 1, "project": 0, "plugin": {"hk": 2}}
    slashcmds.invalidate()


def test_all_scope_counts_equal_repo_view(world):
    """「전체」 줄의 수와 저장소 보기 머리 수는 같은 함수다(판단 9·42)."""
    allv = {s["key"]: s for s in rules.measure(None, lim=LIM)["repos"]}
    for key in ("aa", "bb", "cc"):
        part = rules.measure(key, lim=LIM)["repo"]
        assert (allv[key]["fix"], allv[key]["look"]) == (part["fix"], part["look"])


def test_memory_files_are_not_opened(world, monkeypatch):
    """메모리 파일은 이름만 본다 — 본문을 여는 것은 규칙 파일과 목차 두 파일뿐이다(설계 4.1)."""
    import builtins
    opened, real_open = [], builtins.open
    monkeypatch.setattr(builtins, "open", lambda f, *a, **k: (opened.append(str(f)), real_open(f, *a, **k))[1])
    rules.forget()
    rules.measure("aa", lim=LIM)
    assert not [p for p in opened if p.endswith(("x.md", "stray.md"))]
    assert [p for p in opened if p.endswith("memory-global/MEMORY.md")]       # 양성 대조 — 목차는 열었다(결정 R4)


def test_cached_uses_scope_and_limits_in_name(world):
    assert rules.cache_name("aa", LIM) == "rules-v2-aa-12000-90-70"
    assert rules.cache_name(None, LIM) == "rules-v2-all-12000-90-70"
    assert rules.cache_name("", LIM) == "rules-v2-undecided-12000-90-70"
    got, age, err, refreshing = rules.cached("aa")
    assert got["repo"]["key"] == "aa" and err is None and refreshing is False


def test_cache_name_refuses_a_key_without_a_word():
    """낱말이 없는 범위 키는 캐시 이름이 못 된다 — 「전체」(`all`)로 흘리지 않는다(결정 R9)."""
    for bad in ("-", "all", "x"):
        with pytest.raises(ValueError):
            rules.cache_name(bad, LIM)


def test_paths_read_env_each_call(monkeypatch, tmp_path):
    monkeypatch.setenv("WATCHDOG_RULES_HOME", str(tmp_path / "h1"))
    monkeypatch.setenv("WATCHDOG_RULES_DEPLOY", str(tmp_path / "d1"))
    assert rules.paths() == {"home": str(tmp_path / "h1"), "deploy": str(tmp_path / "d1")}
    monkeypatch.delenv("WATCHDOG_RULES_DEPLOY")
    monkeypatch.setattr(config, "DEPLOY_DIR", "")
    assert rules.paths()["deploy"] == ""


def test_root_conftest_isolates_rules_paths():
    """루트 conftest 가 홈·배포 자리를 없는 임시 경로로 돌린다 — 라이브 `~/.claude` 를 읽지 않는다."""
    p = rules.paths()
    assert p["home"] != os.path.expanduser("~") and not os.path.exists(p["home"])
    assert p["deploy"] and not os.path.exists(p["deploy"])


def test_team_rules_links_are_measured_from_the_deploy_copy(world):
    """팀 규칙도 매 세션 파일이라 링크를 잰다(설계 4.1) — 상대 링크는 읽은 자리(배포본) 기준이다."""
    dep = world["deploy"] / "claude-plugin" / "rules"
    (dep / "here.md").write_text("있다\n", encoding="utf-8")
    (dep / "team-rules.md").write_text("팀 규칙\n[h](here.md)\n[g](gone/x.md)\n", encoding="utf-8")
    common = rules.measure("aa", lim=LIM)["common"]
    assert ("link", "fix") in _probs(common)
    links = [p for p in common["problems"] if p["kind"] == "link"]
    assert [(p["line"], p["target"]) for p in links] == [(3, "gone/x.md")]


def test_two_top_rules_have_distinct_names(world):
    """최상위 규칙 자리 둘이 다 있으면 이름이 갈린다 — 상한 넘음 줄도 어느 파일인지 보인다."""
    (world["aa"] / ".claude").mkdir()
    (world["aa"] / ".claude" / "CLAUDE.md").write_text("가" * 12001, encoding="utf-8")
    part = rules.measure("aa", lim=LIM)["repo"]
    assert [r["name"] for r in part["layers"][0]["rows"]] == ["CLAUDE.md", ".claude/CLAUDE.md"]
    over = [p for p in part["problems"] if p["kind"] == "over"][0]
    assert over["sub"] == "12,001 / 12,000자 · .claude/CLAUDE.md"


def test_two_broken_links_on_one_line_have_distinct_ids(world):
    (world["aa"] / "docs" / "d.md").write_text("[a](../nope/x.md) [b](../nope/y.md)\n", encoding="utf-8")
    links = [p for p in rules.measure("aa", lim=LIM)["repo"]["problems"] if p["kind"] == "link"]
    assert len(links) == 2 and len({p["id"] for p in links}) == 2


def test_git_runs_without_optional_locks(world, monkeypatch):
    """배경에서 도는 status 가 산 세션의 커밋과 index.lock 을 다투지 않게(links.py·changesrc.py 와 같은 규칙)."""
    seen = []
    real = subprocess.run

    def run(argv, *a, **kw):
        seen.append(argv)
        return real(argv, *a, **kw)
    monkeypatch.setattr(rules.subprocess, "run", run)
    rules._run_git(str(world["aa"]), "status", "--porcelain")
    assert seen and seen[0][:2] == ["git", "--no-optional-locks"]


def test_unreadable_repo_rule_is_a_fix_problem(world, monkeypatch):
    """끊긴 심링크인 저장소 규칙 — 자리는 있어 「없다」가 안 뜨지만 세션에 안 실리니 고칠 것이다."""
    ff = _repo(world["home"] / "git" / "ff", {"x/CLAUDE.md": "하위\n"})
    (ff / "CLAUDE.md").symlink_to(ff / "gone.md")
    monkeypatch.setitem(config.MERGE_REPOS, "ff", {"label": "에프", "path": str(ff), "base": "main", "github": ""})
    part = rules.measure("ff", lim=LIM)["repo"]
    un = [p for p in part["problems"] if p["id"].startswith("unread:")]
    assert len(un) == 1 and (un[0]["kind"], un[0]["st"], un[0]["title"]) == ("missing", "fix", "규칙 파일을 읽지 못한다")
    assert part["fix"] >= 1


def test_orphan_match_is_by_whole_name(world):
    """목차가 `data.md` 를 가리켜도 `a.md` 는 목차에 없는 메모리다(글자 일부 맞음으로 빠지지 않게)."""
    slug = claudedirs.project_slug(str(world["aa"]))
    md = world["cfg"] / "projects" / slug / "memory"
    md.mkdir(parents=True)
    (md / "MEMORY.md").write_text("- [d](data.md)\n", encoding="utf-8")
    for n in ("a.md", "data.md"):
        (md / n).write_text("본문\n", encoding="utf-8")
    mem = [L for L in rules.measure("aa", lim=LIM)["repo"]["layers"] if L["id"] == "mem"][0]
    assert mem["mem"]["orphans"] == ["a.md"]


def test_links_skip_tilde_and_long_fences_and_keep_paren_targets(tmp_path):
    (tmp_path / "a_(b).md").write_text("x\n", encoding="utf-8")
    text = ("~~~\n[x](gone1.md)\n~~~\n"
            "````md\n```\n[y](gone2.md)\n```\n````\n"
            "  ```\n[z](gone3.md)\n  ```\n"
            "[ok](a_(b).md) [bad](no_(c).md)\n")
    _t, broken = rules.links(str(tmp_path / "CLAUDE.md"), text, str(tmp_path))
    assert broken == [{"target": "no_(c).md", "line": 12}]       # 울타리 안 셋은 안 잡고, 괄호 든 대상은 통째로


def test_same_link_twice_on_a_line_is_one_problem(world):
    (world["aa"] / "web" / "CLAUDE.md").write_text("[a](x.md) 또 [a](x.md)\n", encoding="utf-8")
    got = rules.measure("aa", lim=LIM)
    links = [p for p in got["repo"]["problems"] if p["kind"] == "link" and p["path"].endswith("web/CLAUDE.md")]
    assert len(links) == 1


def test_problem_ids_are_unique(world):
    got = rules.measure("aa", lim=LIM)
    for part in (got["common"], got["repo"]):
        ids = [p["id"] for p in part["problems"]]
        assert len(ids) == len(set(ids))


def test_commit_time_is_local(world, monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Seoul")
    time.tzset()
    try:
        monkeypatch.setattr(rules, "_run_git", lambda root, *a: (True, "2026-12-11T01:30:00+00:00\n", "")
                            if "log" in a else _REAL_RUN_GIT(root, *a))
        rules.forget()
        ctx = _ctx(world)
        assert ctx._commit_time("aa", "CLAUDE.md") == "2026-12-11T10:30"
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()


def test_problem_fields_for_fixpaths(world):
    """맡기기 표지 경로(`fixpath`)와 판이 읽던 값의 칸(`ratio`·`dir`) — 자료 꼴 바뀜(판 2)."""
    (world["aa"] / "CLAUDE.md").unlink()                                # aa 에 저장소 규칙이 없다 → missing
    (world["deploy"] / "claude-plugin" / "rules" / "team-rules.md").write_text("다른 팀 규칙\n", encoding="utf-8")
    got = rules.measure("aa", lim=LIM)
    by = {p["kind"]: p for p in got["repo"]["problems"] + got["common"]["problems"]}
    assert by["missing"]["fixpath"] == "~/git/aa/CLAUDE.md"
    assert by["drift"]["fixpath"] == "~/git/aa/claude-plugin/rules/team-rules.md"      # 배포본이 아니라 원문
    assert by["orphan"]["dir"] == by["orphan"]["fixpath"] and by["orphan"]["fixpath"].startswith("~/")
    team = next(r for L in got["common"]["layers"] for r in L["rows"] if r["kind"] == "team")
    assert team["src"] == "~/git/aa/claude-plugin/rules/team-rules.md"


def test_near_problem_carries_ratio(world):
    (world["aa"] / "web" / "CLAUDE.md").write_text("가" * 11000, encoding="utf-8")
    p = next(p for p in rules.measure("aa", lim=LIM)["repo"]["problems"] if p["kind"] == "near")
    assert p["ratio"] == LIM["near"] and p["fixpath"] is None


def test_summary_first_is_first_fix(world):
    got = rules.measure(None, lim=LIM)
    bb = next(s for s in got["repos"] if s["key"] == "bb")
    assert bb["fix"] >= 1 and bb["first"] == {"title": "규칙 파일이 글자 상한을 넘었다", "kind": "over"}
    assert rules.VERSION == 2
