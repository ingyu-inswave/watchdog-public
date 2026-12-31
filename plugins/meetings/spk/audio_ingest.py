"""음성 자동 인제스트 — 폰 녹음 폴더의 새 m4a 를 발견·복사·전사·업로드.

폰에서 녹음만 하면 회의록이 생기게 하는 트랙(2026-08-11 사용자 결정 — 삼성 STT
추출·공유 수작업 제거가 목적). 폰의 녹음 폴더 둘은 Syncthing 이 타워 로컬 폴더
(`audiofind.REC_FOLDERS`)와 **양방향**으로 맞춰 둔다(이슈 #20518 — 옛 ssh·scp 길은 걷었다).
systemd timer 가 주기 호출:
  받는 폴더 목록 → 후보 판정 → inbox 로 복사 → turbo 전사(transcribe.py)
  → 관제소 /meetings/upload POST → 기존 파이프라인 → 타워 사본 이름에 ✅(`mark_done`).
양방향이라 타워 사본에서 한 일(이름 바꾸기·지우기)이 폰으로 간다 — ✅ 표시와 보존 정리가 그 길이다.

폰 앱이 보낸 녹음(`apprec`, 이슈 #20594)도 같은 주기에 글로 바꾼다. 받는 것과 회의록·메모를 만드는 것은 콘솔이
하고(`recdoor`), 여기서는 그 사이를 맡는다. 앱에서 사람이 고른 녹음이라 아래 가드를 걸지 않는다. 같은 통화가 두 길로
와도 한 건이다(`_sync_pick`·`_app_one`).

후보 판정 4중 가드:
  - ✅ 마킹된 파일 제외(이미 처리)
  - mtime 3분 미만 제외 — 녹음이 끝나지 않았을 수 있다
  - mtime 이틀 초과 제외 — 과거 녹음 소급 금지(판 밖, 첫 가동 시 폭주 방지)
  - 자동 생성 파일명 그대로인 파일 제외 — 사용자 접미사가 있어야 대상(is_named)
"""
import contextlib
import errno
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import apprec
import audiofind
import joinfile

# 업로드할 관제소 주소 — 관제소 config 의 `OPS_SVC_BASE`(site.toml `[console] url`, 이슈 #1051).
CONSOLE = os.environ.get("SPK_CONSOLE") or audiofind._wd_config().OPS_SVC_BASE
_WD_HOME = audiofind.WD_HOME   # 관제소 상태 뿌리(이슈 #20204) — audiofind 가 정한다
# 이 벌이 받은 앱 녹음만 본다(venv 에는 wdhome 이 없어 `apprec.root` 와 같은 차례를 여기서 밟는다)
apprec.ROOT = os.environ.get("WATCHDOG_APP_REC_DIR") or os.path.join(_WD_HOME, "app-rec")
TOKEN_FILE = os.path.join(_WD_HOME, "token")
LOG = os.path.join(_WD_HOME, "stt-audio-ingest.log")
# 처리 완료 이력 — **업로드 성공만** 이 재시도를 닫는다. inbox 파일 존재로 닫으면
# 복사 후 실패한 녹음이 영구 유실된다(stt-ingest 의 SEEN 패턴과 같은 이유).
SEEN_FILE = os.path.join(_WD_HOME, "stt-audio-seen")
# 제외하고 넘긴 녹음 — **로그 중복 제거 전용**이지 처리 게이트가 아니다.
# 5분 timer 가 같은 줄을 하루 288번 쌓지 않게만 쓴다. 나중에 이름을 붙이면
# stem 이 달라져 이 집합에 안 걸리므로(그리고 소급 상한 안이면) 바로 수거된다.
SKIPPED_FILE = os.path.join(_WD_HOME, "stt-audio-skipped")
# 폴더별 마지막 목록 결과 — 전이가 있을 때만 로그를 남기기 위한 상태(로그 전용).
DIR_STATE_FILE = os.path.join(_WD_HOME, "stt-audio-dirs.json")
# 복사가 실패한 녹음 — 알림 중복 제거 전용(처리 게이트 아님).
PULL_FAIL_FILE = os.path.join(_WD_HOME, "stt-audio-pullfail")
# 전사 시도 횟수(stem → 횟수). 처리 게이트가 아니라 **순서와 알림**에만 쓴다 —
# 되풀이 실패는 뒤로 밀고(앞 건이 죽어 뒤가 통째로 막히는 걸 끊는다), 문턱에서
# 한 번 알린다. 게이트로 쓰면 되살릴 수 없는 회의가 조용히 버려진다.
ATTEMPT_FILE = os.path.join(_WD_HOME, "stt-audio-attempts.json")
# 이 횟수째 시도에서 '되풀이 실패' 를 한 번 알린다. 2026-09-17 실측으로는 45분
# 타임아웃 루프가 21시간(28주기) 동안 알림 없이 돌았다.
#
# 값은 **타임아웃과 함께** 봐야 한다 — 알림까지 걸리는 시간은 문턱 x 주기이고,
# 주기는 타임아웃이 정한다. 상한이 3h 가 됐으므로 3 이면 첫 알림이 6시간 뒤다.
# 2 면 첫 실패 직후(약 3시간)에 오고, "한 번 실패는 일시 장애일 수 있다" 는
# 여유도 남는다. 타임아웃을 다시 만지면 이 값도 같이 재라.
ATTEMPT_ALERT_AT = 2
# 실행을 시작한 지 이만큼(초) 지나면 새 녹음을 집지 않는다 — 유닛 상한(3시간)에서 두 시간이 마지막 한 건에 남는다.
PICK_FOR = 3600
# 콘솔이 토큰을 이만큼(초) 이어서 안 받으면 한 번 알린다. 때는 `DIR_STATE_FILE` 의 이 칸에 적는다.
REFUSED_FOR, REFUSED_KEY = 86400, "app:refused"
MIN_AGE = 180             # 초 — 녹음 완료 대기
MAX_AGE = 2 * 86400       # 초 — 소급 상한
# 앱이 받는 중인 녹음의 사본은 소급 상한까지 이만큼(초) 남으면 더 기다리지 않는다. 도는 회차 하나(유닛 상한 3시간)와
# 그 다음 회차에서 차례가 늦게 오는 것까지 넉넉히 잡았다.
WAIT_SLACK = 6 * 3600
# 파일명 분기 — stem 끝 단어가 이 키워드면 개인 음성 메모(/memos), 그 외는
# 회의(/meetings). 길이(ffprobe) 분기를 파일명으로 교체한 사용자 결정
# (2026-08-14 — 명시적 지정이 길이 추정보다 낫고, 정지 시 어차피 잠금 해제가
# 필요해 저장할 때 이름 뒤에 '메모'를 붙이는 마찰이 작다). 끝 단어 정확 일치 —
# 포함 검사는 "메모리 누수 논의" 같은 회의를 메모로 오분류한다.
MEMO_KEYWORD = os.environ.get("SPK_MEMO_KEYWORD", "메모")
# 보존 기간(일) — 회의록이 완료되고 업로드한 지 이만큼 지난 회의의 원본 음성·전사 txt·변환
# 캐시를 수거기가 스스로 지운다(이슈 #1946). 원본은 생체정보라 오래 들고 있을 이유가 없고,
# 원본이 필요한 경우는 🔁 재정리(0단계 spk-identify)뿐인데 ops.log 의 재정리 39회는 모두
# 업로드 뒤 하루 안이었다(가장 늦은 것 22.7시간). 0 이하면 정리를 끈다.
# 우선순위: env `SPK_AUDIO_RETENTION_DAYS` > site.toml `[plugins.meetings] audio_retention_days` > 7.
def _retention_days(default=7.0):
    raw = (os.environ.get("SPK_AUDIO_RETENTION_DAYS")
           or audiofind._wd_config().sitecfg.section("meetings").get("audio_retention_days"))
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        # 잘못 적은 값이 수거기 전체(import)를 세우면 안 된다 — 기본값으로 돈다.
        return default


RETENTION_DAYS = _retention_days()
MEETINGS_DIR = os.environ.get("WATCHDOG_MEETINGS_DIR",
                              os.path.join(_WD_HOME, "meetings"))
MEMOS_DIR = os.environ.get("WATCHDOG_MEMOS_DIR", os.path.join(_WD_HOME, "memos"))
QUICK_DIR = os.environ.get("WATCHDOG_QUICK_DIR", os.path.join(_WD_HOME, "quick"))
INBOX_DIR = audiofind.AUDIO_DIRS[1]
CACHE_DIR = os.path.join(_WD_HOME, "spk-cache")
AUDIO_TMP, TEXT_TMP = ".audio.tmp", ".text.tmp"     # inbox 에 다 쓴 뒤 이름을 바꾸는 임시 파일
DONE_STATUS = "완료"
TEXT_MAX = 2 * 1024 * 1024      # 콘솔이 받는 글의 상한(`meetings.UPLOAD_MAX_BYTES`)
PROBE_BYTES = 64 * 1024         # 전사 전에 정말 적어 보는 크기 — 긴 회의의 전사가 이 안팎이다
# 녹음기·통화 녹음이 파일명에 박는 자동 생성 시각. 앞뒤 숫자 경계(lookaround)가
# 없으면 전화번호 꼬리를 시각으로 오인한다 — 예(번호는 가짜) `통화 녹음 01000000000_260528_100622`
# 는 경계 없이는 `000000_260528` 을 집어 남은 `_100622` 를 '사용자 접미사'로 착각한다.
# 날짜는 6자리(`YYMMDD`)와 8자리(`YYYYMMDD`) 둘 다 받는다 — 녹음 앱에 따라 형식이
# 다르고 한 폰에 섞여 있다(2026-09-17 실측: `음성 20260916_160338_…` 와
# `음성 260917_150355` 가 공존). 8자리를 모르면 그 파일명은 '자동 패턴 아님' 이 되고,
# 그러면 `is_named` 가 파일명 전체를 사용자 이름으로 읽어 **이름을 안 붙인 실수
# 녹음까지 통과시킨다**(이슈 #644). 발신번호가 8자리인 통화 녹음에서 번호를 날짜로
# 오인하지 않는 건 교대 순서가 아니라 `user_suffix` 의 '마지막 매치 채택' 이다 —
# 뒤에 오는 진짜 시각이 이긴다(교대 순서는 무의미하다: 8자리 런은 7번째 문자가
# 숫자라 `\d{6}_` 에 애초에 안 걸린다. fuzz 30만 건에서 두 순서의 차이 0건).
AUTO_TS = re.compile(r"(?<!\d)(?:\d{8}|\d{6})_\d{6}(?!\d)")
# 접미사가 이것뿐이면 사람이 지은 이름이 아니다 — 복사본 꼬리(`(1)`·`-2`).
NON_NAME = re.compile(r"[\d\s()\[\]._-]+")
# 구분자 — 접미사 경계에서도, 접미사 안 단어 나누기에서도 같은 세 가지를 쓴다.
# 둘이 어긋나면 `본부회의-메모` 만 메모로 안 가는 식의 설명 못 할 구멍이 난다.
SEPARATORS = re.compile(r"[_\s-]+")


def _log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%F %T')} {msg}\n")
    except OSError:
        pass


def _log_dir_state(rec_dir, state):
    """폴더별 목록 결과 — **바뀔 때만** 로그. 5분 주기라 매 주기 찍으면 하루
    288줄이 쌓여 아무도 안 보게 된다(SKIPPED_FILE 의 'stem 당 한 줄'과 같은
    취지). 정상('ok')도 기록해야 ok→실패 전이가 한 줄로 드러난다."""
    try:
        with open(DIR_STATE_FILE, encoding="utf-8") as f:
            prev = json.load(f)
    except (OSError, ValueError):
        prev = {}
    if prev.get(rec_dir) == state:
        return
    prev[rec_dir] = state
    try:
        with open(DIR_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(prev, f, ensure_ascii=False)
    except OSError:
        pass
    if state != "ok":
        _log(f"녹음 폴더 {state}: {rec_dir}")
    else:
        _log(f"녹음 폴더 복구(목록 정상): {rec_dir}")


def _load_stems(path):
    try:
        with open(path, encoding="utf-8") as f:
            return {line.strip() for line in f if line.strip()}
    except OSError:
        return set()


def _append_stem(path, name):
    """새로 적었으면 True — 호출자가 '이번이 처음'을 구별해 쓴다."""
    stem = audiofind.stem(name)
    if not stem or stem in _load_stems(path):
        return False
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(stem + "\n")
    except OSError:
        return False
    return True


def load_seen():
    """처리 완료 stem 집합."""
    return _load_stems(SEEN_FILE)


def mark_seen(name):
    _append_stem(SEEN_FILE, name)
    # 끝난 녹음의 시도 기록은 지운다 — 남기면 같은 이름의 새 녹음이 처음부터
    # '실패 이력 있음' 으로 뒤로 밀린다. 여기가 유일한 정리 지점이라 소급 상한을
    # 넘겨 후보에서 빠졌거나 폰에서 이름이 바뀐 녹음의 항목은 고아로 남는다 —
    # SEEN·SKIPPED 도 같은 성질이고 한 줄짜리라 가지치기는 두지 않는다.
    clear_attempt(name)


def load_attempts():
    """stem → 전사 시도 횟수. 파일이 깨졌으면 빈 값으로 — 순서·알림용 보조
    상태라, 읽기 실패로 인제스트를 멈출 이유가 없다."""
    try:
        with open(ATTEMPT_FILE, encoding="utf-8") as f:
            data = json.load(f)
        # `isinstance(True, int)` 가 참이라 bool 을 따로 뺀다 — JSON `true` 가
        # 조용히 1회로 세어지면 알림 문턱이 어긋난다.
        return {k: v for k, v in data.items()
                if isinstance(v, int) and not isinstance(v, bool)}
    except (OSError, ValueError, AttributeError):
        return {}


def _save_attempts(counts):
    """tmp 에 쓰고 `os.replace` 로 갈아 끼운다 — 제자리 덮어쓰기는 쓰는 도중
    죽으면 파일을 통째로 비우고, 그러면 시도 이력이 사라져 알림이 영영 안 뜬다."""
    tmp = ATTEMPT_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(counts, f, ensure_ascii=False)
        os.replace(tmp, ATTEMPT_FILE)
    except OSError as e:  # noqa: BLE001 — 보조 상태라 실패해도 인제스트는 계속
        _log(f"시도 횟수 저장 실패: {e}")


def bump_attempt(name):
    """전사를 **시작하기 전에** 올린다 — 프로세스가 통째로 죽는 실패(systemd
    타임아웃 SIGTERM)는 사후에 셀 수 없다. 올린 뒤 횟수를 돌려준다."""
    counts = load_attempts()
    stem = audiofind.stem(name)
    counts[stem] = counts.get(stem, 0) + 1
    _save_attempts(counts)
    return counts[stem]


def clear_attempt(name):
    counts = load_attempts()
    if counts.pop(audiofind.stem(name), None) is not None:
        _save_attempts(counts)


def user_suffix(name):
    """자동 생성부 뒤에 사용자가 붙인 접미사. 자동 패턴이 아니면 None.

    자동 생성부는 `[통화|음성 ]…YYMMDD_HHMMSS` 다(상대 이름·번호가 시각 앞에
    끼는 통화 녹음 포함). 그 뒤 구분자(`_`·공백·`-`)를 털고 남는 글자가 곧
    사용자가 붙인 이름이다. None 은 '자동 생성 파일명이 아니다'(= 전부 사용자
    이름) 라서 빈 문자열('이름을 안 붙였다')과 구별해야 한다.

    시각은 **마지막** 매치를 쓴다. `search`(첫 매치)는 발신번호가 6자리인 통화
    녹음에서 뒤집힌다 — `통화 녹음 123456_260528_100622` 의 `123456_260528` 을
    시각으로 집어 남은 `100622` 를 사용자 이름으로 착각한다(독립 리뷰 I2).
    겹치는 후보까지 봐야 하므로 `finditer` 가 아니라 위치를 밀며 `match` 한다.
    `stem` 이 먼저 `_original` 접미(편집 원본)를 떼는 점도 알고 있어야 한다."""
    stem = audiofind.stem(name)
    m = None
    for i in range(len(stem)):
        cur = AUTO_TS.match(stem, i)
        if cur:
            m = cur
    if m is None:
        return None
    return stem[m.end():].strip(" _-")


def is_named(name):
    """동기화 대상인가 — 사용자가 이름을 붙인 녹음만 True.

    이름을 안 바꾼 녹음은 실수 녹음이거나 개인 기록이라 회의록이 될 수 없다
    (2026-08-15 사용자 결정). 실측 근거: `음성 260814_101239.m4a` 는 31분을
    전사해 제목이 `260814_101239` 인 회의록을 만들었고, `음성 260814_081918.m4a`
    는 무음이라 5분마다 알림만 반복했다.

    이름으로 안 쳐 주는 것 둘:
    - 짧은 숫자만 남는 옛 자동 형식(`음성 021`). 네 자리까지만 — 안 자르면
      사용자가 날짜로 붙인 `250814` 까지 제외된다.
    - 숫자·괄호뿐인 접미(`음성 260814_101239 (1)` 복사본, `…-1`). 파일 관리자가
      붙인 꼬리지 사람이 지은 이름이 아니다."""
    stem = audiofind.stem(name)
    if stem.isdigit() and len(stem) <= 4:
        return False
    suffix = user_suffix(name)
    if suffix is None:
        return True
    return bool(suffix) and not NON_NAME.fullmatch(suffix)


def cached_transcript(audio_path):
    """이전 주기의 전사 결과 — 있으면 재전사(수십 분)를 건너뛴다."""
    try:
        with open(os.path.splitext(audio_path)[0] + ".txt", encoding="utf-8") as f:
            t = f.read()
        return t if t.strip() else None
    except OSError:
        return None


def save_transcript(audio_path, text):
    """전사 결과를 음성 옆 `.txt` 로 남긴다 — 업로드가 실패해도 몇십 분 연산이 안 버려진다. 다 쓴 뒤 이름을 바꾼다:
    쓰다 죽은 반쪽 글을 다음 주기의 `cached_transcript` 가 온전한 전사로 읽으면 회의 뒷부분이 말없이 사라진다."""
    tmp = os.path.join(os.path.dirname(audio_path), TEXT_TMP)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, os.path.splitext(audio_path)[0] + ".txt")


def candidates(listing, now, min_age=MIN_AGE, max_age=MAX_AGE, known_stems=(),
               skipped=None, attempts=None, sizes=None):
    """[(파일명, mtime)] → 인제스트 대상 파일명 목록.

    빈 리스트를 `skipped` 로 주면 제외분을 `(파일명, 사유)` 로 담아 준다(로그용).
    담는 건 **사람이 손쓸 수 있는 두 사유**뿐이다 — 이름 없음, 소급 상한 초과.
    처리됨(✅·SEEN)·녹음 직후는 안 담는다(전자는 정상, 후자는 곧 다시 본다).

    소급 상한도 사유로 남기는 건 독립 리뷰 I1 대응이다: 폰에서 이름을 고쳐 붙여도
    Syncthing 은 받는 쪽에 mtime(녹음 시각)을 그대로 박으니 이틀이 지난 녹음은 되살아나지 않는데, 로그마저 없으면
    "왜 안 올라왔지"에 답할 근거가 없다. 상한 자체는 그대로 둔다 — 풀면 폰에 쌓인
    이름 있는 과거 녹음(실측 28건, 몇 시간짜리 포함)이 한 주기에 쏟아진다.

    `attempts`(stem → 전사 시도 횟수)를 주면 **실패를 되풀이한 녹음을 뒤로 민다**.
    `run()` 은 목록을 순서대로 도는데 전사가 프로세스째 죽으면(systemd 타임아웃)
    뒤 파일은 후보 판정조차 못 받는다 — 2026-09-17 실측: 2시간 33분 녹음이 도는
    21시간 동안 그 뒤 10분짜리 회의가 로그 한 줄 없이 사라졌다(이슈 #644).

    같은 횟수끼리는 `sizes`(파일명 → 바이트)가 작은 것부터다(이슈 #20594) — 몇 시간짜리 하나가 뒤의 짧은
    녹음들을 세워 두지 않게 한다. 크기까지 같거나 `sizes` 를 안 주면 **mtime 순**이다. 정렬이 없던 시절엔
    목록 순서(폴더별 사전순)가 그대로 나갔다. 날짜 형식이 6자리와 8자리로 섞이면서 사전순과 시간순이 어긋나므로
    (`음성 20260907_…` 이 `음성 260709_…` 보다 앞선다) 시간순으로 바꾼 것이다."""
    out = []
    for name, mtime in listing:
        if not name.lower().endswith(audiofind.AUDIO_EXTS):
            continue
        if audiofind.PULL_MARK and audiofind.PULL_MARK in name:
            continue
        if audiofind.stem(name) in known_stems:
            continue
        if now - mtime < min_age:
            continue
        if not is_named(name):
            reason = "이름 없음(자동 생성 파일명 그대로)"
        elif now - mtime > max_age:
            reason = f"소급 상한({max_age // 86400}일) 초과 — 이름은 붙었지만 늦음"
        else:
            out.append((name, mtime))
            continue
        if skipped is not None:
            skipped.append((name, reason))
    tries = attempts or {}
    sizes = sizes or {}
    out.sort(key=lambda nm: (tries.get(audiofind.stem(nm[0]), 0), sizes.get(nm[0], 0), nm[1]))
    return [name for name, _mtime in out]


def _is_noise_name(name):
    """녹음이 아닌 Syncthing·안드로이드 부산물 이름인가 — 숨김(`.syncthing.*.tmp`·`.stfolder`·
    `.stignore`·`.trashed-*`), 받는 중 임시(`~syncthing~*`), 충돌 사본(`*.sync-conflict-*`).
    충돌 사본은 양쪽이 동시에 이름을 바꿀 때 Syncthing 이 만드는데, 녹음으로 읽으면 같은 회의가
    두 번 올라간다."""
    return (name.startswith(".") or name.startswith("~syncthing~")
            or ".sync-conflict-" in name)


def folder_listing(dirs=None):
    """[(파일명, mtime, 폴더)] — 폴더 전부 못 읽어야 None.

    폴더가 여럿인 건 갤럭시가 통화 녹음을 음성 녹음과 다른 폴더에 쓰기 때문이다
    (`audiofind.REC_FOLDERS`). 폴더 하나가 없거나(Syncthing 이 아직 안 만들었다) 권한이 막혀도
    나머지 폴더는 계속 훑는다 — 한 폴더의 실패를 전체 실패로 올리면 멀쩡한 녹음이 통째로
    안 올라온다. 못 읽은 폴더를 조용히 넘기면 통화 폴더가 안 읽혀 통화 녹음이 통째로 누락되던
    결함(2026-08-20)이 로그 한 줄 없이 재발하므로 상태가 바뀔 때 로그를 남긴다.
    `dirs` 기본은 `audiofind.REC_FOLDERS` — 부를 때 읽는다(시험이 갈아 끼운다)."""
    out, reached = [], False
    for d in (audiofind.REC_FOLDERS if dirs is None else dirs):
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            _log_dir_state(d, "목록 실패 — 폴더 없음/권한")
            continue
        reached = True
        _log_dir_state(d, "ok")
        for e in entries:
            if _is_noise_name(e.name):
                continue
            try:
                if not e.is_file():
                    continue      # 디렉터리(`.stversions` 등)·깨진 링크는 녹음이 아니다
                out.append((e.name, int(e.stat().st_mtime), d))
            except OSError:
                continue      # 목록을 읽는 사이에 사라진 파일
    return out if reached else None


def fetch_audio(name, rec_dir):
    """받는 폴더의 녹음을 spk-audio-inbox 로 복사 → 복사본 경로. 실패는 None.

    원본은 그대로 둔다(✅ 표시는 업로드까지 성공한 뒤 `mark_done` 이 — 조기 표시는 실패를
    영구화한다). mtime 은 옮기지 않는다 — 보존 정리 ③ 이 inbox mtime 을 '받은 시각' 으로 읽는다."""
    dest = os.path.join(INBOX_DIR, name)
    try:
        os.makedirs(INBOX_DIR, exist_ok=True)
        shutil.copyfile(os.path.join(rec_dir, name), dest)
    except OSError:
        return None
    return dest


def mark_done(name, rec_dir):
    """받는 폴더의 타워 사본 이름 끝에 ` ✅` — 양방향이라 Syncthing 이 폰 파일 이름도 바꾼다.

    반환값은 **✅ 표시가 서 있음이 보장되는가**다(이번에 붙였든 이미 붙어 있었든 True, 바꾸기가
    실패했을 때만 False). 호출자가 이걸 "✅ 표시 실패" 로그에 그대로 쓰므로, '이번에 붙였나' 로 바꾸면
    이미 표시된 파일이 실패로 잘못 보고된다. 표시가 안 붙어도 같은 녹음이 다시 돌지는 않는다:
    호출자가 표시 직전에 `mark_seen` 을 적고 다음 주기 후보 판정이 SEEN 을 본다. 그래서 ✅ 는
    사람이 폰에서 보는 표시이고, 재처리를 막는 방어선은 SEEN 이다 — 둘을 같은 것으로 보고 한쪽을
    지우지 마라. 대상 이름이 이미 있으면 바꾸지 않고 True 다(같은 녹음이 이미 표시됐다 —
    덮으면 앞 사본이 사라진다). 원본이 없으면(사람이 폰에서 지웠다) False."""
    if not audiofind.PULL_MARK or audiofind.PULL_MARK in name:
        return True      # 붙일 게 없거나 이미 붙어 있다 — 실패가 아니다
    root, ext = os.path.splitext(name)
    src = os.path.join(rec_dir, name)
    dst = os.path.join(rec_dir, f"{root} {audiofind.PULL_MARK}{ext}")
    if os.path.lexists(dst):
        return True
    try:
        os.rename(src, dst)
    except OSError:
        return False
    return True


def route_for_name(name, keyword=None):
    """파일명 → 업로드 트랙("memos"|"meetings").

    자동 생성부를 뗀 **사용자 접미사**의 끝 단어가 키워드와 정확히 같을 때만
    메모다 — 기본은 회의록. 접미사를 먼저 떼야 밑줄로 붙인 이름이 한 덩어리로
    뭉쳐 새지 않는다(2026-08-14 실측: `음성 260814_201819_메모.m4a` 가 stem
    통째로 한 단어가 되는 바람에 메모가 아니라 회의록으로 올라갔다).

    자동 패턴이 아닌 이름(전부 사용자 이름)도 같은 구분자로 나눈다 — 그래서
    `팀회의_메모.m4a` 는 이제 메모다(옛 동작은 회의록). 두 갈래의 단어 나누기가
    달라지면 설명할 수 없는 예외가 생기므로 일부러 한 벌로 뒀다(리뷰 I3)."""
    if keyword is None:
        keyword = MEMO_KEYWORD
    suffix = user_suffix(name)
    text = audiofind.stem(name) if suffix is None else suffix
    words = [w for w in SEPARATORS.split(text) if w]
    return "memos" if words and words[-1] == keyword else "meetings"


def _post(path, **fields):
    """관제소에 폼을 보낸다 → (HTTP 상태, 도착한 주소). 302 는 따라간다. 4xx·5xx 는 예외(HTTPError)다. 작업자 PC 에서는 다리의 소켓으로 간다
    (`config.console_opener`, 이슈 #20676)."""
    with open(TOKEN_FILE, encoding="utf-8") as f:
        token = f.read().strip()
    data = urllib.parse.urlencode({"token": token, **fields}).encode()
    # 머리에도 싣는다 — 직접 주소의 문(#20757)은 폼 칸의 토큰을 안 본다. 302 를 따라갈 때도 이 머리가 함께 간다
    req = urllib.request.Request(f"{CONSOLE}{path}", data=data, headers={"X-Watchdog-Token": token})
    opener = audiofind._wd_config().console_opener(req.full_url)
    with (opener.open if opener else urllib.request.urlopen)(req, timeout=30) as resp:
        got = resp.status, resp.url or ""
    _token_taken()
    return got


def upload(title, text, orig_name, route="meetings", size=None):
    """업로드 → (HTTP 상태, dedup 여부). urlopen 이 302 를 따라가 200 이 되므로
    2xx 면 성공이고, 서버가 붙인 `?dup=1` 로 '기존 건에 합쳐짐'을 구별한다
    (구별 못 하면 낭비된 전사를 성공으로 착각한다 — 리뷰 2R I5). `size` 는 소리의 바이트다 — 시각이 같은 앱 녹음과
    같은 것인지 콘솔이 가른다. 옛 콘솔은 모르는 칸을 그냥 넘긴다."""
    status, url = _post(f"/{route}/upload", title=title, text=text, source="audio",
                        orig_name=orig_name, orig_encoding="utf-8", **({} if size is None else {"rec_size": size}))
    return status, "dup=1" in url


def _notify(msg):
    """무인 실패를 사람에게 알린다 — 로그만 남기면 아무도 안 본다(리뷰 I4).

    관제소 `bin/notify`(이 파일에서 세 단계 위 관제소 디렉터리의 것, `audiofind._WD_DIR`)로 보낸다(결정 947.31) — 발송처는 env `WATCHDOG_NOTIFY_SINKS`
    나 사이트 설정 `[notify] sinks` 가 정한다(둘 다 없으면 discord 기본으로 가서 폰에 안 닿는다). 경보라 `--kind alert`. `bin/notify`
    는 늘 0 으로 끝나지만 rc 확인은 남긴다 — 실행 자체가 실패하면 로그로 드러난다."""
    try:
        r = subprocess.run(
            [os.path.join(audiofind._WD_DIR, "bin", "notify"),
             "--kind", "alert", msg], capture_output=True, timeout=20)
        if r.returncode != 0:
            _log(f"알림 실패(rc={r.returncode}): {msg}")
    except Exception as e:  # noqa: BLE001 — 알림 실패가 인제스트를 막지 않는다
        _log(f"알림 실패({e.__class__.__name__}): {msg}")


# --- 보존 기간 정리(이슈 #1946) ---------------------------------------------------
#
# 지우는 것은 넷이다. 기준 시각은 **회의 업로드 시각(mid 앞부분)** 이다 — 폰 파일 mtime 은
# 녹음 시각이고(이름을 바꿔 ✅ 를 붙여도 보존), inbox 파일 mtime 은 복사한 시각이라 회의와는 어긋난다.
#   ① inbox 음성·txt — 짝 회의가 모두 완료이고 가장 늦은 업로드가 보존 기간을 넘겼다
#   ② 변환 캐시 `spk-cache/<mid>.wav` — 그 회의가 완료+보존 기간 경과, 또는 회의가 지워졌다
#   ③ 짝 회의가 없는 inbox 파일(음성 메모·지운 회의) — **처리 완료(SEEN)일 때만**, 복사 시각
#      (inbox mtime — `fetch_audio` 는 mtime 을 옮기지 않아 복사한 시각이 박힌다)이 보존 기간을 넘겼다.
#      SEEN 에 없는 것은 미처리 녹음이라 절대 안 지운다(유실 방지)
#   ④ 받는 폴더의 ✅ 사본(지우면 Syncthing 이 폰 원본도 지운다) — ①과 같은 기준. 이름으로 짝이 없으면 녹음 시각과
#      크기로 찾는다(앱이 만든 회의록의 `orig_name` 에는 id 가 붙는다). 그래도 없으면
#      SEEN 이고 녹음 시각이 보존 기간 + 소급 상한(MAX_AGE)을 넘겼을 때만(녹음 뒤 MAX_AGE 안에 올라가므로 업로드 기준보다 늦게 지운다).
#      ✅ 없는 파일은 수거기가 손대지 않은 녹음이라 대상이 아니다
# 회의 디렉터리 안의 임베딩(`speakers.json` emb)·청취 클립은 지우지 않는다 — 화면·명명·교정이
# 그것만 쓴다. 원본이 지워진 뒤 재정리가 오면 identify.run 이 기존 speakers.json 을 지킨다.

_MID_TS = re.compile(r"^(\d{8}-\d{6})")


def upload_time(mid):
    """mid 앞부분(`YYYYMMDD-HHMMSS`, 업로드 시각 — 로컬 시각) → epoch. 못 읽으면 None."""
    m = _MID_TS.match(mid or "")
    if not m:
        return None
    try:
        return time.mktime(time.strptime(m.group(1), "%Y%m%d-%H%M%S"))
    except (ValueError, OverflowError):
        return None


def _read_state():
    try:
        with open(DIR_STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _write_state(state):
    """적었으면 True."""
    try:
        with open(DIR_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
    except OSError:
        return False
    return True


def _log_on_change(key, state, msg):
    """상태가 **바뀔 때만** 한 줄 — `_log_dir_state` 와 같은 상태 파일·같은 취지(5분 주기 소음 억제).
    키는 `prune:` 으로 시작해 녹음 폴더 키와 겹치지 않는다. 바뀌었으면 True."""
    prev = _read_state()
    old = prev.get(key)
    if old == state:
        return False
    prev[key] = state
    _write_state(prev)
    # 처음 보는 정상(ok)은 조용히 적는다 — '복구' 줄은 막혔다가 풀렸을 때만 뜻이 있다.
    if msg and not (old is None and state == "ok"):
        _log(msg)
    return True


def meeting_index(meetings_dir):
    """(stem → [(mid, 완료 여부, 업로드 시각)], mid → (완료 여부, 업로드 시각), 메타를 못 읽은 회의 수).

    짝은 `audiofind.match_names` 의 이름 stem 으로 맺는다(audiofind.resolve_audio 와 같은 열쇠). 메타를 못 읽는
    회의도 '완료 아님' 으로 둘째 사전에 넣는다 — 그 회의의 캐시를 '지운 회의' 로 오인해 지우지
    않게. 그런 회의는 stem 을 몰라 그 음성이 '짝 없음' 으로 보이므로, 셋째 값이 0 이 아니면 호출자가
    짝 없는 쪽 정리를 끈다(`unpaired_allowed`). 회의 목록 자체를 못 읽으면 (None, None, 0).

    합친 회의록(이슈 #20811)에 든 나뉜 회의록은 합친 것의 완료를 따르고, 보존 기간을 합친 때(`join.json` 의 `at`)부터도 센다 —
    업로드 시각만 보면 오래된 녹음을 합친 날 소리가 바로 지워진다. 못 읽은 합친 기록은 '못 읽은 회의' 로 센다."""
    by_stem, meetings, rows, broken = {}, {}, [], 0
    try:
        names = os.listdir(meetings_dir)
    except OSError:
        return None, None, 0
    for mid in names:
        d = os.path.join(meetings_dir, mid)
        if mid.startswith(".") or not os.path.isdir(d):
            continue
        try:
            with open(os.path.join(d, "meta.json"), encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            meta = None
        if not isinstance(meta, dict):
            meetings[mid] = (False, upload_time(mid))
            broken += 1
            continue
        meetings[mid] = (meta.get("status") == DONE_STATUS, upload_time(mid))
        rows.append((mid, {audiofind.stem(n) for n in audiofind.match_names(meta)}))
    recs, bad = joinfile.records(meetings_dir)
    for mid in bad:
        if mid in meetings:
            meetings[mid] = (False, meetings[mid][1])
        broken += 1
    parents = joinfile.parents(recs)
    heads = {}
    for head in set(parents.values()):
        if head in meetings:
            done, uploaded = meetings[head]
            heads[head] = (done, None if uploaded is None else max(uploaded, recs[head]["at"]))
    for mid, head in parents.items():
        if mid in meetings and head in heads:
            uploaded = meetings[mid][1]
            meetings[mid] = (heads[head][0], None if uploaded is None else max(uploaded, recs[head]["at"]))
    meetings.update(heads)
    for mid, keys in rows:
        for key in keys:
            if key:
                by_stem.setdefault(key, []).append((mid, *meetings[mid]))
    return by_stem, meetings, broken


def unpaired_allowed(meetings, broken, seen):
    """짝 없는 파일을 지워도 되나 → (가부, 막는 사유). 짝 판정을 믿을 수 없을 때 끈다.

    - 메타를 못 읽은 회의가 있다 — 그 회의의 음성이 '짝 없음' 으로 새어 완료 여부와 무관하게 지워진다
    - 회의가 0건인데 처리 완료 기록은 있다 — 회의 폴더 경로가 어긋났을 가능성이 크다(모든 음성이 짝 없음이 된다)"""
    if broken:
        return False, f"회의 메타 {broken}건을 못 읽음"
    if not meetings and seen:
        return False, "회의 0건인데 처리 완료 기록이 있음 — 회의 폴더 경로 확인"
    return True, ""


def _paired_expired(rows, now, days):
    """짝 회의가 **모두** 완료이고 가장 늦은 업로드가 보존 기간을 넘겼나. 업로드 시각을 못 읽는
    회의가 하나라도 있으면 남긴다(모르면 안 지운다)."""
    if not rows or not all(done for _mid, done, _ts in rows):
        return False
    stamps = [ts for _mid, _done, ts in rows]
    if any(ts is None for ts in stamps):
        return False
    return now - max(stamps) >= days * 86400


def plan_local_prune(index, meetings, seen, now, days=None, inbox_dir=None, cache_dir=None,
                     unpaired=False):
    """지울 타워 로컬 파일 [(경로, 사유)] — 판정만 하고 지우지 않는다. 짝 없는 inbox 파일은
    unpaired=True(`unpaired_allowed` 가 허락)일 때만 판정한다. 기본이 False 인 것은 모르면 안 지우는
    쪽이어서다 — 호출에서 인자 하나가 빠져도 깨진 회의의 음성이 새지 않는다."""
    days = RETENTION_DAYS if days is None else days
    if days <= 0 or index is None:
        return []
    inbox_dir = inbox_dir or INBOX_DIR
    cache_dir = cache_dir or CACHE_DIR
    out = []
    try:
        inbox = sorted(os.listdir(inbox_dir))
    except OSError:
        inbox = []
    for name in inbox:
        path = os.path.join(inbox_dir, name)
        if not os.path.isfile(path):
            continue
        stem = audiofind.stem(name)
        if not stem:
            continue
        rows = index.get(stem)
        if rows:
            if _paired_expired(rows, now, days):
                out.append((path, f"완료·업로드 {days:g}일 경과"))
            continue
        if not unpaired or stem not in seen:
            continue      # 짝 판정을 못 믿거나 미처리 녹음 — 유실 방지
        try:
            pulled = os.path.getmtime(path)
        except OSError:
            continue
        if now - pulled >= days * 86400:
            out.append((path, f"회의 없음·처리 완료·{days:g}일 경과"))
    try:
        cache = sorted(os.listdir(cache_dir))
    except OSError:
        cache = []
    for name in cache:
        mid, ext = os.path.splitext(name)
        path = os.path.join(cache_dir, name)
        if ext != ".wav" or not os.path.isfile(path):
            continue
        if name.endswith(".tmp.wav"):       # 이은 소리를 ffmpeg 가 쓰는 중이다(시한 30분) — 한 시간 넘은 것만 버려진 것이다
            try:
                if now - os.path.getmtime(path) >= 3600:
                    out.append((path, "캐시·쓰다 만 파일"))
            except OSError:
                pass
            continue
        if mid not in meetings:
            out.append((path, "캐시·회의 삭제됨"))
        elif _paired_expired([(mid, *meetings[mid])], now, days):
            out.append((path, f"캐시·완료·{days:g}일 경과"))
    return out


def _same_recording(name, rec_dir, texts, meetings):
    """✅ 사본과 같은 녹음으로 만든 회의록 [(mid, 완료 여부, 업로드 시각)] — 이름 속 시각과 크기로 찾는다. 메모는 안 준다(완료를
    기다리지 않는다). 크기를 모르면 같은 녹음으로, 상태를 모르면 완료 아님으로 친다 — 남기는 쪽이다."""
    try:
        size = os.path.getsize(os.path.join(rec_dir, name))
    except OSError:
        size = None
    mids = {row["doc"].partition("/")[2] for row in texts.get(apprec.at_of(name), ())
            if row["doc"].startswith("meetings/")
            and (size is None or row["size"] is None or apprec.same_size(size, [row["size"]]))}
    return [(mid, *meetings.get(mid, (False, None))) for mid in sorted(mids)]


def _file_stems(name):
    """폰의 파일 이름을 앱 녹음의 이름과 견줄 열쇠들 — 앱 녹음의 이름은 ✅ 없이 왔을 수 있고 긴 것은 잘려 있다(`apprec._clean_name`)."""
    plain = name.replace(" " + audiofind.PULL_MARK, "")
    return {audiofind.stem(n) for n in (name, apprec._clean_name(name), apprec._clean_name(plain))}


def _receiving(name, rec_dir, recs):
    """폰 앱이 같은 녹음을 받는 중인가 — 그 파일을 앱이 읽어 보내는 중이라 지우면 안 된다. 이름 속 시각과 크기로 찾고, 시각이 없는
    녹음(이름을 바꾼 것, 공유받은 것)은 파일 이름과 크기로 찾는다. 크기를 모르면 같은 녹음으로 친다(지우기는 못 되돌린다)."""
    at, stems = apprec.at_of(name), _file_stems(name)
    sizes = [r["size"] for r in recs if r["state"] == "receiving"
             and (r["at"] == at if apprec.rec_key(r["src"], r["at"]) else audiofind.stem(r["name"]) in stems)]
    if not sizes:
        return False
    try:
        size = os.path.getsize(os.path.join(rec_dir, name))
    except OSError:
        return True
    return None in sizes or apprec.same_size(size, sizes)


def plan_phone_prune(listing, index, meetings, texts, seen, now, days=None, unpaired=False, recs=()):
    """지울 폰 ✅ 원본 [(파일명, 폴더, 사유)] — 판정만. listing 은 folder_listing 의 [(이름, mtime, 폴더)], texts 는 `_text_rows`,
    recs 는 앱 녹음 목록(받는 중인 녹음과 같은 원본은 남긴다).
    짝 없는 ✅ 파일은 unpaired=True 일 때만 판정한다(기본 False — plan_local_prune 과 같은 이유)."""
    days = RETENTION_DAYS if days is None else days
    if days <= 0 or index is None or not audiofind.PULL_MARK:
        return []
    out = []
    for name, mtime, rec_dir in listing:
        if audiofind.PULL_MARK not in name or not name.lower().endswith(audiofind.AUDIO_EXTS):
            continue
        if _receiving(name, rec_dir, recs):
            continue
        stem = audiofind.stem(name)
        rows = index.get(stem)
        if rows:
            if _paired_expired(rows, now, days):
                out.append((name, rec_dir, f"완료·업로드 {days:g}일 경과"))
            continue
        if not unpaired or stem not in seen or now - mtime < days * 86400 + MAX_AGE:
            continue
        # 시각과 크기로 찾은 글은 막기만 한다 — 크기를 모르는 옛 글은 다른 녹음(「2부」)의 것일 수 있어, 그 글의 완료로 일찍 지우면 안 된다.
        near = _same_recording(name, rec_dir, texts, meetings)
        if not near or _paired_expired(near, now, days):
            what = "같은 녹음의 회의 완료" if near else "회의 없음"
            out.append((name, rec_dir, f"{what}·처리 완료·녹음 {days + MAX_AGE / 86400:g}일 경과"))
    return out


def _prune_context():
    """(index, meetings, seen, 짝 없는 정리 허용) — 두 정리가 같은 판단을 쓴다. 막힘·풀림은 바뀔 때만 로그."""
    index, meetings, broken = meeting_index(MEETINGS_DIR)
    if index is None:
        _log_on_change("prune:meetings-dir", "unreadable",
                       f"보존 정리 건너뜀 — 회의 목록을 못 읽었다: {MEETINGS_DIR}")
        return None, None, set(), False
    _log_on_change("prune:meetings-dir", "ok", "보존 정리 — 회의 목록을 다시 읽는다")
    seen = load_seen()
    ok, why = unpaired_allowed(meetings, broken, seen)
    _log_on_change("prune:unpaired", why or "ok",
                   f"보존 정리 — 짝 없는 파일은 남긴다: {why}" if why
                   else "보존 정리 — 짝 없는 파일 정리 다시 켬")
    return index, meetings, seen, ok


def prune_local(now=None):
    """보존 기간이 지난 inbox·캐시 파일을 지우고 지운 것을 로그로 남긴다. 지운 수를 돌려준다."""
    now = time.time() if now is None else now
    index, meetings, seen, unpaired = _prune_context()
    if index is None:
        return 0
    n = 0
    for path, reason in plan_local_prune(index, meetings, seen, now, unpaired=unpaired):
        try:
            os.remove(path)
        except OSError as e:
            _log(f"보존 정리 실패: {path} — {e}")
            continue
        n += 1
        _log(f"보존 정리({reason}): {path}")
    return n


def prune_folder(listing, now=None):
    """보존 기간이 지난 ✅ 사본을 받는 폴더에서 지운다 — 양방향이라 폰 원본도 지워진다. 지운 수를 돌려준다.

    판정은 `plan_phone_prune` 그대로다. 못 지운 것은 다음 주기에 다시 판정된다."""
    now = time.time() if now is None else now
    index, meetings, seen, unpaired = _prune_context()
    if index is None:
        return 0
    n = 0
    recs = _app_recs_all(now)
    if recs is None:
        return 0
    for name, rec_dir, reason in plan_phone_prune(listing, index, meetings, _text_rows(recs), seen, now,
                                                  unpaired=unpaired, recs=recs):
        try:
            os.remove(os.path.join(rec_dir, name))
        except OSError as e:
            _log(f"폰 보존 정리 실패: {rec_dir}/{name} — {e}")
            continue
        n += 1
        _log(f"폰 보존 정리({reason}): {rec_dir}/{name}")
    return n


# --- 폰 앱이 보낸 녹음(이슈 #20594) ------------------------------------------------
#
# 상태는 `apprec` 의 `rec.json` 이 든다: queued → text(시도 수를 먼저 올린다) → 콘솔이 글을 만들며 done.
# 어디서 죽어도 다음 주기가 잇는다 — `text` 로 남은 것은 다시 집고, 전사는 inbox 의 `.txt` 가 들고 있고,
# `done` 을 적은 뒤에 죽은 것은 `tidy_app` 이 마저 치운다.


def _app_recs_all(now):
    """지우는 쪽이 읽는 앱 녹음 — 다 못 읽었으면 None 이다. 못 읽은 것을 「받는 중인 것이 없다」로 치면 보내는 중인 원본을 지운다."""
    try:
        recs, unread = apprec.all_recs(deleted=True), apprec.unread(now)
    except OSError:
        unread = True
    _log_on_change("prune:app-recs", "unreadable" if unread else "ok",
                   "폰 보존 정리 건너뜀 — 앱 녹음을 다 못 읽었다" if unread else "폰 보존 정리 — 앱 녹음을 다시 읽는다")
    return None if unread else recs


def _app_recs():
    """앱 녹음 전부, 사람이 지운 표시까지. 자리를 못 읽어도 Syncthing 쪽은 돈다."""
    try:
        recs = apprec.all_recs(deleted=True)
    except OSError as e:
        _log_on_change("app:read", e.__class__.__name__, f"앱 녹음 자리를 못 읽음({e.__class__.__name__}) — 건너뜀")
        return []
    _log_on_change("app:read", "ok", "앱 녹음 자리를 다시 읽는다")
    return recs


def _text_there(doc):
    """앱 녹음이 가리키는 글(`meetings/<mid>`·`memos/<mid>`·`quick/<id>`)이 아직 있나 — 사람이 지웠을 수 있다."""
    folder, _, mid = doc.partition("/")
    where = {"meetings": MEETINGS_DIR, "memos": MEMOS_DIR, "quick": QUICK_DIR}.get(folder)
    return bool(where and mid) and os.path.isfile(os.path.join(where, mid, "meta.json"))


def _text_rows(recs):
    """녹음 시각 → 글들(`apprec.doc_rows`). 끝난 앱 녹음이 가리키는 글은 그 녹음의 크기로도 한 줄 더 넣는다. 사본을 ✅ 로
    닫을 때(`_sync_pick`)와 폰 원본을 지울 때(`plan_phone_prune`)가 이 표를 함께 본다 — 어긋나면 완료되지 않은 회의의 원본이
    지워진다."""
    rows = apprec.doc_rows(MEETINGS_DIR, MEMOS_DIR)
    for r in recs:
        if r["state"] == "done" and apprec.rec_key(r["src"], r["at"]) and _text_there(r["doc"]):
            rows.setdefault(r["at"], []).append({"doc": r["doc"], "size": r["size"], "app": True})
    return rows


def _inbox_drop(name):
    """inbox 의 소리와 전사를 지운다."""
    path = os.path.join(INBOX_DIR, name)
    for p in (path, os.path.splitext(path)[0] + ".txt"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(p)


def _shown(rec):
    """로그에 적는 이름 — 바로 녹음은 이름을 싣지 않고 id 앞자리만 적는다."""
    return rec["id"][:8] if rec["kind"] == apprec.QUICK else apprec.inbox_name(rec)


def _app_close(rec):
    """글이 된 앱 녹음의 뒷정리 — inbox 의 것을 보존 정리에 넘기고 `app-rec` 의 소리를 지운다. 바로 녹음은 화자 식별에
    안 쓰고 글과 소리가 `quick/` 에 있으니 inbox 의 것을 그 자리에서 지운다. 소리가 남았는지로 뒷정리가 덜 된 것을
    알아보므로(`tidy_app`) `app-rec` 의 소리 지우기가 마지막이다."""
    if rec["kind"] == apprec.QUICK:
        _inbox_drop(apprec.inbox_name(rec))
    else:
        mark_seen(apprec.inbox_name(rec))
    apprec.drop_audio(rec["id"])


def tidy_app(now):
    """덜 끝난 뒷정리를 마저 하고 오래된 것을 지운다. 말소리가 없던 녹음의 소리는 보존 기간 뒤에 지운다 — 바로 녹음은
    사람이 지울 때까지 둔다. 글이 안 된 바로 녹음의 소리가 백업 자리에 빠져 있으면(답하기 전에 죽었거나 그 뒤에 쌓인
    것) 여기서 둔다."""
    for name in (AUDIO_TMP, TEXT_TMP):
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(INBOX_DIR, name))
    for rec in _app_recs():
        if apprec.audio_path(rec) is None:
            continue
        apprec.hold(rec, QUICK_DIR)
        if rec["state"] == "done":
            _app_close(rec)
        elif (rec["why"] == "empty" and rec["kind"] != apprec.QUICK
              and 0 < RETENTION_DAYS * 86400 <= now - rec["updated"]):
            apprec.drop_audio(rec["id"])
    apprec.prune(now)


def _app_link(rec, name):
    """앱 녹음의 소리를 inbox 에 잇는다 → 그 자리. 화자 식별이 회의록의 `orig_name` 으로 거기서 찾는다.
    mtime 을 지금으로 바꾼다 — 보존 정리 ③ 이 inbox mtime 을 '받은 시각' 으로 읽는데, 도구가 없어 몇 주 밀린 녹음이면
    이은 다음 주기에 곧바로 지워진다."""
    src = apprec.audio_path(rec)
    if src is None:
        raise FileNotFoundError("받은 소리가 없다")
    os.makedirs(INBOX_DIR, exist_ok=True)
    dest, tmp = os.path.join(INBOX_DIR, name), os.path.join(INBOX_DIR, AUDIO_TMP)
    with contextlib.suppress(FileNotFoundError):
        os.remove(tmp)
    try:
        os.link(src, tmp)
    except OSError:
        shutil.copyfile(src, tmp)
    os.utime(tmp)
    os.replace(tmp, dest)
    with contextlib.suppress(FileNotFoundError):
        os.remove(tmp)          # 이미 같은 파일로 이어져 있으면 이름 바꾸기가 아무 일도 안 한다
    return dest


def _app_unlink(rid, name):
    """글이 못 된 녹음을 inbox 에서 뺀다 — 처리 이력에 없는 파일은 보존 정리가 안 지워 목소리가 계속 남는다. 소리의
    정본은 `app-rec` 에 있다. 전사는 다음 주기가 쓰니 두고, 사람이 그새 녹음을 지웠으면 그것도 지운다."""
    rec, path = apprec.load(rid), os.path.join(INBOX_DIR, name)
    if rec and rec["state"] == "done":
        return                  # 답이 늦은 콘솔이 방금 글을 만들었다 — 화자 식별이 이 소리를 찾는다
    for p in [path] + ([] if rec else [os.path.splitext(path)[0] + ".txt"]):
        with contextlib.suppress(FileNotFoundError):
            os.remove(p)


def _app_fail(rid, name, tries):
    """한 번 실패했다 — 다시 줄을 세우고, 다섯 번째면 멈추고 한 번 알린다. 바로 녹음은 알리지 않고 목록에만 남는다."""
    over = tries >= apprec.TRY_MAX
    moved = apprec.update_if(rid, ("queued", "text"),
                             **({"state": "failed", "why": "repeat"} if over else {"state": "queued"}))
    _app_unlink(rid, name)
    if moved and over:
        _log(f"앱 녹음 {apprec.TRY_MAX}번 실패 — 멈춤: {_shown(moved)}")
        if moved["kind"] == apprec.QUICK:
            return
        _notify(f"폰에서 받은 녹음을 {apprec.TRY_MAX}번 해도 글로 못 옮겼다: {audiofind.stem(name)} — 로그 확인")


def _probe_text_room():
    """전사를 적을 수 있나를 작은 파일을 정말 적어 봐서 안다(못 적으면 OSError). 할당량(`EDQUOT`)은 남은 자리에 안 보인다.
    압축·지연 할당이 가리지 않게 난수를 적고 디스크까지 내린다. 어떻게 지든 적던 파일은 치운다."""
    tmp = os.path.join(INBOX_DIR, TEXT_TMP)
    try:
        with open(tmp, "wb") as f:
            f.write(os.urandom(PROBE_BYTES))
            f.flush()
            os.fsync(f.fileno())
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.remove(tmp)


def _app_no_space(rid, name, tries, since):
    """디스크가 찼다 — 녹음 탓이 아니니 시도 수로 세지 않고, 자리가 나면 다음 주기가 잇는다. inbox 의 것을 먼저 치운다:
    반쪽 사본이 남은 자리를 다 쓰고 있으면 시도 수를 되돌려 적지도 못한다. 이번에 한 일은 남은 것이 없어 나아간 때도 시도 앞(`since`)으로
    되돌린다 — 안 그러면 디스크가 찬 동안 하나로 받기의 여섯 시간이 안 간다."""
    for tmp in (AUDIO_TMP, TEXT_TMP):
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(INBOX_DIR, tmp))
    _app_unlink(rid, name)
    apprec.update_if(rid, ("text",), still=True, state="queued", tries=tries - 1, updated=since)
    _log_on_change("app:disk", "full", "디스크에 자리가 없어 앱 녹음을 글로 못 옮긴다 — 자리가 나면 잇는다")


def _token_refused(code):
    """콘솔이 토큰을 안 받았다. 시도 수를 세지 않으니 저절로 멈추지 않는다 — 하루 이어지면 한 번 알리고, 받아 줄 때까지 다시
    알리지 않는다. 하루 넘게 거절이 없었으면(PC 를 껐거나 올릴 것이 없었다) 그때부터 다시 잰다."""
    now, state = time.time(), _read_state()
    row = state.get(REFUSED_KEY) or {"since": now, "last": now, "told": False}
    if now - row["last"] > REFUSED_FOR:
        row["since"] = now
    tell = not row["told"] and now - row["since"] >= REFUSED_FOR
    row.update(last=now, told=row["told"] or tell)
    state[REFUSED_KEY] = row
    if _write_state(state) and tell:        # 못 적으면 알리지 않는다 — 주기마다 알리게 된다
        _log(f"콘솔이 하루 넘게 토큰을 안 받는다({code})")
        _notify(f"관제소가 폰에서 받은 녹음의 글을 하루 넘게 안 받는다({code}) — 관제소 토큰 확인")


def _token_taken():
    state = _read_state()
    if state.pop(REFUSED_KEY, None) is not None:
        _write_state(state)


def _console_away(err, text):
    """녹음 탓이 아닌 실패인가 — 콘솔이 꺼졌거나, 아직 이 주소를 모르는 판이다. 수거기는 머지하면 바로 새것이고 콘솔은
    배포해야 새것이라 그 틈이 몇 시간일 수 있다. 옛 콘솔은 모르는 주소의 64KB 넘는 글에 404 가 아니라 413 을 준다."""
    if not isinstance(err, urllib.error.HTTPError):
        return True
    if err.code == 413:
        return len(urllib.parse.quote_plus(text)) < TEXT_MAX - 1024      # 새 콘솔은 받을 크기다
    return err.code in (401, 403, 404, 429) or err.code > 500


def _app_beat(rid):
    with contextlib.suppress(OSError):      # 못 적어도 몇 시간짜리 전사를 버리지 않는다
        apprec.touch(rid)


def _app_one(rec):
    """앱 녹음 한 건을 글로 바꾼다. 같은 녹음의 글이 이미 있으면(Syncthing 으로 먼저 됐다) 그것을 가리킨다."""
    rid, name, tries = rec["id"], apprec.inbox_name(rec), rec["tries"] + 1
    shown = _shown(rec)
    doc = None
    if apprec.rec_key(rec["src"], rec["at"]):
        doc = apprec.pick_doc(apprec.doc_rows(MEETINGS_DIR, MEMOS_DIR).get(rec["at"], []), rec["size"])
    # 전사가 남아 있으면 올려 보낸다 — 콘솔이 이 녹음의 글을 만들고 죽었을 수 있고, 못 띄운 정리 세션은 콘솔만 띄운다.
    if doc and (tries > apprec.TRY_MAX or cached_transcript(os.path.join(INBOX_DIR, name)) is None):
        rec = apprec.finish(rid, lambda _rec: doc)
        if rec and rec["state"] == "done":
            _log(f"앱 녹음 — 같은 녹음의 글이 이미 있다: {name}")
            _app_close(rec)
        return
    if tries > apprec.TRY_MAX:              # 마지막 시도가 프로세스째 죽었다
        _app_fail(rid, name, tries)
        return
    # 시도 수는 전사 **전에** 올린다 — 프로세스째 죽으면(systemd 상한) 사후에 셀 수 없다.
    # 다시 하는 것만으로는 나아간 것이 아니다(`still`) — 전사를 정말 시작할 때 적는다.
    begun = apprec.update_if(rid, ("queued", "text"), still=True, state="text", tries=tries)
    if begun is None:
        return                              # 그새 지웠다
    try:
        path = _app_link(rec, name)
        text = cached_transcript(path)
        if text is None:
            # 전사를 적을 자리부터 본다 — 없으면 주기마다 몇 시간씩 헛돈다(세지 않으니 다섯 번에 멈추지도 않는다).
            if shutil.disk_usage(INBOX_DIR).free < 2 * TEXT_MAX:
                raise OSError(errno.ENOSPC, "전사를 적을 자리가 없다")
            _probe_text_room()
            from spk import transcribe
            _log(f"앱 녹음 전사 시작(시도 {tries}회째): {shown}")
            t0 = time.time()
            _app_beat(rid)
            # 전사는 녹음 길이의 두세 배 걸리고 그동안 기록이 안 바뀐다 — 하나로 받기로 한 묶음이 멎은 것으로 읽지 않게 알린다
            text = transcribe.transcribe(path, beat=lambda: _app_beat(rid))
            _log(f"전사 {time.time() - t0:.0f}s: {shown}")
            if text.strip():
                save_transcript(path, text)
    except Exception as e:  # noqa: BLE001 — 원인을 적고 다음 주기에 다시 한다
        if apprec.disk_full(e):
            _app_no_space(rid, name, tries, begun["updated"])
            return
        why = e.__class__.__name__ if rec["kind"] == apprec.QUICK else e      # 예외 글에 이름이 섞인다
        _log(f"앱 녹음 전사 실패(시도 {tries}회째): {shown} — {why}")
        _app_fail(rid, name, tries)
        return
    _log_on_change("app:disk", "ok", "디스크에 자리가 나 앱 녹음을 다시 글로 옮긴다")
    if not text.strip():
        _log(f"전사 결과 빈 텍스트 — 말소리가 없는 앱 녹음: {shown}")
        apprec.update_if(rid, ("text",), state="failed", why="empty")
        _app_unlink(rid, name)
        return
    err = None
    # 바로 녹음은 제 주소로 올린다 — 앞 판으로 되돌린 콘솔은 메모가 아닌 종류를 다 회의록으로 만들고 정리 세션까지 띄운다.
    # 모르는 주소면 404·413 이라 `_console_away` 가 새 콘솔을 기다린다.
    where = f"/meetings/rec/{rid}/text"
    if rec["kind"] == apprec.QUICK:
        from spk import transcribe
        where, text = f"/thoughts/{rid}/text", transcribe.plain(text)
    try:
        _post(where, text=text)
    except (OSError, http.client.HTTPException) as e:
        err = e
    # 성공은 답이 아니라 녹음의 상태로 안다 — 콘솔이 글을 만들고 답만 끊겼을 수 있다.
    rec = apprec.load(rid)
    if rec is None:
        _log(f"전사하는 사이에 지운 앱 녹음: {shown}")
        _app_unlink(rid, name)
    elif rec["state"] == "done":
        _log_on_change("app:console", "ok", "콘솔이 앱 녹음의 글을 다시 받는다")
        _log(f"앱 녹음 → {rec['doc']}: {shown}")
        _app_close(rec)
    elif _console_away(err, text):
        why = str(getattr(err, "code", "")) or (err.__class__.__name__ if err else "녹음을 모르는 콘솔")
        _log_on_change("app:console", why, f"콘솔이 앱 녹음의 글을 안 받는다({why}) — 전사는 두고 다음 주기에 다시 올린다")
        if why in ("401", "403"):
            _token_refused(why)
        # inbox 의 소리도 둔다 — 답만 늦은 콘솔이 곧 글을 만들면 화자 식별이 찾는다.
        apprec.update_if(rid, ("text",), still=True, state="queued", tries=tries - 1)
    else:
        _log(f"앱 녹음 업로드 실패(시도 {tries}회째): {shown} — {err}")
        _app_fail(rid, name, tries)


# --- 한 바퀴 ---------------------------------------------------------------------


def _sync_listing():
    """받는 폴더의 목록. 폴더를 안 정했거나 하나도 못 읽으면 None 이고, 까닭은 바뀔 때만 찍는다 — 5분 주기라 매번
    찍으면 같은 줄이 하루 288번 쌓인다."""
    if not audiofind.REC_FOLDERS:
        _log_on_change("folder:config", "empty",
                       "받는 폴더 없음 — site.toml [plugins.meetings] rec_folders 가 비었다, 건너뜀")
        return None
    _log_on_change("folder:config", "ok", "")
    listing = folder_listing()
    if listing is None:
        _log_on_change("folder:reach", "fail", "받는 폴더를 하나도 못 읽음 — 건너뜀")
        return None
    _log_on_change("folder:reach", "ok", "받는 폴더 다시 읽힘")
    return listing


def _deleted(name, size, recs):
    """사람이 지운 앱 녹음의 사본인가 — 카드에서 녹음을 지웠거나, 만든 글을 지웠다. 같은 녹음이 하나라도 살아 있으면(이름을
    바꿔 다시 보냈다) 아니다."""
    at = apprec.at_of(name)
    gone, alive = [], []
    for r in recs:
        if r["at"] == at and apprec.rec_key(r["src"], r["at"]):
            dead = r["state"] == "deleted" or (r["state"] == "done" and not _text_there(r["doc"]))
            (gone if dead else alive).append(r["size"])
    return apprec.same_size(size, gone) and not apprec.same_size(size, alive)


def _sync_drop(name):
    """지운 녹음의 사본을 닫는다. **✅ 는 달지 않는다** — 달면 보존 정리가 폰의 원본까지 지우는데, 사람이 지운 것은 관제소의
    것뿐이다. 앞서 옮기다 만 소리와 전사가 inbox 에 있으면 함께 지운다."""
    mark_seen(name)
    _inbox_drop(name)


def _sync_pick(recs, tried, told):
    """Syncthing 쪽에서 다음에 할 것 → (시도 횟수, 바이트, 파일명, 폴더), 없으면 None.

    앱으로도 온 녹음은 여기서 가른다. 이름 속 시각도 크기도 같아야 같은 녹음이다. **시각만 같으면 닫지도 막지도 않는다** —
    다른 녹음을(폰에서 잘라 둔 「2부」, 앱과 무관한 글) 전사 없이 닫으면 보존 정리가 폰의 원본까지 지운다. 앱이 만든 글이
    있으면 처리 완료로 닫고 ✅ 를 붙인다(`_text_rows`). 앱 것이 아직이면 두고 간다. 앱 것이 실패했거나 하루 넘게 받다
    멈췄으면 막지 않는다 — 이쪽이 만든다. 받는 중인 것은 기다리다 소급 상한에 걸릴 사본도 막지 않는다. 사람이 앱 것을
    지웠으면(녹음이든 만든 글이든) 이쪽도 만들지 않고 닫는다(`_sync_drop`)."""
    now = time.time()
    # 파일명 → 그 파일이 있던 폴더. 복사·✅표시가 폴더를 따라가야 통화 녹음이
    # 음성 녹음 폴더에서 헛짚지 않는다. 후보 판정 자체는 폴더와 무관하다.
    # 같은 파일명이 두 폴더에 있으면 **먼저 본 폴더가 이긴다** — 뒤가 덮으면
    # 앞 폴더 원본이 SEEN 에 잠긴 채 영영 처리되지 않는다. 로컬 inbox 는 평평해
    # 파일도 서로 덮으므로, 사람이 알아야 할 상황이라 로그를 남긴다.
    listing, rec_of, sizes = [], {}, {}
    for name, mtime, d in _sync_listing() or []:
        if name in rec_of:
            if name not in told:
                told.add(name)
                _log(f"파일명 중복(앞 폴더 우선): {name} — {rec_of[name]} vs {d}")
            continue
        rec_of[name] = d
        listing.append((name, mtime))
        with contextlib.suppress(OSError):
            sizes[name] = os.path.getsize(os.path.join(d, name))
    made, busy, coming = {}, {}, {}         # 녹음 시각 → 크기들. 글이 있다 · 차례를 기다리거나 전사 중 · 받는 중
    for r in recs:
        if apprec.rec_key(r["src"], r["at"]):
            into = (busy if r["state"] in ("queued", "text")
                    else coming if r["state"] == "receiving" and now - r["updated"] <= 86400 else {})
            into.setdefault(r["at"], []).append(r["size"])
    for at, rows in _text_rows(recs).items():
        made[at] = [row["size"] for row in rows if row["app"]]

    def same(name, group):
        return apprec.same_size(sizes.get(name), group.get(apprec.at_of(name), ()))
    late = {name for name, mtime in listing if now - mtime > MAX_AGE - WAIT_SLACK}
    seen = load_seen()
    skipped, attempts = [], load_attempts()
    todo, dup, wait, gone = [], [], [], []
    for name in candidates(listing, now=now, known_stems=seen, skipped=skipped, attempts=attempts, sizes=sizes):
        if same(name, made):
            mark_seen(name)
            dup.append(name + ("" if mark_done(name, rec_of[name]) else " (✅ 표시 실패)"))
        elif same(name, busy) or (same(name, coming) and name not in late):
            wait.append(name)
        elif _deleted(name, sizes.get(name), recs):
            _sync_drop(name)
            gone.append(name)
        elif name not in tried:
            todo.append(name)
    _log_on_change("app:dup", dup, f"글이 이미 있는 녹음 — 전사 없이 닫음: {', '.join(dup)}" if dup else "")
    _log_on_change("app:wait", wait, f"앱으로도 온 녹음 — 앱 쪽을 기다림: {', '.join(wait)}" if wait else "")
    _log_on_change("app:gone", gone, f"사람이 지운 녹음 — 전사 없이 닫음: {', '.join(gone)}" if gone else "")
    for name, reason in skipped:
        # 제외는 조용히 넘긴다(알림 없음 — 실수 녹음까지 폰을 울리는 게 애초에
        # 제거하려던 소음이다). 다만 "왜 안 올라왔지" 를 뒤에서 확인할 수 있게
        # stem 당 한 줄만 남긴다.
        if _append_stem(SKIPPED_FILE, name):
            _log(f"동기화 제외({reason}): {name}")
    if not todo:
        return None
    name = todo[0]
    return attempts.get(audiofind.stem(name), 0), sizes.get(name, 0), name, rec_of[name]


def _next(tried, told):
    """다음에 할 한 건 → (`tried` 에 넣을 것, 하는 함수). 없으면 None. 두 길을 합쳐 덜 시도한 것, 짧은 것부터다."""
    recs = _app_recs()
    sync = _sync_pick(recs, tried, told)
    app = apprec.next_item(recs, tried)
    if app and (sync is None or (app["tries"], app["size"]) <= sync[:2]):
        return app["id"], lambda: _app_one(app)
    if sync:
        return sync[2], lambda: _sync_one(*sync[2:])
    return None


def run():
    """한 바퀴 → 종료값. 예상 못 한 예외가 있었으면 나머지를 다 돈 뒤 1 이다 — 0 이면 유닛이 성공으로 보여 로그를 열기 전에는
    아무도 모른다. 배치 화면의 타이머 알림은 실패로 바뀔 때 한 번뿐이라 주기마다 1 이어도 되풀이하지 않는다."""
    started, rc = time.time(), 0
    # 보존 정리는 받는 폴더와 무관하게 먼저 돈다 — 폴더가 안 읽혀도 타워 쪽은 정리된다.
    # 정리가 어떤 이유로 터져도 수거를 막지 않는다.
    try:
        prune_local()
    except Exception as e:  # noqa: BLE001
        _log(f"보존 정리 예외: {e.__class__.__name__}: {e}")
        rc = 1
    try:
        tidy_app(started)
    except Exception as e:  # noqa: BLE001
        _log(f"앱 녹음 정리 예외: {e.__class__.__name__}: {e}")
        rc = 1
    listing = _sync_listing()
    if listing is not None:
        try:
            prune_folder(listing)
        except Exception as e:  # noqa: BLE001
            _log(f"폰 보존 정리 예외: {e.__class__.__name__}: {e}")
            rc = 1
    # 한 건을 끝낼 때마다 목록을 다시 읽는다 — 긴 전사가 도는 사이에 온 짧은 녹음이 다음 차례다.
    # 한 번 손댄 것은 이 실행에서 다시 집지 않는다(실패하면 다음 주기가 다시 한다).
    tried, told = set(), set()
    while (pick := _next(tried, told)) is not None:
        if time.time() - started > PICK_FOR:
            _log(f"시작한 지 {PICK_FOR // 60}분이 지났다 — 남은 녹음은 다음 주기가 잇는다")
            return rc
        key, work = pick
        tried.add(key)
        try:
            work()
        except Exception as e:  # noqa: BLE001 — 한 건이 터져도 나머지는 한다
            _log(f"수거 예외: {e.__class__.__name__}: {e}")
            rc = 1
    return rc


def _sync_one(name, rec_dir):
    """Syncthing 녹음 한 건 — 복사, 전사, 업로드, ✅."""
    # 정확한 파일명으로 복사 — stem 재해석은 ✅ 붙은 동명 파일을 집는다(I2).
    # ✅ 표시는 업로드까지 성공한 뒤에(I4) — 조기 표시는 실패를 영구화한다.
    path = fetch_audio(name, rec_dir)
    if path is None:
        _log(f"pull 실패: {name}")
        # 전사·업로드 실패는 알리면서 복사 실패만 무음이면, 새로 열린 폴더의
        # 권한·경로 문제가 5분마다 288회/일 조용히 반복되다 소급 상한으로
        # 사라진다. stem 당 한 번만 알린다(SKIPPED 와 같은 dedup).
        if _append_stem(PULL_FAIL_FILE, name):
            _notify(f"pull 실패: {audiofind.stem(name)} — 받는 폴더 확인")
        return
    _log(f"pull: {name}")
    text = cached_transcript(path)      # 지난 주기 실패분은 재전사하지 않는다
    if text:
        _log(f"전사 캐시 재사용: {name}")
    else:
        from spk import transcribe
        # 시도 기록은 전사 **전에** — systemd 타임아웃은 프로세스를 통째로
        # 죽이므로(SIGTERM) 사후에 셀 수 없다. 시작 로그도 같은 이유다:
        # 2026-09-17 에는 로그에 `pull:` 만 찍혀 있어 어디서 멈췄는지
        # journalctl 을 봐야 알 수 있었다(이슈 #644).
        tries = bump_attempt(name)
        _log(f"전사 시작(시도 {tries}회째): {name}")
        if tries == ATTEMPT_ALERT_AT:
            _notify(f"전사 {tries}회째 시도(실패 {tries - 1}회):"
                    f" {audiofind.stem(name)}"
                    f" — 녹음이 길면 타임아웃일 수 있다, 로그 확인")
        t0 = time.time()
        try:
            text = transcribe.transcribe(path)
        except Exception as e:  # noqa: BLE001 — 원인 기록 + 사람에게 알림
            _log(f"전사 실패: {name} — {e}")
            # 알림은 첫 시도의 실패만 — 되풀이는 위 문턱 경고(`ATTEMPT_ALERT_AT`)가 한 번 맡는다.
            # 매번 내면 같은 녹음 하나로 폰이 주기마다 울린다(이슈 #1231). 로그는 매번 남긴다.
            if tries == 1:
                _notify(f"전사 실패: {audiofind.stem(name)} — 로그 확인")
            return
        _log(f"전사 {time.time() - t0:.0f}s: {name}")
    if _deleted(name, os.path.getsize(path), _app_recs()):
        _log(f"전사하는 사이에 사람이 지운 녹음 — 올리지 않고 닫음: {name}")
        _sync_drop(name)
        return
    if not text.strip():
        # 빈 전사는 무음 녹음(VAD 가 전부 걸러낸 파일)이다 — 열어 두면 매
        # 주기 재전사 + 같은 폰 알림이 반복된다(2026-08-14 실측: 5분마다
        # 3회 연속 발송). 처리 완료로 닫는다 — 재시도해도 결과가 같은
        # 입력이라 '업로드 성공만이 닫는다' 원칙의 예외가 맞다.
        _log(f"전사 결과 빈 텍스트 — 무음 녹음으로 보고 처리 종료: {name}")
        _notify(f"빈 녹음이라 건너뜀: {audiofind.stem(name)}")
        mark_seen(name)
        if not mark_done(name, rec_dir):
            _log(f"✅ 표시 실패(폰 표시만 누락 — 재처리는 SEEN 이 막는다): {name}")
        return
    try:
        save_transcript(path, text)
    except OSError as e:
        _log(f"전사 텍스트 저장 실패: {name} — {e}")
    title = audiofind.stem(name)
    route = route_for_name(name)
    label = "메모" if route == "memos" else "회의록"
    _log(f"파일명 분기 → {label}: {name}")
    try:
        code, dup = upload(title, text, orig_name=name, route=route, size=os.path.getsize(path))
    except Exception as e:  # noqa: BLE001 — 4xx/5xx 도 여기로 온다(HTTPError)
        _log(f"업로드 실패: {title} — {e}")
        _notify(f"{label} 업로드 실패: {title} — 재시도 필요")
        return
    _log(f"업로드({label}) HTTP {code}"
         f"{' (기존 건에 합쳐짐)' if dup else ''}: {title}")
    # dedup 도 '이 녹음은 이미 회의가 됐다'는 뜻이라 처리 완료로 닫는다
    mark_seen(name)
    if not mark_done(name, rec_dir):
        _log(f"✅ 표시 실패(폰 표시만 누락 — 재처리는 SEEN 이 막는다): {name}")


if __name__ == "__main__":
    sys.exit(run())
