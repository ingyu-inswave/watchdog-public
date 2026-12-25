"""mergebundle — 줄에서 기다리던 머지 가운데 한 게이트에 함께 태울 것을 고른다(이슈 #20701 판 3). 순수 — DB·git 을 열지 않고
`merge_request` 행 목록(dict)을 받는다. 태우고 되돌리는 것은 머지 워커 몫이다.

`pack` 은 그 요청이 함께 묶일 수 있는 요청 번호들(`pack_text`)이다. 빈 글은 제한이 없고, 제 번호뿐이면 혼자 돈다. 빨강 묶음은
`split` 으로 반씩 갈라 이 칸에 적으므로, 다시 묶여도 다른 반쪽과는 섞이지 않는다."""
import re

import config
import tracker

# 머지 워커가 남기는 보류 글 — `보류(k/N): 사유` 와, 대기가 그 계수를 이어 나르는 꼬리 ` · 보류 k/N 유지`
# (`merge_worker._HOLD_RE`·`_WAIT_HOLDS_RE`). 워커는 무거운 모듈이라 읽지 않는다. 꼴은 시험이 워커와 맞춘다.
_HOLD_RE = re.compile(r"^보류\(([0-9]+)/[0-9]+\): (.*)\Z", re.S)
_KEPT_RE = re.compile(r"^대기:.* · 보류 ([0-9]+)/[0-9]+ 유지\Z", re.S)
MOVED = "브랜치가 움직였다"      # 워커가 보류 글에 이것을 쓴다 — 여기와 갈리면 움직인 요청이 다시 묶인다
SOLO_HOLDS = 2      # 이만큼 보류가 쌓이면 혼자 돈다 — 세 번째 보류(경합 실패, 3-way)의 규칙이 묶음에 걸리지 않게


def pack_text(ids):
    """`pack` 칸의 글 — 오름차순 번호. 같은 조각의 요청끼리 글이 글자까지 같아야 `riders` 가 알아본다."""
    return ",".join(str(i) for i in sorted(ids))


def split(ids):
    """둘 이상인 묶음을 반으로 — 앞 조각이 크거나 같다."""
    half = (len(ids) + 1) // 2
    return [list(ids[:half]), list(ids[half:])]


def _repo(row):
    return row.get("repo") or config.MERGE_REPO_DEFAULT      # 빈 칸은 기본 저장소다(`merge_worker._repo_key`)


def _solo_pack(row):
    return row.get("pack") == str(row["id"])


def alone(row, rows, detail):
    """이 요청이 혼자 돌 까닭, 없으면 빈 글. `detail` 은 집기 전 글이다 — 집으면 행의 글이 「처리 중」 으로 덮인다."""
    if _solo_pack(row):
        return "혼자 돌도록 갈렸다"
    detail = detail or ""
    held = _HOLD_RE.match(detail)
    kept = held or _KEPT_RE.match(detail)
    if kept and int(kept.group(1)) >= SOLO_HOLDS:
        return "보류가 쌓였다"
    if held and MOVED in held.group(2):
        return "브랜치가 움직여 보류됐다"
    # 혼자 남아 진 브랜치를 수리해 다시 등록한 요청 — 새 번호라 `pack` 이 비어 있어 앞 요청을 본다.
    if any(r["id"] < row["id"] and r.get("state") == "failed" and _solo_pack(r)
           and _repo(r) == _repo(row) and r["branch"] == row["branch"] for r in rows):
        return "같은 브랜치의 앞 요청이 혼자 졌다"
    return ""


def riders(leader, rows, details, limit):
    """`leader` 와 함께 태울 행들 — 줄 차례(`tracker.merge_lane_key`)로 `limit - 1` 개까지.

    `details` 는 `{요청 번호: 집기 전 글}` 이고 없는 번호는 행의 글을 본다."""
    def why_alone(row):
        return alone(row, rows, details.get(row["id"], row.get("detail")))

    if why_alone(leader):
        return []
    pack = leader.get("pack") or ""
    branches, out = {leader["branch"]}, []
    for r in sorted(rows, key=tracker.merge_lane_key):
        if len(out) >= limit - 1:
            break
        if (r["id"] == leader["id"] or r.get("state") != "approved" or _repo(r) != _repo(leader)
                or r["base"] != leader["base"] or (r.get("pack") or "") != pack or r["branch"] in branches
                or why_alone(r)):
            continue
        branches.add(r["branch"])
        out.append(r)
    return out
