"""폰에 가는 갈래 호출부가 칸(`about`·`gist`)을 주는지 소스 수준에서 막는 그물(이슈 #20415 판 3).

알림 꼴 하나(`notify.shape_note`)는 호출부가 `about=`(어디·무엇)·`gist=`(한 줄 요지)를 주면 그것으로, 안 주면 제목에서
뽑아 지은 값으로 손질한다 — 뽑은 값은 사람이 읽기 어려워 호출부가 직접 주게 한다. 그 약속이 새 호출부에서 빠지지 않게
AST 로 호출부를 훑는다.

세 시험이다.

1. `test_phone_lane_calls_pass_about_and_gist` — 종류가 글자(또는 풀리는 값)인 호출 가운데 갈래가 `ask`·`alert`·`result`
   이고 종류가 `ACCT_KINDS` 밖이면 `about=`·`gist=` 키워드가 **둘 다** 있어야 한다. 갈래는 `lane=` 글자가 있으면 그것,
   없으면 `notify.lane_of(종류, prio=<prio 글자, 없으면 3>, url="x" if url= 이 있으면 else "")`. `lane=` 이 글자가 아니면
   (`lane=lane`·`_front_lane(...)`) 어느 갈래일지 몰라 폰에 갈 수 있는 쪽으로 친다.
2. `test_dynamic_list_is_current` — 종류를 못 푸는 호출(래퍼 안쪽, 세션 길)은 `DYNAMIC` 에 적는다. 거기 적힌 자리가 실제로
   있고, 종류를 못 푸는 호출이 `DYNAMIC` 밖에 없어야 한다 — 새 래퍼가 그물을 빠져나가지 못하게 한다.
3. `test_dynamic_wrappers_forward_about_gist` — 까닭이 「안에서 about·gist 를 준다」인 래퍼는 안쪽 호출이 두 칸을 실제로 넘겨야
   한다(받은 인자 이름이나 `**kw` 넘기기). 래퍼가 칸을 삼키면 그 래퍼를 부르는 자리가 칸을 줘도 소용이 없다.

래퍼를 부르는 자리도 같은 규칙으로 잰다(`WRAPPERS`) — 안쪽 호출은 종류를 못 푸니 부르는 자리가 종류를 쥔다.
"""
import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import notify  # noqa: E402

# 훑지 않는 디렉터리 이름(어느 깊이든) — 시험 자신·작업 사본·산출물·설계 문서의 예시 코드.
SKIP_DIRS = {"tests", "__pycache__", ".git", ".claude", ".worktrees", ".superpowers", "node_modules", "evidence",
             "specs", "plans", "docs"}
# 확장자 없는 파이썬 실행 스크립트를 보는 디렉터리(shebang 이 python 인 것) — `bin/notify` 가 알림을 낸다.
SCRIPT_DIRS = {"bin"}

# 폰 갈래 — 이 셋이 폰에 소리·배너·조용한 푸시로 간다. `log` 는 알림함만이라 칸을 요구하지 않는다.
PHONE_LANES = {"ask", "alert", "result"}

# 알림 함수 이름 — 맨 이름으로 부르는 것(`from notify import emit` 과 `emit = emit_fn or notify.emit` 꼴 주입 둘 다).
EMIT_NAMES = {"emit", "emit_detail", "emit_fn"}
EMIT_ATTRS = {"emit", "emit_detail"}

# 종류를 못 푸는 호출 자리 — "<파일>:<함수>": "<까닭>". 까닭은 세 꼴이다.
#   「안에서 about·gist 를 준다」 — 래퍼. 받은 칸을 넘기는지 셋째 시험이 잰다(부르는 자리는 `WRAPPERS` 가 잰다).
#   「세션 길 — shape 가 이슈에서 짓는다」 — 사람·세션이 종류와 글을 정해 보내는 길이라 칸을 못 준다.
#   「꼴 대상 아님 — …」 — 계정 종류처럼 꼴 손질을 안 받는 알림.
DYNAMIC = {
    "batch.py:_notify_push_limit": "안에서 about·gist 를 준다 — **kw 로 넘긴다, 부르는 자리가 줌",
    "batch.py:limit_wake": "꼴 대상 아님 — 한도 깨우기 종류(limit_wake)만 지나간다(ACCT_KINDS)",
    "console.py:_post_api_notify": "세션 길 — shape 가 이슈에서 짓는다",
    "bin/notify:_emit_local": "세션 길 — shape 가 이슈에서 짓는다",
    "limitcard.py:_emit": "꼴 대상 아님 — 계정 한도 카드 종류만 지나간다(ACCT_KINDS)",
    "notify.py:emit": "안에서 about·gist 를 준다 — **kw 로 `emit_detail` 에 그대로 넘긴다",
    "merge_worker.py:_notify": "안에서 about·gist 를 준다 — 인자로 받아 넘긴다, 부르는 자리가 줌",
    "mergehome.py:_say": "안에서 about·gist 를 준다 — 집의 `_notify` 가 받은 칸을 되넘긴다, 부르는 자리가 줌",
    "plugin_registry.py:report": "꼴 대상 아님 — 여기는 주입된 emit 을 부를 뿐이고, 안쪽 `_emit` 이 other 를 `lane=\"alert\"`·about·gist 로 직접 줘 그 호출을 이 그물이 잰다",
    "tick.py:emit_detail": "안에서 about·gist 를 준다 — **kw 로 넘긴다, 부르는 자리가 줌",
}
FORWARDS = "안에서 about·gist 를 준다"

# 래퍼 — 안쪽 호출은 종류를 못 풀어 `DYNAMIC` 에 두고, 래퍼를 부르는 자리를 같은 규칙으로 잰다.
#   callees: (파일 또는 None=어느 파일이든, 부르는 이름) — 파일이 있으면 그 파일 안의 맨 이름, None 이면 점 이름.
#   kind: (자리 번호, 키워드 이름, 기본값) 또는 ("fixed", 종류) — 종류 자리. title: 제목 자리 번호.
#   lane_if: 종류 → 갈래 덮기(래퍼가 안에서 `lane=` 을 박는다). issue: 이슈 알림이면 True(`issue_id` 를 래퍼가 넘긴다).
WRAPPERS = [
    {"callees": {("batch.py", "_notify_push_limit")}, "kind": (0, "kind", None), "title": 1, "issue": False},
    {"callees": {("merge_worker.py", "_notify"), ("merge_worker.py", "emit"), (None, "merge_worker._notify")},
     "kind": (3, "kind", "merge_fail"), "title": 1, "issue": True, "lane_if": {"blocked": "alert"}},
    {"callees": {("merge_worker.py", "_note")}, "kind": ("fixed", "merge_fail", None), "title": 1, "issue": True},
    {"callees": {("teampush.py", "_notify"), (None, "teampush._notify")},
     "kind": ("fixed", "team", None), "title": 0, "issue": True},
]


def _sources():
    """(상대경로, 소스 글) — 저장소 루트와 `plugins/**` 의 시험 아닌 `.py` 와 `bin/` 의 파이썬 스크립트."""
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        rel_dir = os.path.relpath(dirpath, ROOT)
        for fn in sorted(filenames):
            path = os.path.join(dirpath, fn)
            rel = os.path.normpath(os.path.join(rel_dir, fn))
            if fn.endswith(".py"):
                pass
            elif rel_dir in SCRIPT_DIRS and "." not in fn:
                try:
                    with open(path, "rb") as f:
                        head = f.readline(200)
                except OSError:
                    continue
                if not (head.startswith(b"#!") and b"python" in head):
                    continue
            else:
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    yield rel, f.read()
            except (OSError, UnicodeDecodeError):
                continue


def _parents(tree):
    par = {}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            par[c] = n
    return par


def _func_chain(node, par):
    """바깥으로 거슬러 오르며 만나는 def 들(안쪽부터)."""
    out = []
    while node in par:
        node = par[node]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append(node)
    return out


def _module_consts(tree):
    """모듈 맨 위 `NAME = "글자"` — 종류를 상수로 부르는 호출부(`NOTIFY_KIND`·`KIND`)를 푼다."""
    out = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    out[t.id] = n.value.value
    return out


def _params(fn):
    a = fn.args
    return {x.arg for x in a.posonlyargs + a.args + a.kwonlyargs} | ({a.vararg.arg} if a.vararg else set()) | (
        {a.kwarg.arg} if a.kwarg else set())


def _local_assigns(fn, name):
    """함수 안에서 `name` 에 들어가는 값 식 목록. 못 푸는 대입(for·with·묶음 풀기 불일치)이 있으면 None."""
    vals = []
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and t.id == name:
                    vals.append(n.value)
                elif isinstance(t, (ast.Tuple, ast.List)):
                    for i, e in enumerate(t.elts):
                        if isinstance(e, ast.Name) and e.id == name:
                            if isinstance(n.value, (ast.Tuple, ast.List)) and len(n.value.elts) == len(t.elts):
                                vals.append(n.value.elts[i])
                            else:
                                return None
        elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
            tgt = n.target
            if any(isinstance(x, ast.Name) and x.id == name for x in ast.walk(tgt)):
                return None
        elif isinstance(n, (ast.AugAssign, ast.AnnAssign, ast.NamedExpr)):
            tgt = n.target
            if isinstance(tgt, ast.Name) and tgt.id == name:
                return None
    return vals


def _resolve_kind(node, chain, consts):
    """종류 식 → 글자 목록(둘 갈래 `a if c else b` 면 둘 다). 못 풀면 None. 함수 인자는 못 푼다."""
    if node is None:
        return None
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else None
    if isinstance(node, ast.IfExp):
        a, b = _resolve_kind(node.body, chain, consts), _resolve_kind(node.orelse, chain, consts)
        return None if a is None or b is None else a + [x for x in b if x not in a]
    if isinstance(node, ast.Name):
        for fn in chain:
            if node.id in _params(fn):
                return None
        if chain:
            vals = _local_assigns(chain[0], node.id)
            if vals is None:
                return None
            if vals:
                out = []
                for v in vals:
                    got = _resolve_kind(v, [], {})
                    if got is None:
                        return None
                    out += [x for x in got if x not in out]
                return out
        c = consts.get(node.id)
        return [c] if c is not None else None
    return None


def _splat(node, chain):
    """`**식` → (키→값 노드 dict, 못 풀었나, 그대로 넘기는 인자 이름). 변수는 함수 안의 `dict(...)`·`{...}` 대입을, 식은 그 안의
    `{...}` 글자 키를 모은다. 함수의 `**kw` 인자면 못 푸는 대신 「넘기는 중」으로 표시한다."""
    exprs = [node]
    if isinstance(node, ast.Name):
        for fn in chain:
            if fn.args.kwarg is not None and fn.args.kwarg.arg == node.id:
                return {}, True, node.id
        vals = _local_assigns(chain[0], node.id) if chain else None
        if not vals:
            return {}, True, None
        exprs = vals
    keys, unresolved = {}, False
    for e in exprs:
        if (isinstance(e, ast.Call) and isinstance(e.func, ast.Name) and e.func.id == "dict" and not e.args
                and all(k.arg for k in e.keywords)):
            for k in e.keywords:
                keys[k.arg] = k.value
            continue
        found = False
        for d in ast.walk(e):
            if isinstance(d, ast.Dict):
                found = True
                for k, v in zip(d.keys, d.values):
                    if isinstance(k, ast.Constant) and isinstance(k.value, str):
                        keys[k.value] = v
                    else:
                        unresolved = True
        if not found:
            unresolved = True
    return keys, unresolved, None


class Site:
    """알림 호출 한 자리."""

    def __init__(self, **kw):
        self.__dict__.update(kw)

    @property
    def key(self):
        return f"{self.path}:{self.func}"

    def lanes(self):
        """종류마다의 (종류, 갈래)."""
        out = []
        for kind in self.kinds or []:
            lane = self.lane_kw
            if self.lane_if and kind in self.lane_if:
                lane = self.lane_if[kind]
            if lane == "?":
                got = "?"
            elif lane in notify.LANE_HEAD:
                got = lane
            else:
                prio = self.prio_kw if isinstance(self.prio_kw, int) else (4 if self.prio_kw == "?" else 3)
                got = notify.lane_of(kind, prio=prio, url="x" if self.url else "")
            out.append((kind, got))
        return out

    def missing(self):
        """폰에 갈 수 있는데 칸이 빠진 (종류, 갈래) 들."""
        if {"about", "gist"} <= self.kws:
            return []
        return [(k, ln) for k, ln in self.lanes() if k not in notify.ACCT_KINDS and (ln in PHONE_LANES or ln == "?")]


def _callee_spec(path, func_node, aliases):
    """부르는 식 → (종류 자리 규칙, 제목 자리 번호, 래퍼 규칙|None) 또는 None."""
    spec = {"kind": (0, "kind", None), "title": 1, "issue": None}
    parts = [func_node]
    if isinstance(func_node, ast.BoolOp):                    # `(emit or notify.emit)(...)`
        parts = func_node.values
    for f in parts:
        if isinstance(f, ast.Attribute) and f.attr in EMIT_ATTRS and isinstance(f.value, ast.Name) and f.value.id == "notify":
            return spec, None
        if isinstance(f, ast.Name) and (f.id in EMIT_NAMES or f.id in aliases):
            # 래퍼가 이름을 쓰는 파일(`merge_worker.py` 의 `emit` 인자)은 아래 래퍼 규칙으로 간다
            if not any(p == path and n == f.id for w in WRAPPERS for p, n in w["callees"]):
                return spec, None
    name = ast.unparse(func_node) if isinstance(func_node, (ast.Name, ast.Attribute)) else ""
    for w in WRAPPERS:
        for p, n in w["callees"]:
            if n == name and (p is None or p == path):
                return {"kind": w["kind"], "title": w["title"], "issue": w["issue"]}, w
    return None


def _aliases(tree, par):
    """`send = emit or notify.emit` 꼴로 알림 함수를 다른 이름에 담는 대입 — {그 대입이 든 def(없으면 None): {이름}}.
    이름은 그 def 안에서만 알림 함수다(같은 이름이 다른 함수에선 딴 뜻의 인자일 수 있다)."""
    out = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and any(
                isinstance(x, ast.Attribute) and x.attr in EMIT_ATTRS and isinstance(x.value, ast.Name)
                and x.value.id == "notify" for x in ast.walk(n.value)):
            chain = _func_chain(n, par)
            out.setdefault(chain[0] if chain else None, set()).update(
                t.id for t in n.targets if isinstance(t, ast.Name))
    return out


def sites():
    """알림 호출 자리 전부."""
    out = []
    for path, src in _sources():
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        par, consts = _parents(tree), _module_consts(tree)
        alias_of = _aliases(tree, par)
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            chain = _func_chain(n, par)
            aliases = set(alias_of.get(None, ()))
            for fn in chain:
                aliases |= alias_of.get(fn, set())
            got = _callee_spec(path, n.func, aliases)
            if got is None:
                continue
            spec, wrapper = got
            kws, vals, unresolved, forwarded = set(), {}, False, set()
            for k in n.keywords:
                if k.arg is not None:
                    kws.add(k.arg)
                    vals[k.arg] = k.value
                else:
                    keys, unres, fwd = _splat(k.value, chain)
                    kws |= set(keys)
                    for kk, vv in keys.items():
                        vals.setdefault(kk, vv)
                    unresolved = unresolved or unres
                    if fwd:
                        forwarded.add(fwd)
            kpos, kkw, kdef = spec["kind"]
            if kpos == "fixed":
                kinds = [kkw]
            else:
                knode = n.args[kpos] if len(n.args) > kpos else vals.get(kkw)
                kinds = _resolve_kind(knode, chain, consts) if knode is not None else ([kdef] if kdef else None)
            lane_kw = None
            if "lane" in vals:
                v = vals["lane"]
                if isinstance(v, ast.Constant) and v.value is None:
                    lane_kw = None
                else:
                    lane_kw = v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else "?"
            prio_kw = None
            if "prio" in vals:
                v = vals["prio"]
                prio_kw = v.value if isinstance(v, ast.Constant) and isinstance(v.value, int) else "?"
            url = "url" in vals and not (isinstance(vals["url"], ast.Constant) and vals["url"].value in ("", None))
            tnode = n.args[spec["title"]] if len(n.args) > spec["title"] else vals.get("title")
            issue = spec["issue"]
            if issue is None:
                issue = "issue_id" in vals and not (isinstance(vals["issue_id"], ast.Constant)
                                                    and vals["issue_id"].value is None)
            out.append(Site(
                path=path, line=n.lineno, func=chain[0].name if chain else "<module>",
                kinds=None if unresolved else kinds, kws=kws, lane_kw=lane_kw, prio_kw=prio_kw, url=url,
                lane_if=(wrapper or {}).get("lane_if"), issue=issue, forwarded=forwarded, chain=chain,
                values=vals, title=ast.unparse(tnode) if tnode is not None else "", via=bool(wrapper)))
    return out


def _fmt(s):
    got = " ".join(f"kind={k} lane={ln}" for k, ln in s.missing())
    return f"{s.path}:{s.line} {s.func} {got} issue_id={'yes' if s.issue else 'no'} {s.title[:60]}"


def test_phone_lane_calls_pass_about_and_gist():
    """폰 갈래(답 필요·이상·결과)로 가는 종류 글자 호출은 `about=`·`gist=` 를 둘 다 준다."""
    bad = [_fmt(s) for s in sites() if s.kinds is not None and s.missing()]
    assert not bad, f"{len(bad)}곳이 about=·gist= 를 안 준다:\n" + "\n".join(bad)


def test_dynamic_list_is_current():
    """`DYNAMIC` 자리가 실제로 있고, 종류를 못 푸는 호출이 그 밖에 없다."""
    dyn = {}
    for s in sites():
        if s.kinds is None:
            dyn.setdefault(s.key, []).append(s.line)
    outside = {k: v for k, v in dyn.items() if k not in DYNAMIC}
    stale = sorted(k for k in DYNAMIC if k not in dyn)
    assert not outside, f"종류를 못 푸는 호출이 DYNAMIC 밖에 있다(래퍼면 안에서 칸을 넘기게 하고 적어라): {outside}"
    assert not stale, f"DYNAMIC 에 적혔지만 그 자리에 종류 못 푸는 호출이 없다: {stale}"
    for k, why in DYNAMIC.items():
        assert why.startswith((FORWARDS, "세션 길 — shape 가 이슈에서 짓는다", "꼴 대상 아님 — ")), (k, why)


def _forwards(s, name):
    """안쪽 호출이 `name` 칸을 실제로 넘기나 — 키워드로 주거나 `**kw`(인자) 를 그대로 넘긴다. 키워드 값이 맨 이름이면 그것이
    그 함수의 인자나 지역 변수여야 한다(없는 이름을 넘기는 오타를 잡는다)."""
    if s.forwarded:
        return True
    if name not in s.kws:
        return False
    v = s.values.get(name)
    if isinstance(v, ast.Name):
        for fn in s.chain:
            if v.id in _params(fn) or _local_assigns(fn, v.id):
                return True
        return False
    return True


def test_dynamic_wrappers_forward_about_gist():
    """까닭이 「안에서 about·gist 를 준다」인 래퍼는 안쪽 호출이 두 칸을 넘긴다 — 래퍼가 칸을 삼키면 부르는 자리의 칸이 샌다."""
    fwd = {k for k, why in DYNAMIC.items() if why.startswith(FORWARDS)}
    seen = set()
    bad = []
    for s in sites():
        if s.kinds is None and s.key in fwd:
            seen.add(s.key)
            for name in ("about", "gist"):
                if not _forwards(s, name):
                    bad.append(f"{s.path}:{s.line} {s.func} 이 {name} 를 안 넘긴다")
    assert seen == fwd, f"넘기는 래퍼로 적었는데 자리가 없다: {sorted(fwd - seen)}"
    assert not bad, "\n".join(bad)
