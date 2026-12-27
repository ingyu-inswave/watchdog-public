"""되살아난 옛 관제소가 스스로 물러난다(이슈 #20676 판 8, 설계서 11.4절).

관제소가 사본으로 다른 PC 에서 켜진 뒤 죽었던 PC 가 살아나면, 그 PC 의 `owner.json` 은 아직 제가 주인이라고 한다. 더 큰 번호를 아는 것은 작업자들이다.

- `at_boot()` — 관제소 PC 의 프로그램이 뜰 때(`owner.require`) 이번 부팅에서 한 번 작업자들에 묻는다. 작업자가 없으면(`run/links-want.json`) `stat` 한 번이다.
- `heard()` — 떠 있는데 다리가 `stale-gen` 을 들었다(`pclink.Link._keep`).

**번호만으로는 안 물러난다.** 이름이 다른 관제소의 번호는 우리와 상관없다. 물러나는 근거는 둘뿐이다.

1. 그 PC 의 `owner.json` 이 이 관제소의 이름과 더 큰 번호를 댄다(짝의 동사 `owner`).
2. 작업자가 우리 번호를 옛것이라 거절하고, **그 작업자에 지금 이어진 다리가 있고, 창구가 이 관제소의 이름을 두 번 이어 댄다.** 작업자가 받아 본 번호
   (`run/link-gen`)는 남의 관제소가 이름을 듣기 앞에 올려놓았을 수 있다. 그 다리는 이름을 듣자마자 놓으므로 `HOLD_SEC` 뒤에는 창구가 없다.

못 묻거나 답이 모자라면 뜬다 — 작업자가 다 꺼져 있다고 관제소가 안 뜨면 안 된다. 그때는 `heard()` 가 나중에 안다."""
import contextlib
import fcntl
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time

import homefiles
import owner
import wdhome

ASKED, WANT = "owner-asked.json", "links-want.json"
ASK_SEC = 5                 # 부팅에서 묻는 시간 모두. 콘솔의 첫 화면이 이만큼 늦는다
# 아무 데서도 말을 못 들었으면 이만큼 뒤에 뜨는 프로그램이 다시 묻는다 — 부팅 순간에는 망이 아직 안 섰을 수 있다. 못 들을 때마다 두 배로 늘린다: 작업자를
# 꺼 둔 관제소에서 뜨는 프로그램마다 `ASK_SEC` 를 기다리지 않게. 뒤늦게 켜진 작업자의 말은 다리가 듣는다(`heard`)
AGAIN_SEC, AGAIN_MAX_SEC = 60, 3600
WAIT_SEC = ASK_SEC + 2      # 먼저 묻는 프로그램의 답을 기다리는 시간
HOLD_SEC, HOLD_LONG_SEC = 2.5, 10       # 창구에 이름을 두 번 묻는 사이 · 떠 있을 때의 것
CALL_SEC = 20               # 떠 있을 때 부르기 하나의 시한
BOOT_ID = "/proc/sys/kernel/random/boot_id"
_KNOWN = re.compile(r"아는 번호는 (\d{1,9}) ")          # `pcagent.link_allowed` 의 까닭


def _at(name):
    return wdhome.path("run", name)


def _boot():
    try:
        with open(BOOT_ID, encoding="ascii") as f:
            return f.read().strip()
    except (OSError, ValueError):
        return ""


def _workers():
    """`[(이름, ssh 자리)]`. 파일이 없거나 못 읽으면 빈 목록이다."""
    try:
        with open(_at(WANT), encoding="utf-8") as f:
            return [(r["name"], r["target"]) for r in json.load(f) if isinstance(r["name"], str) and isinstance(r["target"], str)]
    except (OSError, ValueError, LookupError, TypeError):
        return []


def _missed(boot):
    """이번 부팅에서 잇따라 아무 말도 못 들은 횟수. 물은 적이 없으면 None, 들었으면 0."""
    try:
        with open(_at(ASKED), encoding="utf-8") as f:
            said = json.load(f)
        if said["boot"] != boot:
            return None
        return 0 if said.get("heard") is not False else max(int(said.get("misses") or 1), 1)
    except (OSError, ValueError, LookupError, TypeError, AttributeError):
        return None


def _asked(boot):
    n = _missed(boot)
    if not n:
        return n == 0
    try:
        return 0 <= time.time() - os.path.getmtime(_at(ASKED)) < min(AGAIN_SEC * 2 ** min(n - 1, 20), AGAIN_MAX_SEC)
    except OSError:
        return False


# ── 한 작업자에 묻기 ─────────────────────────────────────────────────────

def _call(link, words, sec):
    """짝의 동사 하나 → 답 사전. 못 들었으면 빈 사전."""
    try:
        p = subprocess.run(link.ssh_argv(words), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=max(sec, 0.1))
    except (OSError, subprocess.SubprocessError):
        return {}
    said = {}
    for ln in p.stdout.splitlines():        # 로그인 셸이 찍은 글이 앞에 올 수 있다
        with contextlib.suppress(ValueError):
            got = json.loads(ln)
            said = got if isinstance(got, dict) and "ok" in got else said
    return said


def _ours(link, name):
    """창구가 지금 이 관제소의 이름을 대나."""
    said = link._ask_name()
    return isinstance(said, owner.Owner) and not said.error and not said.here and said.owner == name


def look(name, target, until, gap):
    """그 PC 가 아는, 이 관제소의 더 큰 번호. 없거나 모르면 0, 그 PC 의 말을 한마디도 못 들었으면 None."""
    import config
    import pclink
    gen, mine = owner.mine()
    link = pclink.Link(name, target, key=config.PC_SSH_KEY, ssh=config.PC_SSH_BIN)

    def left():
        return until - time.monotonic()
    row = _call(link, ["owner"], left())
    if row.get("ok") is True and row.get("owner") == mine and type(row.get("gen")) is int and row["gen"] > gen:
        return row["gen"]
    spoke = bool(row)

    def stale():        # 빈 표준 입력이라 번호가 통하면 꼴에서 거절되고 아무것도 안 쓴다
        nonlocal spoke
        said = _call(link, ["code-conf", str(gen)], left())
        spoke = spoke or bool(said)
        got = _KNOWN.search(str(said.get("reason"))) if said.get("code") == "stale-gen" else None
        return int(got[1]) if got and int(got[1]) > gen else 0
    if left() <= gap or not stale() or not _ours(link, mine) or left() <= gap:
        return 0 if spoke else None
    time.sleep(gap)
    return stale() if _ours(link, mine) else 0


# ── 물러나기 ─────────────────────────────────────────────────────────────

def _self_unit():
    """이 프로세스가 도는 유닛의 이름, 모르면 빈 글."""
    try:
        with open("/proc/self/cgroup", encoding="utf-8") as f:
            return os.path.basename(f.read().strip().rsplit(":", 1)[-1])
    except (OSError, ValueError):
        return ""


def _units():
    """멈출 유닛의 이름들 — 관제소를 따라가는 핵심과 켠 플러그인의 유닛, 문과 다리. 남의 유닛을 안 건드리게 이름을 다 적은 표(`homefiles`)에서만 온다. 벌 이름이
    없는 딴 뿌리는 제 문과 다리만이다 — 핵심 이름은 기본 벌의 것이다."""
    import config
    import instances
    import pclink
    try:
        sides = homefiles.tables(config.enabled_plugin_dirs().values())[1]
    except (OSError, ValueError):               # 플러그인의 표를 못 읽어도 핵심은 멈춘다
        sides = homefiles.UNITS
    hub = sorted((u for u, side in sides.items() if side == "hub"), key=lambda u: (u == "console.service", u.endswith(".service")))
    core = [instances.unit_name(u, config.INSTANCE) for u in hub] if config.INSTANCE or wdhome.is_default() else []
    door, *links = pclink.units()
    return [*core, *(f"{u}.service" for u in (*links, door))]


def _stop(names):
    """시험이 가는 이음매. 끄기만 하면 `Restart=always` 인 콘솔과 다음 부팅의 타이머가 종료 코드 3 으로 뜨고 지기를 되풀이한다 — 켜짐도 푼다. 임시 유닛(문, 다리)은
    켜짐이 없어 거절되니 하나씩 한다."""
    import pclink
    for u in names:
        pclink._call(["systemctl", "--user", "disable", u])
    return pclink._call(["systemctl", "--user", "stop", "--no-block", *names])


def _tell(text):
    """시험이 가는 이음매. 주인을 내려놓은 뒤라 이 PC 의 DB 는 안 열린다. 못 보내도 물러난 것은 물러난 것이다."""
    import config
    import notify
    import plugin_registry
    plugin_registry.load_headless(("sinks",))
    notify.emit_detail("watch_fail", "이 PC 의 옛 관제소를 멈췄다", body=text, url=f"{config.OPS_SVC_BASE}/", prio=5, tags=["warning"], actions=[],
                       about="옛 관제소", gist=text)


def step_down(gen, name):
    """이 PC 는 이제 관제소가 아니다 → 이번에 내려놓았나. 주인 파일을 먼저 바꾼다 — 그 뒤로는 아무것도 다시 안 뜬다."""
    wdhome.own_in_test(owner.path())
    o, mine = owner.state(), owner.mine()[1]
    if not o.here:
        return False
    owner.write(False, gen, mine)
    text = f"{name} 이 번호 {gen} 의 관제소를 안다. 이 PC 의 번호는 {o.gen} 이라 콘솔, 타이머, DB 문, 다리를 멈췄다. 작업자로 쓰려면 이 PC 에서 console-move --join 을 친다"
    print(f"[ownerask] {text}", file=sys.stderr, flush=True)
    me, names, bad = _self_unit(), _units(), []

    def stop():
        got = _stop([u for u in names if u != me])
        if got and got[0]:
            bad.append(f" 못 멈춘 것이 있다: {got[2]}. 이 PC 에서 systemctl --user stop 으로 멈춘다")
            print(f"[ownerask]{bad[0]}", file=sys.stderr, flush=True)
    # 제 유닛은 맨 뒤다. 멈추라고 시키면 바로 죽어 알리지 못한다. 스스로 끝나기만 하면 `Restart=always` 가 되살린다
    for what, do in (("유닛을 멈추지", stop), ("알리지", lambda: _tell(text + "".join(bad))),
                     ("이 유닛을 멈추지", lambda: me in names and _stop([me]))):
        try:
            do()
        except Exception as e:  # noqa: BLE001
            print(f"[ownerask] {what} 못했다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    return True


def heard(name, target):
    """떠 있는 다리가 번호나 주인 때문에 거절당했다 → 물러났나. 물을 곳이 새 관제소 PC 하나뿐이면 `stale-gen` 이 아니라 `is-owner` 를 듣는다."""
    with _turn(0) as mine:
        if not mine:
            return False
        gen = look(name, target, time.monotonic() + 3 * CALL_SEC + HOLD_LONG_SEC, HOLD_LONG_SEC)
        return bool(gen) and step_down(gen, name)


@contextlib.contextmanager
def _turn(sec):
    """묻는 것은 한 번에 하나다 → 차례를 얻었나."""
    fd = os.open(wdhome.own_in_test(_at(ASKED + ".lock")), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        until, got = time.monotonic() + sec, False
        while not got:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                got = True
            except BlockingIOError:
                if time.monotonic() >= until:
                    break
                time.sleep(0.05)
        yield got
    finally:
        os.close(fd)


def _ask_all(workers):
    """→ `(번호, 이름, 말을 들은 곳이 있나)`. 하나가 대면 나머지를 안 기다린다."""
    said, until = queue.Queue(), time.monotonic() + ASK_SEC

    def one(name, target):
        try:
            said.put((look(name, target, until, HOLD_SEC), name))
        except Exception as e:  # noqa: BLE001 — 못 물은 것이다
            print(f"[ownerask] {name} 에 못 물었다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            said.put((None, name))
    for w in workers:
        threading.Thread(target=one, args=w, daemon=True).start()
    spoke = False
    for _ in workers:
        try:
            got = said.get(timeout=max(until - time.monotonic(), 0.01))
        except queue.Empty:
            break
        if got[0]:
            return *got, True
        spoke = spoke or got[0] is not None
    return 0, "", spoke


def at_boot():
    """이번 부팅에서 아직 안 물었으면 묻는다. 물러났으면 `owner.state().here` 가 거짓이 된다. 던지지 않는다."""
    if not os.path.exists(_at(WANT)):
        return
    try:
        boot = _boot()
        if not boot or _asked(boot) or not (workers := _workers()):
            return
        with _turn(WAIT_SEC) as mine:
            if not mine or _asked(boot) or not owner.state().here:
                return
            gen, name, spoke = _ask_all(workers)
            if gen:
                step_down(gen, name)
            import pclink
            pclink._write_json(_at(ASKED), {"boot": boot, "at": pclink._now(), "gen": gen, "from": name, **({} if spoke else {"heard": False, "misses": (_missed(boot) or 0) + 1})})
    except Exception as e:  # noqa: BLE001 — 묻다 진 것이 관제소를 안 뜨게 하지 않는다
        if isinstance(e, wdhome.LiveStateInTest):
            raise
        print(f"[ownerask] 못 물었다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
