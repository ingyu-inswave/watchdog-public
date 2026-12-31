"""보존 기간 정리(이슈 #1946) — 무엇을 지우고 무엇을 남기나.

지우는 판정이 틀리면 되살릴 길이 없다(폰 원본은 유일한 사본이다). 그래서 남겨야 하는 쪽 —
미완료 회의, 미처리 녹음, 경계 1초 앞, 회의 메타가 깨진 캐시, ✅ 없는 폰 녹음 — 을 하나씩 잰다.
폰 원본은 Syncthing 양방향 폴더로 타워에 와 있고(이슈 #20518), 타워 사본을 지우면 폰 원본도 지워진다.
시험은 늘 tmp 폴더에서 돌고 `~/phone-rec` 에는 닿지 않는다(conftest 가 `REC_FOLDERS` 를 비워 둔다).
"""
import json
import os
import time

import pytest

from spk import audio_ingest as ai

DAY = 86400
VOICE = "/rec/voice"       # 판정 시험의 폴더 이름표 — 판정만 하고 파일은 안 만진다
CALL = "/rec/call"


def _ts(mid):
    return time.mktime(time.strptime(mid[:15], "%Y%m%d-%H%M%S"))


def _meeting(root, mid, orig, status="완료", title=None):
    d = root / mid
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps(
        {"title": title or os.path.splitext(orig)[0], "orig_name": orig, "status": status},
        ensure_ascii=False), encoding="utf-8")
    return d


def _touch(path, mtime=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


MID = "20261101-100000-주간회의"
ORIG = "음성 261101_095000_주간회의.m4a"


def _plan(tmp_path, now, seen=(), days=7):
    idx, meetings, broken = ai.meeting_index(str(tmp_path / "meetings"))
    ok, _why = ai.unpaired_allowed(meetings, broken, set(seen))
    return {os.path.basename(p): r for p, r in ai.plan_local_prune(
        idx, meetings, set(seen), now, days=days,
        inbox_dir=str(tmp_path / "inbox"), cache_dir=str(tmp_path / "cache"), unpaired=ok)}


def test_upload_time_reads_mid_prefix():
    assert ai.upload_time(MID) == _ts(MID)
    assert ai.upload_time("20261101-100000") == _ts(MID)
    assert ai.upload_time("회의록") is None
    assert ai.upload_time("20261399-100000-x") is None      # 13월 — 모르면 None


def test_boundary_exactly_n_days_deletes_one_second_before_keeps(tmp_path):
    _meeting(tmp_path / "meetings", MID, ORIG)
    _touch(tmp_path / "inbox" / ORIG)
    _touch(tmp_path / "inbox" / "음성 261101_095000_주간회의.txt")
    _touch(tmp_path / "cache" / f"{MID}.wav")
    t0 = _ts(MID)
    assert _plan(tmp_path, t0 + 7 * DAY - 1) == {}
    got = _plan(tmp_path, t0 + 7 * DAY)
    assert set(got) == {ORIG, "음성 261101_095000_주간회의.txt", f"{MID}.wav"}


def test_basis_is_upload_time_not_file_mtime(tmp_path):
    """폰 녹음 시각이 아무리 오래돼도(파일 mtime) 업로드가 최근이면 남긴다."""
    _meeting(tmp_path / "meetings", MID, ORIG)
    _touch(tmp_path / "inbox" / ORIG, mtime=_ts(MID) - 365 * DAY)
    assert _plan(tmp_path, _ts(MID) + 3 * DAY) == {}


def test_unfinished_meeting_is_kept(tmp_path):
    # 운영 조건 그대로 — 오디오로 올라온 회의의 stem 은 늘 seen 에 있고, pull 시각도 오래됐다.
    # 짝 있는 파일이 '짝 없는 분기' 로 새면 이 조건에서 지워진다(리뷰 I2).
    _meeting(tmp_path / "meetings", MID, ORIG, status="정리 중")
    _touch(tmp_path / "inbox" / ORIG, mtime=_ts(MID))
    _touch(tmp_path / "cache" / f"{MID}.wav")
    assert _plan(tmp_path, _ts(MID) + 30 * DAY, seen={"261101_095000_주간회의"}) == {}


def test_reuploaded_stem_waits_for_latest_and_all_done(tmp_path):
    """같은 녹음이 두 회의에 걸리면 둘 다 완료이고 늦은 업로드 기준으로 기간이 지나야 지운다."""
    mid2 = "20261105-100000-주간회의"
    _meeting(tmp_path / "meetings", MID, ORIG)
    _meeting(tmp_path / "meetings", mid2, ORIG, status="정리 중")
    _touch(tmp_path / "inbox" / ORIG)
    assert _plan(tmp_path, _ts(mid2) + 30 * DAY) == {}
    json.dump({"orig_name": ORIG, "status": "완료"},
              open(tmp_path / "meetings" / mid2 / "meta.json", "w"), ensure_ascii=False)
    assert _plan(tmp_path, _ts(mid2) + 7 * DAY - 1) == {}
    assert ORIG in _plan(tmp_path, _ts(mid2) + 7 * DAY)


def _other_meeting(tmp_path):
    """상관없는 회의 하나 — 회의가 0건이면 짝 없는 정리가 꺼지므로(경로 어긋남 방어) 운영처럼 깐다."""
    _meeting(tmp_path / "meetings", "20261001-100000-무관", "음성 261001_090000_무관.m4a", status="정리 중")


def test_unpaired_inbox_file_needs_seen_and_age(tmp_path):
    _other_meeting(tmp_path)
    now = 2_000_000_000
    memo = "음성 261101_090000_메모.m4a"
    pending = "음성 261101_091000_팀회의.m4a"
    fresh = "음성 261101_092000_어제메모.m4a"
    _touch(tmp_path / "inbox" / memo, mtime=now - 7 * DAY)
    _touch(tmp_path / "inbox" / pending, mtime=now - 30 * DAY)      # 미처리 — 절대 안 지운다
    _touch(tmp_path / "inbox" / fresh, mtime=now - 7 * DAY + 1)
    got = _plan(tmp_path, now, seen={"261101_090000_메모", "261101_092000_어제메모"})
    assert got == {memo: "회의 없음·처리 완료·7일 경과"}


def test_cache_of_deleted_meeting_goes_cache_of_broken_meta_stays(tmp_path):
    (tmp_path / "meetings").mkdir()
    broken = "20261001-100000-깨짐"
    (tmp_path / "meetings" / broken).mkdir()
    (tmp_path / "meetings" / broken / "meta.json").write_text("{", encoding="utf-8")
    _touch(tmp_path / "cache" / "20261001-090000-지운회의.wav")
    _touch(tmp_path / "cache" / f"{broken}.wav")
    _touch(tmp_path / "cache" / "readme.txt")                   # wav 아닌 것은 안 건드린다
    got = _plan(tmp_path, _ts(broken) + 365 * DAY)
    assert got == {"20261001-090000-지운회의.wav": "캐시·회의 삭제됨"}


def test_broken_meta_blocks_unpaired_deletion(tmp_path):
    """메타가 깨진 회의의 음성은 stem 을 몰라 '짝 없음' 으로 보인다 — seen 에 있고 오래돼도 남긴다(리뷰 I1).
    짝 있는 다른 회의의 정리는 그대로 돈다."""
    broken = "20261101-100000-깨짐"
    (tmp_path / "meetings" / broken).mkdir(parents=True)
    (tmp_path / "meetings" / broken / "meta.json").write_text(
        '{"orig_name": "음성 261101_095000_주간회의.m4a", "status": "처리중",}', encoding="utf-8")
    other = "20261101-120000-다른회의"
    other_orig = "음성 261101_110000_다른회의.m4a"
    _meeting(tmp_path / "meetings", other, other_orig)
    _touch(tmp_path / "inbox" / ORIG, mtime=_ts(broken))
    _touch(tmp_path / "inbox" / other_orig)
    seen = {"261101_095000_주간회의", "261101_110000_다른회의"}
    assert _plan(tmp_path, _ts(broken) + 30 * DAY, seen=seen) == {other_orig: "완료·업로드 7일 경과"}
    listing = [("음성 261101_095000_주간회의 ✅.m4a", 0, VOICE)]
    assert _phone_plan(tmp_path, listing, _ts(broken) + 30 * DAY, seen=seen) == []


def test_no_meetings_but_seen_blocks_unpaired_deletion(tmp_path):
    """회의 폴더가 비었는데 처리 완료 기록이 있으면 경로가 어긋난 것 — 모든 음성이 짝 없음이 된다."""
    (tmp_path / "meetings").mkdir()
    now = 2_000_000_000
    _touch(tmp_path / "inbox" / ORIG, mtime=now - 30 * DAY)
    seen = {"261101_095000_주간회의"}
    assert _plan(tmp_path, now, seen=seen) == {}
    assert _phone_plan(tmp_path, [("음성 261101_095000_주간회의 ✅.m4a", 0, VOICE)], now,
                       seen=seen) == []
    assert ai.unpaired_allowed({}, 0, set()) == (True, "")


def test_cache_of_meeting_without_names_still_expires(tmp_path):
    """메타에 orig_name·title 이 비어 짝을 못 맺는 회의도 캐시는 mid 로 판정한다."""
    d = tmp_path / "meetings" / MID
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"status": "완료"}), encoding="utf-8")
    _touch(tmp_path / "cache" / f"{MID}.wav")
    assert _plan(tmp_path, _ts(MID) + 7 * DAY) == {f"{MID}.wav": "캐시·완료·7일 경과"}


def test_zero_or_negative_days_disables(tmp_path):
    _meeting(tmp_path / "meetings", MID, ORIG)
    _touch(tmp_path / "inbox" / ORIG)
    assert _plan(tmp_path, _ts(MID) + 365 * DAY, days=0) == {}
    assert _plan(tmp_path, _ts(MID) + 365 * DAY, days=-1) == {}


def test_unreadable_meetings_dir_plans_nothing(tmp_path):
    _touch(tmp_path / "inbox" / ORIG, mtime=0)
    _touch(tmp_path / "cache" / f"{MID}.wav")
    idx, meetings, _broken = ai.meeting_index(str(tmp_path / "없음"))
    assert (idx, meetings) == (None, None)
    assert ai.plan_local_prune(idx, meetings, {"261101_095000_주간회의"}, 2e9, days=7,
                               inbox_dir=str(tmp_path / "inbox"),
                               cache_dir=str(tmp_path / "cache")) == []


# --- 폰 ✅ 원본 ---

def _phone_plan(tmp_path, listing, now, seen=(), days=7):
    idx, meetings, broken = ai.meeting_index(str(tmp_path / "meetings"))
    ok, _why = ai.unpaired_allowed(meetings, broken, set(seen))
    return [(n, d, r) for n, d, r in ai.plan_phone_prune(listing, idx, meetings, {}, set(seen), now, days=days,
                                                         unpaired=ok)]


def test_phone_only_marked_files_with_expired_meeting(tmp_path):
    _meeting(tmp_path / "meetings", MID, ORIG)
    t0 = _ts(MID)
    marked = "음성 261101_095000_주간회의 ✅.m4a"
    listing = [(marked, t0 - DAY, VOICE),
               (ORIG, t0 - DAY, VOICE)]          # ✅ 없는 동명 파일 — 수거기가 손대지 않은 녹음
    assert _phone_plan(tmp_path, listing, t0 + 7 * DAY - 1) == []
    assert _phone_plan(tmp_path, listing, t0 + 7 * DAY) == [
        (marked, VOICE, "완료·업로드 7일 경과")]


def test_phone_unfinished_meeting_kept(tmp_path):
    # 운영 조건: stem 이 seen 에 있고 녹음도 오래됐다 — 짝 없는 분기로 새면 지워진다(리뷰 I2)
    _meeting(tmp_path / "meetings", MID, ORIG, status="정리 중")
    listing = [("음성 261101_095000_주간회의 ✅.m4a", 0, VOICE)]
    assert _phone_plan(tmp_path, listing, _ts(MID) + 365 * DAY,
                       seen={"261101_095000_주간회의"}) == []


def test_phone_zero_days_disables(tmp_path):
    _meeting(tmp_path / "meetings", MID, ORIG)
    listing = [("음성 261101_095000_주간회의 ✅.m4a", 0, VOICE),
               ("음성 261101_090000_메모 ✅.m4a", 0, VOICE)]
    seen = {"261101_095000_주간회의", "261101_090000_메모"}
    assert _phone_plan(tmp_path, listing, _ts(MID) + 365 * DAY, seen=seen, days=0) == []
    assert _phone_plan(tmp_path, listing, _ts(MID) + 365 * DAY, seen=seen, days=-1) == []


def test_phone_unpaired_needs_seen_and_retention_plus_max_age(tmp_path):
    _other_meeting(tmp_path)
    now = 2_000_000_000
    limit = 7 * DAY + ai.MAX_AGE
    listing = [("음성 261101_090000_메모 ✅.m4a", now - limit, VOICE),
               ("음성 261101_091000_메모2 ✅.m4a", now - limit + 1, VOICE),
               ("통화 홍길동_261101_092000_문의 ✅.m4a", now - 365 * DAY, CALL)]   # 미처리
    got = _phone_plan(tmp_path, listing, now,
                      seen={"261101_090000_메모", "261101_091000_메모2"})
    assert got == [("음성 261101_090000_메모 ✅.m4a", VOICE, "회의 없음·처리 완료·녹음 9일 경과")]


# --- 실행(지우기·로그) ---

def test_prune_local_removes_and_logs(tmp_path, monkeypatch):
    monkeypatch.setattr(ai, "MEETINGS_DIR", str(tmp_path / "meetings"))
    monkeypatch.setattr(ai, "INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.setattr(ai, "CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(ai, "RETENTION_DAYS", 7)
    _meeting(tmp_path / "meetings", MID, ORIG)
    a = _touch(tmp_path / "inbox" / ORIG)
    c = _touch(tmp_path / "cache" / f"{MID}.wav")
    assert ai.prune_local(now=_ts(MID) + 8 * DAY) == 2
    assert not a.exists() and not c.exists()
    log = open(ai.LOG, encoding="utf-8").read()
    assert log.count("보존 정리(") == 2


def _folders(tmp_path):
    voice, call = tmp_path / "voice", tmp_path / "call"
    voice.mkdir()
    call.mkdir()
    return voice, call


def test_prune_folder_removes_marked_copies_and_logs(tmp_path, monkeypatch):
    """실제 tmp 파일을 지운다 — 폴더별로 ✅ 사본만, 옆의 ✅ 없는 동명 파일과 기간 안 파일은 남긴다."""
    monkeypatch.setattr(ai, "MEETINGS_DIR", str(tmp_path / "meetings"))
    monkeypatch.setattr(ai, "RETENTION_DAYS", 7)
    mid2 = "20261101-110000-문의"
    call_name = "통화 홍길동 프로_261101_105000_문의.m4a"
    mid3 = "20261108-100000-최근"        # now(11-09 11:00) 기준 업로드 7일이 안 됐다
    recent = "음성 261101_115000_최근.m4a"
    _meeting(tmp_path / "meetings", MID, ORIG)
    _meeting(tmp_path / "meetings", mid2, call_name)
    _meeting(tmp_path / "meetings", mid3, recent)
    voice, call = _folders(tmp_path)
    gone_v = _touch(voice / "음성 261101_095000_주간회의 ✅.m4a")
    keep_v = _touch(voice / ORIG)                                  # ✅ 없음 — 수거기가 손대지 않은 녹음
    gone_c = _touch(call / "통화 홍길동 프로_261101_105000_문의 ✅.m4a")
    young = _touch(voice / "음성 261101_115000_최근 ✅.m4a")          # 기간 안
    listing = ai.folder_listing(dirs=[str(voice), str(call)])
    now = _ts(mid2) + 8 * DAY
    assert now - _ts(mid3) < 7 * DAY
    assert ai.prune_folder(listing, now=now) == 2
    assert not gone_v.exists() and not gone_c.exists()
    assert keep_v.exists() and young.exists()
    log = open(ai.LOG, encoding="utf-8").read()
    assert log.count("폰 보존 정리(") == 2
    assert f"폰 보존 정리(완료·업로드 7일 경과): {voice}/음성 261101_095000_주간회의 ✅.m4a" in log


def test_prune_folder_deletes_only_listed_marked_names(tmp_path, monkeypatch):
    """공백·쉼표·✅ 이름이 그대로 지워지고 옆 파일은 남는다."""
    monkeypatch.setattr(ai, "MEETINGS_DIR", str(tmp_path / "meetings"))
    monkeypatch.setattr(ai, "RETENTION_DAYS", 7)
    orig = "음성 261101_095000_주간회의,설계 검토.m4a"
    _meeting(tmp_path / "meetings", MID, orig)
    voice, _call = _folders(tmp_path)
    target = _touch(voice / "음성 261101_095000_주간회의,설계 검토 ✅.m4a")
    keep = _touch(voice / "음성 261101_095000_주간회의,설계 검토.m4a")
    n = ai.prune_folder([(target.name, 0, str(voice)), (keep.name, 0, str(voice))],
                        now=_ts(MID) + 8 * DAY)
    assert n == 1 and not target.exists() and keep.exists()


def test_prune_folder_partial_failure_keeps_record_of_deleted(tmp_path, monkeypatch):
    """하나가 실패해도(이미 폰에서 지워졌다) 지워진 쪽 기록은 남고, 못 지운 것이 한 줄로 남는다."""
    monkeypatch.setattr(ai, "MEETINGS_DIR", str(tmp_path / "meetings"))
    monkeypatch.setattr(ai, "RETENTION_DAYS", 7)
    mid2 = "20261101-110000-b"
    _meeting(tmp_path / "meetings", MID, ORIG)
    _meeting(tmp_path / "meetings", mid2, "음성 261101_100000_b.m4a")
    voice, _call = _folders(tmp_path)
    present = _touch(voice / "음성 261101_095000_주간회의 ✅.m4a")
    listing = [(present.name, 0, str(voice)), ("음성 261101_100000_b ✅.m4a", 0, str(voice))]   # 뒤엣것은 파일이 없다
    assert ai.prune_folder(listing, now=_ts(mid2) + 8 * DAY) == 1
    assert not present.exists()
    log = open(ai.LOG, encoding="utf-8").read()
    assert f"폰 보존 정리(완료·업로드 7일 경과): {voice}/음성 261101_095000_주간회의 ✅.m4a" in log
    assert f"폰 보존 정리 실패: {voice}/음성 261101_100000_b ✅.m4a" in log


def test_prune_folder_failure_logs_and_counts_zero(tmp_path, monkeypatch):
    monkeypatch.setattr(ai, "MEETINGS_DIR", str(tmp_path / "meetings"))
    monkeypatch.setattr(ai, "RETENTION_DAYS", 7)
    _meeting(tmp_path / "meetings", MID, ORIG)
    voice, _call = _folders(tmp_path)
    n = ai.prune_folder([("음성 261101_095000_주간회의 ✅.m4a", 0, str(voice))], now=_ts(MID) + 8 * DAY)
    assert n == 0
    assert "폰 보존 정리 실패" in open(ai.LOG, encoding="utf-8").read()


def _broken_meeting_with_old_audio(tmp_path, monkeypatch):
    """운영 경로(prune_local·prune_folder) 그대로 — 메타가 깨진 회의, seen 에 든 stem, 오래된 inbox·폰 원본."""
    monkeypatch.setattr(ai, "MEETINGS_DIR", str(tmp_path / "meetings"))
    monkeypatch.setattr(ai, "INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.setattr(ai, "CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(ai, "RETENTION_DAYS", 7)
    _other_meeting(tmp_path)
    broken = tmp_path / "meetings" / MID
    broken.mkdir()
    (broken / "meta.json").write_text('{"orig_name": "%s", "status": "처리중",}' % ORIG, encoding="utf-8")
    with open(ai.SEEN_FILE, "w", encoding="utf-8") as f:
        f.write("261101_095000_주간회의\n")
    return _touch(tmp_path / "inbox" / ORIG, mtime=_ts(MID))


def test_prune_local_keeps_broken_meeting_audio(tmp_path, monkeypatch):
    audio = _broken_meeting_with_old_audio(tmp_path, monkeypatch)
    assert ai.prune_local(now=_ts(MID) + 30 * DAY) == 0
    assert audio.exists()


def test_prune_folder_keeps_broken_meeting_original(tmp_path, monkeypatch):
    _broken_meeting_with_old_audio(tmp_path, monkeypatch)
    voice, _call = _folders(tmp_path)
    marked = _touch(voice / "음성 261101_095000_주간회의 ✅.m4a", mtime=0)
    listing = ai.folder_listing(dirs=[str(voice)])
    assert ai.prune_folder(listing, now=_ts(MID) + 30 * DAY) == 0
    assert marked.exists()


def test_plan_defaults_never_touch_unpaired(tmp_path):
    """판정 함수를 인자 없이 부르면 짝 없는 파일은 판정하지 않는다 — 기본값은 지우지 않는 쪽."""
    _other_meeting(tmp_path)
    now = 2_000_000_000
    _touch(tmp_path / "inbox" / ORIG, mtime=now - 30 * DAY)
    idx, meetings, _b = ai.meeting_index(str(tmp_path / "meetings"))
    seen = {"261101_095000_주간회의"}
    assert ai.plan_local_prune(idx, meetings, seen, now, days=7, inbox_dir=str(tmp_path / "inbox"),
                               cache_dir=str(tmp_path / "cache")) == []
    assert ai.plan_phone_prune([("음성 261101_095000_주간회의 ✅.m4a", 0, VOICE)], idx, meetings, {}, seen, now,
                               days=7) == []


def test_unreadable_meetings_dir_logs_once(tmp_path, monkeypatch):
    monkeypatch.setattr(ai, "MEETINGS_DIR", str(tmp_path / "없음"))
    for _ in range(3):
        assert ai.prune_local(now=2e9) == 0
    assert open(ai.LOG, encoding="utf-8").read().count("회의 목록을 못 읽었다") == 1
    (tmp_path / "없음").mkdir()
    ai.prune_local(now=2e9)
    ai.prune_local(now=2e9)
    assert open(ai.LOG, encoding="utf-8").read().count("회의 목록을 다시 읽는다") == 1


def test_unpaired_block_logs_on_change_only(tmp_path, monkeypatch):
    """막힘은 한 번, 풀림도 한 번 — 처음부터 정상이면 아무 줄도 없다."""
    monkeypatch.setattr(ai, "MEETINGS_DIR", str(tmp_path / "meetings"))
    _other_meeting(tmp_path)
    ai.prune_local(now=2e9)
    assert not os.path.exists(ai.LOG) or "짝 없는" not in open(ai.LOG, encoding="utf-8").read()
    bad = tmp_path / "meetings" / "20261002-100000-깨짐"
    bad.mkdir()
    (bad / "meta.json").write_text("{", encoding="utf-8")
    ai.prune_local(now=2e9)
    ai.prune_local(now=2e9)
    (bad / "meta.json").write_text("{}", encoding="utf-8")
    ai.prune_local(now=2e9)
    log = open(ai.LOG, encoding="utf-8").read()
    assert log.count("짝 없는 파일은 남긴다: 회의 메타 1건을 못 읽음") == 1
    assert log.count("짝 없는 파일 정리 다시 켬") == 1


def test_run_prunes_local_even_when_folders_unreadable(tmp_path, monkeypatch):
    monkeypatch.setattr(ai, "MEETINGS_DIR", str(tmp_path / "meetings"))
    monkeypatch.setattr(ai, "INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.setattr(ai, "RETENTION_DAYS", 7)
    monkeypatch.setattr(ai.audiofind, "REC_FOLDERS", [str(tmp_path / "없음")])   # 하나도 못 읽는다
    _meeting(tmp_path / "meetings", MID, ORIG)
    a = _touch(tmp_path / "inbox" / ORIG)
    monkeypatch.setattr(ai.time, "time", lambda: _ts(MID) + 8 * DAY)
    ai.run()
    assert not a.exists()


def test_run_prunes_marked_copy_in_rec_folder(tmp_path, monkeypatch):
    """수거기 한 바퀴(run)가 받는 폴더의 만료된 ✅ 사본을 지운다 — 폰 원본도 따라 지워지는 자리."""
    monkeypatch.setattr(ai, "MEETINGS_DIR", str(tmp_path / "meetings"))
    monkeypatch.setattr(ai, "INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.setattr(ai, "RETENTION_DAYS", 7)
    _meeting(tmp_path / "meetings", MID, ORIG)
    voice, _call = _folders(tmp_path)
    monkeypatch.setattr(ai.audiofind, "REC_FOLDERS", [str(voice)])
    marked = _touch(voice / "음성 261101_095000_주간회의 ✅.m4a", mtime=_ts(MID) - DAY)
    monkeypatch.setattr(ai.time, "time", lambda: _ts(MID) + 8 * DAY)
    ai.run()
    assert not marked.exists()


def test_run_survives_prune_exception(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(ai, "prune_local", boom)
    monkeypatch.setattr(ai, "prune_folder", boom)
    voice, _call = _folders(tmp_path)
    monkeypatch.setattr(ai.audiofind, "REC_FOLDERS", [str(voice)])
    ai.run()          # 정리가 터져도 수거는 계속 — 예외가 새지 않는다
    log = open(ai.LOG, encoding="utf-8").read()
    assert "보존 정리 예외" in log and "폰 보존 정리 예외" in log


def test_retention_days_bad_site_value_falls_back(monkeypatch):
    monkeypatch.setenv("SPK_AUDIO_RETENTION_DAYS", "칠일")
    assert ai._retention_days() == 7.0
    monkeypatch.setenv("SPK_AUDIO_RETENTION_DAYS", "3")
    assert ai._retention_days() == 3.0


@pytest.mark.parametrize("state,size,kept", [("receiving", 1, True), ("receiving", 900_000, False), ("receiving", None, True),
                                             ("queued", 1, False), ("done", 1, False)])
def test_phone_original_stays_while_the_app_is_still_receiving_the_same_recording(tmp_path, state, size, kept):
    """앱이 같은 녹음(이름 속 시각과 크기)을 받는 중이면 폰 원본을 안 지운다 — 그 파일을 앱이 읽어 보내는 중이다. 짝 있는 길과 없는 길 둘 다."""
    _meeting(tmp_path / "meetings", MID, ORIG)
    paired = "음성 261101_095000_주간회의 ✅.m4a"
    voice = tmp_path / "voice"
    voice.mkdir()
    (voice / paired).write_bytes(b"x")
    (voice / "음성 261101_095000_외톨이 ✅.m4a").write_bytes(b"x")
    listing = [(paired, _ts(MID), str(voice)), ("음성 261101_095000_외톨이 ✅.m4a", _ts(MID), str(voice))]
    idx, meetings, _broken = ai.meeting_index(str(tmp_path / "meetings"))
    recs = [{"state": state, "src": "voice", "at": "261101_095000", "size": size}]
    stems = {ai.audiofind.stem(n) for n, _t, _d in listing}
    now = _ts(MID) + 365 * DAY
    plan = ai.plan_phone_prune(listing, idx, meetings, {}, stems, now, days=7, unpaired=True, recs=recs)
    assert [n for n, _d, _r in plan] == ([] if kept else [n for n, _t, _d in listing])


LONG = "회의" * 40          # 앱 녹음의 이름은 200바이트에서 잘린다(`apprec.NAME_MAX_BYTES`)


@pytest.mark.parametrize("phone,app_name,src,size,kept", [
    ("음성 주간회의 ✅.m4a", "음성 주간회의.m4a", "voice", 1, True),        # 이름에 시각이 없는 녹음 — 이름으로 찾는다
    ("음성 주간회의 ✅.m4a", "음성 주간회의 ✅.m4a", "voice", None, True),   # 크기를 모르면 남긴다
    ("주간회의 ✅.m4a", "주간회의.m4a", "share", 1, True),                  # 공유받아 보내는 중
    (f"{LONG} ✅.m4a", None, "voice", 1, True),                             # 잘린 이름
    ("음성 주간회의 ✅.m4a", "음성 다른 회의.m4a", "voice", 1, False),
    ("음성 주간회의 ✅.m4a", "음성 주간회의.m4a", "voice", 900_000, False),   # 같은 이름의 다른 녹음
])
def test_a_receiving_recording_without_a_time_is_matched_by_its_file_name(tmp_path, phone, app_name, src, size, kept):
    voice = tmp_path / "voice"
    voice.mkdir()
    (voice / phone).write_bytes(b"x")
    (tmp_path / "meetings").mkdir()
    listing = [(phone, 0, str(voice))]
    name = app_name or ai.apprec._clean_name(f"{LONG}.m4a")
    recs = [{"state": "receiving", "src": src, "at": "", "size": size, "name": name}]
    plan = ai.plan_phone_prune(listing, {}, {}, {}, {ai.audiofind.stem(phone)}, 2e9, days=7, unpaired=True, recs=recs)
    assert bool(plan) is not kept


def _expired_original(tmp_path, monkeypatch):
    monkeypatch.setattr(ai, "MEETINGS_DIR", str(tmp_path / "meetings"))
    monkeypatch.setattr(ai, "RETENTION_DAYS", 7)
    _meeting(tmp_path / "meetings", MID, ORIG)
    voice, _call = _folders(tmp_path)
    target = _touch(voice / "음성 261101_095000_주간회의 ✅.m4a")
    return target, [(target.name, 0, str(voice))], _ts(MID) + 8 * DAY


def _skips(listing, now, target):
    for _ in range(3):
        assert ai.prune_folder(listing, now=now) == 0
    assert target.exists()
    log = open(ai.LOG, encoding="utf-8").read()
    assert log.count("폰 보존 정리 건너뜀") == 1
    line = next(ln for ln in log.splitlines() if "폰 보존 정리 건너뜀" in ln)
    assert "주간회의" not in line and "a" * 32 not in line             # 이름도 녹음 번호도 안 싣는다


def test_phone_prune_skips_the_cycle_when_the_app_recordings_cannot_be_listed(tmp_path, monkeypatch):
    """못 읽은 것은 「받는 중인 것이 없다」가 아니다 — 지우기는 못 되돌린다."""
    target, listing, now = _expired_original(tmp_path, monkeypatch)
    with monkeypatch.context() as m:
        def boom(**_kw):
            raise PermissionError("x")
        m.setattr(ai.apprec, "all_recs", boom)
        _skips(listing, now, target)
    assert ai.prune_folder(listing, now=now) == 1 and not target.exists()


@pytest.mark.parametrize("how", ["깨짐", "안 읽힘"])
def test_one_broken_record_holds_the_phone_prune_only_until_it_is_old(tmp_path, monkeypatch, how):
    """`rec.json` 하나가 깨졌거나 안 읽히면 그 주기를 거른다. `apprec.prune` 은 못 읽는 것을 안 치우므로(받은 소리를 말없이
    지우지 않는다) 나이로 푼다 — `RECEIVING_DAYS` 넘게 안 바뀐 것은 받는 중이었어도 버려졌을 것이다."""
    target, listing, now = _expired_original(tmp_path, monkeypatch)
    rec = tmp_path / "app-rec" / ("a" * 32) / "rec.json"
    rec.parent.mkdir(parents=True)
    rec.write_text("{" if how == "깨짐" else "{}", encoding="utf-8")
    os.utime(rec, (now - 60, now - 60))
    if how == "안 읽힘":
        def denied(_rid):
            raise PermissionError("x")
        monkeypatch.setattr(ai.apprec, "_read", denied)
    _skips(listing, now, target)
    old = now - (ai.apprec.RECEIVING_DAYS + 1) * DAY
    os.utime(rec, (old, old))
    ai.apprec.prune(now)
    assert rec.exists()                                               # 나이가 차도 그 자리는 남는다
    assert ai.prune_folder(listing, now=now) == 1 and not target.exists()


# ── 합친 회의록(이슈 #20811) ────────────────────────────────────────────────

JOINED = "20261101-100000-join"          # 맨 앞 녹음의 날에 선다
PART_A, PART_B = "20261101-100000-first", "20261101-110000-second"
SOUND = ("음성 261101_095000_첫.m4a", "음성 261101_105000_둘.m4a")


def _join(tmp_path, at, joined_status="완료", part_status="완료", undone=False, record=None):
    root = tmp_path / "meetings"
    for mid, orig in zip((PART_A, PART_B), SOUND):
        _meeting(root, mid, orig, status=part_status)
        _touch(tmp_path / "inbox" / orig)
    d = _meeting(root, JOINED, "", status=joined_status)
    (d / "meta.json").write_text(json.dumps({"title": "주간회의", "orig_name": "", "source": "join",
                                             "status": joined_status}), encoding="utf-8")
    (d / "join.json").write_text(record if record is not None else json.dumps(
        {"v": 1, "at": int(at), "undone": undone, "into": "",
         "parts": [{"mid": m, "at": 0, "offset": 0, "length": 1} for m in (PART_A, PART_B)]}), encoding="utf-8")
    _touch(tmp_path / "cache" / f"{JOINED}.wav")


def test_sound_of_an_old_meeting_joined_today_stays_seven_more_days(tmp_path):
    joined_at = _ts(PART_A) + 30 * DAY
    _join(tmp_path, joined_at)
    assert _plan(tmp_path, joined_at + 7 * DAY - 1) == {}
    assert sorted(_plan(tmp_path, joined_at + 7 * DAY)) == sorted([*SOUND, f"{JOINED}.wav"])


def test_a_part_that_never_got_tidied_counts_as_done_when_the_joined_one_is(tmp_path):
    joined_at = _ts(PART_B)
    _join(tmp_path, joined_at, part_status="처리중")
    assert sorted(_plan(tmp_path, joined_at + 8 * DAY)) == sorted([*SOUND, f"{JOINED}.wav"])


def test_a_part_waits_for_the_joined_one_to_be_done(tmp_path):
    _join(tmp_path, _ts(PART_B), joined_status="처리중")
    assert _plan(tmp_path, _ts(PART_B) + 30 * DAY) == {}


def test_an_undone_join_changes_nothing(tmp_path):
    _join(tmp_path, _ts(PART_B) + 30 * DAY, joined_status="처리중", undone=True)
    assert sorted(_plan(tmp_path, _ts(PART_B) + 8 * DAY)) == sorted(SOUND)


def test_an_unreadable_join_file_stops_unpaired_pruning(tmp_path):
    _join(tmp_path, 0, record="{")
    _touch(tmp_path / "inbox" / "음성 261001_000000_남은것.m4a", mtime=_ts(PART_A) - 30 * DAY)
    idx, meetings, broken = ai.meeting_index(str(tmp_path / "meetings"))
    assert broken == 1 and meetings[JOINED][0] is False
    got = _plan(tmp_path, _ts(PART_B) + 8 * DAY, seen=(ai.audiofind.stem("음성 261001_000000_남은것.m4a"),))
    assert "음성 261001_000000_남은것.m4a" not in got and f"{JOINED}.wav" not in got


def test_a_sound_still_being_joined_is_kept_and_an_abandoned_one_goes(tmp_path):
    now = _ts(MID)
    _meeting(tmp_path / "meetings", MID, ORIG)
    _touch(tmp_path / "cache" / f"{MID}-join.wav.tmp.wav", mtime=now - 3599)
    _touch(tmp_path / "cache" / "20261001-100000-join.wav.tmp.wav", mtime=now - 3600)
    assert list(_plan(tmp_path, now)) == ["20261001-100000-join.wav.tmp.wav"]
