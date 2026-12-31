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
import call_engine  # noqa: E402

BODY = {"a.onnx": b"one" * 10, "deep/b.json": b"two"}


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
    files = []
    for rel, body in BODY.items():
        (web / rel).parent.mkdir(parents=True, exist_ok=True)
        (web / rel).write_bytes(body)
        files.append((rel, (web / rel).as_uri(), len(body), hashlib.sha256(body).hexdigest()))
    monkeypatch.setattr(mod, "FILES", tuple(files))
    mod.made = []
    monkeypatch.setattr(mod, "venv", mod.made.append)
    mod.root, mod.web = root, web
    return mod


def _tree(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def test_downloads_and_marks_ready(inst, capsys):
    inst.main([])
    assert _tree(inst.root) == ["READY", "a.onnx", "deep/b.json"]
    assert inst.made == [call_engine.VENV]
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
    assert len(re.findall(r'"[0-9a-f]{64}"', text)) == 1 + 1 + 2 + 4 + 17
    assert all(re.search(rf"\b{re.escape(p)}==[\d.]+", text) for p in ("sherpa-onnx", "supertonic", "av", "onnxruntime", "numpy"))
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
