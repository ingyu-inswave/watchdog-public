"""회의 소리 찾기 — 글의 메타에서 소리 파일을 찾고 길이를 잰다(이슈 #20811 에서 `spk/identify.py` 를 갈랐다).

`identify` 는 numpy 를 실어 콘솔(표준 라이브러리만)이 못 읽는다. 여기는 표준 라이브러리와 `apprec` 만 쓰고 콘솔과
`spk-venv` 파이썬이 함께 싣는다. 시험은 `audiofind.<이름>` 을 갈아 끼우므로 쓰는 쪽은 `from audiofind import …` 로 묶지 않는다."""
import importlib.util
import math
import os
import re
import subprocess
import sys

import apprec

# 관제소 디렉터리(이 파일에서 meetings·plugins 두 단계 위).
_WD_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_WD_CONFIG = None


def _wd_config():
    """관제소 `config` 모듈. spk 는 meetings 디렉터리만 PYTHONPATH 로 받은 venv 파이썬으로 돌아
    관제소 모듈이 sys.path 에 없으므로 `config.py` 를 경로로 싣는다(diff-report 의
    `load_repo_specs` 와 같은 길). 이미 실린 `config` 가 그 파일이면 그것을 쓴다(테스트)."""
    global _WD_CONFIG
    if _WD_CONFIG is None:
        path = os.path.join(_WD_DIR, "config.py")
        mod = sys.modules.get("config")
        if mod is None or os.path.realpath(getattr(mod, "__file__", "") or "") != os.path.realpath(path):
            spec = importlib.util.spec_from_file_location("spk_wd_config", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        _WD_CONFIG = mod
    return _WD_CONFIG

# 관제소 상태 뿌리(이슈 #20204) — spk 는 관제소 모듈 없이 도는 venv 파이썬이라 `wdhome` 규칙을 한 줄로 둔다.
WD_HOME = os.environ.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog")
AUDIO_DIRS = [os.path.expanduser("~/stt-inbox"),
              os.environ.get("WATCHDOG_AUDIO_INBOX_DIR") or os.path.join(WD_HOME, apprec.INBOX_NAME)]
AUDIO_EXTS = (".m4a", ".wav", ".mp3", ".ogg")
_ORIG = re.compile(r"_original\d*$")
# 처리 완료 마커 — 수거기가 타워 사본 이름에 붙이면 Syncthing 이 폰 파일 이름도 바꿔
# "이미 가져간 녹음"을 사용자가 폰에서 구분하게 한다(2026-08-10 사용자 요구).
# stem 비교에서는 벗겨 재매칭을 보존한다.
PULL_MARK = os.environ.get("SPK_PULL_MARK", "✅")


def stem(name):
    s = os.path.basename(name or "")
    s = os.path.splitext(s)[0]
    s = _ORIG.sub("", s)
    # `음성 ` 만 뗀다 — `통화 `/`통화 녹음 ` 접두는 **일부러 남긴다**. 녹음
    # 폴더가 둘이라(음성/통화) 양쪽 접두를 다 떼면 `통화 X_260820_160026` 과
    # `음성 X_260820_160026` 이 같은 SEEN 키가 돼 한쪽이 영영 처리되지 않는다.
    # '일관성'을 이유로 통화 접두 스트립을 추가하지 마라. 부수효과로 통화
    # 회의록 제목엔 상대 이름이 남는데(`통화 장도윤 수석_…`) 그건 의도다.
    if s.startswith("음성 "):
        s = s[len("음성 "):]
    if PULL_MARK:
        s = s.replace(PULL_MARK, "")
    return s.strip()


def match_names(meta):
    """글의 메타 → 그 음성을 찾는 이름 (파일 이름, 회의명). 앱 녹음의 회의명은 사람이 마음대로 적은 것이라 뺀다 — 다른
    녹음의 파일 이름과 같으면 남의 소리를 집는다. 앱 녹음의 소리는 늘 `orig_name` 으로 놓인다.
    합친 회의록(이슈 #20811)은 소리를 이름으로 찾지 않는다 — 제목이 나뉜 것이나 남의 회의와 같아 다른 소리를 집는다.
    소리는 `join.json` 의 나뉜 회의록에서 찾는다."""
    if meta.get("source") == "join":
        return "", ""
    return meta.get("orig_name") or "", "" if meta.get("source") == apprec.DOC_SOURCE else meta.get("title") or ""


def resolve_audio(orig_name, title, dirs=None):
    """STT 파일명(우선)·회의명으로 음성 파일을 찾는다. 없으면 None.

    기본 폴더는 inbox 둘 + 폰 녹음 폴더(`REC_FOLDERS`)다. 부를 때 읽는다 — 시험이 갈아 끼운다.
    폰 폴더의 ✅ 붙은 사본도 `stem` 이 마크를 벗겨 찾는다(원본이 폰 폴더에만 남은 회의의 재정리)."""
    wanted = [w for w in (stem(orig_name), stem(title)) if w]
    if not wanted:
        return None
    listed = []
    for d in dirs if dirs is not None else AUDIO_DIRS + REC_FOLDERS:
        try:
            listed += [(d, f) for f in sorted(os.listdir(d)) if f.lower().endswith(AUDIO_EXTS)]
        except OSError:
            continue
    # 파일명을 다 본 뒤에 회의명을 본다 — 앞 폴더에 회의명과 같은 남의 파일이 있어도 자기 파일이 이긴다.
    for want in wanted:
        for d, f in listed:
            if stem(f) == want:
                return os.path.join(d, f)
    return None


# 폰 녹음 폴더 — 폰의 녹음 폴더 둘(음성 녹음 `Recordings/Voice Recorder`·통화 녹음
# `Recordings/Call`)을 Syncthing 이 **양방향**으로 맞춰 둔 타워 로컬 폴더다(이슈 #20518).
# 갤럭시는 통화 녹음을 음성 녹음과 다른 폴더에 쓰므로 한 곳만 보면 통화로 한 회의가 통째로
# 안 올라온다(2026-08-20 실측: 이름까지 붙인 통화 녹음이 누락) — 폴더가 여럿이다.
# 폴더 부재·권한 실패는 수거기가 폴더별로 삼킨다(한 폴더가 없어도 나머지는 훑는다).
# 경로는 사이트 사실이라 설정 화면이 아니라 site.toml `[plugins.meetings] rec_folders`(글 목록,
# 글 하나면 목록 하나)에 둔다. env `SPK_REC_FOLDERS`(`:` 구분)가 이긴다. 비면 수거기는 로그 한
# 줄로 끝난다. 폰에는 `Recordings/Sounds/`(워치 녹음)도 있지만 대상이 아니다 — 회의 음성이 아니다.
def _rec_folders():
    env = os.environ.get("SPK_REC_FOLDERS")
    if env:
        raw = [d for d in env.split(":") if d]
    else:
        try:
            raw = _wd_config().sitecfg.section("meetings").get("rec_folders", [])
        except Exception:  # noqa: BLE001 — 설정을 못 읽어도 import 가 서야 한다
            raw = []
        if isinstance(raw, str):
            raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return []      # 숫자 같은 이상한 값 — 수거기 전체(import)를 세우지 않는다
    return [os.path.expanduser(d) for d in raw if isinstance(d, str) and d.strip()]


REC_FOLDERS = _rec_folders()


def seconds(path):
    """소리의 길이(초). ffprobe 가 없거나 못 재면 0.0 — 부르는 쪽이 글의 시각 줄로 대신한다."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                            "-of", "default=noprint_wrappers=1:nokey=1", path], capture_output=True, text=True, timeout=60)
        got = float(r.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0
    return got if math.isfinite(got) and got > 0 else 0.0
