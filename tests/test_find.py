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
