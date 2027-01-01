"""팀 설치 되돌리기 `bin/uninstall`(이슈 #20107) — 임시 HOME 에 `bin/install` 로 깔고 실제로 걷는다.

하네스(가짜 claude·systemctl, 흉내 웹훅·관제소)는 `test_install.py` 의 것을 쓴다. 가짜 둘에 되돌리기가 부르는
동사(claude `plugin uninstall`·`plugin marketplace remove`, systemctl `stop`·`disable`)만 더한다.
"""
import json
import os
import socket
import stat
import subprocess
import sys
import threading

import pytest
import termhold
import termpeer
from test_install import (BASIC, DEPLOY_NAME, FAKE_CLAUDE, FAKE_SYSTEMCTL_LIVE, HERE, World, _snapshot,  # noqa: F401
                          stub)

UNINSTALL = os.path.join(HERE, "bin", "uninstall")

FAKE_CLAUDE_UN = FAKE_CLAUDE.replace('''else:
    sys.exit(3)''', '''elif args[:2] in (["plugin", "uninstall"], ["plugin", "remove"]):
    save(pl, [p for p in load(pl) if p.get("id") != args[2]])
elif args[:3] in (["plugin", "marketplace", "remove"], ["plugin", "marketplace", "rm"]):
    save(mk, [m for m in load(mk) if m.get("name") != args[3]])
else:
    sys.exit(3)''')
assert FAKE_CLAUDE_UN != FAKE_CLAUDE

FAKE_SYSTEMCTL_UN = FAKE_SYSTEMCTL_LIVE.replace('''  *) echo "모르는 동사''', '''  stop) rm -f "$st/$1.active" ;;
  disable) rm -f "$st/$1.enabled" ;;
  *) echo "모르는 동사''')
assert FAKE_SYSTEMCTL_UN != FAKE_SYSTEMCTL_LIVE


# `is-active` 가 낱말을 답하는 꼴 — DB 문과 다리의 임시 유닛은 낱말로 산 것을 가린다.
FAKE_SYSTEMCTL_DOOR = FAKE_SYSTEMCTL_UN.replace(
    '''[ -e "$st/$1.active" ] || exit 3 ;;''',
    '''if [ -e "$st/$1.active" ]; then cat "$st/$1.active" | grep . || echo active; else echo inactive; exit 3; fi ;;''')
assert FAKE_SYSTEMCTL_DOOR != FAKE_SYSTEMCTL_UN


def _world(tmp_path, stub, systemctl=None):
    w = World(tmp_path, stub, **({"systemctl": systemctl} if systemctl else {}))
    fake = tmp_path / "fakebin" / "claude"
    fake.write_text(FAKE_CLAUDE_UN, encoding="utf-8")
    fake.chmod(0o755)
    return w


def _un(w, *args, stdin="", env=None):
    return w.run(*args, stdin=stdin, env=env, install=UNINSTALL)


def _un_ok(w, *args, **kw):
    r = _un(w, *args, **kw)
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def _state(w, name):
    p = w.state / name
    return json.loads(p.read_text()) if p.exists() else []


def _kept_data(w):
    wd = w.home / ".watchdog"
    for name in ("token", "site.toml", "discord-webhook", "tracker.db"):
        assert (wd / name).exists(), name
    assert not (wd / "install.json").exists() and not (wd / ".site.installed").exists()


# ── 왕복 ─────────────────────────────────────────────────────────────

def test_uninstall_with_systemd_round_trip(tmp_path, stub):
    """systemd 로 깐 자리 — 유닛을 멈추고 끄고 지우고, 심링크·플러그인·마켓·배포 사본을 걷고, 데이터는 남긴다.
    두 번째는 「이미 없다」만, 다시 설치하면 남긴 데이터로 선다."""
    w = _world(tmp_path, stub, FAKE_SYSTEMCTL_UN)
    env = w.env(WATCHDOG_OPS=stub)
    w.run_ok("--name", "시험", "--webhook-file", str(w.hook_file), stdin="y\n", env=env)
    unit_dir = w.home / ".config" / "systemd" / "user"
    ours = sorted(p.name for p in unit_dir.iterdir() if p.is_file())
    assert "console.service" in ours and any(n.endswith(".timer") for n in ours)
    other = unit_dir / "other.service"                       # 남의 유닛 — 홈 경로가 들어도 배포 자리가 아니면 그대로
    other.write_text(f"[Service]\nExecStart={w.home}/bin/other\n", encoding="utf-8")
    # 켠 플러그인이 까는 .path 짝(meetings 의 stt-ingest.path 꼴) — 본문에 배포 자리가 없어도 같은 이름 service 를 따라 걷힌다
    (unit_dir / "ingest.service").write_text(f"[Service]\nExecStart=/usr/bin/python3 %h/{DEPLOY_NAME}/x.py\n",
                                             encoding="utf-8")
    (unit_dir / "ingest.path").write_text("[Path]\nPathChanged=%h/inbox\nUnit=ingest.service\n", encoding="utf-8")
    assert (w.state / "units" / "console.service.active").exists()
    n_calls = len(w.log("systemctl.log"))

    r = _un_ok(w, stdin="\n", env=env)                        # 데이터 질문에 Enter — 남긴다
    out = r.stdout
    assert sorted(p.name for p in unit_dir.iterdir() if p.is_file()) == ["other.service"]
    assert not list(unit_dir.glob("*.wants/*")), "끈 유닛의 wants 링크가 남았다"
    calls = w.log("systemctl.log")[n_calls:]
    assert "--user stop console.service" in calls and "--user disable console.service" in calls
    assert any(c.startswith("--user disable ") and c.endswith(".timer") for c in calls)
    assert "걷었다 ingest.path" in out
    assert calls[-1] == "--user daemon-reload"
    assert not list((w.state / "units").glob("*.active")), "멈추지 않은 유닛이 있다"
    link = w.home / ".local" / "bin" / "watchdog"
    assert not os.path.lexists(link)
    assert _state(w, "plugins.json") == [] and _state(w, "marketplaces.json") == []
    assert not w.dst.exists()
    _kept_data(w)
    assert "남겼다" in out and "되돌리기 끝" in out

    # 두 번째 — 바꿀 것이 없다
    snap = _snapshot(w.home, skip=None)
    n_calls = len(w.log("systemctl.log"))
    r = _un_ok(w, stdin="\n", env=env)
    assert _snapshot(w.home, skip=None) == snap
    assert w.log("systemctl.log")[n_calls:] == []
    assert r.stdout.count("이미 없다") >= 3, r.stdout

    # 다시 설치 — 남긴 토큰·설정으로 선다
    token = (w.home / ".watchdog" / "token").read_text()
    w.run_ok("--name", "시험", "--webhook-file", str(w.hook_file), stdin="y\n", env=env)
    assert (w.home / ".watchdog" / "token").read_text() == token
    assert (unit_dir / "console.service").exists() and os.path.islink(link)


@pytest.fixture
def plain(tmp_path, stub):
    """--no-systemd --yes 로 깐 HOME."""
    w = _world(tmp_path, stub)
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    assert w.dst.exists() and _state(w, "marketplaces.json")
    return w


def test_uninstall_yes_keeps_data_without_asking(plain):
    w = plain
    r = _un_ok(w, "--no-systemd", "--yes")
    assert "지울까요" not in r.stdout and "--yes 는 데이터를 지우지 않는다" in r.stdout
    assert not w.dst.exists() and not os.path.lexists(w.home / ".local" / "bin" / "watchdog")
    _kept_data(w)
    assert stat.S_IMODE(os.stat(w.home / ".watchdog").st_mode) == 0o700
    assert w.log("systemctl.log") == [], "--no-systemd 인데 systemctl 을 불렀다"


def test_uninstall_answer_yes_removes_data(plain):
    w = plain
    r = _un_ok(w, "--no-systemd", stdin="y\n")
    assert "되돌릴 수 없다" in r.stdout
    assert not (w.home / ".watchdog").exists() and not w.dst.exists()


def test_uninstall_dry_run_changes_nothing(plain):
    w = plain
    before = _snapshot(w.home, skip=None)
    n_claude = len(w.log("claude.log"))
    r = _un_ok(w, "--dry-run", "--no-systemd")
    assert _snapshot(w.home, skip=None) == before
    assert not any(c.startswith(("plugin uninstall", "plugin marketplace remove"))
                   for c in w.log("claude.log")[n_claude:])
    for s in ("(dry-run)", "통째로 지운다", "마켓 watchdog", "지울지 묻는다", "아무것도 바꾸지 않았다"):
        assert s in r.stdout, s


def test_uninstall_leaves_what_points_elsewhere(plain):
    """심링크·마켓이 다른 자리를 가리키면 손대지 않는다(배포 사본은 걷는다)."""
    w = plain
    link = w.home / ".local" / "bin" / "watchdog"
    link.unlink()
    link.symlink_to("/opt/elsewhere/bin/watchdog")
    mk = [{"name": "watchdog", "source": "directory", "path": "/opt/elsewhere"}]
    (w.state / "marketplaces.json").write_text(json.dumps(mk))
    r = _un_ok(w, "--no-systemd", "--yes")
    assert os.readlink(link) == "/opt/elsewhere/bin/watchdog"
    assert _state(w, "marketplaces.json") == mk and _state(w, "plugins.json")
    assert not w.dst.exists()
    assert r.stdout.count("가리킨다 — 지우지 않는다") == 2


def test_uninstall_leaves_everything_without_deploy_marker(plain):
    """배포 자리에 배포 사본 표식이 없으면 그 자리를 믿지 않는다 — 심링크·플러그인·배포 사본 모두 그대로."""
    w = plain
    (w.dst / "console.py").unlink()
    before = _snapshot(w.home, skip=None)
    mk, pl = _state(w, "marketplaces.json"), _state(w, "plugins.json")
    r = _un_ok(w, "--no-systemd", "--yes")
    snap = _snapshot(w.home, skip=None)
    gone = sorted(set(before) - set(snap))
    assert gone == [".watchdog/.site.installed", ".watchdog/install.json"], gone   # 설치 기록만 걷힌다
    assert _state(w, "marketplaces.json") == mk and _state(w, "plugins.json") == pl
    assert "표식" in r.stdout and r.stdout.count("건너뜀(1 확인)") == 3


def test_uninstall_refuses_broken_site_toml(plain):
    """깨진 사이트 설정은 사용자 머신인지 가릴 수 없다 — install 처럼 아무것도 바꾸기 전에 멈춘다."""
    w = plain
    site = w.home / ".watchdog" / "site.toml"
    site.write_text(site.read_text(encoding="utf-8") + "\n[paths\ncli_bin = \"x\"\n", encoding="utf-8")
    before = _snapshot(w.home, skip=None)
    n = len(w.log("claude.log"))
    r = _un(w, "--no-systemd", "--yes")
    assert r.returncode != 0 and "사이트 설정을 못 읽었다" in r.stderr
    assert _snapshot(w.home, skip=None) == before and len(w.log("claude.log")) == n


def test_uninstall_symlink_to_clone_without_site_touches_nothing(tmp_path, stub):
    """site.toml 이 없고 심링크가 클론(git 저장소)을 가리키면 — 소유자 머신 꼴 — 유닛도 심링크도 건드리지 않는다."""
    w = _world(tmp_path, stub, FAKE_SYSTEMCTL_UN)
    clone = w.home / "clone"
    (clone / "bin").mkdir(parents=True)
    (clone / ".git").mkdir()
    (clone / "console.py").write_text("")
    for n in ("units", "watchdog"):
        (clone / "bin" / n).write_text("#!/bin/sh\n")
        (clone / "bin" / n).chmod(0o755)
    link = w.home / ".local" / "bin" / "watchdog"
    link.parent.mkdir(parents=True)
    link.symlink_to(clone / "bin" / "watchdog")
    unit_dir = w.home / ".config" / "systemd" / "user"
    unit_dir.mkdir(parents=True)
    (unit_dir / "backup.service").write_text("[Service]\nExecStart=/usr/bin/python3 %h/clone/backup.py\n")
    (unit_dir / "backup.timer").write_text("[Timer]\nOnCalendar=daily\n")
    before = _snapshot(w.home, skip=None)
    r = _un_ok(w, "--yes")
    assert _snapshot(w.home, skip=None) == before, r.stdout
    assert not any(c.startswith(("--user stop", "--user disable")) for c in w.log("systemctl.log"))
    assert w.log("claude.log") == []


def test_uninstall_no_systemd_keeps_deploy_while_units_remain(tmp_path, stub):
    """--no-systemd 인데 배포 자리를 가리키는 유닛이 남았으면 배포 사본을 지우지 않는다 — timer 가 없는 파일을 부르게 된다."""
    w = _world(tmp_path, stub)
    w.run_ok(*BASIC, "--webhook-file", str(w.hook_file))
    unit_dir = w.home / ".config" / "systemd" / "user"
    unit_dir.mkdir(parents=True)
    (unit_dir / "batch.service").write_text(f"[Service]\nExecStart=/usr/bin/python3 %h/{DEPLOY_NAME}/batch.py\n")
    r = _un_ok(w, "--no-systemd", "--yes")
    assert w.dst.exists() and (unit_dir / "batch.service").exists()
    assert "유닛 1개가 남았다" in r.stdout and "유닛이 남았다 — --no-systemd 없이" in r.stdout


def test_uninstall_refuses_on_user_machine(tmp_path, stub):
    w = _world(tmp_path, stub)
    wd = w.home / ".watchdog"
    wd.mkdir(mode=0o700)
    (wd / "site.toml").write_text('[paths]\ndeploy_dir = "~/wd"\ncli_bin = "~/wd/bin"\n', encoding="utf-8")
    (w.home / "wd").mkdir()
    before = _snapshot(w.home, skip=None)
    r = _un(w, "--yes")
    assert r.returncode != 0 and "사용자 머신" in r.stderr
    assert _snapshot(w.home, skip=None) == before and w.log("claude.log") == []


def test_uninstall_refuses_deploy_dir_overlapping_home(tmp_path, stub):
    """deploy_dir 가 홈 자체면 배포 사본도, 홈 경로가 든 유닛도, 홈의 bin/watchdog 를 가리키는 심링크도 건드리지 않는다."""
    w = _world(tmp_path, stub, FAKE_SYSTEMCTL_UN)
    wd = w.home / ".watchdog"
    wd.mkdir(mode=0o700)
    (wd / "site.toml").write_text('[paths]\ndeploy_dir = "~"\n', encoding="utf-8")
    unit_dir = w.home / ".config" / "systemd" / "user"
    unit_dir.mkdir(parents=True)
    (unit_dir / "mine.service").write_text(f"[Service]\nExecStart={w.home}/x\n", encoding="utf-8")
    link = w.home / ".local" / "bin" / "watchdog"
    link.parent.mkdir(parents=True)
    link.symlink_to(w.home / "bin" / "watchdog")
    before = _snapshot(w.home, skip=None)
    r = _un_ok(w, "--yes")
    assert "지우지 않는다" in r.stdout
    assert _snapshot(w.home, skip=None) == before
    assert not any(c.startswith(("--user stop", "--user disable")) for c in w.log("systemctl.log"))


def test_uninstall_counts_unsent_team_rows_when_asking(plain):
    """팀 서버로 못 보낸 줄이 있으면 데이터를 지울지 물을 때 그 수를 보인다(보낸 줄은 세지 않는다)."""
    import sqlite3
    w = plain
    db = w.home / ".watchdog" / "tracker.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE IF NOT EXISTS sync_outbox (id INTEGER PRIMARY KEY, state TEXT NOT NULL)")
    c.executemany("INSERT INTO sync_outbox(state) VALUES (?)", [("pending",), ("held",), ("done",)])
    c.commit()
    c.close()
    r = _un_ok(w, "--no-systemd", stdin="\n")
    assert "못 보낸 줄 2개" in r.stdout, r.stdout
    _kept_data(w)


def test_uninstall_without_site_finds_deploy_by_symlink(plain):
    """site.toml 이 없어도 심링크가 가리키는 자리가 배포 사본(표식 있음, git 아님)이면 그대로 걷는다."""
    w = plain
    (w.home / ".watchdog" / "site.toml").unlink()
    r = _un_ok(w, "--no-systemd", "--yes")
    assert not w.dst.exists() and not os.path.lexists(w.home / ".local" / "bin" / "watchdog")
    assert _state(w, "marketplaces.json") == [] and _state(w, "plugins.json") == []
    assert "건너뜀(1 확인)" not in r.stdout


# ── DB 문과 다리의 임시 유닛(이슈 #20676) ─────────────────────────────

DOOR, LINK = "watchdog-dbdoor", "watchdog-link-loopback"


def _door_up(w, door="active", link="activating"):
    """띄운 표지와 산 유닛 둘을 놓고, 낱말을 답하는 가짜 systemctl 로 바꾼다. → 표지 자리."""
    fake = w.root / "fakebin" / "systemctl"
    fake.write_text(FAKE_SYSTEMCTL_DOOR, encoding="utf-8")
    fake.chmod(0o755)
    (w.state / "units").mkdir(parents=True, exist_ok=True)
    for name, word in ((DOOR, door), (LINK, link)):
        if word:
            (w.state / "units" / f"{name}.active").write_text(word + "\n", encoding="utf-8")
    mark = w.home / ".watchdog" / "run" / "units.json"
    mark.parent.mkdir(exist_ok=True)
    mark.write_text("{}", encoding="utf-8")
    return mark


def _stops(w):
    return [c for c in w.log("systemctl.log") if c.startswith("--user stop ")]


def test_uninstall_stops_door_and_link_units(plain):
    """다리를 먼저, 문을 나중에 멈추고 표지를 지운다. 되살리기를 되풀이하는 것(activating)도 산 것이다."""
    w = plain
    mark = _door_up(w)
    r = _un_ok(w, "--dry-run")
    assert f"(dry-run) DB 문과 다리를 멈춘다: {LINK} {DOOR}" in r.stdout
    assert _stops(w) == [] and mark.exists() and w.dst.exists()

    r = _un_ok(w, "--yes")
    assert _stops(w) == [f"--user stop {LINK}", f"--user stop {DOOR}"]
    assert f"걷었다 {LINK}" in r.stdout and f"걷었다 {DOOR}" in r.stdout
    assert not mark.exists() and not w.dst.exists()


def test_uninstall_skips_dead_door_units(plain):
    w = plain
    mark = _door_up(w, door="active", link="")
    _un_ok(w, "--yes")
    assert _stops(w) == [f"--user stop {DOOR}"] and not mark.exists()


def test_uninstall_without_door_mark_asks_nothing(plain):
    """띄운 적이 없으면 두 이름을 systemd 에 묻지도 않는다."""
    w = plain
    _door_up(w).unlink()
    _un_ok(w, "--yes")
    assert not [c for c in w.log("systemctl.log") if DOOR in c or LINK in c]


def test_uninstall_no_systemd_keeps_deploy_while_door_mark_remains(plain):
    """못 멈추는 자리에서 코드를 지우면 임시 유닛이 없는 파일을 끝없이 다시 띄운다."""
    w = plain
    mark = _door_up(w)
    r = _un_ok(w, "--no-systemd", "--yes")
    assert LINK in r.stdout and DOOR in r.stdout and "남았다" in r.stdout
    assert mark.exists() and w.dst.exists() and _stops(w) == []


# ── 터미널 셸의 임시 유닛(이슈 #20898) ─────────────────────────────

MINE, OTHER = "watchdog-term-0123456789ab", "watchdog-term-ba9876543210"


@pytest.fixture
def shells(plain):
    """산 지킴이 흉내 둘 — 하나는 이 관제소의 것, 하나는 다른 DB 로 뜬 사본 콘솔의 것. 소켓 이름은 진짜 `termdoor` 가 짓는다. → (세계, 환경)"""
    with termpeer.short_dir() as run:
        yield from _shells(plain, run)


def _shells(w, run):
    _door_up(w).unlink()
    env = w.env(XDG_RUNTIME_DIR=str(run))
    (run / "watchdog-term").mkdir()
    held = []
    for unit, home in ((MINE, w.home / ".watchdog"), (OTHER, run / "copy")):
        sock = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import termdoor; print(termdoor._sock('here'))", HERE],
                              env={**env, "WATCHDOG_HOME": str(home)}, capture_output=True, text=True, check=True).stdout.strip()
        assert os.path.dirname(sock) == str(run / "watchdog-term")
        s = socket.socket(socket.AF_UNIX)
        s.bind(sock)
        s.listen()
        held.append(s)
        threading.Thread(target=_answer, args=(s, unit.rsplit("-", 1)[1]), daemon=True).start()
        (w.state / "units" / f"{unit}.active").write_text("active\n", encoding="utf-8")
    yield w, env
    for s in held:
        s.shutdown(socket.SHUT_RDWR)
        s.close()


def _answer(s, run):
    while True:
        try:
            c, _a = s.accept()
        except OSError:
            return
        with c:
            c.recv(4096)
            c.sendall(termhold._frame({"meta": {"pc": "here", "run": run}}))


def test_uninstall_stops_its_own_terminal_shells(shells):
    """이름에 번호가 든 유닛이라 산 지킴이에 물어 찾는다. 사본 콘솔의 셸은 그대로 둔다."""
    w, env = shells
    r = _un_ok(w, "--dry-run", env=env)
    assert f"(dry-run) 터미널 셸을 멈춘다: {MINE}\n" in r.stdout and _stops(w) == [] and w.dst.exists()
    r = _un_ok(w, "--yes", env=env)
    assert _stops(w) == [f"--user stop {MINE}"] and f"걷었다 {MINE}" in r.stdout and OTHER not in r.stdout and not w.dst.exists()


def test_uninstall_refuses_to_ask_from_its_own_shell(shells, tmp_path):
    """그 셸 안에서는 콘솔을 멈추는 순간 창이 끊겨 데이터 물음에 답할 수 없다 — 아무것도 바꾸기 전에 거절한다. 남의 셸과 tmux 안은 그대로 간다."""
    w, env = shells
    cg = tmp_path / "cgroup"
    cg.write_text(f"0::/user.slice/app.slice/{MINE}.service\n", encoding="utf-8")
    env = {**env, "WD_CGROUP": str(cg)}
    env.pop("TMUX", None)
    r = _un(w, env=env)
    assert r.returncode == 1 and "관제소가 연 터미널 안이다" in r.stderr and _stops(w) == [] and w.dst.exists()
    _un_ok(w, "--dry-run", env=env)
    cg.write_text(cg.read_text(encoding="utf-8").replace(MINE, OTHER), encoding="utf-8")
    assert "관제소가 연 터미널 안이다" not in _un(w, env=env).stderr and not w.dst.exists()


def test_uninstall_from_its_own_shell_finishes_first(shells):
    """관제소의 「이 PC」 터미널 안에서 걷으면 셸을 닫는 순간 이 명령도 끊긴다 — 그때는 다른 것이 모두 걷혀 있어야 한다."""
    w, env = shells
    fake = w.home.parent / "fakebin" / "systemctl"
    text = fake.read_text(encoding="utf-8")
    hang = text.replace('  stop) rm -f "$st/$1.active" ;;', '''  stop) rm -f "$st/$1.active"
    case "$1" in watchdog-term-*) ls -d "%s" "%s" 2>/dev/null >"$st/left-at-stop"; kill -HUP "$PPID"; sleep 0.2 ;; esac ;;'''
                        % (w.dst, w.home / ".watchdog"))
    assert hang != text
    fake.write_text(hang, encoding="utf-8")
    r = _un(w, stdin="y\n", env=env)
    assert (w.state / "units" / "left-at-stop").exists(), r.stdout + r.stderr
    assert (w.state / "units" / "left-at-stop").read_text() == "" and not w.dst.exists() and not (w.home / ".watchdog").exists(), r.stdout + r.stderr
    assert r.stdout.index("되돌리기 끝") < r.stdout.index("터미널 셸을 닫는다") and _stops(w) == [f"--user stop {MINE}"]


def test_uninstall_failing_earlier_leaves_the_shells(shells):
    """앞에서 멎으면 셸은 그대로다 — 고치고 다시 돌릴 자리가 남는다."""
    w, env = shells
    fake = w.home.parent / "fakebin" / "claude"
    fake.write_text("#!/bin/sh\ncase \"$*\" in *uninstall*|*remove*) exit 1;; esac\nexec " + str(fake) + ".real \"$@\"\n", encoding="utf-8")
    fake.with_name("claude.real").write_text(FAKE_CLAUDE_UN, encoding="utf-8")
    fake.with_name("claude.real").chmod(0o755)
    r = _un(w, "--yes", env=env)
    assert r.returncode != 0 and "못" in r.stdout + r.stderr and _stops(w) == [] and w.dst.exists()


def test_uninstall_no_systemd_names_open_shells(shells):
    """지킴이는 되살아나지 않으니 배포 사본은 걷고, 남은 셸만 알린다."""
    w, env = shells
    r = _un_ok(w, "--no-systemd", "--yes", env=env)
    assert f"닫힌다: {MINE}\n" in r.stdout and OTHER not in r.stdout and _stops(w) == [] and not w.dst.exists()


def test_uninstall_skips_a_shell_without_a_unit(shells):
    """systemd 없이 떼어 띄운 지킴이나 막 끝난 것 — 없는 유닛을 멈추라고 하면 걷기가 거기서 멎는다."""
    w, env = shells
    (w.state / "units" / f"{MINE}.active").unlink()
    _un_ok(w, "--yes", env=env)
    assert _stops(w) == [] and not w.dst.exists()
