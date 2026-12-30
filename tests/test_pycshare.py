"""컴파일 결과 나눠 쓰기(`tests/pycshare`·`tests/rewriteshare.py`, 이슈 #20816)가 원본대로 도는가."""
import os
import subprocess
import sys
import uuid

import rewriteshare

SITE = rewriteshare._SITE


def _mod(d, body):
    d.mkdir(exist_ok=True)
    (d / "zz_share.py").write_text(f"{body}\ndef where():\n    return where.__code__.co_filename\n" + "# 채움\n" * 400, encoding="utf-8")


def _run(d, code="import zz_share as z; print(z.V, z.where())"):
    env = {**os.environ, "PYTHONPATH": os.path.dirname(SITE), "PYTHONDONTWRITEBYTECODE": "1"}
    p = subprocess.run([sys.executable, "-c", code], cwd=d, env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return p.stdout.split()


def test_same_text_elsewhere_runs_with_its_own_path_and_changed_text_is_new(tmp_path):
    tag = uuid.uuid4().hex          # 앞선 판이 적어 둔 것에 안 맞게
    a, b = tmp_path / "a", tmp_path / "b"
    _mod(a, f"V = '{tag}-1'")
    _mod(b, f"V = '{tag}-1'")
    assert _run(a) == [f"{tag}-1", str(a / "zz_share.py")]
    assert _run(b) == [f"{tag}-1", str(b / "zz_share.py")]      # 역추적과 경로 셈이 제 자리를 말한다
    _mod(b, f"V = '{tag}-2'")       # 길이가 같은 다른 글
    assert _run(b)[0] == f"{tag}-2"
    assert not list(tmp_path.rglob("*.pyc"))


def test_a_broken_entry_is_compiled_again(tmp_path):
    share, tag = rewriteshare._share(), uuid.uuid4().hex
    before = set(os.listdir(share.place()))
    _mod(tmp_path / "a", f"V = '{tag}'")
    _run(tmp_path / "a")
    # 함께 도는 시험이 적은 것이 섞인다 — 이 글의 지문만 본다
    mine = [n for n in set(os.listdir(share.place())) - before
            if n.endswith(f"-{(tmp_path / 'a' / 'zz_share.py').stat().st_size}")]
    assert mine
    for n in mine:
        with open(os.path.join(share.place(), n), "wb") as f:
            f.write(b"\x00broken")
    assert _run(tmp_path / "a")[0] == tag


def test_old_entries_go_and_fresh_ones_stay(tmp_path):
    tmp_path = tmp_path / "kept"        # 시험의 준비가 `tmp_path` 에 제 것을 만든다
    tmp_path.mkdir()
    for name, age in (("old", rewriteshare.KEEP_SEC + 60), ("new", 60)):
        (tmp_path / name).write_text("x")
        t = 1_800_000_000 - age
        os.utime(tmp_path / name, (t, t))
    rewriteshare.tidy(str(tmp_path), now=1_800_000_000)
    assert os.listdir(tmp_path) == ["new"]


def test_place_is_mine_alone():
    p = rewriteshare._share().place()
    st = os.lstat(p)
    assert st.st_uid == os.getuid() and not st.st_mode & 0o022
