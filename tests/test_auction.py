from datetime import datetime, timezone

from shelfspace.auction import (
    RESERVE_CPC_CENTS,
    Campaign,
    Delivery,
    estimated_ctr,
    pace_probability,
    run_auction,
    words,
)

NOON = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def camp(cid, bid, budget=10_000, kws=("running shoes",), cats=("running",), product=None, active=True):
    return Campaign(cid, f"adv-{cid}", product or f"p-{cid}", tuple(kws), tuple(cats), bid, budget, active)


def test_words_folds_simple_plurals():
    assert {"shoe", "shoes", "trail"} <= words("Trail Shoes")


def test_second_price_pays_just_enough_to_beat_the_next():
    a, b, c = camp("a", 100), camp("b", 60), camp("c", 30)
    out = run_auction([a, b, c], {}, "running shoes", None, 2, NOON)
    assert [w.campaign.id for w in out.winners] == ["a", "b"]
    # Same pCTR and relevance, so price = next bid + 1 cent.
    assert out.winners[0].price_cents == 61
    assert out.winners[1].price_cents == 31
    assert [lo.reason for lo in out.losers] == ["outranked"]


def test_price_never_above_bid_and_never_below_reserve():
    out = run_auction([camp("a", 40)], {}, "shoes", None, 2, NOON)
    assert out.winners[0].price_cents == RESERVE_CPC_CENTS
    for bid in (6, 7, 50):
        o = run_auction([camp("a", bid), camp("b", bid)], {}, "shoes", None, 2, NOON)
        assert all(RESERVE_CPC_CENTS <= w.price_cents <= w.campaign.max_bid_cents for w in o.winners)


def test_higher_ctr_can_beat_higher_bid_and_pays_less_than_its_bid():
    good = camp("good", 50)
    rich = camp("rich", 70)
    delivery = {"good": Delivery(impressions=2000, clicks=120), "rich": Delivery(impressions=2000, clicks=20)}
    out = run_auction([rich, good], delivery, "shoes", None, 1, NOON)
    w = out.winners[0]
    assert w.campaign.id == "good"
    expected = int(70 * estimated_ctr(delivery["rich"]) / estimated_ctr(delivery["good"])) + 1
    assert w.price_cents == expected < 50


def test_relevance_is_the_share_of_query_words_covered():
    full = camp("full", 50, kws=("trail running shoes",))
    half = camp("half", 70, kws=("recovery sandals", "running"))
    out = run_auction([half, full], {}, "running shoes", None, 2, NOON)
    assert [w.campaign.id for w in out.winners] == ["full", "half"]  # 50 * 1.0 beats 70 * 0.5
    assert [w.relevance for w in out.winners] == [1.0, 0.5]


def test_category_match_counts_less_than_keyword_match():
    kw = camp("kw", 50, kws=("trail shoes",))
    cat = camp("cat", 70, kws=("espresso",))
    out = run_auction([kw, cat], {}, "trail shoes", "running", 1, NOON)
    assert out.winners[0].campaign.id == "kw"  # 50 * 1.0 beats 70 * 0.6


def test_no_match_inactive_and_spent_budgets_are_reported():
    camps = [camp("x", 50, kws=("coffee",), cats=("coffee",)), camp("off", 50, active=False), camp("broke", 50, budget=100)]
    out = run_auction(camps, {"broke": Delivery(spent_cents=98)}, "shoes", None, 2, NOON)
    assert out.winners == []
    assert {lo.campaign_id: lo.reason for lo in out.losers} == {"x": "no_match", "off": "inactive", "broke": "budget_spent"}


def test_one_slot_per_product():
    a, b = camp("a", 80, product="same"), camp("b", 70, product="same")
    out = run_auction([a, b, camp("c", 10)], {}, "shoes", None, 2, NOON)
    assert [w.campaign.id for w in out.winners] == ["a", "c"]


def test_pacing_backs_off_when_spend_runs_ahead_of_the_clock():
    assert pace_probability(1000, 400, NOON) == 1.0      # 40% spent at 50% of the day
    assert pace_probability(1000, 550, NOON) == 1.0      # inside the 5% slack
    assert 0 < pace_probability(1000, 750, NOON) < 0.5   # well ahead
    assert pace_probability(1000, 1000, NOON) == 0.0


def test_paced_campaign_sits_out_on_a_losing_coin_flip():
    a = camp("a", 90, budget=1000)
    d = {"a": Delivery(spent_cents=750)}
    p = pace_probability(1000, 750, NOON)
    assert run_auction([a], d, "shoes", None, 1, NOON, rand=p + 0.01).losers[0].reason == "paced"
    assert run_auction([a], d, "shoes", None, 1, NOON, rand=p - 0.01).winners[0].campaign.id == "a"


def test_index_returns_the_same_winners_as_a_full_scan():
    from shelfspace.auction import CampaignIndex

    camps = [camp("a", 50), camp("b", 40, kws=("espresso",), cats=("coffee",)), camp("c", 30, kws=("trail",))]
    idx = CampaignIndex(camps)
    for q, cat in [("running shoes", None), ("espresso", None), ("anything", "coffee"), ("trail shoes", "running")]:
        full = run_auction(camps, {}, q, cat, 2, NOON)
        fast = run_auction(idx.candidates(q, cat), {}, q, cat, 2, NOON)
        assert [(w.campaign.id, w.price_cents) for w in full.winners] == [(w.campaign.id, w.price_cents) for w in fast.winners]
