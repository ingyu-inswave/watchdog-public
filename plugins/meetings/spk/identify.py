"""화자 식별 본 구축 코어 — 회의 음성 resolver·갤러리 매칭·병합 감지.
(spec: specs/2026-08-10-speaker-id-integration-design.md)

음성지문(생체정보)은 **타워 로컬에만** 둔다 — 갤러리
`~/.watchdog/speaker-gallery.json` + 회의별 `speakers.json`(클러스터 평균 `emb` —
정정 시 갤러리 감산에 필요해 함께 저장한다). 외부 API·업로드 경로는 두지 않는다.
클러스터 평균 임계 0.80 은 파일럿 실측(동일인 최저 0.896 / 타인 최고 0.640)에서
양쪽 0.1 여유를 둔 값 — 세그먼트 단위 임계(0.705)와 혼용 금지."""
import importlib.util
import json
import os
import re
import sys

import numpy as np

# 관제소 디렉터리(이 파일에서 spk·meetings·plugins 세 단계 위).
_WD_DIR = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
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
GALLERY_PATH = os.path.join(WD_HOME, "speaker-gallery.json")
MATCH_LOG = os.path.join(WD_HOME, "speaker-match-log.jsonl")
AUDIO_DIRS = [os.path.expanduser("~/stt-inbox"),
              os.path.join(WD_HOME, "spk-audio-inbox")]
AUDIO_EXTS = (".m4a", ".wav", ".mp3", ".ogg")
MATCH_THR = 0.80      # 갤러리 매칭(클러스터 평균 코사인)
MERGE_THR = 0.80      # 반분 코사인 미만이면 복수 인물 의심
MIN_WINDOWS = 10      # 주요 클러스터 컷(≈발화 30초+)

_ORIG = re.compile(r"_original\d*$")
# pull 완료 마커 — 폰 녹음 파일명에 붙여 "이미 가져간 녹음"을 사용자가 폰에서
# 구분하게 한다(2026-08-10 사용자 요구). stem 비교에서는 벗겨 재매칭을 보존한다.
PULL_MARK = os.environ.get("SPK_PULL_MARK", "✅")


def _stem(name):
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


def resolve_audio(orig_name, title, dirs=None):
    """STT 파일명(우선)·회의명으로 음성 파일을 찾는다. 없으면 None."""
    wanted = [w for w in (_stem(orig_name), _stem(title)) if w]
    if not wanted:
        return None
    for d in dirs if dirs is not None else AUDIO_DIRS:
        try:
            files = sorted(os.listdir(d))
        except OSError:
            continue
        for f in files:
            if f.lower().endswith(AUDIO_EXTS) and _stem(f) in wanted:
                return os.path.join(d, f)
    return None


# 폰 pull — txt 인입이 트리거고 그 회의 음성만 가져온다(전체 녹음 동기화 회피,
# 사용자 제안 2026-08-10). Termux sshd 죽어 있으면 조용히 None → no-audio.
# 주소는 site.toml `[plugins.meetings] phone_ssh`(이슈 #1051). 비면 폰을 안 부른다.
PHONE_SSH = os.environ.get("SPK_PHONE_SSH") or _wd_config().sitecfg.section("meetings").get("phone_ssh", "")
PHONE_PORT = os.environ.get("SPK_PHONE_PORT", "8022")
# 훑을 녹음 폴더들 — 갤럭시는 음성 녹음과 **통화 녹음을 다른 폴더에 쓴다**
# (`Recordings/Voice Recorder` vs `Recordings/Call`). 한 곳만 보면 통화로 한
# 회의는 파일명 게이트(is_named·통화 접두 처리)를 이미 통과하는데도 목록에
# 들지 못해 영영 안 올라온다 — 2026-08-20 실측: 이름까지 붙인 통화 녹음
# `통화 장도윤 수석_260820_160026_sitea_sql성능이슈문의.m4a` 가 누락됐다.
# 폴더 부재·권한 실패는 폴더별로 삼킨다(한 폴더가 없어도 나머지는 훑는다).
# 폰에는 `Recordings/Sounds/`(워치 녹음)도 있지만 대상이 아니다 — 회의 음성이
# 아니고, 2026-08-20 실측 시 하위에 `Watch/` 디렉터리뿐 파일이 0건이었다.
_DEFAULT_REC_DIRS = ["storage/shared/Recordings/Voice Recorder",
                     "storage/shared/Recordings/Call"]


def _env_rec_dirs():
    """`SPK_PHONE_DIRS`(`:` 구분) > 단일 `SPK_PHONE_DIR`(옛 이름) > 기본값."""
    env = os.environ.get("SPK_PHONE_DIRS") or os.environ.get("SPK_PHONE_DIR")
    if env:
        return [d for d in env.split(":") if d]
    return list(_DEFAULT_REC_DIRS)


PHONE_REC_DIRS = _env_rec_dirs()
# 단일 폴더를 전제하는 호출자용 기본값(= 음성 녹음 폴더). 새 코드는 폴더를
# 인자로 넘겨라 — 통화 녹음은 여기에 없다.
PHONE_REC_DIR = PHONE_REC_DIRS[0]


def _ssh_opts():
    return ["-p", PHONE_PORT, "-o", "ConnectTimeout=5", "-o", "BatchMode=yes"]


def mark_phone_file(name, runner=None, rec_dir=None):
    """폰 파일명에 완료 마커 — best-effort(실패해도 호출자 흐름은 성공이다).

    반환값은 **폰에 완료 표시가 서 있음이 보장되는가**다(이번에 붙였든 이미
    붙어 있었든 True, mv 가 실패했을 때만 False). 호출자가 이걸 "마킹 실패"
    로그에 그대로 쓰므로, '이번에 붙였나' 로 바꾸면 이미 마킹된 파일이 실패로
    잘못 보고된다. `rec_dir` 은 그 파일이 실제로 있던 폴더다 — 빠뜨리면
    통화 녹음을 음성 녹음 폴더에서 mv 하려다 실패한다. 그 결과는 **재수거가
    아니라** "폰에 처리 완료 표시가 안 붙는다" 다: 호출자가 mark 직전에
    `mark_seen` 을 적고 다음 주기 후보 판정이 SEEN 을 보므로 같은 녹음이 다시
    돌지는 않는다. 그래서 ✅ 는 사람이 폰에서 보는 표시이고, 재처리를 막는
    방어선은 SEEN 이다 — 둘을 같은 것으로 보고 한쪽을 지우지 마라."""
    import shlex
    import subprocess
    runner = runner or subprocess.run
    if not PULL_MARK or PULL_MARK in name:
        return True      # 붙일 게 없거나 이미 붙어 있다 — 실패가 아니다
    rec_dir = rec_dir or PHONE_REC_DIR
    root, ext = os.path.splitext(name)
    src = shlex.quote(f"{rec_dir}/{name}")
    dst = shlex.quote(f"{rec_dir}/{root} {PULL_MARK}{ext}")
    try:
        r = runner(["ssh", *_ssh_opts(), PHONE_SSH, f"mv {src} {dst}"],
                   capture_output=True, timeout=15)
    except Exception:
        return False
    return getattr(r, "returncode", 0) == 0


def pull_phone_audio(orig_name, title, dest_dir=None, runner=None,
                     exact_name=None, mark=True, rec_dir=None):
    """폰 녹음 폴더에서 음성을 spk-audio-inbox 로 복사. 실패는 None.

    exact_name 을 주면 원격 목록 재조회·stem 재해석을 건너뛴다 — 호출자가 이미
    파일을 고른 경우(자동 인제스트) stem 정규화가 ✅ 붙은 동명 파일을 다시
    집는 사고를 막는다(리뷰 I2). mark=False 면 마킹을 호출자에게 미룬다
    (업로드까지 성공한 뒤 마킹 — 리뷰 I4).

    `rec_dir` 로 폴더를 지정할 수 있다. 안 주면 이름 탐색은 `PHONE_REC_DIRS`
    전부(음성 녹음 + 통화 녹음)를 차례로 훑고, exact_name 경로는 기본 폴더를
    쓴다 — 통화 녹음을 exact 로 가져올 땐 호출자가 반드시 폴더를 넘겨야 한다."""
    import shlex
    import subprocess
    runner = runner or subprocess.run
    if not PHONE_SSH:
        return None      # 폰 주소를 모른다 — 폰 미접속과 같은 끝(no-audio)
    if exact_name:
        match = exact_name
        src_dir = rec_dir or PHONE_REC_DIR
    else:
        wanted = {w for w in (_stem(orig_name), _stem(title)) if w}
        if not wanted:
            return None
        match, src_dir = None, None
        for d in ([rec_dir] if rec_dir else PHONE_REC_DIRS):
            try:
                ls = runner(["ssh", *_ssh_opts(), PHONE_SSH,
                             f'ls {shlex.quote(d)}'],
                            capture_output=True, text=True, timeout=15)
            except Exception:
                continue      # 폴더 하나가 죽어도 나머지는 훑는다
            if ls.returncode == 255:
                return None      # ssh 레벨 실패 = 폰 미접속. 나머지 폴더도 헛수고다
            if ls.returncode != 0:
                continue
            match = next((f for f in ls.stdout.splitlines()
                          if f.lower().endswith(AUDIO_EXTS)
                          and _stem(f) in wanted), None)
            if match:
                src_dir = d
                break
        if not match:
            return None
    dest_dir = dest_dir or AUDIO_DIRS[1]
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, match)
    try:
        # scp 원격 경로는 쿼팅 금지 — OpenSSH 9+ 는 SFTP 모드라 따옴표를 경로
        # 문자로 취급해 No such file 이 난다(2026-08-10 실측). ssh ls 는 원격
        # 셸을 거치므로 반대로 shlex.quote 필수 — 둘을 맞추지 마라.
        r = runner(["scp", "-P", PHONE_PORT, "-o", "ConnectTimeout=5",
                    "-o", "BatchMode=yes",
                    f"{PHONE_SSH}:{src_dir}/{match}",
                    dest], capture_output=True, timeout=600)
    except Exception:
        return None
    if r.returncode != 0 or not os.path.exists(dest):
        return None
    if mark:
        mark_phone_file(match, runner=runner, rec_dir=src_dir)
    return dest


def _halves_cos(x, y):
    a, b = np.mean(np.stack(x), axis=0), np.mean(np.stack(y), axis=0)
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    return float(np.dot(a, b) / (na * nb)) if na and nb else 1.0


def suspect_merge(embs, thr=MERGE_THR):
    """반분 평균 코사인 < thr → 한 클러스터에 복수 인물 의심.

    두 방식으로 갈라 본다 — 홀짝(교대 병합)과 전/후반(블록 병합). 홀짝만 보면
    두 인물이 회의 전반·후반으로 갈린 병합에서 양쪽 평균이 같아져 못 잡는다
    (리뷰 I6 실측). 이 게이트가 갤러리 오염을 막는 유일한 관문이다."""
    if len(embs) < 4:
        return False
    h = len(embs) // 2
    return min(_halves_cos(embs[0::2], embs[1::2]),
               _halves_cos(embs[:h], embs[h:])) < thr


def assign_anon_numbers(clusters):
    """이름 없는 클러스터에 익명 번호 고정 — 표시 시 재계산하면 명명 한 번에
    번호가 밀려 이미 작성된 회의록의 귀속이 어긋난다(리뷰 I7). **이미 붙은
    번호는 보존**하고 빈 번호만 새로 발급한다 — 재식별마다 1부터 다시 매기면
    이전 회의록이 부르는 이름과 어긋난다(리뷰 2R Minor)."""
    used = {c["anon_no"] for c in clusters
            if not c.get("name") and isinstance(c.get("anon_no"), int)}
    nxt = 1
    for c in clusters:
        if c.get("name") or c.get("suspect_merge"):
            c.pop("anon_no", None)
            continue
        if isinstance(c.get("anon_no"), int):
            continue
        while nxt in used:
            nxt += 1
        c["anon_no"] = nxt
        used.add(nxt)
    return clusters


def write_speakers(out_path, clusters):
    """speakers.json 기록 — **기존 파일의 수동 명명을 보존 병합**하고 익명 번호를
    고정한 뒤 원자적으로 쓴다. 기록 경로를 이 함수 하나로 모아 두는 것이 핵심이다
    — 호출자가 병합을 빼먹으면 사용자 명명이 재식별에서 사라진다(리뷰 C1).
    이식되지 못한 수동 이름은 `orphaned_manual` 로 남긴다(리뷰 2R I1 — 조용히
    사라지면 갤러리에 감산 불가 기여가 생긴 것을 아무도 모른다)."""
    prev = None
    try:
        with open(out_path, encoding="utf-8") as f:
            prev = json.load(f)
    except (OSError, ValueError):
        pass
    orphans = merge_manual_names(prev, clusters)
    assign_anon_numbers(clusters)
    out = {"status": "ok", "clusters": clusters}
    if orphans:
        out["orphaned_manual"] = orphans
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.replace(tmp, out_path)


# 실측 동일인 최저 0.896(파일럿 cross-session)을 통과시켜야 한다 — 그보다 높게
# 잡으면 정작 이식이 필요한 경계 사례에서 이름이 조용히 사라진다(리뷰 2R I3).
PRESERVE_THR = 0.85


def merge_manual_names(prev, clusters, thr=PRESERVE_THR):
    """이전 speakers.json 의 **수동 명명**(registered)을 새 클러스터에 이어붙인다.
    반환값은 이식되지 못한 수동 이름 목록(고아).

    재식별(🔁 재정리)이 파일을 통째로 덮어써 사용자가 붙인 이름과 registered 를
    지우면, 임계 미만 수동 이름은 사라지고 정정 시 갤러리 감산이 불가능해진다
    (리뷰 C1 — 운영 3건 실측). cid 는 재클러스터링에서 바뀔 수 있으므로 임베딩
    코사인으로 잇되 **전역 1:1 배정**이다 — 한 기여를 여러 클러스터에 복제하면
    `registered` 가 "갤러리 합에 이 벡터가 들어있다"를 더는 뜻하지 않아 감산이
    엉뚱한 벡터를 뺀다(리뷰 2R C3). 갤러리에 실제로 더해진 벡터(`gallery_emb`)를
    함께 옮겨 감산 대상을 못 잃게 한다. 자동 매칭분은 갤러리가 SOT 다."""
    if not prev or prev.get("status") != "ok":
        return []
    manual = [c for c in prev.get("clusters", [])
              if c.get("name") and c.get("registered") and c.get("emb")]
    if not manual:
        return []
    targets = [c for c in clusters
               if c.get("emb") and not c.get("suspect_merge")]
    pairs = []
    for mi, m in enumerate(manual):
        v = np.array(m["emb"], dtype=float)
        for ti, c in enumerate(targets):
            emb = np.array(c["emb"], dtype=float)
            if emb.shape != v.shape:
                continue
            s = float(np.dot(emb, v) / (np.linalg.norm(emb) * np.linalg.norm(v)))
            if s >= thr:
                pairs.append((s, mi, ti))
    pairs.sort(reverse=True)
    used_m, used_t = set(), set()
    for _s, mi, ti in pairs:
        if mi in used_m or ti in used_t:
            continue
        m, c = manual[mi], targets[ti]
        c["name"] = m["name"]
        c["registered"] = True
        c["gallery_emb"] = m.get("gallery_emb") or m["emb"]
        used_m.add(mi)
        used_t.add(ti)
    return [m["name"] for i, m in enumerate(manual) if i not in used_m]


def match_gallery(emb, gallery, thr=MATCH_THR):
    """(이름|None, 최고 스코어). 임계 미만이면 이름 None — 자동 오인보다 미식별."""
    best, score = None, 0.0
    for name, rec in gallery.items():
        g = np.array(rec["emb"])
        n = float(np.dot(emb, g) / (np.linalg.norm(emb) * np.linalg.norm(g)))
        if n > score:
            best, score = name, n
    return (best, score) if score >= thr else (None, score)


def register(gallery, name, emb):
    """이름에 임베딩 등록 — 기존 이름이면 회의 수 가중 평균."""
    emb = np.asarray(emb, dtype=float)
    rec = gallery.get(name)
    if rec:
        old = np.array(rec["emb"])
        n = rec["n"]
        merged = (old * n + emb) / (n + 1)
        gallery[name] = {"emb": merged.tolist(), "n": n + 1}
    else:
        gallery[name] = {"emb": emb.tolist(), "n": 1}
    return gallery


def load_gallery():
    try:
        with open(GALLERY_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_gallery(gallery):
    tmp = GALLERY_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(gallery, f, ensure_ascii=False)
    os.replace(tmp, GALLERY_PATH)


def _log_scores(mid, rows):
    """운영 재측정 원자료 — 회의별 전 클러스터×갤러리 스코어(갭 관찰용)."""
    try:
        with open(MATCH_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"mid": mid, "rows": rows}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def run(mid, meetings_dir=None, cache_dir=None):
    """회의 하나 식별 전체 흐름 → speakers.json 기록. 예외는 호출자(bin)가 잡는다."""
    import subprocess
    from spk import pilot, diarize as dz

    meetings_dir = meetings_dir or os.path.join(WD_HOME, "meetings")
    cache_dir = cache_dir or os.path.join(WD_HOME, "spk-cache")
    d = os.path.join(meetings_dir, mid)
    out_path = os.path.join(d, "speakers.json")

    def write(obj):
        tmp = out_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
        os.replace(tmp, out_path)

    try:
        with open(os.path.join(d, "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        write({"status": "error", "error": "meta 없음"})
        return

    audio_src = (resolve_audio(meta.get("orig_name", ""), meta.get("title", ""))
                 or pull_phone_audio(meta.get("orig_name", ""), meta.get("title", "")))
    if audio_src is None:
        # 원본은 보존 기간(audio_ingest.RETENTION_DAYS)이 지나면 수거기가 지운다(이슈 #1946).
        # 그 뒤 재정리가 오면 이미 식별해 실명까지 붙인 결과를 no-audio 로 덮지 않는다 —
        # 덮으면 손으로 붙인 이름이 사라진다. 정리 세션은 남은 speakers.json 으로 notes.md 를 다시 쓴다.
        try:
            with open(out_path, encoding="utf-8") as f:
                prev = json.load(f)
        except (OSError, ValueError):
            prev = None
        if isinstance(prev, dict) and prev.get("status") == "ok":
            print(f"원본 없음 — 기존 speakers.json(ok) 유지: {mid}")
            return
        write({"status": "no-audio"})
        return

    os.makedirs(cache_dir, exist_ok=True)
    wav = os.path.join(cache_dir, f"{mid}.wav")
    if not os.path.exists(wav):
        r = subprocess.run(
            ["ffmpeg", "-y", "-i", audio_src, "-ac", "1", "-ar", "16000", wav],
            capture_output=True, timeout=1800)
        if r.returncode != 0:
            write({"status": "error", "error": "ffmpeg 변환 실패"})
            return

    enc = pilot.load_encoder()
    audio, sr = pilot.load_audio(wav)
    windows = dz.windows_from_regions(dz.speech_regions(audio, sr))
    kept, embs = [], []
    for st, en in windows:
        v = pilot.embed_clip(enc, audio, sr, st, en)
        if v is not None:
            kept.append((st, en))
            embs.append(v)
    labels = dz.cluster_embeddings(embs)

    by = {}
    for i, l in enumerate(labels):
        by.setdefault(l, []).append(i)

    stt = _parse_stt_text(os.path.join(d, "raw.txt"))
    gallery = load_gallery()
    clusters, log_rows = [], []
    for cid, idx in sorted(by.items(), key=lambda kv: -len(kv[1])):
        if len(idx) < MIN_WINDOWS:
            continue
        c_embs = [embs[i] for i in idx]
        mean = np.mean(np.stack(c_embs), axis=0)
        name, score = match_gallery(mean, gallery)
        merged = suspect_merge(c_embs)
        turns = _turns_of(kept, idx)
        quotes = _quotes(stt, kept, c_embs, idx, mean)
        clips = []
        if not merged and name is None:
            # 무매칭 화자는 콘솔에서 듣고 명명한다 — 청취 클립을 잘라 둔다
            import soundfile as sf
            for j, (st, en) in enumerate(_clip_specs(turns)):
                fn = f"spkclip{int(cid)}_{j}.wav"
                sf.write(os.path.join(d, fn),
                         audio[int(st * sr):int(en * sr)], sr)
                clips.append(fn)
        clusters.append({
            "cid": int(cid),
            "minutes": round(sum(en - st for st, en in turns) / 60, 1),
            "name": None if merged else name, "registered": False,
            "score": round(score, 3), "suspect_merge": merged,
            "emb": [round(float(x), 5) for x in mean],
            "clips": clips,
            "quotes": quotes, "turns": [[round(s, 1), round(e, 1)] for s, e in turns]})
        log_rows.append({"cid": int(cid), "scores": {
            n: round(float(np.dot(mean, np.array(r["emb"])) /
                           (np.linalg.norm(mean) * np.linalg.norm(np.array(r["emb"])))), 3)
            for n, r in gallery.items()}})
    write_speakers(out_path, clusters)      # 수동 명명 보존·익명 번호 고정 포함(C1)
    _log_scores(mid, log_rows)


_TS = re.compile(r"^(?:(\d+):)?(\d+):(\d\d)\s*$")


def _parse_stt_text(path):
    """[(초, 텍스트)] — 타임스탬프 줄('MM:SS'/'H:MM:SS') 다음 줄들이 본문."""
    out, t = [], None
    try:
        lines = open(path, encoding="utf-8-sig").read().splitlines()
    except OSError:
        return []
    for line in lines:
        m = _TS.match(line.strip())
        if m:
            h, mm, ss = m.groups()
            t = int(h or 0) * 3600 + int(mm) * 60 + int(ss)
            out.append((t, ""))
        elif t is not None and line.strip() and out:
            out[-1] = (out[-1][0], (out[-1][1] + " " + line.strip()).strip())
    return out


def _clip_specs(turns, k=2, max_len=10.0, min_len=2.0):
    """청취 클립 구간 — 긴 turn 순으로 k개, 각 최대 max_len초."""
    out = []
    for st, en in sorted(turns, key=lambda t: -(t[1] - t[0]))[:k]:
        en = min(en, st + max_len)
        if en - st >= min_len:
            out.append((st, en))
    return out


def _turns_of(windows, idx, gap=1.0):
    """클러스터 소속 윈도(시간순)를 연속 구간으로 병합."""
    spans = sorted(windows[i] for i in idx)
    turns = []
    for st, en in spans:
        if turns and st - turns[-1][1] <= gap:
            turns[-1] = (turns[-1][0], max(en, turns[-1][1]))
        else:
            turns.append((st, en))
    return turns


def _block_at(stt, sec):
    """sec 가 속한 STT 블록([시작, 다음 시작)). '가장 가까운 블록' 선택은 경계에서
    옆 발언을 집는다 — 라벨링 페이지 발췌 어긋남으로 실측(2026-08-10)."""
    for i, (t, txt) in enumerate(stt):
        nxt = stt[i + 1][0] if i + 1 < len(stt) else float("inf")
        if t <= sec < nxt:
            return t, txt
    return stt[0] if sec < stt[0][0] else stt[-1]


def _quotes(stt, windows, c_embs, idx, mean, k=3, maxlen=80):
    """센트로이드 근접 윈도 k개가 속한 STT 발췌 — 명명 보조."""
    if not stt:
        return []
    sims = sorted(
        (float(np.dot(c_embs[j], mean)), idx[j]) for j in range(len(idx)))
    out = []
    for _, i in reversed(sims[-k:]):
        mid_t = (windows[i][0] + windows[i][1]) / 2
        sec, txt = _block_at(stt, mid_t)
        if txt:
            out.append([int(mid_t), txt[:maxlen]])
    return out
