"""`mail_draft` 제공자(이슈 #20788) — 글 하나를 받는 사람 없이 Gmail 임시보관함에 넣는다. 보내지 않는다.

같은 제목의 옛 초안은 치우지 않는다(`--keep-old`) — 사람이 고치던 것일 수 있다."""
import json
import os
import subprocess
import sys
import tempfile
import urllib.parse

import google_gapi

TIMEOUT_S = 60
_SEARCH = "https://mail.google.com/mail/u/0/#search/"
_run = subprocess.run       # 시험이 갈아 끼우는 자리


def _config_path():
    """`gmail.py` 가 읽는 설정 파일 — 자리는 `gapi/gpaths.py` 가 정한다."""
    if google_gapi.GAPI_DIR not in sys.path:
        sys.path.append(google_gapi.GAPI_DIR)
    import gpaths
    return gpaths.state_path("config.json")


def available():
    """메일을 켰나 — 파일만 본다(망에 닿지 않는다)."""
    return os.path.isfile(_config_path())


def address():
    """내 메일 주소 — `gmail.py setup` 이 적은 것."""
    with open(_config_path(), encoding="utf-8") as f:
        return json.load(f)["email"]


def save(subject, body):
    """초안을 넣고 그 초안을 찾는 주소를 돌려준다. 못 넣으면 `RuntimeError`(사람이 읽을 한 줄)."""
    subject = " ".join(subject.split())
    path = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            path = f.name
            f.write(body)
        p = _run(["python3", "gmail.py", "send", "--draft", "--keep-old", f"--subject={subject}", "--file", path],
                 cwd=google_gapi.GAPI_DIR, capture_output=True, text=True, errors="replace", timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{TIMEOUT_S}초 안에 끝나지 않았다 — 임시보관함을 먼저 본다") from None
    except OSError as e:
        raise RuntimeError(str(e)) from e
    finally:
        if path:
            os.unlink(path)
    if p.returncode != 0:
        said = (p.stderr or p.stdout or "").strip().splitlines()
        raise RuntimeError(said[-1][:200] if said else f"gmail.py 가 {p.returncode} 로 끝났다")
    words = subject.replace('"', " ")
    return _SEARCH + urllib.parse.quote(f'in:drafts subject:"{words}"', safe="")
