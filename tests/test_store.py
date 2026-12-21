from datetime import date

import pytest

from promo import store
from promo.schema import FLAGS
from promo.gmail import Email

TODAY = date(2026, 12, 19)


def offer(**fields) -> dict:
    defaults = {
        "store": "Nike",
        "title": "25% off sitewide",
        "code": "SNOW25",
        "price": None,
        "percent_off": {"min": 25, "max": 25},
        "amount_off": None,
        "credit": None,
        "min_spend": None,
        "currency": None,
        "starts": None,
        "expires": "2026-12-24",
        "conditions": "",
        "excludes": "",
        "flags": {name: False for name in FLAGS},
        "tags": ["shoes", "footwear"],
        "comparison": None,
        "sources": [],
        "sender": "news@email.nike.com",
        "email_id": "a1",
        "gmail_link": "https://mail.google.com/mail/u/you@gmail.com/#all/a1",
        "subject": "Holiday sale",
        "received": "2026-12-17",
    }
    return {**defaults, **fields}


def make_email(email_id: str) -> Email:
    return Email(
        id=email_id,
        sender="Nike <news@email.nike.com>",
        address="news@email.nike.com",
        domain="nike.com",
        subject="Holiday sale",
        received="2026-12-17",
        text="25% off",
    )


@pytest.fixture(autouse=True)
def promo_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_HOME", str(tmp_path))
    return tmp_path


def test_active_drops_expired_offers_and_keeps_undated_ones():
    offers = [
        offer(expires="2026-12-18"),
        offer(expires="2026-12-19"),
        offer(expires=None),
    ]

    assert [item["expires"] for item in store.active(offers, TODAY)] == ["2026-12-19", None]


def test_dedupe_keeps_the_newest_copy_of_a_code():
    older = offer(received="2026-12-10", expires="2026-12-20")
    newer = offer(received="2026-12-17", expires="2026-12-31", code="snow25")

    assert store.dedupe([newer, older]) == [newer]


def test_dedupe_keeps_different_deals_that_share_a_code():
    shoes = offer(title="20% off shoes", code="SNOW25")
    shipping = offer(title="Free shipping", code="SNOW25")

    assert store.dedupe([shoes, shipping]) == [shoes, shipping]


def test_dedupe_matches_offers_without_codes_by_title():
    first = offer(code=None, title="Free shipping on $50+", received="2026-12-10")
    second = offer(code=None, title="Free Shipping on $50+!", received="2026-12-12")
    other_store = offer(code=None, title="Free shipping on $50+", store="Uniqlo")

    assert store.dedupe([first, second, other_store]) == [second, other_store]


def analysed() -> dict:
    return {**store.empty(), "account": "you@gmail.com"}


def test_add_batch_leaves_skipped_emails_unread():
    data = analysed()
    emails = [make_email("a1"), make_email("b2")]
    results = {"a1": [offer(), offer(code="FREESHIP", title="Free shipping")]}

    found, skipped = store.add_batch(data, emails, results, [], TODAY)

    assert (found, skipped) == (2, ["b2"])
    assert data["read"] == {"a1": "2026-12-17"}
    assert len(data["offers"]) == 2


def test_add_batch_marks_emails_without_offers_as_read():
    data = analysed()

    store.add_batch(data, [make_email("a1")], {"a1": []}, [], TODAY)

    assert data["read"] == {"a1": "2026-12-17"}
    assert data["offers"] == []


def test_add_batch_removes_the_saved_offers_a_new_one_replaces():
    data = analysed()
    older = offer(code=None, title="Up to 60% off")
    unrelated = offer(code=None, title="$5 meals")
    data["offers"] = [older, unrelated]
    results = {"a1": [offer(code=None, title="Winter sale: up to 60% off")]}

    store.add_batch(data, [make_email("a1")], results, [older], TODAY)

    assert [item["title"] for item in data["offers"]] == ["$5 meals", "Winter sale: up to 60% off"]


def test_add_batch_links_each_offer_to_its_email():
    data = analysed()
    results = {"a1": [offer()], "b2": [offer(code="FREESHIP")]}

    store.add_batch(data, [make_email("a1"), make_email("b2")], results, [], TODAY)

    assert [item["gmail_link"] for item in data["offers"]] == [
        "https://mail.google.com/mail/u/you@gmail.com/#all/a1",
        "https://mail.google.com/mail/u/you@gmail.com/#all/b2",
    ]


def test_save_and_load_round_trip(promo_home):
    data = store.empty()
    data["offers"].append(offer())

    store.save(data)

    assert store.load() == data
    assert not (promo_home / "promos.tmp").exists()


def test_load_starts_over_when_the_saved_format_is_older(promo_home):
    (promo_home / "promos.json").write_text('{"read": {"a1": "2026-12-17"}, "offers": []}')

    assert store.load() == store.empty()


def test_lock_refuses_a_second_run():
    with store.lock():
        with pytest.raises(store.StoreBusy):
            with store.lock():
                pass
