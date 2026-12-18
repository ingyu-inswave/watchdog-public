"""`bin/docs-status --json` 가 허브가 읽는 꼴인지(이슈 #1621) — `docs_page.load_status`·`_modified` 로 되읽고,
이 도구의 문서 목록 규칙이 `docs_page.console_docs` 와 같음을 지킨다."""
import os
import subprocess
import sys

import docs_page
from test_docs_status import GUIDE, SCRIPT, commit, git


def _repo(tmp_path):
    r = tmp_path / "wd"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    commit(r, {"docs/a.md": "# 가\n", "docs/.s.md": "x\n", "docs/_d.md": "x\n", "docs/z.txt": "x\n",
               "docs/g.html": GUIDE.format(reviewed="2026-11-02 deadbeef")}, "처음", "2026-11-02T09:00:00")
    commit(r, {"docs/a.md": "# 가 둘\n"}, "고침", "2026-12-07T09:00:00")
    os.symlink("a.md", r / "docs" / "link.md")
    return r


def test_load_status_reads_status_json_output(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    out = subprocess.run([sys.executable, SCRIPT, "--repo", str(repo), "--json"], capture_output=True, text=True).stdout
    deployed = tmp_path / "deployed_docs"
    deployed.mkdir()
    (deployed / ".status.json").write_text(out, encoding="utf-8")
    monkeypatch.setattr(docs_page, "CONSOLE_DIR", str(deployed))
    status = docs_page.load_status()
    assert docs_page._modified(status, "a.md") == "2026-12-07"
    assert docs_page._modified(status, "g.html") == "2026-11-02"
    assert docs_page._modified(status, "없는.md") == ""


def test_doc_list_matches_console_docs(tmp_path):
    repo = _repo(tmp_path)
    out = subprocess.run([sys.executable, SCRIPT, "--repo", str(repo), "--json"], capture_output=True, text=True).stdout
    import json
    names = list(json.loads(out)["docs"])
    assert names == [d["name"] for d in docs_page.console_docs(str(repo / "docs"))] == ["g.html", "a.md"]
