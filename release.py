"""발행 번호와 호환 번호(이슈 #2294 판 A spec 3.7).

`bin/publish` 는 공개 레포 발행 트리 뿌리에 `release.json` 을 쓴다 — `{"number": n, "compat": COMPAT,
"source": "<작업 레포 SHA 40자리>", "published": "YYYY-MM-DD"}`(한국 날짜). `number` 는 공개 레포 발행 커밋의
순번이고(첫 발행 1), `compat` 은 발행할 때의 원본 `COMPAT` 이다. 원본 트리에는 이 파일이 없다.

- `COMPAT` 은 서버 API 의 계약이 하위 호환이 아니게 바뀌는 커밋에서만 사람이 올린다(판 B 의 계약 골든이 잰다).
  발행이 머지마다 나므로 발행 번호의 차는 금세 벌어진다 — 거절은 번호가 아니라 이 값의 차로 잰다(판 D 3.2).
- `number(tree)` 는 판 D 가 표시와 갱신 안내에 쓰는 읽기 함수다. 파일이 없거나 깨졌거나 `number` 가 0 이상의
  정수가 아니면 0 이다(원본 트리·옛 발행본은 0).
"""
import json
import os

import config

COMPAT = 1
FILE = "release.json"


def compat():
    """이 트리의 호환 번호 — `COMPAT` 그대로."""
    return COMPAT


def number(tree=config.WD_DIR):
    """`<tree>/release.json` 의 발행 번호. 없음·깨짐·정수 아님(불리언·음수 포함) → 0."""
    try:
        with open(os.path.join(tree, FILE), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return 0
    n = data.get("number") if isinstance(data, dict) else None
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        return 0
    return n
