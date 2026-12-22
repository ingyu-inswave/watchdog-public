import contextlib
import json
import os
import subprocess

import numpy as np
import pytest

from spk import identify as idf


def test_resolve_audio_strips_prefix_and_original(tmp_path):
    (tmp_path / "음성 260810_140209_회의.m4a").write_bytes(b"x")
    p = idf.resolve_audio("음성 260810_140209_회의_original.txt", "", [str(tmp_path)])
    assert p and p.endswith("음성 260810_140209_회의.m4a")


def test_resolve_audio_falls_back_to_title(tmp_path):
    (tmp_path / "260810_162115_본부장.wav").write_bytes(b"x")
    p = idf.resolve_audio("", "260810_162115_본부장", [str(tmp_path)])
    assert p and p.endswith("260810_162115_본부장.wav")


def test_resolve_audio_prefers_the_file_name_over_the_title(tmp_path):
    """앱 녹음의 회의명이 다른 녹음의 파일명과 같아도 제 소리를 찾는다(이슈 #20594) — 틀리면 화자가 뒤바뀐다."""
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "회의.m4a").write_bytes(b"x")
    (b / "회의_ab12cd34.m4a").write_bytes(b"x")
    p = idf.resolve_audio("회의_ab12cd34.m4a", "회의", [str(a), str(b)])
    assert p == str(b / "회의_ab12cd34.m4a")


@pytest.mark.parametrize("source, found", [("app", False), ("audio", True)])
def test_run_does_not_take_audio_by_an_app_title(tmp_path, monkeypatch, source, found):
    """앱 녹음의 제목은 자유라 남의 파일 이름과 같을 수 있다. 다른 글의 제목은 지금처럼 열쇠다."""
    (tmp_path / "주간회의.m4a").write_bytes(b"other")
    d = tmp_path / "meetings" / "m1"
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"title": "주간회의", "orig_name": "회의_ab12cd34.m4a", "source": source}))
    monkeypatch.setattr(idf, "AUDIO_DIRS", [str(tmp_path)])
    monkeypatch.setattr(idf, "REC_FOLDERS", [])
    used = []

    def ffmpeg(argv, **kw):
        used.append(argv[argv.index("-i") + 1])
        raise InterruptedError
    monkeypatch.setattr(subprocess, "run", ffmpeg)
    with contextlib.suppress(InterruptedError):
        idf.run("m1", str(tmp_path / "meetings"), str(tmp_path / "cache"))
    assert used == ([str(tmp_path / "주간회의.m4a")] if found else [])
    assert (d / "speakers.json").exists() is not found


def test_resolve_audio_none_when_missing(tmp_path):
    assert idf.resolve_audio("없는파일.txt", "없는회의", [str(tmp_path)]) is None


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


def test_stem_strips_pull_mark():
    assert idf._stem("음성 260810_140209_회의 ✅.m4a") == "260810_140209_회의"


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

def test_stem_keeps_call_prefix():
    """접두 비대칭은 폴더 간 SEEN 충돌을 막는 안전장치다 — `통화 ` 를 떼면
    두 폴더의 동시각 녹음이 같은 키가 돼 한쪽이 영영 처리되지 않는다."""
    assert idf._stem("음성 260820_160026_문의.m4a") == "260820_160026_문의"
    assert idf._stem("통화 A_260820_160026_문의.m4a") == "통화 A_260820_160026_문의"
    assert idf._stem("통화 A_260820_160026_문의.m4a") != \
        idf._stem("음성 A_260820_160026_문의.m4a")


# ── 받는 폴더는 meetings 플러그인 절에서(이슈 #1051·#20518) ───────────────────────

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


def test_rec_folders_from_section(tmp_path):
    """site.toml `[plugins.meetings] rec_folders` 목록을 읽고 `~` 를 편다. 비면 빈 목록이다."""
    code = "from spk import identify; print(identify.REC_FOLDERS)"
    site = '[plugins.meetings]\nrec_folders = ["~/phone-rec/voice", "/srv/rec/call"]\n'
    assert _spk_child(tmp_path, site, code) == f"['{tmp_path}/phone-rec/voice', '/srv/rec/call']"
    assert _spk_child(tmp_path, "", code) == "[]"


def test_rec_folders_single_string_is_one_item_list(tmp_path):
    code = "from spk import identify; print(identify.REC_FOLDERS)"
    assert _spk_child(tmp_path, '[plugins.meetings]\nrec_folders = "~/phone-rec/voice"\n', code) \
        == f"['{tmp_path}/phone-rec/voice']"


def test_rec_folders_env_overrides_section(tmp_path):
    """env `SPK_REC_FOLDERS`(`:` 구분)가 site 설정을 이긴다. 빈 조각은 버린다."""
    code = "from spk import identify; print(identify.REC_FOLDERS)"
    site = '[plugins.meetings]\nrec_folders = ["/srv/rec/voice"]\n'
    assert _spk_child(tmp_path, site, code, SPK_REC_FOLDERS="/a/b::/c/d:") == "['/a/b', '/c/d']"


def test_rec_folders_odd_values_do_not_break_import(tmp_path):
    """숫자 같은 이상한 값은 빈 목록 — 잘못 적은 값이 수거기 전체(import)를 세우면 안 된다."""
    code = "from spk import identify; print(identify.REC_FOLDERS)"
    assert _spk_child(tmp_path, "[plugins.meetings]\nrec_folders = 7\n", code) == "[]"
    assert _spk_child(tmp_path, '[plugins.meetings]\nrec_folders = [1, "", "/ok"]\n', code) == "['/ok']"


def test_resolve_audio_default_dirs_include_rec_folders(tmp_path, monkeypatch):
    """기본 폴더는 inbox 둘 + 받는 폴더다 — 원본이 받는 폴더에만 남은 회의도 재정리가 찾는다.
    ✅ 붙은 사본도 `_stem` 이 마크를 벗겨 찾는다. 부를 때 읽으므로 시험이 갈아 끼운다."""
    rec = tmp_path / "voice"
    rec.mkdir()
    (rec / "음성 260810_140209_회의 ✅.m4a").write_bytes(b"x")
    monkeypatch.setattr(idf, "AUDIO_DIRS", [str(tmp_path / "없는 inbox")])
    monkeypatch.setattr(idf, "REC_FOLDERS", [])
    assert idf.resolve_audio("음성 260810_140209_회의_original.txt", "") is None
    monkeypatch.setattr(idf, "REC_FOLDERS", [str(rec)])
    p = idf.resolve_audio("음성 260810_140209_회의_original.txt", "")
    assert p == str(rec / "음성 260810_140209_회의 ✅.m4a")


def test_resolve_audio_prefers_inbox_over_rec_folder(tmp_path, monkeypatch):
    inbox, rec = tmp_path / "inbox", tmp_path / "voice"
    inbox.mkdir()
    rec.mkdir()
    (inbox / "음성 회의.m4a").write_bytes(b"x")
    (rec / "음성 회의 ✅.m4a").write_bytes(b"x")
    monkeypatch.setattr(idf, "AUDIO_DIRS", [str(inbox)])
    monkeypatch.setattr(idf, "REC_FOLDERS", [str(rec)])
    assert idf.resolve_audio("음성 회의.txt", "") == str(inbox / "음성 회의.m4a")


def test_ssh_pull_path_is_gone():
    """ssh·scp 로 폰에 닿던 길은 걷었다(이슈 #20518) — 되살아나면 폰 주소 설정이 다시 필요해진다."""
    for gone in ("pull_phone_audio", "mark_phone_file", "PHONE_SSH", "PHONE_PORT", "PHONE_REC_DIRS"):
        assert not hasattr(idf, gone), gone


# --- 이슈 #1946: 원본이 보존 기간으로 지워진 뒤 재정리가 와도 화자 정보를 덮지 않는다 ---

def _meeting_without_audio(tmp_path, monkeypatch, speakers=None):
    import json
    monkeypatch.setattr(idf, "AUDIO_DIRS", [str(tmp_path / "inbox")])
    monkeypatch.setattr(idf, "REC_FOLDERS", [])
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
