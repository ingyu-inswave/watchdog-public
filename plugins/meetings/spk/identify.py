"""화자 식별 본 구축 코어 — 회의 음성 resolver·갤러리 매칭·병합 감지.
(spec: specs/2026-08-10-speaker-id-integration-design.md)

음성지문(생체정보)은 **타워 로컬에만** 둔다 — 갤러리
`~/.watchdog/speaker-gallery.json` + 회의별 `speakers.json`(클러스터 평균 `emb` —
정정 시 갤러리 감산에 필요해 함께 저장한다). 외부 API·업로드 경로는 두지 않는다.
클러스터 평균 임계 0.80 은 파일럿 실측(동일인 최저 0.896 / 타인 최고 0.640)에서
양쪽 0.1 여유를 둔 값 — 세그먼트 단위 임계(0.705)와 혼용 금지."""
import json
import os
import re
import subprocess
import sys

import numpy as np

import audiofind
import joinfile

GALLERY_PATH = os.path.join(audiofind.WD_HOME, "speaker-gallery.json")
MATCH_LOG = os.path.join(audiofind.WD_HOME, "speaker-match-log.jsonl")
MATCH_THR = 0.80      # 갤러리 매칭(클러스터 평균 코사인)
MERGE_THR = 0.80      # 반분 코사인 미만이면 복수 인물 의심
MIN_WINDOWS = 10      # 주요 클러스터 컷(≈발화 30초+)
_CLIP = re.compile(r"^spkclip\d+_\d+\.wav\Z")     # `meetings.CLIP_RE` 와 같은 꼴

def _halves_cos(x, y):
    a, b = np.mean(np.stack(x), axis=0), np.mean(np.stack(y), axis=0)
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    return float(np.dot(a, b) / (na * nb)) if na and nb else 1.0


def suspect_merge(embs, thr=MERGE_THR):
    """반분 평균 코사인 < thr → 한 클러스터에 복수 인물 의심.

    두 방식으로 갈라 본다 — 홀짝(교대 병합)과 전/후반(블록 병합). 홀짝만 보면
    두 인물이 회의 전반·후반으로 갈린 병합에서 양쪽 평균이 같아져 못 잡는다
    (리뷰 I6 실측). 이 게이트가 갤러리 오염을 막는 유일한 관문이다."""
    if len(embs) < 4:
        return False
    h = len(embs) // 2
    return min(_halves_cos(embs[0::2], embs[1::2]),
               _halves_cos(embs[:h], embs[h:])) < thr


def assign_anon_numbers(clusters):
    """이름 없는 클러스터에 익명 번호 고정 — 표시 시 재계산하면 명명 한 번에
    번호가 밀려 이미 작성된 회의록의 귀속이 어긋난다(리뷰 I7). **이미 붙은
    번호는 보존**하고 빈 번호만 새로 발급한다 — 재식별마다 1부터 다시 매기면
    이전 회의록이 부르는 이름과 어긋난다(리뷰 2R Minor)."""
    used = {c["anon_no"] for c in clusters
            if not c.get("name") and isinstance(c.get("anon_no"), int)}
    nxt = 1
    for c in clusters:
        if c.get("name") or c.get("suspect_merge"):
            c.pop("anon_no", None)
            continue
        if isinstance(c.get("anon_no"), int):
            continue
        while nxt in used:
            nxt += 1
        c["anon_no"] = nxt
        used.add(nxt)
    return clusters


def _drop_named_clips(folder, clusters):
    """이름이 선 묶음의 듣기 조각은 소임을 다했다 — 생체정보 발췌를 남기지 않는다."""
    for c in clusters:
        if not c.get("name"):
            continue
        for fn in c.get("clips") or []:
            if _CLIP.match(fn):
                try:
                    os.remove(os.path.join(folder, fn))
                except OSError:
                    pass
        c["clips"] = []


def write_speakers(out_path, clusters, parts=None, orphans=()):
    """speakers.json 기록 — **기존 파일의 수동 명명을 보존 병합**하고 익명 번호를
    고정한 뒤 원자적으로 쓴다. 기록 경로를 이 함수 하나로 모아 두는 것이 핵심이다
    — 호출자가 병합을 빼먹으면 사용자 명명이 재식별에서 사라진다(리뷰 C1).
    이식되지 못한 수동 이름은 `orphaned_manual` 로 남긴다(리뷰 2R I1 — 조용히
    사라지면 갤러리에 감산 불가 기여가 생긴 것을 아무도 모른다)."""
    prev = None
    try:
        with open(out_path, encoding="utf-8") as f:
            prev = json.load(f)
    except (OSError, ValueError):
        pass
    lost = merge_manual_names(prev, clusters)
    held = {c.get("name") for c in clusters}
    orphans = lost + [n for n in orphans if n not in held and n not in lost]
    _drop_named_clips(os.path.dirname(out_path), clusters)
    assign_anon_numbers(clusters)
    out = {"status": "ok", "clusters": clusters}
    if parts:
        out["parts"] = list(parts)          # 합친 회의록 — 무엇으로 만들었나(`run` 이 견준다)
    if orphans:
        out["orphaned_manual"] = orphans
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.replace(tmp, out_path)


# 실측 동일인 최저 0.896(파일럿 cross-session)을 통과시켜야 한다 — 그보다 높게
# 잡으면 정작 이식이 필요한 경계 사례에서 이름이 조용히 사라진다(리뷰 2R I3).
PRESERVE_THR = 0.85


def merge_manual_names(prev, clusters, thr=PRESERVE_THR):
    """이전 speakers.json 의 **수동 명명**(registered)을 새 클러스터에 이어붙인다.
    반환값은 이식되지 못한 수동 이름 목록(고아).

    재식별(🔁 재정리)이 파일을 통째로 덮어써 사용자가 붙인 이름과 registered 를
    지우면, 임계 미만 수동 이름은 사라지고 정정 시 갤러리 감산이 불가능해진다
    (리뷰 C1 — 운영 3건 실측). cid 는 재클러스터링에서 바뀔 수 있으므로 임베딩
    코사인으로 잇되 **전역 1:1 배정**이다 — 한 기여를 여러 클러스터에 복제하면
    `registered` 가 "갤러리 합에 이 벡터가 들어있다"를 더는 뜻하지 않아 감산이
    엉뚱한 벡터를 뺀다(리뷰 2R C3). 갤러리에 실제로 더해진 벡터(`gallery_emb`)를
    함께 옮겨 감산 대상을 못 잃게 한다. 자동 매칭분은 갤러리가 SOT 다."""
    if not prev or prev.get("status") != "ok":
        return []
    manual = [c for c in prev.get("clusters", [])
              if c.get("name") and c.get("registered") and c.get("emb")]
    if not manual:
        return []
    targets = [c for c in clusters
               if c.get("emb") and not c.get("suspect_merge")]
    pairs = []
    used_m, used_t = set(), set()
    for mi, m in enumerate(manual):      # 그 몫을 이미 든 묶음이 있으면(옛 결과를 그대로 실었다) 다른 묶음에 또 달지 않는다
        for ti, c in enumerate(targets):
            if (ti not in used_t and c.get("registered") and c.get("name") == m["name"]
                    and c.get("gallery_emb") == (m.get("gallery_emb") or m["emb"])):
                c.pop("from", None)
                used_m.add(mi)
                used_t.add(ti)
                break
    for mi, m in enumerate(manual):
        v = np.array(m["emb"], dtype=float)
        for ti, c in enumerate(targets):
            emb = np.array(c["emb"], dtype=float)
            if emb.shape != v.shape:
                continue
            s = float(np.dot(emb, v) / (np.linalg.norm(emb) * np.linalg.norm(v)))
            if s >= thr:
                pairs.append((s, mi, ti))
    pairs.sort(reverse=True)
    for _s, mi, ti in pairs:
        if mi in used_m or ti in used_t:
            continue
        m, c = manual[mi], targets[ti]
        c["name"] = m["name"]
        c["registered"] = True
        c["gallery_emb"] = m.get("gallery_emb") or m["emb"]
        c.pop("from", None)     # 이 회의록이 갤러리에 더한 몫이 있다 — 나뉜 것에서 이어받은 이름보다 이긴다
        used_m.add(mi)
        used_t.add(ti)
    return [m["name"] for i, m in enumerate(manual) if i not in used_m]


def match_gallery(emb, gallery, thr=MATCH_THR):
    """(이름|None, 최고 스코어). 임계 미만이면 이름 None — 자동 오인보다 미식별."""
    best, score = None, 0.0
    for name, rec in gallery.items():
        g = np.array(rec["emb"])
        n = float(np.dot(emb, g) / (np.linalg.norm(emb) * np.linalg.norm(g)))
        if n > score:
            best, score = name, n
    return (best, score) if score >= thr else (None, score)


def register(gallery, name, emb):
    """이름에 임베딩 등록 — 기존 이름이면 회의 수 가중 평균."""
    emb = np.asarray(emb, dtype=float)
    rec = gallery.get(name)
    if rec:
        old = np.array(rec["emb"])
        n = rec["n"]
        merged = (old * n + emb) / (n + 1)
        gallery[name] = {"emb": merged.tolist(), "n": n + 1}
    else:
        gallery[name] = {"emb": emb.tolist(), "n": 1}
    return gallery


def load_gallery():
    try:
        with open(GALLERY_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_gallery(gallery):
    tmp = GALLERY_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(gallery, f, ensure_ascii=False)
    os.replace(tmp, GALLERY_PATH)


def _log_scores(mid, rows):
    """운영 재측정 원자료 — 회의별 전 클러스터×갤러리 스코어(갭 관찰용)."""
    try:
        with open(MATCH_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"mid": mid, "rows": rows}, ensure_ascii=False) + "\n")
    except OSError:
        pass


# ── 합친 회의록(이슈 #20811 설계 4.4) ──────────────────────────────────────
# `parts` 는 `[{"mid", "offset", "speakers"}]` — 나뉜 회의록의 `speakers.json` 과 합친 시각 줄에서의 자리(초)다.
# 음성지문 갤러리에 더한 몫의 주인은 늘 나뉜 회의록이라, 이어받은 화자는 `registered` 를 켜지 않고 `from` 만 든다.

def join_wav(sources, lengths, out):
    """소리들을 저마다 `lengths` 초에 맞춰(짧으면 조용히 채우고 길면 자른다) 16kHz 모노 한 줄로 잇는다. 못 만들면 False 이고
    아무것도 남기지 않는다. 길이를 모르는 것(0)이 있으면 자리가 어긋나므로 만들지 않는다."""
    if not sources or len(sources) != len(lengths) or min(lengths) <= 0:
        return False
    chains = [f"[{i}:a]aresample=16000,aformat=sample_fmts=s16:channel_layouts=mono,"
              f"apad=whole_dur={n},atrim=end={n}[p{i}]" for i, n in enumerate(lengths)]
    joined = "".join(f"[p{i}]" for i in range(len(sources))) + f"concat=n={len(sources)}:v=0:a=1[out]"
    tmp = out + ".tmp.wav"
    argv = ["ffmpeg", "-y"]
    for src in sources:
        argv += ["-i", src]
    argv += ["-filter_complex", ";".join([*chains, joined]), "-map", "[out]", "-ac", "1", "-ar", "16000", tmp]
    try:
        r = subprocess.run(argv, capture_output=True, timeout=1800)
        if r.returncode == 0:
            os.replace(tmp, out)
            return True
        why = " ".join(r.stderr.decode("utf-8", "replace").split())[-300:]
    except (OSError, subprocess.SubprocessError) as e:
        why = " ".join(str(e).split())[-300:]
    print(f"이은 소리를 못 만들었다: {why}")
    try:
        os.remove(tmp)
    except OSError:
        pass
    return False


def _part_clusters(part):
    """나뉜 회의록의 화자 묶음 — 식별 결과가 없거나 `ok` 가 아니면 None."""
    sp = part.get("speakers")
    if not isinstance(sp, dict) or sp.get("status") != "ok":
        return None
    return sp.get("clusters") or []


def inherit_names(clusters, parts):
    """이은 소리의 묶음에, 나뉜 회의록에서 **손으로 단** 이름을 말한 시간의 겹침으로 잇는다(같은 소리라 구간이 그대로 겹친다).
    나뉜 묶음이 말한 시간의 절반 이상이 한 묶음에 겹쳐야 잇는다. 한 묶음에 다른 이름이 둘이면 겹침이 긴 쪽이다.
    못 이은 이름을 돌려준다. 저절로 맞은 이름은 이은 소리로 다시 맞춘 것을 둔다."""
    targets = [c for c in clusters if not c.get("suspect_merge")]
    claims, lost = {}, []             # {targets 자리: {이름: [겹친 초, [[나뉜 mid, cid]]]}}
    for part in parts:
        for c in _part_clusters(part) or []:
            if not (c.get("name") and c.get("registered")):
                continue
            turns = [(s + part["offset"], e + part["offset"]) for s, e in c.get("turns") or []]
            talk = sum(e - s for s, e in turns)
            got, at = max(((joinfile.overlap(turns, t.get("turns") or []), i) for i, t in enumerate(targets)),
                          key=lambda x: x[0], default=(0.0, None))
            if talk <= 0 or got < talk / 2:
                lost.append(c["name"])
                continue
            claim = claims.setdefault(at, {}).setdefault(c["name"], [0.0, []])
            claim[0] += got
            claim[1].append([part["mid"], c["cid"]])
    placed = set()
    for at, names in claims.items():
        name = max(names, key=lambda n: names[n][0])
        linked = targets[at].get("from", []) if targets[at].get("name") == name else []     # 합친 묶음은 나뉜 것의 몫을 이미 가리킨다
        targets[at].update(name=name, registered=False)
        targets[at]["from"] = linked + [x for x in names[name][1] if x not in linked]
        targets[at].pop("anon_no", None)
        placed.add(name)
        lost += [n for n in names if n != name]
    return [n for n in dict.fromkeys(lost) if n not in placed]


def _weighted_emb(members):
    """분으로 무게를 둔 평균 음성지문. 분이 모두 0 이면 그냥 평균, 음성지문이 없으면 None."""
    rows = [(c.get("minutes") or 0, c["emb"]) for _mid, _off, c in members if c.get("emb")]
    if not rows:
        return None
    weights = [w for w, _e in rows]
    return np.average(np.array([e for _w, e in rows], dtype=float), axis=0,
                      weights=weights if sum(weights) > 0 else None)


def _may_join(a, b):
    """이름이 같은 것은 이미 한 묶음이다 — 이름이 둘 다 있으면 다른 사람이고, 한 녹음의 두 화자는 저희끼리 안 묶는다.
    복수 인물 의심은 이름 있는 화자에 붙이지 않는다(붙으면 그 이름이 「의심」에 가려 사라진다)."""
    if a["name"] and b["name"]:
        return False
    if {m for m, _o, _c in a["members"]} & {m for m, _o, _c in b["members"]}:
        return False
    if a["name"] or b["name"]:
        other = b if a["name"] else a
        return not any(c.get("suspect_merge") for _m, _o, c in other["members"])
    return True


def _group_cluster(members, name, own=()):
    emb = _weighted_emb(members)
    turns = sorted([round(s + off, 1), round(e + off, 1)] for _m, off, c in members for s, e in c.get("turns") or [])
    quotes, clips, linked = [], [], []
    for mid, off, c in sorted(members, key=lambda x: -(x[2].get("minutes") or 0)):
        quotes += [[int(s + off), t] for s, t in c.get("quotes") or []]
        if not name:        # 여기서는 `<나뉜 mid>/<파일>` — 베끼는 것은 `_bring_clips` 다
            clips += [f"{mid}/{fn}" for fn in c.get("clips") or [] if _CLIP.match(fn)]
    held = None             # `own`(옛 합친 결과)에서 손으로 단 이름 — 갤러리의 몫이 이 회의록의 것이라 그대로 둔다
    for mid, _off, c in members:
        if mid in own:
            linked += c.get("from") or []       # 옛 결과가 이어받은 것은 그대로, 저를 가리키지는 않는다
            if c.get("name") and c.get("registered"):
                held = c
        elif c.get("name") and c.get("registered"):
            linked.append([mid, c["cid"]])
    out = {"minutes": round(sum(c.get("minutes") or 0 for _m, _o, c in members), 1),
           "name": name, "registered": False,
           "score": max(c.get("score") or 0 for _m, _o, c in members),
           "suspect_merge": any(c.get("suspect_merge") for _m, _o, c in members),
           "emb": [] if emb is None else [round(float(x), 5) for x in emb],
           "clips": clips[:2], "quotes": sorted(quotes[:3]), "turns": turns}
    if held:
        out.update(registered=True, gallery_emb=held.get("gallery_emb") or held["emb"])
    elif linked:
        out["from"] = [x for i, x in enumerate(linked) if x not in linked[:i]]
    return out


def merge_parts(parts):
    """소리가 없을 때 — 나뉜 회의록의 화자 묶음을 합친다. 이름이 같으면 한 사람이고(같은 녹음 안에서도), 나머지는 음성지문이
    `MATCH_THR` 이상인 가장 가까운 것부터 잇는다. 못 이으면 따로 남긴다 — 잘못 합치는 것보다 낫다."""
    by_name, groups = {}, []
    own = {p["mid"] for p in parts if p.get("own")}
    for part in parts:
        for c in _part_clusters(part) or []:
            name = c.get("name") or None
            group = by_name.get(name) if name else None
            # 옛 결과에서 같은 이름을 두 묶음에 손으로 달았으면 몫이 둘이다 — 합치면 하나를 다시 못 뺀다
            if group is not None and part["mid"] in own and c.get("registered") and any(
                    m in own and x.get("registered") for m, _o, x in group["members"]):
                group = None
            if group is None:
                group = {"name": name, "members": []}
                groups.append(group)
                if name:
                    by_name.setdefault(name, group)
            group["members"].append((part["mid"], part["offset"], c))
    while True:
        embs = [_weighted_emb(g["members"]) for g in groups]
        best = None
        for i, a in enumerate(groups):
            for j in range(i + 1, len(groups)):
                if embs[i] is None or embs[j] is None or embs[i].shape != embs[j].shape or not _may_join(a, groups[j]):
                    continue
                norm = np.linalg.norm(embs[i]) * np.linalg.norm(embs[j])
                score = float(np.dot(embs[i], embs[j]) / norm) if norm else 0.0
                if score >= MATCH_THR and (best is None or score > best[0]):
                    best = (score, i, j)
        if best is None:
            break
        _score, i, j = best
        other = groups.pop(j)
        groups[i]["name"] = groups[i]["name"] or other["name"]
        groups[i]["members"] += other["members"]
    out = [_group_cluster(g["members"], g["name"], own) for g in groups]
    out.sort(key=lambda c: -c["minutes"])
    return [{"cid": cid, **c} for cid, c in enumerate(out)]


def _bring_clips(clusters, meetings_dir, folder):
    """`merge_parts` 의 듣기 조각(`<mid>/<파일>`)을 합친 폴더에 새 번호로 둔다. 옛 합친 결과의 조각은 이 폴더에 있고 새 이름과
    겹칠 수 있어, 먼저 다 읽고 폴더의 조각을 지운 뒤 쓴다."""
    read = []
    for c in clusters:
        blobs = []
        for ref in c["clips"]:
            src_mid, _, fn = ref.partition("/")
            try:
                with open(os.path.join(meetings_dir, src_mid, fn), "rb") as f:
                    blobs.append(f.read())
            except OSError:
                continue
        read.append((c, blobs))
    _drop_clips(folder)
    for c, blobs in read:
        c["clips"] = []
        for blob in blobs:
            name = f"spkclip{c['cid']}_{len(c['clips'])}.wav"
            try:
                with open(os.path.join(folder, name), "wb") as f:
                    f.write(blob)
            except OSError:
                continue
            c["clips"].append(name)


def _drop_clips(folder, keep=()):
    """합친 폴더의 듣기 조각 가운데 `keep` 에 없는 것을 지운다 — 생체정보 발췌를 남기지 않는다."""
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for fn in names:
        if _CLIP.match(fn) and fn not in keep:
            try:
                os.remove(os.path.join(folder, fn))
            except OSError:
                pass


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _part_inputs(rec, meetings_dir):
    return [{"mid": p["mid"], "offset": p["offset"],
             "speakers": _read_json(os.path.join(meetings_dir, p["mid"], "speakers.json"))} for p in rec["parts"]]


def _absorbed_inputs(mid, rec, meetings_dir):
    """이 회의록에 들어온 합친 회의록에서 **처음** 손으로 단 이름(`from` 없는 것) — 그 몫의 주인은 `parts` 에 없어 따로 읽는다.
    말한 구간은 그 회의록의 시계라 녹음마다 여기의 자리로 옮긴다."""
    recs = joinfile.records(meetings_dir)[0]
    out = []
    for other in [m for m, head in joinfile.parents(recs).items() if head == mid and m in recs]:
        mine = []
        for c in _part_clusters({"speakers": _read_json(os.path.join(meetings_dir, other, "speakers.json"))}) or []:
            if not (c.get("name") and c.get("registered")) or c.get("from"):
                continue
            turns = joinfile.moved(c.get("turns") or [], recs[other]["parts"], rec["parts"])
            if turns:
                mine.append({**c, "turns": turns})
        if mine:
            out.append({"mid": other, "offset": 0, "speakers": {"status": "ok", "clusters": mine}})
    return out


def _add_absorbed(clusters, absorbed):
    """소리 없이 합친 묶음에 그 이름을 얹는다. 같은 말이 든 묶음이 없으면(나뉜 것에 식별 결과가 없다) 그 묶음을 그대로 세운다."""
    for source in absorbed:
        for c in source["speakers"]["clusters"]:
            # 다른 이름이 선 묶음은 주지 않는다 — 앞서 이은 이름을 말없이 덮는다
            free = [x for x in clusters if x.get("name") in (None, "", c["name"])]
            lost = inherit_names(free, [{**source, "speakers": {"status": "ok", "clusters": [c]}}])
            if lost and not any(x.get("name") == c["name"] for x in clusters):
                clusters.append({"cid": max((x["cid"] for x in clusters), default=-1) + 1,
                                 "minutes": round(sum(e - s for s, e in c["turns"]) / 60, 1), "name": c["name"],
                                 "registered": False, "from": [[source["mid"], c["cid"]]], "score": c.get("score") or 0,
                                 "suspect_merge": False, "emb": c.get("emb") or [], "clips": [], "quotes": [],
                                 "turns": c["turns"]})


def _same_voice(a, b):
    """둘 다 음성지문이 있으면 `PRESERVE_THR` 이상인가. 한쪽이라도 없으면 가를 수 없어 같다고 본다."""
    if not (a and b):
        return True
    a, b = np.array(a, dtype=float), np.array(b, dtype=float)
    if a.shape != b.shape:
        return False
    norm = np.linalg.norm(a) * np.linalg.norm(b)
    return bool(norm) and float(np.dot(a, b) / norm) >= PRESERVE_THR


def _current_names(clusters, meetings_dir):
    """옛 결과가 이어받은 이름(`from`)은 주인에게서 다시 읽는다 — 주인이 고친 뒤에 옛 이름이 실리지 않는다. 못 읽으면 옛 것이다.
    번호가 같아도 목소리가 다르면(주인을 다시 식별해 번호가 바뀌었다) 남의 이름이라 옛 것을 둔다."""
    owners, out = {}, []
    for c in clusters:
        for mid, cid in [] if c.get("registered") or not c.get("name") else c.get("from") or []:
            if mid not in owners:
                got = _part_clusters({"speakers": _read_json(os.path.join(meetings_dir, mid, "speakers.json"))})
                owners[mid] = {x.get("cid"): x for x in got or []}
            owner = owners[mid].get(cid) or {}
            if owner.get("name") and owner.get("registered") and _same_voice(owner.get("emb"), c.get("emb")):
                c = {**c, "name": owner["name"]}
                break
        out.append(c)
    return out


def _earlier_input(mid, prev, rec, inputs):
    """옛 합친 결과를 나뉜 것 하나처럼 — 「하나로 받기」로 온 녹음에는 제 식별 결과가 없어, 뒤에 더하면 앞의 화자와 이름이 옛
    결과에만 있다. 옛 `parts` 가 지금 목록의 앞머리라 시각이 맞을 때만이고, 제 결과가 있는 녹음의 구간은 뺀다(두 번 세지 않는다).
    손으로 단 이름은 구간이 다 빠져도 남긴다. 실을 것이 없으면 None."""
    if not (isinstance(prev, dict) and prev.get("status") == "ok"):
        return None
    old = prev.get("parts")
    if not old or [p["mid"] for p in rec["parts"]][:len(old)] != old:
        return None
    bare = [(p["offset"], p["offset"] + p["length"])
            for p, own in zip(rec["parts"][:len(old)], inputs) if _part_clusters(own) is None]
    if not bare:
        return None
    clusters = prev.get("clusters") or []
    if len(bare) < len(old):
        cut = []
        for c in clusters:
            turns = [[max(s, lo), min(e, hi)] for s, e in c.get("turns") or [] for lo, hi in bare if min(e, hi) > max(s, lo)]
            if turns or (c.get("name") and c.get("registered")):
                cut.append({**c, "turns": turns, "minutes": round(sum(e - s for s, e in turns) / 60, 1),
                            "quotes": [q for q in c.get("quotes") or [] if any(lo <= q[0] < hi for lo, hi in bare)]})
        clusters = cut
    return {"mid": mid, "offset": 0, "own": True, "speakers": {"status": "ok", "clusters": clusters}}


def _joined_sound(rec, meetings_dir, wav):
    """나뉜 것의 소리가 다 있으면 이은 `wav` 를 두고 True."""
    sources = []
    for p in rec["parts"]:
        meta = _read_json(os.path.join(meetings_dir, p["mid"], "meta.json"))
        src = audiofind.resolve_audio(*audiofind.match_names(meta)) if isinstance(meta, dict) else None
        if src is None:
            return False
        sources.append(src)
    if os.path.exists(wav):
        return True
    os.makedirs(os.path.dirname(wav), exist_ok=True)
    return join_wav(sources, [p["length"] for p in rec["parts"]], wav)


def run(mid, meetings_dir=None, cache_dir=None):
    """회의 하나 식별 전체 흐름 → speakers.json 기록. 예외는 호출자(bin)가 잡는다.
    합친 회의록(`join.json`)은 나뉜 것의 소리를 이어 식별하고, 소리가 모자라면 나뉜 것의 결과를 합친다."""
    from spk import pilot, diarize as dz

    meetings_dir = meetings_dir or os.path.join(audiofind.WD_HOME, "meetings")
    cache_dir = cache_dir or os.path.join(audiofind.WD_HOME, "spk-cache")
    d = os.path.join(meetings_dir, mid)
    out_path = os.path.join(d, "speakers.json")

    def write(obj):
        tmp = out_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
        os.replace(tmp, out_path)

    try:
        with open(os.path.join(d, "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        write({"status": "error", "error": "meta 없음"})
        return

    try:
        rec = joinfile.load(meetings_dir, mid)
    except joinfile.Broken:
        rec = None              # 메타의 출처가 `join` 이라 소리를 못 찾고, 이미 있는 결과를 지키는 길로 간다
    wav = os.path.join(cache_dir, f"{mid}.wav")
    made = None
    if rec:
        made = [p["mid"] for p in rec["parts"]]
        if not _joined_sound(rec, meetings_dir, wav):
            prev = _read_json(out_path)
            ok = isinstance(prev, dict) and prev.get("status") == "ok"
            if ok and prev.get("parts") == made:
                print(f"원본 없음 — 기존 speakers.json(ok) 유지: {mid}")
                return
            inputs = _part_inputs(rec, meetings_dir)
            absorbed = _absorbed_inputs(mid, rec, meetings_dir)
            if not absorbed and all(_part_clusters(p) is None for p in inputs):
                # 뒤에 더한 것만 있으면 앞의 자리가 그대로라 옛 결과의 시각이 맞다 — 손으로 붙인 이름을 지우지 않는다.
                if not (ok and made[:len(prev.get("parts") or made)] == prev.get("parts")):
                    write({"status": "no-audio"})
                return
            earlier = _earlier_input(mid, prev, rec, inputs)
            if earlier:
                earlier["speakers"]["clusters"] = _current_names(earlier["speakers"]["clusters"], meetings_dir)
            clusters = merge_parts(([earlier] if earlier else []) + inputs)
            _add_absorbed(clusters, absorbed)
            for c in clusters:          # 이름이 붙었으면 듣기 조각은 소임을 다했다
                if c.get("name"):
                    c["clips"] = []
            _bring_clips(clusters, meetings_dir, d)
            write_speakers(out_path, clusters, parts=made)
            return
    else:
        # 받는 폴더(audiofind.REC_FOLDERS)가 resolve_audio 의 기본 폴더에 들어 있어 폰에서 따로 받아 올 길이 없다.
        audio_src = audiofind.resolve_audio(*audiofind.match_names(meta))
        if audio_src is None:
            # 원본은 보존 기간(audio_ingest.RETENTION_DAYS)이 지나면 수거기가 지운다(이슈 #1946).
            # 그 뒤 재정리가 오면 이미 식별해 실명까지 붙인 결과를 no-audio 로 덮지 않는다 —
            # 덮으면 손으로 붙인 이름이 사라진다. 정리 세션은 남은 speakers.json 으로 notes.md 를 다시 쓴다.
            prev = _read_json(out_path)
            if isinstance(prev, dict) and prev.get("status") == "ok":
                print(f"원본 없음 — 기존 speakers.json(ok) 유지: {mid}")
                return
            write({"status": "no-audio"})
            return

        os.makedirs(cache_dir, exist_ok=True)
        if not os.path.exists(wav):
            r = subprocess.run(
                ["ffmpeg", "-y", "-i", audio_src, "-ac", "1", "-ar", "16000", wav],
                capture_output=True, timeout=1800)
            if r.returncode != 0:
                write({"status": "error", "error": "ffmpeg 변환 실패"})
                return

    enc = pilot.load_encoder()
    audio, sr = pilot.load_audio(wav)
    windows = dz.windows_from_regions(dz.speech_regions(audio, sr))
    kept, embs = [], []
    for st, en in windows:
        v = pilot.embed_clip(enc, audio, sr, st, en)
        if v is not None:
            kept.append((st, en))
            embs.append(v)
    labels = dz.cluster_embeddings(embs)

    by = {}
    for i, l in enumerate(labels):
        by.setdefault(l, []).append(i)

    stt = _parse_stt_text(os.path.join(d, "raw.txt"))
    gallery = load_gallery()
    clusters, log_rows = [], []
    for cid, idx in sorted(by.items(), key=lambda kv: -len(kv[1])):
        if len(idx) < MIN_WINDOWS:
            continue
        c_embs = [embs[i] for i in idx]
        mean = np.mean(np.stack(c_embs), axis=0)
        name, score = match_gallery(mean, gallery)
        merged = suspect_merge(c_embs)
        turns = _turns_of(kept, idx)
        quotes = _quotes(stt, kept, c_embs, idx, mean)
        clips = []
        if not merged and name is None:
            # 무매칭 화자는 콘솔에서 듣고 명명한다 — 청취 클립을 잘라 둔다
            import soundfile as sf
            for j, (st, en) in enumerate(_clip_specs(turns)):
                fn = f"spkclip{int(cid)}_{j}.wav"
                sf.write(os.path.join(d, fn),
                         audio[int(st * sr):int(en * sr)], sr)
                clips.append(fn)
        clusters.append({
            "cid": int(cid),
            "minutes": round(sum(en - st for st, en in turns) / 60, 1),
            "name": None if merged else name, "registered": False,
            "score": round(score, 3), "suspect_merge": merged,
            "emb": [round(float(x), 5) for x in mean],
            "clips": clips,
            "quotes": quotes, "turns": [[round(s, 1), round(e, 1)] for s, e in turns]})
        log_rows.append({"cid": int(cid), "scores": {
            n: round(float(np.dot(mean, np.array(r["emb"])) /
                           (np.linalg.norm(mean) * np.linalg.norm(np.array(r["emb"])))), 3)
            for n, r in gallery.items()}})
    orphans = []
    if rec:
        orphans = inherit_names(clusters, _part_inputs(rec, meetings_dir) + _absorbed_inputs(mid, rec, meetings_dir))
    write_speakers(out_path, clusters, parts=made, orphans=orphans)      # 수동 명명 보존·익명 번호 고정 포함(C1)
    if rec:
        _drop_clips(d, keep={fn for c in clusters for fn in c["clips"]})
    _log_scores(mid, log_rows)


_TS = re.compile(r"^(?:(\d+):)?(\d+):(\d\d)\s*$")


def _parse_stt_text(path):
    """[(초, 텍스트)] — 타임스탬프 줄('MM:SS'/'H:MM:SS') 다음 줄들이 본문."""
    out, t = [], None
    try:
        lines = open(path, encoding="utf-8-sig").read().splitlines()
    except OSError:
        return []
    for line in lines:
        m = _TS.match(line.strip())
        if m:
            h, mm, ss = m.groups()
            t = int(h or 0) * 3600 + int(mm) * 60 + int(ss)
            out.append((t, ""))
        elif t is not None and line.strip() and out:
            out[-1] = (out[-1][0], (out[-1][1] + " " + line.strip()).strip())
    return out


def _clip_specs(turns, k=2, max_len=10.0, min_len=2.0):
    """청취 클립 구간 — 긴 turn 순으로 k개, 각 최대 max_len초."""
    out = []
    for st, en in sorted(turns, key=lambda t: -(t[1] - t[0]))[:k]:
        en = min(en, st + max_len)
        if en - st >= min_len:
            out.append((st, en))
    return out


def _turns_of(windows, idx, gap=1.0):
    """클러스터 소속 윈도(시간순)를 연속 구간으로 병합."""
    spans = sorted(windows[i] for i in idx)
    turns = []
    for st, en in spans:
        if turns and st - turns[-1][1] <= gap:
            turns[-1] = (turns[-1][0], max(en, turns[-1][1]))
        else:
            turns.append((st, en))
    return turns


def _block_at(stt, sec):
    """sec 가 속한 STT 블록([시작, 다음 시작)). '가장 가까운 블록' 선택은 경계에서
    옆 발언을 집는다 — 라벨링 페이지 발췌 어긋남으로 실측(2026-08-10)."""
    for i, (t, txt) in enumerate(stt):
        nxt = stt[i + 1][0] if i + 1 < len(stt) else float("inf")
        if t <= sec < nxt:
            return t, txt
    return stt[0] if sec < stt[0][0] else stt[-1]


def _quotes(stt, windows, c_embs, idx, mean, k=3, maxlen=80):
    """센트로이드 근접 윈도 k개가 속한 STT 발췌 — 명명 보조."""
    if not stt:
        return []
    sims = sorted(
        (float(np.dot(c_embs[j], mean)), idx[j]) for j in range(len(idx)))
    out = []
    for _, i in reversed(sims[-k:]):
        mid_t = (windows[i][0] + windows[i][1]) / 2
        sec, txt = _block_at(stt, mid_t)
        if txt:
            out.append([int(mid_t), txt[:maxlen]])
    return out
