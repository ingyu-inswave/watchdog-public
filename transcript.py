"""transcript — 세션 기록 파일(`~/.claude/projects/<슬러그>/<sid>.jsonl`) 꼬리를 읽어 이슈 화면
세션 대화의 항목과 막힘 종류를 판정한다(이슈 #807 spec 7절).

mangru 를 거치지 않는다 — 엔진은 한 시간마다 모으고 턴 수가 바뀔 때만 이벤트를 내서 답이
늦었다(#769 F11·F12). 파일은 세션이 쓰는 즉시 바뀌므로 5초 주기면 문단 단위로 따라간다.

**끝에서 `TAIL_BYTES` 만 읽는다.** 기록은 수 MB 까지 자라고 화면은 마지막 8건만 그린다.
꼬리를 자른 첫 줄은 잘린 JSON 이라 버린다. 부속 세션(`isSidechain`)과 모르는 행 종류는
건너뛴다. `talk.texts` 의 발화 규칙(문자열 content, 리스트의 text 블록, toolUseResult 행
제외)을 따르되 줄바꿈은 살린다(답을 그대로 보여야 한다).

행 모양은 spec 4절 실측(2026-09-30, CLI 2.1.285)이고 표본은 `tests/transcript_data.py`."""
import datetime
import glob
import html
import json
import math
import os
import re
import threading
import time
from typing import NamedTuple

import claudedirs
import driver
import mirror
import onelook

TAIL_BYTES = 512 * 1024
DEFAULT_PROJECTS = "~/.claude/projects"
MARK_RE = re.compile(r"\[관제소 이슈 #\d+ (?:대화|기록) (c[0-9a-f]{8}) ")
# 다른 세션이 보낸 글은 CLI 가 머리 줄과 꼬리 문단으로 두른다(실측 2026-09-30, 이슈 #807)
PEER_HEAD = "Another Claude session sent a message:"
PEER_TAIL = "This came from another Claude session"
# 패널 글 본문에서 머리 줄 다음에 오는 안내 문단(`sessionchat.NOTE`)의 머리 — 안 읽은 글 한 줄 요약이 이 줄을 건너뛴다.
# sessionchat 이 transcript 를 import 하므로 거꾸로 가져오지 않고 머리만 둔다(시험이 두 값의 머리를 맞춘다).
MARK_NOTE_HEAD = "관제소 이슈 화면에서 사용자가 이 세션에 보낸 글이다."
# 큐에 든 소켓 글·서브에이전트 보고는 이 태그로 둘린다(실측 2026-11-27 — `<cross-session-message from=… from-name=…>`).
_WRAP_RE = re.compile(r"\A\s*<(cross-session-message|agent-message)\b([^>]*)>(.*?)(?:</\1>\s*)?\Z", re.S)
_FROM_NAME_RE = re.compile(r'\bfrom-name="([^"]*)"')
UNREAD_MAX = 40
INTERRUPT_HEAD = "[Request interrupted by user"   # 터미널 Esc 가 쓰는 글 행 머리(` for tool use]` 같은 꼬리가 붙기도 한다)
ASK_TOOL = "AskUserQuestion"
HELD_HEAD = "Held peer message"
PLAN_TOOL = "ExitPlanMode"
# 계획 승인 결과 머리(실측 2026-11-06, #1217 설계 회차) — 거절은 `is_error` 가 서고 다른 글이다(이슈 #1537)
PLAN_APPROVED_HEAD = "User has approved your plan"
RELEASED_HEAD = "Released "
SKILL_TOOL = "Skill"
AGENT_TOOL = "Agent"
WRITE_TOOL = "Write"
# 계정 사용 한도에 닿으면 CLI 가 assistant 행(`isApiErrorMessage`)으로 이 글 하나를 남기고 멈춘다 — 실측
# 2026-10-03: `You've hit your session limit · resets 7:20pm (Asia/Seoul)`, `You've hit your weekly limit ·
# resets Oct 5, 2pm (Asia/Seoul)`. 재설정 글은 시각 형식이 두 가지라 해석하지 않고 그대로 싣는다.
LIMIT_RE = re.compile(r"^You've hit your (session|weekly) limit · resets (.+)$")
LOGIN_PREFIX = "Please run /login"      # 로그인이 끊긴 세션의 API 오류 글 머리(이슈 #20290, 설계서 4.3)


def projects_root():
    return os.path.expanduser(os.environ.get("WATCHDOG_CLAUDE_PROJECTS")
                              or claudedirs.sub("projects") or DEFAULT_PROJECTS)


KEEP_DAYS = 30                     # Claude Code 가 대화 기록을 두는 날 수의 기본값(설정 `cleanupPeriodDays`)


def keep_days():
    """이 PC 의 Claude Code 가 대화 기록을 두는 날 수 — 사용자 설정 `settings.json` 의 `cleanupPeriodDays`, 없으면 `KEEP_DAYS`. 설정을 못 읽거나
    날 수가 아니면 None 이다: 보관 기간을 모르니 지났다고 말하지 않는다(이슈 #20914)."""
    try:
        with open(os.path.join(os.path.dirname(projects_root().rstrip("/")), "settings.json"), encoding="utf-8") as f:
            got = json.load(f).get("cleanupPeriodDays", KEEP_DAYS)
    except FileNotFoundError:
        return KEEP_DAYS
    except (OSError, ValueError, AttributeError):
        return None
    return got if isinstance(got, (int, float)) and not isinstance(got, bool) and got > 0 else None


_PATH_MEMO = {}                    # (projects 루트, sid) → 찾은 기록 파일. 없음은 담지 않는다.
_PATH_MEMO_MAX = 4096


def path_for(sid):
    """기록 파일 자리. 찾은 자리는 기억하고 파일이 그대로 있는지만 확인한다 — 세션 목록이 회차마다 물어
    프로젝트 폴더 230여 개를 훑던 glob(2.3ms)이 목록 한 번에 0.15초였다(#1024 spec 6.4).
    못 찾은 것은 기억하지 않는다(곧 생길 수 있다, `_Where`). 파일이 옮겨졌으면 다시 훑는다.
    Claude 에 없을 때만 그 세션의 구동기에 묻고, 찾은 자리는 같은 기억에 담는다(이슈 #20632).

    이 PC 에 없으면 다른 PC 의 거울(이슈 #20676)이고, 두 곳에 있으면 그 번호가 산 목록에 있는 PC 의 것이다(이 PC 의 등록부가 먼저다). 거울의 자리는 기억하지
    않는다 — 색인은 `mirror` 가 든다. **그리는 자리만 쓴다** — 자기 자신의 거울은 1초쯤, 밀리면 더 늦다. 읽은 것으로 무엇을 정하는 자리는
    `path_sure`, 이 PC 에서 그 세션을 이어 띄우려고 자리를 찾는 곳은 `path_here` 다."""
    return _path(sid, *_mirror_paths(sid))


def path_sure(sid):
    """`path_for` 인데 자기 자신의 거울을 안 본다(이슈 #20676) — 읽은 것으로 무엇을 정하는 자리(멈춤 표식의 위치, 글이 닿았나, 안 읽은 글, 한도로
    섰나, 끝났나)가 쓴다. 늦은 사본으로 정하면 멈춤이 풀리고 글을 잃는다. 늦은 사본에는 없는 줄이 이 PC 의 기록에는 있다."""
    if not sid or not os.path.isdir(os.path.join(mirror.root(), mirror.LOOP)):
        return path_for(sid)
    return _path(sid, *_mirror_paths(sid, loop=False))


def _path(sid, first, last):
    if first is not None:
        return first
    hit = _claude_path(sid)
    if hit is None:
        hit = last
    return hit if hit is not None else _driver_path(sid)


def path_here(sid):
    """이 PC 에 있는 Claude 기록의 자리 또는 None — 거울을 안 본다."""
    return _claude_path(sid)


def one_copy(roots):
    """기록 폴더 전체를 훑는 자리(`talk`·`usagescan`)에서 같은 세션을 한 번만 세게 고른다(이슈 #20676). `roots` 는 뿌리마다 `(PC, [(열쇠,
    크기, 값)])` 이고 이 PC(빈 글)가 맨 앞이다. 열쇠는 프로젝트 폴더를 뺀 자리다 — PC 마다 저장소 폴더가 달라 그 이름이 다를 수 있다. 여러 뿌리에
    있으면 이 PC 와 그 세션이 사는 PC(`homes`) 가운데 가장 큰 파일이 있는 뿌리의 것만, 크기가 같으면 앞 뿌리의 것을 남긴다. 사는 데가 아닌 PC 가
    같은 번호로 올린 것은 아무리 커도 못 이긴다. 둘 다에 없을 때만 남은 PC 에서 고른다. 한 뿌리 안에서는 고르지 않는다."""
    if len(roots) == 1:
        return [x for _key, _size, x in roots[0][1]]
    at = {}
    for i, (_pc, files) in enumerate(roots):
        for key, size, _x in files:
            sizes = at.setdefault(key, {})
            sizes[i] = max(size, sizes.get(i, -1))
    home = homes({key_sid(key) for key, sizes in at.items() if len(sizes) > 1})
    best = {}
    for key, sizes in at.items():
        ours = [i for i in sizes if roots[i][0] in ("", home[key_sid(key)])] if len(sizes) > 1 else ()
        best[key] = max(ours or sizes, key=lambda i: (sizes[i], -i))
    return [x for i, (_pc, files) in enumerate(roots) for key, _size, x in files if best[key] == i]


def key_sid(key):
    """프로젝트 폴더를 뺀 자리(`<sid>.jsonl`, `<sid>/…`) → 세션 번호."""
    return os.path.splitext(key.partition(os.sep)[0])[0]


def homes(sids):
    """`{세션 번호: 사는 PC}` — 세션 행과 발사 원장이 말하는 것이다(빈 글은 이 PC). 거기 없거나 못 읽었으면 None 이고, 부르는 쪽은 이 PC 에 있는
    것을 지킨다. 여러 PC 에 같은 번호가 있을 때만 묻는다."""
    if not sids:
        return {}
    import tracker              # 함수 안 — 트래커가 없는 PC 에서도 이 모듈이 실린다
    try:
        conn = tracker.connect()
        try:
            return {sid: tracker.pc_of_session(conn, sid=sid, unknown=None) for sid in sids}
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 훑기는 끝까지 간다
        driver.say(f"[transcript] 세션이 사는 PC 를 못 읽었다: {e}")
        return dict.fromkeys(sids)


def _mirror_pcs():
    """거울이 있는 PC 들. 못 훑으면 빈 목록이다 — 기록이 「없다」와 「모른다」는 산 목록을 읽는 쪽(`sessguard`)이 가른다."""
    try:
        return mirror.pcs()
    except mirror.Unreadable:
        return []


def _mirror_paths(sid, loop=True):
    """거울의 기록 → `(이 PC 것보다 먼저 쓸 자리, 이 PC 에 없을 때 쓸 자리)`, 없으면 None 이다.

    자기 자신의 거울(`mirror.LOOP`)은 이 PC 기록의 사본이라 산 세션이면 먼저 쓰고, 끝난 세션이면 크기가 같을 때만 쓴다 — 처음 한 번 다
    옮기는 동안에는 덜 온 기록이 있고, 여기서 지운 기록은 거기에 남아 있다. 산 세션이어도 `SHORT_S` 넘게 이 PC 것보다 짧은 채 안 자라면 안
    쓴다(`_stuck_copy`). `loop=False` 면 자기 자신의 거울을 안 본다."""
    if not sid or not os.path.isdir(mirror.root()):         # 거울 폴더를 훑는 것은 아래 한 번이다 — 세션마다 부른다
        return None, None
    hit = mirror.transcript(sid, loop=loop)
    if hit is not None and hit[0] != mirror.LOOP and _alive_here(sid):
        return None, None               # 같은 번호를 올린 다른 PC 의 글이다 — 여기서 도는 세션은 이 PC 의 기록이다
    if loop and (hit is None or hit[0] != mirror.LOOP) and mirror._tier(mirror.LOOP, sid) == 0 and _claude_path(sid) is not None:
        mirror.miss(f"transcript {sid}")
    if hit is None:
        return None, None
    pc, path = hit
    if mirror._tier(pc, sid) == 0 and not (pc == mirror.LOOP and _stuck_copy(sid, path)):
        return path, None
    if pc != mirror.LOOP:
        return None, path
    try:
        same = os.path.getsize(path) == os.path.getsize(_claude_path(sid) or "")
    except OSError:
        same = False
    if same:
        return path, None
    hit = mirror.transcript(sid, loop=False)        # 옛 사본이 다른 PC 의 기록을 가렸을 수 있다
    return None, None if hit is None else hit[1]


SHORT_S = 5             # 자기 자신의 거울이 이만큼 안 따라오면 이 PC 의 기록을 그린다
_SHORT = {}             # 거울의 기록 자리 → (짧은 크기, 그 크기를 처음 본 때)


def _stuck_copy(sid, path):
    """자기 자신의 거울에 있는 산 세션의 기록이 이 PC 것보다 짧은 채 `SHORT_S` 넘게 안 자랐나 — 그러면 `mirror.miss` 에 적는다. 산 목록은 계속
    오는데 그 기록만 밀리거나 못 적히면 화면이 옛 줄을 끝없이 그린다."""
    try:
        size, now = os.path.getsize(path), time.monotonic()
        if size >= os.path.getsize(_claude_path(sid) or ""):
            _SHORT.pop(path, None)
            return False
    except OSError:
        return False
    was = _SHORT.get(path)
    if was is None or was[0] != size:
        if len(_SHORT) >= _PATH_MEMO_MAX:
            _SHORT.clear()
        _SHORT[path] = (size, now)
        return False
    if now - was[1] < SHORT_S:
        return False
    mirror.miss(f"transcript {sid}")
    return True


def _alive_here(sid):
    import sessguard            # 함수 안 — sessguard 가 이 모듈을 싣는다
    return sessguard.alive_here(sid)


def _driver_path(sid):
    try:
        d = driver.owner(sid)
        path = d.rows(sid) if d is not None else None
    except Exception as e:  # noqa: BLE001 — 부르는 자리는 「아직 없다」를 받는다. 산 판정은 `live` 쪽이 던진다
        driver.say(f"[transcript] 구동기에 기록 자리를 못 물었다({sid}): {e}")
        return None
    if path is not None:
        _remember((projects_root(), sid), path)
    return path


def _remember(key, path):
    if len(_PATH_MEMO) >= _PATH_MEMO_MAX:
        _PATH_MEMO.clear()
    _PATH_MEMO[key] = path


_YOUNG_NS = 1_000_000_000       # 고친 지 이만큼 안 된 폴더는 다음에 또 읽는다 — 같은 눈금 안에 한 파일이 더 생기면 수정 시각이 그대로다
_WHERE = {}             # projects 루트 → `_Where`
_WHERE_LOCK = threading.Lock()


class _Where:
    """프로젝트 폴더마다 든 기록의 이름(이슈 #20853). 없는 세션을 하나 찾을 때마다 폴더 1,300여 개를 훑던 glob(10ms)이 이슈 목록 한 번에
    백 번 넘게 돌았다. 폴더의 수정 시각이 그대로면 그 안의 이름도 그대로라, 다시 볼 때는 폴더마다 stat 한 번이면 된다."""

    def __init__(self):
        self.lock = threading.Lock()
        self.at = float("-inf")         # 마지막으로 훑기 시작한 때(monotonic)
        self.dirs = {}                  # 폴더 이름 → ((수정 시각, 번호), 기록 이름들)
        self.first = {}                 # 기록 이름 → 이름 순으로 첫 폴더

    def find(self, root, name):
        """`name` 이 든 첫 폴더의 자리나 None — 부른 뒤에 훑은 것으로만 답한다. 짓기 프로세스가 한 화면을 짓는 동안만 한 번 훑은 것을 쓴다(`onelook`)."""
        onelook.once(("transcript-where", root), lambda: self._fresh(root))
        d = self.first.get(name)
        if d is None:
            return None
        path = os.path.join(root, d, name)
        if not os.path.isfile(path):            # 훑은 뒤에 지워졌거나 옮겨졌다
            self._fresh(root)
            d = self.first.get(name)
            path = None if d is None else os.path.join(root, d, name)
        return path

    def _fresh(self, root):
        asked = time.monotonic()
        with self.lock:                 # 기다린 사이 다른 스레드가 새로 훑었으면 그것을 쓴다
            if self.at < asked:
                self._look(root)

    def _look(self, root):
        at, now, dirs, moved = time.monotonic(), time.time_ns(), {}, False
        try:
            with os.scandir(root) as it:
                names = [e.name for e in it if not e.name.startswith(".")]
        except OSError:
            names = []
        for d in names:
            path = os.path.join(root, d)
            try:
                st = os.stat(path)
                mtime = (st.st_mtime_ns, st.st_ino)         # 폴더째 바꿔치기한 것은 번호가 다르다
                had = self.dirs.get(d)
                if had is None or had[0] != mtime:
                    had = (mtime if now - mtime[0] > _YOUNG_NS else None,
                           tuple(n for n in os.listdir(path) if n.endswith(".jsonl")))
                    moved = True
            except OSError:             # 폴더가 아니거나 그 사이 지워졌다
                continue
            dirs[d] = had
        if moved or len(dirs) != len(self.dirs):
            first = {}
            for d in sorted(dirs, key=lambda d: d + "/"):       # 옛 glob 의 줄 차례(자리 글자 순) 그대로
                for n in dirs[d][1]:
                    first.setdefault(n, d)
            self.first = first
        self.dirs, self.at = dirs, at


def _where(root):
    with _WHERE_LOCK:
        if root not in _WHERE and len(_WHERE) >= 8:
            _WHERE.clear()
        return _WHERE.setdefault(root, _Where())


def _claude_path(sid):
    """`path_for` 의 Claude 몫 — `projects/*/<sid>.jsonl`(이슈 #20632)."""
    key = (projects_root(), sid)
    hit = _PATH_MEMO.get(key)
    if hit is not None and os.path.isfile(hit):
        return hit
    path = _where(key[0]).find(key[0], f"{sid}.jsonl") if sid else None
    if path is None:
        _PATH_MEMO.pop(key, None)
        return None
    _remember(key, path)
    return path


HEAD_BYTES = 64 * 1024


def home_cwd(sid):
    """그 세션을 이어 띄울 폴더, 모르면 빈 글. CLI 는 `--resume` 을 **세션이 시작한 폴더**의 프로젝트 자리에서만 찾는다.

    기록 머리(64KB)의 `cwd` 가운데 프로젝트 폴더 이름(영문·숫자 밖을 `-` 로 바꾼 꼴)이 기록 파일의 부모 폴더
    이름과 같은 첫 값이다. 세션 중간에 `cd` 한 줄이 먼저 와도 시작 폴더를 고르려는 것이고, 같은 값이 없으면 첫 `cwd` 다.
    기록이 다른 PC 에만 있으면 거울의 것으로 답한다 — **그 PC 의** 폴더이니 이 PC 에서 있나를 보지 않는다."""
    path = path_here(sid) or _driver_path(sid) or (mirror.transcript(sid, loop=False) or ("", ""))[1]
    if not path:
        return ""
    slug = os.path.basename(os.path.dirname(path))
    try:
        with open(path, "rb") as f:
            head = f.read(HEAD_BYTES)
    except OSError:
        return ""
    first = ""
    for raw in head.split(b"\n"):
        if b'"cwd"' not in raw:
            continue
        try:
            row = json.loads(raw)
        except ValueError:
            continue                      # 64KB 에서 잘린 끝 줄
        cwd = row.get("cwd") if isinstance(row, dict) else None
        if not isinstance(cwd, str) or not cwd:
            continue
        if re.sub(r"[^A-Za-z0-9]", "-", cwd) == slug:
            return cwd
        first = first or cwd
    return first


_NAMES_MEMO = {}                   # 프로젝트 루트 → (monotonic 시각, 이름 집합)


def sid_names(ttl=60):
    """기록 파일이 남은 세션 이름 집합 — `projects/*/<sid>.jsonl` 의 sid(확장자 뺀 이름). 「그 이슈의 대화가
    남았나」는 날짜가 아니라 파일 유무가 정본이다(이슈 #2348 판단 80 — 날짜 칼은 30~90일에 남은 기록을 놓친다).
    디렉터리 훑기 한 번이라 프로세스 안에서 `ttl` 초 기억한다(`ttl=0` 이면 늘 다시 읽는다).
    다른 구동기의 기록(`row_names`)과 다른 PC 의 거울에 있는 기록(이슈 #20676)을 더한다 — 그쪽은 여기서 기억하지 않는다."""
    names, extra = _claude_names(ttl), _driver_names() | _mirror_names()
    return names | extra if extra else names


def _driver_names():
    names = frozenset()
    try:
        for d in driver.others():
            names |= d.row_names()
    except Exception as e:  # noqa: BLE001 — `_driver_path` 와 같다
        driver.say(f"[transcript] 구동기에 기록 목록을 못 물었다: {e}")
    return names


def _mirror_names():
    """다른 PC 의 거울에 기록이 있는 세션 이름. 자기 자신의 거울은 뺀다 — 거기에만 있는 것은 여기서 지운 기록이다."""
    pcs = _mirror_pcs()
    if mirror.LOOP not in pcs:
        return mirror.sids() if pcs else frozenset()
    return frozenset().union(*(mirror._sessions(pc)[1] for pc in pcs if pc != mirror.LOOP))


def _claude_names(ttl=60):
    """`sid_names` 의 Claude 몫(이슈 #20632)."""
    root = projects_root()
    now = time.monotonic()
    hit = _NAMES_MEMO.get(root)
    if hit is not None and ttl > 0 and now - hit[0] < ttl:
        return hit[1]
    names = frozenset(os.path.basename(p)[:-len(".jsonl")]
                      for p in glob.glob(os.path.join(root, "*", "*.jsonl")))
    _NAMES_MEMO[root] = (now, names)
    return names


_MISS_MEMO = {}                   # (프로젝트 루트, sid, bg) → 새로 보고도 없던 때(monotonic). 갓 뜬 세션은 담지 않는다
MISS_S = 60
_MISS_MAX = 2000


def look_fresh(sid="", bg="", young=False):
    """기록 파일이 디스크에 있나 — `sid_names` 의 기억(60초)을 건너뛰고 그 세션 하나만 새로 본다 → 찾은 세션 이름(`<sid>` 또는 `<bg>-…`), 없으면 ''.
    「기록이 지워졌다」(`plainchat._expired`·`plainlist`)고 말하기 전에 부른다 — 기억이 데워진 뒤에 세션이 기록을 지으면 갓 시작한 대화가 최대
    60초 「지워졌다」로 보이던 것을 막는다(이슈 #20544). 기억에 없을 때만 부르는 곳이라 디렉터리 훑기는 그 세션 몫의 glob 한두 번이다.
    `young`(갓 뜬 세션)이 아니면 새로 보고도 없던 것을 `MISS_S` 초 기억해 지워진 대화를 요청마다 훑지 않는다. 찾으면 이름 기억을 버려
    다른 곳도 곧 따라온다."""
    if not sid and not bg:
        return ""
    root, now = projects_root(), time.monotonic()
    key = (root, sid, bg)
    if not young and now - _MISS_MEMO.get(key, -MISS_S - 1) < MISS_S:
        return ""
    found = ""
    if sid and glob.glob(os.path.join(root, "*", f"{sid}.jsonl")):
        found = sid
    elif bg:
        hits = sorted(glob.glob(os.path.join(root, "*", f"{bg}-*.jsonl")))
        if hits:
            found = os.path.basename(hits[0])[:-len(".jsonl")]
    if not found:
        names = _driver_names() | _mirror_names()
        found = sid if sid in names else next((n for n in sorted(names) if bg and n[:8] == bg), "")
    if found:
        _NAMES_MEMO.pop(root, None)
        _MISS_MEMO.pop(key, None)
    else:
        if len(_MISS_MEMO) >= _MISS_MAX:
            _MISS_MEMO.clear()
        _MISS_MEMO[key] = now
    return found


_BG_SIDS = {}                     # (프로젝트 루트, bg) → 세션 번호. 짝은 안 바뀐다
_BG_SIDS_MAX = 4000


def sid_of_bg(bg, young=False):
    """bg id8 → 기록 파일 이름으로 찾은 세션 번호, 없으면 빈 글(이슈 #20808). 번호를 모른 채 적힌 회차(머지 수리 등)는 끝나면 산 목록에서도 못
    푼다 — 기록이 남아 있으면 그 이름이 답이다. 찾은 짝은 기억하고, 못 찾은 것은 `look_fresh` 가 잠시 기억한다."""
    if not re.fullmatch(r"[0-9a-f]{8}", bg or ""):
        return ""
    key = (projects_root(), bg)
    sid = _BG_SIDS.get(key, "")
    if not sid:
        sid = look_fresh("", bg, young)
        if sid:
            if len(_BG_SIDS) >= _BG_SIDS_MAX:
                _BG_SIDS.clear()
            _BG_SIDS[key] = sid
    return sid


_CWDS = {}                        # 기록 자리 → 시작 폴더. 기록의 머리는 안 바뀐다


def start_cwd(sid):
    """`home_cwd` 를 기억해 둔 것 — 대화 화면이 조각마다 묻는다. 아직 폴더가 안 적힌 기록은 기억하지 않는다."""
    path = path_here(sid)
    if not path:
        return ""
    if path not in _CWDS:
        cwd = home_cwd(sid)
        if not cwd:
            return ""
        if len(_CWDS) >= _BG_SIDS_MAX:
            _CWDS.clear()
        _CWDS[path] = cwd
    return _CWDS[path]


def stamp(path, status):
    try:
        st = os.stat(path)
    except OSError:
        return f"0:0:{status or ''}"
    return f"{st.st_mtime_ns}:{st.st_size}:{status or ''}"


def tail_rows(path, limit=TAIL_BYTES):
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            return tail_upto(f, size, limit)
    except OSError:
        return []


def tail_upto(f, size, limit=TAIL_BYTES):
    """연 파일의 `size` 앞 `limit` 바이트의 줄 — 그 뒤에 붙은 것은 안 읽는다. 못 읽으면 던진다."""
    f.seek(max(size - limit, 0))
    lines = f.read(min(size, limit)).split(b"\n")
    return _rows(lines[1:] if size > limit else lines)       # 잘린 첫 줄은 버린다


def _rows(lines):
    out = []
    for line in lines:
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(r, dict):
            out.append(r)
    return out


# 줄을 읽는 함수들은 꼴이 깨진 칸을 없는 셈 친다 — 답이 그 칸에 안 기대는 물음까지 던지면 안 된다

def _content(row):
    m = row.get("message")
    return m.get("content") if isinstance(m, dict) else None


def _attachment(row):
    a = row.get("attachment")
    return a if isinstance(a, dict) else {}


SYNTHETIC = "<synthetic>"          # CLI 가 모델 없이 쓴 assistant 행의 `message.model`(실측 — 이어 띄울 때의 「No response requested.」)


def _content_model(row):
    m = row.get("message")
    return str(m.get("model") or "") if isinstance(m, dict) else ""


def _ctx_of(row):
    """그 assistant 행의 컨텍스트 사용량 — input + cache_creation + cache_read. 셈은 `claude-plugin/lib/ctx.py` `occupancy` 와
    같다(서버 도구 요청은 top-level 이 반복을 합산하니 마지막 `type: message` 반복을 쓴다). usage 가 없거나 `<synthetic>`
    이거나 0 이면 None. 같은 메시지의 블록마다 usage 가 되풀이되니 어느 블록 행이든 같은 값이다(실측)."""
    m = row.get("message")
    u = m.get("usage") if isinstance(m, dict) else None
    if not isinstance(u, dict) or _content_model(row) == SYNTHETIC:
        return None
    its = u.get("iterations")
    its = [i for i in (its if isinstance(its, list) else []) if isinstance(i, dict) and i.get("type") == "message"]
    src = its[-1] if its else u
    n = sum(v for v in (src.get(k) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
            if isinstance(v, int) and not isinstance(v, bool) or isinstance(v, float) and math.isfinite(v))
    return int(n) if n > 0 else None


ctx_of = _ctx_of                   # 공개 이름 — 조수 낮 교체(`secretary.swap_pass`)가 지금 맥락을 잰다(이슈 #20568)
FIRST_CTX_BYTES = 8 * 1024 * 1024  # 첫 assistant 줄을 찾으려 앞에서 읽는 상한 — 첫 사람 글에 그림이 실려 한 줄이 MB 일 수 있다


def first_ctx(path):
    """기록 앞에서부터 읽어 처음 나온 맥락 사용량(`ctx_of`) — 그 세대의 첫 요청 크기다. 없거나 못 읽으면 None. 첫 값에서 멈춘다 —
    수 MB 로 자란 기록을 끝까지 읽지 않는다(꼬리만 읽는 `tail_rows` 와 짝)."""
    try:
        with open(path, "rb") as f:
            seen = 0
            for line in f:
                seen += len(line)
                if seen > FIRST_CTX_BYTES:
                    return None
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("type") == "assistant":
                    n = _ctx_of(r)
                    if n is not None:
                        return n
    except OSError:
        return None
    return None


def _texts(row):
    c = _content(row)
    if isinstance(c, str):
        return [c]
    if isinstance(c, list):
        return [b.get("text") for b in c if isinstance(b, dict) and b.get("type") == "text"
                and isinstance(b.get("text"), str)]
    return []


def _blocks(row, kind):
    c = _content(row)
    return [b for b in (c if isinstance(c, list) else []) if isinstance(b, dict) and b.get("type") == kind]


def _paired(row, kind):
    """`_blocks` 가운데 호출과 결과의 짝을 맞출 수 있는 것 — id 가 객체나 목록인 블록은 뺀다."""
    key = "id" if kind == "tool_use" else "tool_use_id"
    return [b for b in _blocks(row, kind) if not isinstance(b.get(key), (dict, list))]


def well_formed(row):
    """메시지와 첨부가 객체이거나 없고, 도구 블록의 id 와 입력이 제 꼴인 줄인가."""
    return (all(isinstance(row.get(k) or {}, dict) for k in ("message", "attachment"))
            and all(len(_paired(row, k)) == len(_blocks(row, k)) for k in ("tool_use", "tool_result"))
            and all(isinstance(b.get("input") or {}, dict) for b in _blocks(row, "tool_use")))


def _mark_of(text):
    if not isinstance(text, str):
        return ""
    m = MARK_RE.search(text)
    return m.group(1) if m else ""


def _recorded_only(row):
    """CLI 가 기록에 적기만 하고 세션에 턴을 열어 주지 않은 알림 행인가(이슈 #20544) — subagent 의 보고를 이미 글로 받은 세션의 「작업 끝」
    알림과 그 앞의 `isMeta` 짝이다. 턴 끝 줄 뒤에 붙고 답이 없어, 세면 다 마친 세션이 「작업 중」이나 「멈춤」으로 보인다. 실측(2026-12-19,
    기록 1,082개): 이 표지(`queueTranscriptOnly`)가 있는 알림은 답이 온 적이 없고, 없는 알림 3,491개는 모두 답이 왔다. 사람이나 다른 세션의
    글은 이 표지가 있어도 가리지 않는다."""
    if not row.get("queueTranscriptOnly"):
        return False
    kind = _kind_of(row)
    return kind == "task-notification" or (not kind and bool(row.get("isMeta")))


DRIVER_NOTE = "driver_note"       # `system` 줄의 `subtype` — Claude 는 쓰지 않는다(`driver.py` 「기록의 줄」)


def _wanted(row):
    return isinstance(row, dict) and not row.get("isSidechain") and row.get("type") in (
        "user", "assistant", "attachment", "system") and not _recorded_only(row)


def first_ts(rows):
    for r in rows:
        if _wanted(r) and r.get("timestamp"):
            return str(r["timestamp"])
    return ""


def items(rows):
    """파일 순서 그대로. mine 은 표지 id 로 한 번만(전달 행과 queued_command 첨부가 둘 다 있을 수 있다).
    표지 없는 사람 글(isMeta 가 아닌 user 행)은 모두 prompt 다 — 첫 행은 발사 프롬프트이고, 그 뒤는
    발사 뒤 터미널에서 친 글이다."""
    out, seen, tools = [], set(), None

    def flush():
        nonlocal tools
        if tools:
            out.append(tools)
            tools = None
    for r in rows:
        if not _wanted(r):
            continue
        ts = str(r.get("timestamp") or "")
        t = r.get("type")
        if t == "attachment":
            a = _attachment(r)
            mid = _mark_of(a.get("prompt")) if a.get("type") == "queued_command" else ""
            if mid and mid not in seen:
                flush()
                seen.add(mid)
                out.append({"kind": "mine", "mid": mid, "ts": ts})
            continue
        if t == "user":
            if r.get("toolUseResult") is not None or _blocks(r, "tool_result"):
                continue
            text = "\n".join(_texts(r)).strip()
            mid = _mark_of(text)
            if mid:
                if mid not in seen:
                    flush()
                    seen.add(mid)
                    out.append({"kind": "mine", "mid": mid, "ts": ts})
            elif text and not r.get("isMeta"):
                flush()
                out.append({"kind": "prompt", "text": text, "ts": ts})
            continue
        if t == "assistant":
            names = [str(b.get("name") or "?") for b in _blocks(r, "tool_use")]
            if names:
                if tools is None:
                    tools = {"kind": "tools", "names": [], "ts": ts}
                tools["names"].extend(names)
            text = "\n".join(x for x in _texts(r) if x.strip()).strip()
            if text:
                flush()
                out.append({"kind": "answer", "text": text, "ts": ts})
    flush()
    return out


def talk_lines(rows, last_was_tool):
    """기록 행 → (대화 면에 더해질 줄 수, 마지막이 도구 묶음이었나). 줄 하나는 사람 글 하나, 답 글 하나, 글이 끊지 않은 도구 묶음 하나다
    (`items` 와 같은 행 고르기 — 도구 묶음은 assistant 의 tool_use 와 user 의 tool_result 를 건너 이어지고 글이 나오면 끝난다).
    관제소 표지 글의 중복(전달 행과 첨부 행)과 이력·이음매 줄은 안 센다 — 「새 줄 n개」는 어림이다. `last_was_tool` 은 앞 조각에서
    도구 묶음이 열려 있었나다."""
    added = 0
    for r in rows:
        if not _wanted(r):
            continue
        kind = r.get("type")
        if kind == "user":
            if r.get("toolUseResult") is not None or _blocks(r, "tool_result"):
                continue
            if "\n".join(_texts(r)).strip() and not r.get("isMeta"):
                added, last_was_tool = added + 1, False
        elif kind == "assistant":
            if _blocks(r, "tool_use"):
                added, last_was_tool = added + (not last_was_tool), True
            if "\n".join(x for x in _texts(r) if x.strip()).strip():
                added, last_was_tool = added + 1, False
    return added, last_was_tool


def _open_tool(rows):
    """결과가 없는 마지막 tool_use → (이름, input) 또는 None."""
    done, last = set(), None
    for r in rows:
        if not _wanted(r):
            continue
        for b in _paired(r, "tool_result"):
            done.add(b.get("tool_use_id"))
        for b in _paired(r, "tool_use"):
            last = (b.get("id"), str(b.get("name") or ""), b.get("input") or {})
    if last and last[0] not in done:
        return last[1], last[2]
    return None


# 질문 카드 마감 deny 글의 표지(이슈 #2391) — 훅(`claude-plugin/hooks/perm-ask.py` `CARD_DEADLINE_MSG`)이 내는 글의 첫
# 줄이다. 옛 글(영어 첫 문장)도 센다 — 그 글로 닫힌 기록이 남아 있다. 훅 글과 어긋나면 `tests/test_card_late_2391.py` 가 짚는다.
CARD_DEADLINE_MARKS = ("[관제소 질문 카드 마감]", "The user has not answered this question card in the console yet")


def late_card(rows):
    """마감 deny 로 닫힌 채 답을 기다리는 질문 카드 → (이름, input) 또는 None(이슈 #2391). 마지막 tool_use 가 `ASK_TOOL`
    이고 그 결과가 마감 글(`is_error` + `CARD_DEADLINE_MARKS`)이며, 그 결과 뒤에 user 행이 없다 — 사람 글(대화 답)이
    오거나 세션이 다른 도구를 쓰면 user 행이 붙어 내려간다. 세션이 턴을 끝내며 남긴 assistant 글은 가리지 않는다. 멈춤 훅이
    되돌린 글(`rowSource` 가 `hook`)도 user 행이지만 사람 답이 아니라 세지 않는다(이슈 #20153)."""
    last, res_at, marked = None, None, False
    for i, r in enumerate(rows):
        if not _wanted(r):
            continue
        for b in _blocks(r, "tool_use"):
            last, res_at, marked = (b.get("id"), str(b.get("name") or ""), b.get("input") or {}), None, False
        for b in _blocks(r, "tool_result"):
            if last and b.get("tool_use_id") == last[0]:
                res_at = i
                text = _result_text(b)
                marked = b.get("is_error") is True and any(m in text for m in CARD_DEADLINE_MARKS)
    if not last or last[1] != ASK_TOOL or res_at is None or not marked:
        return None
    if any(_wanted(r) and r.get("rowSource") != "hook" and (r.get("type") == "user" or _marked_queue(r)) for r in rows[res_at + 1:]):
        return None
    return last[1], last[2]


def _marked_queue(row):
    """관제소 대화 글이 세션 큐에 든 첨부 행인가(`queued_command` + 관제소 표지 `MARK_RE`) — 세션이 마감 글을 쓰는 동안 온
    답은 user 행이 아니라 이 첨부로 붙고, 세션이 글로만 답하면 user 행이 끝내 안 생긴다(#2391 리뷰)."""
    a = row.get("attachment") if row.get("type") == "attachment" else None
    return (isinstance(a, dict) and a.get("type") == "queued_command"
            and bool(_mark_of(a.get("prompt") if isinstance(a.get("prompt"), str) else "")))


def card_tool(rows):
    """사람 답을 기다리는 질문 카드 → (이름, input) 또는 None — 열린 카드(결과 없음)이거나 마감으로 닫힌 카드(`late_card`)."""
    t = _open_tool(rows)
    if t and t[0] == ASK_TOOL:
        return t
    return None if t else late_card(rows)


def _tool_uses(rows, sidechain):
    """→ (파일 순서의 tool_use `[{id, name, input, ts}]`, 결과가 온 id 들). 행을 고르는 규칙은 `open_tool_at` 글에 있다."""
    done, uses = set(), []
    for r in rows:
        if not sidechain and isinstance(r, dict) and r.get("type") == PROCESS_END:
            uses.clear()
            continue
        if sidechain:
            if not (isinstance(r, dict) and r.get("type") in ("user", "assistant")):
                continue
        elif not _wanted(r):
            continue
        for b in _paired(r, "tool_result"):
            done.add(b.get("tool_use_id"))
        for b in _paired(r, "tool_use"):
            uses.append({"id": b.get("id"), "name": str(b.get("name") or ""), "input": b.get("input") or {},
                         "ts": str(r.get("timestamp") or "")})
    return uses, done


def open_tool_at(rows, sidechain=False):
    """`_open_tool` 의 짝짓기에 시각을 더한다 — 결과 없는 마지막 tool_use 의 `{id, name, input, ts}` 또는 None.
    서브에이전트 기록은 모든 행이 `isSidechain` 이라 `sidechain=True` 면 부속 행도 본다(`_wanted` 대신 user·assistant).
    프로세스 끝 행(`PROCESS_END`) 앞에서 열린 tool_use 는 끊긴 도구다 — 이어 띄운 세션은 첫 글을 읽을 때에야 그 도구의 가짜
    결과를 쓰므로, 그 사이 등록부에 다시 선 세션의 지금 줄에 끈 도구가 되살아나면 안 된다(D7, R13 과 같은 규칙)."""
    uses, done = _tool_uses(rows, sidechain)
    return uses[-1] if uses and uses[-1]["id"] not in done else None


def open_tools(rows, sidechain=False):
    """결과 없는 tool_use 전부 `[{id, name, input, ts}]`, 오래된 것부터(이슈 #20026). 행을 고르는 규칙은 `open_tool_at` 과 같다.
    그쪽은 마지막 하나만 봐, 둘을 함께 부르고 나중 것이 먼저 끝나면 도구가 도는데도 None 이다 — 카드·권한 판정이 그 뜻에
    기대므로 합치지 않는다."""
    uses, done = _tool_uses(rows, sidechain)
    return [t for t in uses if t["id"] not in done]


GIST_MAX = 300
_PATH_TOOLS = ("Read", "Edit", "Write", "NotebookEdit")


def tool_gist(name, inp):
    """도구 호출의 명령 요지 한 줄 — Bash 는 `command` 첫 줄, 파일 도구는 `file_path`, 그 밖은 첫 문자열 값의 첫 줄."""
    if not isinstance(inp, dict):
        return ""
    if name == "Bash":
        v = inp.get("command")
    elif name in _PATH_TOOLS:
        v = inp.get("file_path")
    else:
        v = None
    if not isinstance(v, str):
        v = next((x for x in inp.values() if isinstance(x, str)), "")
    return (v.strip().splitlines() or [""])[0][:GIST_MAX]


def queue_ops(rows):
    """`queue-operation` 행만 파일 순서로 → `{op, ts, content, reason, mid}`(없으면 `""`). `_wanted` 를 거치지 않는다 —
    이 행은 `type` 이 달라 `_wanted` 가 버린다. `mid` 는 content 의 관제소 표지."""
    return [_queue_op(r) for r in rows if isinstance(r, dict) and r.get("type") == "queue-operation"]


def _queue_op(r):
    content = r.get("content")
    content = content if isinstance(content, str) else ""
    return {"op": str(r.get("operation") or ""), "ts": str(r.get("timestamp") or ""), "content": content,
            "reason": str(r.get("reason") or ""), "mid": _mark_of(content)}


# 세션 프로세스가 끝날 때 CLI 가 쓰는 행(실측 2026-11-27: 끄기마다 둘. 닷새치 기록 444개·이 행 1024개에서 이 행 앞에 들어간 큐 글이
# 뒤에서 소비된 적이 없다 — FIFO 가 뒤에서 앞 글을 뺀 5건은 모두 끈 세션의 짝 없는 글을 잘못 뺀 것). 문서 밖 계약이다
PROCESS_END = "cost-state"


def hook_stops(rows):
    """훅이 세운 턴의 표 — `_wanted` 행 가운데 `attachment.type == "hook_stopped_continuation"` 의 `{msg, ts}`(파일 순서).
    관제소 멈춤 문은 `stopReason` 머리 「[관제소 멈춤 <요청 id>]」를 남긴다(설계 5.7). 행 꼴은 실측(`attachment.message`)."""
    out = []
    for r in rows:
        if not (_wanted(r) and r.get("type") == "attachment"):
            continue
        a = _attachment(r)
        if isinstance(a, dict) and a.get("type") == "hook_stopped_continuation":
            msg = a.get("message")
            out.append({"msg": msg if isinstance(msg, str) else "", "ts": str(r.get("timestamp") or "")})
    return out


def _unread_line(content, mid):
    """안 읽은 글 한 줄 → (보낸 쪽 이름, 앞 40자). 표지 글이면 머리 줄 다음(안내 문단은 건너뛴다) 첫 줄, 아니면 둘린
    태그(`from-name` 이 이름)·다른 세션 머리 꼬리를 벗긴 첫 줄."""
    if mid:
        lines = content.split("\n")
        at = next((i for i, x in enumerate(lines) if _mark_of(x) == mid), -1)
        body = [x.strip() for x in lines[at + 1:] if x.strip() and not x.strip().startswith(MARK_NOTE_HEAD)]
        return "", (body[0] if body else "")[:UNREAD_MAX]
    who, text = "", content
    m = _WRAP_RE.match(content)
    if m:
        n = _FROM_NAME_RE.search(m.group(2))
        who, text = (html.unescape(n.group(1)) if n else ""), m.group(3)
    return who, (strip_peer(text).split("\n") or [""])[0].strip()[:UNREAD_MAX]


def unread_queue(rows):
    """아직 세션이 안 읽은 큐 글 — 설계 5.7 FIFO. `enqueue` 를 차례로 쌓고 `dequeue`·`remove`(사유 무관 —
    `absorbed_mid_turn`·`delivered_to_agent`)는 앞에서 하나 뺀다(`remove` 는 표지가 맞는 것을 먼저, 없으면 앞).
    `popAll` 은 모두 뺀다 → `[{mid, who, text, ts}]`. `who` 는 보낸 쪽 이름(없으면 빈 값, F16), `text` 는 앞 40자.
    프로세스 끝 행(`PROCESS_END`)에서 큐를 비운다 — 끈 세션의 못 읽은 글은 그 프로세스와 함께 사라졌고, 남겨 두면 이어 띄운
    세션의 dequeue 가 그 글을 빼 읽은 글이 안 읽은 글로 남는다(합격 측정 D4 — 기록은 이어 띄워도 한 파일이다)."""
    q = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        if r.get("type") == PROCESS_END:
            q.clear()
            continue
        if r.get("type") != "queue-operation":
            continue
        op = _queue_op(r)
        kind = op["op"]
        if kind == "enqueue":
            who, text = _unread_line(op["content"], op["mid"])
            q.append({"mid": op["mid"], "who": who, "text": text, "ts": op["ts"]})
        elif kind in ("dequeue", "remove") and q:
            i = next((k for k, e in enumerate(q) if op["mid"] and e["mid"] == op["mid"]), 0) if kind == "remove" else 0
            q.pop(i)
        elif kind == "popAll":
            q.clear()
    return q


def _result_text(b):
    c = b.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(x.get("text") for x in c if isinstance(x, dict) and isinstance(x.get("text"), str))
    return ""


def _result_images(b):
    """도구 결과 블록 안의 그림 블록 수 — `content` 가 목록일 때 `type == "image"` 인 것."""
    c = b.get("content")
    return sum(1 for x in c if isinstance(x, dict) and x.get("type") == "image") if isinstance(c, list) else 0


_OPEN_RE = re.compile(r"<(cross-session-message|agent-message)\b([^>]*)>")
_FROM_RE = re.compile(r'\bfrom="([^"]*)"')


def _unwrap(s, origin):
    """CLI 가 두른 태그의 속 글, 두른 것이 아니면 None. 태그의 `from` 이 그 행 `origin.from` 과 같을 때만 벗긴다 — 본문이 그 태그로 시작하는 글은
    남긴다. 닫는 태그는 마지막 것이라 본문 속의 같은 글자도 남는다(실측 169건 모두 `origin.body` 와 같다, 2027-01-01)."""
    m = _OPEN_RE.match(s)
    sent = str((origin or {}).get("from") or "") if isinstance(origin, dict) else ""
    who = _FROM_RE.search(m[2]) if m else None
    if not who or not sent or sent == "unknown" or html.unescape(who[1]) != sent:
        return None
    i = s.rfind(f"</{m[1]}>")
    return (s[m.end():] if i < m.end() else s[m.end():i]).strip()


def strip_peer(text, origin=None):
    """다른 세션 글을 두른 머리 줄과 꼬리 문단을 떼고 strip 한다. 두르지 않은 글은 strip 만. 그 행의 `origin` 을 주면 CLI 가 두른 태그도
    벗긴다(이슈 #20899)."""
    s = text if isinstance(text, str) else ""
    s = s.strip()
    if s.startswith(PEER_HEAD):
        s = s[len(PEER_HEAD):].lstrip()
    inner = _unwrap(s, origin)
    if inner is not None:
        return inner
    i = s.rfind(PEER_TAIL)
    if i >= 0 and (i == 0 or s[i - 1] == "\n"):
        s = s[:i]
    return s.strip()


def _kind_of(row, key="origin"):
    o = row.get(key)
    return str(o.get("kind") or "") if isinstance(o, dict) else ""


def turns(rows):
    """파일 순서 한 번 훑기로 턴 묶음 → `[{key, start, origin, entries, end, tools, last_say, superseded, hook_stop, notes}]`.
    `hook_stop` 은 그 턴 안 `hook_stopped_continuation` 첨부 `{msg, ts}`(`hook_stops` 와 같은 행, 없으면 None) — 턴 끝 줄의
    「턴 멈춤」이 읽는다(설계 5.5).
    새 턴은 도구 결과가 아닌 `user` 행이 열고(턴이 없거나 닫혔거나 그 행 `turnPromptId` 가 있고 지금 key 와 다를 때 — 필드
    없는 옛 기록은 닫히기 전까지 한 묶음), 열린 턴 없이 assistant·첨부가 오면 `"tail"` 이 연다. `system turn_duration` 이 닫는다
    (`end` = `{ts, ms, uuid}`). 터미널 Esc 의 글 행(`INTERRUPT_HEAD` 로 시작, 도구 결과 아님)은 항목이 아니라 열린 턴의 끝이다
    (`end` = `{ts, ms: None, uuid, why: "interrupt"}` — R29, 설계 5.3·5.5 「끊긴 턴」). 끝 행 없는 턴 뒤에 다른 프롬프트가
    새 턴을 열면 — 새 턴을 연 행과 지금 턴을 연 행이 둘 다 `promptId` 를 달고 그 값이 다르면 — 앞 턴에 `superseded` 를
    단다(R31). CLI 는 세션마다 한 프롬프트씩 돌아 다른 프롬프트가 열렸다는 것이 앞 턴이 끝났다는 사건이다. 같은
    `promptId` 로 갈린 두 턴(`!` 명령의 `<bash-input>`·`<bash-stdout>`, isMeta 머리 행)과 어느 한쪽에 값이 없는 턴은 아니다.
    구동기가 턴 밖에서 한 말(`DRIVER_NOTE`, 이슈 #20637)은 턴을 열지 않는다 — 앞의 닫힌 턴의 `notes` 에 담고, 그 턴의 끝과 마지막 답은
    그대로다. 읽은 창이 그 줄에서 시작해 앞 턴이 없으면 항목 없는 닫힌 꼬리 턴(`end` 에 `note`)이 든다.
    항목 꼴과 글 가르기는 이슈 #2112 설계 5.4·5.5. `queue-operation` 은 `_wanted` 를 거치지 않고 `absorbed_mid_turn` 제거
    한 가지만 `mine` 으로 읽는다(그 밖의 큐 행은 항목도 턴도 만들지 않는다)."""
    out, seen, by_id, dead = [], set(), {}, set()
    cur, cur_prompt = None, ""             # 지금 턴과 그 턴을 연 행의 `promptId`(꼬리 턴·값 없는 행은 "")
    last_ctx = None                        # 앞 세션 글의 컨텍스트 사용량(5-4 — 글 시각 옆 「+12K」의 기준)

    def open_turn(key, start, origin, prompt=""):
        nonlocal cur, cur_prompt
        if cur is not None and cur["end"] is None and cur_prompt and prompt and prompt != cur_prompt:
            cur["superseded"] = True
        cur, cur_prompt = {"key": key, "start": start, "origin": origin, "entries": [], "end": None, "tools": 0,
                           "last_say": "", "superseded": False, "hook_stop": None, "proc_end": False, "notes": []}, prompt
        out.append(cur)
        return cur

    def live(ts):
        """항목을 담을 열린 턴 — 없거나 닫혔으면 꼬리 턴."""
        if cur is None or cur["end"] is not None:
            return open_turn("tail", ts, "")
        return cur

    def mine(mid, ts, via):
        if mid and mid not in seen:
            seen.add(mid)
            live(ts)["entries"].append({"t": "mine", "mid": mid, "ts": ts, "via": via})

    for r in rows:
        if isinstance(r, dict) and r.get("type") == PROCESS_END:
            # 열린 턴을 끝난 프로세스가 끊었다(D7) — 결과 없는 도구는 끊긴 채로 둔다. 이어 띄운 세션이 첫 글을 읽을 때 쓰는
            # 가짜 결과(「Tool call interrupted」)와 `<synthetic>` 답은 이 턴에 붙이지 않는다(아래 `dead`)
            if cur is not None and cur["end"] is None:
                cur["proc_end"] = True
                dead.update(e["id"] for e in cur["entries"] if e["t"] == "tool" and not e["end_ts"])
            continue
        if isinstance(r, dict) and r.get("type") == "queue-operation":
            c = r.get("content")
            if r.get("operation") == "remove" and r.get("reason") == "absorbed_mid_turn":
                mine(_mark_of(c), str(r.get("timestamp") or ""), "absorbed")
            continue
        if not _wanted(r):
            continue
        ts = str(r.get("timestamp") or "")
        uid = str(r.get("uuid") or "")
        t = r.get("type")
        if t == "system":
            if r.get("subtype") == DRIVER_NOTE and str(r.get("content") or "").strip():
                e = {"t": "say", "text": str(r["content"]).strip(), "ts": ts, "uuid": uid}
                if cur is None:
                    open_turn("tail", ts, "")["end"] = {"ts": ts, "ms": None, "uuid": uid, "note": True}
                (cur["entries"] if cur["end"] is None else cur["notes"]).append(e)
            elif r.get("subtype") == "turn_duration" and cur is not None and cur["end"] is None:
                cur["end"] = {"ts": ts, "ms": r.get("durationMs"), "uuid": uid}
        elif t == "attachment":
            a = _attachment(r)
            if a.get("type") == "hook_stopped_continuation":
                # 훅이 세운 턴(`hook_stops` 와 같은 행) — 실측은 그 턴의 `turn_duration` 바로 앞이다. 열린 턴에만 단다
                if cur is not None and cur["end"] is None:
                    msg = a.get("message")
                    cur["hook_stop"] = {"msg": msg if isinstance(msg, str) else "", "ts": ts}
                continue
            if a.get("type") != "queued_command" or not isinstance(a.get("prompt"), str):
                continue
            mid = _mark_of(a["prompt"])
            if mid:
                mine(mid, ts, "queued")
                continue
            kind = _kind_of(a)
            if kind in ("human", "peer"):
                who = kind
                text = (strip_peer(a["prompt"], a.get("origin")) if kind == "peer" else a["prompt"].strip())
                if text:
                    live(ts)["entries"].append({"t": "other", "who": who, "text": text, "ts": ts, "uuid": uid,
                                                "origin": dict(a.get("origin") or {})})
        elif t == "user":
            blocks = _blocks(r, "tool_result")
            if r.get("toolUseResult") is not None or blocks:
                for b in _paired(r, "tool_result"):
                    e = by_id.get(b.get("tool_use_id"))
                    if e is not None and b.get("tool_use_id") not in dead:
                        e["end_ts"], e["error"], e["result"] = ts, bool(b.get("is_error")), _result_text(b)
                        e["imgs"] = _result_images(b)
                continue
            text = "\n".join(_texts(r)).strip()
            if text.startswith(INTERRUPT_HEAD) and not r.get("origin"):    # 실데이터 Esc 행 64/64 는 origin 이 없다 — 있으면 사람 글
                if cur is not None and cur["end"] is None:
                    cur["end"] = {"ts": ts, "ms": None, "uuid": uid, "why": "interrupt"}
                continue
            pid = r.get("turnPromptId")
            if cur is None or cur["end"] is not None or (pid and pid != cur["key"]):
                open_turn(str(pid or uid or f"i{len(out)}"), ts, _kind_of(r), str(r.get("promptId") or ""))
            mid = _mark_of(text)
            if mid:
                mine(mid, ts, "user")
                continue
            kind = _kind_of(r)
            origin = r.get("origin") if isinstance(r.get("origin"), dict) else {}
            if kind == "human":
                human_first = r.get("turnPosition") == {"promptIndex": 1, "turnIndex": 1}
                e = {"t": "prompt" if human_first else "other", "text": text, "ts": ts, "uuid": uid}
                if not human_first:
                    e.update(who="human", origin=dict(origin))
            elif kind == "peer":
                e = {"t": "other", "who": "handback" if origin.get("handback") else "peer",
                     "text": strip_peer(text, origin), "ts": ts, "uuid": uid, "origin": dict(origin)}
            elif not kind and not r.get("isMeta"):
                e = {"t": "prompt", "text": text, "ts": ts, "uuid": uid}
            else:
                continue                       # task-notification 등: 항목 없이 턴 `origin` 만
            if e["text"]:
                cur["entries"].append(e)
        elif t == "assistant":
            if cur is not None and cur["proc_end"] and cur["end"] is None and _content_model(r) == SYNTHETIC:
                continue                       # 끊긴 턴 뒤 이어 띄운 세션의 가짜 답 「No response requested.」
            c = _content(r)
            ctx = _ctx_of(r)
            for b in (c if isinstance(c, list) else []):
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and isinstance(b.get("text"), str) and b["text"].strip():
                    e = {"t": "say", "text": b["text"].strip(), "ts": ts, "uuid": uid}
                    if ctx is not None:
                        e["ctx"] = ctx
                        if last_ctx is not None and ctx != last_ctx:      # 한 메시지의 둘째 글은 같은 값이다 — 「+0」 을 적지 않는다
                            e["ctx_d"] = ctx - last_ctx
                        last_ctx = ctx
                    live(ts)["entries"].append(e)
                elif b.get("type") == "tool_use" and not isinstance(b.get("id"), (dict, list)):
                    e = {"t": "tool", "id": b.get("id"), "name": str(b.get("name") or ""),
                         "input": b.get("input") or {}, "ts": ts, "end_ts": "", "error": False, "result": "", "imgs": 0}
                    live(ts)["entries"].append(e)
                    by_id[b.get("id")] = e
    for tn in out:
        tn["tools"] = sum(1 for e in tn["entries"] if e["t"] == "tool")
        tn["last_say"] = next((e["text"] for e in reversed(tn["entries"]) if e["t"] == "say"), "")
    return out


def _epoch(ts):
    """기록의 UTC 시각 글(`…Z`) → 초. 못 읽으면 None."""
    if not isinstance(ts, str) or not ts:
        return None
    try:
        return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _local_epoch(s):
    """채팅 행의 로컬 `%Y-%m-%dT%H:%M:%S` → 초. 못 읽으면 None."""
    try:
        return time.mktime(time.strptime(str(s), "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None


def _utc_iso(epoch):
    """초 → 기록 모양 UTC 글(`YYYY-MM-DDTHH:MM:SS.mmmZ`)."""
    d = datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def read_mids(rows):
    """세션이 읽은 내 글의 표지 → set — `turns` 의 `mine` 항목(표지 든 user 행·queued 첨부·absorbed 제거). 깨우기 일이 첫
    글이 읽혔는지 보는 자리다(설계 5.8)."""
    return {e["mid"] for tn in turns(rows) for e in tn["entries"] if e["t"] == "mine"}


def heard(rows):
    """세션이 읽은 바깥 글 전부(표지가 없는 것도) — user 행, 턴 중에 받은 `queued_command` 첨부, absorbed 제거. 도구 결과와 아직 줄에 선 글은
    아니다."""
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        if r.get("type") == "queue-operation":
            op = _queue_op(r)
            out += [op["content"]] if op["op"] == "remove" and op["reason"] == "absorbed_mid_turn" else []
        elif _wanted(r) and r.get("type") == "attachment":
            a = _attachment(r)
            out += [a["prompt"]] if a.get("type") == "queued_command" and isinstance(a.get("prompt"), str) else []
        elif _wanted(r) and r.get("type") == "user" and not _blocks(r, "tool_result"):
            out.append("\n".join(_texts(r)))
    return out


WHY_HELD_LOST = "받아 둔 글을 못 넘겼다 — 관제소가 다시 떴다"
WHY_KILLED = "세션이 꺼졌다"          # 끄기가 거둔 글의 행 까닭(`sessionctl.kill`) — 사람이 취소한 글과 가른다(이슈 #20705)
WHY_WAKE_LOST = "이어 띄운 세션이 이 글을 읽기 전에 사라졌다"


def _ended_after_enqueue(rows):
    """받음(`enqueue`) 뒤에 프로세스 끝 행(`PROCESS_END`)이 온 표지 → 그 끝 시각(로컬 `HH:MM:SS`, 모르면 "").
    끝 행에는 timestamp 가 없어 `startTime + totalDuration`(ms)으로 잰다. 파일 순서만 본다 — 읽었는지는 부르는 쪽이 먼저 가른다."""
    pending, out = [], {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        if r.get("type") == "queue-operation":
            op = _queue_op(r)
            if op["op"] == "enqueue" and op["mid"]:
                pending.append(op["mid"])
        elif r.get("type") == PROCESS_END and pending:
            st, dur = r.get("startTime"), r.get("totalDuration")
            ok = isinstance(st, (int, float)) and isinstance(dur, (int, float))
            hms = time.strftime("%H:%M:%S", time.localtime((st + dur) / 1000)) if ok else ""
            for m in pending:
                out.setdefault(m, hms)
            pending = []
    return out


def _killed_at(kills, mid):
    """그 표지를 안 읽은 글로 적은 kill 행의 만든 시각(로컬 `HH:MM:SS`) — 없으면 None. detail 을 못 풀면 그 행은 건너뛴다."""
    for k in kills or ():
        try:
            unread = (json.loads(k.get("detail") or "{}") or {}).get("unread") or []
        except (ValueError, AttributeError):
            continue
        if mid in unread:
            return str(k.get("created") or "")[11:19]
    return None


def cancelled(c):
    """사람이 취소한 글인가 — 다른 대화로 옮긴 글 칸의 글(`fate='move'`)과 끄기가 거둔 글(`WHY_KILLED`)은 아니다."""
    return c.get("state") == "withdrawn" and c.get("fate") != "move" and c.get("reason") != WHY_KILLED


def ladders(rows, chats, *, alive, waking=False, forwarding=False, kills=()):
    """보낸 글마다 사다리(보냄 → 받음 → 읽음 → 답) 또는 「전달 안 됨」을 기록에서 계산한다(이슈 #2112 설계 5.3).
    저장하지 않는다 — 그릴 때마다 `turns`·`queue_ops` 를 한 번씩 읽는다. `chats` 는 `issue_session_chat` 행
    (`id`·`mid`·`mode`·`created`·`updated`(로컬 시각)·`state`·`reason`·`resend_of`), `alive` 는 True(산 행) / False(없음) /
    None(못 읽음). `waking`·`forwarding` 은 이 세션의 깨우기 일이 콘솔 메모리에 있나(`sessionwake.running`), `kills` 는
    `session_ctl` kill 행 dict 목록(detail JSON 의 `unread` 표지).
    → `{mid: {st, recv, read, ans, first, branch, why, turn, base, ctx, resent}}`. 시각은 UTC `…Z`, 없으면 None.
    `st` 는 sent·recv·read·ans·old·lost 에 거둔 글 `drop`, 임시 조수에게 준 글 `given`(#20111 판 3, `child` 에 자식 이슈)이 더해진다.
    `ctx` 는 보냄에 붙는 까닭(`waking` 깨우는 중 · `held` 받아 둠 · `after` 턴 끝을 기다림(#2395, `why` 에 행 reason) · `temp` 임시
    조수를 띄우는 중 · `unsure` 임시 조수가 떴는지 모름(`child`) · ""), `resent` 는 취소하지 않은 다른 글의 `resend_of` 가 이 행 id 다(「아래에 다시 보냈다」).
    꼬리 첫 행보다 먼저 만든 withdrawn·failed·held(일 없음) 행은 다른 글처럼 `old` 다 — 도는 일의 held·waking 은 아니다.
    행 상태가 읽음 판정보다 먼저다(설계 5.8): withdrawn → drop(끄기가 거뒀으면 lost) · 기록에 읽힌 적 없는 failed → lost(행 reason) · held 는 넘기기 일이 있으면 받아 둠,
    없으면 lost(콘솔이 다시 떴다 — 메모리 사건이라 `alive` 를 보지 않는다) · waking 은 일이 있을 때만 깨우는 중이고, 일이
    없는 waking 은 판 1 판정으로 떨어진다.
    받음은 첫 `enqueue`(깨우기 글은 행 시각), 읽음은 `turns` 의 첫 `mine` 이다 — `popAll`·`delivered_to_agent` 는 읽음이 아니다.
    `base` 는 「+초」 기준인 그 글의 첫 `enqueue`(ms)다 — 없으면(깨우기 글·꼬리 밖) None 이고 그리는 쪽이 `created` 로
    떨어진다(R28). `created` 는 초 단위로 잘리고 행은 `post()` 뒤에 쓰여 기준이 되면 최대 1초 부풀거나 숫자가 빈다."""
    tns = turns(rows)
    ops = queue_ops(rows)
    reads = {}                                  # mid → (턴, mine 항목 자리)
    for tn in tns:
        for i, e in enumerate(tn["entries"]):
            if e["t"] == "mine":
                reads.setdefault(e["mid"], (tn, i))
    enq = {}
    for o in ops:
        if o["op"] == "enqueue" and o["mid"]:
            enq.setdefault(o["mid"], o["ts"])
    ended = _ended_after_enqueue(rows)
    stamps = [str(r["timestamp"]) for r in rows if isinstance(r, dict) and r.get("timestamp")]
    first_e = _epoch(first_ts(rows))
    last_row = _epoch(stamps[-1]) if stamps else None
    resent = {c.get("resend_of") for c in chats if c.get("resend_of") is not None and not cancelled(c)}     # 취소한 사본은 아래에 없다
    out = {}
    for c in chats:
        mid = c.get("mid")
        if not mid:
            continue
        mode = c.get("mode")
        created_e = _local_epoch(c.get("created"))
        recv_e = _local_epoch(c.get("updated") or c.get("created")) if mode == "resume" else None
        recv = _utc_iso(recv_e) if recv_e is not None else (enq.get(mid) or None)
        lad = {"st": "sent", "recv": recv, "read": None, "ans": None, "first": None, "branch": "", "why": "",
               "turn": None, "base": enq.get(mid) or None, "ctx": "",
               "resent": c.get("id") is not None and c.get("id") in resent}
        state = c.get("state") or "sent"
        aged = created_e is not None and first_e is not None and created_e < first_e
        live_job = (state == "held" and forwarding) or (state == "waking" and waking)
        if aged and state in ("withdrawn", "failed", "held", "given") and not live_job:
            lad["st"] = "old"                   # 꼬리 밖 행 상태 글도 개수로 접는다 — 끝 턴 뒤에 영영 남지 않게(9a 리뷰 I2)
        elif state == "withdrawn":
            # 끄기가 거둔 글은 사람이 취소한 것이 아니다 — 글이 말없이 사라지지 않게 못 보낸 글로 선다(이슈 #20705)
            killed = c.get("reason") == WHY_KILLED
            lad["st"], lad["recv"], lad["why"] = "lost" if killed else "drop", None, WHY_KILLED if killed else ""
        elif state == "failed" and mid not in reads:       # 못 넣었다고 적었어도 읽힌 글은 읽힌 것이다
            lad["st"], lad["recv"], lad["why"] = "lost", None, str(c.get("reason") or "")
        elif state == "held":
            if forwarding:
                lad["recv"], lad["ctx"] = None, "held"
            else:
                lad["st"], lad["recv"], lad["why"] = "lost", None, WHY_HELD_LOST
        elif state == "waking" and waking:
            lad["recv"], lad["ctx"] = None, "waking"
        elif state == "temp":
            # 임시 조수를 띄우는 중(이슈 #20111 판 3) — 이 세션에는 안 넘긴다. 뜻 줄이 「띄우는 중」이다
            lad["recv"], lad["ctx"] = None, "temp"
        elif state == "unsure":
            lad["recv"], lad["ctx"], lad["child"] = None, "unsure", c.get("child_id")
        elif state == "given":
            lad["st"], lad["recv"], lad["child"] = "given", None, c.get("child_id")
        elif state == "after":
            # 끝난 뒤 보내기(이슈 #2395) — 일은 메모리가 아니라 일 표(`chat_after`)에 있어 콘솔이 다시 떠도 산다. 행 reason 은
            # 「멈춤을 걸었다」(멈추고 보내기) 또는 빈 값이고 뜻 줄이 붙여 읽는다
            lad["recv"], lad["ctx"], lad["why"] = None, "after", str(c.get("reason") or "")
        elif mid in reads:
            tn, at = reads[mid]
            lad["read"], lad["turn"] = tn["entries"][at]["ts"], tn["key"]
            after = tn["entries"][at + 1:]
            if tn["end"] and tn["end"].get("why") != "interrupt":
                lad["st"], lad["ans"] = "ans", tn["end"]["ts"]
            elif tn["end"] or alive is False or tn["superseded"] or tn["proc_end"]:
                # 끊긴 턴 — 터미널 Esc 행이 닫았거나(R29) 끝 행 없이 세션이 사라졌거나 다른 프롬프트가 다음 턴을 열었다(R31)
                # 거나 끝 행 없이 프로세스가 끝났다(D7 — 깨운 세션이 다시 살아도 그 턴은 끊겼다).
                # 꺼진 세션은 카드에 답할 수 없다 — 카드보다 끊김이 먼저다(R17)
                lad["st"], lad["branch"] = "read", "cut"
                lad["first"] = next((e["ts"] for e in after if e["t"] == "say"), None)
            elif any(e["t"] == "tool" and e["name"] == ASK_TOOL and not e["end_ts"] for e in after):
                lad["st"], lad["branch"] = "read", "card"
            else:
                lad["st"] = "read"
                lad["first"] = next((e["ts"] for e in after if e["t"] == "say"), None)
        elif created_e is not None and first_e is not None and created_e < first_e:
            lad["st"] = "old"                   # 꼬리 밖 — 개수로 접는다
        elif recv and alive is not False and mode != "resume" and mid in ended:
            # 받은 뒤 그 프로세스가 끝났다(D4 규칙 — 끝난 프로세스의 큐 글은 뒤에서 안 읽힌다). 깨워 세션이 다시 살아도
            # 「받음 · 큐에 있다」로 되돌리지 않는다 — 되돌리면 「다시 보내기」 옛 글이 제 사본 앞으로 못 옮겨 간다
            at = _killed_at(kills, mid)
            lad["st"], lad["why"] = "lost", (f"관제소가 세션을 껐다({at})" if at is not None
                                             else f"세션이 이 글을 읽기 전에 멈췄다({ended[mid]})")
        elif alive is None:
            lad["st"] = "recv" if recv else "sent"
        elif mode == "resume":
            # #2030(계획 P1) — 깨우기 일은 레지스트리에서 그 sid 를 보거나 기록이 자란 뒤에만 `sent` 를 쓴다. 그래서 `sent` 인
            # resume 행은 이미 등록을 지났고 「읽음 없음 + 산 행 없음」이 사건이다(기록 행 비교를 걷었다)
            if alive is False:
                lad["st"], lad["why"] = "lost", WHY_WAKE_LOST
            else:
                # 등록부에 다시 섰어도 이 글을 읽기 전이면, 깨우기 일이 도는 동안은 「깨우는 중」이다(D7 — 이어 띄운 세션은
                # 등록 뒤 30초쯤 지나야 읽는다. 큐 글이 아니라 「지금 도구가 끝나면」이 틀린 말이다)
                lad["st"], lad["ctx"] = "recv", ("waking" if waking else "")
        elif recv and alive is False:
            at = _killed_at(kills, mid)
            if at is not None:
                lad["st"], lad["why"] = "lost", f"관제소가 세션을 껐다({at})"
            else:
                hms = time.strftime("%H:%M:%S", time.localtime(last_row)) if last_row is not None else ""
                lad["st"], lad["why"] = "lost", f"세션이 이 글을 읽기 전에 멈췄다({hms})"
        else:
            lad["st"] = "recv" if recv else "sent"
        out[mid] = lad
    return out


def plan_approved(rows):
    """마지막 `ExitPlanMode` 가 승인됐고 그 뒤로 도구를 부르지 않았나(이슈 #1537) — 「승인 → 마지막 글」만 참이다.
    승인 결과가 「You can now start coding」이라 세션이 구현을 시작하거나 질문 카드·권한 요청을 열 수 있는데, 그 회차는
    설계 끝이 아니다(머지 전 리뷰 Important 1). 답이 아직 없거나(승인 대기) 거절됐거나 호출이 꼬리에 없으면 거짓이다.
    턴이 끝났는지는 여기서 보지 않는다."""
    last = None
    for r in rows:
        if not _wanted(r):
            continue
        for b in _blocks(r, "tool_use"):
            if b.get("name") == PLAN_TOOL:
                last = (b.get("id"), None)
            elif last is not None and last[1]:
                last = (last[0], False)             # 승인 뒤 다른 도구를 불렀다 — 설계 끝이 아니다
        if last is None:
            continue
        for b in _blocks(r, "tool_result"):
            if b.get("tool_use_id") == last[0]:
                last = (last[0], not b.get("is_error") and _result_text(b).lstrip().startswith(PLAN_APPROVED_HEAD))
    return bool(last and last[1])


def _held(rows):
    state = False
    for r in rows:
        if _wanted(r) and r.get("type") == "system" and r.get("subtype") == "informational":
            c = str(r.get("content") or "")
            if c.startswith(HELD_HEAD):
                state = True
            elif c.startswith(RELEASED_HEAD):
                state = False
    return state


# 보낸 글 한 통의 운명(이슈 #2132) — 소켓 쓰기가 성공해도 받는 세션이 `crossSessionInbound: accept` 없이 떴으면 CLI 가
# 그 글을 승인 창에 붙든다. 실측(2026-11-27): 받은 글은 곧바로 `queue-operation`(`enqueue`, `content` 가 보낸 글 그대로)
# 행으로 남고, 붙든 글은 `Held peer message — …; preview: «<글 앞머리>» …` informational 행이 먼저 서며 사람이 승인한
# 뒤에야(`Released …`) enqueue 행이 붙는다. 미리보기는 CLI 가 괄호·대시 같은 글자를 걷어 낸 꼴이라 글자·숫자만 남겨
# 앞머리를 맞춘다 — 시각이 아니라 그 글 자체가 표지다.
DELIVERY_WAIT_S = 2.0
DELIVERY_STEP_S = 0.1
_PREVIEW_RE = re.compile(r"preview: «(.*?)»", re.S)
_DELIVERY_KEY = 40               # 맞출 앞머리 길이(글자·숫자만 센 글자 수)
_DELIVERY_KEY_MIN = 8            # 이보다 짧으면 맞추지 않는다 — 우연히 같은 앞머리가 흔하다


def _key(text):
    return re.sub(r"\W+", "", text or "")


def _delivery_key(text):
    """보낸 글의 표지 — 자리표시(`{wd_bin}` 등)는 실행기가 채운 뒤 나가므로 그 앞까지만 쓴다."""
    return _key((text or "").split("{", 1)[0])[:_DELIVERY_KEY]


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def delivery(rows, text):
    """보낸 뒤 붙은 기록 줄 `rows` 에서 글 `text` 의 운명 — `"held"`(승인 창에 걸렸다)·`"recv"`(세션이 받았다)·
    `""`(아직 모른다). 붙든 행 뒤에 승인(`Released`)이 오면 다시 모름으로 돌아가 뒤따르는 enqueue 를 기다린다."""
    key = _delivery_key(text)
    if len(key) < _DELIVERY_KEY_MIN:
        return ""
    st = ""
    for r in rows:
        if not isinstance(r, dict):
            continue
        if r.get("type") == "system" and r.get("subtype") == "informational":
            c = str(r.get("content") or "")
            if c.startswith(HELD_HEAD):
                m = _PREVIEW_RE.search(c)
                p = _key(m.group(1)) if m else ""
                n = min(len(p), len(key))
                if n >= _DELIVERY_KEY_MIN and p[:n] == key[:n]:
                    st = "held"
            elif c.startswith(RELEASED_HEAD) and st == "held":
                st = ""
            continue
        if any(key in _key(s) for s in _strings(r)):
            return "recv"
    return st


def delivery_mark(sid):
    """보내기 직전 받는 세션 기록의 끝 — `(경로, 크기)`, 기록 파일을 못 찾으면 None(판정하지 않는다)."""
    path = path_sure(sid) if sid else None
    if not path:
        return None
    try:
        return path, os.path.getsize(path)
    except OSError:
        return None


def _rows_after(path, offset):
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read()
    except OSError:
        return []
    return _rows(data.split(b"\n")[:-1])       # 마지막 조각은 빈 글이거나 아직 덜 쓴 줄이다


def watch_delivery(mark, text, *, wait=None, step=DELIVERY_STEP_S, sleep=time.sleep, clock=time.monotonic):
    """보낸 글이 받혔나 붙들렸나를 `wait` 초까지 본다 — `delivery` 의 값. `mark` 가 None 이면 바로 `""`.
    받거나 붙든 행이 서면 곧바로 돌아간다 — 받는 세션은 수 밀리초 안에 enqueue 행을 쓰니 보통 첫 몇 번에 끝난다."""
    if not mark:
        return ""
    path, offset = mark
    end = clock() + (DELIVERY_WAIT_S if wait is None else wait)   # 부를 때 읽는다 — 시험이 상수를 줄인다
    while True:
        st = delivery(_rows_after(path, offset), text)
        if st or clock() >= end:
            return st
        sleep(step)


def limit_hit(rows):
    """마지막 assistant 줄이 계정 한도 안내면 `{"window": "session"|"weekly", "resets": "<글 그대로>", "uuid": 줄 uuid,
    "at": 줄 timestamp}`, 아니면 None. uuid·at 은 줄에 없으면 빈 글(이슈 #20275 — 한도 깨우기가 줄 단위로 한 번만 깨운다).
    `isApiErrorMessage` 가 서 있는 줄만 본다 — 사람·모델이 쓴 글에 같은 낱말이 있어도 한도가 아니다.
    그 뒤에 assistant 답이 이어졌으면(사람이 다시 말을 걸어 풀렸다) 마지막 줄이 아니라 None 이다. 세션이 끝난
    뒤에도 판정이 남아야 해서 `block` 과 따로 부른다(`block` 은 끝난 세션에 `gone` 을 먼저 낸다)."""
    last = next((r for r in reversed(rows) if _wanted(r) and r.get("type") == "assistant"), None)
    if last is None or last.get("isApiErrorMessage") is not True:
        return None
    m = LIMIT_RE.match("\n".join(_texts(last)).strip())
    return {"window": m.group(1), "resets": m.group(2), "why": "limit",
            "uuid": str(last.get("uuid") or ""), "at": str(last.get("timestamp") or "")} if m else None


def login_hit(rows):
    """마지막 assistant 줄이 로그인 끊김 안내(`isApiErrorMessage` + 글이 `Please run /login` 으로 시작)면 `{"at": 줄 timestamp,
    "uuid": 줄 uuid, "why": "login"}`, 아니면 None(이슈 #20290, 설계서 4.3). 그 뒤 assistant 답이 이어졌으면 None — `limit_hit` 과
    같은 규칙이다. 한도와 같은 갈래(`block == "limit"`)에 까닭 `login` 으로 선다."""
    last = next((r for r in reversed(rows) if _wanted(r) and r.get("type") == "assistant"), None)
    if last is None or last.get("isApiErrorMessage") is not True:
        return None
    if not "\n".join(_texts(last)).strip().startswith(LOGIN_PREFIX):
        return None
    return {"at": str(last.get("timestamp") or ""), "uuid": str(last.get("uuid") or ""), "why": "login"}


def limit_case(rows):
    """한도(`limit_hit`)나 로그인 끊김(`login_hit`) 중 선 쪽, 없으면 None. 둘 다 마지막 assistant 줄 하나를 보므로 겹치지 않는다."""
    return limit_hit(rows) or login_hit(rows)


def _spoken_after_limit(rows):
    """한도 글(마지막 assistant 줄) 뒤에 user 줄이 이어졌나 — 사람이 다시 말을 걸어 세션이 도는 중이다."""
    i = max((n for n, r in enumerate(rows) if _wanted(r) and r.get("type") == "assistant"), default=-1)
    return any(_wanted(r) and r.get("type") == "user" for r in rows[i + 1:])


spoken_after_limit = _spoken_after_limit       # 공개 이름 — batch 의 push 세션 판정이 쓴다(이슈 #20307)


def card_question(rows):
    t = card_tool(rows)
    if not t:
        return ""
    qs = (t[1] or {}).get("questions") or []
    q = str((qs[0] or {}).get("question") or "") if qs and isinstance(qs[0], dict) else ""
    return next((x.strip() for x in q.splitlines() if x.strip()), "")


def perm_wait(status, waiting_for):
    """등록부가 「권한 요청을 기다린다」고 말하나(이슈 #20020) — subagent 의 요청은 부모 기록에 열린 도구가 없어 이것이 근거다."""
    return status == "waiting" and str(waiting_for or "").startswith("permission")


def owner_of(rows):
    """세션을 연 계정 `(accountUuid, organizationUuid)` — 기록의 마지막 `session-owner` 행(Claude Code 2.1.347 실측, 관제소 이슈
    #20450). 승인 뒤 계속 도는 세션도 이 행은 옛 계정 그대로다. 없으면 `("", "")`."""
    r = next((r for r in reversed(rows) if isinstance(r, dict) and r.get("type") == "session-owner"), None) or {}
    return str(r.get("accountUuid") or ""), str(r.get("organizationUuid") or "")


_LOGIN = {"key": None, "val": None}
_NO_LOGIN = {"uuid": "", "org": "", "moves": frozenset()}


def login_now(path=None):
    """이 머신의 지금 Claude 로그인 — `.claude.json`(`CLAUDE_CONFIG_DIR` 또는 홈)의 oauthAccount 와 이동 승인
    (`approvedAccountMoves` 의 참 키들) → `{"uuid", "org", "moves"}`. 못 읽으면 빈 값. 파일이 수백 KB 라 (mtime, 크기)가 같으면
    앞서 읽은 값을 쓴다."""
    path = path or os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~"), ".claude.json")
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
        val = _LOGIN["val"] if _LOGIN["key"] == key else None
        if val is None:
            with open(path, encoding="utf-8") as f:
                data = json.load(f) or {}
            acc = data.get("oauthAccount") if isinstance(data.get("oauthAccount"), dict) else {}
            mv = data.get("approvedAccountMoves") if isinstance(data.get("approvedAccountMoves"), dict) else {}
            val = {"uuid": str(acc.get("accountUuid") or ""), "org": str(acc.get("organizationUuid") or ""),
                   "moves": frozenset(k for k, v in mv.items() if v is True)}
            _LOGIN.update(key=key, val=val)
        return val
    except (OSError, ValueError, AttributeError):
        return _NO_LOGIN


def acct_dialog(owner, status, waiting_for, login):
    """세션이 계정 확인 창(「This session belongs to another account」)에 걸렸나(관제소 이슈 #20450). 등록부가 창을 열고
    기다린다고 말하고(`waiting` + `dialog …`), 세션을 연 계정(`owner`, `owner_of` 의 답)이 지금 로그인(`login`, `login_now` 꼴)과 다르며, 그
    이동이 승인돼 있지 않을 때다 — 승인된 이동이면 그 창은 안 뜨니 열린 창은 다른 창이다. 어느 하나를 모르면 아니다."""
    if status != "waiting" or not str(waiting_for or "").startswith("dialog") or not login:
        return False
    own, oorg = owner
    if not (own and login.get("uuid")) or own == login["uuid"]:
        return False
    return f"login:{own}:{oorg}>login:{login['uuid']}:{login.get('org') or ''}" not in (login.get("moves") or ())


def block(rows, *, live, status, state, asked, waiting_for="", login=None):
    """줄에서 바로 재는 `block_of`."""
    return block_of(tail_state(rows), live=live, status=status, state=state, asked=asked, waiting_for=waiting_for, login=login)


def block_of(s, *, live, status, state, asked, waiting_for="", login=None):
    """spec 7.3. `s` 는 `TailState`. 위에서부터 먼저 맞는 것이 이긴다. asked 가 거짓이면 파일 근거(held·limit·card)만. `waiting_for` 는
    등록부가 말한 기다림의 까닭(`sessguard.registry_rows`)이다. `login` 은 지금 로그인(`login_now` 꼴) — 주면 계정 확인 창
    갈래(`acct`, 이슈 #20450)를 잰다."""
    if asked and not live:
        return "gone"
    if s.held:
        return "held"
    if s.limit and not (status == "busy" and s.spoken):
        return "limit"
    if s.open_name == ASK_TOOL or (s.open_name is None and s.late):
        return "card"                   # 마감으로 닫힌 카드도 답을 기다린다(이슈 #2391)
    if not asked:
        return "idle"
    if status == "busy":
        return "busy"
    if acct_dialog(s.owner, status, waiting_for, login):
        return "acct"
    if status == "waiting" and (s.open_name is not None or perm_wait(status, waiting_for)):
        return "perm"
    if state == "blocked" and s.last_text:
        return "ask"
    return "idle"


def _ms(iso):
    """기록의 UTC 시각 글 → epoch 밀리초(int). 못 읽으면 None."""
    sec = _epoch(iso)
    return None if sec is None else int(round(sec * 1000))


def _last_ts(rows, pred=None):
    for r in reversed(rows):
        if isinstance(r, dict) and r.get("timestamp") and (pred is None or pred(r)):
            return r["timestamp"]
    return None


def _last_texts(rows):
    """user·assistant 행만 놓고 마지막이 assistant 행이면 그 text 블록들, 아니면 빈 목록."""
    last = next((r for r in reversed(rows) if _wanted(r) and r.get("type") in ("user", "assistant")), None)
    return _texts(last) if last is not None and last.get("type") == "assistant" else []


def _ends_with_say(rows):
    """user·assistant 행만 놓고 마지막이 글(비지 않은 text 블록)을 단 assistant 행인가."""
    return any(t.strip() for t in _last_texts(rows))


class TailState(NamedTuple):
    """`now_line` 과 `block` 이 기록의 줄에서 읽는 것 전부(이슈 #20676). 줄만 보고 정해져, 기록이 안 바뀌었으면 다시 안 읽고 다른 PC 가
    뽑은 것도 쓴다. 여러 곳이 함께 쥐므로 `tool` 과 `limit` 을 고치지 마라."""
    last_ts: object          # 시각이 있는 마지막 줄의 그 글(온갖 갈래의 줄을 센다), 없으면 None
    tool: object             # `open_tool_at` 의 답
    open_name: object        # `_open_tool` 의 도구 이름 — 프로세스가 끊은 도구도 센다. 없으면 None(이름 없는 도구는 "")
    turn_start: object       # 마지막 턴(`turns`)을 연 시각 글. 턴이 없거나 `turn_kind` 가 있으면 None — 꼬리의 시작은 읽은 창을 따라 움직인다
    turn_end: object         # 그 턴이 닫힌 시각 글, 안 닫혔으면 None(닫혔는데 시각이 없으면 "")
    turn_kind: str           # "" · `tail`(꼬리에서 시작해 여는 줄을 모른다) · `cut`(프로세스 끝이 끊었다)
    say: bool                # 마지막 user·assistant 줄이 비지 않은 글을 단 답인가
    last_text: bool          # 같은 줄에 text 블록이 있나 — 빈 글도 센다(`block` 의 `ask` 가 그렇다)
    held: bool               # `_held`
    limit: object            # `limit_case` 의 답
    spoken: bool             # `_spoken_after_limit`
    late: bool               # `late_card` 가 있나
    owner: tuple             # `owner_of` 의 답

    def to_json(self):
        return dict(self._asdict(), owner=list(self.owner))

    @classmethod
    def from_json(cls, d):
        return cls(**dict(d, owner=tuple(d["owner"])))


def tail_state(rows):
    t, tn, texts = _open_tool(rows), (turns(rows) or [None])[-1], _last_texts(rows)
    end = tn["end"] if tn else None
    kind = "" if not tn else "tail" if tn["key"] == "tail" else "cut" if tn["proc_end"] else ""
    return TailState(last_ts=_last_ts(rows), tool=open_tool_at(rows), open_name=t[0] if t else None,
                     turn_start=tn["start"] if tn and not kind else None, turn_end=end["ts"] if end else None, turn_kind=kind,
                     say=any(x.strip() for x in texts), last_text=bool(texts), held=_held(rows), limit=limit_case(rows),
                     spoken=_spoken_after_limit(rows), late=late_card(rows) is not None, owner=owner_of(rows))


def _shape(r):
    """`tail_next` 가 가르는 줄의 꼴 → (user·assistant 줄인가, tool_use 블록들, 비지 않은 글이 있나)."""
    if not _wanted(r) or r.get("type") not in ("user", "assistant"):
        return False, [], False
    return True, _paired(r, "tool_use"), any(t.strip() for t in _texts(r))


def _stray(r):
    """도구 짝을 이어서는 못 맞추는 줄인가 — user·assistant 가 아닌 줄에 든 호출과 결과, 글이 아니거나 빈 id."""
    if not _wanted(r):
        return False
    ids = [b.get("id") for b in _blocks(r, "tool_use")] + [b.get("tool_use_id") for b in _blocks(r, "tool_result")]
    return bool(ids) and (r.get("type") not in ("user", "assistant") or not all(isinstance(i, str) and i for i in ids))


def tail_marks(s, rows, ats):
    """`tail_state(rows)` 의 답 `s` 가 기대는 줄들의 자리 `{이름: 파일 안 위치}` — `ats` 는 줄마다의 위치다. 읽는 창의 머리가 이 가운데 하나라도
    지나가면 답이 달라질 수 있다. 뒤에 붙은 줄만으로 답을 이을 수 없는 상태(붙들림, 한도, 질문 카드, 끊긴 턴)면 None 이다."""
    if s.held or s.limit or s.late or s.turn_kind == "cut" or s.open_name == ASK_TOOL or (s.tool is None) != (s.open_name is None):
        return None
    out = {}
    last = pin = None                           # 꼬리에서 시작한 턴 — 앞의 `entry` 줄이 창을 나가면 그 뒤의 사람 글이 턴을 여는 줄이 된다
    closed = loose = vague = False              # 큐 글이 연 꼬리의 턴에 사람 글이 이어졌나 — 그 큐 글이 정말 열었는지는 안 가린다
    for r, at in zip(rows, ats):
        talk, uses, said = _shape(r)
        if r.get("timestamp"):
            out["ts"] = at
        if _stray(r):
            return None
        if talk:
            out["talk"] = at
            if uses and s.open_name is not None:
                out["use"] = at
            if r["type"] == "assistant" and (uses or said):
                out["entry"] = last = at
                if closed:
                    pin, closed, vague = None, False, False
            elif r["type"] == "user" and r.get("toolUseResult") is None and not _blocks(r, "tool_result"):
                if closed or last is None:
                    last, pin, closed, vague = at, None, False, loose
                elif pin is None:
                    pin = last
                if s.turn_start is not None and "turn" not in out and str(r.get("timestamp") or "") == s.turn_start:
                    out["turn"] = at
        elif r.get("type") == "session-owner":
            out["owner"] = at
        elif _wanted(r) and r.get("subtype") == "turn_duration":
            closed, loose = True, False
        elif _attachment(r).get("type") == "queued_command" or r.get("reason") == "absorbed_mid_turn":
            loose = True
    if s.turn_start is not None and "turn" not in out or s.turn_kind and (vague or "entry" not in out):
        return None
    if s.turn_kind and pin is not None:
        out["turn"] = pin
    return out


def tail_next(s, marks, rows, ats):
    """`tail_state` 의 답 `s` 와 `tail_marks` 의 답 `marks` 에 그 뒤에 붙은 `rows`(위치 `ats`)를 이은 `(답, 자리)` — 꼬리를 처음부터 다시 읽은
    것과 같다. 흔한 줄(도는 턴의 도구 호출과 결과와 글, 턴의 끝, 닫힌 턴 뒤의 새 글)만 잇고, 그 밖의 줄이 있으면 None 이다(다시 읽는다)."""
    if marks is None:
        return None
    start, end, turn = s.turn_start, s.turn_end, s.turn_kind
    last_ts, tool, say, last_text, spoken, owner, marks = s.last_ts, s.tool, s.say, s.last_text, s.spoken, s.owner, dict(marks)
    for r, at in zip(rows, ats):
        kind, ts, going = r.get("type"), str(r.get("timestamp") or ""), end is None and (start is not None or turn != "")
        if r.get("timestamp"):
            last_ts, marks["ts"] = r["timestamp"], at
        if kind == PROCESS_END or kind == "queue-operation" and not going and r.get("reason") == "absorbed_mid_turn":
            return None
        if kind == "session-owner":
            owner, marks["owner"] = owner_of([r]), at
        if _stray(r):
            return None
        if not _wanted(r):
            continue
        if kind == "system":
            if r.get("subtype") in ("informational", DRIVER_NOTE):
                return None                     # 붙들림 표지, 턴 밖에서 한 말
            if r.get("subtype") == "turn_duration" and going:
                end = ts
            continue
        if kind == "attachment":
            if not going and _attachment(r).get("type") == "queued_command":
                return None                     # 턴을 열 수 있다
            continue
        _talk, uses, said = _shape(r)
        results = _blocks(r, "tool_result")
        if kind == "user" and r.get("toolUseResult") is None and not results:
            if going or uses or "\n".join(_texts(r)).strip().startswith(INTERRUPT_HEAD):
                return None                     # 도는 턴에 온 글은 새 턴일 수도 아닐 수도 있다
            start, end, turn, marks["turn"] = ts, None, "", at
        elif not going or kind == "assistant" and (
                results or r.get("isApiErrorMessage") is True or any(str(b.get("name") or "") == ASK_TOOL for b in uses)):
            return None
        if tool is not None and any(b.get("tool_use_id") == tool["id"] for b in results):
            tool = None
            del marks["use"]
        if uses:
            b = uses[-1]
            tool = {"id": b.get("id"), "name": str(b.get("name") or ""), "input": b.get("input") or {}, "ts": ts}
            marks["use"] = at
        mine = kind == "assistant"
        say, last_text, spoken, marks["talk"] = mine and said, mine and bool(_texts(r)), not mine, at
        if mine and (uses or said):
            marks["entry"] = at
    return s._replace(last_ts=last_ts, tool=tool, open_name=tool["name"] if tool else None, turn_start=start, turn_end=end, turn_kind=turn,
                      say=say, last_text=last_text, spoken=spoken, owner=owner), marks


def now_line(rows, *, reg, has_file=True, ask_state="", perm_pending=False, perm_open=False, perm_answered=False, pending=False,
             waking_t0=None, stop=False, killing=False, machine=None, want=None):
    """줄에서 바로 재는 `now_of`."""
    return now_of(tail_state(rows), reg=reg, has_file=has_file, ask_state=ask_state, perm_pending=perm_pending, perm_open=perm_open,
                  perm_answered=perm_answered, pending=pending, waking_t0=waking_t0, stop=stop, killing=killing, machine=machine, want=want)


def now_of(s, *, reg, has_file=True, ask_state="", perm_pending=False, perm_open=False, perm_answered=False, pending=False,
           waking_t0=None, stop=False, killing=False, machine=None, want=None):
    """세션이 지금 하는 일 한 줄의 판정(이슈 #2112 설계 5.2). `s` 는 `TailState`. 위에서부터 먼저 맞는 것이 이긴다.
    `perm_open` 은 이 세션(그 안의 subagent 포함)의 권한 요청이 승인 화면에서 답을 기다리나 — 등록부가 `busy` 여도 `perm` 이다(이슈
    #20020). `perm_pending` 은 그 요청이 닫혔어도 보기를 그릴 행이 있나, `perm_answered` 는 방금 답을 받아 등록부의 기다림이 늦었나다.
    `reg` 는 그 세션 레지스트리 행(`status`·`status_at`·`waiting_for`), `{}` 는 산 행 없음, None 은 못 읽음. `waking_t0` 는 이 세션의
    깨우기 일이 도는 동안 그 `waking` 행의 만든 시각(epoch ms) — 산 행이 없어도, 등록된 뒤 일이 `sent` 를 쓰기까지도
    「깨우는 중」이다. `stop` 은 멈춤 표식이 있나, `killing` 은 끄기 요청 뒤 산 행이 아직 있나(`sessionctl.killing`).
    → `{kind, tool, turn_t0, at, pending, limit, sub}` — 시각은 모두 epoch 밀리초 또는 None, `tool` 은 `open_tool_at` 꼴.
    `sub` 는 busy 의 「멈추는 중」(`stop`)·「끄는 중」(`kill`), idle 의 「멈춤」(`stopped`), 그 밖 `""`. 설계 표 차례대로
    `machine` 은 세션이 기다리는 기계 일이나 다른 세션(`machinewait.Wait`, 이슈 #20142·#20698) — 막혔다고 적고 쉬는 세션이면 `ask` 대신 그
    종류(`merge`·`push`·`peer`)다. `want` 는 그 세션이 글로 물은 문장(`stuck.Read`) — 빈 글이면 묻지 않은 것이라 `ask` 대신 `still` 이다.
    「멈추는 중」(busy + 표식)이 「끄는 중」 위다(F10). 「끄는 중」은 busy 가 아니어도(쉬는 세션을 끄는 중) 선다."""
    def K(kind, **kw):
        return {"kind": kind, "tool": None, "turn_t0": None, "at": None, "pending": False, "limit": None, "sub": "",
                **kw}

    def busy(sub):
        t0 = _ms(s.turn_start) if s.turn_end is None and not s.turn_kind else None
        return K("busy", tool=t, turn_t0=t0 if t0 is not None else (reg.get("status_at") or None), sub=sub)

    if reg is None:
        return K("unknown")
    if not reg:
        if waking_t0 is not None:
            return K("waking", at=waking_t0)
        return K("gone", at=_ms(s.last_ts)) if has_file else K("new")
    if waking_t0 is not None:
        return K("waking", at=waking_t0)
    t, st = s.tool, reg.get("status") or ""
    if t and t["name"] == ASK_TOOL:
        return K("card", tool=t)
    if perm_open:
        return K("perm", tool=t if st == "waiting" else None)
    if st == "waiting" and perm_answered:
        return busy("")
    if st == "waiting":
        if t:
            return K("perm" if perm_pending else "perm_term", tool=t)
        return K("perm_term" if perm_wait(st, reg.get("waiting_for")) else "wait")
    if st == "idle" and ask_state == "blocked" and s.say:
        if (machine or want == "") and not (s.held or s.limit or s.late):
            return busy("kill") if killing else K(machine.kind, wait=machine) if machine else K("still")
        if not s.limit:                   # 한도·로그인 끊김 글로 선 세션은 물음이 아니라 아래 한도 갈래다(이슈 #20290, `block` 차례)
            return K("ask")
    if s.held:
        return K("held")
    if s.limit and not (st == "busy" and s.spoken):          # 로그인 끊김도 같은 갈래(이슈 #20290)
        return K("limit", limit=s.limit)
    if st == "busy" and stop:
        return busy("stop")
    if killing:
        return busy("kill")
    if st == "busy":
        return busy("")
    if st == "idle":
        # 마지막 턴이 닫혔을 때만(turn_duration 또는 Esc 행) 그 끝 시각 — 끝 행이 아직 안 쓰였으면(등록부가 먼저 idle)
        # 앞 턴의 끝 시각이 아니라 시각 없음이다(R29·Task 11 (b)). 끝 행이 오면 기록 stat 이 도장을 움직여 다시 그린다.
        return K("idle", at=_ms(s.turn_end), pending=pending, sub="stopped" if stop else "")
    return K("shell" if st == "shell" else "unknown")


def signal(rows, subs):
    """세션이 마지막으로 움직인 때와 지금 기다리는 것 — 사실만 싣고 「조용함」 판정은 화면이 한다(이슈 #20026). 문턱은 새 줄 없이
    시간만 흘러도 넘어가 서버가 판정하면 늦는다.
    → `{row, ended, tools}` 에 안 끝난 하위 작업(`subs` — `subagents(path)` 결과)이 있을 때만 `subs`. 시각은 epoch 밀리초 또는 None.
    `row` 는 본 세션이 쓴 행(`_wanted`)의 가장 늦은 시각이다. 큐에 글이 들어온 행은 세지 않는다 — 세면 멈춘 세션에 글을 보낼
    때마다 살아 보인다. 파일의 마지막 행이 아닌 것은 큐 글 첨부가 보낸 때의 시각을 달고 늦게 쓰여서다(실측 2026-12-07, 기록
    400개에서 60초 넘게 되돌아간 행 17). `ended` 는 마지막 턴이 닫힌 시각(열려 있으면 None), `tools` 는 열린 도구 전부인데
    끝난 턴의 것은 뺀다 — Esc 로 끊겼거나 다른 프롬프트에 밀린 턴의 도구는 결과가 영영 안 와, 실으면 가장 오래 도는 도구로 남는다.
    `subs` 의 `sig`·`tool` 은 가장 최근에 쓴 하위 작업 것이고 `tool` 은 그 안에서 가장 오래 도는 도구다."""
    ts = turns(rows)
    last = ts[-1] if ts else None
    cut = {e["id"] for t in ts if t["end"] or t["superseded"] or t["proc_end"] for e in t["entries"] if e["t"] == "tool"}
    out = {"row": _ms(max((str(r["timestamp"]) for r in rows if _wanted(r) and r.get("timestamp")), default="")),
           "ended": _ms(last["end"]["ts"]) if last and last["end"] else None,
           "tools": [{"id": t["id"], "name": t["name"], "t0": _ms(t["ts"])} for t in open_tools(rows) if t["id"] not in cut]}
    if subs:
        s = max(subs, key=lambda x: x["mtime"])
        t = s["tools"][0] if s["tools"] else None
        out["subs"] = {"n": len(subs), "sig": int(round(s["mtime"] * 1000)),
                       "tool": {"name": t["name"], "t0": _ms(t["ts"])} if t else None}
    return out


SUB_TAIL_BYTES = 64 * 1024
_META_MEMO = {}                    # (meta 경로, mtime_ns) → meta dict. 끝난 meta 는 안 바뀐다.
_META_MEMO_MAX = 4096


def _meta_of(path):
    """서브에이전트 meta.json → dict, 못 읽으면 None. 읽기만 한다."""
    try:
        mt = os.stat(path).st_mtime_ns
    except OSError:
        return None
    hit = _META_MEMO.get((path, mt))
    if hit is None:
        try:
            with open(path, encoding="utf-8") as f:
                hit = json.load(f)
        except (OSError, ValueError):
            return None
        if not isinstance(hit, dict):
            return None
        if len(_META_MEMO) >= _META_MEMO_MAX:
            _META_MEMO.clear()
        _META_MEMO[(path, mt)] = hit
    return hit


def _unfinished(path):
    """기록 파일 옆 `<세션>/subagents/` 의 끝나지 않은 서브에이전트 → [(id, meta, jsonl 경로)]."""
    base = glob.escape(os.path.splitext(path)[0])
    out = []
    for mp in sorted(glob.glob(base + "/subagents/agent-*.meta.json")):
        meta = _meta_of(mp)
        if meta is None or meta.get("finished") is True:
            continue
        name = os.path.basename(mp)
        out.append((name[len("agent-"):-len(".meta.json")], meta, mp[:-len(".meta.json")] + ".jsonl"))
    return out


def subagents(path):
    """세션이 띄워 아직 안 끝난 배경 서브에이전트 → `[{id, desc, tool, tools, mtime}]`, 짝 기록 mtime 새것부터.
    `tool` 은 그 기록 꼬리(`SUB_TAIL_BYTES`)의 도는 도구(`open_tool_at`)이고 없으면 None, `tools` 는 도는 도구 전부
    (`open_tools`, `signal` 이 읽는다). 읽기만 한다."""
    out = []
    for aid, meta, jp in _unfinished(path):
        desc = str(meta.get("description") or meta.get("agentType") or "")
        try:
            mt = os.stat(jp).st_mtime
        except OSError:
            # 짝 기록이 아직 없는 막 뜬 서브에이전트 — 「생각하는 중」으로 싣는다(meta mtime)
            try:
                mt = os.stat(jp[:-len(".jsonl")] + ".meta.json").st_mtime
            except OSError:
                continue
            out.append({"id": aid, "desc": desc, "tool": None, "tools": [], "mtime": mt})
            continue
        rows = tail_rows(jp, SUB_TAIL_BYTES)
        out.append({"id": aid, "desc": desc, "tool": open_tool_at(rows, sidechain=True),
                    "tools": open_tools(rows, sidechain=True), "mtime": mt})
    return sorted(out, key=lambda s: s["mtime"], reverse=True)


def subagent_stamp(path):
    """끝나지 않은 서브에이전트마다 `(id, 기록 mtime_ns, 크기)` — 조각 변경 stamp 에 든다."""
    out = []
    for aid, _meta, jp in _unfinished(path):
        try:
            st = os.stat(jp)
        except OSError:
            out.append((aid, 0, 0))             # 짝 기록 전 — 생기면 도장이 움직인다
            continue
        out.append((aid, st.st_mtime_ns, st.st_size))
    return tuple(out)


def scan(path):
    """대화 기록 **전체**를 한 번 읽어 지난 질문 카드·Skill 호출·Agent 발사·Write 경로를 짝짓는다
    (이슈 #1024 spec 5.4 — 시안 v6 자료 스크립트 `transcript()` 를 옮겼다). 꼬리가 아니라 통째인
    이유: 회차의 첫 단계(설계 스킬 등)는 512KB 꼬리 밖에 있다. 통째 훑기 실측 p90 15ms·최대 54ms.

    카드는 assistant `tool_use`(AskUserQuestion)가 열고, 같은 id 의 `tool_result` 가 닫는다. 결과가
    `is_error` 거나 `toolUseResult` 가 dict 가 아니면 사람이 답을 고르지 않고 닫은 것(되물음)이다.
    → dict, 파일이 없거나 못 읽으면 None(「없다」가 아니라 「못 읽었다」)."""
    try:
        f = open(path, encoding="utf-8", errors="replace")
    except (OSError, TypeError):
        return None
    with f:
        return scan_more(None, f)


def scan_more(got, lines):
    """앞서 읽은 답 `got`(`scan` 꼴, 처음이면 None)에 그 뒤의 줄 글 `lines` 를 더한 답 — 처음부터 읽은 답과 같다. `got` 은 고치지 않는다."""
    got = got or {"cards": [], "skills": [], "agents": [], "writes": [], "first": "", "last": ""}
    skills, agents, writes, first, last = *(list(got[k]) for k in ("skills", "agents", "writes")), got["first"], got["last"]
    # 열린 카드는 답도 되물음도 없는 것이다. 닫은 줄에 시각이 없으면 `close` 가 비어 그것으로는 못 가른다
    cards = [c for c in got["cards"] if c["rejected"] or c["answers"] is not None]
    opened = {c["id"]: dict(c) for c in got["cards"] if not c["rejected"] and c["answers"] is None}
    for line in lines:
        try:
            r = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not _wanted(r):
            continue
        ts = str(r.get("timestamp") or "")
        if ts:
            first = first or ts
            last = ts
        for b in _blocks(r, "tool_use"):
            name, inp = str(b.get("name") or ""), b.get("input") or {}
            if name == ASK_TOOL:
                if b.get("id") and not isinstance(b["id"], (dict, list)) and b["id"] not in opened \
                        and all(c["id"] != b["id"] for c in cards):
                    opened[b["id"]] = {"id": b["id"], "open": ts, "close": "", "input": inp,
                                       "answers": None, "rejected": False}
            elif not isinstance(inp, dict):
                continue
            elif name == SKILL_TOOL:
                skills.append({"at": ts, "name": str(inp.get("skill") or "")})
            elif name == AGENT_TOOL:
                agents.append({"at": ts, "type": str(inp.get("subagent_type") or ""),
                               "bg": bool(inp.get("run_in_background"))})
            elif name == WRITE_TOOL and inp.get("file_path"):
                writes.append({"at": ts, "path": str(inp["file_path"])})
        for b in _paired(r, "tool_result"):
            c = opened.pop(b.get("tool_use_id"), None)
            if c is None:
                continue
            c["close"] = ts
            tur = r.get("toolUseResult")
            if b.get("is_error") or not isinstance(tur, dict):
                c["rejected"] = True
            else:
                c["answers"] = tur.get("answers") or {}
            cards.append(c)
    cards.extend(opened.values())
    cards.sort(key=lambda c: c["open"])
    return {"cards": cards, "skills": skills, "agents": agents, "writes": writes,
            "first": first, "last": last}
