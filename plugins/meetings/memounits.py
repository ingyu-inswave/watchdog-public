"""정리한 글(`notes.md`)을 고를 수 있는 단위로 가른다(이슈 #20856, `specs/2026-12-30-ideas-to-issue-20856-design.md` 3, 4.1).
단위는 `## <주제>` 절 하나와 할 일 한 줄이고, 절이 없는 글은 전체가 하나다. 모듈 이름이 `units` 가 아닌 까닭은 뿌리의
`units.py`(systemd 유닛)와 겹쳐서다."""
import dataclasses
import hashlib
import json
import re

import meetings
import memos

_REC_LINE = re.compile(r"^녹음\s*:(.*)$")
_TIME = re.compile(r"(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{2})")
_UID = re.compile(r"u-(.+)-([0-9a-f]{10})")


@dataclasses.dataclass(frozen=True)
class Unit:
    key: str        # 다듬은 절 제목, 할 일은 "todo:<글>", 절 없는 메모는 "*"
    kind: str       # "topic" | "todo" | "all"
    title: str
    body: str       # `녹음:` 줄을 뺀 절의 글. 할 일은 담당이 있으면 "담당: <이름>", 없으면 ""
    times: tuple    # ((월, 일, 시, 분), …) — `녹음:` 줄에서
    idx: int        # 할 일이면 parse_action_items 의 idx, 아니면 -1


def _fence(line):
    """코드 블록을 여닫는 줄인가. 같은 줄에 백틱이 또 나오면(```한 줄```) 블록이 아니다."""
    head = line.lstrip()
    return head.startswith("```") and "`" not in head.lstrip("`")


def _sections(notes):
    """[(제목 또는 None, 줄들)]. 첫 것(None)은 첫 절 앞의 글이다. 코드 블록 안의 `## ` 과 제목이 빈 `## ` 은 절이 아니다."""
    out, fenced = [(None, [])], False
    for line in notes.splitlines():
        if _fence(line):
            fenced = not fenced
        elif not fenced and line.startswith("## ") and line[3:].strip():
            out.append((line, []))
            continue
        out[-1][1].append(line)
    return out


def _body(lines):
    """(녹음 줄을 뺀 글, 그 시각들). 시각이 하나도 없는 「녹음:」 줄은 사람이 말한 글이다."""
    kept, times, fenced = [], [], False
    for line in lines:
        if _fence(line):
            fenced = not fenced
        m = None if fenced else _REC_LINE.match(meetings.strip_emphasis(line.strip()))
        found = _TIME.findall(m.group(1)) if m else []
        if found:
            times += [tuple(map(int, t)) for t in found]
        else:
            kept.append(line)
    return "\n".join(kept).strip(), tuple(times)


def _unique(key, seen):
    out, n = key, 2
    while out in seen:
        out, n = f"{key} ({n})", n + 1
    seen.add(out)
    return out


def read(notes: str, title: str) -> list[Unit]:
    """주제(글의 차례) 뒤에 할 일. `title` 은 절 없는 메모의 제목이다."""
    # 주제가 있으면 첫 `## ` 앞의 글은 어느 단위에도 안 든다(메모 화면에는 그대로 보인다)
    preface, *sections = _sections(notes or "")
    out, seen = [], set()
    for head, lines in sections:
        if meetings._ACTION_HEAD.match(head.strip()):
            continue
        name = " ".join(meetings.strip_emphasis(head[3:]).split())
        out.append(Unit(_unique(name, seen), "topic", name, *_body(lines), -1))
    todos = [Unit(_unique(f"todo:{it['text']}", seen), "todo", it["text"],
                  f"담당: {it['owner']}" if it["owner"] else "", (), it["idx"])
             for it in meetings.parse_action_items(notes)]
    if not out:
        lines = preface[1]
        first = next((i for i, line in enumerate(lines) if line.strip()), None)
        if first is not None and lines[first].startswith("# "):
            lines = lines[first + 1:]
        body, times = _body(lines)
        if body or (not todos and (notes or "").strip()):
            out.append(Unit("*", "all", title, body, times, -1))
    return out + todos


def rest(notes: str) -> tuple[str, str]:
    """주제 행에 안 담기는 글 `(행 위의 글, 행 아래의 글)` — 메모 상세가 그대로 보인다. 위는 첫 `## ` 앞의 글인데, 절 없는 메모(`*`)는 그
    글이 곧 행이라 `read` 가 행에서 뺀 `# ` 제목 줄만 남는다. 아래는 액션 아이템 절들에서 할 일 행이 안 된 줄이다(할 일은 모든 액션 절에서
    읽는다 — `parse_action_items`)."""
    preface, *sections = _sections(notes or "")
    after = []
    for head, lines in sections:
        if not meetings._ACTION_HEAD.match(head.strip()):
            continue
        kept = [x for x in lines if not meetings._ACTION_ITEM.match(x.strip())]
        if any(x.strip() for x in kept):
            after += [head, *kept]
    above = "\n".join(preface[1]).strip()
    if any(u.kind == "all" for u in read(notes, "")):
        first = above.split("\n", 1)[0]
        above = first if first.startswith("# ") else ""
    return above, "\n".join(after).strip()


def uid(mid: str, key: str) -> str:
    """DOM id 와 주소에 쓰는 이름."""
    return f"u-{mid}-{hashlib.sha256(key.encode()).hexdigest()[:10]}"


def stamp(unit: Unit) -> str:
    """단위의 글의 요약값 — 메모를 그 자리에서 다시 정리하면 같은 이름(`key`)의 단위가 다른 글이 된다. 제목은 이름이 이미 말한다."""
    return hashlib.sha256(json.dumps([unit.body, unit.times]).encode()).hexdigest()[:16]


def split_uid(u: str) -> tuple[str, str] | None:
    """(mid, 해시). 꼴이 틀리면 None."""
    m = _UID.fullmatch(u) if isinstance(u, str) else None
    if m is None or not memos.ID_RE.match(m.group(1)):
        return None
    return m.group(1), m.group(2)
