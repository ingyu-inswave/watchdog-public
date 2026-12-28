"""PC 의 트래픽 세기(`pcnet.py`, 이슈 #20768) — 누적 바이트의 차이를 하루와 1시간으로 모은다."""
import json
import time

import pytest

import pcnet

D0 = time.mktime((2026, 12, 28, 9, 0, 0, 0, 0, -1))         # 월요일 09:00 — 날은 이 머신의 자정에 바뀐다
MID = time.mktime((2026, 12, 29, 0, 0, 0, 0, 0, -1))
DAY = 86400
G = pcnet.GB


@pytest.fixture
def meter(tmp_path):
    return pcnet.Meter(lambda: str(tmp_path / "pcs-net.json"))


def _feed(m, wall, total, *, name="lg", host="h1", mono=None, dev="eno1"):
    """장치 하나의 누적(받음)만 바꿔 먹인다. `mono` 를 안 주면 재부팅 없이 켜져 있던 PC 다."""
    m.feed(name, host, wall - D0 + 1e6 if mono is None else mono, {dev: (total, 0)}, wall)


def test_first_sample_is_a_base(meter):
    assert meter.look("lg", D0) is None
    _feed(meter, D0, 900 * G)
    assert meter.look("lg", D0) == {"day": 0, "hour": 0, "since": D0, "at": D0, "top_day": None, "top_hour": None}


def test_adds_difference_over_both_ways_and_devices(meter):
    meter.feed("lg", "h1", 1000, {"eno1": (100, 200), "wlp0": (10, 20)}, D0)
    meter.feed("lg", "h1", 1030, {"eno1": (150, 201), "wlp0": (17, 20)}, D0 + 30)
    got = meter.look("lg", D0 + 30)
    assert (got["day"], got["hour"], got["at"]) == (58, 58, D0 + 30)
    assert meter.look("tower", D0 + 30) is None


def test_reboot_adds_counts_since_boot(meter):
    _feed(meter, D0, 100, mono=5000)
    _feed(meter, D0 + 30, 40, mono=20)
    assert meter.look("lg", D0 + 30)["day"] == 40
    _feed(meter, D0 + 60, 70, mono=5)               # 누적이 앞보다 커져 있어도 켜진 뒤의 수 전부다
    assert meter.look("lg", D0 + 60)["day"] == 110


def test_reset_device_and_new_device(meter):
    meter.feed("lg", "h1", 1000, {"eno1": (100, 100)}, D0)
    meter.feed("lg", "h1", 1030, {"eno1": (120, 5), "wlp0": (7, 1)}, D0 + 30)
    assert meter.look("lg", D0 + 30)["day"] == 25 + 8            # 받음은 앞 표본보다 는 20, 보냄은 다시 센 5


def test_one_way_going_back_does_not_pour_the_other_way(meter):
    """한 방향만 줄었을 때 다른 방향의 켜진 뒤 누적이 통째로 더해지지 않는다."""
    meter.feed("lg", "h1", 1000, {"eno1": (900 * G, 50)}, D0)
    meter.feed("lg", "h1", 1030, {"eno1": (900 * G + 7, 3)}, D0 + 30)
    assert meter.look("lg", D0 + 30)["day"] == 10


def test_device_missing_for_a_while_is_not_new(meter):
    """한 회차 안 보였다 돌아온 장치의 켜진 뒤 누적이 통째로 더해지지 않는다."""
    meter.feed("lg", "h1", 1000, {"eno1": (1, 0), "wlp0": (500 * G, 0)}, D0)
    meter.feed("lg", "h1", 1030, {"eno1": (2, 0)}, D0 + 30)
    meter.feed("lg", "h1", 1060, {"eno1": (3, 0), "wlp0": (500 * G + 10, 0)}, D0 + 60)
    assert meter.look("lg", D0 + 60)["day"] == 12


def test_other_host_is_a_new_base(meter):
    _feed(meter, D0, 0)
    _feed(meter, D0 + 30, 50)
    _feed(meter, D0 + 60, 900 * G, host="h2")
    got = meter.look("lg", D0 + 60)
    assert (got["day"], got["hour"]) == (50, 50)
    assert got["since"] == D0                       # 합은 앞 기계의 첫 표본부터다 — 바뀐 때로 옮기면 50 이 그 뒤의 양으로 읽힌다
    _feed(meter, D0 + 90, 900 * G + 7, host="h2")
    assert meter.look("lg", D0 + 90)["day"] == 57


def test_other_host_on_a_new_day(meter):
    _feed(meter, MID - 60, 0)
    _feed(meter, MID - 30, 50)
    _feed(meter, MID + 30, 900 * G, host="h2")
    got = meter.look("lg", MID + 30)
    assert (got["day"], got["since"], got["top_day"]) == (0, MID + 30, ["2026-12-28", 50])


def test_short_gap_over_midnight_goes_to_new_day(meter):
    _feed(meter, MID - 60, 0)
    _feed(meter, MID - 20, 5)
    _feed(meter, MID + 10, 12)
    got = meter.look("lg", MID + 10)
    assert (got["day"], got["since"], got["hour"], got["top_day"]) == (7, None, 12, ["2026-12-28", 5])


def test_long_gap_over_midnight_is_dropped_and_marks_since(meter):
    _feed(meter, MID - 700, 0)
    _feed(meter, MID + 300, 5 * G)
    got = meter.look("lg", MID + 300)
    assert (got["day"], got["hour"], got["since"]) == (0, 0, MID + 300)
    _feed(meter, MID + 330, 5 * G + 3)
    assert meter.look("lg", MID + 330)["day"] == 3


def test_long_gap_same_day_counts_for_day_not_hour(meter):
    _feed(meter, D0, 0)
    _feed(meter, D0 + pcnet.GAP_S, 4)
    _feed(meter, D0 + 2 * pcnet.GAP_S + 1, 10)
    got = meter.look("lg", D0 + 2 * pcnet.GAP_S + 1)
    assert (got["day"], got["hour"], got["since"]) == (10, 4, D0)


def test_look_after_midnight_without_a_sample(meter):
    _feed(meter, MID - 60, 0)
    _feed(meter, MID - 30, 5)
    got = meter.look("lg", MID + 5)
    assert (got["day"], got["since"], got["at"], got["hour"]) == (0, None, MID - 30, 5)


def test_clock_set_back_over_midnight_keeps_the_day(meter):
    """시계가 자정 너머로 되돌아와도 이미 센 날을 0 부터 다시 세지 않는다."""
    _feed(meter, MID - 60, 0)
    _feed(meter, MID - 30, 5)
    _feed(meter, MID + 10, 7)
    _feed(meter, MID - 20, 10, mono=2e6)
    assert meter.look("lg", MID - 20)["day"] == 8


def test_hour_window_slides(meter):
    _feed(meter, D0, 0)
    _feed(meter, D0 + 30, 9)
    assert meter.look("lg", D0 + 59 * 60)["hour"] == 9
    assert meter.look("lg", D0 + 61 * 60)["hour"] == 0
    assert meter.look("lg", D0 + 61 * 60)["day"] == 9


def test_survives_restart(meter, tmp_path):
    _feed(meter, D0, 0)
    _feed(meter, D0 + 30, 9)
    meter.save()
    again = pcnet.Meter(lambda: str(tmp_path / "pcs-net.json"))
    assert again.look("lg", D0 + 30) == meter.look("lg", D0 + 30)
    _feed(again, D0 + 60, 11)
    assert (again.look("lg", D0 + 60)["day"], again.look("lg", D0 + 60)["hour"]) == (11, 11)
    assert [p.name for p in tmp_path.glob("pcs-net*")] == ["pcs-net.json"]


def test_save_before_reading_keeps_the_file(meter, tmp_path):
    _feed(meter, D0, 0)
    meter.save()
    again = pcnet.Meter(lambda: str(tmp_path / "pcs-net.json"))
    again.save()
    assert pcnet.Meter(lambda: str(tmp_path / "pcs-net.json")).look("lg", D0) is not None


def test_save_failure_is_one_line(tmp_path, capsys):
    (tmp_path / "f").write_text("")
    m = pcnet.Meter(lambda: str(tmp_path / "f" / "pcs-net.json"))
    _feed(m, D0, 0)
    m.save()
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "pcs-net.json" in err


def _broken_cells():
    """멀쩡한 파일에서 칸 하나씩만 어긋난 것 — 실제로 쓴 모양을 바탕으로 만들어 모양이 바뀌면 함께 따라간다."""
    good = {"host": "h1", "mono": 5.0, "at": D0, "counts": {"eno1": [1, 2]}, "mins": {str(int(D0 // 60)): 3},
            "days": {"2026-12-28": {"sum": 3, "hour": 3, "since": None}}}
    day = good["days"]["2026-12-28"]
    yield from ({**good, k: v} for k, v in (
        ("host", 3), ("mono", "5"), ("mono", None), ("at", "x"), ("at", 1e300), ("at", float("nan")), ("at", True), ("counts", [1]),
        ("counts", {"eno1": [1]}), ("counts", {"eno1": [1, "2"]}), ("counts", {"eno1": 7}), ("mins", []), ("mins", {"x": 1}),
        ("mins", {"1": "1"}), ("mins", {"1": -1}), ("days", 3), ("days", {"어제": day}), ("days", {"20261228": day}),
        ("days", {"2026-12-28": 3}), ("days", {"2026-12-28": {**day, "sum": 1.5}}), ("days", {"2026-12-28": {**day, "since": "09:12"}})))
    yield {k: v for k, v in good.items() if k != "days"}
    yield 3


@pytest.mark.parametrize("text", ["", "{", "[]", "3", "null", "[" * 100_000, '{"pcs": []}', '{"lg": 3}', b"\xff\xfe"]
                         + [json.dumps({"pcs": {"lg": c}}) for c in _broken_cells()])
def test_broken_file_starts_empty(meter, tmp_path, text):
    (tmp_path / "pcs-net.json").write_bytes(text if isinstance(text, bytes) else text.encode())
    assert meter.look("lg", D0) is None
    _feed(meter, D0, 5 * G)
    _feed(meter, D0 + 30, 5 * G + 1)
    assert meter.look("lg", D0 + 30)["day"] == 1


def test_broken_entry_leaves_the_others(meter, tmp_path):
    _feed(meter, D0, 0, name="tower")
    meter.save()
    f = tmp_path / "pcs-net.json"
    raw = json.loads(f.read_text())
    raw["pcs"]["lg"] = {"host": 1}
    f.write_text(json.dumps(raw))
    again = pcnet.Meter(lambda: str(f))
    assert again.look("lg", D0) is None and again.look("tower", D0) is not None


@pytest.mark.parametrize("mono, counts", [
    (1030, None), (1030, {}), (1030, []), (1030, {"eno1": None}), (1030, {"eno1": (9,)}), (1030, {"eno1": ("9", 0)}), (1030, {"eno1": (-1, 0)}),
    (1030, {"eno1": (1 << 70, 0)}), (1030, {3: (9, 0)}), (None, {"eno1": (9, 0)}), ("1030", {"eno1": (9, 0)}), (float("nan"), {"eno1": (9, 0)})])
def test_unmeasured_sample_changes_nothing(meter, mono, counts):
    """다른 PC 가 보낸 값이라 형을 믿지 않는다 — 못 잰 회차는 없던 것이고 다음 회차의 차이가 그 몫까지 더한다."""
    meter.feed("lg", "h1", 1000, {"eno1": (5, 0)}, D0)
    meter.feed("lg", "h1", mono, counts, D0 + 30)
    assert meter.look("lg", D0 + 30)["at"] == D0
    meter.feed("lg", "h1", 1060, {"eno1": (11, 0)}, D0 + 60)
    assert meter.look("lg", D0 + 60)["day"] == 6


def test_keep_drops_names(meter, tmp_path):
    for n in ("lg", "tower"):
        _feed(meter, D0, 0, name=n)
    meter.save()
    again = pcnet.Meter(lambda: str(tmp_path / "pcs-net.json"))
    again.keep(["tower"])
    assert again.look("lg", D0) is None and again.look("tower", D0) is not None


def test_tops_skip_today_and_keep_seven_days(meter, tmp_path):
    total = 0
    for back, used in ((20, 1), (8, 900), (7, 70), (3, 50), (0, 500)):
        t = D0 - back * DAY
        _feed(meter, t, total)
        total += used
        _feed(meter, t + 30, total)
    got = meter.look("lg", D0 + 30)
    assert got["day"] == 500
    assert got["top_day"] == ["2026-12-21", 70] and got["top_hour"] == ["2026-12-21", 70]
    meter.save()
    assert sorted(json.loads((tmp_path / "pcs-net.json").read_text())["pcs"]["lg"]["days"]) == [
        "2026-12-20", "2026-12-21", "2026-12-25", "2026-12-28"]            # 14일보다 오래된 날은 버린다


def test_top_hour_is_the_days_largest_window(meter):
    t = D0 - DAY
    _feed(meter, t, 0)
    _feed(meter, t + 30, 30)
    _feed(meter, t + 60, 50)
    _feed(meter, t + 7200, 50)
    _feed(meter, t + 7230, 60)
    got = meter.look("lg", D0)
    assert (got["top_day"], got["top_hour"]) == (["2026-12-27", 60], ["2026-12-27", 50])


DEV = """Inter-|   Receive                                                |  Transmit
 face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed
    lo: 1 0 0 0 0 0 0 0 1 0 0 0 0 0 0 0
  eno1: 100 0 0 0 0 0 0 0 200 0 0 0 0 0 0 0
  wlp0:30 0 0 0 0 0 0 0 40 0 0 0 0 0 0 0
   wg0: 5 0 0 0 0 0 0 0 5 0 0 0 0 0 0 0
docker0: 6 0 0 0 0 0 0 0 6 0 0 0 0 0 0 0
 veth1: 7 0 0 0 0 0 0 0 7 0 0 0 0 0 0 0
"""


def test_phys_skips_virtual():
    real = {"/sys/class/net/eno1/device", "/sys/class/net/wlp0/device"}
    assert pcnet.phys(DEV, real.__contains__) == {"eno1": (100, 200), "wlp0": (30, 40)}


@pytest.mark.parametrize("text", [None, "", 3, "a\nb\n eno1: 1 2", "a\nb\n eno1: x 0 0 0 0 0 0 0 0"])
def test_phys_of_broken_text_is_empty(text):
    assert pcnet.phys(text, lambda p: True) == {}


def test_local_counts_reads_this_machine_or_none(monkeypatch):
    monkeypatch.setattr(pcnet, "NET_DEV", "/no/such/file")
    assert pcnet.local_counts() is None


def test_gb_words():
    assert [pcnet.gb(int(x * G)) for x in (0, 0.84, 21.3, 99.94, 99.97, 120.4)] == ["0.0", "0.8", "21.3", "99.9", "100", "120"]


def _t(day, hour=0):
    return {"day": day, "hour": hour, "since": None, "at": D0, "top_day": None, "top_hour": None}


def test_over_edges():
    assert pcnet.over({}, _t(900 * G, 900 * G)) == []
    assert pcnet.over({"net_cap_gb": 0, "net_hour_gb": None}, _t(900 * G, 900 * G)) == []
    row = {"net_cap_gb": 20, "net_hour_gb": 10}
    assert pcnet.over(row, None) == []
    assert pcnet.over(row, _t(20 * G - 1, 10 * G - 1)) == []
    assert [o["code"] for o in pcnet.over(row, _t(20 * G))] == ["cap_day"]
    both = pcnet.over(row, _t(int(21.3 * G), int(10.4 * G)))
    assert both == [
        {"code": "cap_day", "used": int(21.3 * G), "cap": 20, "text": "오늘 트래픽 한도를 넘었다 — 21.3 / 20 GB"},
        {"code": "cap_hour", "used": int(10.4 * G), "cap": 10, "text": "1시간 트래픽 한도를 넘었다 — 10.4 / 10 GB"}]
    assert tuple(o["code"] for o in both) == pcnet.CODES


def test_odd_host_name_does_not_break_save(tmp_path):
    path = str(tmp_path / "net.json")
    m = pcnet.Meter(lambda: path)
    m.feed("a", "h\udc80", 10.0, {"eno1": (1, 1)}, 1_800_000_000.0)
    m.save()
    m.feed("a", "h\udc80", 40.0, {"eno1": (6, 1)}, 1_800_000_030.0)
    m.save()
    assert pcnet.Meter(lambda: path).look("a", 1_800_000_030.0)["day"] == 5
