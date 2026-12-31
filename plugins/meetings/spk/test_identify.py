import contextlib
import json
import os
import subprocess

import numpy as np
import pytest

from spk import identify as idf


@pytest.mark.parametrize("source, found", [("app", False), ("audio", True)])
def test_run_does_not_take_audio_by_an_app_title(tmp_path, monkeypatch, source, found):
    """앱 녹음의 제목은 자유라 남의 파일 이름과 같을 수 있다. 다른 글의 제목은 지금처럼 열쇠다."""
    (tmp_path / "주간회의.m4a").write_bytes(b"other")
    d = tmp_path / "meetings" / "m1"
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"title": "주간회의", "orig_name": "회의_ab12cd34.m4a", "source": source}))
    monkeypatch.setattr(idf.audiofind, "AUDIO_DIRS", [str(tmp_path)])
    monkeypatch.setattr(idf.audiofind, "REC_FOLDERS", [])
    used = []

    def ffmpeg(argv, **kw):
        used.append(argv[argv.index("-i") + 1])
        raise InterruptedError
    monkeypatch.setattr(subprocess, "run", ffmpeg)
    with contextlib.suppress(InterruptedError):
        idf.run("m1", str(tmp_path / "meetings"), str(tmp_path / "cache"))
    assert used == ([str(tmp_path / "주간회의.m4a")] if found else [])
    assert (d / "speakers.json").exists() is not found


def test_suspect_merge_pure_cluster_false():
    a = np.array([1.0, 0.0])
    embs = [a + np.array([0.0, 0.01 * i]) for i in range(8)]
    assert idf.suspect_merge([e / np.linalg.norm(e) for e in embs]) is False


def test_suspect_merge_mixed_cluster_true():
    a, b = np.array([1.0, 0.0]), np.array([0.0, 1.0])
    # 홀짝 반분이 서로 다른 화자로 갈리는 극단 혼합
    embs = [a, b, a, b, a, b, a, b]
    assert idf.suspect_merge(embs) is True


def test_match_gallery_threshold():
    g = {"본부장": {"emb": [1.0, 0.0], "n": 1}}
    name, score = idf.match_gallery(np.array([0.95, 0.05]), g, thr=0.80)
    assert name == "본부장" and score > 0.9
    name, score = idf.match_gallery(np.array([0.5, 0.5]), g, thr=0.80)
    assert name is None and score < 0.80


def test_match_gallery_empty():
    assert idf.match_gallery(np.array([1.0, 0.0]), {}, thr=0.80) == (None, 0.0)


def test_register_new_and_merge():
    g = idf.register({}, "나", np.array([1.0, 0.0]))
    assert g["나"]["n"] == 1
    g = idf.register(g, "나", np.array([0.0, 1.0]))
    # 가중 평균(n=1 씩) → 대각선 방향, n 증가
    assert g["나"]["n"] == 2
    v = np.array(g["나"]["emb"])
    assert abs(v[0] - v[1]) < 1e-9


def test_gallery_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(idf, "GALLERY_PATH", str(tmp_path / "gallery.json"))
    idf.save_gallery(idf.register({}, "본부장", np.array([1.0, 0.0])))
    g = idf.load_gallery()
    assert "본부장" in g and g["본부장"]["n"] == 1


def test_load_gallery_missing_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(idf, "GALLERY_PATH", str(tmp_path / "none.json"))
    assert idf.load_gallery() == {}


def test_block_at_uses_interval_not_nearest():
    stt = [(0, "첫 발언"), (10, "둘째 발언"), (30, "셋째 발언")]
    # 9.5초는 '둘째 시작(10)'에 더 가깝지만 [0,10) 구간이라 첫 발언이어야 한다
    assert idf._block_at(stt, 9.5)[1] == "첫 발언"
    assert idf._block_at(stt, 10.0)[1] == "둘째 발언"
    assert idf._block_at(stt, 99)[1] == "셋째 발언"


# --- C1: 재식별이 수동 명명을 파괴하지 않는다 ---

def test_preserve_manual_by_embedding_not_cid():
    """재클러스터링으로 cid 가 바뀌어도 임베딩 유사도로 수동 명명을 이어붙인다."""
    prev = {"status": "ok", "clusters": [
        {"cid": 7, "name": "김철수 프로", "registered": True, "score": 0.46,
         "emb": [1.0, 0.0]},
        {"cid": 9, "name": "박영희 본부장", "registered": False, "score": 0.95,
         "emb": [0.0, 1.0]}]}
    # run() 이 만드는 형태 — registered 는 항상 False 로 시작한다
    new = [{"cid": 0, "name": None, "registered": False, "score": 0.3,
            "emb": [0.99, 0.01]},
           {"cid": 1, "name": "정민호 PO", "registered": False, "score": 0.93,
            "emb": [0.0, 1.0]}]
    idf.merge_manual_names(prev, new)
    # cid 7→0 으로 옮겨갔어도 수동 이름이 따라온다
    assert new[0]["name"] == "김철수 프로" and new[0]["registered"] is True
    # 자동 매칭분(registered False)은 갤러리가 SOT — 새 결과를 유지한다
    assert new[1]["name"] == "정민호 PO" and new[1].get("registered") is False


def test_preserve_skips_dissimilar():
    prev = {"status": "ok", "clusters": [
        {"cid": 0, "name": "김철수 프로", "registered": True, "emb": [1.0, 0.0]}]}
    new = [{"cid": 0, "name": None, "score": 0.2, "emb": [0.0, 1.0]}]
    idf.merge_manual_names(prev, new)
    assert new[0]["name"] is None      # 다른 사람 — 이식 금지


def test_preserve_no_prev_is_noop():
    new = [{"cid": 0, "name": None, "score": 0.2, "emb": [1.0, 0.0]}]
    idf.merge_manual_names(None, new)
    idf.merge_manual_names({"status": "no-audio"}, new)
    assert new[0]["name"] is None


# --- I6: 블록형 병합도 잡는다 ---

def test_suspect_merge_block_split():
    import numpy as np
    a, b = np.array([1.0, 0.0]), np.array([0.0, 1.0])
    embs = [a] * 8 + [b] * 8          # 전/후반이 다른 인물 — 홀짝 반분은 놓친다
    assert idf.suspect_merge(embs) is True


# --- I7: 익명 번호는 저장값 ---

def test_assign_anon_numbers_stable():
    clusters = [{"cid": 5, "name": "박영희 본부장"}, {"cid": 2, "name": None},
                {"cid": 8, "name": None}]
    idf.assign_anon_numbers(clusters)
    assert clusters[1]["anon_no"] == 1 and clusters[2]["anon_no"] == 2
    assert "anon_no" not in clusters[0]


# --- I2: pull 은 정확한 파일명을 받는다 ---

def test_write_speakers_preserves_manual_and_fixes_anon(tmp_path):
    """기록 경로 자체가 보존을 보장해야 한다 — 병합을 빼먹으면 이 테스트가 잡는다."""
    import json
    p = str(tmp_path / "speakers.json")
    json.dump({"status": "ok", "clusters": [
        {"cid": 3, "name": "김철수 프로", "registered": True, "score": 0.46,
         "emb": [1.0, 0.0]}]}, open(p, "w", encoding="utf-8"))
    fresh = [{"cid": 0, "name": None, "registered": False, "score": 0.31,
              "emb": [1.0, 0.0]},
             {"cid": 1, "name": None, "registered": False, "score": 0.2,
              "emb": [0.0, 1.0]}]
    idf.write_speakers(p, fresh)
    got = json.load(open(p, encoding="utf-8"))
    c0, c1 = got["clusters"]
    assert c0["name"] == "김철수 프로" and c0["registered"] is True
    assert c1["name"] is None and c1["anon_no"] == 1     # 이름 붙은 쪽은 번호 없음
    assert "anon_no" not in c0


# --- 2R C3/I1: 이식은 1:1 · 고아는 드러낸다 · suspect_merge 는 제외 ---

def test_merge_manual_one_to_one_no_duplication():
    prev = {"status": "ok", "clusters": [
        {"cid": 0, "name": "홍길동", "registered": True, "emb": [1.0, 0.0],
         "gallery_emb": [1.0, 0.0]}]}
    new = [{"cid": 0, "name": None, "registered": False, "emb": [1.0, 0.0]},
           {"cid": 1, "name": None, "registered": False, "emb": [0.98, 0.02]}]
    orphans = idf.merge_manual_names(prev, new)
    named = [c for c in new if c["name"] == "홍길동"]
    assert len(named) == 1                 # 한 기여가 두 클러스터에 붙지 않는다
    assert named[0]["gallery_emb"] == [1.0, 0.0]   # 감산할 벡터가 따라온다
    assert orphans == []


def test_merge_manual_reports_orphans():
    prev = {"status": "ok", "clusters": [
        {"cid": 0, "name": "홍길동", "registered": True, "emb": [1.0, 0.0]},
        {"cid": 1, "name": "김철수", "registered": True, "emb": [0.0, 1.0]}]}
    new = [{"cid": 0, "name": None, "registered": False, "emb": [1.0, 0.0]}]
    orphans = idf.merge_manual_names(prev, new)
    assert orphans == ["김철수"]           # 병합돼 사라진 수동 이름을 드러낸다


def test_merge_manual_skips_suspect_merge_cluster():
    prev = {"status": "ok", "clusters": [
        {"cid": 0, "name": "홍길동", "registered": True, "emb": [1.0, 0.0]}]}
    new = [{"cid": 0, "name": None, "registered": False, "suspect_merge": True,
            "emb": [1.0, 0.0]}]
    orphans = idf.merge_manual_names(prev, new)
    assert new[0]["name"] is None and orphans == ["홍길동"]


def test_preserve_thr_admits_measured_same_person_floor():
    """이 프로젝트 실측 동일인 최저 0.896 은 통과해야 한다(리뷰 2R I3)."""
    assert 0.896 >= idf.PRESERVE_THR


def test_write_speakers_records_orphans(tmp_path):
    import json
    p = str(tmp_path / "speakers.json")
    json.dump({"status": "ok", "clusters": [
        {"cid": 0, "name": "김철수", "registered": True, "emb": [0.0, 1.0]}]},
        open(p, "w", encoding="utf-8"))
    idf.write_speakers(p, [{"cid": 0, "name": None, "registered": False,
                            "emb": [1.0, 0.0]}])
    got = json.load(open(p, encoding="utf-8"))
    assert got["orphaned_manual"] == ["김철수"]


def test_assign_anon_numbers_keeps_existing():
    clusters = [{"cid": 1, "name": None, "anon_no": 7},
                {"cid": 2, "name": None}]
    idf.assign_anon_numbers(clusters)
    assert clusters[0]["anon_no"] == 7          # 기존 번호 보존
    assert clusters[1]["anon_no"] not in (7,)   # 충돌 회피


# --- 통화 녹음 폴더(2026-08-20) ---

# 사이트 설정을 읽는 수거기 시험(`test_app_rec`·`test_audio_ingest`)이 함께 쓰는 도우미 — 설정 시험은 `tests/test_audiofind.py` 에 있다.
def _spk_child(tmp_path, site_text, code, **extra_env):
    """사이트 설정을 준 자식 프로세스에서 spk 를 싣는다 — stt-audio-ingest 처럼 meetings 디렉터리를
    PYTHONPATH 로만 주고(관제소 모듈은 sys.path 에 없다) import 때 정해지는 값을 잰다."""
    import subprocess
    import sys
    site = tmp_path / "site.toml"
    site.write_text(site_text, encoding="utf-8")
    meetings_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("WATCHDOG_", "SPK_", "PYTEST_", "PYTHONPATH"))}
    env.update(HOME=str(tmp_path), WATCHDOG_SITE=str(site), PYTHONPATH=meetings_dir, **extra_env)
    p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True,
                       timeout=120, cwd=meetings_dir)
    assert p.returncode == 0, p.stderr[-3000:]
    return p.stdout.strip().splitlines()[-1]


def test_ssh_pull_path_is_gone():
    """ssh·scp 로 폰에 닿던 길은 걷었다(이슈 #20518) — 되살아나면 폰 주소 설정이 다시 필요해진다."""
    for gone in ("pull_phone_audio", "mark_phone_file", "PHONE_SSH", "PHONE_PORT", "PHONE_REC_DIRS"):
        assert not hasattr(idf, gone), gone


# --- 이슈 #1946: 원본이 보존 기간으로 지워진 뒤 재정리가 와도 화자 정보를 덮지 않는다 ---

def _meeting_without_audio(tmp_path, monkeypatch, speakers=None):
    import json
    monkeypatch.setattr(idf.audiofind, "AUDIO_DIRS", [str(tmp_path / "inbox")])
    monkeypatch.setattr(idf.audiofind, "REC_FOLDERS", [])
    mid = "20261101-100000-test"
    d = tmp_path / "meetings" / mid
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps(
        {"title": "음성 261101_095000_주간회의",
         "orig_name": "음성 261101_095000_주간회의.m4a", "status": "완료"},
        ensure_ascii=False), encoding="utf-8")
    if speakers is not None:
        (d / "speakers.json").write_text(json.dumps(speakers, ensure_ascii=False),
                                         encoding="utf-8")
    return mid, d


def _run(tmp_path, mid):
    idf.run(mid, meetings_dir=str(tmp_path / "meetings"), cache_dir=str(tmp_path / "cache"))


def test_run_no_audio_keeps_ok_speakers(tmp_path, monkeypatch, capsys):
    ok = {"status": "ok", "clusters": [
        {"cid": 0, "name": "홍길동", "registered": True, "emb": [0.1, 0.2]}]}
    mid, d = _meeting_without_audio(tmp_path, monkeypatch, ok)
    before = (d / "speakers.json").read_bytes()
    _run(tmp_path, mid)
    assert (d / "speakers.json").read_bytes() == before      # 바이트 그대로
    assert "기존 speakers.json(ok) 유지" in capsys.readouterr().out


def test_run_no_audio_without_prev_writes_no_audio(tmp_path, monkeypatch):
    import json
    mid, d = _meeting_without_audio(tmp_path, monkeypatch)
    _run(tmp_path, mid)
    assert json.loads((d / "speakers.json").read_text())["status"] == "no-audio"


def test_run_no_audio_over_error_writes_no_audio(tmp_path, monkeypatch):
    import json
    mid, d = _meeting_without_audio(tmp_path, monkeypatch, {"status": "error", "error": "x"})
    _run(tmp_path, mid)
    assert json.loads((d / "speakers.json").read_text())["status"] == "no-audio"


def test_run_no_audio_over_broken_json_writes_no_audio(tmp_path, monkeypatch):
    import json
    mid, d = _meeting_without_audio(tmp_path, monkeypatch)
    (d / "speakers.json").write_text("{깨짐", encoding="utf-8")
    _run(tmp_path, mid)
    assert json.loads((d / "speakers.json").read_text())["status"] == "no-audio"


# ── 합친 회의록(이슈 #20811) ────────────────────────────────────────────────

def cl(cid, turns, emb=(1.0, 0.0), name=None, registered=False, suspect=False, minutes=None, **more):
    mins = minutes if minutes is not None else round(sum(e - s for s, e in turns) / 60, 1)
    out = {"cid": cid, "minutes": mins, "name": name, "registered": registered, "score": 0.5,
           "suspect_merge": suspect, "emb": list(emb), "clips": [], "quotes": [], "turns": [list(t) for t in turns]}
    out.update(more)
    return out


def named(cid, name, turns, **more):
    return cl(cid, turns, name=name, registered=True, **more)


def part(mid, offset, *clusters, status="ok"):
    return {"mid": mid, "offset": offset, "speakers": {"status": status, "clusters": list(clusters)}}


def _tone(path, seconds, rate, channels):
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate={rate}:duration={seconds}",
                    "-ac", str(channels), str(path)], check=True, capture_output=True)


def test_join_wav_lays_each_sound_at_its_own_place(tmp_path):
    import soundfile as sf
    _tone(tmp_path / "a.wav", 3.4, 44100, 1)
    _tone(tmp_path / "b.wav", 2.2, 48000, 2)
    out = tmp_path / "joined.wav"
    assert idf.join_wav([str(tmp_path / "a.wav"), str(tmp_path / "b.wav")], [4, 3], str(out)) is True
    audio, sr = sf.read(str(out))
    assert sr == 16000 and audio.ndim == 1 and len(audio) == 7 * sr
    assert np.abs(audio[int(3.5 * sr):int(3.98 * sr)]).max() < 1e-3         # 앞 녹음의 남는 자리는 조용하다
    assert np.abs(audio[int(4.0 * sr):int(4.1 * sr)]).max() > 0.01          # 둘째 소리는 4.0초에서 시작한다


def test_join_wav_leaves_nothing_behind_when_a_source_is_broken(tmp_path):
    d = tmp_path / "join"          # tmp_path 에는 conftest 의 상태 파일이 있다
    d.mkdir()
    _tone(d / "a.wav", 1, 16000, 1)
    (d / "b.wav").write_bytes(b"not audio")
    out = d / "joined.wav"
    assert idf.join_wav([str(d / "a.wav"), str(d / "b.wav")], [1, 1], str(out)) is False
    assert sorted(os.listdir(d)) == ["a.wav", "b.wav"]


def test_a_name_given_in_a_part_lands_on_the_voice_that_talks_at_that_time():
    merged = [cl(0, turns=[[0, 100], [900, 1000]]), cl(1, turns=[[100, 200]])]
    parts = [part("a", 0, named(0, "김하늘", [[0, 100]])), part("b", 865, named(3, "김하늘", [[35, 135]]))]
    assert idf.inherit_names(merged, parts) == []
    assert merged[0]["name"] == "김하늘" and merged[0]["from"] == [["a", 0], ["b", 3]]
    assert merged[0]["registered"] is False and merged[1]["name"] is None


def test_a_name_that_only_matched_by_itself_is_not_inherited():
    merged = [cl(0, turns=[[0, 100]])]
    assert idf.inherit_names(merged, [part("a", 0, cl(0, turns=[[0, 100]], name="김하늘"))]) == []
    assert merged[0]["name"] is None and "from" not in merged[0]


def test_a_name_whose_talk_is_mostly_elsewhere_is_reported_not_guessed():
    merged = [cl(0, turns=[[0, 40]]), cl(1, turns=[[200, 300]])]
    assert idf.inherit_names(merged, [part("a", 0, named(0, "김하늘", [[0, 100]]))]) == ["김하늘"]
    assert merged[0]["name"] is None and merged[1]["name"] is None


def test_two_names_on_one_voice_keeps_the_longer_and_reports_the_other():
    merged = [cl(0, turns=[[0, 300]])]
    parts = [part("a", 0, named(0, "박서준", [[0, 50]])), part("b", 100, named(1, "김하늘", [[0, 200]]))]
    assert idf.inherit_names(merged, parts) == ["박서준"]
    assert merged[0]["name"] == "김하늘" and merged[0]["from"] == [["b", 1]]


def test_a_suspect_cluster_gets_no_name():
    merged = [cl(0, turns=[[0, 100]], suspect=True)]
    assert idf.inherit_names(merged, [part("a", 0, named(0, "김하늘", [[0, 100]]))]) == ["김하늘"]
    assert merged[0]["name"] is None and "from" not in merged[0]


def test_a_name_carried_from_the_old_joined_file_wins_over_an_inherited_one(tmp_path):
    out = tmp_path / "speakers.json"
    out.write_text(json.dumps({"status": "ok", "clusters": [named(0, "박서준", [[0, 100]])]}), encoding="utf-8")
    merged = [cl(0, turns=[[0, 100]], name="김하늘", **{"from": [["a", 0]]})]
    idf.write_speakers(str(out), merged, parts=["a", "b"], orphans=["이도윤"])
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["parts"] == ["a", "b"] and saved["orphaned_manual"] == ["이도윤"]
    assert saved["clusters"][0]["name"] == "박서준" and saved["clusters"][0]["registered"] is True
    assert "from" not in saved["clusters"][0]


def test_merge_parts_puts_the_same_name_together_even_inside_one_recording():
    got = idf.merge_parts([
        part("a", 0, named(0, "김하늘", [[0, 60]], emb=(1.0, 0.0)), named(1, "김하늘", [[60, 120]], emb=(0.0, 1.0))),
        part("b", 600, named(2, "김하늘", [[0, 60]], emb=(1.0, 0.0), quotes=[[10, "네"]]))])
    assert len(got) == 1
    one = got[0]
    assert one["cid"] == 0 and one["name"] == "김하늘" and one["registered"] is False and one["minutes"] == 3.0
    assert one["from"] == [["a", 0], ["a", 1], ["b", 2]]
    assert one["turns"] == [[0, 60], [60, 120], [600, 660]] and one["quotes"] == [[610, "네"]]
    assert one["emb"] == pytest.approx([2 / 3, 1 / 3], abs=1e-4)          # 분으로 무게를 둔 평균


def test_merge_parts_pairs_unnamed_voices_one_to_one_from_the_closest():
    got = idf.merge_parts([
        part("a", 0, cl(0, [[0, 100]], emb=(1.0, 0.0)), cl(1, [[100, 160]], emb=(0.98, 0.2))),
        part("b", 600, cl(5, [[0, 30]], emb=(1.0, 0.01)))])
    assert [[tuple(t) for t in c["turns"]] for c in got] == [[(0, 100), (600, 630)], [(100, 160)]]
    assert [c["cid"] for c in got] == [0, 1] and all(c["name"] is None and "from" not in c for c in got)


def test_merge_parts_keeps_two_voices_of_one_recording_and_far_voices_apart():
    got = idf.merge_parts([part("a", 0, cl(0, [[0, 100]]), cl(1, [[100, 200]])),
                           part("b", 600, cl(0, [[0, 100]], emb=(0.0, 1.0)))])
    assert len(got) == 3


def test_merge_parts_never_joins_two_different_names():
    got = idf.merge_parts([part("a", 0, named(0, "김하늘", [[0, 100]])), part("b", 600, named(0, "박서준", [[0, 90]]))])
    assert [c["name"] for c in got] == ["김하늘", "박서준"]


def test_merge_parts_gives_the_name_to_the_close_unnamed_voice_and_takes_its_clips_away():
    got = idf.merge_parts([part("a", 0, named(0, "김하늘", [[0, 100]])),
                           part("b", 600, cl(0, [[0, 100]], emb=(0.99, 0.05), clips=["spkclip0_0.wav"]))])
    assert len(got) == 1 and got[0]["name"] == "김하늘" and got[0]["from"] == [["a", 0]] and got[0]["clips"] == []


def test_merge_parts_is_suspect_if_any_is_but_never_hides_a_name():
    both = idf.merge_parts([part("a", 0, cl(0, [[0, 100]], suspect=True)), part("b", 600, cl(0, [[0, 100]]))])
    assert len(both) == 1 and both[0]["suspect_merge"] is True
    kept = idf.merge_parts([part("a", 0, named(0, "김하늘", [[0, 100]])), part("b", 600, cl(0, [[0, 100]], suspect=True))])
    assert [(c["name"], c["suspect_merge"]) for c in kept] == [("김하늘", False), (None, True)]


def test_merge_parts_skips_recordings_without_a_result():
    assert idf.merge_parts([part("a", 0, status="no-audio"), {"mid": "b", "offset": 5, "speakers": None}]) == []


# `run` 이 합친 회의록에서 가는 길
A, B, J = "20261229-130900-a", "20261229-150000-b", "20261229-130900-join"


def _joined(tmp_path, monkeypatch, a_clusters=(), b_clusters=(), sound=True):
    md, audio = tmp_path / "meetings", tmp_path / "inbox"
    audio.mkdir()
    for mid, orig, clusters in ((A, "첫녹음.wav", a_clusters), (B, "둘째녹음.wav", b_clusters)):
        (md / mid).mkdir(parents=True)
        (md / mid / "meta.json").write_text(json.dumps({"title": "주간회의", "orig_name": orig}), encoding="utf-8")
        if clusters:
            (md / mid / "speakers.json").write_text(json.dumps({"status": "ok", "clusters": list(clusters)}),
                                                    encoding="utf-8")
        if sound:
            _tone(audio / orig, 20, 16000, 1)
    (md / J).mkdir()
    (md / J / "meta.json").write_text(json.dumps({"title": "주간회의", "source": "join", "orig_name": ""}), encoding="utf-8")
    (md / J / "raw.txt").write_text("00:00\n가\n", encoding="utf-8")
    (md / J / "join.json").write_text(json.dumps(
        {"v": 1, "at": 1, "undone": False, "into": "",
         "parts": [{"mid": A, "at": 0, "offset": 0, "length": 20}, {"mid": B, "at": 30, "offset": 20, "length": 20}]}),
        encoding="utf-8")
    monkeypatch.setattr(idf.audiofind, "AUDIO_DIRS", [str(audio)])
    monkeypatch.setattr(idf.audiofind, "REC_FOLDERS", [])
    monkeypatch.setattr(idf, "GALLERY_PATH", str(tmp_path / "gallery.json"))
    monkeypatch.setattr(idf, "MATCH_LOG", str(tmp_path / "match.jsonl"))
    return md


def _run_joined(tmp_path, md):
    idf.run(J, meetings_dir=str(md), cache_dir=str(tmp_path / "cache"))
    return json.loads((md / J / "speakers.json").read_text(encoding="utf-8"))


def _one_voice(monkeypatch):
    """식별 모델 대신 — 이은 소리 전체를 한 사람이 내리 말한 것으로 친다."""
    from spk import diarize as dz, pilot
    monkeypatch.setattr(pilot, "load_encoder", lambda: None)
    monkeypatch.setattr(pilot, "embed_clip", lambda enc, audio, sr, st, en: np.array([1.0, 0.0]))
    monkeypatch.setattr(dz, "speech_regions", lambda audio, sr: [(0.0, len(audio) / sr)])
    monkeypatch.setattr(dz, "windows_from_regions", lambda regions: [(float(i), float(i + 1)) for i in range(int(regions[0][1]))])
    monkeypatch.setattr(dz, "cluster_embeddings", lambda embs: [0] * len(embs))


def test_run_identifies_the_joined_sound_and_inherits_names(tmp_path, monkeypatch):
    md = _joined(tmp_path, monkeypatch, a_clusters=[named(0, "김하늘", [[0, 20]])])
    _one_voice(monkeypatch)
    sp = _run_joined(tmp_path, md)
    assert sp["status"] == "ok" and sp["parts"] == [A, B]
    one = sp["clusters"][0]
    assert one["name"] == "김하늘" and one["from"] == [[A, 0]] and one["registered"] is False
    assert one["turns"] == [[0.0, 40.0]] and one["clips"] == []
    assert (tmp_path / "cache" / f"{J}.wav").exists()
    assert [f for f in os.listdir(md / J) if f.startswith("spkclip")] == []       # 이름이 붙었으면 조각을 남기지 않는다


def test_run_without_all_sounds_merges_the_part_results_and_copies_clips(tmp_path, monkeypatch):
    md = _joined(tmp_path, monkeypatch, sound=False,
                 a_clusters=[cl(4, [[0, 10]], clips=["spkclip4_0.wav"])],
                 b_clusters=[named(0, "김하늘", [[0, 5]], emb=(0.0, 1.0))])
    (md / A / "spkclip4_0.wav").write_bytes(b"clip")
    (md / J / "spkclip9_0.wav").write_bytes(b"stale")
    sp = _run_joined(tmp_path, md)
    assert sp["parts"] == [A, B] and [c["name"] for c in sp["clusters"]] == [None, "김하늘"]
    assert sp["clusters"][0]["clips"] == ["spkclip0_0.wav"] and sp["clusters"][1]["turns"] == [[20, 25]]
    assert sorted(f for f in os.listdir(md / J) if f.startswith("spkclip")) == ["spkclip0_0.wav"]
    assert (md / J / "spkclip0_0.wav").read_bytes() == b"clip" and (md / A / "spkclip4_0.wav").exists()


def test_run_falls_back_to_the_part_results_when_the_sounds_cannot_be_joined(tmp_path, monkeypatch):
    md = _joined(tmp_path, monkeypatch, a_clusters=[named(0, "김하늘", [[0, 10]])])
    monkeypatch.setattr(idf, "join_wav", lambda *a: False)
    assert [c["name"] for c in _run_joined(tmp_path, md)["clusters"]] == ["김하늘"]


@pytest.mark.parametrize("made, kept", [([A, B], True), ([A], False)])
def test_run_keeps_the_joined_result_without_sound_only_while_the_parts_are_the_same(tmp_path, monkeypatch, made, kept):
    md = _joined(tmp_path, monkeypatch, sound=False, a_clusters=[cl(0, [[0, 10]])])
    (md / J / "speakers.json").write_text(json.dumps({"status": "ok", "parts": made, "clusters": [cl(7, [[0, 3]])]}),
                                          encoding="utf-8")
    assert (_run_joined(tmp_path, md)["clusters"][0]["cid"] == 7) is kept


def test_run_writes_no_audio_when_no_part_has_a_result(tmp_path, monkeypatch):
    md = _joined(tmp_path, monkeypatch, sound=False)
    assert _run_joined(tmp_path, md) == {"status": "no-audio"}


@pytest.mark.parametrize("made, kept", [([A], True), ([B], False)])
def test_run_does_not_wipe_old_names_when_no_part_has_a_result_and_earlier_places_stand(tmp_path, monkeypatch, made, kept):
    """「하나로 받기」로 온 나뉜 것에는 식별 결과가 없다 — 소리가 지워진 뒤 녹음을 뒤에 더해도 옛 이름을 no-audio 로 덮지 않는다."""
    md = _joined(tmp_path, monkeypatch, sound=False)
    old = {"status": "ok", "parts": made, "clusters": [named(0, "김하늘", [[0, 3]])]}
    (md / J / "speakers.json").write_text(json.dumps(old), encoding="utf-8")
    assert (_run_joined(tmp_path, md) == old) is kept


# ── 합친 회의록에서 처음 단 이름이, 그 회의록이 다른 합친 회의록에 들어간 뒤에도 남는다 ────────────

K = "20261229-150500-join"


def _absorbed(md, clusters, into=J, part=B):
    """합친 회의록 `K`(B 앞 5초가 빈 녹음 하나 + B)가 `J` 에 들어간 것 — `K` 의 시계에서 B 는 0초부터다."""
    (md / K).mkdir()
    (md / K / "join.json").write_text(json.dumps(
        {"v": 1, "at": 1, "undone": False, "into": into,
         "parts": [{"mid": part, "at": 30, "offset": 0, "length": 20}]}), encoding="utf-8")
    (md / K / "speakers.json").write_text(json.dumps({"status": "ok", "clusters": clusters}), encoding="utf-8")


@pytest.mark.parametrize("sound", [True, False])
def test_a_name_first_given_on_an_absorbed_joined_meeting_is_kept(tmp_path, monkeypatch, sound):
    md = _joined(tmp_path, monkeypatch, sound=sound, a_clusters=[cl(0, [[0, 10]])],
                 b_clusters=[cl(0, [[0, 15]], emb=(0.0, 1.0))])
    _absorbed(md, [named(3, "김하늘", [[0, 15]], emb=(0.0, 1.0)), cl(4, [[15, 20]], name="박서준", **{"from": [[B, 9]]})])
    if sound:
        _one_voice(monkeypatch)
    sp = _run_joined(tmp_path, md)
    one = next(c for c in sp["clusters"] if c["name"] == "김하늘")
    assert one["from"] == [[K, 3]] and one["registered"] is False
    if not sound:       # B 의 목소리(K 의 0초)는 이은 자리 20초에 선다
        assert one["turns"] == [[20, 35]] and len(sp["clusters"]) == 2


def test_a_name_on_an_absorbed_joined_meeting_survives_parts_without_a_result(tmp_path, monkeypatch):
    md = _joined(tmp_path, monkeypatch, sound=False)        # 「하나로 받기」로 온 것은 나뉜 것에 식별 결과가 없다
    _absorbed(md, [named(3, "김하늘", [[0, 15]])])
    sp = _run_joined(tmp_path, md)
    assert sp["status"] == "ok" and [(c["name"], c["turns"], c["from"]) for c in sp["clusters"]] == [
        ("김하늘", [[20, 35]], [[K, 3]])]


def test_a_name_on_an_absorbed_one_does_not_overwrite_an_inherited_name(tmp_path, monkeypatch):
    md = _joined(tmp_path, monkeypatch, sound=False, a_clusters=[named(0, "박서준", [[0, 15]])])
    _absorbed(md, [named(3, "김하늘", [[0, 15]])], part=A)          # 같은 말에 다른 이름을 처음 달았다
    assert sorted(c["name"] for c in _run_joined(tmp_path, md)["clusters"]) == ["김하늘", "박서준"]


def test_an_undone_or_elsewhere_joined_meeting_gives_no_name(tmp_path, monkeypatch):
    md = _joined(tmp_path, monkeypatch, sound=False, a_clusters=[cl(0, [[0, 10]])])
    _absorbed(md, [named(3, "김하늘", [[0, 15]])], into="")
    assert [c["name"] for c in _run_joined(tmp_path, md)["clusters"]] == [None]


# ── 앞 녹음에 결과가 없는 합친 회의록에 결과 있는 녹음을 더할 때 ──────────
C = "20261229-170000-c"


def _add_third(md, *clusters):
    """결과가 있는 셋째 녹음을 뒤에 더한다(40초부터)."""
    (md / C).mkdir()
    (md / C / "meta.json").write_text(json.dumps({"title": "주간회의", "orig_name": "셋째녹음.wav"}), encoding="utf-8")
    (md / C / "speakers.json").write_text(json.dumps({"status": "ok", "clusters": list(clusters)}), encoding="utf-8")
    rec = json.loads((md / J / "join.json").read_text(encoding="utf-8"))
    rec["parts"].append({"mid": C, "at": 60, "offset": 40, "length": 20})
    (md / J / "join.json").write_text(json.dumps(rec), encoding="utf-8")


def _old_result(md, *clusters):
    (md / J / "speakers.json").write_text(json.dumps({"status": "ok", "parts": [A, B], "clusters": list(clusters)}),
                                          encoding="utf-8")


def test_adding_a_result_keeps_the_earlier_voices_names_and_clips_of_the_old_joined_result(tmp_path, monkeypatch):
    md = _joined(tmp_path, monkeypatch, sound=False)          # 「하나로 받기」 — 앞 두 녹음에는 speakers.json 이 없다
    _old_result(md, named(0, "김하늘", [[0, 20]], gallery_emb=[0.9, 0.1]),
                cl(1, [[20, 30]], emb=(0.0, 1.0), clips=["spkclip1_0.wav"], quotes=[[25, "네"]]))
    (md / J / "spkclip1_0.wav").write_bytes(b"old voice")
    _add_third(md, cl(0, [[0, 15]], emb=(-1.0, 0.0), clips=["spkclip0_0.wav"]),
               named(1, "김하늘", [[15, 20]]))
    (md / C / "spkclip0_0.wav").write_bytes(b"new voice")
    sp = _run_joined(tmp_path, md)
    assert sp["parts"] == [A, B, C] and "orphaned_manual" not in sp
    by_turns = {tuple(map(tuple, c["turns"])): c for c in sp["clusters"]}
    kim, old, new = by_turns[((0, 20), (55, 60))], by_turns[((20, 30),)], by_turns[((40, 55),)]
    assert kim["name"] == "김하늘" and kim["registered"] is True and kim["gallery_emb"] == [0.9, 0.1]
    assert "from" not in kim          # 그 몫의 주인은 이 회의록이다
    assert old["name"] is None and old["quotes"] == [[25, "네"]] and "from" not in old
    assert (md / J / old["clips"][0]).read_bytes() == b"old voice"
    assert (md / J / new["clips"][0]).read_bytes() == b"new voice"
    assert sorted(f for f in os.listdir(md / J) if f.startswith("spkclip")) == sorted(old["clips"] + new["clips"])


def test_the_old_joined_result_does_not_count_a_part_that_has_its_own(tmp_path, monkeypatch):
    md = _joined(tmp_path, monkeypatch, sound=False, a_clusters=[cl(0, [[0, 10]])])          # 둘째만 결과가 없다
    _old_result(md, cl(0, [[0, 10], [15, 30]], quotes=[[5, "앞"], [25, "뒤"]]),
                cl(1, [[10, 15]], emb=(0.0, -1.0)),
                named(2, "이도윤", [[15, 18]], emb=(0.0, 1.0)))
    _add_third(md, cl(0, [[0, 10]], emb=(-1.0, 0.0)))
    sp = _run_joined(tmp_path, md)
    spans = sorted(tuple(t) for c in sp["clusters"] for t in c["turns"])
    assert spans == [(0, 10), (20, 30), (40, 50)]       # 첫 녹음은 제 결과만, 옛 결과에서는 둘째 녹음 구간만
    one = next(c for c in sp["clusters"] if [0, 10] in c["turns"])
    assert one["turns"] == [[0, 10], [20, 30]] and one["minutes"] == 0.4 and one["quotes"] == [[25, "뒤"]]
    lee = next(c for c in sp["clusters"] if c["name"] == "이도윤")          # 손으로 단 이름은 구간이 비어도 남는다
    assert lee["registered"] is True and lee["turns"] == [] and len(sp["clusters"]) == 3


def test_a_name_the_owner_fixed_is_not_carried_under_the_old_one(tmp_path, monkeypatch):
    """옛 합친 결과가 이어받은 이름은 주인(`from`)의 지금 이름으로 싣는다."""
    md = _joined(tmp_path, monkeypatch, sound=False, a_clusters=[named(0, "이도윤", [[0, 10]])])
    _old_result(md, cl(0, [[0, 10], [20, 30]], name="김하늘", **{"from": [[A, 0]]}))
    _add_third(md, cl(0, [[0, 15]], emb=(-1.0, 0.0)))
    sp = _run_joined(tmp_path, md)
    assert [(c["name"], c["turns"]) for c in sp["clusters"] if c["name"]] == [("이도윤", [[0, 10], [20, 30]])]


def test_an_owner_numbered_anew_does_not_swap_the_names(tmp_path, monkeypatch):
    """주인을 다시 식별해 번호가 뒤바뀌었다 — 번호가 같아도 목소리가 다르면 그 이름을 쓰지 않는다."""
    md = _joined(tmp_path, monkeypatch, sound=False, a_clusters=[
        named(0, "박서준", [[10, 20]], emb=(0.0, 1.0)), named(1, "김하늘", [[0, 10]])])
    _old_result(md, cl(0, [[0, 10], [20, 30]], name="김하늘", **{"from": [[A, 0]]}),
                cl(1, [[10, 20], [30, 40]], emb=(0.0, 1.0), name="박서준", **{"from": [[A, 1]]}))
    _add_third(md, cl(0, [[0, 15]], emb=(-1.0, 0.0)))
    sp = _run_joined(tmp_path, md)
    assert {c["name"]: c["turns"] for c in sp["clusters"] if c["name"]} == {
        "김하늘": [[0, 10], [20, 30]], "박서준": [[10, 20], [30, 40]]}


def test_a_cluster_that_ends_up_named_keeps_no_listening_clips(tmp_path):
    out = tmp_path / "speakers.json"
    out.write_text(json.dumps({"status": "ok", "clusters": [named(0, "박서준", [[0, 100]])]}), encoding="utf-8")
    (tmp_path / "spkclip3_0.wav").write_bytes(b"clip")
    fresh = [cl(3, [[0, 100]], clips=["spkclip3_0.wav"])]
    idf.write_speakers(str(out), fresh)
    assert json.loads(out.read_text(encoding="utf-8"))["clusters"][0]["clips"] == []
    assert not (tmp_path / "spkclip3_0.wav").exists()


def test_join_wav_says_why_it_failed(tmp_path, capsys):
    (tmp_path / "b.wav").write_bytes(b"not audio")
    assert idf.join_wav([str(tmp_path / "b.wav")], [1], str(tmp_path / "out.wav")) is False
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1 and "b.wav" in out[0]


def test_merge_parts_keeps_two_hand_given_shares_of_the_old_result_apart():
    """옛 결과에서 두 화자에 같은 이름을 달았으면 갤러리 몫이 둘이다 — 한 묶음으로 만들면 하나를 다시 못 뺀다."""
    old = {**part("j", 0, named(0, "김하늘", [[0, 10]], gallery_emb=[1.0, 0.0]),
                  named(1, "김하늘", [[10, 20]], emb=(0.0, 1.0), gallery_emb=[0.0, 1.0])), "own": True}
    got = idf.merge_parts([old])
    assert [(c["registered"], c["gallery_emb"]) for c in got] == [(True, [1.0, 0.0]), (True, [0.0, 1.0])]
