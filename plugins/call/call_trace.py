"""통화가 말을 놓쳤을 때 어디서 놓쳤나를 가리는 기록(이슈 #20871). 숫자만 남긴다 — 들은 글도 대답도 소리도 안 적는다.

`~/.watchdog/call-trace.jsonl` 에 통화마다 한 줄(최근 `KEEP` 통화):
  {"call", "iid", "device", "at", "why", "mic": 화면이 연 마이크의 설정, "rows": [[통화를 건 뒤 초, 종류, {수}], …]}
종류: `level`(5초치 소리의 크기 dB 와 말로 친 초) · `voice`(말 시작·끝) · `end`(말 하나의 글자 수. `voice` 가 꺼졌는데 이것이 없으면 글이 안 나온 말이다,
  `mine` 이 거짓이면 되울림으로 보고 버린 말이다) · `skip`(안 와서 건너뛴 조각) · `late`(`seq` 가 있으면 건너뛴 뒤에 온 조각, `tone` 이 있으면 대답이 늦어 화면에 그 대기음을 알림) · `say`·`heard`(대답 문장을 내보냄·다 들음) · `late_end`(엔진이 말 끝을 몇 초 밀려 알았나) · `mute`·`unmute` ·
`miss`(글 없이 끝난 말의 초와 둘레보다 큰 dB) · `look`(읽기 도구를 불렀다. 도구 이름) · `find`(아이디어 통화의 찾기 하나가 끝남: 걸린 초, 사람이 물었나, 제목 수, 코드를 읽었나, 그 글이 왔나, 못 본 까닭) · `send`(「지금 보내기」) · `none`(눌렀는데 글이 없다) ·
`exact`(맡기는 말을 다시 들은 글자 수와 그때 말풍선의 상태. 0 이면 못 들었다) · `judged`(뜻이 달라졌나의 답: `same`·`diff`·`lost`, 못 읽거나 늦으면 `none`).

**소리를 남기는 것은 사람이 허락한 통화 하나뿐이다.** 허락을 받은 세션이 `python3 <관제소>/plugins/call/call_trace.py --keep-next <이슈>` 로 표식을 놓으면 그 이슈의
다음 통화 하나가 `~/.watchdog/call-keep/<통화>.parts` 에 화면이 올린 조각 그대로 남고, 표식은 그 통화가 쓰면서 없어진다. 하루가 지난 표식은 안 쓴다.
다 보면 `--drop` 으로 지운다. 꼴은 `[f64 통화를 건 뒤 초][u32 차례][u32 길이][조각]` 의 되풀이다."""
import json
import os
import re
import struct
import sys
import time

sys.path[:0] = [p for p in (os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),) if p not in sys.path]
import wdhome  # noqa: E402

KEEP, ROWS = 50, 4000
KEEP_MAX = 40 << 20          # 남기는 소리의 상한. 24kbps 로 한 시간이 11MB 다
FRESH = 24 * 3600            # 표식이 사는 시간
HEAD = struct.Struct(">dII")
_MIC = ("echoCancellation", "noiseSuppression", "autoGainControl", "sampleRate", "channelCount", "latency", "label", "app", "ctx", "at")


def trace_path():
    return wdhome.path("call-trace.jsonl")


def keep_dir():
    return wdhome.path("call-keep")


def mic_of(got):
    """화면이 보낸 마이크 설정에서 아는 칸만. 장치 이름은 짧게 자른다."""
    got = got if isinstance(got, dict) else {}
    return {k: v if isinstance(v, (bool, int, float)) else str(v)[:60] for k in _MIC if (v := got.get(k)) is not None}


def _private(path, mode):
    return os.fdopen(os.open(path, mode, 0o600), "ab" if mode & os.O_APPEND else "wb")


class Trace:
    """통화 하나의 기록. `note`·`part` 는 방의 스레드 하나만 부르고 `close` 는 그 뒤에 온다."""

    def __init__(self, call, iid, device, mic=None, clock=time.monotonic):
        self._clock, self._t0 = clock, clock()
        self._path = trace_path()       # 여는 때 정한다 — 닫는 것은 딴 스레드라, 시험이 임시 자리를 거둔 뒤에 돌면 운영의 기록에 적었다
        self._head = {"call": call, "iid": iid, "device": device, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "mic": mic_of(mic)}
        self.rows, self._out, self._left = [], self._allowed(iid, call), KEEP_MAX

    def _allowed(self, iid, call):
        """허락한 통화면 소리를 적을 파일, 아니면 None. 표식은 한 번만 쓴다."""
        flag = os.path.join(keep_dir(), "next")
        try:
            with open(flag, encoding="ascii") as f:
                want = f.read().strip()
            old = time.time() - os.path.getmtime(flag) > FRESH
            if old or want == str(iid):
                os.unlink(flag)
            if old or want != str(iid):
                return None
            return _private(os.path.join(keep_dir(), re.sub(r"\W", "", call) + ".parts"), os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        except (OSError, UnicodeDecodeError):
            return None

    def note(self, kind, **nums):
        if len(self.rows) < ROWS:
            self.rows.append([round(self._clock() - self._t0, 2), kind, nums])

    def part(self, seq, data):
        """화면이 올린 조각 하나를 온 차례대로. 허락한 통화가 아니면 아무것도 안 한다."""
        if self._out is None or self._left < len(data):
            return
        self._left -= len(data)
        try:
            self._out.write(HEAD.pack(self._clock() - self._t0, seq, len(data)) + data)
        except OSError:
            self._out = None

    def close(self, why):
        if self._out is not None:
            self._out.close()
            self._out = None
        line = json.dumps({**self._head, "why": why, "rows": self.rows}, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
        path = self._path
        try:
            with open(path, "rb") as f:
                old = f.readlines()[-(KEEP - 1):]
        except FileNotFoundError:
            old = []
        with _private(path + ".part", os.O_WRONLY | os.O_CREAT | os.O_TRUNC) as f:
            f.writelines([*old, line])
        os.replace(path + ".part", path)


def parts(path):
    """남긴 소리 → [(초, 차례, 조각)]."""
    with open(path, "rb") as f:
        raw = f.read()
    out, at = [], 0
    while at + HEAD.size <= len(raw):
        t, seq, n = HEAD.unpack_from(raw, at)
        out.append((t, seq, raw[at + HEAD.size:at + HEAD.size + n]))
        at += HEAD.size + n
    return out


def main(argv):
    if argv[:1] == ["--keep-next"] and len(argv) == 2 and argv[1].isdigit():
        os.makedirs(keep_dir(), mode=0o700, exist_ok=True)
        with _private(os.path.join(keep_dir(), "next"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC) as f:
            f.write(argv[1].encode())
        print(f"#{argv[1]} 의 다음 통화 하나의 소리를 남긴다 — 하루 안에 걸어야 한다")
    elif argv == ["--drop"]:
        names = os.listdir(keep_dir()) if os.path.isdir(keep_dir()) else []
        for n in names:
            os.unlink(os.path.join(keep_dir(), n))
        print(f"지움 {len(names)}개")
    else:
        print("사용: call_trace.py --keep-next <이슈 번호> | --drop", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
