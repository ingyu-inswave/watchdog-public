"""통화 엔진 깔기 — 받기, 베끼기, 다시 부르기. venv 와 진짜 모델은 안 만든다."""
import hashlib
import importlib.machinery
import importlib.util
import os
import re
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
import call_again  # noqa: E402
import call_engine  # noqa: E402

BODY = {"a.onnx": b"one" * 10, "deep/b.json": b"two"}
TURBO = {"turbo/model.bin": b"big" * 9}


@pytest.fixture
def inst(tmp_path, monkeypatch):
    loader = importlib.machinery.SourceFileLoader("call_install", os.path.join(_PLUGIN, "bin", "call-install"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("call_install", loader))
    loader.exec_module(mod)
    root = tmp_path / "home" / "call-models"
    monkeypatch.setattr(call_engine, "MODELS", str(root))
    monkeypatch.setattr(call_engine, "READY", str(root / "READY"))
    monkeypatch.setattr(call_engine, "VENV", str(tmp_path / "home" / "call-venv"))
    web = tmp_path / "web"
    for name, bodies in (("FILES", BODY), ("AGAIN_FILES", TURBO)):
        files = []
        for rel, body in bodies.items():
            (web / rel).parent.mkdir(parents=True, exist_ok=True)
            (web / rel).write_bytes(body)
            files.append((rel, (web / rel).as_uri(), len(body), hashlib.sha256(body).hexdigest()))
        monkeypatch.setattr(mod, name, tuple(files))
    mod.made = []

    def venv(at):
        mod.made.append(at)
        os.makedirs(at, exist_ok=True)
    monkeypatch.setattr(mod, "venv", venv)
    monkeypatch.setattr(mod, "libs", mod.made.append)
    mod.root, mod.web = root, web
    return mod


def _tree(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def test_downloads_and_marks_ready(inst, capsys):
    inst.main([])
    assert _tree(inst.root) == ["READY", "a.onnx", "deep/b.json", "turbo/model.bin"]
    assert inst.made == [call_engine.VENV] * 2 and os.path.isfile(call_again.mark())
    out = capsys.readouterr().out
    assert all(name in out for name in ("OpenMDW", "FunASR", "Open RAIL-M", "MIT"))


def test_again_takes_nothing(inst, monkeypatch):
    inst.main([])
    monkeypatch.setattr(inst.urllib.request, "urlopen", lambda *a, **k: pytest.fail("맞는 파일을 다시 받는다"))
    inst.main([])
    assert (inst.root / "READY").exists()


def test_broken_file_is_taken_again(inst):
    inst.main([])
    (inst.root / "a.onnx").write_bytes(b"x" * 30)
    inst.main([])
    assert (inst.root / "a.onnx").read_bytes() == BODY["a.onnx"]


@pytest.mark.parametrize("body", [b"one" * 9 + b"two", b"one", b"one" * 11])
def test_wrong_body_is_thrown_away(inst, body):
    (inst.web / "a.onnx").write_bytes(body)
    with pytest.raises(SystemExit, match="a.onnx"):
        inst.main([])
    assert _tree(inst.root) == []


def test_failure_takes_the_old_mark_down(inst, monkeypatch):
    """판을 올리다 실패하면 옛 표식이 남아 단추가 서면 안 된다."""
    inst.main([])
    monkeypatch.setattr(inst, "PINS", ["sherpa-onnx==9"])
    (inst.root / "a.onnx").unlink()
    (inst.web / "a.onnx").unlink()
    with pytest.raises(SystemExit):
        inst.main([])
    assert not (inst.root / "READY").exists()


def test_from_folder_copies(inst, tmp_path, monkeypatch):
    monkeypatch.setattr(inst.urllib.request, "urlopen", lambda *a, **k: pytest.fail("베끼라는데 받는다"))
    one, two = tmp_path / "one" / "x", tmp_path / "two"
    one.mkdir(parents=True)
    two.mkdir()
    (one / "a.onnx").write_bytes(b"old" * 10)           # 크기가 같은 다른 판
    (two / "a.onnx").write_bytes(BODY["a.onnx"])
    (two / "b.json").write_bytes(BODY["deep/b.json"])
    (two / "model.bin").write_bytes(TURBO["turbo/model.bin"])
    inst.main(["--from", str(tmp_path / "one"), "--from", str(two)])
    assert (inst.root / "a.onnx").read_bytes() == BODY["a.onnx"]
    assert (inst.root / "READY").exists() and (two / "a.onnx").exists()


def test_from_folder_missing_file(inst, tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(SystemExit, match="a.onnx"):
        inst.main(["--from", str(tmp_path / "empty")])
    assert not (inst.root / "READY").exists()


def test_pins_and_hashes_are_whole():
    text = open(os.path.join(_PLUGIN, "bin", "call-install"), encoding="utf-8").read()
    assert len(re.findall(r'"[0-9a-f]{64}"', text)) == 1 + 1 + 2 + 4 + 17 + 5
    assert all(re.search(rf"\b{re.escape(p)}==[\d.]+", text) for p in ("sherpa-onnx", "supertonic", "av", "onnxruntime", "numpy", "faster-whisper", "ctranslate2"))
    assert "/resolve/main/" not in text                 # 움직이는 주소면 박은 해시가 어느 날 틀린다


def test_installed_needs_both(inst, monkeypatch, tmp_path):
    py = tmp_path / "home" / "call-venv" / "bin" / "python"
    monkeypatch.setattr(call_engine, "PYTHON", str(py))
    inst.main([])
    assert not call_engine.installed()
    py.parent.mkdir(parents=True)
    py.write_text("")
    py.chmod(0o755)
    assert call_engine.installed()
    (inst.root / "READY").unlink()
    assert not call_engine.installed()


def _with_python(inst, monkeypatch, tmp_path):
    py = tmp_path / "home" / "call-venv" / "bin" / "python"
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text("")
    py.chmod(0o755)
    monkeypatch.setattr(call_engine, "PYTHON", str(py))


def test_an_install_without_the_second_hearing_still_calls(inst, monkeypatch, tmp_path):
    """다시 듣기가 없던 판으로 깔아 둔 관제소 — 통화는 되고 다시 듣기만 없다."""
    _with_python(inst, monkeypatch, tmp_path)
    inst.main([])
    os.unlink(call_again.mark())
    (inst.root / "turbo" / "model.bin").unlink()
    assert call_engine.installed() and not call_again.installed()
    monkeypatch.setattr(inst, "libs", lambda _v: (inst.root / "READY").stat())      # 더하는 동안에도 통화 단추는 서 있다
    inst.main([])
    assert call_engine.installed() and call_again.installed()


@pytest.mark.parametrize("how", ["files", "libs"])
def test_a_failed_second_hearing_leaves_the_call(inst, monkeypatch, tmp_path, how):
    _with_python(inst, monkeypatch, tmp_path)
    if how == "files":
        (inst.web / "turbo" / "model.bin").unlink()
    else:
        monkeypatch.setattr(inst, "libs", lambda _v: (_ for _ in ()).throw(inst.subprocess.CalledProcessError(1, ["pip"])))
    with pytest.raises(SystemExit, match="통화는 된다"):
        inst.main([])
    assert call_engine.installed() and not call_again.installed()


def test_the_engine_pins_do_not_know_the_second_hearing(inst):
    """엔진의 표식은 다시 듣기의 판이 바뀌어도 그대로다 — 한 묶음이면 모델 하나를 바꿀 때마다 깐 관제소가 통화를 잃는다."""
    inst.main([])
    before = (inst.root / "READY").read_text()
    inst.AGAIN_PINS = ["faster-whisper==9"]
    inst.main([])
    assert (inst.root / "READY").read_text() == before and not {p.split("==")[0] for p in inst.AGAIN_PINS} & {p.split("==")[0] for p in inst.PINS}


@pytest.fixture(scope="module")
def seen_by_a_module_fixture():
    return call_engine.PYTHON, call_engine.READY


def test_a_module_fixture_does_not_see_the_engine_of_this_pc(seen_by_a_module_fixture):
    """화면 시험은 쪽을 모듈 범위 fixture 에서 짓는다 — 거기서 진짜 자리를 보면 엔진을 깐 PC 에서만 통화 칸이 서서 진다(이슈 #20900)."""
    assert not [p for p in seen_by_a_module_fixture if p.startswith(call_engine.HOME)]
