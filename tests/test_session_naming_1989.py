"""#1989 경로 재현 — 세션·브랜치 이름 체계(이슈 #1994 Task 4, 합격선 본체).

손 세션 → 이어달리기 5회 → 머지 수리 → 판 장부가 든 뒤 관제소 발사 → 이어달리기 → 되살린 브랜치 두 번을
임시 DB·임시 git 저장소에서 한 흐름으로 밟는다. 이름은 모두 실제 함수가 짓는다 — 관제소 쪽은
`issues._session_display`·`handle_api_relay_facts`, 이어달리기 쪽은 `relay.next_name`(커밋 훅이 `#N ` 을 붙인 손 이름 포함)·
`relay.restore`. 관제소 답은 `relay.issue_facts` 에 가짜 `run` 을 끼워
콘솔 함수 JSON 을 그대로 옮긴다(relay-guard·콘솔·세션은 부르지 않는다).

전 상태(계획서 「실측 전 상태」, 라이브 tracker.db issue_session 의 #1989 행):

    commit 788dce88 납품이력-대시보드
    commit f90ea5d4 #1989 2회 …   commit 100fef22 #1989 3회 …   commit 2040c430 #1989 4회 …
    commit 71e7065e #1989 5회 …   commit 56637cc6 #1989 6회 …
    repair 69715cf3 subexec-1724-i1989-site-portal-de
    launch 35c51ae7 subexec-i1989x8-…   (claude --name 은 「#1989 2회 …」)
    launch 14dc75e8 subexec-i1989x9-…   (claude --name 은 「#1989 3회 …」)
    inherit debc0ae0 #1989 4회 …   inherit de6096fa #1989 5회 …

옛 규칙은 발사 회차를 묶인 세션만으로 세어 2회·3회·4회(와 5회)가 두 번씩 나왔고, DB 에는 claude --name 대신
subexec- 라벨이 남았다. 이 시험은 같은 흐름에서 회차가 콘솔 행 번호와 하나씩 맞고 겹치지 않으며, DB `tmux` 칸이
지은 이름과 같고, 판 장부 뒤 이름에 `판2/3` 이 서고, 되살린 브랜치에 `-2-2` 가 없음을 잰다."""
import html
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import claude_run
import issues
import tracker

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELAY_PY = os.path.join(WD, "claude-plugin", "lib", "relay.py")
TITLE = "사이트별 납품·릴리즈노트·요구사항·처리내역 한눈에 보기"
IID = 1989
BRANCH = "i1989-site-portal-design"
LEDGER = """머리 글
<!-- 이정표:시작 -->
## 판 장부
크기: L
판수: 3

### 판 1/3 — 사이트별 납품 한눈에 보기
크기: M
상태: 끝남 52811040e8

### 판 2/3 — 외부 지원 사이트
크기: M
상태: 진행

### 판 3/3 — 마감 점검
크기: M
<!-- 이정표:끝 -->
꼬리 글
"""
_K = re.compile(r"(?:^|\s)(\d+)회(?:\s|$)")


def _load_relay():
    """이어달리기 relay.py 를 파일로 싣는다. `CLAUDE` 는 싣는 순간 얼어붙으니 `/bin/false` 로 돌리고(진짜 세션이 뜰 길을
    막는다), 관제소 트리는 이 사본으로 둔다 — `issue_facts` 가 `GUARD_CLI` 를 갖되 부르는 `run` 은 시험이 준다."""
    held = {k: os.environ.get(k) for k in ("HANDOFF_RELAY_CLAUDE", "WATCHDOG_TREE")}
    os.environ.update(HANDOFF_RELAY_CLAUDE="/bin/false", WATCHDOG_TREE=WD)
    try:
        spec = importlib.util.spec_from_file_location("relay_1989", RELAY_PY)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in held.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


relay = _load_relay()


@pytest.fixture(autouse=True)
def _tmp_db(tmp_path, monkeypatch):
    """라이브 ~/.watchdog/tracker.db 를 절대 건드리지 않는다(test_issues.py 와 같은 고정 장치)."""
    db = str(tmp_path / "t.db")
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", db)
    monkeypatch.setattr(tracker, "DB_PATH", db)


def _console_lookup(asked):
    """`relay.issue_facts` 를 관제소 콘솔 함수에 잇는다 — relay-guard 대신 `handle_api_relay_facts` 의 JSON 을 stdout
    으로 돌려주는 가짜 `run`. 반환 꼴은 이어달리기가 실제로 쓰는 `issue_facts` dict 그대로다."""
    class _Done:
        def __init__(self, rc, out):
            self.returncode, self.stdout, self.stderr = rc, out, ""

    def run(argv, **kw):
        assert argv[:2] == [relay.GUARD_CLI, "facts"], argv
        n = int(argv[2])
        asked.append(n)
        code, body = issues.handle_api_relay_facts(n)
        return _Done(0 if code == 200 else 1, body + "\n")

    return lambda n: relay.issue_facts(n, run=run)


def _git(d, *args):
    return subprocess.run(["git", "-C", d, *args], check=True, capture_output=True, text=True).stdout.strip()


def _landed_repo(d):
    """기준 브랜치 + 착지한 `BRANCH`(커밋 하나, 인계문 판 하나). 메인 체크아웃은 기준으로 돌아온다."""
    subprocess.run(["git", "init", "-q", d], check=True)
    _git(d, "config", "user.email", "t@t")
    _git(d, "config", "user.name", "t")
    _git(d, "commit", "-q", "--allow-empty", "-m", "init")
    base = _git(d, "symbolic-ref", "--short", "HEAD")
    _git(d, "checkout", "-q", "-b", BRANCH)
    _git(d, "commit", "-q", "--allow-empty", "-m", "[#1989] 판 1 작업")
    pathlib.Path(d, "HANDOFF.md").write_text("# HANDOFF — 사이트 포털 설계 (여기서 계속)\n\n본문\n")
    relay.save_snapshot(d, "[#1989] 인계: 판 1")
    _git(d, "checkout", "-q", base)
    pathlib.Path(d, "HANDOFF.md").unlink(missing_ok=True)
    return base


def _restore_twice(d, base, lookup):
    """`BRANCH` 를 되살리고, 되살린 브랜치가 인계문을 저장한 뒤 그것을 다시 되살린다 — 새 브랜치 이름 둘."""
    names, cur = [], BRANCH
    for _ in range(2):
        r = relay.restore(d, cur, base, issue_lookup=lookup)
        pathlib.Path(r["path"], "HANDOFF.md").write_text("# HANDOFF — 사이트 포털 설계 (여기서 계속)\n\n본문\n")
        relay.save_snapshot(r["path"], "[#1989] 인계: 되살린 회차")
        names.append(r["branch"])
        cur = r["branch"]
    return names


def test_1989_path_rounds_names_and_restored_branches(tmp_path):
    conn = tracker.connect()
    try:
        # 이슈 번호를 실측과 같은 1989 로 — 임시 DB 의 AUTOINCREMENT 자리만 옮긴다.
        conn.execute("INSERT INTO sqlite_sequence(name, seq) VALUES('issue', ?)", (IID - 1,))
        conn.commit()
        assert tracker.create(conn, TITLE, size="L") == IID
        asked = []
        lookup = _console_lookup(asked)
        made = []                                                   # (bg_id, 지은 이름) — 오래된 것부터

        def attach(bg, name, origin):
            assert tracker.attach_session(conn, IID, bg, {"name": name}, origin=origin) is not None
            made.append((bg, name))

        # 1. 손으로 띄운 세션이 커밋으로 붙는다(커밋 연결 경로와 같은 tracker.attach_session, 출처 commit).
        attach("788dce88", "납품이력-대시보드", "commit")

        # 2. 이어달리기 5회. 커밋으로 붙을 때 커밋 훅(`_attach_core` → `rename_session`)이 bg 세션 이름 앞에 `#N ` 을
        #    붙이므로, 첫 이어달리기는 `#1989 납품이력-대시보드` 를 읽어 관제소 next_name 을 받는다(실제 길 — 허가 답의
        #    묶인 이슈는 commit 출처를 안 세어 main 의 손 이름 다시 짓기 갈래는 이 흐름에서 안 탄다).
        by_rule = relay.next_name("납품이력-대시보드", issue_lookup=lookup)
        assert by_rule == "납품이력-대시보드 2" and asked == []    # 손 이름만으로는 관제소에 묻지 않는다
        name = relay.next_name(f"#{IID} 납품이력-대시보드", issue_lookup=lookup)
        assert name.startswith(f"#{IID} 2회 ") and asked
        attach("f90ea5d4", name, "commit")
        for bg, origin in (("100fef22", "commit"), ("2040c430", "inherit"),
                           ("71e7065e", "commit"), ("56637cc6", "inherit")):
            name = relay.next_name(made[-1][1], issue_lookup=lookup)
            attach(bg, name, origin)

        # 머지 수리 세션 — 이름은 build_argv 가 돌려주는 실제 claude --name(merge-<큐 id>-<브랜치>), 회차 낱말이 없다.
        _, repair = claude_run.build_argv("머지 수리", "1724", display=f"merge-1724-{BRANCH}")
        assert repair == f"merge-1724-{BRANCH}"
        tracker.add_session(conn, IID, repair, "", "69715cf3", origin="repair")
        made.append(("69715cf3", repair))

        # 3. 머지 뒤 발사 — 본문에 판 장부(판 1/3 끝남, 판 2/3 진행)가 들고 관제소가 발사 이름을 짓는다.
        tracker.update(conn, IID, body=LEDGER)
        launch = issues._session_display(conn, IID, TITLE)
        assert launch == f"#{IID} 판2/3 8회 외부 지원 사이트"
        assert json.loads(issues.handle_api_relay_facts(IID)[1])["next_name"] == launch   # 이어달리기도 같은 이름을 받는다
        _, recorded = claude_run.build_argv("판 2 시작", "i1989x8", display=launch)
        assert recorded == launch                                  # DB 에 적는 이름 = 실제 claude --name
        tracker.add_session(conn, IID, recorded, "", "35c51ae7", origin="launch")
        made.append(("35c51ae7", recorded))

        # 4. 발사 세션에서 이어달리기 한 번 더.
        attach("debc0ae0", relay.next_name(launch, issue_lookup=lookup), "inherit")

        # ── 검사: 콘솔 행 순서·DB 이름·회차 ──
        rows = tracker.sessions_for(conn, IID)                     # 새것부터 — 콘솔 세션 목록과 같은 순서
        assert [(r["bg_id"], r["tmux"]) for r in rows] == made[::-1]   # DB tmux 칸 = 지은 이름(= claude --name)
        nth = {r["bg_id"]: len(rows) - i for i, r in enumerate(rows)}   # 오래된 것이 1(`_sessions_list` 와 같은 셈)
        ks = {}
        for bg, nm in made:
            m = _K.search(nm)
            if m:
                ks[bg] = int(m.group(1))
        assert len(ks) == 7                                        # 손 이름·수리 이름 둘만 회차 낱말이 없다
        assert ks == {bg: nth[bg] for bg in ks}                    # K회 = 콘솔 행 번호
        assert len(set(ks.values())) == len(ks)                    # 겹치지 않는다
        assert sorted(ks.values()) == [2, 3, 4, 5, 6, 8, 9]
        # 판 장부가 든 뒤의 이름(발사·그 이어달리기)에는 판이 선다, 앞의 이름에는 없다.
        after = [nm for bg, nm in made[made.index(("35c51ae7", launch)):]]
        assert after == [launch, f"#{IID} 판2/3 9회 외부 지원 사이트"]
        assert all("판2/3" in nm for nm in after)
        assert not any("판2/3" in nm for bg, nm in made[:7])

        # 콘솔이 그리는 행 이름 — K회 가 든 행은 「N회차 · 」 접두가 없고, 손 이름·수리 이름에만 붙는다.
        page = issues._sessions_list(IID, "tok", rows, None, TITLE)
        shown = [html.unescape(s) for s in re.findall(r'<span class="ses-n" title="[^"]*">(.*?)</span>', page)]
        want = [nm if bg in ks else f"{nth[bg]}회차 · {nm}" for bg, nm in made[::-1]]
        assert shown == want
        assert "1회차 · 납품이력-대시보드" in shown and f"7회차 · {repair}" in shown
        assert not any(re.search(r"\d+회차 · #", s) for s in shown)

        # ── 되살린 브랜치: 판이 있을 때(관제소 답 그대로) ──
        asked.clear()
        d1 = str(tmp_path / "repo-pan")
        os.makedirs(d1)
        base = _landed_repo(d1)
        with_pan = _restore_twice(d1, base, lookup)
        assert with_pan == ["i1989-p2", "i1989-p2-2"]
        assert asked == [IID, IID]

        # ── 판 장부가 없는 이슈(같은 관제소 답, pan 이 null) ──
        tracker.update(conn, IID, body="머리 글")
        assert json.loads(issues.handle_api_relay_facts(IID)[1])["pan"] is None
        d2 = str(tmp_path / "repo-plain")
        os.makedirs(d2)
        base = _landed_repo(d2)
        no_pan = _restore_twice(d2, base, lookup)
        assert no_pan == [f"{BRANCH}-2", f"{BRANCH}-3"]
        assert not any("-2-2" in b for b in with_pan + no_pan)

        # 사람이 읽는 요약(`-s` 로 돌리면 보인다) — 콘솔 행 이름과 DB `tmux` 칸, 되살린 브랜치.
        print("\n[콘솔 세션 행(오래된 것부터) | DB tmux 칸]")
        for (bg, nm), line in zip(made, shown[::-1]):
            print(f"  {bg}  {line}  |  {nm}")
        print(f"[되살린 브랜치 — 판 있음] {' → '.join([BRANCH] + with_pan)}")
        print(f"[되살린 브랜치 — 판 없음] {' → '.join([BRANCH] + no_pan)}")
    finally:
        conn.close()
