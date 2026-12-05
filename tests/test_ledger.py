import random
from datetime import date, datetime, timedelta, timezone

from shelfspace.ledger import Ledger, spend_increments
from shelfspace.tokens import Placement

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def pl(cid="c1", price=30):
    return Placement("a", cid, "p", 0, price, "u", 0)


def test_click_is_charged_once():
    led = Ledger(NOW.date())
    assert led.click("e1", pl(), 1000, NOW).status == "accepted"
    assert led.click("e1", pl(), 1000, NOW).status == "duplicate"
    assert led.delivery["c1"].spent_cents == 30
    assert len(led.queue) == 1


def test_never_charged_past_the_budget_in_any_order():
    rng = random.Random(1)
    for _ in range(200):
        budget = rng.randint(50, 400)
        led = Ledger(NOW.date())
        charged = 0
        for i in range(rng.randint(1, 40)):
            r = led.click(f"e{i}", pl(price=rng.randint(5, 120)), budget, NOW)
            charged += r.charged_cents
        assert charged == led.delivery["c1"].spent_cents <= budget


def test_over_budget_click_is_recorded_but_free():
    led = Ledger(NOW.date())
    led.click("e1", pl(price=90), 100, NOW)
    r = led.click("e2", pl(price=20), 100, NOW)
    assert (r.status, r.charged_cents) == ("over_budget", 0)
    assert [e.price_cents for e in led.queue] == [90, 0]
    assert led.delivery["c1"].clicks == 2


def test_db_duplicates_are_undone_after_a_restart():
    led = Ledger(NOW.date())
    led.load(NOW.date(), [("c1", 30, 1, 1)])  # e1 was already stored before the restart
    led.click("e1", pl(), 1000, NOW)            # replayed: memory does not know it any more
    assert led.delivery["c1"].spent_cents == 60
    batch = led.take(10)
    assert spend_increments(batch, inserted=set()) == {}
    assert led.undo_duplicates(batch, inserted=set()) == 1
    assert led.delivery["c1"].spent_cents == 30 and led.delivery["c1"].clicks == 1


def test_failed_flush_keeps_order():
    led = Ledger(NOW.date())
    for i in range(5):
        led.impression(f"e{i}", pl(), NOW)
    batch = led.take(3)
    led.impression("e5", pl(), NOW)
    led.put_back(batch)
    assert [e.event_id for e in led.queue] == ["e0", "e1", "e2", "e3", "e4", "e5"]


def test_new_utc_day_starts_from_zero():
    led = Ledger(NOW.date())
    led.click("e1", pl(), 1000, NOW)
    led.click("e2", pl(), 1000, NOW + timedelta(hours=13))
    assert led.day == date(2026, 12, 6)
    assert led.delivery["c1"].spent_cents == 30


def test_backpressure_when_queue_is_full():
    led = Ledger(NOW.date(), max_queue=2)
    led.impression("e1", pl(), NOW)
    led.impression("e2", pl(), NOW)
    assert led.impression("e3", pl(), NOW).status == "backpressure"
