"""GPU 값 해석(이슈 #20864) — `pcagent.gpu_raw` 가 모은 글을 성능 탭의 카드 줄로 바꾼다. 이 머신과 등록 PC 가 같은 이 한 벌을 쓴다.
이 모듈은 `boxstat` 을 import 하지 않는다(거꾸로 싣는다) — 이름 가리기는 부르는 쪽이 `shown` 으로 넘긴다.

- 세는 것은 NVIDIA(`nvidia-smi` 의 CSV)와 AMD(`amdgpu` 의 `gpu_busy_percent`·`mem_info_vram_*`·hwmon)다. AMD 는 내장이어도 값이 읽히니 센다.
  인텔은 안 센다 — 사용률이 i915 PMU 에만 있고 보통 권한으로는 거절된다(2026-12-31 hp타워 실측, `perf_event_paranoid` 4).
- 「없다」는 카드 줄이 없는 것이고, 「있는데 못 읽었다」는 카드 줄의 `why` 다. 한 칸만 못 읽었으면(`[N/A]`) 그 칸만 None 이다.
- 받은 글은 꼴을 믿지 않는다 — 어긋난 줄은 버리고 예외를 내지 않는다(다른 PC 의 답이 이 길로 온다).
- 언제 재나는 `Track` 이 정한다. 성능 탭이 묻는 동안만 재고, 없으면 `NONE_S`, `nvidia-smi` 가 실패하면 `BAD_S`(시한을 넘겼으면
  `SLOW_S`) 동안 다시 부르지 않는다. 프로세스 목록만 지면 그 물음만 쉬고 카드는 계속 잰다. 안전 막이라 설정으로 빼지 않는다."""
import re

ASK_S = 15.0            # 마지막 물음 뒤 이만큼 잰다(`boxstat.PROC_KEEP_S` 와 같은 길)
NONE_S = 600.0          # GPU 가 없던 PC 를 다시 찾기까지
BAD_S = 60.0            # `nvidia-smi` 가 실패한 뒤 다시 부르기까지
SLOW_S = 300.0          # 시한을 넘긴 뒤 — 멈춘 부르기가 쌓이지 않게(`pcs.SLOW_S` 와 같다)
CARDS_MAX, APPS_MAX = 16, 5
SAY_MAX = 120
PCI_IDS = ("/usr/share/misc/pci.ids", "/usr/share/hwdata/pci.ids")
_UNIT = {"KiB": 1 << 10, "MiB": 1 << 20, "GiB": 1 << 30, "TiB": 1 << 40}
_NUM = re.compile(r"(\d{1,12}(?:\.\d{1,6})?)(?:\s*(%|[KMGT]iB|C))?")
_WHY = {4: "GPU 를 볼 권한이 없다", 9: "NVIDIA 드라이버가 올라와 있지 않다", 12: "NVIDIA 라이브러리(NVML)를 못 찾았다",
        15: "GPU 가 버스에서 빠졌거나 답하지 않는다"}      # `nvidia-smi` 문서의 종료 코드
_ERR = {"missing": "nvidia-smi 가 없다 — NVIDIA 드라이버를 깔아야 값이 나온다", "timeout": "nvidia-smi 가 3초 안에 답하지 않았다"}
_NAMES = {}             # (판매사, 장치) → 이름


def _num(text, units):
    """`45 %`·`1234 MiB`·`61` → 수(바이트·%·도). `[N/A]`·모르는 단위면 None."""
    m = _NUM.fullmatch(text.strip())
    if not m or (m.group(2) or "") not in units:
        return None
    return float(m.group(1)) * _UNIT.get(m.group(2), 1)


def _int(text, top=1 << 62):
    text = (text if isinstance(text, str) else "").strip()
    return int(text) if text.isascii() and text.isdigit() and len(text) < 20 and int(text) <= top else None


def _clean(text):
    """PC 가 보낸 글 → 화면에 실을 글. 짝 없는 서로게이트는 답을 못 짓게 하고 제어 글자는 쓸모가 없다."""
    return "".join(c for c in text.encode("utf-8", "replace").decode("utf-8") if c.isprintable())


def pci_name(vendor, device, paths=PCI_IDS):
    """PCI 번호 → 대괄호 안의 제품 이름(없으면 그 줄 전체), 모르면 `""`. 목록은 관제소 PC 의 `pci.ids` 이고 한 번 찾은 것은 들고 있는다."""
    key = vendor, device
    if key not in _NAMES:
        found = ""
        for path in paths:
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    mine = False
                    for ln in f:
                        if ln[0] not in "\t#\n":
                            if mine:
                                break
                            mine = ln.startswith(vendor)
                        elif mine and ln.startswith("\t" + device + " "):
                            found = ln.split(None, 1)[1].strip()
                            break
            except OSError:
                continue
            break
        if len(_NAMES) > 256:
            _NAMES.clear()
        m = re.search(r"\[([^\]]+)\]", found)
        _NAMES[key] = m.group(1) if m else found
    return _NAMES[key]


def _addr(text):
    """`00000000:01:00.0`(nvidia-smi)과 `0000:01:00.0`(sysfs)을 같은 글로."""
    dom, _, rest = text.strip().lower().partition(":")
    return f"{dom[-4:].rjust(4, '0')}:{rest}"


def smi_why(smi):
    """`nvidia-smi` 가 실패한 까닭 한 줄 — 성공이면 `""`."""
    rc = smi.get("rc")
    if rc == 0:
        return ""
    if type(rc) is not int:
        err = smi.get("err")
        err = err if isinstance(err, str) else ""
        return _ERR.get(err) or f"nvidia-smi 를 못 돌렸다({_clean(err)[:SAY_MAX] or '까닭 모름'})"
    if rc in _WHY:
        return _WHY[rc]
    out = smi.get("out")
    say = next((t for ln in (out if isinstance(out, str) else "").splitlines() if (t := _clean(ln).strip())), "")
    return f"nvidia-smi 가 종료 코드 {rc} 로 끝났다" + (f" — {say[:SAY_MAX]}" if say else "")


def _card(addr, vendor, name, **over):
    return {"id": addr, "vendor": vendor, "name": name, "util": None, "used": None, "total": None, "temp": None,
            "asleep": False, "why": "", **over}


def _smi_rows(text):
    """`SMI_GPUS` 의 CSV → `{주소: (uuid, 값 칸들)}`."""
    out = {}
    for ln in (text if isinstance(text, str) else "").splitlines():
        v = [x.strip() for x in ln.split(",", 6)]
        if len(v) != 7 or v[0].count(":") != 2:
            continue
        util = _num(v[2], ("%",))
        out[_addr(_clean(v[0]))] = v[1], {"util": None if util is None else min(100.0, util), "used": _num(v[3], _UNIT),
                                          "total": _num(v[4], _UNIT), "temp": _num(v[5], ("", "C")), "name": _clean(v[6])[:SAY_MAX]}
    return out


def _smi_apps(text, ids, shown):
    """`SMI_APPS` 의 CSV → GPU 를 쓰는 프로세스, 메모리 큰 순. 이름은 명령줄처럼 가린다."""
    rows = []
    for ln in text.splitlines():
        v = [x.strip() for x in ln.split(",", 3)]
        pid = _int(v[0])
        if len(v) == 4 and pid is not None:
            rows.append({"pid": pid, "gpu": ids.get(v[1]), "mem": _num(v[2], _UNIT), "name": shown(_clean(v[3]))})
    return sorted(rows, key=lambda r: (-(r["mem"] or 0), r["pid"]))


def _amd(c, addr, name):
    if c.get("rt") == "suspended":
        return _card(addr, "amd", name, asleep=True)
    f = c.get("files")
    f = {k: v for k, v in f.items() if isinstance(v, str)} if isinstance(f, dict) else {}
    name = _clean(f.get("product_name") or "")[:SAY_MAX] or name
    util, temp = _int(f.get("gpu_busy_percent"), 1000), _int(f.get("temp1_input"), 1_000_000)
    card = _card(addr, "amd", name, util=None if util is None else min(100.0, float(util)), used=_int(f.get("mem_info_vram_used")),
                 total=_int(f.get("mem_info_vram_total")), temp=None if temp is None else temp / 1000)
    if all(card[k] is None for k in ("util", "used", "temp")):
        drv = c.get("driver")
        card["why"] = ("AMD 드라이버가 올라와 있지 않다" if not drv else
                       "amdgpu 의 값 파일을 못 읽었다" if drv == "amdgpu" else f"이 드라이버({_clean(str(drv))[:40]})는 사용률을 내지 않는다")
    return card


def parse(raw, shown):
    """`gpu_raw` 의 답 → `(카드 줄들, 프로세스 줄들 | None)`. 꼴이 틀리거나 GPU 가 없으면 `([], None)`."""
    if not isinstance(raw, dict) or not isinstance(raw.get("cards"), list):
        return [], None
    smi = raw.get("smi") if isinstance(raw.get("smi"), dict) else None
    why = "" if smi is None else smi_why(smi)
    rows = _smi_rows(smi.get("out")) if smi else {}         # 종료 코드가 0 이 아니어도 답한 카드의 값은 쓴다(여럿 중 하나만 빠졌을 때)
    cards = []
    for c in raw["cards"][:CARDS_MAX]:
        if not isinstance(c, dict) or not isinstance(c.get("addr"), str) or c.get("vendor") not in ("nvidia", "amd"):
            continue
        addr, dev = _addr(_clean(c["addr"])), str(c.get("device") or "").lower().removeprefix("0x")
        brand, ven = ("NVIDIA", "10de") if c["vendor"] == "nvidia" else ("AMD", "1002")
        got = pci_name(ven, dev) if re.fullmatch(r"[0-9a-f]{4}", dev) else ""
        name = f"{brand} {got}" if got else f"{brand} GPU"
        if c["vendor"] == "amd":
            cards.append(_amd(c, addr, name))
        elif addr in rows:
            v = rows.pop(addr)[1]
            cards.append(_card(addr, "nvidia", **{**v, "name": v["name"] or name}))
        elif c.get("rt") == "suspended":
            cards.append(_card(addr, "nvidia", name, asleep=True))
        else:
            cards.append(_card(addr, "nvidia", name, why=why or ("nvidia-smi 목록에 이 GPU 가 없다" if smi else "nvidia-smi 의 답이 없다")))
    for addr, (_uuid, v) in list(rows.items())[:CARDS_MAX - len(cards)]:      # WSL — PCI 에는 안 보인다
        cards.append(_card(addr, "nvidia", **v))
    if smi is not None and why and not cards and not raw["cards"]:
        cards.append(_card("nvidia", "nvidia", "NVIDIA GPU", why=why))
    apps = smi.get("apps") if smi and not why else None
    if not isinstance(apps, str):
        return cards, None
    ids = {uuid: addr for addr, (uuid, _v) in _smi_rows(smi.get("out")).items()}
    return cards, _smi_apps(apps, ids, shown)


class Track:
    """PC 하나의 GPU — 언제 물을지와 마지막 값. 고리(사용률 흐름)는 수집기가 든다.

    `word`·`want` 는 아무 스레드나, `take` 는 그 PC 의 값을 먹이는 스레드 하나만 부른다. `now` 는 관제소의 단조 시계다."""

    def __init__(self, shown):
        self._shown = shown
        self._asked = self._none_until = self._bad_until = self._apps_until = None
        self._bad = None                    # 쉬는 동안 되풀이해 보일 `nvidia-smi` 의 실패 답
        self.cards, self.apps, self.seen = [], None, False
        self.apps_why = ""                  # 카드는 읽었는데 프로세스 목록만 못 읽은 까닭

    def want(self, now):
        self._asked = now

    def asking(self, now):
        return self._asked is not None and now - self._asked < ASK_S

    def word(self, now):
        """이번에 물을 말 — `""`(안 묻는다) | `gpu` | `gpu-nosmi`(`nvidia-smi` 는 쉰다) | `gpu-noapps`(프로세스 목록만 쉰다)."""
        if not self.asking(now) or (self._none_until is not None and now < self._none_until):
            return ""
        if self._bad_until is not None and now < self._bad_until:
            return "gpu-nosmi"
        return "gpu-noapps" if self._apps_until is not None and now < self._apps_until else "gpu"

    def take(self, raw, now):
        """받은 원문을 들인다 — GPU 가 없으면 `NONE_S` 동안 다시 안 찾는다."""
        self.seen = True
        smi = raw.get("smi") if isinstance(raw, dict) else None
        if isinstance(smi, dict):
            bad = smi_why(smi) != "" and not _smi_rows(smi.get("out"))      # 읽힌 카드가 있으면 안 쉰다 — 쉬면 묵은 값이 지금 값으로 보인다
            self._bad = {k: smi.get(k) for k in ("rc", "err", "out")} if bad else None
            self._bad_until = now + (SLOW_S if smi.get("err") == "timeout" else BAD_S) if bad else None
            err = smi.get("apps_err")
            if isinstance(err, dict):
                self.apps_why = smi_why(err)
                self._apps_until = now + (SLOW_S if err.get("err") == "timeout" else BAD_S)
            elif "apps" in smi or bad:
                self.apps_why, self._apps_until = "", None
        elif isinstance(raw, dict) and self._bad:
            raw = {**raw, "smi": self._bad}
        self.cards, self.apps = parse(raw, self._shown)
        self._none_until = None if self.cards else now + NONE_S

    def rest(self, now):
        """안 물은 회차 — 보는 이가 없으면 값을 버린다(묵은 값을 지금 값으로 그리지 않는다)."""
        if not self.asking(now):
            self.cards, self.apps, self.seen = [], None, False
