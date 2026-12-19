from datetime import date

from rich.console import Console

from promo import listing
from promo.extract import FLAGS
from promo.fx import Rates

TODAY = date(2026, 12, 19)
RATES = Rates(base="NZD", date="2026-12-18", fetched_at=0, quotes={"USD": 0.5})


def offer(flags: tuple[str, ...] = (), **fields) -> dict:
    defaults = {
        "store": "Nike",
        "title": "25% off sitewide",
        "code": "SNOW25",
        "percent_off": 25,
        "amount_off": None,
        "min_spend": None,
        "currency": None,
        "starts": None,
        "expires": "2026-12-24",
        "conditions": "",
        "flags": {name: name in flags for name in FLAGS},
        "tags": ["shoes", "footwear"],
        "domain": "nike.com",
        "email_id": "a1",
        "thread_id": "18c2f0",
        "subject": "Holiday sale",
        "received": "2026-12-17",
    }
    return {**defaults, **fields}


def select(offers: list[dict], **filters) -> list[str]:
    prepared = listing.prepare(offers, RATES, TODAY)
    chosen = [item for item in prepared if listing.matches(item, listing.Filters(**filters))]
    return [item["title"] for item in chosen]


def test_prepare_converts_amounts_and_names_each_store_consistently():
    offers = [
        offer(store="NIKE", amount_off=10, min_spend=75, currency="USD"),
        offer(store="Nike"),
        offer(store="Nike"),
    ]

    prepared = listing.prepare(offers, RATES, TODAY)

    assert [item["store"] for item in prepared] == ["Nike", "Nike", "Nike"]
    assert prepared[0]["amount_off_main"] == 20
    assert prepared[0]["min_spend_main"] == 150
    assert prepared[0]["days_left"] == 5


def test_filters_on_percent_amount_and_spend():
    offers = [
        offer(title="40% off"),
        offer(title="$10 off $75", percent_off=None, amount_off=10, min_spend=75, currency="USD"),
        offer(title="NZ$15 off", percent_off=None, amount_off=15, currency="NZD"),
    ]
    offers[0]["percent_off"] = 40

    assert select(offers, min_percent=40) == ["40% off"]
    assert select(offers, min_amount=16) == ["$10 off $75"]
    assert select(offers, spend=100) == ["40% off", "NZ$15 off"]
    assert select(offers, spend=150) == ["40% off", "$10 off $75", "NZ$15 off"]


def test_filters_on_flags_words_store_and_end_date():
    offers = [
        offer(title="Members sale", flags=("members", "free_shipping")),
        offer(title="Refer a friend", flags=("referral",), expires=None),
        offer(title="Hoodies", store="Uniqlo", domain="uniqlo.com", tags=["clothing"]),
    ]

    assert select(offers, with_flags=["members"]) == ["Members sale"]
    assert select(offers, without_flags=["referral", "members"]) == ["Hoodies"]
    assert select(offers, words=["FREE", "shipping"]) == ["Members sale"]
    assert select(offers, words=["clothing"]) == ["Hoodies"]
    assert select(offers, store="uniqlo.com") == ["Hoodies"]
    assert select(offers, ends_within=5) == ["Members sale", "Hoodies"]
    assert select(offers, ends_within=4) == []


def test_ordered_puts_missing_values_last_in_either_direction():
    offers = listing.prepare(
        [
            offer(title="small", percent_off=10),
            offer(title="none", percent_off=None),
            offer(title="big", percent_off=50),
        ],
        RATES,
        TODAY,
    )

    rising = listing.ordered(offers, "percent", descending=False)
    falling = listing.ordered(offers, "percent", descending=True)

    assert [item["title"] for item in rising] == ["small", "big", "none"]
    assert [item["title"] for item in falling] == ["big", "small", "none"]


def test_grouped_places_each_store_at_its_first_offer():
    offers = listing.prepare(
        [
            offer(title="Nike old", received="2026-12-01"),
            offer(title="Adidas", store="Adidas", domain="adidas.com", received="2026-12-05"),
            offer(title="Nike new", received="2026-12-10", code="NEW"),
        ],
        RATES,
        TODAY,
    )

    groups = listing.grouped(listing.ordered(offers, "received", descending=False))

    assert [[item["title"] for item in group] for group in groups] == [
        ["Nike old", "Nike new"],
        ["Adidas"],
    ]


def test_as_json_lists_true_flags_and_the_gmail_link():
    data = {"account": "you@gmail.com", "analysed_at": "2026-12-19T10:00:00"}
    offers = listing.prepare([offer(flags=("members",))], RATES, TODAY)

    result = listing.as_json(offers, data, "NZD", RATES)

    assert result["main_currency"] == "NZD"
    assert result["rates_date"] == "2026-12-18"
    assert result["offers"][0]["flags"] == ["members"]
    assert result["offers"][0]["days_left"] == 5
    assert result["offers"][0]["gmail_link"] == (
        "https://mail.google.com/mail/u/you@gmail.com/#all/18c2f0"
    )


def rendered(offers: list[dict]) -> list[str]:
    console = Console(width=200, no_color=True)
    with console.capture() as capture:
        for line in listing.render(offers, "you@gmail.com", "NZD", TODAY):
            console.print(line)
    return capture.get().splitlines()


def test_render_labels_each_detail_of_an_offer():
    offers = listing.prepare(
        [
            offer(
                title="Students: extra £15 off £100+",
                code="STUDENT15",
                percent_off=None,
                amount_off=15,
                min_spend=100,
                currency="USD",
                conditions="Verify with UNiDAYS",
                flags=("sitewide", "free_shipping", "verification"),
            ),
        ],
        RATES,
        TODAY,
    )

    assert rendered(offers) == [
        "Nike  nike.com",
        "  Students: extra £15 off £100+   code STUDENT15",
        "    Saves     ≈ NZD 30 on orders over NZD 200",
        "    Ends      Dec 24, in 5 days",
        "    Covers    everything in the store",
        "    Extras    free shipping",
        "    Needs     proof of status like a student ID",
        "    Note      Verify with UNiDAYS",
        "    Received  Dec 17",
    ]


def test_render_leaves_out_rows_an_offer_has_no_value_for():
    offers = listing.prepare([offer(code=None, expires=None)], RATES, TODAY)

    assert rendered(offers) == [
        "Nike  nike.com",
        "  25% off sitewide",
        "    Ends      no end date",
        "    Received  Dec 17",
    ]


def test_every_flag_has_a_row_in_the_list_output():
    shown = [name for phrases, _ in listing.FLAG_ROWS.values() for name in phrases]

    assert sorted(shown) == sorted(FLAGS)


def test_money_drops_zero_cents():
    assert listing.money(20.0, "NZD") == "NZD 20"
    assert listing.money(1234.5, "NZD") == "NZD 1,234.50"
