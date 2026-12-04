"""codetrace — `/code` 코드 추적(이슈 #749 명세 §7.8)의 계산 절반.

코드 화면의 커서 낱말로 정의(`def`)·사용처(`ref`)·구현(`impl`)·상위(`super`)를 찾는다.
바탕은 스냅샷 심볼 색인(`symbols`, 상속 레인 E 포함)과 낱말 검색(`codecache.grep`)이다.
언어 서버가 아니라 **선언 꼴과 글자**만 안다(명세 §7.2 의 검색 기반 층) — 그래서
사용처는 주석·문자열 안의 같은 낱말도 걸리고, 패키지가 다른 같은 단순 이름은 하나로
합쳐진다.

메서드 단위 구현·상위는 색인의 M 레인만으로는 못 선다 — M 레인은 줄 머리에 접근 수정자가
있는 선언만 보므로, 수정자 없는 인터페이스 메서드(`void run(Ctx c);`)와 같은 줄 어노테이션
(`@Override public void run(…)`)을 놓친다. 그 사각은 색인이 아니라 여기서 닫는다: E 로 닿은
파일(100개 상한, 순환 가드)과 보고 있는 파일만 `_method_decls` 로 훑는다. 색인 레인과
`Index.rows` 는 그대로라 검색·아웃라인·정의 카드는 안 바뀐다(명세 §7.7).

`impls`·`supers`·`refs` 는 `here_ok` 로 보고 있는 파일이 스냅샷에 있는지(커밋됐는지)를
받는다 — 없으면(작업 트리의 커밋 전 새 파일) 그 파일은 아예 읽지 않고, 「이 파일에 선언이
없다」가 아니라 「커밋되지 않아 색인 밖이라 모른다」로 말한다(리뷰 라운드 1 — 읽지 않은
파일의 내용을 주장하지 않는다).

여기는 결과 행만 만든다. 주소·HTML·조각 모양은 `codeview.render_trace` 몫이다 — 이
모듈은 `codeview` 를 import 하지 않는다(그쪽이 이쪽을 부른다).
"""
import collections
import re

import codecache
import symbols

TRACE_MAX = 100                 # 목록 상한 — 사용처 100줄, 정의·구현·상위 100개(명세 §7.6·§7.8)
COUNT_PER_FILE = 1000000        # 사용처 총계는 파일당 상한 없이 센다(`codecache.count` 의 `-m`)
SCAN_LINES = 50000              # 선언 훑기가 한 파일에서 읽는 줄 상한
DEF_KINDS = ("T", "M", "F", "D", "S")
# BLOB_JS `isW` 와 같은 낱말 글자(영숫자, `_`, `$`, U+00C0 이상). chr() 로 짓는다 — 편집
# 도구가 역슬래시-u 이스케이프를 날글자로 바꿔 넣어 소스에 비문자(U+FFFF)가 박힌다.
_EDGE = "A-Za-z0-9_$" + chr(0xC0) + "-" + chr(0xFFFF)
WORD = re.compile("[" + _EDGE + "]+")

# Java 메서드 선언 줄의 머리 — 같은 줄 어노테이션(`@Foo`, `@Foo(…)`)과 수정자가 아무 순서로
# 섞이고, 반환형(점 이름, 배열)이 오고, 이름과 `(` 가 온다. 제네릭 괄호는 미리 벗긴다.
_DECL_HEAD = (r"\s*(?:(?:@[\w.$]+(?:\s*\([^()]*\))?|public|protected|private|static|final"
              r"|abstract|synchronized|native|default|strictfp)\s+)*"
              r"([A-Za-z_$][\w$]*(?:\s*\.\s*[A-Za-z_$][\w$]*)*)(?:\s*\[\s*\])*\s+")
# 반환형 자리에 서면 메서드 선언이 아니다 — 문장(`return run(x);`, `else run();`, `yield run(x);` …),
# 반환형 없는 생성자 꼴(`public Foo(…)`), 타입 선언(`record Foo(…)`).
_NOT_TYPE = frozenset("return throw new else case yield assert do goto instanceof package import "
                      "extends implements throws super this if while for switch catch try finally "
                      "public protected private static final abstract synchronized native default "
                      "strictfp class interface enum record".split())
_GENERIC = re.compile(r"<[^<>]*>")

Row = collections.namedtuple("Row", "path line text spans defn")
# rows: 보일 행 / note: 목록 머리에 덧붙일 한마디 / why: 행이 없을 때의 까닭 /
# capped: 상한에서 잘렸나 / total: 잘렸을 때의 전체 수(모르면 None) / error: 실패 문구
Found = collections.namedtuple("Found", "rows note why capped total error")

_NO_METHOD = ("보고 있는 파일에 이 메서드 선언이 없고 색인(M 레인)도 이 이름을 모른다 — "
              "선언이 있는 파일에서 다시 불러라")
_NOT_JAVA = "구현·상위는 Java 타입·메서드만 따라간다"
# 「이 이름을 선언한 타입 모두에서」는 과장이었다 — 이 길은 색인 M 행(줄 머리 수정자
# 선언)만 보므로 같은 줄 @Override 류는 못 찾는다(리뷰 라운드 1 Minor 6).
_FALLBACK = ("보고 있는 파일에 이 메서드 선언이 없어 색인이 아는 선언(줄 머리 수정자, M 레인)이 "
             "있는 타입에서 찾았다")
# 보고 있는 파일이 스냅샷에 없을 때(`here_ok=False`, 커밋 전 새 파일)의 전용 문구 —
# `_NO_METHOD`/`_FALLBACK` 은 "보고 있는 파일에 없다" 를 주장하는데, 그 파일을 아예
# 안 읽었으니 그 주장을 할 수 없다(리뷰 라운드 1 Important 1·Minor 5).
_UNCOMMITTED = ("이 파일은 커밋되지 않아 색인에 없다 — 결과는 커밋 기준이라 이 파일 자신의 "
                "선언은 알 수 없다")
_UNCOMMITTED_FALLBACK = ("이 파일은 커밋되지 않아 색인에 없다 — 결과는 커밋 기준이라 이 파일 "
                         "자신의 선언은 알 수 없어, 색인이 아는 선언(줄 머리 수정자, M 레인)이 "
                         "있는 타입에서 찾았다")


def _method_decls(lines, name):
    """Java 파일의 줄들에서 메서드 `name` 을 **선언하는** 줄 번호들(1부터).

    선언 = 머리(`_DECL_HEAD`: 같은 줄 어노테이션, 수정자, 반환형) + `name` + `(`. 호출과
    문장은 버린다 — 반환형 자리가 없거나(`run(x);`), 점으로 이어지거나(`x.run()`,
    `this.run()`, `new Foo().run()`), 반환형 자리에 키워드가 서면(`return`, `else`, `yield` …,
    `_NOT_TYPE`) 선언이 아니다. 주석 줄(`//`, `*`, `/*`)도 버린다. 인터페이스 선언처럼 `;` 로
    끝나도 머리만 보므로 선언이다. `name` 은 `WORD` 를 지난 값이다."""
    head = re.compile(_DECL_HEAD + re.escape(name) + r"\s*\(")
    out = []
    for i, raw in enumerate(lines, 1):
        if name not in raw:
            continue
        s = raw.lstrip()
        if s.startswith(("//", "*", "/*")):
            continue
        t, prev = raw, None
        while prev != t:
            prev, t = t, _GENERIC.sub(" ", t)
        m = head.match(t)
        if m and m.group(1) not in _NOT_TYPE:
            out.append(i)
    return out


def _lines(snap, path):
    """스냅샷 안 한 파일의 줄들(`SCAN_LINES` 까지). 없으면 빈 목록."""
    return codecache.read_lines(snap, path, 1, SCAN_LINES) or []


def _decl_hits(snap, ix, word, paths, have=None):
    """그 파일들에서 메서드 `word` 의 선언 — `_method_decls` 와 색인 M 행을 합쳐 (경로, 줄)로
    거른다. 파일 순서는 받은 대로, 한 파일 안은 줄 순. `have` 는 이미 읽은 파일(경로 → 줄들)
    — 그 파일은 다시 안 읽는다."""
    mrows = collections.defaultdict(set)
    for m in ix.exact(word, ("M",)):
        mrows[m.path].add(int(m.line))
    out, seen, have = [], set(), have or {}
    for p in paths:
        if p in seen:
            continue
        seen.add(p)
        lines = have[p] if p in have else _lines(snap, p)
        for n in sorted(set(_method_decls(lines, word)) | mrows.get(p, set())):
            out.append(symbols.Hit(word, "M", p, str(n), 0))
    return out


def _spans(text, name):
    """그 줄에서 낱말 경계로 선 `name` 자리들(문자 오프셋). `name` 은 `WORD` 를 지난 값이라
    `re.escape` 뒤 패턴에 양자가 없다 — 백트래킹 여지가 없다."""
    pat = re.compile(rf"(?<![{_EDGE}]){re.escape(name)}(?![{_EDGE}])")
    return tuple(m.span() for m in pat.finditer(text))


def _here_first(hits, path):
    """보고 있는 파일의 것을 앞으로 — 안에서는 원래 순서(안정 정렬)."""
    return sorted(hits, key=lambda h: h.path != path)


def _exclude_self(hits, path, line):
    """커서 자신의 (경로, 줄)은 구현·상위 목록에 끼지 않는다(리뷰 라운드 1 Minor 2).

    `_decl_hits` 는 파일 단위로 훑어 그 낱말의 모든 선언 줄을 낸다 — 타입 경계를
    모른다. 같은 파일에 커서가 선 타입과 그 자식·부모 타입이 함께 있으면(중첩 클래스
    등) 커서 자신의 선언 줄도 "구현"·"상위" 로 잡힌다. 타입 단위로 거르지 않고 이
    한 (경로, 줄)만 뺀다 — 같은 파일의 다른 타입이 우연히 같은 이름을 선언한 결과는
    그대로 남는다(명세 §7.8 의 알려진 한계)."""
    return [h for h in hits if not (h.path == path and int(h.line) == line)]


def _rows(snap, hits):
    """색인 행 → 보일 행. 줄 글은 파일마다 한 번(가장 먼 줄까지) 흘려 읽는다."""
    want = collections.defaultdict(set)
    for h in hits:
        want[h.path].add(int(h.line))
    text = {}
    for p, lines in want.items():
        got = codecache.read_lines(snap, p, 1, max(lines)) or []
        for n in lines:
            text[(p, n)] = got[n - 1] if n <= len(got) else ""
    out = []
    for h in hits:
        t = text[(h.path, int(h.line))]
        out.append(Row(h.path, int(h.line), t, _spans(t, h.name), True))
    return out


def _found(snap, hits, path, *, note="", why="", capped=False):
    """보고 있는 파일 먼저 세우고 상한에서 자른다. 전체 수는 **여기서** 처음 자를 때만
    안다 — 따라가기(`_descend`·`_ascend`)가 이미 상한에서 멈췄으면(`capped=True` 로
    들어오면) 그 뒤로 몇 개가 더 있는지 이 함수도 모른다(리뷰 라운드 1 Minor 1): 타입
    따라가기가 100개에서 멈췄는데 그 100개 각각의 메서드 선언(`_decl_hits`)이 오버로드로
    더 늘면, `len(hits)` 는 그 순간의 부분합일 뿐 참값이 아니다."""
    hits, total = _here_first(hits, path), None
    if len(hits) > TRACE_MAX:
        total = None if capped else len(hits)
        hits, capped = hits[:TRACE_MAX], True
    return Found(_rows(snap, hits), note, "" if hits else why, capped, total, "")


def _descend(ix, names, drop=(), cap=TRACE_MAX):
    """타입 이름들에서 E 로 자식을 거듭 따라간다 — (자식 선언 Hit 들, 잘렸나).

    순환 가드: 이름은 한 번만 펴고 같은 선언은 한 번만 낸다. `drop` 의 이름은 결과에
    안 넣는다 — 시작 타입이 고리(`A extends B`·`B extends A`, 또는 단순 이름이 합쳐진
    `class Foo extends x.Foo`)로 제 자손에 다시 서지 않게."""
    seen, have = set(names), set()
    out, queue = [], collections.deque(names)
    while queue:
        for kid in ix.children(queue.popleft()):
            if kid.name in drop or (kid.path, kid.line) in have:
                continue
            have.add((kid.path, kid.line))
            out.append(kid)
            if len(out) > cap:
                return out[:cap], True
            if kid.name not in seen:
                seen.add(kid.name)
                queue.append(kid.name)
    return out, False


def _ascend(ix, decls, cap=TRACE_MAX):
    """타입 선언들에서 E 로 부모를 거듭 따라간다 — (부모 선언 Hit 들, 저장소 밖 이름, 잘렸나).
    저장소에 선언(T)이 없는 부모(JDK·라이브러리)는 갈 자리가 없어 이름만 모은다."""
    seen = {d.name for d in decls}
    out, outside, queue = [], [], collections.deque(decls)
    while queue:
        d = queue.popleft()
        for name in ix.parents(d.path, int(d.line)):
            if name in seen:
                continue
            seen.add(name)
            found = ix.exact(name, ("T",))
            if not found:
                outside.append(name)
                continue
            for p in found:
                out.append(p)
                if len(out) > cap:
                    return out[:cap], outside, True
                queue.append(p)
    return out, outside, False


def defs(snap, ix, word, path):
    """정의 — 이름이 정확히 같은 심볼 행(T·M·F·D·S). 보고 있는 파일이 먼저다."""
    return _found(snap, ix.exact(word, DEF_KINDS), path,
                  why="색인에 이 이름의 선언이 없다")


def refs(snap, ix, word, path, here_ok):
    """사용처 — 스냅샷 전체를 낱말 단위·대소문자 구분으로 검색한다(명세 §7.6).

    **보고 있는 파일은 따로 한 번 더 훑는다**(`here_ok` = 그 파일이 스냅샷 디스크에
    있다). 전체 검색은 경로순이라, 흔한 낱말이면 앞 100줄 안에 그 파일이 아예 안 들어
    「보고 있는 파일 먼저」가 설 수 없다. 그 재훑기가 없거나(`here_ok=False`) 실패했으면
    (`mine.error`) `res.hits` 에서 그 파일 몫을 **빼지 않는다** — 순서만 못 앞세울 뿐,
    행 자체를 버리면 안 된다(리뷰 라운드 1 Minor 3). 총계는 잘렸을 때만
    `codecache.count` 로 센다 — 파일당 상한 없이(`COUNT_PER_FILE`) 세야 「총 N줄」이
    참이다. `res.truncated` 도 잘림 신호다 — `grep_dir` 은 상한에서 rg 를 죽이지만
    비-UTF8 줄은 `hits` 에 담기 전에 건너뛰므로, `seen` 이 상한에 닿아도 `len(hits)`
    는 상한보다 작을 수 있다(리뷰 라운드 1 Minor 4)."""
    kw = dict(case="s", word=True, per_file=TRACE_MAX + 1, max_lines=TRACE_MAX + 1)
    res = codecache.grep(snap, word, **kw)
    if res.error:
        return Found([], "", "", False, None, res.error)
    mine = codecache.grep(snap, word, files=[path], **kw) if here_ok else None
    if mine is not None and not mine.error:
        hits = list(mine.hits) + [h for h in res.hits if h[0] != path]
    else:
        hits = list(res.hits)
    capped = res.truncated or len(res.hits) > TRACE_MAX or len(hits) > TRACE_MAX
    total = None
    if capped:
        got = codecache.count(snap, word, case="s", word=True, per_file=COUNT_PER_FILE)
        total = got[0] if got else None
    at = {(h.path, int(h.line)) for h in ix.exact(word, DEF_KINDS)}
    rows = [Row(p, n, t, sp, (p, n) in at) for p, n, t, sp in hits[:TRACE_MAX]]
    return Found(rows, "", "" if rows else "스냅샷에 이 낱말이 없다", capped, total, "")


def _indent(s):
    """줄 머리의 공백과 탭."""
    return s[:len(s) - len(s.lstrip(" \t"))]


def _type_at(ix, path, line, lines):
    """커서 줄을 품는 타입 — 그 줄 이하의 T 행 가운데 선언 줄을 커서 줄보다 얕게 들여 쓴
    가장 가까운 것. `lines` 는 그 파일의 줄들이다(최종 리뷰 Important 1).

    `Index.decl_at`(그 줄 이하의 가장 가까운 T)만 쓰면 메서드 위에 이미 닫힌 중첩 타입이
    있을 때(한 줄 `record Pair(int a) {}` 라도) 그 중첩 타입이 서서, 바깥 타입의 부모와
    자식을 아예 안 훑는다 — 빈 목록에 거짓 까닭이 선다(develop 실측: 타입이 둘 이상인
    파일의 메서드 선언 9,334줄 중 2,193줄). 닫힌 중첩 타입의 선언 줄은 바깥 멤버와 같은
    깊이라 여기서 걸러진다. 들여쓰기로 못 가르면 `decl_at` 으로 물러난다: 그 줄의 글이
    없을 때(줄 번호가 파일 밖), 커서 줄과 그 위 T 선언 줄들의 들여쓰기에 탭과 공백이
    섞였을 때(길이 비교를 못 믿는다), 더 얕은 후보가 없을 때."""
    near = ix.decl_at(path, line)
    if near is None or line > len(lines):
        return near
    above = [t for t in ix.types_in(path) if int(t.line) <= line]
    heads = [_indent(lines[int(t.line) - 1]) for t in above]
    here = _indent(lines[line - 1])
    if {" ", "\t"} <= set(here).union(*heads):
        return near
    shallower = [t for t, h in zip(above, heads) if len(h) < len(here)]
    return shallower[-1] if shallower else near


def _types_at(ix, path, nums, lines):
    """그 줄 번호들을 품는 타입들(`_type_at`) — 나온 순서, 중복 없이."""
    out = []
    for n in nums:
        t = _type_at(ix, path, n, lines)
        if t is not None and t not in out:
            out.append(t)
    return out


def impls(snap, ix, word, path, line, here_ok=True):
    """구현 — 타입이면 E 로 자식을 거듭 따라간다. 메서드면 보고 있는 파일에서 그 메서드를
    선언한 타입(커서 줄이 선언이면 그 줄의 타입, `_type_at`)에서 자식을 따라가 그 파일들의
    같은 이름 메서드 선언을 낸다(커서 자신의 (경로, 줄)은 뺀다 — `_exclude_self`). 보고
    있는 파일에 선언이 없으면 색인 M 행이 아는, 그 이름을 선언한 모든 타입에서 시작하고
    목록 머리에 그 사실을 적는다(명세 §7.8). 보고 있는 파일이 스냅샷에 없으면
    (`here_ok=False`, 커밋 전 새 파일) 그 파일은 아예 훑지 않고 곧장 M 행 대체 길로
    간다 — 「이 파일에 선언이 없다」가 아니라 「커밋되지 않았다」로 말한다."""
    if ix.exact(word, ("T",)) or ix.children(word):
        kids, capped = _descend(ix, [word], drop={word})
        return _found(snap, kids, path, capped=capped,
                      why="이 타입을 extends·implements 한 타입이 색인에 없다")
    if not path.endswith(".java"):
        return Found([], "", _NOT_JAVA, False, None, "")
    lines = _lines(snap, path) if here_ok else []
    here = ([int(h.line) for h in _decl_hits(snap, ix, word, [path], {path: lines})]
            if here_ok else [])
    note = ""
    if here:
        start = _types_at(ix, path, [line] if line in here else here, lines)
    else:
        mdecls = ix.exact(word, ("M",))
        if not mdecls:
            return Found([], "", _NO_METHOD if here_ok else _UNCOMMITTED, False, None, "")
        # 선언한 타입끼리 부모·자식이면(Base·Alpha) 자식 쪽도 구현이다 — 거르지 않는다.
        # 다른 파일들의 M 행이라 `decl_at` 그대로다 — `_type_at` 으로 가리려면 그 파일을
        # 모두 읽어야 한다(계획서 알려진 한계: 닫힌 중첩 타입 밑 선언은 그 중첩 타입으로 선다)
        start = sorted({d for d in (ix.decl_at(m.path, int(m.line)) for m in mdecls) if d},
                       key=lambda h: (h.path, int(h.line)))
        note = _FALLBACK if here_ok else _UNCOMMITTED_FALLBACK
    names = [t.name for t in start]
    kids, capped = _descend(ix, names, drop=set(names) if here else ())
    why = (f"자식 타입 {len(kids)}개에 같은 이름 메서드 선언이 없다" if kids
           else "이 타입을 extends·implements 한 타입이 색인에 없다")
    hits = _exclude_self(_decl_hits(snap, ix, word, [k.path for k in kids]), path, line)
    return _found(snap, hits, path, note=note, why=why, capped=capped)


def supers(snap, ix, word, path, line, here_ok=True):
    """상위 — 타입이면 그 타입 선언 줄의 E 로 부모를 거듭 따라간다. 메서드면 보고 있는
    파일 타입(커서 줄을 품는 타입, `_type_at`)의 부모들에서 같은 이름 메서드 선언을 낸다(커서 자신의
    (경로, 줄)은 뺀다 — `_exclude_self`) — 보고 있는 파일에 선언이 없어도(물려받은
    메서드의 호출 자리) 부모들을 훑는다(명세 §7.8). 저장소에 선언이 없는 부모는 목록
    머리에 이름만 적는다 — 그 부모뿐이면(자기 타입 안 선언은 없고) 빈 결과의 까닭도
    같은 문장이다(`outside` 는 있는데 「extends·implements 가 없다」라 하면 모순이다,
    리뷰 라운드 1 Important 1). 보고 있는 파일이 스냅샷에 없으면(`here_ok=False`, 커밋
    전 새 파일) 그 파일은 아예 안 읽는다 — 「extends·implements 가 없다」가 아니라
    「커밋되지 않았다」로 말한다."""
    tdecls = ix.exact(word, ("T",))
    if tdecls or ix.children(word):
        if not tdecls:
            return Found([], "", "이 저장소에 선언이 없는 타입이라 부모를 모른다",
                         False, None, "")
        anc, outside, capped = _ascend(ix, tdecls)
        note = ("저장소 밖 부모: " + ", ".join(outside)) if outside else ""
        why = note or "extends·implements 가 없는 타입이다"
        return _found(snap, anc, path, note=note, why=why, capped=capped)
    if not path.endswith(".java"):
        return Found([], "", _NOT_JAVA, False, None, "")
    if not here_ok:
        return Found([], "", _UNCOMMITTED, False, None, "")
    t = _type_at(ix, path, line, _lines(snap, path))
    anc, outside, capped = _ascend(ix, [t] if t else ix.types_in(path))
    note = ("저장소 밖 부모: " + ", ".join(outside)) if outside else ""
    why = (f"상위 타입 {len(anc)}개에 같은 이름 메서드 선언이 없다" if anc
           else note or "보고 있는 파일의 타입에 extends·implements 가 없다")
    hits = _exclude_self(_decl_hits(snap, ix, word, [a.path for a in anc]), path, line)
    return _found(snap, hits, path, note=note, why=why, capped=capped)
