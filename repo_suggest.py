"""repo_suggest — 「안 정함」 이슈의 저장소 제안과 꼬리표·제목 어긋남 규칙의 정본(이슈 #20179 판 5).

정리 칸 목록·고르는 판·다시 고르기 화면이 모두 여기서 읽는다. 규칙이 한 곳이어야 목록이 짚은 것과 판이 짚은 것이 같다.
이 모듈은 **고르지 않는다** — 화면이 짚기만 하고, 정하는 것은 사람이다.

- `named(title, labels)` — 제목에 든 등록 저장소 이름(긴 이름 먼저 지운다).
- `table(keys)` / `suggest(tags, title, table)` — 꼬리표·제목 낱말 표로 짐작한다. 표는 사이트 설정
  `[repo_suggest.<키>] tags = […]`·`words = […]`(키는 등록 저장소와 `none`)이고 기본값은 빈 표다(#1050 — 핵심 코드에
  사람 낱말을 두지 않는다).
- `mismatch(tag_key, title, labels)` — 꼬리표 저장소와 제목이 어긋나 보이는 이슈의 「제목 쪽 저장소」(r1 판단 37).
  「맞다」로 닫은 것은 이슈 로그 줄 `[저장소 확인] X 맞다`(`CONFIRM_PREFIX`)로 남고, 셈이 그 줄을 보고 뺀다(갈림길 2).
"""
import repos
import sitecfg
import tracker

# 「맞다」로 닫은 로그 줄의 머리 — 쓰는 쪽(정리 칸의 「맞다」)과 읽는 쪽(어긋남 셈)이 같은 글자를 쓴다.
CONFIRM_PREFIX = "[저장소 확인]"
_CONFIRM_TAIL = " 맞다"


def _label_pairs(labels):
    """`{키: 이름}` 또는 `[(키, 이름)]` → 이름이 빈 것을 뺀 `[(키, 이름)]`(빈 이름은 모든 글에 들어 버린다)."""
    items = labels.items() if hasattr(labels, "items") else labels
    return [(k, n) for k, n in items if isinstance(n, str) and n]


def named(title, labels):
    """제목에 든 등록 저장소 키들 — 이름이 긴 것부터 찾아 그 자리를 지운다(「Alpha-lite」 안의 「Alpha」를 두 번 세지 않게).
    `labels` 는 `{키: 화면 이름}`(`repos.names` 꼴). 이름 길이가 같으면 `labels` 차례."""
    text = title or ""
    out = []
    for key, name in sorted(_label_pairs(labels), key=lambda p: -len(p[1])):
        if name in text:
            out.append(key)
            text = text.replace(name, " ")
    return out


def _clean_list(v):
    return [s.strip() for s in v if isinstance(s, str) and s.strip()] if isinstance(v, list) else []


def table(keys):
    """사이트 설정 `[repo_suggest.<키>]` 의 표 `{키: {"tags": […], "words": […]}}` — 설정 차례대로(앞 키가 먼저 짚는다).
    `keys`(등록 저장소 키들)와 `repos.NO_REPO` 가 아닌 키의 표는 버린다. 모양이 틀린 칸(문자열이 아닌 항목 등)과
    비어 버린 행은 건너뛴다 — 제안은 거드는 길이라 설정 오타가 화면을 막지 않게 한다. 설정이 없으면 빈 표."""
    known = set(keys) | {repos.NO_REPO}
    raw = sitecfg.get("repo_suggest", {})
    out = {}
    for key, row in (raw.items() if isinstance(raw, dict) else ()):
        if key not in known or not isinstance(row, dict):
            continue
        tags, words = _clean_list(row.get("tags")), _clean_list(row.get("words"))
        if tags or words:
            out[key] = {"tags": tags, "words": words}
    return out


def _tag_set(tags):
    items = tags.split(",") if isinstance(tags, str) else (tags or ())
    return {t.strip() for t in items if isinstance(t, str) and t.strip()}


def suggest(tags, title, table):
    """`(키, 까닭)` 또는 None. 꼬리표 일치가 먼저(「꼬리표 X」), 그다음 제목 낱말(「제목 낱말 「X」」). 어느 쪽이든 표 차례의
    첫 일치다. `tags` 는 쉼표 글 또는 목록. 고르지는 않는다 — 이미 저장소 꼬리표가 있는 이슈에 부를지는 부르는 쪽이 정한다."""
    have = _tag_set(tags)
    for key, row in table.items():
        for tag in row.get("tags", ()):
            if tag in have:
                return key, f"꼬리표 {tag}"
    text = title or ""
    for key, row in table.items():
        for word in row.get("words", ()):
            if word in text:
                return key, f"제목 낱말 「{word}」"
    return None


def mismatch(tag_key, title, labels, *, confirmed=False):
    """꼬리표 저장소(`tag_key`)가 있고 제목에 **다른** 등록 저장소 이름만 들었으면 그 저장소 키(r1 판단 37). 제목에 꼬리표
    저장소 이름도 들었거나 아무 이름도 없으면 None. 「맞다」로 닫은 이슈(`confirmed=True`, `has_confirm`·`confirmed_ids`)는
    None — 의심을 드러낼 뿐이고 닫은 뒤엔 다시 세지 않는다."""
    if not tag_key or confirmed:
        return None
    hits = named(title, labels)
    if tag_key in hits:
        return None
    return hits[0] if hits else None


# ------------------------------------------------------------------ 「맞다」 로그 줄

def confirm_text(x):
    """「맞다」 로그 줄 글 — `[저장소 확인] X 맞다`. `X` 는 부르는 쪽이 정한 저장소 값이고 읽는 쪽이 같은 값을 넘긴다."""
    return f"{CONFIRM_PREFIX} {x}{_CONFIRM_TAIL}"


def _confirm_value(text):
    """로그 줄 글이 「맞다」 줄이면 X, 아니면 None."""
    if not text.startswith(CONFIRM_PREFIX + " ") or not text.endswith(_CONFIRM_TAIL):
        return None
    x = text[len(CONFIRM_PREFIX) + 1:len(text) - len(_CONFIRM_TAIL)].strip()
    return x or None


def confirmed_ids(conn, ids):
    """`{이슈 id: {X, …}}` — 「맞다」 줄이 있는 이슈만(질의 한 번, 목록 셈용). 줄이 없는 이슈는 키가 없다."""
    out = {}
    for iid, lines in tracker.log_lines_like(conn, ids, (CONFIRM_PREFIX,)).items():
        for _at, text in lines:
            x = _confirm_value(text)
            if x is not None:
                out.setdefault(iid, set()).add(x)
    return out


def has_confirm(conn, iid, x=None):
    """이 이슈에 「맞다」 줄이 있나. `x` 를 주면 그 값으로 닫은 줄만 센다 — 꼬리표가 다른 저장소로 바뀐 뒤엔 옛 「맞다」가
    새 어긋남을 가리지 않게 부르는 쪽이 지금 꼬리표 값을 넘긴다."""
    got = confirmed_ids(conn, [iid]).get(iid, set())
    return bool(got) if x is None else x in got


# ------------------------------------------------------------------ 목록용 한 번에 읽기

def facts(conn, ids, *, labels=None):
    """`{이슈 id: {"tag": 꼬리표 저장소 키(없으면 ""), "sug": (키, 까닭) 또는 None, "mis": 제목 쪽 저장소 키(없으면 "")}}` — 정리 칸 목록이
    행마다 부르는 길이다(질의는 이슈·「맞다」 로그 각각 덩이당 한 번). 꼬리표가 없으면 `suggest`, 있으면 `mismatch` 를 본다 — 꼬리표가 있는
    이슈는 이미 정해졌으니 제안이 없고, 없는 이슈는 어긋날 꼬리표가 없다. 「맞다」로 닫은 어긋남은 뺀다(지금 꼬리표 값으로 닫은 줄만 센다 —
    `has_confirm` 과 같은 뜻이라 이슈 정보의 다시 고르기와 목록이 같은 이슈를 짚는다). `labels` 는 `{키: 이름}`, 안 주면 `repos.names`.
    없는 번호는 키가 없다. 부르는 쪽이 오류를 거른다 — 제안 하나로 목록이 죽지 않게."""
    ids = sorted({int(i) for i in ids})
    names = repos.names(conn) if labels is None else labels
    tbl = table(names)
    out, hits = {}, {}
    for at in range(0, len(ids), 400):
        chunk = ids[at:at + 400]
        ph = ",".join("?" * len(chunk))
        for r in conn.execute(f"SELECT id, title, tags FROM issue_task WHERE id IN ({ph})", chunk):
            tag = repos.tag_repo(r["tags"])
            row = {"tag": tag, "sug": None, "mis": ""}
            if tag:
                row["mis"] = mismatch(tag, r["title"], names) or ""
                if row["mis"]:
                    hits[r["id"]] = tag
            else:
                row["sug"] = suggest(r["tags"], r["title"], tbl)
            out[r["id"]] = row
    for iid, got in confirmed_ids(conn, list(hits)).items():
        if hits[iid] in got:
            out[iid]["mis"] = ""
    return out
