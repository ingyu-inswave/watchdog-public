"""draft_parity.py <처음 씨앗> <끝 씨앗> [shrink] — 시험의 가짜 서버(`_WORLD` 의 write·deliver·asked)와 진짜 `talkdraft.py` 에 같은 차례를 먹여 보이는 상태와
답을 견준다. 씨앗 하나가 40수 한 판이다. 관제소 디렉터리에서 `WATCHDOG_TRACKER_DB=<임시 자리>/t.db python3 tests/draft_parity.py 0 3000` 으로 돌린다(1분). 앞 120판은 `tests/test_draftsync_js.py` 가 돌린다. 갈리면 `shrink` 가 차례를 줄여 준다. `MUT='<글>=><글>'` 은 가짜를 망가뜨려
이 견주기가 잡는지 본다. 진짜 쪽은 DB·비밀값 규칙·디스크만 대역이고 규칙은 그대로다."""
import collections, contextlib, json, os, random, subprocess, sys, types
sys.path[:0] = ["tests", "."]
if "WATCHDOG_TRACKER_DB" not in os.environ:
    sys.exit("WATCHDOG_TRACKER_DB 를 임시 자리로 주고 돌린다")
import talkdraft as td
import test_draftsync_js as T
import ui

CLOCK = [0]
FID = [""]
td._ms = lambda: CLOCK[0]
td.tracker = types.SimpleNamespace(DB_PATH="/nonexistent/x/t.db", connect=lambda: types.SimpleNamespace(close=lambda: None), get=lambda c, i: 1,
                                   CHAT_DRAFT_STATES=td.tracker.CHAT_DRAFT_STATES)
td.on = lambda conn=None: True
td._verdict = lambda iid, texts=(), files=(): "secret" if any("SECRET" in t for _n, t in texts) else ""
td._unsent = lambda iid, st: set()
td._save = lambda iid, new: td._mem.__setitem__(int(iid), new)
td._bytes = lambda iid, fid, meta, small=False: (b"x", meta)
N = [0]
def _hex(n):
    N[0] += 1
    return f"{N[0]:0{2 * n}x}"
td.secrets = types.SimpleNamespace(token_hex=_hex)
T0 = 1_800_000_000_000


class Real:
    def __init__(self):
        for x in (td._mem, td._answers, td._runs):
            x.clear()
        td._base = td.base()
        N[0] = 0
        td._mem[1] = {**td.EMPTY, "rev": T0, "k": td._new_key()}
        self.views = [td.look(1)]

    def key(self, j):
        return self.views[j]["k"] if j is not None else ""

    def do(self, op):
        CLOCK[0] = T0 + op["at"]
        what = op["do"]
        if what == "file":
            st = td._mem[1]
            td._mem[1] = {**st, "files": {**st["files"], op["id"]: {"name": op["id"], "size": 1, "img": False, "type": "a/b", "at": td._ms(), "sent": 0}}}
            got = "file"
        elif what == "gone":
            st = td._mem[1]
            td._mem[1] = {**st, "files": {n: m for n, m in st["files"].items() if n != op["id"]}}
            got = "gone"
        elif what == "write":
            code, j = td.write(1, json.loads(json.dumps(op["d"])))
            got = [code, j.get("held", ""), sorted(j.get("gone", [])), bool(j.get("ok"))]
        else:
            f = {"text": op["text"], "draft": self.key(op["key"]), "dn": op["dn"], "scr": op["scr"], "pn": str(op["pn"]), "fids": ",".join(map(str, op["fids"]))}
            if op["dv"] is not None:
                f["dv"] = str(op["dv"])
            asked, went = what == "ask", []
            with td.sending(1, {n: [v] for n, v in f.items()}, [{"name": "img", "filename": x, "data": b"x"} for x in op["imgs"]]) as s:
                if s.refused:
                    code, j = s.refused
                elif asked:
                    code, j = s.done(409, {"error": "", "unknown": True})
                else:
                    went = sorted([x["filename"] for x in s.files] + [x for x in s.fields["fids"][0].split(",") if x])
                    code, j = s.done(200, {"ok": True, "mid": op["dn"]})
            got = [code, bool(j.get("spent")), bool(j.get("same")), sorted(j.get("gone", [])), went]
            if asked:
                got = [code == 200 or bool(j.get("same"))]
        self.views.append(td.look(1))
        return got

    def seen(self):
        return shape(self.views)


def shape(views):
    v, first = views[-1], {}
    for i, x in enumerate(views):
        first.setdefault(x["k"], i)
    return {"rev": v["rev"], "k": first[v["k"]], "t": v["t"], "s": v["s"], "f": [str(x["id"]) for x in v["f"]], "alt": (v["alt"] or {}).get("t"), "altkind": (v["alt"] or {}).get("kind"),
            "held": v["held"], "kind": v["kind"], "ago": v["ago"], "up": {n: [e["kind"], e["l"], e["ago"]] for n, e in sorted(v["up"].items())}}


BROKE = collections.Counter()


def contract(real, op, got, st0, gone_out):
    """새로 나간 보내기가 contract-v3 6절 S1~S4, 5절 첫 줄, 7절 끝 줄을 지켰나(진짜 쪽)"""
    a, b, own, text = real.views[-2], real.views[-1], [x for x in op["fids"] if str(x).startswith("d")], op["text"].strip()
    f0, f1, w = td._ids(a["f"]), td._ids(b["f"]), st0["w"]
    bad = {"S1": set(own) & set(f1) - (set(own) & gone_out), "S2": [x for x in f0 if x not in map(str, op["fids"]) and x not in f1], "S3": set(got[4]) & gone_out,
           "S4": [x for x in ((b["alt"] or {}).get("t") or "").split("\n\n") if text and x.strip() and x.strip() in text],
           "5절 같은 글": text and b["t"].strip() == text and not (w.get("scr") == op["scr"] and w["pn"] >= op["pn"]), "7절 rev": b["rev"] <= a["rev"]}
    for n, x in bad.items():
        BROKE["본 수"] += n == "S1"
        BROKE[n] += bool(x)
    gone_out |= set(x for x in got[4] if x.startswith("d"))


def play(seed):
    """진짜 쪽을 몰며 차례를 짓는다 — 화면이 아는 판과 열쇠는 앞서 본 판의 번호로 적어 두 쪽이 제 것으로 푼다"""
    r, real, ops, outs, at = random.Random(seed), Real(), [], [], 0
    went, gone_out = set(), set()
    files, dn, pressed, olds, words = [], 0, [], [], ["가", "가 나", "나", "가 나 다", "라"]
    S = [dict(scr=f"{i + 1:020x}", pn=0, j=0, t="", f=[], dev=f"dev{i}") for i in range(3)]
    def go(op):
        op["at"] = at
        ops.append(op)
        st0, fresh = td._mem[1], op["do"] == "send" and op["dn"] not in went
        outs.append([real.do(op), real.seen()])
        got = outs[-1][0]
        if fresh and got[0] == 200:
            went.add(op["dn"])
            contract(real, op, got, st0, gone_out)
        return got
    for _ in range(40):
        at += r.choice([0, 0, 1, 50, 700, 3000, 61000 if r.random() < .1 else 5])
        x, now, w = r.choice(S), len(real.views) - 1, r.random()
        if w < .10:
            fid = f"d{len(files) + 1:016x}"
            files.append(fid)
            go({"do": "file", "id": fid})
            x["f"] = x["f"] + [{"id": fid, "name": fid, "size": 1, "img": False, "type": ""}]
        elif w < .115 and files:
            go({"do": "gone", "id": r.choice(files)})
        elif w < .30:                                  # 화면이 지금 판을 받았다
            v = real.views[now]
            x["j"] = now
            if r.random() < .8:
                x["t"], x["f"] = v["t"], list(v["f"])
        elif w < .63 or not (x["t"].strip() or x["f"]) and w < .82:
            y = r.random()
            if y < .5:
                x["t"] = r.choice(["", " ", " 가 "] if r.random() < .15 else ["SECRET", "가SECRET"] if r.random() < .12 else words)
            elif y < .62:
                x["t"] = x["t"] + r.choice(words)
            elif y < .72 and x["f"]:
                x["f"] = [z for z in x["f"] if r.random() < .5]
            elif y < .78 and files:
                fid = r.choice(files)
                x["f"] = [z for z in x["f"] if z["id"] != fid] + [{"id": fid, "name": fid, "size": 1, "img": False, "type": ""}]
            elif y < .84:
                x["f"] = [z for z in x["f"] if z["id"] != 5] + [{"id": 5, "name": "그림", "size": 1, "img": False, "type": ""}]
            v = real.views[x["j"]]
            d = {"rev": v["rev"], "t": x["t"], "s": r.choice(["", "", "m1"]), "f": list(x["f"]), "ago": r.choice([0, 100]), "kind": r.choice(["phone", "desk"]), "scr": x["scr"], "pn": x["pn"]}
            if r.random() < .25:
                d["alt"] = r.choice([None, {"t": r.choice(words + ["나\n\n라", "SECRET"]), "kind": "desk", "ago": 0}, {"t": "가\n\n나 다", "kind": "phone", "ago": 5}])
            if r.random() < .15:
                d.update(dev=x["dev"], up=r.choice([[], [{"name": "a", "size": 1, "why": "up"}], [{"name": "b", "size": 2, "why": "big"}]]), over=r.choice([[], [r.choice(S)["dev"]]]))
            olds.append(d)
            if r.random() < .75 and go({"do": "write", "d": d})[0] == 200:
                x["j"] = len(real.views) - 1
        elif w < .66 and olds:                         # 늦게 닿은 옛 쓰기
            go({"do": "write", "d": r.choice(olds)})
        elif w < .85 and (x["t"].strip() or x["f"]):
            dn, x["pn"] = dn + 1, x["pn"] + 1
            p = {"do": "send", "text": x["t"], "fids": [z["id"] for z in x["f"]], "imgs": r.choice([[], [], [], [], ["새"]]), "key": x["j"] if r.random() < .93 else None, "dn": f"{dn:020x}",
                 "scr": x["scr"], "pn": x["pn"], "dv": real.views[x["j"]]["rev"] if r.random() < .93 else None}
            pressed.append(p)
            if r.random() < .7:
                x["t"], x["f"] = "", []
            y = r.random()
            if y < .15:                                # 누른 뒤에 같은 글(이나 이어 친 글)을 또 올렸고, 그 누름은 그 뒤에 닿는다
                at += 5
                d = {"rev": real.views[len(real.views) - 1]["rev"], "t": p["text"] + r.choice(["", "", " 더"]), "s": "", "f": [], "ago": 0, "kind": "desk", "scr": x["scr"], "pn": x["pn"] - r.choice([0, 0, 1])}
                go({"do": "write", "d": d})
            if y < .6:
                go(dict(p))
        elif w < .95 and pressed:                      # 늦게 닿은 누름, 되풀이, 물음
            go({**r.choice(pressed[-4:]), **({"do": "ask"} if r.random() < .3 else {})})
        else:                                          # 화면을 새로 열었다
            x.update(scr=f"{r.getrandbits(80):020x}", pn=0, j=now if r.random() < .8 else x["j"])
    return ops, outs


def replay(ops):
    real = Real()
    return [[real.do(o), real.seen()] for o in ops]


if os.environ.get("MUT"):
    _a, _b = os.environ["MUT"].split("=>", 1)
    assert T._WORLD.count(_a) == 1, (T._WORLD.count(_a), _a)
    T._WORLD = T._WORLD.replace(_a, _b)
JS = "var window = {};\n" + ui.DRAFTSYNC_JS + "\nvar SRC = '';\n" + T._WORLD[:T._WORLD.index("function FD(){}")] + r"""
P = window.WDDraft.pure;
var T0 = 1800000000000, rounds = JSON.parse(require('fs').readFileSync(0, 'utf8'));
console.log(JSON.stringify(rounds.map(function(ops){
  clock = T0; srv.keys = 0; srv.files = {}; reset();
  var views = [view()];
  return ops.map(function(op){
    clock = T0 + op.at; op = JSON.parse(JSON.stringify(op));
    var got, a, o, n;
    if (op.do === 'file') { srv.files[op.id] = op.id; got = 'file'; }
    else if (op.do === 'gone') { delete srv.files[op.id]; got = 'gone'; }
    else if (op.do === 'write') { a = write(op.d); got = [a[0], a[1].held || '', (a[1].gone || []).sort(), !!a[1].ok]; }
    else {
      o = {text: op.text, fids: op.fids, imgs: op.imgs, draft: op.key === null ? '' : views[op.key].k, dn: op.dn, scr: op.scr, pn: op.pn};
      if (op.dv !== null) o.dv = op.dv;
      if (op.do === 'ask') got = [asked(o).went];
      else { n = srv.went.length; a = deliver(o); got = [a[0], !!a[1].spent, !!a[1].same, (a[1].gone || []).sort(), n < srv.went.length ? srv.went[n].map(String).sort() : []]; }
    }
    views.push(view());
    return [got, views.map(function(v){ return {k: v.k}; }).reduce(function(r, v, i, l){ return i === l.length - 1 ? l.map(function(y){ return y.k; }).indexOf(v.k) : r; }, 0), views[views.length - 1]];
  });
})));
"""


def fake(rounds):
    p = subprocess.run(["node", "-e", "eval(require('fs').readFileSync(process.argv[1],'utf8'))", JSF], input=json.dumps(rounds), capture_output=True, text=True)
    assert p.returncode == 0, p.stderr[-3000:]
    out = []
    for ops in json.loads(p.stdout):
        out.append([[got, {"rev": v["rev"], "k": k, "t": v["t"], "s": v["s"], "f": [str(x["id"]) for x in v["f"]], "alt": (v["alt"] or {}).get("t"), "altkind": (v["alt"] or {}).get("kind"),
                          "held": v["held"], "kind": v["kind"], "ago": v["ago"], "up": {n: [e["kind"], e["l"], e["ago"]] for n, e in sorted(v["up"].items())}}] for got, k, v in ops])
    return out


def first(a, b):
    for i, (x, y) in enumerate(zip(a, b)):
        if json.loads(json.dumps(x)) != json.loads(json.dumps(y)):
            keys = [n for n in x[1] if json.loads(json.dumps(x[1][n])) != json.loads(json.dumps(y[1][n]))]
            return i, (["답"] if json.loads(json.dumps(x[0])) != y[0] else []) + keys, x, y
    return None


def shrink(ops, kind):
    """갈린 뒤를 버리고, 하나씩 빼도 같은 갈래로 갈리면 뺀다"""
    ops = ops[:first(replay(ops), fake([ops])[0])[0] + 1]
    go = True
    while go:
        go, tries = False, []
        for i in range(len(ops) - 1):
            t = [dict(o) for o in ops[:i] + ops[i + 1:]]
            if any(o.get("key") is not None and o.get("key") == i + 1 for o in t if "key" in o):
                continue
            for o in t:
                if o.get("key") is not None and o["key"] > i + 1:
                    o["key"] -= 1
            tries.append(t)
        for t, f in zip(tries, fake(tries) if tries else []):
            d = first(replay(t), f)
            if d and d[1] == kind:
                ops, go = t[:d[0] + 1], True
                break
    return ops


JSF = os.path.join(os.path.dirname(os.environ["WATCHDOG_TRACKER_DB"]), "draft-parity.js")
if __name__ == "__main__":
    with open(JSF, "w") as f:
        f.write(JS)
    lo, hi = int(sys.argv[1]), int(sys.argv[2])
    kinds, sample, n, tally = collections.Counter(), {}, 0, collections.Counter()
    for a in range(lo, hi, 500):
        got = [play(s) for s in range(a, min(a + 500, hi))]
        for s, (ops, outs), f in zip(range(a, hi), got, fake([g[0] for g in got])):
            n += len(ops)
            for o, x in zip(ops, outs):
                tally[o["do"] + " " + (json.dumps(x[0][:3]) if isinstance(x[0], list) else "")] += 1
            d = first(outs, f)
            if d:
                kinds[ops[d[0]]["do"] + " " + ",".join(d[1])] += 1
                sample.setdefault(ops[d[0]]["do"] + " " + ",".join(d[1]), (s, ops, d))
    print("계약", dict(BROKE))
    print("판", hi - lo, "수", n, "갈린 판", sum(kinds.values()), dict(kinds.most_common()))
    print(dict(tally.most_common()))
    if "shrink" in sys.argv:
        for k, (s, ops, d) in list(sample.items())[:int(sys.argv[4]) if len(sys.argv) > 4 else 3]:
            t = shrink(ops, d[1])
            i, _k, x, y = first(replay(t), fake([t])[0])
            print("──", k, "씨앗", s)
            for o in t:
                print("  ", json.dumps(o, ensure_ascii=False))
            print("  진짜", json.dumps(x, ensure_ascii=False), "\n  가짜", json.dumps(y, ensure_ascii=False))
