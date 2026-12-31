"""다른 PC 의 성능 값(이슈 #20559) — PC 쪽 프로그램(`pcagent.py` 의 `perf`)이 보낸 `/proc`·`/sys` 글을 이 머신과 같은 수집기로 셈한다.

셈은 `boxstat.Sampler` 한 벌이다. 여기는 파일 자리를 받은 사전으로 갈아 끼우고(`SnapFS`), 들쭉날쭉한 표본 사이를 5초 칸에 맞춘다
(`RemoteSampler`). ssh 를 부르고 PC 마다 하나씩 드는 것은 `pcs` 몫이고, 이 모듈은 `pcs` 를 import 하지 않는다.

받은 답은 꼴을 믿지 않는다 — 큰 틀이 어긋나면 `ValueError`, 낱낱이 어긋난 것은 그것만 못 읽은 것으로 친다."""
import base64
import fnmatch
import json
import math
import zlib

import boxstat
import retention

SLOT_S = boxstat.TICK_S     # 고리 한 칸 — 이 머신의 고리와 같은 폭이라 같은 그림으로 그린다
GAP_S = 90.0                # 온 회차가 30초라 두 번을 놓쳐도 잇는다
Z_MAX = 32 << 20            # 풀린 크기 상한
FILE_MAX = 256 << 10        # 파일 하나 — 이보다 긴 글은 못 읽은 것으로 친다(장치 수가 곧 고리 수다)
FILES_MAX = 8192
PROC_MAX = 20000
CMD_RAW = 8000              # 보내는 쪽이 명령줄을 이 글자 수에서 자른다


def _part(snap, key, kind):
    got = snap.get(key, kind())
    if not isinstance(got, kind):
        raise ValueError(f"perf 답의 `{key}` 꼴이 다르다")
    return got


def _count(v, least=0):
    """커널이 낼 수 있는 자연수인가 — `True` 는 아니다."""
    return type(v) is int and least <= v < 1 << 64


class SnapFS:
    """받은 사전으로 `boxstat.OsFS` 의 메서드를 낸다. 바이트 읽기는 없다 — 프로세스는 파일이 아니라 `procs` 목록으로 온다."""

    def __init__(self, snap):
        files = _part(snap, "files", dict)
        if len(files) > FILES_MAX:
            raise ValueError("perf 답의 파일이 너무 많다")
        self._files = {k: v for k, v in files.items() if isinstance(v, str) and len(v) <= FILE_MAX}
        self._real = {k: v for k, v in _part(snap, "real", dict).items() if isinstance(v, str)}
        self._exists = {v for v in _part(snap, "exists", list) if isinstance(v, str)}
        self._vfs = {k: v for k, v in _part(snap, "vfs", dict).items()
                     if isinstance(v, list) and len(v) == 5 and all(map(_count, v))}
        self._kids = {}                     # 디렉터리 → 그 안의 이름
        for path in self._files:
            while path:
                path, _, name = path.rpartition("/")
                kids = self._kids.setdefault(path, set())
                if name in kids:
                    break
                kids.add(name)
        for d, names in _part(snap, "dirs", dict).items():
            if isinstance(names, list):
                self._kids.setdefault(d, set()).update(n for n in names[:FILES_MAX] if isinstance(n, str))

    def read(self, path):
        if path not in self._files:
            raise FileNotFoundError(path)
        return self._files[path]

    def listdir(self, path):
        if path not in self._kids:
            raise FileNotFoundError(path)
        return list(self._kids[path])

    def exists(self, path):
        return path in self._exists or path in self._files

    def real(self, path):
        return self._real.get(path, path)

    def glob(self, pattern):
        at = [""]
        for part in pattern.split("/")[1:]:     # 칸마다 맞춘다 — `*` 가 `/` 를 넘지 않는다
            at = [f"{d}/{n}" for d in at for n in self._kids.get(d, ()) if fnmatch.fnmatchcase(n, part)]
        return at

    def disk_rows(self, mounts):
        try:
            paths = retention.mounts_in(self.read(mounts))
        except OSError:
            paths = []
        return retention.df_table(["/", *paths], lambda p: self._at(p)[4], lambda p: (p, self._at(p)[:4]))

    def _at(self, path):
        if path not in self._vfs:
            raise FileNotFoundError(path)
        return self._vfs[path]


_EMPTY = SnapFS({})


def _unpack(z):
    """`z`(사전 → JSON → zlib → base64) → 사전. 상한에서 멈춰 작은 글이 크게 풀리는 답에 메모리를 안 내준다."""
    if not isinstance(z, str):
        raise ValueError("perf 답에 `z` 가 없다")
    d = zlib.decompressobj()
    try:
        raw = d.decompress(base64.b64decode(z, validate=True), Z_MAX + 1)
    except zlib.error as e:
        raise ValueError(f"perf 답을 못 풀었다: {e}") from None
    if len(raw) > Z_MAX:
        raise ValueError("perf 답이 너무 크다")
    if not d.eof:
        raise ValueError("perf 답이 잘렸다")
    try:
        snap = json.loads(raw)
    except RecursionError:
        raise ValueError("perf 답이 너무 깊다") from None
    if not isinstance(snap, dict) or "files" not in snap:
        raise ValueError("perf 답에 `files` 가 없다")
    return snap


def _clean(text):
    """짝 없는 서로게이트를 `?` 로 — 남으면 콘솔이 답을 UTF-8 로 보내다 넘어진다."""
    return text.encode("utf-8", "replace").decode("utf-8")


def _shown(raw):
    """명령줄 원문 → 가린 글. 보내는 쪽에서 잘린 글은 마지막 낱말을 버린다 — 앞의 긴 비밀값이 가려져 줄면 잘린 끝이 보이는 자리로
    들어오고, 반토막 난 토큰은 40자 아래라 가리기에 안 걸린다."""
    if len(raw) < CMD_RAW:
        return _clean(boxstat.shown_cmdline(raw))
    return _clean(boxstat.shown_cmdline(raw[:CMD_RAW].rpartition(" ")[0])).removesuffix("…") + "…"


def _is_proc(row):
    return (isinstance(row, list) and len(row) == 7 and all(_count(row[i]) for i in (0, 1, 3, 4))
            and all(isinstance(row[i], str) for i in (2, 5, 6)))


class RemoteSampler(boxstat.Sampler):
    """다른 PC 하나의 수집기. `feed` 는 수집 스레드 하나만, `view`·`proc_table`·`cmdline`·`run_of` 는 아무 요청 스레드나 부른다.

    `procs_wanted` 는 부르지 않는다 — 프로세스를 훑을지는 `procs` 를 실어 보낸 표본이 정한다."""

    def __init__(self):
        super().__init__(wall=lambda: self._wall_at, fs=_EMPTY)
        self.gap = GAP_S

    def _reset(self):
        super()._reset()
        self._wall_at = self._slot = None   # 앞 표본의 벽시계와 5초 칸 번호
        self._step, self._joined = 1, False  # 이번 표본이 나아간 칸 수, 그 사이를 이어도 되는가
        self._got = None                    # 이번 표본의 `procs` — `feed` 안에서만 있다(명령줄 원문이 들었다)
        self._cmd = {}                      # (pid, 시작 틱) → (원문의 해시, 가린 글)
        self._runs = {}                     # (pid, 시작 틱) → 실행 id
        self._gpu_got = None                # 이번 표본의 `gpu` 를 담은 한 칸 — 안 물은 표본이면 None

    def feed(self, reply, wall):
        """`perf` 답 하나를 먹인다. `wall` 은 받은 벽시계다. 꼴이 어긋나면 아무것도 안 바꾸고 `ValueError`, 수가 터무니없으면
        (커널이 안 쓰는 무한대·400자리 수) 처음으로 돌아가고 `ValueError` 다."""
        if not isinstance(reply, dict):
            raise ValueError("perf 답이 사전이 아니다")
        mono, hz, page = (reply.get(k) for k in ("mono", "hz", "page"))
        if type(mono) not in (int, float) or not math.isfinite(mono):
            raise ValueError("perf 답의 `mono` 가 수가 아니다")
        if not _count(hz, 1) or not _count(page, 1):
            raise ValueError("perf 답의 `hz`·`page` 가 수가 아니다")
        snap = _unpack(reply.get("z"))
        procs = _part(snap, "procs", list) if snap.get("procs") is not None else None
        fs = SnapFS(snap)
        gpu = (snap["gpu"],) if "gpu" in snap else None
        slot = int(wall // SLOT_S)
        back = self._slot is None or slot < self._slot      # 벽시계가 뒤로 맞춰졌으면 한 칸만 나아간다
        self._step = 1 if back else slot - self._slot
        # 절전한 PC 는 단조 시계가 안 가서 사이가 짧아 보인다 — 벽시계로도 가까워야 잇는다
        self._joined = self._since(mono) is not None and wall - self._wall_at <= self.gap
        self._slot, self._wall_at, self.hz, self.page = slot, wall, hz, page
        # 재부팅하면 자리가 바뀌는 사실들 — 받은 글에서 다시 찾는 데는 값이 안 든다
        self._topo, self._temp_at, self._blk, self._dtemp = None, None, {}, {}
        self._fs, self._got, self._gpu_got = fs, procs, gpu
        try:
            self.tick(mono)
            if procs is None:
                with self._lock:
                    self._cmd, self._runs = {}, {}
            json.dumps(self._totals, allow_nan=False, ensure_ascii=False).encode()     # 화면 답에 못 실을 값이면 여기서 진다
        except (ArithmeticError, ValueError) as e:
            self._reset()
            raise ValueError(f"perf 답의 값을 못 쓴다: {type(e).__name__}") from None
        finally:
            self._fs, self._got, self._gpu_got = _EMPTY, None, None

    def _push(self, ring, value, blank=None):
        """표본 사이가 30초여도 고리는 5초 칸이다 — 이을 수 있으면 같은 값으로 채우고, 아니면 사이를 비운다. 같은 칸이면 바꾼다."""
        n = min(self._step, boxstat.KEEP)
        if ring is self._t_hist:
            ring.extend(i * SLOT_S for i in range(self._slot - n + 1, self._slot + 1))
        elif not ring:                      # 이제 나타난 장치 — 없던 동안을 채우지 않는다
            ring.append(value)
        elif n == 0:
            ring[-1] = value
        else:
            ring.extend([value if self._joined else blank] * (n - 1))
            ring.append(value)

    def _asking(self, now):
        return self._got is not None

    def _gpu_read(self):
        """GPU 는 여기서 재지 않는다 — 물어서 받은 표본이면 그것을 들인다."""
        if self._gpu_got is None:
            self._gpu.rest(self.clock())
            return False
        self._gpu.take(self._gpu_got[0], self.clock())
        return True

    def _gpu_push(self, ring, value, read):
        if read or self._step:              # 같은 5초 칸에 안 물은 표본이 또 왔다 — 방금 잰 값을 비우지 않는다
            self._push(ring, value)

    def _scan(self):
        ticks, names, cmds, runs = {}, {}, {}, {}
        for row in self._got[:PROC_MAX]:
            if not _is_proc(row):
                continue
            pid, start, name, used, rss, raw, run = row
            key = pid, start
            ticks[key], names[key] = used, (_clean(name), rss)
            # 원문 대신 해시만 들고, 글이 바뀐 것(exec)만 다시 가린다 — 900개를 5초마다 가리면 비싸다
            mark, was = hash(raw), self._cmd.get(key)
            cmds[key] = was if was and was[0] == mark else (mark, _shown(raw))
            if run:
                runs[key] = run
        with self._lock:
            self._cmd, self._runs = cmds, runs
        return ticks, names

    def cmdline(self, pid, start):
        """가린 명령줄 — 마지막 표본에 없는 프로세스면 None."""
        with self._lock:
            got = self._cmd.get((pid, start))
        return got and got[1]

    def run_of(self, pid, start):
        """그 프로세스가 든 관제소 실행의 id(`pc_run.run_id`), 없으면 `""`."""
        with self._lock:
            return self._runs.get((pid, start), "")


class RunAttr:
    """`issueload.groups` 의 `attr` — 다른 PC 의 프로세스는 환경과 cwd 를 못 읽으니 관제소가 보낸 실행의 이슈로만 묶는다.

    `runs` 는 `pc_run` 행들(`run_id`·`issue_id`), `run_of` 는 `RemoteSampler.run_of`."""

    def __init__(self, runs, run_of):
        self._issue = {r["run_id"]: r["issue_id"] for r in runs if r["run_id"] and r["issue_id"] is not None}
        self._run_of = run_of

    def key(self, pid, start):
        """`((종류, 값), 본체인가)` — `issueload.Attr.key` 와 같은 꼴."""
        iid = self._issue.get(self._run_of(pid, start))
        return (("other", None) if iid is None else ("issue", iid)), False
