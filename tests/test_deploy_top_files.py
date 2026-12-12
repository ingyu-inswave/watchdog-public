"""배포 사본의 최상위 고정 파일(`bin/deploy-console` `deploy-files` 울타리의 `top_files`, 이슈 #20313).

발행 트리 뿌리의 업데이트 기록 `release-notes.json`(이슈 #20312 가 `bin/publish` 에 더한다)은 `release.json` 처럼
있을 때만 배포 사본에 간다 — 업데이트 화면(이슈 #20310)이 배포 사본에서 읽는다. 원본 트리에는 그 파일이 없다.
`bin/install` 도 같은 울타리를 싣으니 이 시험이 두 길을 함께 잰다.
"""
import json
import os
import subprocess

import pytest

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _deploy_fence(name):
    text = open(os.path.join(WD, "bin", "deploy-console"), encoding="utf-8").read()
    lines = text.splitlines()
    begin = [i for i, s in enumerate(lines) if s.startswith(f"# >>> {name}")]
    end = [i for i, s in enumerate(lines) if s.startswith(f"# <<< {name}")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0], name
    return "\n".join(lines[begin[0] + 1:end[0]])


def _write(root, files):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("published", [True, False], ids=["발행 트리", "원본 트리"])
def test_deploy_copies_release_notes(tmp_path, published):
    src, dst = tmp_path / "src", tmp_path / "dst"
    _write(src, {"a.py": "A = 1\n", "CLAUDE.md": "본문\n", "assets/x.txt": "x\n",
                 "docs/d.md": "문서\n", "prompts/p.md": "지시\n"})
    notes = json.dumps([{"number": 5, "published": "2026-12-11", "items": ["업데이트 화면"]}],
                       ensure_ascii=False) + "\n"
    if published:
        _write(src, {"release.json": json.dumps({"number": 5}) + "\n", "release-notes.json": notes})
    dst.mkdir()
    script = "\n".join(["set -euo pipefail", f"cd {str(src)!r}", f"DST={str(dst)!r}",
                        _deploy_fence("deploy-files"), "static_assets=(assets/x.txt)", _deploy_fence("core-copy")])
    p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert (dst / "CLAUDE.md").is_file() and (dst / "a.py").is_file()
    assert (dst / "release-notes.json").exists() == published
    if published:
        assert (dst / "release-notes.json").read_text(encoding="utf-8") == notes
