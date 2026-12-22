"""팀 버전을 묻고, 공개 저장소의 그 발행과 견주고, 클론을 거기로 옮긴다(이슈 #20574, 설계서 `2026-12-20-team-install-20569-design.md` 6.3절).

팀에 든 공개 설치의 「최신」은 팀 서버가 말한 번호다. 코드는 여전히 공개 저장소의 태그로 온다 — 그래서 받기 전에 그 태그의 커밋이
서버가 말한 것과 같은지 본다. `updateinfo` 의 팀 갈래 확인이 `ask`·`probe` 를, 실행기(`updaterun`)가 `take` 를 쓴다.

    python3 teamtake.py update --src S --installed N [--dry-run]      # bin/install --update

사람이 읽는 줄은 표준출력, 결과는 fd 3 에 `<번호>\\t<옮겼나 0|1>` 한 줄, 실패는 표준오류의 마지막 줄 `실패: …` 와 rc 1 이다.

- **못 닿았으면 태그가 로컬에 있어도 못 받는다**(시안 결정 13) — 그 사이 공개 저장소에서 바뀐 태그를 모르고 깔지 않는다.
- **바뀐 태그는 `git fetch` 의 거절 줄로만 안다.** rc 는 0 이 아니지만 닿은 것이고, 다른 번호의 태그가 바뀐 것은 말하지 않는다.
- 클론을 옮기면 이 파일도 바뀐다. 옮긴 뒤에 쓸 모듈은 옮기기 전에 싣는다.
- 까닭 글의 정본은 시안 `specs/2026-12-20-team-install-20569-mockups/update/decisions.md` 의 「까닭 글」 표다."""
import argparse
import http.client
import os
import re
import sys

import installjoin

FETCH_TIMEOUT_S = 20
_SHA_RE = re.compile(r"[0-9a-f]{40}")
_REJECT_RE = re.compile(r"^\s*!\s.*->\s+(?:refs/tags/)?(\S+)\s+\(would clobber existing tag\)", re.M)
_NOT_OURS = "팀 서버의 답이 아니다 — 사이트 설정의 팀 주소를 본다"


class Mismatch(installjoin.Fail):
    """공개 저장소의 태그가 팀 서버가 말한 커밋이 아니다 — 다시 해도 같으므로 실행기와 화면이 따로 다룬다."""


# ── 까닭 글 ───────────────────────────────────────────────────────────

def _last_line(text):
    """오류의 마지막 줄 — git 은 까닭 뒤에 여러 줄의 도움말을 붙이므로 `fatal:`·`error:` 줄이 있으면 그 가운데 마지막이다."""
    lines = [ln.strip() for ln in str(text).splitlines() if ln.strip()]
    marked = [ln for ln in lines if ln.startswith(("fatal:", "error:"))]
    return installjoin.hide((marked or lines or [""])[-1])[:200]


def _has(text, *marks):
    low = str(text).lower()
    return any(m in low for m in marks)


def _net_why(msg):
    """코드 0 의 까닭 — `teamapi` 가 주는 것은 예외의 글자뿐이다."""
    if _has(msg, "certificate"):
        return "팀 서버의 인증서를 확인하지 못했다"
    if _has(msg, "name or service not known", "name resolution", "nodename nor servname", "no address associated",
            "getaddrinfo"):
        return "팀 서버 이름을 찾지 못했다 — 사내망이나 VPN 연결을 본다"
    if _has(msg, "timed out"):
        return "팀 서버가 제때 답하지 않았다"
    if _has(msg, "refused"):
        return "팀 서버가 연결을 받지 않았다"
    return _last_line(msg) or "팀 서버에 닿지 못했다"


def _http_why(code, body):
    if code == 404:
        return "그 주소에 팀 서버가 없다 — 사이트 설정의 팀 주소를 본다"
    msg = body.get("message") if isinstance(body, dict) and code < 500 else ""
    return _last_line(msg or "") or f"팀 서버가 오류({code})로 답했다"


def _git_why(err):
    if _has(err, "no space left"):
        return "디스크가 가득 찼다 — 자리를 비운다"
    m = re.search(r"resolve host(?:name)?:?\s+([\w.-]+)", err, re.I)
    if m:
        return f"{m.group(1).rstrip('.')} 이름을 찾지 못했다 — 인터넷 연결을 본다"
    if _has(err, "timed out", "초 안에 끝나지 않았다"):
        return "공개 저장소가 제때 답하지 않았다"
    if _has(err, "connection refused", "couldn't connect to server", "could not connect to server"):
        return "공개 저장소가 연결을 받지 않았다"
    return _last_line(err) or "까닭은 실행 로그에 있다"


# ── 묻기 ──────────────────────────────────────────────────────────────

def _pos(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None


def ask(record=True):
    """팀 서버에 팀 버전을 묻는다 → `{"server": ok|down|token|none, "server_error", "release", "commit", "own"}`. 던지지 않는다.
    `record` 가 거짓이면 팀 연결 상태(`team.link`)를 고치지 않는다(dry-run 은 아무것도 쓰지 않는다)."""
    import teamapi
    import teamver

    def out(server, why="", release=None, commit="", own=None):
        return {"server": server, "server_error": why, "release": release, "commit": commit, "own": own}
    try:
        code, body, headers = (teamapi.call if record else teamapi._send)("GET", "/me")
    except teamapi.NotConfigured:
        return out("down", "사이트 설정에 팀 서버 주소가 없다")
    except (OSError, ValueError, http.client.HTTPException) as e:
        return out("down", _net_why(e))
    b = body if isinstance(body, dict) else {}
    if code == 0:
        return out("down", _net_why(b.get("message") or ""))
    if code == 401 and b.get("error") in ("bad_token", "no_token"):
        return out("token")
    if code == 200 and isinstance(b.get("install"), dict):
        v = b["install"]
        n, sha = _pos(v.get("release")), v.get("commit")
        if n is None:
            return out("none")
        return out("ok", release=n, commit=sha if isinstance(sha, str) and _SHA_RE.fullmatch(sha) else "",
                   own=_pos(v.get("own")))
    if code == 200 and "install" in b:
        return out("none")
    if code in (200, 426):              # `install` 칸이 없는 옛 서버와 버전을 거절한 서버 — 서버가 도는 버전이 곧 팀 버전이다
        pair = teamver.parse(b.get("server_version") if code == 426 else (headers or {}).get("x-watchdog-server-version"))
        if pair is None:
            return out("down", _NOT_OURS)
        return out("ok", release=pair[1], own=pair[1]) if pair[1] else out("none")
    return out("down", _http_why(code, b))


# ── 견주기 ────────────────────────────────────────────────────────────

def _fetch(src, timeout):
    """`(rc, 표준오류)` — `--quiet` 면 거절 줄이 안 나온다. 글을 읽으므로 말과 꼴을 못 박는다."""
    import updateinfo
    rc, _out, err = updateinfo._git(src, "-c", "fetch.output=full", "fetch", "--tags", "origin", timeout=timeout,
                                    env={"LC_ALL": "C"})
    return rc, err


def _public_commit(src, n, timeout):
    """공개 저장소의 r<n> 커밋 — 주석 태그면 `^{}` 줄이다. 모르면 ""."""
    ref = f"refs/tags/r{n}"
    rc, out, _why = installjoin._git(src, "ls-remote", "--tags", "origin", ref, ref + "^{}", timeout=timeout)
    got = dict(reversed(ln.split("\t", 1)) for ln in out.splitlines() if "\t" in ln) if rc == 0 else {}
    sha = got.get(ref + "^{}") or got.get(ref) or ""
    return sha if _SHA_RE.fullmatch(sha) else ""


def probe(src, n, commit, timeout=FETCH_TIMEOUT_S):
    """클론에 태그를 받고 r<n> 을 받을 수 있나 본다 → `{"take": ok|down|missing|mismatch, "take_error", "public_commit"}`.
    `commit` 은 서버가 말한 커밋이고 모르면 "". 클론의 HEAD 는 건드리지 않는다."""
    def out(take, why="", public=""):
        return {"take": take, "take_error": why, "public_commit": public}
    rc, err = _fetch(src, timeout)
    clobbered = _REJECT_RE.findall(err)
    sha = installjoin._commit(src, f"refs/tags/r{n}")
    if f"r{n}" in clobbered:
        public = _public_commit(src, n, timeout)
        # 같은 커밋에 태그만 다시 단 것은 바뀐 코드가 아니다
        if not (public and public == sha and commit in ("", sha)):
            return out("mismatch", public=public)
    elif rc and not (rc == 1 and clobbered and not re.search(r"^(fatal|error):", err, re.M)):
        return out("down", _git_why(err))
    if not sha:
        return out("missing")
    if commit and sha != commit:
        return out("mismatch", public=sha)
    return out("ok")


def fetch_only(src, timeout=FETCH_TIMEOUT_S):
    """받을 것이 없을 때 — 업데이트 기록이 읽을 태그만 받는다. 실패는 말하지 않는다(받을 것이 없으니 할 일도 없다)."""
    _fetch(src, timeout)


# ── 옮기기 ────────────────────────────────────────────────────────────

def take(src, n, commit):
    """클론을 발행 r<n> 에 세운다(떨어진 HEAD) → 옮겼나. 태그는 이미 받아 둔 것이다(`probe`). `commit` 이 있으면 태그가 그 커밋이어야
    한다(`Mismatch`). 옮긴 뒤가 어긋나면 옮기기 전 자리로 되돌리고 `installjoin.Fail` 을 낸다."""
    import release                                  # 옮긴 뒤에 쓴다
    ref = f"refs/tags/r{n}"
    sha = installjoin._commit(src, ref)
    head = installjoin._commit(src, "HEAD")
    if sha and sha == head and commit in ("", sha):
        return False
    installjoin._refuse_dirty(src)
    if not sha:
        raise installjoin.Fail(f"클론에 r{n} 태그가 없다({src}) — 망을 확인하고 {installjoin.AGAIN}")
    if commit and sha != commit:
        raise Mismatch(_mismatch_text(n, sha, commit))
    rc, branch, _why = installjoin._git(src, "symbolic-ref", "--quiet", "--short", "HEAD")
    branch = branch if rc == 0 else ""
    rc, _out, why = installjoin._git(src, "checkout", "--detach", ref)
    now, got = installjoin._commit(src, "HEAD"), release.number(src)
    if rc or now != sha or got != n:
        why = why if rc else f"HEAD 가 {now[:12] or '없다'}" if now != sha else f"release.json 의 번호가 r{got} 이다"
        back = installjoin._go_back(src, branch, head)
        raise installjoin.Fail(f"클론을 r{n} 으로 옮기지 못했다({why}) — {back}. 고친 뒤 {installjoin.AGAIN}")
    return True


def _mismatch_text(n, public, commit):
    return (f"팀 버전 r{n} 을 받지 않는다 — 공개 저장소의 r{n} 이 팀 서버가 알려 준 커밋과 다르다"
            f"(공개 저장소 {public[:12] or '모름'}, 팀 서버 {commit[:12] or '모름'}). 팀 관리자에게 알린다")


# ── bin/install --update ──────────────────────────────────────────────

def _look(src, installed, dry):
    """이번 확인의 값(`updateinfo.read_check` 꼴). 보통은 화면과 같은 확인을 돌려 저장까지 한다. dry-run 이거나, 배포 사본이 깨져 갈래를
    못 정하거나, 기록된 클론이 이 클론이 아니면 저장하지 않고 이 자리에서 잰다."""
    import updateinfo
    if not dry and os.path.realpath(updateinfo.install_src() or os.devnull) == os.path.realpath(src):
        got = updateinfo.check_now(wait=True)
        if got is not None and got["channel"] == updateinfo.TEAM:
            return got
    return updateinfo.team_look(updateinfo.read_check(), src, installed, record=not dry, fetch=not dry)


def _cannot(n, team):
    """더 높은 팀 버전을 못 받는 까닭 → 예외. 받을 수 있거나 아직 안 견줬으면(dry-run) None."""
    if team["take"] == "down":
        return installjoin.Fail(f"팀 버전 r{n} 을 아직 받을 수 없다 — {team['take_error']}. 고친 뒤 {installjoin.AGAIN}")
    if team["take"] == "missing":
        return installjoin.Fail(f"팀 버전 r{n} 을 받을 수 없다 — 공개 저장소에 그 발행이 없다. 팀 관리자에게 알린다")
    if team["take"] == "mismatch":
        return Mismatch(_mismatch_text(n, team["public_commit"], team["commit"]))
    return None


def update(src, installed, dry=False):
    """손 명령의 팀 길 — 클론을 받을 버전에 세운다 → `(번호, 옮겼나)`. 멈추면 `installjoin.Fail`.
    팀 버전을 몰라도 깔린 버전으로 이어 간다: 이 명령은 멈춘 관제소를 되살리는 길이기도 하다."""
    import release
    import teamapi
    say = installjoin._say
    got = _look(src, installed, dry)
    team, latest = got["team"], got["latest"]
    if team["server"] == "token":
        raise installjoin.Fail(f"팀 연결이 끊겼다 — 포털에서 설치 명령을 새로 받는다: {teamapi.portal_url('/install')}")
    if team["server"] == "down":
        say(f"팀 서버에 닿지 못했다 — {team['server_error']}")
    clone_n = release.number(src)
    if latest is None:
        say("팀 버전을 모른다 — 깔린 버전 그대로 이어 간다")
    else:
        say(f"팀 버전 r{latest}, 이 관제소 r{installed}" + ("(마지막으로 안 값)" if team["server"] == "down" else ""))
    if not os.path.exists(os.path.join(src, ".git")):
        say(f"{src} 는 git 클론이 아니라 버전을 맞추지 않는다(지금 r{clone_n})")
        return clone_n, False
    if latest is not None and latest > installed:
        why = _cannot(latest, team)
        if why is not None:
            raise why
    n = max(latest or 0, installed) or clone_n
    if latest is not None and latest < installed:
        say(f"깔려 있는 r{installed} 이 팀 버전보다 새것이라 지킨다")
    want = team["commit"] if n == latest else ""
    if clone_n == n and (not want or installjoin._commit(src, "HEAD") == want):
        say(f"클론이 이미 r{n} 이다")
        return n, False
    if dry:
        installjoin._plan(f"클론을 r{n} 으로 옮기고 설치를 다시 시작한다(지금 r{clone_n})")
        return n, False
    moved = take(src, n, want)
    if moved:
        say(f"클론을 r{n} 으로 옮겼다(전: r{clone_n})")
    return n, moved


def main(argv=None):
    p = argparse.ArgumentParser(prog="teamtake", description="bin/install --update 의 팀 버전 맞추기")
    s = p.add_subparsers(dest="cmd", required=True).add_parser("update")
    s.add_argument("--src", required=True)
    s.add_argument("--installed", type=int, required=True)
    s.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    out = installjoin._result_fd()
    try:
        n, moved = update(os.path.abspath(a.src), a.installed, a.dry_run)
    except installjoin.Fail as e:
        print(f"실패: {e}", file=sys.stderr)
        return e.rc
    except Exception as e:  # noqa: BLE001 — 부르는 쪽(bash)이 읽는 것은 마지막 줄 하나다
        print(f"실패: 팀 버전 맞추기가 넘어졌다({type(e).__name__}: {installjoin.hide(e)})", file=sys.stderr)
        return 1
    if out is not None:
        os.write(out, f"{n}\t{int(moved)}\n".encode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
