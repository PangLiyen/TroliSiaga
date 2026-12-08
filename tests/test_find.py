from datetime import timedelta

from app import find, stock

from conftest import NOW


def put(conn, cfg, location, item="adrenaline", days=200, lot="A1"):
    drawer = "shelf" if location == "PHARM" else cfg.items[item]["drawer"]
    stock.receive(conn, cfg, item=item, lot=lot,
                  expiry=(NOW.date() + timedelta(days=days)).isoformat(), qty=1,
                  location=location, drawer=drawer, who="t", now=NOW)


def test_typo_tolerant_and_look_alikes_stay_separate(cfg):
    assert find.matching_items(cfg, "adrenalin")[0][0] == "adrenaline"
    assert find.matching_items(cfg, "atropin")[0][0] == "atropine"
    assert find.matching_items(cfg, "bicarb")[0][0] == "sodium_bicarbonate"
    assert find.matching_items(cfg, "noradrenaline") == []
    assert find.matching_items(cfg, "zzz") == []


def test_order_usable_then_nearest_then_expiry_and_expired_last(conn, cfg):
    put(conn, cfg, "WARD5A", lot="FAR")
    put(conn, cfg, "ICU", lot="NEAR-LATE", days=300)
    put(conn, cfg, "ICU", lot="NEAR-SOON", days=100)
    put(conn, cfg, "ED", lot="HERE-OLD", days=-1)
    [group] = find.find(conn, cfg, "adrenaline", "ED", NOW)[:1]
    assert [r["lot"] for r in group["results"]] == ["NEAR-SOON", "NEAR-LATE", "FAR", "HERE-OLD"]
    assert not group["results"][-1]["usable"]


def test_expiry_is_judged_by_the_local_date(conn, cfg):
    stock.receive(conn, cfg, item="adrenaline", lot="L", expiry="2026-12-08", qty=1,
                  location="ED", drawer="1", who="t", now=NOW)
    after_midnight_in_malaysia = NOW.replace(hour=18)  # 02:00 on 9 December
    [result] = find.find(conn, cfg, "adrenaline", "ED", after_midnight_in_malaysia)[0]["results"]
    assert result["expired"] and not result["usable"]


def test_item_list_counts_only_usable_units(conn, cfg):
    put(conn, cfg, "ED", lot="OK")
    put(conn, cfg, "ICU", lot="OK2")
    put(conn, cfg, "ICU", lot="OLD", days=-1)
    listed = {i["item"]: i for i in find.items(conn, cfg, NOW)}
    assert set(listed) == set(cfg.items)  # every item, stocked or not
    assert (listed["adrenaline"]["usable"], listed["adrenaline"]["places"]) == (2, 2)
    assert (listed["atropine"]["usable"], listed["atropine"]["places"]) == (0, 0)
    names = [i["name"] for i in find.items(conn, cfg, NOW)]
    assert names == sorted(names)


def test_choosing_an_item_shows_that_item_only(conn, cfg):
    put(conn, cfg, "ED")
    [group] = find.find(conn, cfg, "", None, NOW, item="adrenaline")
    assert (group["item"], group["exact"], len(group["results"])) == ("adrenaline", True, 1)
    assert find.find(conn, cfg, "", None, NOW, item="not_an_item") == []
