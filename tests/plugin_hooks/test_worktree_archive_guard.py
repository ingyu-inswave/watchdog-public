#!/usr/bin/env python3
"""worktree-archive-guard 검증 — PreToolUse(Bash).

플러그인 원본(`claude-plugin/hooks/`)을 직접 싣는다 — `bin/claude-test` 의 `plugin-hooks` 레인이 종료코드로 센다(이슈
#2294 판 A 작업 4 — claude-home `hooks/` 의 호환 심링크를 거치던 것을 옮겼다).

발화 조건: 명령이 실제로 `git worktree remove` 를 실행하고, 대상이 지킬 저장소 목록
(`guarded_repos` — env `CLAUDE_WT_REPOS`, 없으면 관제소 `config.MERGE_REPOS`) 중 한 저장소의 **연결된** 워크트리이며, 지금 시점의 백업이 없을 때. 대상을 해석하지
못하면 통과가 아니라 되묻는다(fail-closed) — 파괴 지점에서 침묵은 되돌릴 수 없다.

실제 git repo 를 임시로 만들고 아카이브 디렉토리도 임시로 주입하므로, 머신의
실제 워크트리·백업 상태에 기대지 않는다 — SKIP 으로 조용히 통과하지 않는다.

## 이 파일이 고정하는 축

초판은 절대경로 한 갈래만 만져서, 변이 7건이 살아 돌아왔다(독립 리뷰 I4). 아래는
그때 뚫린 축들이고, 각각 최소 한 케이스가 지킨다:

  · 상대경로 + `cd` 추적 · `~` 확장 · 개행으로 나뉜 세그먼트 · 한 명령의 다중 대상
  · 소유 저장소 비교(같은 이름의 다른 체크아웃) · 연결된 워크트리 여부(메인 체크아웃)
  · `remove` 가 아닌 부명령 · 전역 옵션(`-c`/`--no-pager`/`-C` 중복)
  · 해석 불가(명령 치환·변수·`bash -c`)는 fail-closed
  · 백업이 있어도 **시점이 다르면**(stale) 통과시키지 않는다
  · 아무것도 실행하지 않는 텍스트(주석·heredoc 본문)에는 발화하지 않는다
  · 저장소 **목록**의 항목이 전부 걸린다 — 하나만 걸리면 나머지는 백업 대상인데
    삭제만 안 막히는 저장소가 된다(케이스 17)
  · env 를 빈 값·공백으로 줘도 가드가 꺼지지 않는다 — `deny` 가드를 무음으로 끄는
    두 번째 문이 생기면 사고는 신호 없이 난다(케이스 18)
  · 안내하는 백업 명령에 그 저장소의 `--base` 가 박힌다 — 기본값 `develop` 로
    돌면 base 가 `main` 인 저장소에서 `merged_sha` 가 빈 백업이 뜬다(케이스 19)
"""

import json
import os
import subprocess
import sys
import tempfile

WD = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))     # 관제소 디렉터리
HOOK = os.path.join(WD, "claude-plugin", "hooks", "worktree-archive-guard.py")
DEVNULL = subprocess.DEVNULL

_PASS = 0
_FAIL = 0


def ok(msg):
    global _PASS
    print(f"  PASS  {msg}")
    _PASS += 1


def bad(msg, extra=""):
    global _FAIL
    print(f"  FAIL  {msg}")
    if extra:
        print(f"        {extra}")
    _FAIL += 1


def git(*args, cwd=None):
    subprocess.run(["git", *args], cwd=cwd, stdout=DEVNULL, stderr=DEVNULL,
                   check=False)


def git_out(*args, cwd=None):
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    return (p.stdout or "").strip()


def make_repo(path):
    os.makedirs(path, exist_ok=True)
    git("init", "-q", "-b", "develop", cwd=path)
    git("config", "user.email", "t@t.t", cwd=path)
    git("config", "user.name", "t", cwd=path)
    with open(os.path.join(path, "f.txt"), "w") as f:
        f.write("x\n")
    git("add", "f.txt", cwd=path)
    git("commit", "-qm", "init", "--no-verify", cwd=path)


def add_worktree(repo, path, branch):
    git("worktree", "add", "-q", path, "-b", branch, cwd=repo)
    # 워크트리마다 HEAD 를 다르게 만든다. 전부 같은 커밋이면 sha 축이 죽어서, 백업
    # 판정이 sha 부터 보던 초판에서 **남의 백업이 이 워크트리를 exact 로 침묵시켰다**
    # — 발화를 기대한 케이스가 전부 거짓 통과했다(자체 실측). 픽스처가 틀린 가정을
    # 담으면 그물이 거기 동의한다.
    with open(os.path.join(path, "mark.txt"), "w") as f:
        f.write(branch + "\n")
    git("add", "mark.txt", cwd=path)
    git("commit", "-qm", f"mark {branch}", "--no-verify", cwd=path)


def write_archive(archive_dir, dirname, branch, sha):
    d = os.path.join(archive_dir, dirname)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
        json.dump({"branch": branch, "sha": sha,
                   "archived_at": "2026-08-21T00:00:00"}, f)


def run(cmd, repos, archive_dir, cwd=None, home=None):
    """훅을 돌리고 (발화했나, 사유) 를 준다.

    `repos` 는 경로 하나 또는 여러 개 — 훅이 읽는 env 가 콜론 구분 목록이라
    여기서 그 형태로 합친다. 한 개만 주는 기존 케이스는 목록 길이 1 이 된다.
    """
    env = dict(os.environ)
    env["CLAUDE_WT_REPOS"] = repos if isinstance(repos, str) else ":".join(repos)
    env["CLAUDE_WT_ARCHIVE_DIR"] = archive_dir
    if home:
        env["HOME"] = home
    payload = {"tool_name": "Bash", "tool_input": {"command": cmd}}
    if cwd is not None:
        payload["cwd"] = cwd
    # 훅 프로세스의 cwd 는 **저장소 밖**에 둔다. edge_repo 에 두면 base 조인을
    # 지워도 os.path.abspath 가 우연히 같은 경로를 내서 cd/cwd 추적 축이 죽는다.
    p = subprocess.run([sys.executable, HOOK], input=json.dumps(payload),
                       text=True, capture_output=True, env=env,
                       cwd=tempfile.gettempdir())
    out = (p.stdout or "").strip()
    if not out:
        return False, ""
    try:
        data = json.loads(out)
    except ValueError:
        return False, out
    spec = data.get("hookSpecificOutput") or {}
    # `deny` 여야 한다 — bypass permissions 모드에서 `ask` 는 무시되고 그냥 통과한다
    # (2026-08-21 실측). 사고가 난 모드가 그 모드라, ask 로 되돌아가면 이 훅은
    # 정확히 막아야 할 상황에서 무력해진다.
    return spec.get("permissionDecision") == "deny", spec.get(
        "permissionDecisionReason", "")


def hook_default_pairs():
    """훅이 env `CLAUDE_WT_REPOS` 없이 쓰는 목록 {저장소: base}. 훅의 자리는 세션 쪽 플러그인 `watchdog` 이고
    (이슈 #1107) 목록을 박지 않고 관제소 트리의 `config.MERGE_REPOS` 를 읽는다(`guarded_repos`). 트리는 이 관제소로
    고정한다."""
    import importlib.util
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_WT_REPOS"}
    env["WATCHDOG_TREE"] = WD
    spec = importlib.util.spec_from_file_location("wtguard", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return {os.path.realpath(k): v for k, v in (mod.guarded_repos(env) or {}).items()}


def seed_registry_rows(tmp, rows):
    """임시 등록 표를 세우고 이 프로세스가 그것을 읽게 한다 — {실경로: base} 를 돌려준다.

    머지 저장소 행(`config.MERGE_REPOS`)은 등록 표에서만 온다(P2 #1155 — 플러그인 `merge_repos.py` 퇴역).
    아무것도 안 세우면 그 머신의 `~/.watchdog/tracker.db` 를 읽어, 등록 표가 없는 노트북(머지 게이트 위임처)
    에서는 행이 0 이 되고 등록 표가 있는 타워에서만 초록이다. 그래서 `tmp` 안의 DB 에 `rows`
    (`[(키, 경로, base)]`)를 등록·묶고 선언 사본을 세운다. `config` 가 처음 실리기 전에 불러야 한다 —
    `WATCHDOG_TRACKER_DB` 를 그 DB 로 두고, 사이트 덮기도 머신 것을 안 읽게 없는 자리로 둔다."""
    wd = WD
    db = os.path.join(tmp, "registry", "tracker.db")
    os.environ["WATCHDOG_TRACKER_DB"] = db
    os.environ["WATCHDOG_SITE"] = os.path.join(tmp, "registry", "no-site.toml")
    for p in (wd, os.path.join(wd, "tests")):
        if p not in sys.path:
            sys.path.insert(0, p)
    from registry_seed import seed_registry
    seed_registry(db, [{"key": k, "base": base, "path": path} for k, path, base in rows])
    return {os.path.realpath(path): base for _k, path, base in rows}


def config_pairs():
    """정본 {저장소: base} — `config.MERGE_REPOS`. 행은 등록 표에서 온다(`seed_registry_rows` 가 세운
    임시 등록 표)."""
    if WD not in sys.path:
        sys.path.insert(0, WD)
    import config
    return {os.path.realpath(spec["path"]): spec["base"]
            for spec in config.MERGE_REPOS.values()}


def main():
    # 실행마다 git 저장소 넷과 워크트리를 만들어 inode 400 가까이 쓴다. 지우지
    # 않으면 tmpfs /tmp 에 쌓여 inode 를 고갈시킨다(이슈 #796) — 실패·예외에도
    # 지워지게 with 로 감싼다.
    with tempfile.TemporaryDirectory(prefix="test-archive-guard-") as tmp:
        return run_cases(tmp)


def run_cases(tmp):
    edge = os.path.join(tmp, "EdgeSquare")
    other = os.path.join(tmp, "other")
    # 같은 이름의 다른 체크아웃 — 소유 저장소 비교가 basename 수준이면 여기 걸린다
    twin = os.path.join(tmp, "mirror", "EdgeSquare")
    # 목록의 두 번째 저장소 — 큐가 백업하는 claude-home 자리다
    claude = os.path.join(tmp, "claude-home")
    archive = os.path.join(tmp, "archive")
    os.makedirs(archive)
    make_repo(edge)
    make_repo(other)
    make_repo(twin)
    make_repo(claude)

    wt_plain = os.path.join(edge, ".worktrees", "wt-plain")
    add_worktree(edge, wt_plain, "b-plain")
    wt_saved = os.path.join(edge, ".worktrees", "wt-saved")
    add_worktree(edge, wt_saved, "b-saved")
    wt_stale = os.path.join(edge, ".worktrees", "wt-stale")
    add_worktree(edge, wt_stale, "b-stale")
    wt_slash = os.path.join(edge, ".worktrees", "wt-slash")
    add_worktree(edge, wt_slash, "feature/x")
    wt_second = os.path.join(edge, ".worktrees", "wt-second")
    add_worktree(edge, wt_second, "b-second")
    wt_detached = os.path.join(edge, ".worktrees", "wt-detached")
    add_worktree(edge, wt_detached, "b-detached")
    git("checkout", "-q", "--detach", cwd=wt_detached)
    wt_other = os.path.join(other, ".worktrees", "wt-other")
    add_worktree(other, wt_other, "b-other")
    wt_twin = os.path.join(twin, ".worktrees", "wt-twin")
    add_worktree(twin, wt_twin, "b-twin")
    wt_claude = os.path.join(claude, ".worktrees", "wt-claude")
    add_worktree(claude, wt_claude, "b-claude")

    sha_saved = git_out("rev-parse", "HEAD", cwd=wt_saved)
    write_archive(archive, "2026-08-21-b-saved", "b-saved", sha_saved)
    # 이름은 같지만 **다른 시점** — 그 뒤로 커밋이 얹혔다고 가정
    write_archive(archive, "2026-07-20-b-stale", "b-stale", "deadbeefdeadbeef")
    # 이름이 뭉개진 백업 — `feature/x` 를 이걸로 착각하면 안 된다
    write_archive(archive, "2026-08-21-feature_x", "feature_x", "cafebabecafe")

    print("=== 1. 백업 없는 워크트리 삭제 → 묻는다 ===")
    fired, reason = run(f"git worktree remove {wt_plain}", edge, archive)
    if fired and "b-plain" in reason:
        ok("발화하고 브랜치 이름을 담는다")
    else:
        bad("발화하지 않았다", reason[:120])
    if fired and "worktree_archive.py" in reason:
        ok("백업 뜨는 명령을 안내한다")
    else:
        bad("해결 방법이 안내에 없다", reason[:120])

    print("=== 2. 그 시점의 백업이 있으면 침묵 ===")
    fired, _ = run(f"git worktree remove {wt_saved}", edge, archive)
    if not fired:
        ok("sha 까지 맞는 백업이면 통과")
    else:
        bad("백업이 있는데 발화했다")

    print("=== 3. 이름만 같고 시점이 다른 백업은 통과시키지 않는다 ===")
    fired, reason = run(f"git worktree remove {wt_stale}", edge, archive)
    if fired and "아닙니다" in reason:
        ok("stale 백업을 '있음' 으로 세지 않는다")
    else:
        bad("한 달 전 백업으로 침묵했다", reason[:160])

    print("=== 4. 백업 판정은 디렉토리 이름이 아니라 meta.json ===")
    fired, reason = run(f"git worktree remove {wt_slash}", edge, archive)
    # '백업 없음' 이어야 한다 — stale('시점이 다름')로 떨어지면 이름 매칭으로 회귀한
    # 구현도 통과하므로 문구까지 갈라 본다.
    if fired and "feature/x" in reason and "백업이 없습니다" in reason:
        ok("이름이 뭉개진 백업을 자기 것으로 착각하지 않는다")
    else:
        bad("feature/x 를 feature_x 백업으로 오인했다", reason[:160])

    print("=== 5. 다른 저장소 / 같은 이름의 다른 체크아웃은 대상 아님 ===")
    fired, _ = run(f"git worktree remove {wt_other}", edge, archive)
    if not fired:
        ok("다른 저장소는 통과")
    else:
        bad("남의 저장소 워크트리에 발화했다")
    fired, _ = run(f"git worktree remove {wt_twin}", edge, archive)
    if not fired:
        ok("같은 이름의 다른 체크아웃도 통과(경로 비교가 basename 이 아니다)")
    else:
        bad("mirror/EdgeSquare 를 EdgeSquare 로 오인했다")

    print("=== 6. 연결된 워크트리만 대상 — 메인 체크아웃·일반 디렉토리는 아니다 ===")
    fired, _ = run(f"git worktree remove {edge}", edge, archive)
    if not fired:
        ok("메인 체크아웃에는 발화하지 않는다")
    else:
        bad("메인 체크아웃을 워크트리로 오인했다")
    fired, _ = run(f"git worktree remove {os.path.join(edge, '.worktrees')}",
                   edge, archive)
    if not fired:
        ok("저장소 안 일반 디렉토리에도 발화하지 않는다")
    else:
        bad(".worktrees 디렉토리를 워크트리로 오인했다")

    print("=== 7. 문서가 권장하는 형태: `cd <repo> && …` 상대경로 ===")
    # 정리하는 세션은 자기 워크트리 안에서는 self-delete 로 실패하므로 cd 로 빠져나온다.
    # 그때 훅의 cwd 는 **다른 워크트리**다 — 상대경로를 그 기준으로 풀면 못 찾는다.
    fired, reason = run(
        f"cd {edge} && git worktree remove .worktrees/wt-plain --force",
        edge, archive, cwd=wt_second)
    if fired and "b-plain" in reason:
        ok("앞 세그먼트의 cd 를 따라 상대경로를 푼다")
    else:
        bad("cd + 상대경로 형태를 놓쳤다", reason[:160])

    print("=== 7b. 플래그가 경로 앞에 와도 대상을 찾는다 ===")
    fired, reason = run(f"git worktree remove --force {wt_plain}", edge, archive)
    if fired and "b-plain" in reason:
        ok("`--force <path>` 순서에서 플래그를 건너뛴다")
    else:
        bad("--force 를 경로로 집었다", reason[:160])

    print("=== 8. payload 의 cwd 기준으로도 상대경로를 푼다 ===")
    fired, reason = run("git worktree remove .worktrees/wt-plain", edge,
                        archive, cwd=edge)
    if fired and "b-plain" in reason:
        ok("cwd 기준 상대경로 해석")
    else:
        bad("cwd 상대경로를 놓쳤다", reason[:160])

    print("=== 9. `~` 확장 ===")
    rel = os.path.relpath(wt_plain, edge)
    fired, reason = run(f"git worktree remove ~/{rel}", edge, archive, home=edge)
    if fired and "b-plain" in reason:
        ok("~ 를 편다")
    else:
        bad("~ 경로를 놓쳤다", reason[:160])

    print("=== 10. 전역 옵션이 붙어도 잡는다 ===")
    for opt in ("-c core.pager=cat", "--no-pager", f"-C {edge} -C ."):
        fired, reason = run(f"git {opt} worktree remove {wt_plain}", edge, archive)
        if fired and "b-plain" in reason:
            ok(f"`git {opt} worktree remove` 를 잡는다")
        else:
            bad(f"`git {opt}` 형태를 놓쳤다", reason[:120])

    print("=== 11. 해석 불가는 통과가 아니라 되묻는다(fail-closed) ===")
    for cmd in (f'git worktree remove "$(bin/wt wt-plain)"',
                "WT=/tmp/x; git worktree remove $WT",
                f'bash -c "git worktree remove {wt_plain}"',
                f"echo {wt_plain} | xargs git worktree remove"):
        fired, reason = run(cmd, edge, archive)
        if fired and "읽지 못했습니다" in reason:
            ok(f"모르면 묻는다: {cmd[:38]}…")
        else:
            bad(f"해석 불가를 조용히 통과시켰다: {cmd[:38]}…", reason[:100])

    print("=== 12. 한 명령의 대상이 여럿이면 전부 본다 ===")
    fired, reason = run(
        f"git worktree remove {wt_plain} && git worktree remove {wt_second}",
        edge, archive)
    if fired and "b-plain" in reason and "b-second" in reason:
        ok("두 대상 모두 보고한다")
    else:
        bad("첫 대상만 보고 멈췄다", reason[:160])

    print("=== 13. 개행으로 나뉜 세그먼트도 본다 ===")
    fired, reason = run(f"git worktree list\ngit worktree remove {wt_plain}",
                        edge, archive)
    if fired and "b-plain" in reason:
        ok("개행 분리 세그먼트에서 찾는다")
    else:
        bad("개행 세그먼트를 놓쳤다", reason[:160])

    print("=== 14. remove 가 아닌 부명령은 무시 ===")
    for sub in ("list", f"lock {wt_plain}", f"prune"):
        fired, _ = run(f"git worktree {sub}", edge, archive)
        if not fired:
            ok(f"`worktree {sub.split()[0]}` 는 통과")
        else:
            bad(f"`worktree {sub}` 에 발화했다")

    print("=== 15. 아무것도 실행하지 않는 텍스트에는 발화하지 않는다 ===")
    fired, _ = run(f'grep -r "git worktree remove {wt_plain}" .', edge, archive)
    if not fired:
        ok("grep 인자 안의 문자열은 무시")
    else:
        bad("grep 에 발화했다")
    fired, _ = run(f"echo git worktree remove {wt_plain}", edge, archive)
    if not fired:
        ok("읽기 전용 명령의 낱말 나열은 무시")
    else:
        bad("echo 에 발화했다 — READONLY_HEAD 가 죽었다")
    fired, _ = run(f"ls -la\n# 다음 단계: git worktree remove {wt_plain}",
                   edge, archive)
    if not fired:
        ok("주석 줄은 무시")
    else:
        bad("주석에 발화했다")
    fired, _ = run(
        f"cat > note.md <<'EOF'\ngit worktree remove {wt_plain}\nEOF",
        edge, archive)
    if not fired:
        ok("heredoc 본문은 무시")
    else:
        bad("heredoc 본문에 발화했다")

    print("=== 15b. 명시적 탈출구는 통과시킨다 ===")
    # deny 는 사람의 판단을 대신하지 않아야 한다 — 문이 없으면 훅을 통째로 꺼 버린다.
    fired, _ = run(f"ESQ_NO_ARCHIVE_GUARD=1 git worktree remove {wt_plain}",
                   edge, archive)
    if not fired:
        ok("ESQ_NO_ARCHIVE_GUARD=1 이면 통과")
    else:
        bad("탈출구가 막혔다 — 우회할 길이 없으면 훅 자체가 꺼진다")
    # 문구에도 그 길이 적혀 있어야 한다(모르면 없는 것과 같다)
    _f, reason = run(f"git worktree remove {wt_plain}", edge, archive)
    if "ESQ_NO_ARCHIVE_GUARD=1" in reason:
        ok("안내문이 탈출구를 알려준다")
    else:
        bad("탈출구가 안내에 없다", reason[:160])

    print("=== 16. detached HEAD 는 확인 불가로 되묻는다 ===")
    fired, reason = run(f"git worktree remove {wt_detached}", edge, archive)
    if fired and "detached" in reason:
        ok("브랜치를 못 읽으면 침묵하지 않고 묻는다")
    else:
        bad("detached 워크트리를 조용히 통과시켰다", reason[:160])

    print("=== 17. 가드는 저장소 목록 전체에 걸린다 ===")
    # 큐가 claude-home 워크트리도 백업하게 된 판에서, 목록의 두 번째 항목이 안 걸리면
    # '백업은 뜨는데 삭제는 안 막힌다' 는 반쪽 배달이 된다 — 이 훅의 존재 이유 그 자체.
    both = [edge, claude]
    fired, reason = run(f"git worktree remove {wt_claude}", both, archive)
    if fired and "b-claude" in reason:
        ok("목록의 두 번째 저장소(claude-home) 워크트리에도 발화한다")
    else:
        bad("claude-home 워크트리가 안 막혔다", reason[:160])
    # 목록화가 첫 항목을 밀어내지 않았는지 — 같은 목록으로 EdgeSquare 도 본다
    fired, reason = run(f"git worktree remove {wt_plain}", both, archive)
    if fired and "b-plain" in reason:
        ok("목록의 첫 저장소(EdgeSquare)는 그대로 막힌다")
    else:
        bad("목록으로 바뀌며 EdgeSquare 가 풀렸다", reason[:160])
    # 목록 밖은 여전히 남의 일이다 — 백업이 안 뜨는 곳에 안내를 띄우면 잔소리다
    fired, _ = run(f"git worktree remove {wt_other}", both, archive)
    if not fired:
        ok("목록 밖 저장소는 통과(가드가 전면 발화로 번지지 않는다)")
    else:
        bad("목록 밖 저장소에 발화했다")

    print("=== 18. 빈/공백 env 는 가드를 끄지 못한다(fail-closed) ===")
    # `os.environ.get(키, 기본값)` 은 **빈 값을 기본값으로 눕히지 않는다** — 목록이
    # 비면 소유 저장소 비교가 늘 실패해서, env 한 줄로 deny 가드가 무음으로 꺼진다.
    # 이 훅에서 무음 스위치는 `ESQ_NO_ARCHIVE_GUARD=1` 하나뿐이어야 한다.
    for label, repos in (("빈 문자열", ""), ("공백만", "   ")):
        fired, reason = run(f"git worktree remove {wt_plain}", repos, archive)
        if fired and "b-plain" in reason:
            ok(f"CLAUDE_WT_REPOS={label} 이어도 발화한다")
        else:
            bad(f"{label} env 로 가드가 통째로 꺼졌다", reason[:160])
    # 목록을 못 읽었으면 '지킬 게 없다' 가 아니라 '모른다' 다 — 목록 밖이던 저장소도
    # 접는다. 목록이 **정상일 때** 목록 밖을 통과시키는 것과 다른 축이다(케이스 17).
    fired, _ = run(f"git worktree remove {wt_other}", "", archive)
    if fired:
        ok("목록을 못 읽으면 남의 저장소도 접는다(모르면 차단)")
    else:
        bad("빈 목록에서 조용히 통과했다 — 침묵이 기본값이 됐다")
    # 그렇다고 무조건 발화가 되면 안 된다 — 파싱 방어와 백업 판정은 그대로다.
    fired, _ = run(f"git worktree remove {edge}", "", archive)
    if not fired:
        ok("빈 목록에서도 메인 체크아웃에는 발화하지 않는다")
    else:
        bad("fail-closed 가 '무조건 발화' 로 번졌다(연결된 워크트리 축이 죽었다)")
    fired, _ = run(f"git worktree remove {wt_saved}", "", archive)
    if not fired:
        ok("빈 목록에서도 그 시점의 백업이 있으면 통과")
    else:
        bad("fail-closed 가 백업 판정까지 덮었다")

    print("=== 18b. 빈 CLAUDE_WT_ARCHIVE_DIR 도 기본값으로 눕지 않는다 ===")
    # 같은 관례를 두 상수에 건다. `or` 로 돌아가면 빈 값이 조용히 실제 아카이브
    # 디렉토리로 눕고, 거기 우연히 같은 백업이 있으면 침묵한다 — 그 상황을 재현한다.
    fake_home = os.path.join(tmp, "home")
    home_archive = os.path.join(fake_home, ".watchdog", "worktree-archive")
    os.makedirs(home_archive)
    write_archive(home_archive, "2026-08-21-b-plain", "b-plain",
                  git_out("rev-parse", "HEAD", cwd=wt_plain))
    fired, _ = run(f"git worktree remove {wt_plain}", edge, "", home=fake_home)
    if fired:
        ok("빈 아카이브 경로를 홈 기본값으로 눕히지 않는다")
    else:
        bad("빈 값이 기본 아카이브로 눕어 남의 백업으로 침묵했다")

    print("=== 19. 안내하는 백업 명령에 그 저장소의 base 가 박힌다 ===")
    # `worktree_archive.py --base` 기본값은 `develop` 이다. claude-home 워크트리에
    # 그대로 치면 base 를 못 찾아 경고를 내고 merged_sha 가 빈 채로 백업된다 —
    # RESTORE.md 가 '어디에 머지된 상태였나' 를 잃는다(실측).
    pairs = [f"{edge}=develop", f"{claude}=main"]
    fired, reason = run(f"git worktree remove {wt_claude}", pairs, archive)
    if fired and "--base main" in reason:
        ok("claude-home 워크트리에는 `--base main` 을 안내한다")
    else:
        bad("claude-home 인데 base 가 main 이 아니다", reason[:200])
    fired, reason = run(f"git worktree remove {wt_plain}", pairs, archive)
    if fired and "--base develop" in reason:
        ok("EdgeSquare 워크트리에는 `--base develop` 을 안내한다")
    else:
        bad("EdgeSquare 인데 base 가 develop 이 아니다", reason[:200])
    # stale 경로의 안내도 같은 명령이다 — 한쪽만 고치면 다른 쪽이 옛 힌트로 남는다.
    fired, reason = run(f"git worktree remove {wt_stale}", pairs, archive)
    if fired and "--base develop" in reason:
        ok("stale 안내에도 base 가 박힌다")
    else:
        bad("stale 안내가 옛 힌트 그대로다", reason[:200])
    # 짝을 모르면 안 박는다 — 틀린 base 를 찍어 주는 것이 안 찍는 것보다 나쁘다.
    fired, reason = run(f"git worktree remove {wt_plain}", edge, archive)
    if fired and "--base" not in reason:
        ok("base 를 모르면 `--base` 를 지어내지 않는다")
    else:
        bad("모르는 base 를 찍었다", reason[:200])
    # 정본과의 일치 — 훅(플러그인 사본)은 `config.MERGE_REPOS` 를 직접 읽는다. 임시 등록 표를 세운 뒤
    # 정본을 먼저 실어 훅이 같은 모듈로 읽게 한다. 세운 행 그대로여야 한다 — 머신의 등록 표가 끼면 어긋난다.
    seeded = seed_registry_rows(tmp, [("edge", edge, "develop"), ("claude", claude, "main")])
    cfg_pairs = config_pairs()
    hook_pairs = hook_default_pairs()
    if hook_pairs and hook_pairs == cfg_pairs == seeded:
        ok("훅 기본 목록이 config.MERGE_REPOS 와 일치한다(임시 등록 표의 두 행)")
    else:
        bad("훅 기본 목록이 정본과 어긋났다",
            f"hook={hook_pairs} config={cfg_pairs} seeded={seeded}")

    print()
    print(f"결과: PASS={_PASS} FAIL={_FAIL}")
    return 0 if _FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
