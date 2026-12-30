"""상자가 청한 독립 확인의 결과를 상자에 놓는다(이슈 #20731) — 상자가 `GET /issues/<n>/proof-ask` 로 물을 때 중계(`ar_relay`)가 부른다.

결과는 상자가 못 고치는 `/run/wd/proof/<이슈>-<회차>/` 에 선다. `outcome.json`(관제소의 답 그대로)과 확인자의 캡처다. 회차와 파일 이름은 관제소가 정하고
상자는 자리를 못 고른다. 그래도 이름의 꼴은 다시 본다. 읽는 쪽은 상자 안의 `diff-report/proof_box.py` 다.

끝난 회차만 놓는다. 끝난 회차는 바뀌지 않으므로 이미 있으면 그대로 둔다."""
import json
import os
import re
import shutil
import sys
import tempfile
import threading

import ar_box

DIR = "proof"
KEEP = 3                        # 남겨 두는 회차 수
FILES_MAX, BYTES_MAX = 40, 24 * 1024 * 1024
_NAME = re.compile(r"[0-9]{1,9}-(?:before|after)-[0-9]{1,4}\.(?:png|jpeg|gif|webp)")
_LOCK = threading.Lock()        # 같은 상자의 두 물음이 같은 자리를 함께 짓지 않게


def bring(box, iid, got, fetch):
    """관제소의 답 `got` 을 상자에 놓는다 → 상자에 줄 답(`at_box` 를 더한 것). `fetch(회차, 이름)` 은 캡처 하나의 바이트이고 못 받으면 None 이다."""
    if got.get("state") not in ("done", "refused", "failed") or type(got.get("n")) is not int:
        return got
    name = f"{int(iid)}-{got['n']}"
    top = os.path.join(box.run, DIR)
    with _LOCK:
        os.makedirs(top, 0o700, exist_ok=True)
        at = os.path.join(top, name)
        have = _read(at)
        if have is None or have.get("state") != got["state"] or have.get("sum") != got.get("sum"):
            _put(top, at, got, fetch)
        for old in sorted((e.path for e in os.scandir(top) if e.path != at), key=os.path.getmtime, reverse=True)[KEEP - 1:]:
            shutil.rmtree(old, ignore_errors=True)
        kept = _read(at) or got
    return {**kept, "at_box": f"{ar_box.RUN}/{DIR}/{name}"}


def _read(at):
    try:
        with open(os.path.join(at, "outcome.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _put(top, at, got, fetch):
    new, n, room, lost = tempfile.mkdtemp(prefix=".new-", dir=top), 0, BYTES_MAX, int(got.get("lost") or 0)
    try:
        items = []
        for it in got.get("items") or []:
            it = dict(it)
            for side in ("before", "after"):
                names = []
                for f in it.get(side) or []:
                    data = fetch(got["n"], f) if isinstance(f, str) and _NAME.fullmatch(f) and n < FILES_MAX else None
                    if data is None or len(data) > room:
                        lost += 1
                        continue
                    with open(os.path.join(new, f), "xb") as out:
                        out.write(data)
                    n, room = n + 1, room - len(data)
                    names.append(f)
                it[side] = names
            items.append(it)
        ar_box._write(os.path.join(new, "outcome.json"), json.dumps({**got, "items": items, "lost": lost}, ensure_ascii=False, indent=1))
        shutil.rmtree(at, ignore_errors=True)
        os.rename(new, at)
    except BaseException:
        shutil.rmtree(new, ignore_errors=True)
        raise


class Proof:
    """감독 하나의 상자에 묶은 `bring`. 중계가 부른다."""

    def __init__(self, sup):
        self.sup = sup

    def bring(self, iid, got, fetch):
        try:
            return bring(self.sup.box, iid, got, fetch)
        except OSError as e:
            from ar_relay import Refuse
            print(f"[apirun] 독립 확인의 결과를 못 놓았다 — {e}", file=sys.stderr, flush=True)
            raise Refuse(503, "독립 확인의 결과를 상자에 못 놓았다. 다시 묻는다") from None
