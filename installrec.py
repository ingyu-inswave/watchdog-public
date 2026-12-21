"""설치 기록 `install.json` 의 갈래(`channel`)와 클론을 `main` 에 세우는 일(이슈 #20573, 설계 20569 6.1·6.5절).

갈래는 이 설치가 어느 쪽 코드를 받는지다 — `team`(팀 서버가 고른 판)·`public`(공개 최신). 칸이 없는 옛 기록은 읽을 때 정한다:
팀에 합류했고 떠나지 않았으면 `team`, 아니면 `public`. `bin/team`(떠나기·합류)과 `bin/install`(처음 깔기·옮겨 오기)이 쓴다.

기록이 없는 설치(작성자 관제소·손으로 깐 사본)는 갈래 밖이다 — `channel()` 은 빈 글자를 주고 `after_*` 는 아무것도 하지 않는다.
이 모듈은 어느 경우에도 던지지 않는다: 떠나기·합류는 이 일이 실패해도 하던 일을 마친 뒤라 거기서 막히면 안 된다."""
import argparse
import json
import os
import shlex
import sqlite3
import subprocess
import sys
import urllib.parse

import instances
import wdhome

TEAM, PUBLIC = "team", "public"
GIT_SEC = 30                     # git 한 번의 시간 제한 — 손이 멈춘 클론에 떠나기가 묶이지 않게
BRANCHES = (TEAM, PUBLIC)


# ── 기록 읽기·쓰기 ────────────────────────────────────────────────────

def path(root=None):
    """`<뿌리>/install.json` — 뿌리를 안 주면 지금 뿌리(`WATCHDOG_HOME`)."""
    return os.path.join(root or wdhome.root(), "install.json")


def read(root=None):
    """기록 사전 — 없거나 깨졌거나 사전이 아니면 `{}`."""
    try:
        with open(path(root), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):     # UnicodeDecodeError 는 ValueError 의 갈래다
        return {}
    return data if isinstance(data, dict) else {}


def write_channel(ch, root=None):
    """`channel` 칸만 고친다 — 다른 칸은 그대로(임시 파일 + `os.replace`, 600). 기록이 없거나 깨졌으면 만들지 않고 False.
    `bin/install` 의 9단계와 같은 방식이라 읽는 쪽이 반쯤 쓴 파일을 보지 않는다."""
    rec = read(root)
    if not rec:
        return False
    if rec.get("channel") == ch:
        return True
    rec["channel"] = ch
    dst = path(root)
    tmp = f"{dst}.new.{os.getpid()}"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, dst)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False
    return True


# ── 갈래 판정 ─────────────────────────────────────────────────────────

def joined(db):
    """DB 파일의 콘솔이 팀에 합류해 있나 — `team.ranges` 가 있고 `team.state` 가 `left` 가 아니다. 읽기 전용으로만 열어
    (없는 파일을 만들지 않고, 콘솔이 쓰는 중이어도 방해하지 않는다) 못 열면 거짓이다. `bin/install` 이 콘솔을 띄우기 전에도
    부르므로 `tracker.connect` 를 거치지 않는다(스키마 생성·운영 가드가 끼지 않게).

    `-wal` 이 없으면 `immutable=1` 로 연다 — 닫힌 WAL DB 를 `mode=ro` 로만 열면 sqlite 가 `-wal`·`-shm` 을 만들고 남겨
    「dry-run 과 거절은 아무것도 쓰지 않는다」가 깨진다(`config._registry_ro` 와 같은 까닭). 그 읽기가 쓰는 쪽과 겹쳐 어긋나면
    `mode=ro` 로 한 번 더 읽는다."""
    import teamrange      # 함수 안 — 맨 위는 뿌리·벌 모듈만
    db = os.path.abspath(db)
    for flags in ("mode=ro",) if os.path.exists(db + "-wal") else ("mode=ro&immutable=1", "mode=ro"):
        try:
            conn = sqlite3.connect(f"file:{urllib.parse.quote(db)}?{flags}", uri=True, timeout=5)
        except (sqlite3.Error, OSError, ValueError):
            continue
        try:
            # 상태를 먼저 묻는다 — `ranges_of` 는 sqlite 오류를 삼켜, 어긋난 읽기가 「합류 안 함」으로 굳는다
            r = conn.execute("SELECT value FROM setting WHERE key='team.state'").fetchone()
            return teamrange.ranges_of(conn) is not None and not (r is not None and r[0] == "left")
        except sqlite3.Error:
            continue
        finally:
            conn.close()
    return False


def _db_of(root, db):
    """판정에 쓸 DB 자리 — 자기 뿌리는 `tracker.DB_PATH`(환경변수로 옮긴 자리까지 따른다), 다른 벌은 `<뿌리>/tracker.db`."""
    if db:
        return db
    if root is None or os.path.realpath(root) == os.path.realpath(wdhome.root()):
        import tracker
        return tracker.DB_PATH
    return os.path.join(root, "tracker.db")


def _derived(root, db):
    return TEAM if joined(_db_of(root, db)) else PUBLIC


def channel(root=None, db=None):
    """이 설치의 갈래 — 기록이 없으면 `""`(갈래 밖), `channel` 칸이 `team`·`public` 이면 그 값, 아니면(칸 없음·깨짐) 합류로 정한다."""
    rec = read(root)
    if not rec:
        return ""
    if rec.get("channel") in BRANCHES:
        return rec["channel"]
    return _derived(root, db)


def derive(root=None, db=None):
    """`channel()` 과 같되 기록이 없어도 합류로 정한다 — 처음 깔 때(`bin/install`)는 기록이 아직 없다."""
    return channel(root, db) or _derived(root, db)


# ── 같은 클론을 나눠 쓰는 다른 갈래 ───────────────────────────────────

def clash(root, src, ch, home=None):
    """`src` 클론을 쓰는데 갈래가 `ch` 와 다른 **다른 벌**의 뿌리 목록. 한쪽 업데이트가 클론의 코드를 옮기면 다른 쪽이 낯선 판을
    만나므로, 쓰기 전에 거절하는 근거다. 후보는 기본 뿌리와 벌 목록의 뿌리이고 자기 뿌리는 뺀다(벌 목록 자체에는 클론 자리가
    없어 뿌리마다 `install.json` 의 `src` 를 읽는다). 목록이 깨졌으면 기본 뿌리만 본다 — 여기서 막지 않는다."""
    try:
        entries = instances.load(instances.list_path(home))
    except ValueError:
        entries = {}
    me, want = os.path.realpath(root), os.path.realpath(src)
    seen, out = {me}, []
    for r in [instances.default_root(home)] + [entries[n]["root"] for n in sorted(entries)]:
        real = os.path.realpath(r)
        if real in seen:
            continue
        seen.add(real)
        osrc = read(r).get("src")
        if not isinstance(osrc, str) or not osrc or os.path.realpath(osrc) != want:
            continue
        if channel(r) != ch:
            out.append(r)
    return out


# ── 클론을 main 에 세우기 ─────────────────────────────────────────────

def _git(src, *args):
    """`(종료 코드, 표준출력, 오류 첫 줄)` — 시간 제한을 넘기거나 git 이 없으면 rc -1. 화면 입력은 막는다."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        p = subprocess.run(["git", "-C", src, *args], capture_output=True, text=True, timeout=GIT_SEC, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        return -1, "", str(e) or type(e).__name__
    lines = p.stderr.strip().splitlines()
    return p.returncode, p.stdout.strip(), lines[0] if lines else ""


def main_cmd(src):
    """클론을 `main` 에 세우는 한 줄 — git 이 거절했을 때 사람이 친다."""
    return f"cd {shlex.quote(src)} && git checkout -B main --track origin/main"


def to_main(src):
    """클론을 `origin/main` 을 따르는 `main` 에 세운다(`git checkout -B main --track origin/main`) → `(됨, 까닭)`.

    이미 `main` 위면 아무것도 안 한다(앞선 `origin/main` 으로도 옮기지 않는다 — 받기는 업데이트의 몫). 잃을 것이 있으면
    git 을 건드리지 않고 까닭만 준다: 추적 파일을 고쳤거나, `origin/main` 에 없는 커밋이 `main` 에도 지금 HEAD 에도 있다
    (떨어진 HEAD 의 커밋은 옮기면 reflog 에만 남는다). 새로 가져오지 않는다 — 이미 아는 `origin/main` 으로만 판단한다."""
    if not os.path.exists(os.path.join(src, ".git")):
        return False, f"git 클론이 아니다({src})"
    rc, cur, err = _git(src, "symbolic-ref", "--short", "-q", "HEAD")
    if rc == 0 and cur == "main":
        return True, ""
    rc, out, err = _git(src, "status", "--porcelain", "--untracked-files=no")
    if rc != 0:
        return False, f"git status 가 실패했다({err or rc})"
    if out:
        return False, "고친 파일이 있다"
    if _git(src, "rev-parse", "--verify", "-q", "refs/remotes/origin/main")[0] != 0:
        return False, "origin/main 이 없다"
    refs = ["HEAD"]
    if _git(src, "rev-parse", "--verify", "-q", "refs/heads/main")[0] == 0:
        refs.append("main")
    for ref in refs:
        rc, n, err = _git(src, "rev-list", "--count", f"origin/main..{ref}")
        if rc != 0:
            return False, f"git rev-list 가 실패했다({err or rc})"
        if n != "0":
            return False, f"origin/main 에 없는 커밋 {n}개가 {ref} 에 있다"
    rc, _out, err = _git(src, "checkout", "-q", "-B", "main", "--track", "origin/main")
    if rc != 0:
        return False, f"git checkout 이 실패했다({err or rc})"
    return True, ""


# ── bin/team 이 부르는 끝손질 ─────────────────────────────────────────

def after_leave():
    """떠난 뒤 — 기록이 있으면 갈래를 `public` 으로 적고 클론을 `main` 에 세운다 → 더 찍을 줄. 이것을 빼면 다음 업데이트가
    「고정돼 있다」(`updaterun.public_pinned`)로 멈춘다. 기록이 없으면 `[]`. git 이 거절해도 갈래는 적고 칠 명령만 찍는다."""
    rec = read()
    if not rec:
        return []
    lines = []
    src = rec.get("src")
    # 남은 팀 벌이 함께 쓰는 클론이면 옮기지 않는다 — 옮기면 떠나지 않은 벌의 코드가 공개 최신이 된다
    others = clash(wdhome.root(), src, PUBLIC) if isinstance(src, str) and src else []
    if not write_channel(PUBLIC):
        lines.append(f"설치 기록({path()})을 고치지 못했다 — 갈래를 공개(public)로 직접 적어라")
    elif others:
        lines.append("설치 기록의 갈래를 공개(public)로 적었다")
    else:
        lines.append("설치 기록의 갈래를 공개(public)로 적었다 — 다음 업데이트는 공개 최신을 받는다")
    if others:
        lines.append(f"클론 {src} 은 팀에 남은 벌({', '.join(others)})도 써서 옮기지 않았다 — 이 벌은 공개 저장소를 다른 자리에 "
                     "git clone 하고 그 클론의 bin/install 로 다시 깔아야 업데이트를 받는다")
    elif isinstance(src, str) and src:
        ok, why = to_main(src)
        if ok:
            lines.append(f"클론을 main 에 세웠다({src})")
        else:
            lines.append(f"클론을 main 에 세우지 못했다({why}) — 정리한 뒤 직접 쳐라: {main_cmd(src)}")
    return lines


def after_join():
    """합류한 뒤 — 기록이 있고 갈래가 `team` 이 아니면 `team` 으로 적는다 → 더 찍을 줄. 손으로 합류해도 팀에 이어진 채 공개 최신을
    받지 않게 한다. 같은 클론을 쓰는 다른 갈래 벌이 있으면 적지 않고 한 줄만 찍는다(클론을 나눠 쓰면 한쪽 업데이트가 다른 쪽 코드를
    옮긴다). 기록이 없거나 이미 `team` 이면 `[]`."""
    rec = read()
    if not rec or channel() == TEAM:
        return []
    src = rec.get("src")
    if isinstance(src, str) and src:
        others = clash(wdhome.root(), src, TEAM)
        if others:
            return [f"같은 클론({src})을 쓰는 다른 갈래의 벌이 있어 설치 갈래를 팀(team)으로 적지 않았다({', '.join(others)}) — "
                    "팀 벌은 공개 벌과 클론을 나눠 쓰지 않는다"]
    if write_channel(TEAM):
        import teamapi
        return ["설치 기록의 갈래를 팀(team)으로 적었다 — 클론을 팀 버전으로 맞추려면: "
                f"{shlex.quote(os.path.join(src, 'bin', 'install')) if isinstance(src, str) and src else 'bin/install'} "
                f"--join {teamapi.url() or '<팀 서버 주소>'}"]
    return [f"설치 기록({path()})을 고치지 못했다 — 갈래를 팀(team)으로 직접 적어라"]


def _same_src(root, src):
    was = read(root).get("src")
    return isinstance(was, str) and bool(was) and os.path.realpath(was) == os.path.realpath(src)


# ── 명령줄(bin/install 이 부른다) ─────────────────────────────────────

def main(argv=None):
    ap = argparse.ArgumentParser(prog="installrec", description="설치 기록의 갈래.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("channel", help="이 설치의 갈래(기록이 없으면 빈 줄)")
    sub.add_parser("derive", help="기록이 없어도 합류로 정한 갈래")
    p = sub.add_parser("check", help="같은 클론을 쓰는 다른 갈래 벌이 있으면 거절(종료 2)")
    p.add_argument("--root", required=True)
    p.add_argument("--src", required=True)
    p.add_argument("--channel", required=True, choices=BRANCHES)
    p.add_argument("--keep", action="store_true", help="이미 그 클론으로 깔린 벌이면 거절하지 않고 알리기만 한다")
    a = ap.parse_args(argv)
    if a.cmd == "channel":
        print(channel())
        return 0
    if a.cmd == "derive":
        print(derive())
        return 0
    others = clash(a.root, a.src, a.channel)
    if others and a.keep and _same_src(a.root, a.src):
        # 갈래를 적기 전부터 클론을 나눠 쓰던 설치다 — 거절하면 두 벌 다 갱신이 끊긴다. 새로 겹치는 일(처음 깔기·--join)만 막는다
        print(f"주의: 같은 클론({a.src})을 갈래가 다른 벌도 쓴다({', '.join(others)}) — 이어 가지만 한쪽 업데이트가 다른 쪽 코드를 "
              "옮긴다. 팀 벌을 다른 클론에서 다시 깔아라", file=sys.stderr)
        return 0
    if others:
        print(f"같은 클론({a.src})을 갈래가 다른 벌이 쓴다({', '.join(others)}) — 팀 벌과 공개 벌은 클론을 나눠 쓰지 않는다"
              "(한쪽 업데이트가 다른 쪽 코드를 옮긴다). 다른 클론 자리에 깔아라", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
