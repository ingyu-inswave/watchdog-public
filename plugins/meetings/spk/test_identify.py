import os

import numpy as np

from spk import identify as idf


def test_resolve_audio_strips_prefix_and_original(tmp_path):
    (tmp_path / "음성 260810_140209_회의.m4a").write_bytes(b"x")
    p = idf.resolve_audio("음성 260810_140209_회의_original.txt", "", [str(tmp_path)])
    assert p and p.endswith("음성 260810_140209_회의.m4a")


def test_resolve_audio_falls_back_to_title(tmp_path):
    (tmp_path / "260810_162115_본부장.wav").write_bytes(b"x")
    p = idf.resolve_audio("", "260810_162115_본부장", [str(tmp_path)])
    assert p and p.endswith("260810_162115_본부장.wav")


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


class _FakeRun:
    """subprocess.run 대역 — 호출 기록 + 시나리오 응답."""
    def __init__(self, ls_out="", ls_rc=0, scp_rc=0, on_scp=None):
        self.calls = []
        self.ls_out, self.ls_rc, self.scp_rc, self.on_scp = ls_out, ls_rc, scp_rc, on_scp

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        class R: pass
        r = R()
        if cmd[0] == "ssh":
            r.returncode, r.stdout = self.ls_rc, self.ls_out
        else:
            if self.on_scp:
                self.on_scp(cmd)
            r.returncode, r.stdout = self.scp_rc, ""
        return r


def test_pull_phone_audio_matches_stem(tmp_path):
    def make_file(cmd):
        open(cmd[-1], "wb").write(b"x")
    fake = _FakeRun(ls_out="음성 260810_165844_회의.m4a\n다른파일.txt\n", on_scp=make_file)
    p = idf.pull_phone_audio("음성 260810_165844_회의_original.txt", "",
                             dest_dir=str(tmp_path), runner=fake)
    assert p and p.endswith("음성 260810_165844_회의.m4a")
    assert fake.calls[0][0] == "ssh" and fake.calls[1][0] == "scp"


def test_pull_phone_audio_no_match_returns_none(tmp_path):
    fake = _FakeRun(ls_out="음성 다른회의.m4a\n")
    assert idf.pull_phone_audio("없는회의.txt", "", dest_dir=str(tmp_path),
                                runner=fake) is None
    # 폴더를 전부(음성 녹음 + 통화 녹음) 훑되 scp 는 시도하지 않는다
    assert [c[0] for c in fake.calls] == ["ssh"] * len(idf.PHONE_REC_DIRS)


def test_pull_phone_audio_ssh_fail_returns_none(tmp_path):
    fake = _FakeRun(ls_rc=255)
    assert idf.pull_phone_audio("음성 회의.txt", "", dest_dir=str(tmp_path),
                                runner=fake) is None


def test_pull_phone_audio_scp_fail_returns_none(tmp_path):
    fake = _FakeRun(ls_out="음성 회의.m4a\n", scp_rc=1)
    assert idf.pull_phone_audio("음성 회의_original.txt", "",
                                dest_dir=str(tmp_path), runner=fake) is None


def test_pull_scp_path_is_unquoted(tmp_path):
    """OpenSSH 9+ scp(SFTP 모드)는 따옴표를 경로 문자로 취급 — 원격 경로에
    쿼팅이 섞이면 실회의 pull 이 No such file 로 죽는다(2026-08-10 실측)."""
    def make_file(cmd):
        open(cmd[-1], "wb").write(b"x")
    fake = _FakeRun(ls_out="음성 회의 이름.m4a\n", on_scp=make_file)
    idf.pull_phone_audio("음성 회의 이름_original.txt", "",
                         dest_dir=str(tmp_path), runner=fake)
    remote = fake.calls[1][-2]
    assert "'" not in remote and '"' not in remote
    assert remote.endswith("음성 회의 이름.m4a")


def test_stem_strips_pull_mark():
    assert idf._stem("음성 260810_140209_회의 ✅.m4a") == "260810_140209_회의"


def test_pull_marks_phone_file_after_scp(tmp_path):
    def make_file(cmd):
        open(cmd[-1], "wb").write(b"x")
    fake = _FakeRun(ls_out="음성 회의.m4a\n", on_scp=make_file)
    p = idf.pull_phone_audio("음성 회의_original.txt", "",
                             dest_dir=str(tmp_path), runner=fake)
    assert p is not None
    mv = fake.calls[2]
    assert mv[0] == "ssh" and "mv " in mv[-1] and "✅" in mv[-1]


def test_pull_skips_mark_when_already_marked(tmp_path):
    def make_file(cmd):
        open(cmd[-1], "wb").write(b"x")
    fake = _FakeRun(ls_out="음성 회의 ✅.m4a\n", on_scp=make_file)
    p = idf.pull_phone_audio("음성 회의_original.txt", "",
                             dest_dir=str(tmp_path), runner=fake)
    assert p is not None
    assert len(fake.calls) == 2      # ls + scp 만, mv 없음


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

def test_pull_exact_name_bypasses_stem_rematch(tmp_path):
    def make_file(cmd):
        open(cmd[-1], "wb").write(b"x")
    # 원격에 ✅ 붙은 동명 파일이 먼저 오지만, exact 지정이면 그것을 집지 않는다
    fake = _FakeRun(ls_out="음성 회의 ✅.m4a\n음성 회의_original.m4a\n", on_scp=make_file)
    p = idf.pull_phone_audio("", "", dest_dir=str(tmp_path), runner=fake,
                             exact_name="음성 회의_original.m4a")
    assert p and p.endswith("음성 회의_original.m4a")
    assert fake.calls[0][0] == "scp"      # ls 조회 없이 바로 가져온다


def test_pull_mark_deferred(tmp_path):
    def make_file(cmd):
        open(cmd[-1], "wb").write(b"x")
    fake = _FakeRun(ls_out="음성 회의.m4a\n", on_scp=make_file)
    p = idf.pull_phone_audio("음성 회의.m4a", "", dest_dir=str(tmp_path),
                             runner=fake, mark=False)
    assert p is not None
    assert all(c[0] != "ssh" or "mv " not in c[-1] for c in fake.calls)  # 마킹 유보
    idf.mark_phone_file("음성 회의.m4a", runner=fake)
    assert "mv " in fake.calls[-1][-1] and "✅" in fake.calls[-1][-1]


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

def test_pull_searches_every_rec_dir(tmp_path):
    """이름으로 찾을 땐 통화 녹음 폴더까지 훑고, scp·마킹은 찾은 폴더로 간다."""
    calls = []

    def fake(cmd, **kw):
        calls.append(cmd)
        r = type("R", (), {"returncode": 0, "stdout": ""})()
        if cmd[0] == "ssh" and "ls " in cmd[-1]:
            if idf.PHONE_REC_DIRS[1] in cmd[-1]:
                r.stdout = "통화 장도윤 수석_260820_160026_문의.m4a\n"
            else:
                r.stdout = "음성 다른회의.m4a\n"      # 첫 폴더엔 없다
        elif cmd[0] == "scp":
            open(cmd[-1], "wb").write(b"x")
        return r

    p = idf.pull_phone_audio("통화 장도윤 수석_260820_160026_문의.m4a", "",
                             dest_dir=str(tmp_path), runner=fake)
    assert p and p.endswith("통화 장도윤 수석_260820_160026_문의.m4a")
    scp = next(c for c in calls if c[0] == "scp")
    assert idf.PHONE_REC_DIRS[1] in scp[-2]          # 통화 폴더에서 가져왔다
    mv = calls[-1]
    assert "mv " in mv[-1] and idf.PHONE_REC_DIRS[1] in mv[-1] and "✅" in mv[-1]


def test_mark_phone_file_uses_given_dir():
    """폴더를 빠뜨리면 통화 녹음을 음성 폴더에서 mv 하려다 조용히 실패해
    같은 녹음을 매 주기 다시 집는다."""
    calls = []
    idf.mark_phone_file("통화 A.m4a", runner=lambda cmd, **kw: calls.append(cmd)
                        or type("R", (), {"returncode": 0})(),
                        rec_dir="storage/shared/Recordings/Call")
    assert "Recordings/Call" in calls[0][-1]
    calls.clear()
    idf.mark_phone_file("음성 A.m4a", runner=lambda cmd, **kw: calls.append(cmd)
                        or type("R", (), {"returncode": 0})())
    assert idf.PHONE_REC_DIR in calls[0][-1]          # 기본은 음성 녹음 폴더


def test_rec_dirs_env_override(monkeypatch):
    """옛 단일 env(`SPK_PHONE_DIR`)도 계속 먹는다 — 새 이름은 `:` 구분 목록."""
    monkeypatch.setenv("SPK_PHONE_DIR", "a/b")
    monkeypatch.delenv("SPK_PHONE_DIRS", raising=False)
    assert idf._env_rec_dirs() == ["a/b"]
    monkeypatch.setenv("SPK_PHONE_DIRS", "a/b:c/d")
    assert idf._env_rec_dirs() == ["a/b", "c/d"]
    monkeypatch.setenv("SPK_PHONE_DIRS", "a/b::c/d:")   # 빈 조각은 버린다
    assert idf._env_rec_dirs() == ["a/b", "c/d"]
    monkeypatch.delenv("SPK_PHONE_DIR")
    monkeypatch.delenv("SPK_PHONE_DIRS")
    assert idf._env_rec_dirs() == idf._DEFAULT_REC_DIRS
    assert "Recordings/Call" in idf._DEFAULT_REC_DIRS[1]


def test_pull_exact_name_uses_given_rec_dir(tmp_path):
    """인제스트가 실제로 타는 경로 — exact_name + rec_dir 이면 scp 도 ✅mv 도
    **그 폴더**로 간다. 이 단언이 없으면 `src_dir = rec_dir or PHONE_REC_DIR` 을
    `PHONE_REC_DIR` 로 되돌려도 스위트가 초록이다(독립 리뷰 변이 M1 생존).
    되돌아가면 통화 녹음을 음성 폴더에서 scp 하려다 매 주기 pull 실패한다."""
    def make_file(cmd):
        open(cmd[-1], "wb").write(b"x")
    fake = _FakeRun(on_scp=make_file)
    call_dir = "storage/shared/Recordings/Call"
    name = "통화 장도윤 수석_260820_160026_문의.m4a"
    p = idf.pull_phone_audio("", "", dest_dir=str(tmp_path), runner=fake,
                             exact_name=name, rec_dir=call_dir)
    assert p is not None
    assert fake.calls[0][0] == "scp"                    # ls 조회 없이 바로
    assert fake.calls[0][-2].endswith(f"{call_dir}/{name}")
    assert "mv " in fake.calls[1][-1] and call_dir in fake.calls[1][-1]


def test_pull_search_honors_explicit_rec_dir(tmp_path):
    """폴더를 지정하면 그 폴더만 훑는다 — 지정을 무시하고 전 폴더를 도는
    변이(리뷰 M3)를 잡는다."""
    calls = []

    def fake(cmd, **kw):
        calls.append(cmd)
        r = type("R", (), {"returncode": 0, "stdout": ""})()
        if cmd[0] == "ssh":
            r.stdout = "음성 회의.m4a\n"
        else:
            open(cmd[-1], "wb").write(b"x")
        return r

    idf.pull_phone_audio("음성 회의.m4a", "", dest_dir=str(tmp_path),
                         runner=fake, rec_dir="only/here")
    ls_calls = [c for c in calls if c[0] == "ssh" and "ls " in c[-1]]
    assert len(ls_calls) == 1 and "only/here" in ls_calls[0][-1]


def test_pull_search_stops_on_ssh_failure(tmp_path):
    """폰이 꺼져 있으면(rc=255) 나머지 폴더에 ConnectTimeout 을 또 물지 않는다."""
    calls = []
    fake = lambda cmd, **kw: (calls.append(cmd),
                              type("R", (), {"returncode": 255, "stdout": ""})())[1]
    assert idf.pull_phone_audio("음성 회의.m4a", "", dest_dir=str(tmp_path),
                                runner=fake) is None
    assert len(calls) == 1      # 폴더가 둘이어도 한 번만 시도


def test_mark_phone_file_reports_failure():
    """마킹 결과를 호출자가 알 수 있어야 한다 — 무음이면 폰에 ✅ 가 안 붙은
    사실이 아무 데도 안 남는다. (재처리를 막는 건 SEEN 이지 ✅ 가 아니다.)

    반환값은 '완료 표시가 서 있는가'다 — '이번에 붙였나'로 읽으면 이미 마킹된
    파일이 호출자 로그에 '마킹 실패'로 잘못 뜬다."""
    ok = lambda cmd, **kw: type("R", (), {"returncode": 0})()
    bad = lambda cmd, **kw: type("R", (), {"returncode": 1})()
    assert idf.mark_phone_file("음성 A.m4a", runner=ok) is True
    assert idf.mark_phone_file("음성 A.m4a", runner=bad) is False
    # 이미 마킹된 파일은 mv 없이 True — 실패가 아니다
    assert idf.mark_phone_file("음성 A ✅.m4a", runner=ok) is True


def test_stem_keeps_call_prefix():
    """접두 비대칭은 폴더 간 SEEN 충돌을 막는 안전장치다 — `통화 ` 를 떼면
    두 폴더의 동시각 녹음이 같은 키가 돼 한쪽이 영영 처리되지 않는다."""
    assert idf._stem("음성 260820_160026_문의.m4a") == "260820_160026_문의"
    assert idf._stem("통화 A_260820_160026_문의.m4a") == "통화 A_260820_160026_문의"
    assert idf._stem("통화 A_260820_160026_문의.m4a") != \
        idf._stem("음성 A_260820_160026_문의.m4a")


# ── 폰 주소는 meetings 플러그인 절에서(이슈 #1051) ────────────────────────────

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


def test_phone_ssh_from_section(tmp_path):
    code = "from spk import identify; print(repr(identify.PHONE_SSH))"
    assert _spk_child(tmp_path, '[plugins.meetings]\nphone_ssh = "192.0.2.2"\n', code) == "'192.0.2.2'"
    assert _spk_child(tmp_path, "", code) == "''"
    assert _spk_child(tmp_path, '[plugins.meetings]\nphone_ssh = "192.0.2.2"\n', code,
                      SPK_PHONE_SSH="192.0.2.3") == "'192.0.2.3'"


def test_pull_without_phone_address_is_none(tmp_path, monkeypatch):
    """폰 주소가 비면 ssh 를 부르지 않고 None — 「폰 미접속」과 같은 조용한 끝이다."""
    monkeypatch.setattr(idf, "PHONE_SSH", "")
    calls = []
    assert idf.pull_phone_audio("음성 a.txt", "a", dest_dir=str(tmp_path),
                                runner=lambda *a, **k: calls.append(a)) is None
    assert calls == []


# --- 이슈 #1946: 원본이 보존 기간으로 지워진 뒤 재정리가 와도 화자 정보를 덮지 않는다 ---

def _meeting_without_audio(tmp_path, monkeypatch, speakers=None):
    import json
    monkeypatch.setattr(idf, "AUDIO_DIRS", [str(tmp_path / "inbox")])
    monkeypatch.setattr(idf, "PHONE_SSH", "")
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
