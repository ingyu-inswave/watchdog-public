"""web/map_layout.js(이슈 #20806) — 「전체 지도」 그림의 셈. 진짜 파일을 node 로 돌리고 글 폭은 고정 폭으로 잰다(한글 0.92, 그 밖 0.55 배).

지키는 것: 첫 문장의 수를 더하면 남은 이슈의 수다. 이름은 안 끝난 점을 덮지 않고 서로 겹치지 않는다. 되감은 날의 수는 하나씩 센 값과 같다.
이슈와 곳은 모두 지어낸 것이다. 그림의 모습은 여기서 재지 않는다(브라우저 몫). node 가 없으면 건너뛴다."""
import json
import re
import shutil
import subprocess

import pytest

import ui

_TOOLS = r"""
const ML = globalThis.MapLayout;
const text = ML.text((s, size) => [...s].reduce((w, c) => w + size * (c > '\u1100' ? .92 : .55), 0));
const dice = seed => () => (seed = seed * 16807 % 2147483647) / 2147483647;   /* 되풀이해도 같은 난수 */
const WORDS = ['시험과 게이트', '결정 알림', '회의록 정리', '폰 녹음과 보내기', '배포', '이슈 목록의 차례', '계정 한도', '지도 그림', '머지 줄 세우기', '화면 마크', '문서 찾기', 'PC 나누기와 부하'];
/* 지도를 짓는다. spec 은 곳마다 [이슈 수, 남은 수], loose 는 안 든 남은 이슈의 수, dust 는 이음 없는 끝난 이슈의 수 */
function world(spec, {loose = 0, dust = 0, days = 60, seed = 5} = {}) {
  const roll = dice(seed), n = [], e = [], m = [], t = {}, p = [], size = 41 * Math.sqrt(spec.reduce((s, q) => s + q[0], 0) + dust + 30) * 1.4;
  const add = (x, y, place, deg, open) => {
    const id = 20000 + n.length, born = +(roll() * days * .9).toFixed(2), done = open ? null : +Math.min(days, born + roll() * roll() * 30).toFixed(2);
    n.push([id, Math.round(x), Math.round(y), place, deg, open ? 1 + Math.floor(roll() * 3) : 0, born, done]);
    if (open || deg >= 14) t[id] = `목록 ${id} 화면이 늦게 뜨는 까닭 찾기`;
    return n.length - 1;
  };
  spec.forEach(([count, left], i) => {
    const far = size * Math.sqrt((i + .3) / spec.length) * .92, turn = i * 2.39996, cx = far * Math.cos(turn), cy = far * Math.sin(turn), first = n.length;
    p.push([i + 1, WORDS[i % WORDS.length] + (i < WORDS.length ? '' : ' ' + i), count]);
    for (let j = 0; j < count; j++) {
      const r = 41 * Math.sqrt(j + .5), a = j * 2.39996, open = Math.floor((j + 1) * left / count) > Math.floor(j * left / count);
      add(cx + r * Math.cos(a), cy + r * Math.sin(a), i + 1, Math.floor(roll() * roll() * 20) + 1, open);
      if (j) (roll() < .4 ? e : m).push(first + Math.floor(roll() * j), first + j);
    }
    if (i) m.push(Math.floor(roll() * first), first);
  });
  for (let j = 0; j < loose; j++) add(size * .8 + (j * 97 % 400) - 200, size * .85 + j * 62 - loose * 31, 0, 0, true);
  for (let j = 0; j < dust; j++) add(size * Math.sqrt(roll()) * Math.cos(j), size * Math.sqrt(roll()) * Math.sin(j), -1, 0, false);
  const at = new Date(Date.UTC(2026, 0, 5) + days * 864e5).toISOString().slice(0, 19);
  return {ok: true, at, made: at, scope: '', day0: '2026-01-05', size: Math.round(size), lone: [Math.round(size * .8), Math.round(size * .85), 543], n, e, m, p, t};
}
/* 열두 곳에 남은 이슈 60건, 안 든 10건, 다 끝난 스무 곳 */
const busy = () => world([[140, 20], [90, 12], [80, 8], [60, 5], [55, 4], [45, 3], [40, 2], [38, 2], [30, 1], [28, 1], [20, 1], [15, 1], ...Array.from({length: 20}, (_, i) => [70 - 2 * i, 0])], {loose: 10, dust: 300});
const SIZES = [[390, 700, true], [360, 640, true], [844, 390, true], [1280, 800, false]];
/* 폰의 위에는 첫 문장이, 아래에는 단추 줄이 있다 */
const padsOf = ([w, h, touch]) => touch ? w < h ? {t: 130, b: 60} : {r: 110} : {l: 230};
const blocksOf = ([w, h, touch]) => touch ? [{x: w - 124, y: h - 64, w: 124, h: 64}, ...w < h ? [{x: 0, y: 0, w, h: 120}] : []] : [{x: 0, y: 0, w: 400, h: 120}];
const paneOf = ([w, h, touch], cam, {uz = 1, t = 0} = {}) => ({w, h, touch, uz, k: cam.k, ox: w / 2 - cam.x * cam.k, oy: h / 2 - cam.y * cam.k, clip: {x0: 0, y0: t, x1: w, y1: h}});
const onPane = (plan, pane, id) => [plan.at[id][0] * pane.k + pane.ox, plan.at[id][1] * pane.k + pane.oy];
const gap = (b, [x, y]) => Math.hypot(Math.max(b.x - x, 0, x - b.x - b.w), Math.max(b.y - y, 0, y - b.y - b.h));
const overlap = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
const called = b => b.place >= 0 ? 'p' + b.place : 'i' + b.issue;
/* 이름의 흠. open 은 덮으면 안 되는 점 */
function flaws(model, plan, pane, names, open, blocks, past = false) {
  const out = [], {clip} = pane;
  names.forEach((a, i) => names.slice(i + 1).forEach(b => { if (overlap(a, b)) out.push(`겹침 ${called(a)} ${called(b)}`); }));
  /* 그리는 판에 한 점도 안 걸친 점은 안 보인다 */
  const drawn = open.filter(id => gap({x: 0, y: 0, w: pane.w, h: pane.h}, onPane(plan, pane, id)) < ML.radius(model, id, pane.k, past));
  for (const b of names) {
    for (const id of drawn) if (gap(b, onPane(plan, pane, id)) < ML.radius(model, id, pane.k, past)) out.push(`점을 덮음 ${called(b)} ${id}`);
    if (blocks.some(q => overlap(q, b))) out.push('단추에 닿음 ' + called(b));
    const inside = b.x >= clip.x0 && b.y >= clip.y0 && b.x + b.w <= clip.x1 && b.y + b.h <= clip.y1, outside = b.x > clip.x1 || b.y > clip.y1 || b.x + b.w < clip.x0 || b.y + b.h < clip.y0;
    if (!inside && !outside) out.push('화면 끝에 잘림 ' + called(b));
    if (![b.x, b.y, b.w, b.h, b.tx, b.ty, b.cx].every(Number.isFinite)) out.push('숫자가 아님 ' + called(b));
    if (text.wide(b.text, b.font) + b.tx > b.x + b.w) out.push('네모 밖의 글 ' + called(b));
  }
  return out;
}
/* 상태 하나를 세우고 [이름들, 흠] */
function show(model, plan, screen, cam, state, {uz, t, prev, blocks = blocksOf(screen)} = {}) {
  const pane = paneOf(screen, cam, {uz, t}), want = ML.wanted(model, plan, pane, state), names = ML.place(want, pane, text, {blocks, prev});
  const past = state.day !== undefined && state.chosen === undefined;
  const open = past ? ML.past(model, state.day).open : state.chosen === undefined ? model.open : [state.chosen, ...model.near(state.chosen).filter(id => model.get(id).open)];
  return {names, want, pane, flaws: flaws(model, plan, pane, names, open, blocks, past)};
}
"""


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — map_layout.js 동작 검사를 건너뛴다")
    js = "\n;\n".join([str(ui.MAP_LAYOUT_JS), _TOOLS, "console.log(JSON.stringify((() => {" + body + "})() ?? null));"])
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


# ── 첫 문장 ──────────────────────────────────────────────────────────

_SENTENCES = {
    "여러 곳": ("[[40, 9], [30, 5], [20, 2], [15, 1], [30, 0], [20, 0]], {loose: 3}",
              "남은 20건은 시험과 게이트에 9건, 결정 알림에 5건, 다른 2곳에 3건 있고, 3건은 어느 곳에도 안 들었다. 흐린 2곳은 다 끝났다.", [1, 2, 0]),
    "세 곳": ("[[40, 9], [30, 5], [20, 2]]", "남은 16건은 시험과 게이트에 9건, 결정 알림에 5건, 다른 1곳에 2건 있다.", [1, 2]),
    "두 곳": ("[[30, 5], [40, 9], [20, 0]], {loose: 2}", "남은 16건은 결정 알림에 9건, 시험과 게이트에 5건 있고, 2건은 어느 곳에도 안 들었다. 흐린 1곳은 다 끝났다.", [2, 1, 0]),
    "한 곳": ("[[30, 5], [40, 0]], {loose: 2}", "남은 7건은 시험과 게이트에 5건 있고, 2건은 어느 곳에도 안 들었다. 흐린 1곳은 다 끝났다.", [1, 0]),
    "한 곳에 모두": ("[[30, 5], [40, 0]]", "남은 5건은 모두 시험과 게이트에 있다. 흐린 1곳은 다 끝났다.", [1]),
    "곳에는 없고 안 든 것만": ("[[30, 0], [40, 0]], {loose: 4}", "남은 4건은 어느 곳에도 안 들었다. 흐린 2곳은 다 끝났다.", [0]),
    "안 든 것과 끝난 곳이 없음": ("[[40, 9], [30, 5]]", "남은 14건은 시험과 게이트에 9건, 결정 알림에 5건 있다.", [1, 2]),
    "남은 것이 없음": ("[[30, 0], [40, 0]], {dust: 5}", "남은 이슈가 없다.", []),
    "이름 난 곳이 없음": ("[], {loose: 5, dust: 9}", "남은 이슈는 5건이다.", []),
    "아무것도 없음": ("[]", "남은 이슈가 없다.", []),
}


@pytest.mark.parametrize("name", _SENTENCES)
def test_the_first_sentence_says_every_open_issue_once(name):
    """글에 적힌 수(「N건」)와 토막이 든 수를 따로 더해, 답의 상태를 하나씩 센 값과 견준다."""
    spec, sentence, places = _SENTENCES[name]
    pieces, counted = _run(f"const a = world({spec}); return [ML.model(a).sentence, a.n.filter(q => q[5]).length];")
    said = "".join(q["text"] for q in pieces)
    assert said == sentence
    assert [q["place"] for q in pieces if "place" in q] == places
    assert sum(q.get("n", 0) for q in pieces) == counted
    total, *parts = [int(v) for v in re.findall(r"(\d+)건", said)] or [0]
    assert total == counted and (not parts or sum(parts) == counted)


# ── 모형 ─────────────────────────────────────────────────────────────

_SMALL = """const a = {ok: true, at: '2026-01-15T12:00:00', day0: '2026-01-05', p: [[7, '배포', 9], [3, '문서', 5], [9, '저장소 밖', 30]], t: {11: '가', 12: '나'},
  n: [[11, 0, 0, 3, 12, 2, 1, null], [12, 10, 0, 3, 5, 3, 2, null], [13, 20, 0, 3, 14, 0, 0, 4], [14, 0, 50, 7, 13, 0, 0, 3], [15, 9, 50, 7, 5, 0, 0, 3],
      [16, 90, 90, 0, 0, 1, 5, null], [17, 60, 60, -1, 1, 0, 1, 2]],
  e: [0, 1, 2, 3], m: [0, 2, 3, 4, 1, 4, 0, 6]}, model = ML.model(a);"""


def test_the_model_groups_dots_by_place():
    """점이 하나도 없는 곳(9, 다른 저장소의 것)은 서지 않는다. 크기는 거르기 전의 수라 선 이슈의 수와 다를 수 있다."""
    got = _run(_SMALL + "return [model.places, model.loose, model.placeOf(9), model.placeOf(0).id, [12, 13].map(model.get), model.now];")
    assert got[0] == [{"id": 3, "name": "문서", "size": 5, "ids": [11, 12, 13], "open": [11, 12], "left": 2, "done": False},
                      {"id": 7, "name": "배포", "size": 9, "ids": [14, 15], "open": [], "left": 0, "done": True}]
    assert got[1] == {"id": 0, "name": "어느 곳에도 안 든 이슈", "size": 1, "ids": [16], "open": [16], "left": 1, "done": False}
    assert got[2:4] == [None, 0]
    assert [(q["state"], q["open"], q["done"]) for q in got[4]] == [("hold", True, None), ("done", False, 4)]
    assert got[5] == 10.5


def test_an_issue_of_an_unlisted_place_is_loose_while_open():
    """목록에 없는 곳을 말하는 줄이 와도 첫 문장의 합이 어긋나지 않는다."""
    got = _run(_SMALL.replace("[11, 0, 0, 3,", "[11, 0, 0, 8,").replace("[13, 20, 0, 3,", "[13, 20, 0, 8,") + "return [model.get(11).place, model.get(13).place, model.loose.open, model.sentence.reduce((n, q) => n + (q.n || 0), 0)];")
    assert got == [0, -1, [11, 16], 3]


def test_the_model_knows_neighbours_and_the_lines_to_draw():
    """14-15 는 다 끝난 곳 안, 11-12·11-13 은 남은 곳 안이다. 13-14 와 12-15 는 곳을 건너고 두 끝의 이웃이 다섯 이상이다. 11-17 의 17 은 어느 곳도 아니다."""
    got = _run(_SMALL + "return [model.lines, model.near(11), [...model.own(11)], model.near(16), model.near(999)];")
    assert got[0] == {"bright": [[11, 12], [11, 13]], "pale": [[14, 15]], "strong": [[11, 13]], "across": [[13, 14], [12, 15]]}
    assert got[1:] == [[12, 13, 17], [12], [], []]


def test_a_pair_across_places_needs_five_neighbours_on_both_ends():
    assert _run(_SMALL.replace("[15, 9, 50, 7, 5,", "[15, 9, 50, 7, 4,") + "return model.lines.across;") == [[13, 14]]


def test_every_dot_is_open_bright_or_pale():
    got = _run("""const a = busy(), model = ML.model(a), {open, bright, pale} = model, lively = new Set(a.n.filter(q => q[5]).map(q => q[3])), row = new Map(a.n.map(q => [q[0], q]));
      const rising = ids => ids.every((id, i) => !i || row.get(ids[i - 1])[4] <= row.get(id)[4]);
      return [new Set([...open, ...bright, ...pale]).size === a.n.length && open.length + bright.length + pale.length === a.n.length,
        bright.every(id => lively.has(row.get(id)[3])), pale.some(id => lively.has(row.get(id)[3])), [open, bright, pale].every(rising), open.length];""")
    assert got == [True, True, False, True, 70]


def test_titles_that_come_later_are_added():
    assert _run(_SMALL + "const was = model.title(13); model.learn({13: '다'}); return [was, model.title(13), model.title(11)];") == ["", "다", "가"]


# ── 차례 ─────────────────────────────────────────────────────────────

def test_keys_go_to_the_places_with_the_most_left():
    got = _run("""const id = q => q && q.id, of = model => [1, 2, 3, 4, 5, 6, 7, 8, 9].map(n => id(ML.byKey(model, n)));
      return [of(ML.model(world([[20, 0], [30, 2], [40, 9], [50, 2]], {loose: 3}))), of(ML.model(world([[30, 2]]))), of(ML.model(world(Array.from({length: 11}, () => [20, 1])))).length];""")
    assert got == [[3, 4, 2, None, None, None, None, None, 0], [1] + [None] * 8, 9]


def test_j_and_k_go_round_place_by_place():
    """곳마다 모여서 한 바퀴를 돌고, 끝에서 처음으로 온다. 고른 것이 없으면 j 는 처음, k 는 끝이다."""
    got = _run("""const model = ML.model(busy()), seen = []; let id = -1;
      do { id = ML.step(model, id, 1); seen.push(id); } while (seen.length < 100 && ML.step(model, id, 1) !== seen[0]);
      const runs = seen.map(q => model.get(q).place).filter((p, i, all) => p !== all[i - 1]);
      return [seen.length, new Set(seen).size, runs, ML.step(model, -1, -1) === seen.at(-1), seen.every((q, i) => ML.step(model, q, -1) === seen.at(i - 1))];""")
    assert got == [70, 70, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 0], True, True]


def test_j_and_k_stay_inside_the_chosen_place():
    got = _run("""const model = ML.model(busy()), walk = (place, n) => { const out = []; let id = -1; while (out.length < n) out.push(id = ML.step(model, id, 1, place)); return out; };
      const four = walk(4, 6), done = model.places.find(p => p.done).id;
      return [new Set(four).size, four.every(id => model.get(id).place === 4), four[5] === four[0], ML.step(model, -1, 1, done) === model.round[0], ML.step(ML.model(world([[9, 0]])), -1, 1)];""")
    assert got == [5, True, True, True, -1]


# ── 자리와 카메라 ────────────────────────────────────────────────────

def test_the_map_takes_the_shape_of_the_pane():
    got = _run("""const model = ML.model(busy()), raw = ML.layout(model, {w: 600, h: 600, touch: false}).box, base = (raw.x1 - raw.x0) / 1.3 / (raw.y1 - raw.y0);
      return SIZES.map(([w, h, touch]) => { const {box} = ML.layout(model, {w, h, touch}); return +((box.x1 - box.x0) / (box.y1 - box.y0) / base).toFixed(3); });""")
    assert got == [round(1 / 1.5, 3), round(1 / 1.5, 3), 2.3, 1.3]


def test_the_first_camera_keeps_the_picture_off_the_text_and_buttons():
    got = _run("""const model = ML.model(busy());
      return SIZES.map(s => { const [w, h, touch] = s, plan = ML.layout(model, {w, h, touch}), p = {l: 0, t: 0, r: 0, b: 0, ...padsOf(s)}, pane = paneOf(s, ML.home(plan, p)), {box} = plan;
        const l = box.x0 * pane.k + pane.ox - p.l, r = w - p.r - (box.x1 * pane.k + pane.ox), t = box.y0 * pane.k + pane.oy - p.t, b = h - p.b - (box.y1 * pane.k + pane.oy);
        return [Math.min(l, r, t, b) >= 7.9, Math.min(l, t) < 20.1, Math.abs(l - r) < .1 && Math.abs(t - b + 10) < .1]; });""")
    assert got == [[True, True, True]] * 4


def test_every_open_dot_of_a_place_is_in_view():
    """곳마다, 화면 넷에서. 위 56px 은 떠 있는 글의 자리다. 둘레에는 제목이 설 자리가 남는다."""
    got = _run("""const model = ML.model(busy()), out = []; let tightest = 1e9;
      for (const s of SIZES) { const [w, h, touch] = s, plan = ML.layout(model, {w, h, touch});
        for (const p of [...model.places, model.loose]) { const cam = ML.toPlace(model, plan, p.id, {t: 56}), pane = paneOf(s, cam);
          for (const id of p.left ? p.open : p.ids) { const [x, y] = onPane(plan, pane, id), room = Math.min(x, w - x, y - 56, h - y); tightest = Math.min(tightest, room); if (room < 20) out.push([w, p.id, id]); }
          if (!ML.stays(model, plan, p.id, cam, {t: 56})) out.push(['바로 풀림', w, p.id]); } }
      return [out.slice(0, 5), tightest > 20];""")
    assert got == [[], True]


def test_a_place_lets_go_when_the_camera_leaves_it():
    got = _run("""const model = ML.model(busy()), s = SIZES[0], plan = ML.layout(model, {w: 390, h: 700, touch: true}), i = {t: 56}, cam = ML.toPlace(model, plan, 2, i), a = plan.areas.get(2);
      const stays = more => ML.stays(model, plan, 2, {...cam, ...more}, i);
      return [stays({x: cam.x + 20 / cam.k}), stays({k: cam.k * 1.5}), stays({x: a.x1 + 100 / cam.k}), stays({y: a.y0 - 200 / cam.k}), stays({k: plan.whole})];""")
    assert got == [True, True, False, False, False]


def test_an_issue_comes_to_the_middle_of_what_is_not_covered():
    """카드가 아래 200px 을 가리면 그 위의 가운데다. fly 로 바꾸면 이슈의 자리 그대로다."""
    got = _run("""const model = ML.model(busy()), plan = ML.layout(model, {w: 390, h: 700, touch: true}), id = model.round[3], i = {b: 200}, cam = ML.toIssue(model, plan, id, i), fly = ML.forFly(cam, i);
      const lone = ML.toIssue(model, plan, model.loose.open[0], i);
      return [onPane(plan, paneOf(SIZES[0], cam), id).map(v => +v.toFixed(3)), Math.hypot(fly.x - plan.at[id][0], fly.y - plan.at[id][1]) < 1e-6, [cam, lone].every(c => c.k >= plan.whole * 2.399 && c.k <= plan.whole * 9.001)];""")
    assert got == [[195, 250], True, True]


# ── 점 ───────────────────────────────────────────────────────────────

def test_dots_grow_slower_than_the_zoom_and_open_ones_stay_pressable():
    got = _run(_SMALL + """const r = (id, k, past) => ML.radius(model, id, k, past), at = [.05, .1, .2, .4, .8].map(k => r(13, k));
      return [at.every((v, i) => !i || v > at[i - 1] && v < 2 * at[i - 1]), r(16, .05), r(16, .05, true), r(17, .01), r(13, 4), r(13, .2) > r(15, .2), ML.tone(model, 13, false) > ML.tone(model, 15, false), ML.tone(model, 13, true)];""")
    assert got == [True, 3, 0.9, 0.9, 30, True, True, 0.5]


# ── 이름 ─────────────────────────────────────────────────────────────

def test_names_never_cover_an_open_dot_or_each_other():
    """화면 넷에서 첫 그림, 다가간 그림(배율 다섯에 자리 다섯), 곳마다, 고른 이슈 여럿, 되감은 날 여럿을 본다. 세운 이름의 수도 함께 내 빈 통과를 막는다."""
    got = _run("""const model = ML.model(busy()), out = [], stood = {first: [], zoomed: 0, place: 0, picked: 0, past: 0};
      model.learn(Object.fromEntries(model.ids.map(id => [id, `목록 ${id} 화면이 늦게 뜨는 까닭 찾기`])));
      for (const s of SIZES) { const [w, h, touch] = s, plan = ML.layout(model, {w, h, touch}), home = ML.home(plan, padsOf(s));
        const look = (what, cam, state, more) => { const got = show(model, plan, s, cam, state, more); out.push(...got.flaws.map(f => `${what} ${w}x${h} ${f}`)); return got.names.length; };
        stood.first.push(look('첫 그림', home, {}));
        look('큰 글자', home, {}, {uz: 1.4});
        for (const zoom of [1.6, 2, 3, 5, 11]) for (const id of [...model.open.slice(0, 4), model.pale[0]]) stood.zoomed += look('다가감', {x: plan.at[id][0], y: plan.at[id][1], k: home.k * zoom}, {});
        for (const p of [...model.places, model.loose]) for (const zoom of [1, 1.7]) { const cam = ML.toPlace(model, plan, p.id, {t: 56}); stood.place += look('곳 ' + p.id, {...cam, k: cam.k * zoom}, {place: p.id}, {t: 56}); }
        for (const id of [...model.round.slice(0, 12), ...model.bright.slice(-12), ...model.pale.slice(-6)]) stood.picked += look('고름', ML.toIssue(model, plan, id, {t: 56}), {chosen: id}, {t: 56});
        for (let day = 3; day <= model.now; day += 7.5) stood.past += look('되감기', home, {day}); }
      return [out.slice(0, 6), stood];""")
    assert got[0] == []
    first, rest = got[1].pop("first"), got[1]
    assert min(first) >= 13 and all(n > 100 for n in rest.values()), got[1]


def test_every_place_with_open_issues_is_named_at_first_view():
    """남은 일이 있는 곳 열둘과 안 든 무리. 다 끝난 곳은 자리가 나는 대로라 넓은 화면에서만 본다."""
    got = _run("""const model = ML.model(busy());
      return SIZES.map(s => { const plan = ML.layout(model, {w: s[0], h: s[1], touch: s[2]}), {names} = show(model, plan, s, ML.home(plan, padsOf(s)), {});
        const left = names.filter(b => !b.quiet); return [left.map(b => b.place).sort((a, b) => a - b), left.every(b => b.count === String(model.placeOf(b.place).left)), names.length > left.length]; });""")
    assert [q[:2] for q in got] == [[list(range(13)), True]] * 4
    assert got[3][2]


_DRAG = """const model = ML.model(busy()), DIRS = [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [-1, 1], [1, -1], [-1, -1]];
  const open = [...model.places.filter(p => p.left).map(p => p.id), 0];
  const inView = (plan, pane, id) => { const a = plan.areas.get(id), c = pane.clip; return toX(a.x1) > c.x0 && toX(a.x0) < c.x1 && toY(a.y1) > c.y0 && toY(a.y0) < c.y1;
    function toX(x) { return x * pane.k + pane.ox; } function toY(y) { return y * pane.k + pane.oy; } };
  const seen = ({clip}, b) => b.x >= clip.x0 && b.y >= clip.y0 && b.x + b.w <= clip.x1 && b.y + b.h <= clip.y1;
  const dragged = (home, [dx, dy], px) => ({...home, x: home.x + dx * px / home.k, y: home.y + dy * px / home.k});
"""


def test_an_open_place_in_view_keeps_its_name_while_dragged():
    """화면 넷에서 첫 그림과, 거기서 여덟 쪽으로 5px 씩 80px 까지 끈 자리. 남은 곳과 안 든 무리는 덩이가 조금이라도 보이면 보이는 이름이 있다.
    새로 놓을 때도, 앞 그림을 이어 줄 때도 그렇다."""
    got = _run(_DRAG + """const out = []; let frames = 0;
      for (const s of SIZES) { const plan = ML.layout(model, {w: s[0], h: s[1], touch: s[2]}), home = ML.home(plan, padsOf(s));
        for (const d of DIRS) { let prev = [];
          for (let px = 0; px <= 80; px += 5) { const cam = dragged(home, d, px), fresh = show(model, plan, s, cam, {}), chain = show(model, plan, s, cam, {}, {prev}); prev = chain.names; frames++;
            for (const [how, got] of [['새로', fresh], ['이어', chain]]) { out.push(...got.flaws);
              for (const id of open) if (inView(plan, got.pane, id) && !got.names.some(b => b.place === id && seen(got.pane, b))) out.push(`${s[0]} ${d} ${px} ${how} 곳 ${id} 이름 없음`); } } } }
      return [out.slice(0, 5), out.length, frames];""")
    assert got == [[], 0, 544]


def test_a_drag_there_and_back_gives_the_first_picture_and_names_rarely_move():
    """1px 씩 60px 끌고 돌아온다. 돌아오면 이름의 글과 자리가 처음과 같고, 가는 동안 한 이름이 자리를 바꾸는 것은 몇 번 안 된다."""
    got = _run(_DRAG + """const diff = [], often = []; let moved = 0;
      const picture = got => got.names.map(b => `${called(b)} ${b.text} ${Math.round(b.x)} ${Math.round(b.y)}`).sort();
      for (const s of SIZES) { const plan = ML.layout(model, {w: s[0], h: s[1], touch: s[2]}), home = ML.home(plan, padsOf(s));
        for (const d of DIRS) { const first = show(model, plan, s, home, {}), times = new Map(); let cur = first;
          for (let i = 1; i <= 120; i++) { const next = show(model, plan, s, dragged(home, d, i <= 60 ? i : 120 - i), {}, {prev: cur.names});
            for (const b of next.names) { const a = cur.names.find(q => called(q) === called(b)); if (a && a.slot !== b.slot) times.set(called(b), (times.get(called(b)) || 0) + 1); }
            cur = next; }
          const was = picture(first), now = picture(cur), other = [...was.filter(q => !now.includes(q)), ...now.filter(q => !was.includes(q))];
          if (other.length) diff.push(`${s[0]} ${d} ${other.slice(0, 2)}`);
          for (const [name, n] of times) { moved += n; if (n > 6) often.push(`${s[0]} ${d} ${name} ${n}`); } } }
      return [diff.slice(0, 5), diff.length, often.slice(0, 5), moved > 0];""")
    assert got == [[], 0, [], True]


_PANE = "const pane = {w: 400, h: 600, k: 1, ox: 0, oy: 0, clip: {x0: 0, y0: 0, x1: 400, y1: 600}};\n"
_CLUMP = _PANE + """const clump = {issue: -1, place: 1, text: '덩이 이름', count: '5', size: 14, bold: 700, quiet: false, rank: 2, weight: 1, width: 260, air: 1, over: false, rim: true, seen: true,
    area: {x0: 150, y0: 100, x1: 250, y1: 500}};
  const put = (blocks, prev) => ML.place({items: [clump], dots: [], soft: [], max: 5, missing: []}, pane, text, {blocks, prev})[0];
"""


def test_a_name_that_must_move_takes_the_nearest_full_spot():
    """덩이 밑의 왼쪽 끝만 가린다. 400px 위의 자리가 아니라 바로 옆으로 비켜 선다."""
    got = _run(_CLUMP + """const a = put([]), b = put([{x: a.x, y: a.y, w: 6, h: a.h}], [a]);
      return [a.y > 500, b.y === a.y, b.x - a.x, b.text === a.text];""")
    assert got[:2] == [True, True] and 0 < got[2] <= 24 and got[3] is True


def test_a_shortened_or_apart_name_goes_back_to_a_full_spot():
    """곁자리 열셋(밑, 위, 옆)을 모두 막으면 줄이거나 떨어져 선다. 막은 것이 사라지면 처음 자리로 돌아온다. 이어 받은 자리를 붙들지 않는다."""
    got = _run(_CLUMP + """const first = put([]), walls = [{x: 0, y: 30, w: 400, h: 72}, {x: 0, y: 500, w: 400, h: 60}, {x: 0, y: 100, w: 149, h: 400}, {x: 251, y: 100, w: 149, h: 400}];
      const apart = put(walls, [first]), back = put([], [apart]), born = put([], [put(walls)]);   /* born 은 처음부터 막힌 채 선 이름이라 돌아갈 자리를 모른다 */
      return [apart.slot >= 13, back.slot === first.slot, back.tie, born.slot === first.slot];""")
    assert got == [True, True, None, True]


def test_a_clump_name_stands_beside_it_in_full_when_under_and_over_are_taken():
    """밑과 위를 가리면 줄이지 않고 덩이 옆에 선다. 줄은 긋지 않는다."""
    got = _run(_CLUMP + """const a = put([]), b = put([{x: 0, y: 30, w: 400, h: 72}, {x: 0, y: 500, w: 400, h: 60}]);
      return [b.slot < 13, b.tie, b.x >= 250 || b.x + b.w <= 150, b.y + b.h > 100 && b.y < 500];   /* 13부터는 줄인 이름과 먼 자리다 */""")
    assert got == [True, None, True, True]


def test_a_finished_place_is_named_over_its_clump_and_an_open_one_under_it():
    got = _run("""const model = ML.model(world([[60, 6], [60, 0]])), s = SIZES[3], plan = ML.layout(model, {w: 1280, h: 800, touch: false}), {names, pane} = show(model, plan, s, ML.home(plan, {}), {}, {blocks: []});
      const rows = id => { const a = plan.areas.get(id), b = names.find(q => q.place === id); return [b.ty > a.y0 * pane.k + pane.oy && b.ty < a.y1 * pane.k + pane.oy, b.y > a.y1 * pane.k + pane.oy, b.y - (a.y1 * pane.k + pane.oy) < 36, b.quiet]; };
      return [rows(1), rows(2)];""")
    assert got == [[False, True, True, False], [True, False, True, True]]


def test_a_standing_name_stays_while_the_picture_is_dragged():
    """2px 씩 서른 번 끈다. 화면 끝에 닿지 않은 이름은 하나도 안 빠지고, 점에서 본 자리도 그대로다. 남은 곳의 이름은 화면 안으로 당겨져 미끄러지니,
    거기에 깔린 이름과, 줄였거나 떨어져 섰다가
    곁이 비어 돌아간 곳의 이름은 뺀다."""
    got = _run("""const model = ML.model(busy()), out = []; let kept = 0;
      for (const s of SIZES) { const [w, h, touch] = s, plan = ML.layout(model, {w, h, touch}), home = ML.home(plan, padsOf(s));
        const views = [[home, {}], [{...home, k: home.k * 2.5}, {}], [ML.toPlace(model, plan, 1, {t: 56}), {place: 1}]];
        for (const [cam, state] of views) { let prev = show(model, plan, s, cam, state, {blocks: []});
          for (let step = 1; step <= 30; step++) { const next = show(model, plan, s, {...cam, x: cam.x + step * 2 / cam.k, y: cam.y + step / cam.k}, state, {blocks: [], prev: prev.names});
            for (const a of prev.names) { if (Math.min(a.x, a.y, w - a.x - a.w, h - a.y - a.h) < 8) continue;
              const b = next.names.find(q => called(q) === called(a)), pusher = next.names.find(q => q !== b && q.place >= 0 && overlap(q, {...a, x: a.x - 2, y: a.y - 1}));
              if (pusher || a.place >= 0 && a.slot >= 13 && b && b.slot < 13) continue; if (!b) out.push(`${w} ${called(a)} 빠짐 ${step}`); else if (Math.hypot(b.x - a.x + 2, b.y - a.y + 1) > .01) out.push(`${w} ${called(a)} 옮김 ${step}`); else kept++; }
            prev = next; } } }
      return [out.slice(0, 5), kept > 3000];""")
    assert got == [[], True]


def test_a_newcomer_does_not_push_out_a_standing_name():
    """둘이 한 자리를 다투면 먼저 서 있던 쪽이다. 배율이 바뀌는 동안에도 그렇다. 처음이면 무거운 쪽이다."""
    got = _run("""const item = (issue, weight) => ({issue, place: -1, text: '이름 ' + issue, count: '', size: 12, bold: 500, quiet: false, rank: 1, weight, width: 200, air: 1, x: 40, y: 50, r: 3});
      const want = items => ({items, dots: [], soft: [], max: 1, missing: []}), pane = {w: 200, h: 100, k: 1, ox: 0, oy: 0, clip: {x0: 0, y0: 0, x1: 200, y1: 100}};
      const light = ML.place(want([item(1, 1)]), pane, text), both = want([item(1, 1), item(2, 9)]);
      return [ML.place(both, pane, text).map(b => b.issue), ...[1, 1.05].map(k => ML.place(both, {...pane, k}, text, {prev: light}).map(b => b.issue))];""")
    assert got == [[2], [1], [1]]


def test_the_letters_follow_the_text_size_setting():
    """글자 크기를 키우면 이름의 글꼴과 네모가 함께 커진다. 점은 그대로다."""
    got = _run("""const model = ML.model(busy()), s = SIZES[3], plan = ML.layout(model, {w: 1280, h: 800, touch: false}), of = uz => show(model, plan, s, ML.home(plan, {}), {}, {uz}).names.find(b => b.place === 1);
      const [a, b] = [of(1), of(1.5)]; return [a.font, b.font, +(b.h / a.h).toFixed(3), a.text === b.text];""")
    assert got == [[14, 700], [21, 700], 1.5, True]


def test_titles_come_as_the_picture_gets_closer():
    """전체에서는 곳의 이름만, 다가가면 남은 이슈, 더 다가가면 끝난 큰 점부터 제목이 선다."""
    got = _run("""const model = ML.model(busy()), s = SIZES[3], plan = ML.layout(model, {w: 1280, h: 800, touch: false}), home = ML.home(plan, {}), [x, y] = plan.at[model.placeOf(1).open[0]];
      return [1, 2.2, 3.5, 8].map(zoom => { const {items} = ML.wanted(model, plan, paneOf(s, {x, y, k: plan.whole * zoom})), of = q => q.issue === -1 ? '곳' : model.get(q.issue).open ? '남은 것' : '끝난 것';
        const done = items.filter(q => q.issue !== -1 && !model.get(q.issue).open).map(q => model.get(q.issue).deg); return [[...new Set(items.map(of))].sort(), done.length ? Math.min(...done) >= 14 : null]; });""")
    assert got == [[["곳"], None], [["곳", "남은 것"], None], [["곳", "끝난 것", "남은 것"], True], [["끝난 것", "남은 것"], True]]


def test_a_title_without_room_beside_its_dot_stands_apart_with_a_line():
    """곁의 네 자리를 안 끝난 점으로 막는다. 줄은 점의 가장자리에서 이름의 네모까지다."""
    got = _run("""const pane = {w: 400, h: 300, k: 1, ox: 0, oy: 0, clip: {x0: 0, y0: 0, x1: 400, y1: 300}}, dots = [[200, 150], [212, 150], [188, 150], [200, 136], [200, 164]].map(([x, y]) => ({x, y, r: 4}));
      const item = lead => ({issue: 5, place: -1, text: '떨어져 서는 제목', count: '', size: 12, bold: 600, quiet: false, rank: 1, weight: 1, width: 200, air: 1, x: 200, y: 150, r: 4, lead});
      const put = lead => ML.place({items: [item(lead)], dots, soft: [], max: 5, missing: []}, pane, text), [b] = put(true), [from, to] = b.tie;
      return [put(false).length, +Math.hypot(from[0] - 200, from[1] - 150).toFixed(3), gap(b, to), dots.every(d => gap(b, [d.x, d.y]) >= d.r)];""")
    assert got == [0, 5, 0, True]


def test_a_line_never_runs_through_another_name():
    got = _run("""const model = ML.model(busy()), out = []; let ties = 0;
      const cut = (tie, b) => Array.from({length: 101}, (_, i) => i / 100).some(e => gap(b, [tie[0][0] + (tie[1][0] - tie[0][0]) * e, tie[0][1] + (tie[1][1] - tie[0][1]) * e]) === 0);
      for (const s of SIZES) { const plan = ML.layout(model, {w: s[0], h: s[1], touch: s[2]});
        for (const [cam, state] of [[ML.home(plan, padsOf(s)), {}], ...[1, 2, 3].map(place => [ML.toPlace(model, plan, place, {t: 56}), {place}])]) { const {names} = show(model, plan, s, cam, state);
          for (const a of names) if (a.tie) { ties++; for (const b of names) if (b !== a && cut(a.tie, b)) out.push(called(a) + ' ' + called(b)); } } }
      return [out, ties > 5];""")
    assert got == [[], True]


def test_a_long_title_is_shortened_between_words():
    got = _run("""const font = [12, 500], s = '가나다 라마바사 아자차카타파하 거너더러머버서'; const t = text.fit(s, font, 110);
      return [text.fit('짧은 글', font, 110), t, text.wide(t, font) <= 110, text.fit('띄어쓰기없이길게이어지는제목하나', font, 60), text.fit('👍👍👍👍👍👍', [12, 500], 40).includes('\\ufffd')];""")
    assert got[0] == "짧은 글" and got[1] == "가나다 라마바사…" and got[2] is True
    assert got[3].startswith("띄어쓰") and got[3].endswith("…") and got[4] is False


def test_names_of_finished_issues_ask_for_their_titles_first():
    """제목을 아직 못 받은 끝난 이슈의 이름이 설 만큼 다가가면 그 곳을 알려 주고, 받은 뒤에는 이름이 선다."""
    got = _run("""const model = ML.model(busy()), s = SIZES[3], plan = ML.layout(model, {w: 1280, h: 800, touch: false}), done = model.places.find(p => p.done).id, cam = ML.toPlace(model, plan, done, {t: 56});
      const look = () => { const {want, names} = show(model, plan, s, {...cam, k: cam.k * 2}, {place: done}, {t: 56}); return [want.missing, names.length]; };
      const first = show(model, plan, s, ML.home(plan, {}), {}).want.missing, before = look();
      model.learn(Object.fromEntries(model.placeOf(done).ids.map(id => [id, '끝난 일 ' + id]))); const after = look();
      return [first, before[0], done, after[0], after[1] > before[1]];""")
    assert got[0] == [] and got[1] == [got[2]] and got[3:] == [[], True]


def test_a_picked_issue_names_itself_and_its_neighbours():
    """그림에 없는 큰 창은 받은 이웃만 선다."""
    got = _run("""const model = ML.model(busy()), s = SIZES[3], plan = ML.layout(model, {w: 1280, h: 800, touch: false}); model.learn(Object.fromEntries(model.ids.map(id => [id, '일 ' + id])));
      const id = model.round.find(q => model.near(q).length > 3), of = (cam, state) => show(model, plan, s, cam, state, {blocks: []}).names.map(b => b.issue), names = of(ML.toIssue(model, plan, id, {}), {chosen: id});
      const near = model.placeOf(2).open.slice(0, 3), hub = ML.wanted(model, plan, paneOf(s, ML.home(plan, {})), {chosen: 5, near: near.map(q => [q, 1])}).items.map(q => q.issue);
      return [names[0] === id, names.length > 3, names.every(q => q === id || model.near(id).includes(q)), hub.sort().join() === near.sort().join()];""")
    assert got == [True, True, True, True]


def test_the_pointed_issue_is_named_alone():
    got = _run("""const model = ML.model(busy()), s = SIZES[3], plan = ML.layout(model, {w: 1280, h: 800, touch: false}), {names} = show(model, plan, s, ML.home(plan, {}), {hover: model.open[0], place: 1});
      return [names.map(b => b.issue), model.open[0], names[0].font];""")
    assert got[0] == [got[1]] and got[2] == [14, 600]


# ── 되감기 ───────────────────────────────────────────────────────────

def test_the_curve_equals_a_day_by_day_count():
    """날마다 답의 줄을 처음부터 하나씩 센 값과 견준다. 끝은 지금 남은 이슈의 수다."""
    got = _run("""const a = busy(), model = ML.model(a), slow = [];
      for (let d = 0; d <= Math.floor(model.now); d++) { const t = Math.min(d + 1, model.now); slow.push(a.n.filter(q => q[6] <= t && (q[7] === null || q[7] > t)).length); }
      return [model.curve.counts, slow, model.curve.most, model.open.length];""")
    assert got[0] == got[1] and len(got[0]) == 61
    assert got[2] == max(got[1]) and got[0][-1] == got[3] == 70


def test_a_day_splits_every_dot_into_open_done_and_not_yet():
    got = _run("""const a = busy(), model = ML.model(a), out = [];
      for (const at of [0, 3.25, 17.5, 40, model.now]) { const p = ML.past(model, at), t = Math.min(model.now, Math.floor(at) + 1), by = {}; let open = 0, done = 0;
        for (const [, , , place, , , born, end] of a.n) { if (born > t) continue; if (end !== null && end <= t) { done++; continue; } open++; if (place > 0) by[place] = (by[place] || 0) + 1; }
        const most = Math.max(0, ...Object.values(by));
        out.push([p.open.length === open, p.done.length === done, p.yet.length === a.n.length - open - done, JSON.stringify(Object.fromEntries([...p.by].sort((x, y) => x[0] - y[0]))) === JSON.stringify(by), (p.top ? p.top.n : 0) === most]); }
      return [out, ML.past(model, model.now).open.length];""")
    assert got == [[[True] * 5] * 5, 70]


def test_one_date_has_one_number():
    """그날의 언제를 물어도 그날이 끝난 때(오늘은 지금)의 수이고, 곡선의 그 칸과 같다. 곡선의 점이 선 자리를 다시 읽으면 같은 날이다."""
    got = _run("""const model = ML.model(busy()), {counts} = model.curve, last = ML.dayAt(model, model.now), odd = [];
      for (let d = 0; d <= Math.floor(model.now); d++) {
        for (const part of [0, .25, .99]) if (ML.past(model, Math.min(model.now, d + part)).open.length !== counts[d]) odd.push([d, part]);
        if (ML.dayAt(model, ML.dayEnd(model, d)) !== Math.min(d, last)) odd.push(['자리', d]);
      }
      return [odd, ML.dayEnd(model, model.now) === model.now, ML.dayEnd(model, 0), ML.dayAt(model, 0)];""")
    assert got == [[], True, 1, 0]


def test_what_finished_between_two_days_adds_up():
    got = _run("""const model = ML.model(busy()), steps = []; for (let t = 0; t < model.now; t += .7) steps.push(...ML.doneBetween(model, t, Math.min(model.now, t + .7)));
      const all = [...ML.past(model, 0).done, ...steps]; return [all.length, new Set(all).size, ML.past(model, model.now).done.length];""")
    assert got[0] == got[1] == got[2]


def test_days_have_names_across_the_month():
    assert _run("const model = ML.model(world([[9, 1]], {days: 40})); return [0, .99, 1, 26.5, 27].map(t => ML.dayName(model, t));") == ["1월 5일", "1월 5일", "1월 6일", "1월 31일", "2월 1일"]


def test_a_place_with_three_open_that_day_is_named_with_that_count():
    got = _run("""const model = ML.model(world([[60, 0], [40, 0], [40, 2]], {days: 30})), s = SIZES[3], plan = ML.layout(model, {w: 1280, h: 800, touch: false}), {names} = show(model, plan, s, ML.home(plan, {}), {day: 12.7}, {blocks: []});
      const {by} = ML.past(model, 12.4); return [names.map(b => [b.place, +b.count]).sort(), [...by].filter(q => q[1] >= 3).sort()];""")
    assert got[0] == got[1] and got[0]


def test_finished_dots_outside_named_places_ask_for_their_titles_as_minus_one():
    """이름이 서는 곳 밖의 끝난 점도 제목이 설 만큼 다가가면 -1 로 청한다(?titles=-1). 받은 뒤에는 이름이 선다."""
    got = _run("""const a = world([], {dust: 40, loose: 1}); a.n.forEach(q => { if (q[3] === -1) q[4] = 2; });
      const model = ML.model(a), s = SIZES[3], plan = ML.layout(model, {w: 1280, h: 800, touch: false}), home = ML.home(plan, {}), [x, y] = plan.at[model.pale[0]];
      const look = zoom => { const {want, names} = show(model, plan, s, {x, y, k: plan.whole * zoom}, {}, {blocks: []}); return [want.missing, names.some(b => b.issue === model.pale[0])]; };
      const far = look(2), near = look(11), picked = show(model, plan, s, home, {chosen: model.pale[0]}).want.missing;
      model.learn(Object.fromEntries(model.pale.map(id => [id, '끝난 일 ' + id])));
      return [model.get(model.pale[0]).place, far, near, picked, look(11)];""")
    assert got == [-1, [[], False], [[-1], False], [-1], [[], True]]


def test_null_means_none_in_the_state():
    got = _run("""const model = ML.model(busy()), s = SIZES[3], plan = ML.layout(model, {w: 1280, h: 800, touch: false}), pane = paneOf(s, ML.home(plan, {}));
      const of = state => JSON.stringify(ML.wanted(model, plan, pane, state));
      return [of({place: null, chosen: null, near: null, day: null, hover: null}) === of({}), of({place: null, day: 30}) === of({day: 30})];""")
    assert got == [True, True]


def test_a_day_that_is_no_number_or_out_of_range_is_clamped():
    """주소에서 온 날은 무엇이든 올 수 있다. 수가 아니거나 앞이면 첫날, 뒤면 지금이다."""
    got = _run("""const model = ML.model(busy()), same = (a, b) => JSON.stringify([a.open, a.done, a.yet]) === JSON.stringify([b.open, b.done, b.yet]), {now} = model;
      return [[NaN, -5, 'abc', undefined].map(t => [same(ML.past(model, t), ML.past(model, 0)), ML.dayName(model, t)]),
        [999, Infinity].map(t => [same(ML.past(model, t), ML.past(model, now)), ML.dayName(model, t) === ML.dayName(model, now)]),
        String(ML.doneBetween(model, NaN, 999)) === String(ML.doneBetween(model, 0, now)), ML.doneBetween(model, 0, now).length > 100];""")
    assert got == [[[True, "1월 5일"]] * 4, [[True, True]] * 2, True, True]


# ── 적거나 많을 때 ───────────────────────────────────────────────────

_CROWD = "world([[260, 26], [180, 20], [150, 12], [120, 6], [90, 3], ...Array.from({length: 45}, (_, i) => [60 - i, i % 9 ? 0 : 1])], {loose: 16, dust: 474})"


@pytest.mark.parametrize("spec,count", [("world([])", 0), ("world([], {loose: 1})", 1), ("world([], {dust: 1})", 1), ("world([], {loose: 3, dust: 2})", 5), (_CROWD, 3000)])
def test_few_and_many_issues(spec, count):
    """점이 몇 없어도 카메라가 숫자이고, 전체로 볼 때 점이 화면을 채우지 않는다. 무대의 가장 큰 배율(4)도 넘지 않는다."""
    got = _run(f"const model = ML.model({spec}), out = []; let biggest = 0;" + """
      for (const s of SIZES) { const [w, h, touch] = s, plan = ML.layout(model, {w, h, touch}), cam = ML.home(plan, padsOf(s)), {x0, y0, x1, y1} = plan.bounds, places = [...model.places, ...model.loose ? [model.loose] : []];
        const cams = [cam, ...places.map(p => ML.toPlace(model, plan, p.id, {t: 56})), ...model.ids.slice(0, 5).map(id => ML.toIssue(model, plan, id, {}))];
        if (!cams.every(c => [c.x, c.y, c.k].every(Number.isFinite) && c.k > 0)) out.push('카메라가 숫자가 아님');
        if (cam.k > 1.1 || plan.whole > 1.1001 || !(x1 > x0 && y1 > y0)) out.push('너무 다가감');
        for (const id of model.ids) biggest = Math.max(biggest, ML.radius(model, id, cam.k));
        out.push(...show(model, plan, s, cam, {}).flaws, ...show(model, plan, s, cam, {day: model.now / 2}).flaws); }
      return [model.ids.length, out.slice(0, 4), biggest <= 30, model.curve.most >= 1 && model.curve.counts.at(-1) === model.open.length];""")
    assert got == [count, [], True, True]


def test_three_thousand_issues_are_reckoned_quickly():
    """다섯 번 가운데 가장 빠른 값이다. 기준은 넉넉하다 — 시험 기계는 붐빈다. 값은 `-s` 로 본다."""
    got = _run(f"const a = {_CROWD};" + """
      const best = f => { let ms = Infinity; for (let i = 0; i < 5; i++) { const t = performance.now(); f(); ms = Math.min(ms, performance.now() - t); } return +ms.toFixed(2); };
      const s = SIZES[0], [w, h, touch] = s, model = ML.model(a), plan = ML.layout(model, {w, h, touch}), pane = paneOf(s, ML.home(plan, padsOf(s))), blocks = blocksOf(s);
      const fresh = () => ML.text((q, size) => [...q].length * size), draw = (measure, prev) => ML.place(ML.wanted(model, plan, pane), pane, measure, {blocks, prev}), names = draw(text);
      return {issues: a.n.length, model: best(() => ML.model(a)), layout: best(() => ML.layout(model, {w, h, touch})), first: best(() => draw(fresh())), frame: best(() => draw(text, names)), past: best(() => ML.past(model, 30))};""")
    print("\n3,000건 셈(ms):", got)
    assert got["model"] < 300 and got["first"] < 100 and got["frame"] < 50 and got["past"] < 30
