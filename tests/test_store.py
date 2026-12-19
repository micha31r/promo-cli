from datetime import date

import pytest

from promo import store
from promo.gmail import Email

TODAY = date(2026, 12, 19)


def offer(**fields) -> dict:
    defaults = {
        "store": "Nike",
        "title": "25% off sitewide",
        "code": "SNOW25",
        "starts": None,
        "expires": "2026-12-24",
        "conditions": "",
        "tags": ["shoes", "footwear"],
        "domain": "nike.com",
        "email_id": "a1",
        "thread_id": "a1",
        "subject": "Holiday sale",
        "received": "2026-12-17",
    }
    return {**defaults, **fields}


def make_email(email_id: str) -> Email:
    return Email(
        id=email_id,
        thread_id=email_id,
        sender="Nike <news@email.nike.com>",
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


def test_dedupe_matches_offers_without_codes_by_title():
    first = offer(code=None, title="Free shipping on $50+", received="2026-12-10")
    second = offer(code=None, title="Free Shipping on $50+!", received="2026-12-12")
    other_store = offer(code=None, title="Free shipping on $50+", domain="uniqlo.com")

    assert store.dedupe([first, second, other_store]) == [second, other_store]


def test_add_batch_leaves_skipped_emails_unread():
    data = store.empty()
    emails = [make_email("a1"), make_email("b2")]
    results = {"a1": [offer(), offer(code="FREESHIP", title="Free shipping")]}

    found, skipped = store.add_batch(data, emails, results, TODAY)

    assert (found, skipped) == (2, ["b2"])
    assert data["read"] == {"a1": "2026-12-17"}
    assert len(data["offers"]) == 2


def test_add_batch_marks_emails_without_offers_as_read():
    data = store.empty()

    store.add_batch(data, [make_email("a1")], {"a1": []}, TODAY)

    assert data["read"] == {"a1": "2026-12-17"}
    assert data["offers"] == []


def test_by_store_groups_by_domain_with_the_most_common_name():
    offers = [
        offer(store="NIKE", title="b", expires=None),
        offer(store="Nike", title="a", expires="2026-12-30", code="A"),
        offer(store="Nike", title="c", expires="2026-12-21", code="C"),
        offer(store="Adidas", domain="adidas.com"),
    ]

    groups = store.by_store(offers)

    assert [label for label, _ in groups] == ["Adidas", "Nike"]
    assert [item["title"] for item in groups[1][1]] == ["c", "a", "b"]


def test_search_needs_every_word_and_checks_tags():
    offers = [
        offer(),
        offer(store="Uniqlo", domain="uniqlo.com", title="$10 off $75", tags=["clothing"]),
    ]

    assert store.search(offers, "footwear") == [offers[0]]
    assert store.search(offers, "nike clothing") == []
    assert store.search(offers, "") == offers


def test_save_and_load_round_trip(promo_home):
    data = store.empty()
    data["offers"].append(offer())

    store.save(data)

    assert store.load() == data
    assert not (promo_home / "promos.tmp").exists()


def test_lock_refuses_a_second_run():
    with store.lock():
        with pytest.raises(store.StoreBusy):
            with store.lock():
                pass
