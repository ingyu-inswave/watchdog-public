"""`batch.job_place` — 배치 잡 행의 자리 표지(#20223 판 1, 설계서 2.2). 가짜 항목·가짜 행만 쓴다."""
import batch
import config


def _job(**kw):
    base = {"id": 1, "repo_key": "", "catalog_key": "", "repo": ""}
    base.update(kw)
    return base


def _cat(monkeypatch, key, **item):
    monkeypatch.setitem(batch.CATALOG, key, {"name": key, "action": "session", **item})


def test_declared_row_inside_and_outside_card(monkeypatch):
    j = _job(id=7, repo_key="proj")
    assert batch.job_place(j, {7}) == "proj"
    assert batch.job_place(j, {8}) == batch.PLACE_STALE
    assert batch.job_place(j) == batch.PLACE_STALE
    assert batch.job_place(j, {8}, {"proj"}) == "proj"          # 카드 판정이 깨진 저장소의 행은 가리지 않고 그 자리에 둔다
    assert batch.job_place(j, {8}, {"other"}) == batch.PLACE_STALE


def test_core_item_is_self_repo(monkeypatch):
    monkeypatch.setattr(config, "SELF_REPO", ["wd"])
    _cat(monkeypatch, "fake-core")
    assert batch.job_place(_job(catalog_key="fake-core")) == "wd"


def test_plugin_item_with_owner(monkeypatch):
    _cat(monkeypatch, "fake-own", plugin="x", owner="repo-a")
    assert batch.job_place(_job(catalog_key="fake-own")) == "repo-a"


def test_plugin_item_without_owner_is_personal(monkeypatch):
    _cat(monkeypatch, "fake-pl", plugin="x")
    assert batch.job_place(_job(catalog_key="fake-pl")) == batch.PLACE_PERSONAL


def test_unknown_catalog_key_is_stale():
    assert batch.job_place(_job(catalog_key="no-such-key-zz")) == batch.PLACE_STALE


def test_both_empty_is_self_repo(monkeypatch):
    monkeypatch.setattr(config, "SELF_REPO", ["wd"])
    assert batch.job_place(_job()) == "wd"


def test_empty_self_repo_gives_empty_place_not_personal(monkeypatch):
    monkeypatch.setattr(config, "SELF_REPO", [""])
    _cat(monkeypatch, "fake-core")
    assert batch.job_place(_job(catalog_key="fake-core")) == ""
    assert batch.job_place(_job()) == ""


def test_repo_column_is_ignored(monkeypatch):
    monkeypatch.setattr(config, "SELF_REPO", ["wd"])
    _cat(monkeypatch, "fake-core")
    _cat(monkeypatch, "fake-pl", plugin="x")
    assert batch.job_place(_job(catalog_key="fake-core", repo="other")) == "wd"
    assert batch.job_place(_job(catalog_key="fake-pl", repo="other")) == batch.PLACE_PERSONAL
