import os

from spk import audio_ingest as ai

def test_candidates_filters_marked_old_and_fresh():
    now = 1_000_000
    listing = [
        ("음성 A.m4a", now - 600),            # 대상
        ("음성 B ✅.m4a", now - 600),         # 처리됨 → 제외
        ("음성 C.m4a", now - 60),             # 녹음 직후(불안정) → 제외
        ("음성 D.m4a", now - 3 * 86400),      # 이틀 초과(소급 금지) → 제외
        ("메모.txt", now - 600),              # 음성 아님 → 제외
    ]
    out = ai.candidates(listing, now=now, min_age=180, max_age=2 * 86400,
                        known_stems=set())
    assert out == ["음성 A.m4a"]


def test_user_suffix_splits_auto_generated_part():
    """자동 생성부(`YYMMDD_HHMMSS`)와 사용자 접미사 경계 — 실제 폰 파일명."""
    # 녹음기: '음성 ' 접두는 stem 에서 이미 떨어진다
    assert ai.user_suffix("음성 260519_105606.m4a") == ""
    assert ai.user_suffix("음성 260605_103150_본부장님논의.m4a") == "본부장님논의"
    assert ai.user_suffix("음성 260814_100016 메모.m4a") == "메모"
    assert ai.user_suffix("음성 260626_170527_본부장님논의 제안서.m4a") \
        == "본부장님논의 제안서"
    # ✅ 마킹된 파일도 같은 접미사로 읽힌다(stem 정규화 경유)
    assert ai.user_suffix("음성 260815_184941_음성파일 동기화관련 ✅.m4a") \
        == "음성파일 동기화관련"
    # 통화 녹음: 상대 이름·번호가 시각 앞에 낀다. 번호 꼬리를 시각으로 오인하면
    # 남은 `_100622` 를 접미사로 착각한다 — 숫자 경계가 그걸 막는다
    assert ai.user_suffix("통화 녹음 김도현 프로_250709_105434.m4a") == ""
    assert ai.user_suffix("통화 녹음 01000000000_260528_100622.m4a") == ""
    assert ai.user_suffix("통화 최전근 수석_260622_145424_라이선스논의.m4a") \
        == "라이선스논의"
    # 발신번호가 딱 6자리면 첫 매치가 시각을 잘못 집는다 — 마지막 매치를 써야
    # 남은 `100622` 를 사용자 이름으로 착각하지 않는다(독립 리뷰 I2)
    assert ai.user_suffix("통화 녹음 123456_260528_100622.m4a") == ""
    assert ai.user_suffix("통화 녹음 123456_260528_100622_계약논의.m4a") == "계약논의"
    # 자동 패턴이 아예 없으면 None — '접미사 없음'(빈 문자열)과 다른 상태다
    assert ai.user_suffix("팀회의.m4a") is None


def test_is_named_excludes_untouched_auto_names():
    """접미사 없는 자동 파일명은 동기화 대상이 아니다(2026-08-15 사용자 결정)."""
    assert ai.is_named("음성 260605_103150_본부장님논의.m4a")
    assert ai.is_named("음성 260814_100016 메모.m4a")
    assert ai.is_named("팀회의.m4a")                      # 손으로 붙인 이름
    assert not ai.is_named("음성 260814_101239.m4a")      # 31분 전사 → 쓰레기 회의록
    assert not ai.is_named("음성 260814_081918.m4a")      # 무음 8초 실수 녹음
    assert not ai.is_named("통화 녹음 김도현 프로_250709_105434.m4a")
    assert not ai.is_named("통화 녹음 123456_260528_100622.m4a")  # 6자리 발신번호
    assert not ai.is_named("음성 021.m4a")                # 옛 자동 형식(숫자만)
    # 복사본 꼬리는 사람이 지은 이름이 아니다
    assert not ai.is_named("음성 260814_101239 (1).m4a")
    assert not ai.is_named("음성 260814_101239-1.m4a")
    # 반대로 숫자만이어도 사용자가 고른 이름은 남긴다 — 짧은 옛 형식만 자른다
    assert ai.is_named("250814.m4a")


def test_candidates_excludes_unnamed_and_reports_reason():
    """제외 사유는 사람이 손쓸 수 있는 둘만 회수한다 — 이름 없음·소급 상한.
    처리됨(✅·SEEN)·녹음 직후는 담지 않는다(전자는 정상, 후자는 곧 다시 본다)."""
    now = 1_000_000
    listing = [
        ("음성 260815_184941_음성파일 동기화관련.m4a", now - 600),   # 대상
        ("음성 260814_101239.m4a", now - 600),                       # 이름 없음
        ("음성 260605_103150_본부장님논의.m4a", now - 3 * 86400),    # 이름 있고 늦음
        ("음성 260815_190000_방금녹음.m4a", now - 60),               # 녹음 직후
        ("음성 260815_120000_처리됨 ✅.m4a", now - 600),             # 이미 처리
    ]
    skipped = []
    out = ai.candidates(listing, now=now, min_age=180, max_age=2 * 86400,
                        known_stems=set(), skipped=skipped)
    assert out == ["음성 260815_184941_음성파일 동기화관련.m4a"]
    assert [n for n, _ in skipped] == ["음성 260814_101239.m4a",
                                       "음성 260605_103150_본부장님논의.m4a"]
    assert "이름 없음" in skipped[0][1]
    # 폰에서 이름을 고쳐 붙여도 mv 는 mtime 을 보존한다 — 이틀 지난 녹음이
    # 안 되살아나는 걸 로그로라도 알려야 "왜 안 올라왔지"에 답이 된다(리뷰 I1)
    assert "소급 상한(2일) 초과" in skipped[1][1]


def test_candidates_skips_already_in_inbox():
    now = 1_000_000
    out = ai.candidates([("음성 A.m4a", now - 600)], now=now, min_age=180,
                        max_age=2 * 86400, known_stems={"A"})
    assert out == []


def test_seen_gate_allows_retry_until_upload_succeeds(tmp_path, monkeypatch):
    """업로드 성공만이 재시도를 닫는다 — pull 된 파일이 inbox 에 남는 것으로
    닫히면 실패한 회의가 영구 유실된다(자체 발견, 리뷰 I4 후속)."""
    monkeypatch.setattr(ai, "SEEN_FILE", str(tmp_path / "seen"))
    now = 1_000_000
    listing = [("음성 A.m4a", now - 600)]
    # 아직 성공 이력 없음 → 후보
    assert ai.candidates(listing, now=now, min_age=180, max_age=2 * 86400,
                         known_stems=ai.load_seen()) == ["음성 A.m4a"]
    ai.mark_seen("음성 A.m4a")
    assert ai.load_seen() == {"A"}
    assert ai.candidates(listing, now=now, min_age=180, max_age=2 * 86400,
                         known_stems=ai.load_seen()) == []


def test_mark_seen_dedupes(tmp_path, monkeypatch):
    monkeypatch.setattr(ai, "SEEN_FILE", str(tmp_path / "seen"))
    ai.mark_seen("음성 A.m4a")
    ai.mark_seen("음성 A ✅.m4a")     # 같은 녹음 — stem 동일
    assert ai.load_seen() == {"A"}
    assert open(str(tmp_path / "seen"), encoding="utf-8").read().count("\n") == 1


def test_cached_transcript_reused(tmp_path):
    audio = tmp_path / "음성 A.m4a"
    audio.write_bytes(b"x")
    (tmp_path / "음성 A.txt").write_text("이미 전사된 본문", encoding="utf-8")
    assert ai.cached_transcript(str(audio)) == "이미 전사된 본문"
    assert ai.cached_transcript(str(tmp_path / "음성 B.m4a")) is None


def test_audio_ingest_notify_calls_bin_notify(monkeypatch, tmp_path):
    """무인 실패 알림은 관제소 `bin/notify` 로 간다(결정 947.31) — 발송처는 유닛의
    `WATCHDOG_NOTIFY_SINKS` 가 정한다. 경보라 `--kind alert`. rc 가 0 이 아니면 로그로 드러난다."""
    calls, logs = [], []
    class R:
        returncode = 0
    monkeypatch.setattr(ai.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or R())
    monkeypatch.setattr(ai, "_log", logs.append)
    ai._notify("전사 실패: X")
    wd = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(ai.__file__)))))
    assert calls[0] == [os.path.join(wd, "bin", "notify"),
                        "--kind", "alert", "전사 실패: X"]
    assert not any("phone-say" in a for a in calls[0])
    assert os.path.isfile(calls[0][0])       # 관제소 디렉터리(이 파일에서 세 단계 위)의 bin/notify
    # 비정상 종료는 로그로 드러난다
    class RBad:
        returncode = 1
    monkeypatch.setattr(ai.subprocess, "run", lambda cmd, **kw: RBad())
    ai._notify("두 번째")
    assert any("알림 실패" in m for m in logs)


def test_upload_reports_dedup(monkeypatch):
    class Resp:
        status = 200
        url = "http://x/meetings/20260811-1?dup=1"
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(ai.urllib.request, "urlopen", lambda *a, **kw: Resp())
    monkeypatch.setattr(ai, "TOKEN_FILE", "/dev/null")
    assert ai.upload("t", "본문", "음성 X.m4a") == (200, True)


def test_route_for_name_last_word():
    """끝 단어 정확 일치만 메모 — 사용자 결정(2026-08-14, 길이 분기 대체)."""
    assert ai.route_for_name("슬롯정리 메모.m4a", keyword="메모") == "memos"
    assert ai.route_for_name("메모.m4a", keyword="메모") == "memos"
    # 자동 파일명(이름 안 바꿈)·중간 위치·포함 단어는 전부 회의록
    assert ai.route_for_name("음성 021.m4a", keyword="메모") == "meetings"
    assert ai.route_for_name("메모 슬롯정리.m4a", keyword="메모") == "meetings"
    assert ai.route_for_name("메모리 누수 논의.m4a", keyword="메모") == "meetings"
    assert ai.route_for_name("주간회의 메모리.m4a", keyword="메모") == "meetings"
    assert ai.route_for_name("", keyword="메모") == "meetings"
    # stem 정규화 경유 — ✅ 마크·확장자·'음성 ' 접두가 판정을 흔들지 않는다
    assert ai.route_for_name("음성 회고 메모 ✅.m4a", keyword="메모") == "memos"
    assert ai.route_for_name("음성 메모.m4a", keyword="메모") == "memos"


def test_route_for_name_underscore_suffix():
    """밑줄로 붙인 접미사도 메모로 간다 — 자동 생성부를 먼저 떼기 때문.
    (2026-08-14 실측 회귀: `음성 260814_201819_메모.m4a` 가 회의록으로 샜다.)"""
    assert ai.route_for_name("음성 260814_201819_메모.m4a", keyword="메모") == "memos"
    assert ai.route_for_name("음성 260814_100016 메모.m4a", keyword="메모") == "memos"
    # 접미사 안의 다른 단어가 끝에 오면 회의록 — 끝 단어 정확 일치는 그대로다
    assert ai.route_for_name("음성 260624_100323_본부장님논의_알파은행.m4a",
                             keyword="메모") == "meetings"
    assert ai.route_for_name("음성 260813_112518_메모리 누수 논의.m4a",
                             keyword="메모") == "meetings"
    # 구분자 세 가지가 접미사 경계에서도, 접미사 안 단어 나누기에서도 같다
    assert ai.route_for_name("음성 260814_201819-메모.m4a", keyword="메모") == "memos"
    assert ai.route_for_name("음성 260814_201819_본부회의-메모.m4a",
                             keyword="메모") == "memos"
    # 자동 패턴이 없는 이름(전부 사용자 이름)도 같은 구분자로 나눈다 —
    # 옛 동작은 회의록이었다. 의도한 변경이라 여기 못 박는다(리뷰 I3)
    assert ai.route_for_name("팀회의_메모.m4a", keyword="메모") == "memos"


def test_upload_route_selects_track(monkeypatch):
    seen = {}
    class Resp:
        status = 200
        url = ""
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def fake_urlopen(req, timeout=0):
        seen["url"] = req.full_url
        return Resp()
    monkeypatch.setattr(ai.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(ai, "TOKEN_FILE", "/dev/null")
    assert ai.upload("t", "본문", "음성 1.m4a", route="memos") == (200, False)
    assert seen["url"].endswith("/memos/upload")
    ai.upload("t", "본문", "음성 1.m4a")           # 기본값은 기존 경로 무변경
    assert seen["url"].endswith("/meetings/upload")


def _rec_folders(tmp_path, monkeypatch):
    """받는 폴더 둘(음성 녹음·통화 녹음)을 tmp 에 세우고 수거기가 거기를 읽게 한다."""
    voice, call = tmp_path / "voice", tmp_path / "call"
    voice.mkdir()
    call.mkdir()
    monkeypatch.setattr(ai.audiofind, "REC_FOLDERS", [str(voice), str(call)])
    return voice, call


def _drop(folder, name, mtime, data=b"x"):
    """폴더에 녹음 한 개 — mtime 은 녹음 시각이다."""
    p = folder / name
    p.write_bytes(data)
    os.utime(p, (mtime, mtime))
    return p


def _read(path):
    return open(str(path), encoding="utf-8").read()


def _run_env(monkeypatch, tmp_path, now=1_000_000):
    """수거기 상태 파일은 conftest 가 tmp 로 돌려 둔다 — 시각만 고정한다."""
    monkeypatch.setattr(ai.time, "time", lambda: now)
    return now


def test_run_skips_unnamed_recording_without_copying(monkeypatch, tmp_path):
    """이름 없는 녹음은 복사·전사·알림 어느 것도 하지 않는다 — 로그만 stem 당
    한 줄. 처리 이력(SEEN)에는 안 넣는다: 나중에 이름을 붙이면 그 주기에
    수거돼야 한다(SEEN 에 넣으면 stem 이 달라져도 사람이 오해한다)."""
    now = _run_env(monkeypatch, tmp_path)
    voice, _call = _rec_folders(tmp_path, monkeypatch)
    _drop(voice, "음성 260814_101239.m4a", now - 600)
    notes = []
    monkeypatch.setattr(ai, "_notify", notes.append)
    ai.run()
    ai.run()                                        # 다음 주기 — 로그가 안 쌓인다
    assert notes == []
    assert not os.path.exists(ai.INBOX_DIR)         # 복사도 안 했다
    assert [p.name for p in voice.iterdir()] == ["음성 260814_101239.m4a"]   # ✅ 도 안 붙었다
    assert ai.load_seen() == set()
    assert _read(ai.LOG).count("동기화 제외") == 1

    # 사용자가 이름을 붙이면 같은 녹음이 그 주기에 대상이 된다
    renamed = "음성 260814_101239_팀회의.m4a"
    assert ai.candidates([(renamed, now - 600)], now=now,
                         known_stems=ai.load_seen()) == [renamed]


def test_run_closes_empty_transcript(monkeypatch, tmp_path):
    """빈 전사(무음 녹음)는 처리 완료로 닫는다 — 열어 두면 매 주기 재전사와
    같은 폰 알림이 반복된다(2026-08-14 실측: 5분 간격 3연속 발송)."""
    import spk.transcribe as tr
    now = _run_env(monkeypatch, tmp_path)
    voice, _call = _rec_folders(tmp_path, monkeypatch)
    _drop(voice, "음성 X.m4a", now - 600)
    notes, uploads = [], []
    monkeypatch.setattr(ai, "_notify", notes.append)
    monkeypatch.setattr(ai, "upload",
                        lambda *a, **kw: uploads.append(a) or (200, False))
    monkeypatch.setattr(tr, "transcribe", lambda p: "   ")
    ai.run()
    assert uploads == []                          # 업로드로 이어지지 않는다
    assert ai.load_seen() == {"X"}                # 재시도가 닫힌다
    assert [p.name for p in voice.iterdir()] == ["음성 X ✅.m4a"]   # 폰 사본도 ✅ 처리
    assert len(notes) == 1 and "빈 녹음" in notes[0]
    # 다음 주기의 후보 판정에서 빠진다 — 반복 알림·재전사가 재발하지 않는다
    assert ai.candidates([("음성 X.m4a", now - 600)], now=now,
                         known_stems=ai.load_seen()) == []
    ai.run()
    assert len(notes) == 1


# --- 통화 녹음 폴더(2026-08-20) ---

def test_folder_listing_merges_voice_and_call_folders(tmp_path):
    """통화 녹음은 음성 녹음과 **다른 폴더**에 떨어진다 — 한 폴더만 훑으면
    이름을 붙인 통화도 목록에 못 들어 영영 안 올라온다(2026-08-20 실측)."""
    voice, call = tmp_path / "voice", tmp_path / "call"
    voice.mkdir()
    call.mkdir()
    _drop(voice, "음성 260820_100000_팀회의.m4a", 1000)
    _drop(call, "통화 홍길동 프로_260820_160026_문의.m4a", 2000)
    out = ai.folder_listing(dirs=[str(voice), str(call)])
    assert out == [("음성 260820_100000_팀회의.m4a", 1000, str(voice)),
                   ("통화 홍길동 프로_260820_160026_문의.m4a", 2000, str(call))]


def test_folder_listing_reads_audiofind_rec_folders_by_default(tmp_path, monkeypatch):
    """`dirs` 를 안 주면 `audiofind.REC_FOLDERS` 를 **부를 때** 읽는다 — import 때 묶으면 시험·설정이 비켜 간다."""
    voice, call = _rec_folders(tmp_path, monkeypatch)
    _drop(call, "통화 홍길동 프로_260820_160026_문의.m4a", 2000)
    assert ai.folder_listing() == [("통화 홍길동 프로_260820_160026_문의.m4a", 2000, str(call))]


def test_folder_listing_drops_syncthing_noise_and_directories(tmp_path):
    """Syncthing 부산물은 녹음이 아니다 — 숨김(`.syncthing.*.tmp`·`.stignore`·`.trashed-*`), 받는 중
    임시(`~syncthing~*`), 충돌 사본(`*.sync-conflict-*`)을 읽으면 같은 회의가 두 번 올라가거나
    덜 받은 파일을 전사한다. 디렉터리(`.stfolder`·`.stversions`·일반 폴더)도 뺀다."""
    d = tmp_path / "voice"
    d.mkdir()
    keep = "음성 260820_100000_팀회의.m4a"
    _drop(d, keep, 1000)
    for noise in (".syncthing.음성 260820_110000_회의.m4a.tmp", ".stignore",
                  ".trashed-1766000000-음성 260820_090000_회의.m4a",
                  "~syncthing~음성 260820_120000_회의.m4a.tmp",
                  "음성 260820_100000_팀회의.sync-conflict-20261218-101500-ABCDEFG.m4a"):
        _drop(d, noise, 1000)
    (d / ".stfolder").mkdir()
    (d / "하위폴더").mkdir()
    assert ai.folder_listing(dirs=[str(d)]) == [(keep, 1000, str(d))]


def test_folder_listing_survives_one_missing_folder(tmp_path):
    """폴더 하나가 없는 것(Syncthing 이 아직 안 만들었다)은 전체 실패가 아니다 —
    한 폴더의 실패로 전체를 None 으로 접으면 멀쩡한 녹음이 통째로 막힌다."""
    voice = tmp_path / "voice"
    voice.mkdir()
    _drop(voice, "음성 A_260820_100000_회의.m4a", 1000)
    gone = str(tmp_path / "call")
    out = ai.folder_listing(dirs=[str(voice), gone])
    assert out == [("음성 A_260820_100000_회의.m4a", 1000, str(voice))]
    # 전부 못 읽어야 None — run() 이 이때만 건너뛴다. 빈 폴더는 읽은 것이라 [] 다.
    assert ai.folder_listing(dirs=[gone, str(tmp_path / "x")]) is None
    empty = tmp_path / "empty"
    empty.mkdir()
    assert ai.folder_listing(dirs=[str(empty)]) == []


def test_folder_listing_logs_folder_failures(monkeypatch, tmp_path):
    """폴더 단위 실패를 무음으로 삼키면, 통화 폴더가 안 읽혀 통화 녹음이 통째 누락되던 결함이
    로그 한 줄 없이 재발한다 — 사람이 진단할 근거가 없다. 다만 5분 주기라 **상태가 바뀔 때만** 남긴다."""
    voice, call = tmp_path / "voice", tmp_path / "call"
    voice.mkdir()
    _drop(voice, "음성 A_260820_100000_회의.m4a", 1000)
    dirs = [str(voice), str(call)]
    ai.folder_listing(dirs=dirs)
    log = _read(ai.LOG)
    assert "목록 실패" in log and "call" in log
    # 같은 상태가 이어지면 로그가 안 쌓인다(하루 288줄 방지)
    ai.folder_listing(dirs=dirs)
    assert _read(ai.LOG).count("목록 실패") == 1
    # 복구는 다시 한 줄로 드러난다
    call.mkdir()
    ai.folder_listing(dirs=dirs)
    assert "복구" in _read(ai.LOG)


def test_fetch_audio_copies_to_inbox_and_keeps_original(tmp_path):
    """복사는 원본을 건드리지 않는다 — ✅ 표시는 업로드 뒤 `mark_done` 몫이다."""
    d = tmp_path / "call"
    d.mkdir()
    src = _drop(d, "통화 홍길동 프로_260820_160026_문의.m4a", 1000, data=b"audio")
    dest = ai.fetch_audio(src.name, str(d))
    assert dest == os.path.join(ai.INBOX_DIR, src.name)
    assert open(dest, "rb").read() == b"audio"
    assert src.exists() and src.read_bytes() == b"audio"
    # mtime 을 옮기지 않는다 — 보존 정리 ③ 이 inbox mtime 을 '복사한 시각' 으로 읽는다
    assert int(os.path.getmtime(dest)) != 1000


def test_fetch_audio_failure_is_none(tmp_path, monkeypatch):
    d = tmp_path / "voice"
    d.mkdir()
    assert ai.fetch_audio("없는파일.m4a", str(d)) is None     # 사람이 폰에서 지웠다
    _drop(d, "음성 A.m4a", 1000)
    blocker = tmp_path / "afile"
    blocker.write_text("x")
    monkeypatch.setattr(ai, "INBOX_DIR", str(blocker / "inbox"))   # 만들 수 없는 inbox
    assert ai.fetch_audio("음성 A.m4a", str(d)) is None


def test_mark_done_renames_with_check_mark(tmp_path):
    d = tmp_path / "voice"
    d.mkdir()
    _drop(d, "음성 260820_100000_팀회의.m4a", 1000)
    assert ai.mark_done("음성 260820_100000_팀회의.m4a", str(d)) is True
    assert [p.name for p in d.iterdir()] == ["음성 260820_100000_팀회의 ✅.m4a"]
    # mtime(녹음 시각)은 이름을 바꿔도 그대로다 — 보존 정리 ④ 가 이 값을 쓴다
    assert int(os.path.getmtime(d / "음성 260820_100000_팀회의 ✅.m4a")) == 1000


def test_mark_done_reports_whether_mark_stands(tmp_path):
    """반환값은 '✅ 표시가 서 있음이 보장되는가' 다 — 이미 붙어 있으면 True(실패가 아니다),
    바꾸기가 실패했을 때만 False. '이번에 붙였나' 로 바꾸면 이미 표시된 파일이 실패로 보고된다."""
    d = tmp_path / "voice"
    d.mkdir()
    assert ai.mark_done("음성 A ✅.m4a", str(d)) is True          # 이미 ✅ — 파일이 없어도 건드리지 않는다
    assert ai.mark_done("음성 없음.m4a", str(d)) is False          # 원본이 없다(사람이 폰에서 지웠다)
    # 대상 이름이 이미 있으면 덮지 않고 True — 같은 녹음이 이미 표시됐다
    first = _drop(d, "음성 B.m4a", 1000, data=b"first")
    _drop(d, "음성 B ✅.m4a", 1000, data=b"older-marked")
    assert ai.mark_done("음성 B.m4a", str(d)) is True
    assert (d / "음성 B ✅.m4a").read_bytes() == b"older-marked" and first.exists()


def test_mark_done_off_when_pull_mark_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(ai.audiofind, "PULL_MARK", "")
    d = tmp_path / "voice"
    d.mkdir()
    _drop(d, "음성 A.m4a", 1000)
    assert ai.mark_done("음성 A.m4a", str(d)) is True
    assert [p.name for p in d.iterdir()] == ["음성 A.m4a"]


def test_run_routes_call_recording_to_its_own_folder(monkeypatch, tmp_path):
    """통화 녹음의 복사와 ✅ 표시는 그 파일이 있던 폴더를 따라가야 한다.
    폴더를 안 넘기면 음성 녹음 폴더에서 헛짚어 매 주기 같은 파일을 다시 집는다."""
    now = _run_env(monkeypatch, tmp_path)
    voice, call = _rec_folders(tmp_path, monkeypatch)
    name = "통화 홍길동 프로_260820_160026_sitea_sql성능이슈문의.m4a"
    _drop(call, name, now - 600, data=b"call-audio")
    os.makedirs(ai.INBOX_DIR)
    with open(os.path.join(ai.INBOX_DIR, os.path.splitext(name)[0] + ".txt"), "w", encoding="utf-8") as f:
        f.write("본문")      # 전사 캐시 — 전사 엔진을 안 부른다
    uploads = []
    monkeypatch.setattr(ai, "upload",
                        lambda *a, **kw: uploads.append((a, kw)) or (200, False))
    ai.run()
    assert open(os.path.join(ai.INBOX_DIR, name), "rb").read() == b"call-audio"   # 통화 폴더에서 복사
    assert [p.name for p in call.iterdir()] == ["통화 홍길동 프로_260820_160026_sitea_sql성능이슈문의 ✅.m4a"]
    assert list(voice.iterdir()) == []                   # 음성 폴더는 안 건드렸다
    assert uploads and uploads[0][1]["route"] == "meetings"   # 통화는 회의록


def test_call_recording_passes_name_gate():
    """파일명 게이트는 통화 접두를 이미 다룬다 — 막고 있던 건 폴더뿐이었다."""
    named = "통화 홍길동 프로_260820_160026_sitea_sql성능이슈문의.m4a"
    assert ai.is_named(named)
    assert ai.route_for_name(named) == "meetings"
    assert ai.candidates([(named, 1_000_000 - 600)],
                         now=1_000_000, known_stems=set()) == [named]
    # 이름을 안 붙인 통화는 그대로 제외(기존 정책 — 2026-08-15 사용자 결정)
    assert not ai.is_named("통화 김철수 프로_260622_145424.m4a")


def test_run_notifies_once_on_copy_failure(monkeypatch, tmp_path):
    """복사 실패만 무음이면 새로 열린 폴더의 권한 문제가 5분마다 288회/일
    조용히 반복되다 소급 상한으로 사라진다. stem 당 한 번은 알린다."""
    now = _run_env(monkeypatch, tmp_path)
    _voice, call = _rec_folders(tmp_path, monkeypatch)
    _drop(call, "통화 A_260820_160026_문의.m4a", now - 600)
    blocker = tmp_path / "afile"
    blocker.write_text("x")
    monkeypatch.setattr(ai, "INBOX_DIR", str(blocker / "inbox"))   # 복사 목적지를 못 만든다
    notes = []
    monkeypatch.setattr(ai, "_notify", notes.append)
    ai.run()
    ai.run()
    assert len(notes) == 1 and "pull 실패" in notes[0] and "받는 폴더 확인" in notes[0]
    assert ai.load_seen() == set()      # 재시도는 계속 열려 있다
    assert [p.name for p in call.iterdir()] == ["통화 A_260820_160026_문의.m4a"]


def test_run_dedupes_same_name_across_folders(monkeypatch, tmp_path):
    """같은 파일명이 두 폴더에 있으면 앞 폴더가 이기고 한 번만 돈다 — 뒤가
    덮으면 앞 폴더 원본이 SEEN 에 잠긴 채 영영 처리되지 않고, 로컬 inbox 는
    평평해 파일까지 서로 덮는다."""
    now = _run_env(monkeypatch, tmp_path)
    voice, call = _rec_folders(tmp_path, monkeypatch)
    name = "회의_260820_160026_같은이름.m4a"
    _drop(voice, name, now - 600, data=b"voice-audio")
    _drop(call, name, now - 600, data=b"call-audio")
    os.makedirs(ai.INBOX_DIR)
    with open(os.path.join(ai.INBOX_DIR, os.path.splitext(name)[0] + ".txt"), "w", encoding="utf-8") as f:
        f.write("본문")
    uploads = []
    monkeypatch.setattr(ai, "upload",
                        lambda *a, **kw: uploads.append(a) or (200, False))
    ai.run()
    assert len(uploads) == 1
    assert open(os.path.join(ai.INBOX_DIR, name), "rb").read() == b"voice-audio"   # 먼저 본 폴더가 이긴다
    assert [p.name for p in voice.iterdir()] == ["회의_260820_160026_같은이름 ✅.m4a"]
    assert [p.name for p in call.iterdir()] == [name]      # 뒤 폴더 사본은 손대지 않았다
    assert "파일명 중복" in _read(ai.LOG)


def test_run_end_to_end_marks_original_and_closes_seen(monkeypatch, tmp_path):
    """업로드(가짜)까지 성공하면 원본 자리에 ` ✅` 이름만 남고 SEEN 에 든다 — 다음 주기엔 다시 안 돈다."""
    import spk.transcribe as tr
    now = _run_env(monkeypatch, tmp_path)
    voice, _call = _rec_folders(tmp_path, monkeypatch)
    name = "음성 260820_100000_팀회의.m4a"
    _drop(voice, name, now - 600)
    monkeypatch.setattr(tr, "transcribe", lambda p: "회의 본문")
    uploads = []
    monkeypatch.setattr(ai, "upload",
                        lambda *a, **kw: uploads.append((a, kw)) or (200, False))
    ai.run()
    ai.run()
    assert len(uploads) == 1 and uploads[0][1]["orig_name"] == name
    assert [p.name for p in voice.iterdir()] == ["음성 260820_100000_팀회의 ✅.m4a"]
    assert ai.load_seen() == {"260820_100000_팀회의"}
    assert os.path.exists(os.path.join(ai.INBOX_DIR, name))    # 전사·재정리용 복사본은 inbox 에 남는다


def test_run_ignores_sync_conflict_copy(monkeypatch, tmp_path):
    """양쪽이 동시에 이름을 바꿔 Syncthing 이 충돌 사본을 만들어도 업로드는 한 번이다 —
    충돌 사본을 녹음으로 읽으면 같은 회의가 두 번 올라간다."""
    import spk.transcribe as tr
    now = _run_env(monkeypatch, tmp_path)
    voice, _call = _rec_folders(tmp_path, monkeypatch)
    _drop(voice, "음성 260820_100000_팀회의.m4a", now - 600)
    _drop(voice, "음성 260820_100000_팀회의.sync-conflict-20261218-101500-ABCDEFG.m4a", now - 600)
    monkeypatch.setattr(tr, "transcribe", lambda p: "회의 본문")
    uploads = []
    monkeypatch.setattr(ai, "upload",
                        lambda *a, **kw: uploads.append(a) or (200, False))
    ai.run()
    assert len(uploads) == 1
    assert sorted(p.name for p in voice.iterdir()) == [
        "음성 260820_100000_팀회의 ✅.m4a",
        "음성 260820_100000_팀회의.sync-conflict-20261218-101500-ABCDEFG.m4a"]


def test_run_logs_mark_failure_but_seen_blocks_reprocessing(monkeypatch, tmp_path):
    """✅ 표시가 안 붙어도(업로드 중 사람이 폰에서 지웠다) 같은 녹음이 다시 돌지는 않는다 —
    재처리를 막는 방어선은 SEEN 이고 ✅ 는 사람이 보는 표시다."""
    import spk.transcribe as tr
    now = _run_env(monkeypatch, tmp_path)
    voice, _call = _rec_folders(tmp_path, monkeypatch)
    src = _drop(voice, "음성 260820_100000_팀회의.m4a", now - 600)
    monkeypatch.setattr(tr, "transcribe", lambda p: "회의 본문")
    uploads = []

    def fake_upload(*a, **kw):
        uploads.append(a)
        src.unlink()
        return 200, False

    monkeypatch.setattr(ai, "upload", fake_upload)
    ai.run()
    assert "✅ 표시 실패" in _read(ai.LOG)
    assert ai.load_seen() == {"260820_100000_팀회의"}
    _drop(voice, "음성 260820_100000_팀회의.m4a", now - 600)      # 폰이 같은 이름으로 다시 내려보내도
    ai.run()
    assert len(uploads) == 1


def test_state_files_are_all_isolated_in_tests():
    """홈으로 새는 상태 파일이 남아 있지 않은지 — conftest 의 격리 목록에서
    빠진 새 상수를 잡는다. 빠지면 그 파일이 운영본을 오염시킨다(2026-08-20
    실측: 옛 ssh 목록 테스트가 운영 로그에 가짜 rc=255 줄을 남겼다)."""
    import os
    from spk import conftest as spk_conftest
    home = os.path.expanduser("~")
    leaked = [n for n in dir(ai)
              if n.isupper() and n.endswith(("_FILE", "LOG", "_DIR"))
              and isinstance(getattr(ai, n), str)
              and getattr(ai, n).startswith(home)]
    assert leaked == [], f"conftest 격리 목록에 없다: {leaked}"
    # 격리 목록 자체도 실재하는 상수만 담아야 한다(오타 방지)
    for attr in spk_conftest._STATE_ATTRS:
        assert hasattr(ai, attr)


def test_user_suffix_reads_8digit_date_as_auto_part():
    """녹음 앱이 바뀌면 자동 생성부 날짜가 8자리가 된다(2026-09-16 실측:
    `음성 20260916_160338_IM뱅크…`). 6자리만 아는 정규식은 이 파일명을 자동
    패턴이 아니라고 보고 None 을 돌려주는데, 그러면 `is_named` 가 '파일명 전체가
    사용자 이름' 으로 읽어 **이름을 안 붙인 녹음까지 통과시킨다** — 2026-08-15
    에 정한 실수 녹음 필터가 새 형식에서 통째로 무력해진다."""
    assert ai.user_suffix("음성 20260916_160338_IM뱅크시스템구성도,사양.m4a") \
        == "IM뱅크시스템구성도,사양"
    assert ai.user_suffix("음성 20260917_104426_웹탑_개인화API관련.m4a") \
        == "웹탑_개인화API관련"
    assert ai.user_suffix("음성 20260917_150355.m4a") == ""
    # 6자리 형식은 그대로 — 두 형식이 폰에 섞여 있다(2026-09-17 실측)
    assert ai.user_suffix("음성 260917_150355.m4a") == ""
    assert ai.user_suffix("음성 260605_103150_본부장님논의.m4a") == "본부장님논의"
    # 8자리 발신번호가 낀 통화 녹음도 시각은 마지막 매치가 이긴다
    assert ai.user_suffix("통화 녹음 12345678_260528_100622.m4a") == ""


def test_is_named_excludes_unnamed_8digit_recording():
    """8자리 날짜 + 접미사 없음 = 실수 녹음. 6자리와 같은 판정이어야 한다."""
    assert not ai.is_named("음성 20260917_150355.m4a")
    assert not ai.is_named("음성 20260917_150355 (1).m4a")
    assert ai.is_named("음성 20260916_160338_IM뱅크시스템구성도,사양.m4a")
    assert ai.is_named("음성 20260917_104426_웹탑_개인화API관련.m4a")


def test_name_before_8digit_timestamp_is_dropped():
    """이름은 **시각 뒤에** 붙여야 한다는 규칙은 8자리에서도 같다. 6자리 때부터
    그랬지만(`본부장님논의 음성 260605_103150`) 8자리는 사람이 직접 타이핑하는
    형식이라 `주제_YYYYMMDD_HHMMSS` 를 짓기 쉽다 — 그러면 앞의 이름이 통째로
    버려지고 조용히 제외된다(리뷰 I5). 코드가 아니라 사용자가 알아야 할 규칙."""
    assert ai.user_suffix("팀회의_20260917_150000.m4a") == ""
    assert not ai.is_named("팀회의_20260917_150000.m4a")
    assert not ai.is_named("주간회의_20260917_150000.m4a")
    # 뒤에 붙이면 산다
    assert ai.is_named("음성 20260917_150000_팀회의.m4a")


def test_candidates_defers_repeatedly_failing_recording(tmp_path, monkeypatch):
    """실패를 되풀이하는 녹음은 **맨 뒤로 민다**. 앞 건이 프로세스째 죽으면
    뒤 파일은 후보 판정조차 못 받는다 — 2026-09-17 실측: 2시간 33분 녹음이
    45분 타임아웃에 걸려 도는 동안, 그 뒤 10분짜리 회의가 로그에 pull 도 제외도
    한 줄 없이 사라졌다(이슈 #644)."""
    monkeypatch.setattr(ai, "ATTEMPT_FILE", str(tmp_path / "attempts"))
    now = 1_000_000
    listing = [("음성 260916_160338_긴회의.m4a", now - 7200),
               ("음성 260917_104426_짧은회의.m4a", now - 600)]
    # 이력이 없으면 mtime 순(오래된 것 먼저) — 기존 순서를 유지한다
    assert ai.candidates(listing, now=now, attempts=ai.load_attempts()) == \
        ["음성 260916_160338_긴회의.m4a", "음성 260917_104426_짧은회의.m4a"]
    # 긴 회의가 세 번 죽고 나면 짧은 회의가 먼저 간다
    for _ in range(3):
        ai.bump_attempt("음성 260916_160338_긴회의.m4a")
    assert ai.candidates(listing, now=now, attempts=ai.load_attempts()) == \
        ["음성 260917_104426_짧은회의.m4a", "음성 260916_160338_긴회의.m4a"]


def test_candidates_orders_by_mtime_not_listing_order(tmp_path, monkeypatch):
    """같은 시도 횟수끼리는 **오래된 녹음 먼저**. 옛 동작은 ssh 목록이
    준 순서(= `stat *` glob = 사전순)를 그대로 흘렸는데, 날짜가 6자리와 8자리로
    섞이면 사전순과 시간순이 어긋난다 — `음성 20260907_…` 이 `음성 260709_…`
    보다 앞선다. 회의록 순서로는 시간순이 맞다(리뷰 I3)."""
    monkeypatch.setattr(ai, "ATTEMPT_FILE", str(tmp_path / "attempts"))
    now = 1_000_000
    # listing 은 사전순이라 최신(8자리)이 맨 앞에 온다 — 시간순과 반대다
    listing = [("음성 20260917_090000_아침회의.m4a", now - 600),
               ("음성 260915_100000_지난주회의.m4a", now - 2 * 3600),
               ("음성 260916_160338_긴회의.m4a", now - 3600)]
    assert ai.candidates(listing, now=now, attempts=ai.load_attempts()) == [
        "음성 260915_100000_지난주회의.m4a",
        "음성 260916_160338_긴회의.m4a",
        "음성 20260917_090000_아침회의.m4a",
    ]


def test_attempt_counter_cleared_on_success(tmp_path, monkeypatch):
    """성공하면 카운터를 지운다 — 안 지우면 다음에 같은 이름의 녹음이 처음부터
    '실패 이력 있음' 으로 밀린다."""
    monkeypatch.setattr(ai, "ATTEMPT_FILE", str(tmp_path / "attempts"))
    assert ai.bump_attempt("음성 A.m4a") == 1
    assert ai.bump_attempt("음성 A ✅.m4a") == 2      # stem 동일
    assert ai.load_attempts() == {"A": 2}
    # 성공 경로를 그대로 탄다 — `clear_attempt` 를 직접 부르면 그 호출이
    # `mark_seen` 에서 빠져도 초록이라 결함을 못 잡는다(리뷰 I2)
    ai.mark_seen("음성 A.m4a")
    assert ai.load_attempts() == {}


def test_run_notifies_when_transcribe_keeps_failing(monkeypatch, tmp_path):
    """되풀이 실패는 조용하면 안 된다 — 2026-09-17 실측: 45분 타임아웃 루프가
    21시간 동안 CPU 를 태우는데 폰 알림이 한 번도 안 왔다. 문턱에서 한 번만
    울린다(매 주기 울리면 그게 없애려던 소음이다)."""
    now = 1_000_000
    monkeypatch.setattr(ai, "SEEN_FILE", str(tmp_path / "seen"))
    monkeypatch.setattr(ai, "LOG", str(tmp_path / "log"))
    monkeypatch.setattr(ai, "ATTEMPT_FILE", str(tmp_path / "attempts"))
    monkeypatch.setattr(ai.time, "time", lambda: now)
    voice, _call = _rec_folders(tmp_path, monkeypatch)
    _drop(voice, "음성 260916_160338_긴회의.m4a", now - 7200)
    import spk.transcribe as tr
    # 전사 '도중' 의 카운터 상태를 붙잡는다 — systemd 타임아웃은 프로세스를
    # 통째로 죽이므로 사후 카운트로는 세어지지 않는다. 예외만으로 모형화하면
    # `bump_attempt` 를 except 블록으로 옮겨도 초록이다(리뷰 I1 변이로 재현).
    during = []

    def _dying_transcribe(path):
        during.append(ai.load_attempts())
        raise RuntimeError("SIGTERM 대역")

    monkeypatch.setattr(tr, "transcribe", _dying_transcribe)
    notes = []
    monkeypatch.setattr(ai, "_notify", notes.append)
    for _ in range(ai.ATTEMPT_ALERT_AT + 2):
        ai.run()
    # 문턱 경고는 딱 한 번만 — 매 주기 울리면 그게 애초에 없애려던 소음이다
    repeated = [n for n in notes if "회째 시도" in n]
    assert len(repeated) == 1, notes
    assert "긴회의" in repeated[0]
    assert f"{ai.ATTEMPT_ALERT_AT}회째" in repeated[0]
    assert during[0].get("260916_160338_긴회의") == 1   # 전사 전에 이미 세어졌다
    log = open(str(tmp_path / "log"), encoding="utf-8").read()
    assert "전사 시작" in log        # 어디서 멈췄는지 로그만으로 알 수 있어야 한다


# ── 업로드 주소는 관제소 config 에서(이슈 #1051) ─────────────────────────────

def test_spk_console_follows_config(tmp_path):
    from spk.test_identify import _spk_child
    code = "from spk import audio_ingest; print(audio_ingest.CONSOLE)"
    site = '[console]\nurl = "https://192.0.2.1:8097"\n'
    assert _spk_child(tmp_path, site, code) == "https://192.0.2.1:8097"
    assert _spk_child(tmp_path, "", code) == "http://127.0.0.1:8097"
    assert _spk_child(tmp_path, site, code, SPK_CONSOLE="http://192.0.2.9:1") == "http://192.0.2.9:1"


def test_run_without_rec_folders_skips(monkeypatch, tmp_path):
    """받는 폴더가 비면 목록을 안 부르고 로그 한 줄로 끝난다 — 5분 주기라 두 번 돌아도 한 줄이다."""
    monkeypatch.setattr(ai.audiofind, "REC_FOLDERS", [])
    monkeypatch.setattr(ai, "folder_listing", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("불렸다")))
    ai.run()
    ai.run()
    log = _read(ai.LOG)
    assert "rec_folders" in log and log.count("\n") == 1


def test_run_logs_once_when_no_folder_is_readable(monkeypatch, tmp_path):
    """받는 폴더를 하나도 못 읽으면(마운트 빠짐·권한) 로그 한 줄로 건너뛰고 복사·전사는 안 한다.
    상태가 이어지는 동안은 다시 안 쌓이고, 읽히면 복구 줄이 한 번 뜬다."""
    monkeypatch.setattr(ai.audiofind, "REC_FOLDERS", [str(tmp_path / "없음1"), str(tmp_path / "없음2")])
    ai.run()
    ai.run()
    assert _read(ai.LOG).count("하나도 못 읽음") == 1
    assert not os.path.exists(ai.INBOX_DIR)
    (tmp_path / "없음1").mkdir()
    ai.run()
    assert "받는 폴더 다시 읽힘" in _read(ai.LOG)


def test_run_alerts_transcribe_failure_only_on_first_try(monkeypatch, tmp_path):
    """연속 전사 실패 3회 → 「전사 실패」 알림 1건(이슈 #1231). 되풀이는 문턱 경고(`ATTEMPT_ALERT_AT`)가
    맡는다 — 매 주기 「전사 실패」 를 내면 같은 녹음 하나로 폰이 5분마다 울린다."""
    now = 1_000_000
    monkeypatch.setattr(ai, "SEEN_FILE", str(tmp_path / "seen"))
    monkeypatch.setattr(ai, "LOG", str(tmp_path / "log"))
    monkeypatch.setattr(ai, "ATTEMPT_FILE", str(tmp_path / "attempts"))
    monkeypatch.setattr(ai.time, "time", lambda: now)
    voice, _call = _rec_folders(tmp_path, monkeypatch)
    _drop(voice, "음성 260916_160338_긴회의.m4a", now - 7200)
    import spk.transcribe as tr

    def _fail(path):
        raise RuntimeError("전사 엔진 실패")

    monkeypatch.setattr(tr, "transcribe", _fail)
    notes = []
    monkeypatch.setattr(ai, "_notify", notes.append)
    for _ in range(3):
        ai.run()
    assert [n for n in notes if n.startswith("전사 실패")] == ["전사 실패: 260916_160338_긴회의 — 로그 확인"], notes
