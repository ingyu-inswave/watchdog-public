"""토큰 없이 콘솔을 부르던 자리가 문이 켜진 콘솔에서도 되는가(이슈 #20757 설계 6절). 콘솔은 `test_door_gate` 의 진짜 소켓이고, 셸 스크립트는 진짜 curl 로
돈다. 배포 확인과 설치 확인은 그 파일의 울타리를 떼어 돌린다."""
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

import pytest

import config
import console_move
import issue_file
import issue_file_view
import issues
import project_file
import prompt_pieces
import seat
import tracker

from test_door_gate import FILE_TOKEN, _db, door, stand  # noqa: F401
from test_door_cli import run

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = {n: open(os.path.join(ROOT, "bin", n), encoding="utf-8").read() for n in ("deploy-console", "install")}
needs_curl = pytest.mark.skipif(not shutil.which("curl"), reason="curl 이 필요하다")


def _block(src, name):
    lines = SRC[src].splitlines()
    begin = [i for i, s in enumerate(lines) if s.strip().startswith(f"# >>> {name}")]
    end = [i for i, s in enumerate(lines) if s.strip().startswith(f"# <<< {name}")]
    assert len(begin) == 1 and len(end) == 1, name
    return "\n".join(lines[begin[0] + 1:end[0]])


def _sh(body, tmp_path, door, **env):
    e = {k: v for k, v in os.environ.items() if k not in ("WATCHDOG_TOKEN", "WATCHDOG_OPS")}
    e.update(no_proxy="127.0.0.1", WATCHDOG_TOKEN_FILE=str(door.token_path), WATCHDOG_TRACKER_DB=tracker.DB_PATH, TMPDIR=str(tmp_path), **env)
    return subprocess.run(["bash", "-c", "set -euo pipefail\n" + body], cwd=ROOT, env=e, capture_output=True, text=True, timeout=90)


# ── 발사문의 첨부와 브리프 줄 ────────────────────────────────────────────────

def _lines(text):
    return [s for s in prompt_pieces.fill_machine(text).splitlines() if "watchdog fetch" in s]


@needs_curl
def test_발사문의_첨부_줄은_문이_켜져도_받는다(door, tmp_path):
    conn = tracker.connect()
    iid = tracker.create(conn, "첨부 이슈", size="M")
    fid = issue_file.save(conn, iid, "-it's a.log", b"attached-bytes")
    block = issue_file_view.prompt_block(iid, tracker.files_for(conn, iid))
    conn.close()
    assert "curl" not in block and f"watchdog fetch '/issues/{iid}/file/{fid}'" in prompt_pieces.fill_machine(block)
    line = _lines(block)[0].split(" → ", 1)[1]
    out = tmp_path / "got"
    out.mkdir()
    r = _sh(f"cd {out}\n{line}", tmp_path, door, WATCHDOG_OPS=door.live.base)
    assert r.returncode == 0, r.stderr
    assert (out / "-it's a.log").read_bytes() == b"attached-bytes"


def test_프로젝트_첨부와_브리프_줄도_fetch_다():
    rows = [{"id": 3, "name": "o'neil.txt", "bytes": 12}]
    block = prompt_pieces.fill_machine(project_file.prompt_block("pj", rows))
    assert "/watchdog fetch '/projects/pj/file/3' --out 'o'\\''neil.txt'" in block and "curl" not in block
    text = issues._one_project_block({"key": "pj", "brief": "첫 줄", "name": "프로젝트", "id": 1}, [], [], [])
    got = "".join(text) if isinstance(text, (list, tuple)) else text
    assert "/watchdog fetch '/projects/pj/brief'" in prompt_pieces.fill_machine(got)


# ── 파이썬 확인 ────────────────────────────────────────────────────────────

def test_관제소_옮기기의_확인이_문을_지난다(door, monkeypatch):
    monkeypatch.setattr(config, "OPS_SVC_BASE", door.live.base)
    assert [s["path"] for s in seat.smoke({"sec": 0})["screens"]] == list(seat.SMOKE)

    class Self:
        def pause(self):
            raise console_move.Stop("멈춤")

    console_move.Trip.open(Self(), door.live.base)


def test_토큰_없이는_그_확인이_진다(door):
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(door.live.base + seat.SMOKE[0], timeout=10)
    assert e.value.code == 401


def test_회의록_올리기가_머리에도_토큰을_싣는다(door, monkeypatch):
    sys.path.insert(0, os.path.join(ROOT, "plugins", "meetings"))
    try:
        from spk import audio_ingest as ai
    finally:
        sys.path.remove(os.path.join(ROOT, "plugins", "meetings"))
    iid = _db(lambda c: tracker.create(c, "올리기", size="M"))
    monkeypatch.setattr(ai, "CONSOLE", door.live.base)
    monkeypatch.setattr(ai, "TOKEN_FILE", str(door.token_path))
    status, url = ai._post(f"/issues/{iid}/log", text="회의록")          # 문이 막으면 HTTPError(401) 다
    assert status == 200 and f"/issues/{iid}" in url


@needs_curl
def test_받아쓴_글_올리기가_문을_지난다(door, tmp_path):
    home = tmp_path / "home"
    (home / "stt-inbox").mkdir(parents=True)
    (home / "stt-inbox" / "가.txt").write_text("글", encoding="utf-8")
    (home / "token").write_text(FILE_TOKEN, encoding="utf-8")
    e = {k: v for k, v in os.environ.items() if k not in ("WATCHDOG_TOKEN", "WATCHDOG_OPS")}
    e.update(HOME=str(home), WATCHDOG_HOME=str(home), WATCHDOG_OPS=door.live.base, no_proxy="127.0.0.1")
    r = subprocess.run(["bash", os.path.join(ROOT, "plugins", "meetings", "bin", "stt-ingest")], env=e, capture_output=True, text=True, timeout=90)
    log = (home / "stt-ingest.log").read_text(encoding="utf-8")
    assert r.returncode == 0 and "업로드(utf-8): 가" in log, log          # 문이 막으면 「업로드 실패 HTTP 401」 이다


# ── 배포 확인 ──────────────────────────────────────────────────────────────

def _reach(base, door_header=True):
    head = 'door_dir="" door_auth=()\n' + (_block("deploy-console", "door-header") if door_header else "")
    return (head + f"\nbase={base}\ntmp_body=\"$(mktemp)\"\nDEPLOY_UP_TRIES=1\n" + _block("deploy-console", "reach-gate")
            + '\necho "PASSED"\nstat -c "%a" "$door_dir/hdr" 2>/dev/null || echo nohdr\necho "${#door_auth[@]}"\n'
            + 'python3 -c "import sys; print(open(sys.argv[1]).read().startswith(\'X-Watchdog-Token: \'))" "$door_dir/hdr" 2>/dev/null || true')


@needs_curl
def test_배포_확인은_문이_켜져도_지난다(door, tmp_path):
    r = _sh(_reach(door.live.base), tmp_path, door)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["PASSED", "600", "2", "True"] and FILE_TOKEN not in r.stdout + r.stderr


@needs_curl
def test_토큰_머리가_없으면_배포_확인이_401_로_진다(door, tmp_path):
    r = _sh(_reach(door.live.base, door_header=False), tmp_path, door)
    assert r.returncode == 1 and "/infra/check 가 401" in r.stderr


@needs_curl
def test_토큰_파일이_없으면_확인은_지금과_같다(stand, tmp_path):
    stand.token_path = tmp_path / "no-such-token"
    r = _sh(_reach(stand.live.base), tmp_path, stand)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["PASSED", "600", "0", "False"]


def test_머리_파일은_어느_길로_끝나도_지워진다(door, tmp_path):
    body = ('tmp_body="$(mktemp)"; DST=/nowhere; deploy_pending=/nowhere/p; rb_mark=$deploy_pending; base=x; SERVICES=()\n'
            + 'door_dir="" door_auth=()\n' + _block("deploy-console", "rollback") + "\n" + _block("deploy-console", "door-header")
            + '\necho "$door_dir"\n[ -s "$door_dir/hdr" ]\nexit 1\n')
    r = _sh(body, tmp_path, door)
    made = r.stdout.strip()
    assert r.returncode == 1 and made and not os.path.exists(made), r.stderr


def test_콘솔_화면을_부르는_확인_curl_은_머리를_싣고_평문_주소에는_안_싣는다():
    joined = SRC["deploy-console"].replace("\\\n", "")
    calls = [s for s in joined.splitlines() if "curl -s -o" in s and not s.lstrip().startswith("#")]
    screens = [s for s in calls if "$base" in s]
    assert len(screens) == 5 and all("door_auth" in s for s in screens), screens
    assert not [s for s in calls if ("$plain" in s or "$preview_port" in s) and "door_auth" in s]


# ── 설치 확인 ──────────────────────────────────────────────────────────────

@needs_curl
def test_설치_확인은_문이_켜져도_지난다(door, tmp_path):
    body = (f'WD=/bin/false; TOKEN={door.token_path}; DOOR_DIR=""; base={door.live.base}; code=""; WD_SFX=""; INSTALL_UP_SEC=10\n'
            'say() { echo "$*"; }; die() { echo "실패: $*" >&2; exit 1; }\n' + _block("install", "door-check")
            + '\necho "$DOOR_DIR"; stat -c %a "$DOOR_DIR/hdr"\n')
    r = _sh(body, tmp_path, door)
    assert r.returncode == 0, r.stderr
    assert "200" in r.stdout and r.stdout.split()[-1] == "600" and FILE_TOKEN not in r.stdout + r.stderr


def test_설치의_EXIT_트랩이_머리_파일을_지운다(tmp_path):
    made = tmp_path / "d"
    made.mkdir()
    (made / "hdr").write_text("x")
    body = (f'LOG="" LOG_LIVE=0 DOOR_DIR={made}\n' + _block("install", "on-exit") + "\nexit 3\n")
    r = subprocess.run(["bash", "-c", body], capture_output=True, text=True)
    assert r.returncode == 3 and not made.exists(), r.stderr


# ── 캡처 ───────────────────────────────────────────────────────────────────

def test_캡처가_심는_통과_쿠키로_문이_열린다(door, monkeypatch):
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("capture_cli_door", os.path.join(ROOT, "diff-report", "capture"))
    cap = importlib.util.module_from_spec(importlib.util.spec_from_loader("capture_cli_door", loader))
    loader.exec_module(cap)
    monkeypatch.setattr(config, "OPS_SVC_BASE", door.live.base)
    monkeypatch.setattr(config, "own_console", lambda url: True)
    got = cap.door_cookie(door.live.base + "/issues")
    assert door.get("/issues").code == 401
    assert door.get("/issues", cookie=f"{got['name']}={got['value']}").code == 200
