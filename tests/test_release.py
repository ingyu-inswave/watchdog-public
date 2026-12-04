"""발행 번호와 호환 번호(`release.py`, 이슈 #2294 판 A spec 3.7).

`number(tree)` 는 `<tree>/release.json` 의 `number` 다 — 파일이 없거나 깨졌거나 정수가 아니면 0(판 D 가 표시와
갱신 안내에만 쓴다). `compat()` 은 원본 상수 `COMPAT` 그대로다.
"""
import json

import config
import release


def _put(tmp_path, text):
    (tmp_path / "release.json").write_text(text, encoding="utf-8")
    return str(tmp_path)


def test_number_missing_is_zero(tmp_path):
    assert release.number(str(tmp_path)) == 0


def test_number_reads_published_file(tmp_path):
    root = _put(tmp_path, json.dumps({"number": 7, "compat": release.COMPAT,
                                       "source": "a" * 40, "published": "2026-12-03"}))
    assert release.number(root) == 7


def test_number_broken_or_not_int_is_zero(tmp_path):
    for text in ("{깨짐", "[]", "null", json.dumps({"compat": 1}), json.dumps({"number": "3"}),
                 json.dumps({"number": 2.5}), json.dumps({"number": True}), json.dumps({"number": -1})):
        assert release.number(_put(tmp_path, text)) == 0, text


def test_number_default_tree_is_console_dir():
    """기본 자리는 `config.WD_DIR`(저장소든 배포 사본이든 자기 자리)."""
    import inspect
    assert inspect.signature(release.number).parameters["tree"].default == config.WD_DIR


def test_compat_is_constant():
    assert isinstance(release.COMPAT, int) and release.COMPAT >= 1
    assert release.compat() == release.COMPAT
