"""줄 목록에서 사람이 친 말을 찾는다(이슈 #20646, 설계 `specs/2026-12-23-find-here-20646-design.md` 5절) — 파일·코드 이름·
이슈 제목·세션 이름처럼 이미 메모리에 있는 짧은 줄을 대소문자·낱말 단위·정규식 단추대로 거른다.

사람이 친 정규식을 콘솔 안에서 `re` 로 돌리지 않는다 — 되짚기가 폭주하면 GIL 을 쥔 채 화면 전체가 멎는다. rg 는
되짚지 않고, 규칙과 오류 글도 코드 탭과 같아진다."""
import json
import os

import codecache
import textindex


def match(lines, text, opts, *, cancel=None, exact=False):
    """`([(줄 번호 0부터, [(시작, 끝) 글자 자리])], 오류 글 또는 None)`. `opts` 는 `searchstream.parse_opts` 의 꼴이다
    (`globs` 는 경로 칸이라 여기서 안 본다). 정규식이면 친 글 전체가 식 하나이고, 아니면 낱말이 모두 든 줄만 맞는다.
    `cancel`(`threading.Event`)이 서면 rg 를 죽이고 빈 목록을 낸다. `exact`(`"…"` 질의)면 친 글 전체를 글자 그대로 찾는다."""
    case = opts["case"]
    if exact:
        opts = {**opts, "regex": False}
    if opts["regex"] or exact:
        pats = [text] if text.strip() else []
    else:
        pats = textindex.parse_chunks(text, fold=False)
    if not opts["regex"]:
        if case == "auto":
            # 낱말마다 따로 찾으므로 rg 의 자동은 낱말마다 갈린다 — 코드 탭처럼 친 글 전체로 정한다
            case = "i" if codecache._case_insensitive(text) else "s"
    if not lines or not pats:
        return [], None
    # 줄 안의 줄바꿈은 줄 번호를 민다. 글자 수가 그대로라 자리는 안 어긋난다. 깨진 이름(짝 없는 대리 글자)도 `?` 하나다
    rows = [(i, s.replace("\n", " ").replace("\r", " ").encode("utf-8", "replace")) for i, s in enumerate(lines)]
    spans = {}
    for pat in pats:                   # 낱말마다 한 번 — 남은 줄만 다음으로 넘긴다
        rows, error = _one(rows, pat, case, opts, spans, cancel)
        if error or not rows:
            return [], error
    return [(i, _merge(spans[i])) for i, _b in rows], None


def _one(rows, pat, case, opts, spans, cancel):
    """식 하나 → `(맞은 rows, 오류 글)`. 맞은 자리는 `spans[줄 번호]` 에 더한다."""
    # `-a`: 줄에 NUL 이 있으면 rg 가 이진으로 보고 멈춘다. `--encoding none`: 맨 앞 BOM 을 떼면 자리가 밀린다
    args = [codecache.RG, "--json", "-n", "-a", "--encoding", "none", codecache.CASE_FLAG.get(case, "-S")]
    if opts["word"]:
        args.append("-w")
    if not opts["regex"]:
        args.append("-F")
    args += ["-e", pat, "-"]

    def consume(p):
        out = []
        for raw in p.stdout:
            try:
                ev = json.loads(raw)
            except ValueError:
                continue               # 취소로 죽은 rg 가 쓰다 만 줄
            if ev["type"] == "match":
                row = rows[ev["data"]["line_number"] - 1]
                spans.setdefault(row[0], []).extend(codecache._char_spans(row[1], ev["data"]["submatches"]))
                out.append(row)
        return out, False

    # 파이프가 아니라 메모리 파일로 준다 — 쓰는 스레드 없이 rg 의 출력을 읽을 수 있다
    with os.fdopen(os.memfd_create("linegrep"), "w+b") as f:
        f.write(b"".join(b + b"\n" for _i, b in rows))
        f.seek(0)
        done, hits, _cut, rc, err, _ms = codecache._rg_stream(args, "/", "", cancel, consume, stdin=f)
    if done is not None:
        return [], done.error
    if rc == 2:
        first = (err.strip().splitlines() or ["?"])[0][:120]
        return [], f"{'정규식 오류' if opts['regex'] else 'rg 실패'}: {first}"      # 코드 탭과 같은 글(`grep_dir`)
    return hits, None


def _merge(spans):
    """낱말마다 따로 받은 자리를 차례대로 세우고 겹친 것은 하나로 잇는다."""
    out = []
    for s, e in sorted(spans):
        if out and s < out[-1][1]:
            out[-1] = (out[-1][0], max(e, out[-1][1]))
        else:
            out.append((s, e))
    return out
