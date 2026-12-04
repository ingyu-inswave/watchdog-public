"""codecache.grep_ranked 여러 뿌리(이슈 #1722 D7 찾기 쪽).

브랜치 변경분 슬롯은 `<슬롯>/<저장소 경로>` 꼴이라 한 번의 rg 에 슬롯 디렉터리들을 대상으로 준다. 등급·경로 칸·상한은
슬롯 접두를 뗀 저장소 경로로 판정하고, 파일당 1줄은 슬롯 파일마다다. 인자를 안 주면 지금과 글자 하나까지 같은 argv 다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import codecache  # noqa: E402


def _tree(root, files):
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return str(root)


def _spy(monkeypatch):
    calls = []
    real = codecache.subprocess.Popen

    def spy(args, *a, **k):
        calls.append(list(args))
        return real(args, *a, **k)
    monkeypatch.setattr(codecache.subprocess, "Popen", spy)
    return calls


def test_targets_rank_and_limit_by_repo_path(tmp_path):
    _tree(tmp_path, {"s1/docs/a.md": "FindMe\n", "s1/web/src/main/A.java": "FindMe one\n",
                     "s2/web/src/main/A.java": "\nFindMe two\n"})
    r = codecache.grep_ranked(str(tmp_path), "FindMe", limit=1, targets=["s1", "s2"])
    assert r.error is None and r.cancelled is False
    # 저장소 경로 1개(본 소스가 문서보다 앞) = 슬롯 사본 둘
    assert [(h[0], h[1], h[2]) for h in r.hits] == [("s1/web/src/main/A.java", 1, "FindMe one"),
                                                   ("s2/web/src/main/A.java", 2, "FindMe two")]
    assert r.truncated is True                                       # docs/a.md 가 상한 밖


def test_targets_per_file_is_per_slot(tmp_path):
    """같은 저장소 경로에 슬롯마다 다른 줄 — 둘 다 나온다(파일당 1줄은 슬롯 파일마다, 시안 15절 1)."""
    _tree(tmp_path, {"s1/m/A.java": "FindMe alpha\nFindMe alpha2\n", "s2/m/A.java": "x\nFindMe beta\n"})
    r = codecache.grep_ranked(str(tmp_path), "FindMe", limit=1, targets=["s1", "s2"])
    assert [(h[0], h[1], h[2]) for h in r.hits] == [("s1/m/A.java", 1, "FindMe alpha"),
                                                   ("s2/m/A.java", 2, "FindMe beta")]
    assert r.truncated is False


def test_targets_only_search_the_given_slots(tmp_path):
    _tree(tmp_path, {"s1/a.txt": "FindMe\n", "gone/a.txt": "FindMe\n", "manifest.json": "FindMe\n"})
    r = codecache.grep_ranked(str(tmp_path), "FindMe", limit=50, targets=["s1"])
    assert [h[0] for h in r.hits] == ["s1/a.txt"]


def test_empty_targets_do_not_run_rg(tmp_path, monkeypatch):
    _tree(tmp_path, {"s1/a.txt": "FindMe\n"})
    calls = _spy(monkeypatch)
    r = codecache.grep_ranked(str(tmp_path), "FindMe", limit=50, targets=[])
    assert r.hits == [] and r.truncated is False and r.error is None
    assert calls == []


def test_scope_matches_repo_path_not_slot_prefix(tmp_path):
    _tree(tmp_path, {"s1/web/src/main/A.java": "FindMe\n", "s1/docs/a.md": "FindMe\n",
                     "s2/web/src/main/A.java": "FindMe\n", "s2/tools/web/x.py": "FindMe\n"})
    sc = codecache.path_scope(["/web"])            # 뿌리에 매인 glob — 접두 붙은 경로에 걸면 0행이 된다
    assert not sc.match("s1/web/src/main/A.java")
    r = codecache.grep_ranked(str(tmp_path), "FindMe", limit=50, targets=["s1", "s2"], scope=sc)
    assert {h[0].split("/", 1)[1] for h in r.hits} == {"web/src/main/A.java"}
    assert len(r.hits) == 2


def test_scope_counts_toward_limit_after_filtering(tmp_path):
    """경로 칸에서 빠진 경로는 상한을 먹지 않는다 — 걸러 낸 뒤에 앞 limit 개를 고른다."""
    _tree(tmp_path, {"s1/a/src/main/A.java": "FindMe\n", "s1/docs/x.md": "FindMe\n", "s1/docs/y.md": "FindMe\n"})
    sc = codecache.path_scope(["docs"])
    r = codecache.grep_ranked(str(tmp_path), "FindMe", limit=1, targets=["s1"], scope=sc)
    assert [h[0] for h in r.hits] == ["s1/docs/x.md"] and r.truncated is True


def test_no_ignore_finds_lines_hidden_by_ignore_files(tmp_path):     # Review Focus 2
    _tree(tmp_path, {"s1/.ignore": "*.java\n", "s1/.github/w.yml": "FindMe yml\n", "s1/a/B.java": "FindMe java\n"})
    plain = codecache.grep_ranked(str(tmp_path), "FindMe", limit=50, targets=["s1"])
    assert {h[0] for h in plain.hits} == {"s1/.github/w.yml"}      # 무시 규칙이 B.java 를 가린다 — 시험이 무는지
    got = codecache.grep_ranked(str(tmp_path), "FindMe", limit=50, targets=["s1"], no_ignore=True)
    assert {h[0] for h in got.hits} == {"s1/.github/w.yml", "s1/a/B.java"}


def test_default_call_builds_the_same_argv(monkeypatch, tmp_path):
    """targets·scope·no_ignore 없이 부르면 이 판 전 꼴 그대로(대상 `.`, `--no-ignore` 없음)."""
    _tree(tmp_path, {"a.txt": "FindMe\n"})
    calls = _spy(monkeypatch)
    codecache.grep_ranked(str(tmp_path), "FindMe", limit=5)
    rg = codecache.RG
    assert calls == [[rg, "-l", "--null", "-S", "--hidden", "-F", "-e", "FindMe", "--", "."],
                     [rg, "--json", "-n", "-S", "--no-heading", "--hidden", "--sort", "path", "-m", "1",
                      "-F", "-e", "FindMe", "--", "a.txt"]]


def test_targets_argv_replace_the_dot_and_carry_no_ignore(monkeypatch, tmp_path):
    _tree(tmp_path, {"s1/a.txt": "FindMe\n", "s2/b.txt": "x\n"})
    calls = _spy(monkeypatch)
    codecache.grep_ranked(str(tmp_path), "FindMe", limit=5, targets=["s1", "s2"], no_ignore=True)
    first, second = calls
    assert first[-3:] == ["--", "s1", "s2"] and "." not in first and "--no-ignore" in first
    assert second[-2:] == ["--", "s1/a.txt"] and "--no-ignore" in second
