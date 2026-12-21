from datetime import date

from rich.console import Console
from rich.text import Text

from promo import listing
from promo.schema import FLAGS
from promo.fx import Rates

TODAY = date(2026, 12, 19)
RATES = Rates(base="NZD", date="2026-12-18", fetched_at=0, quotes={"USD": 0.5})
DATA = {"account": "you@gmail.com", "analysed_at": "2026-12-19T10:00:00"}


def span(low: float | None, high: float) -> dict:
    return {"min": low, "max": high}


def offer(flags: tuple[str, ...] = (), **fields) -> dict:
    defaults = {
        "store": "Nike",
        "title": "25% off sitewide",
        "code": "SNOW25",
        "price": None,
        "percent_off": span(25, 25),
        "amount_off": None,
        "credit": None,
        "min_spend": None,
        "currency": None,
        "starts": None,
        "expires": "2026-12-24",
        "conditions": "",
        "excludes": "",
        "flags": {name: name in flags for name in FLAGS},
        "tags": ["shoes", "footwear"],
        "comparison": None,
        "sources": [],
        "sender": "news@nike.com",
        "email_id": "a1",
        "gmail_link": "https://mail.google.com/mail/u/you@gmail.com/#all/a1",
        "subject": "Holiday sale",
        "received": "2026-12-17",
    }
    return {**defaults, **fields}


def select(offers: list[dict], rates: Rates | None = RATES, **filters) -> list[str]:
    prepared = listing.prepare(offers, "NZD", rates, TODAY)
    chosen = [item for item in prepared if listing.matches(item, listing.Filters(**filters))]
    return [item["title"] for item in chosen]


def test_prepare_converts_amounts_and_names_each_store_consistently():
    offers = [
        offer(store="NIKE", amount_off=span(None, 10), min_spend=75, currency="USD"),
        offer(store="Nike"),
        offer(store="Nike"),
    ]

    prepared = listing.prepare(offers, "NZD", RATES, TODAY)

    assert [item["store"] for item in prepared] == ["Nike", "Nike", "Nike"]
    assert prepared[0]["amount_off_main"] == span(None, 20)
    assert prepared[0]["min_spend_main"] == 150
    assert prepared[0]["days_left"] == 5


def test_prepare_keeps_the_stores_of_one_sender_apart():
    offers = [
        offer(store="Mobbin", sender="team@recent.design"),
        offer(store="Framer", sender="team@recent.design"),
    ]

    prepared = listing.prepare(offers, "NZD", RATES, TODAY)

    assert [item["store"] for item in prepared] == ["Mobbin", "Framer"]


def test_filters_on_percent_amount_and_spend():
    offers = [
        offer(title="30-50% off", percent_off=span(30, 50)),
        offer(
            title="$10 off $75",
            percent_off=None,
            amount_off=span(10, 10),
            min_spend=75,
            currency="USD",
        ),
        offer(title="NZ$15 off", percent_off=None, amount_off=span(15, 15), currency="NZD"),
    ]

    assert select(offers, min_percent=40) == ["30-50% off"]
    assert select(offers, min_percent=51) == []
    assert select(offers, min_amount=16) == ["$10 off $75"]
    assert select(offers, spend=100) == ["30-50% off", "NZ$15 off"]
    assert select(offers, spend=150) == ["30-50% off", "$10 off $75", "NZ$15 off"]


def test_main_currency_amounts_filter_without_rates_or_a_stated_currency():
    offers = [
        offer(title="NZ$10 off", amount_off=span(10, 10), min_spend=150, currency="NZD"),
        offer(title="$20 off", amount_off=span(20, 20), min_spend=100),
        offer(title="US$30 off", amount_off=span(30, 30), min_spend=50, currency="USD"),
    ]

    assert select(offers, rates=None, min_amount=5) == ["NZ$10 off", "$20 off"]
    assert select(offers, rates=None, spend=120) == ["$20 off"]


def test_discount_filters_skip_offers_without_a_discount():
    offers = [offer(percent_off=None)]

    assert select(offers, min_percent=0) == []
    assert select(offers, min_amount=0) == []


def test_search_ignores_exclusions_and_treats_hyphens_as_spaces():
    offers = [
        offer(title="Sale", excludes="Clearance, gift cards"),
        offer(title="Noise-cancelling headphones", flags=("free_gift",)),
    ]

    assert select(offers, words=["clearance"]) == []
    assert select(offers, words=["noise cancelling"]) == ["Noise-cancelling headphones"]
    assert select(offers, words=["free_gift"]) == ["Noise-cancelling headphones"]


def test_filters_on_flags_words_store_and_end_date():
    offers = [
        offer(title="Members sale", flags=("members", "free_shipping")),
        offer(title="Refer a friend", flags=("referral",), expires=None),
        offer(title="Hoodies", store="Uniqlo", sender="hi@uniqlo.com", tags=["clothing"]),
    ]

    assert select(offers, with_flags=["members"]) == ["Members sale"]
    assert select(offers, without_flags=["referral", "members"]) == ["Hoodies"]
    assert select(offers, words=["FREE", "shipping"]) == ["Members sale"]
    assert select(offers, words=["clothing"]) == ["Hoodies"]
    assert select(offers, store="uniqlo.com") == ["Hoodies"]
    assert select(offers, ends_within=5) == ["Members sale", "Hoodies"]
    assert select(offers, ends_within=4) == []


def test_ordered_ranks_ranges_by_top_then_bottom_with_missing_values_last():
    offers = listing.prepare(
        [
            offer(title="up to 50", percent_off=span(None, 50)),
            offer(title="none", percent_off=None),
            offer(title="flat 50", percent_off=span(50, 50)),
            offer(title="flat 10", percent_off=span(10, 10)),
            offer(title="30-50", percent_off=span(30, 50)),
        ],
        "NZD",
        RATES,
        TODAY,
    )

    rising = listing.ordered(offers, "percent", descending=False)
    falling = listing.ordered(offers, "percent", descending=True)

    assert [item["title"] for item in rising] == [
        "flat 10",
        "up to 50",
        "30-50",
        "flat 50",
        "none",
    ]
    assert [item["title"] for item in falling] == [
        "flat 50",
        "30-50",
        "up to 50",
        "flat 10",
        "none",
    ]


def test_grouped_places_each_store_at_its_first_offer():
    offers = listing.prepare(
        [
            offer(title="Nike old", received="2026-12-01"),
            offer(title="Adidas", store="Adidas", sender="hi@adidas.com", received="2026-12-05"),
            offer(title="Nike new", received="2026-12-10", code="NEW"),
        ],
        "NZD",
        RATES,
        TODAY,
    )

    groups = listing.grouped(listing.ordered(offers, "received", descending=False))

    assert [[item["title"] for item in group] for group in groups] == [
        ["Nike old", "Nike new"],
        ["Adidas"],
    ]


def test_as_json_lists_true_flags_and_the_gmail_link():
    offers = listing.prepare([offer(flags=("members",))], "NZD", RATES, TODAY)

    result = listing.as_json(offers, DATA, "NZD", RATES, TODAY)

    assert result["today"] == "2026-12-19"
    assert result["main_currency"] == "NZD"
    assert result["rates_date"] == "2026-12-18"
    assert result["offers"][0]["flags"] == ["members"]
    assert result["offers"][0]["days_left"] == 5
    assert result["offers"][0]["conditions"] is None
    assert result["offers"][0]["gmail_link"] == (
        "https://mail.google.com/mail/u/you@gmail.com/#all/a1"
    )


def price(now: float, usual: float | None, period: str | None = None, periods: int | None = None):
    return {
        "now": now,
        "usual": usual,
        "recurring_period": period,
        "periods_at_offer_price": periods,
    }


def test_prices_decide_the_discount_over_the_headline():
    bundle = offer(price=price(10, 25, "month", 1), percent_off=span(75, 75), currency="USD")

    prepared = listing.prepare([bundle], "NZD", RATES, TODAY)[0]

    assert prepared["percent_off"] == span(60, 60)
    assert prepared["amount_off"] == span(15, 15)
    assert prepared["amount_off_main"] == span(30, 30)
    assert prepared["price_main"] == price(20, 50, "month", 1)


def test_a_price_without_a_known_saving_keeps_the_stated_discount():
    ongoing = offer(price=price(9, 12, "month"), percent_off=None, currency="NZD")
    unknown = offer(price=price(200, None), currency="NZD")

    ongoing, unknown = listing.prepare([ongoing, unknown], "NZD", RATES, TODAY)

    assert (ongoing["percent_off"], ongoing["amount_off"]) == (span(25, 25), None)
    assert unknown["percent_off"] == span(25, 25)


def printed(lines: list[Text]) -> list[str]:
    console = Console(width=200, no_color=True)
    with console.capture() as capture:
        for line in lines:
            console.print(line)
    return capture.get().splitlines()


def table(offers: list[dict], **options) -> list[str]:
    prepared = listing.prepare(offers, "NZD", RATES, TODAY)
    return printed(listing.render_table(prepared, "NZD", TODAY, **options))


def test_table_has_one_line_per_offer_under_its_store():
    offers = [
        offer(
            title="$10 off $75",
            min_spend=75,
            currency="USD",
            starts="2026-12-20",
            flags=("members", "free_shipping"),
        ),
        offer(title="Free socks", code=None, expires=None),
    ]

    assert table(offers) == [
        "Brand          Code    Limits                                    Active until",
        "Nike",
        "  $10 off $75  SNOW25  from 20 Dec 2026, min ≈ NZD 150, members  24 Dec 2026",
        "  Free socks   --      --                                        --",
    ]


def test_table_shows_codes_and_discounts_only_when_useful():
    sale = offer(title="Sale", code=None, percent_off=span(30, 50))

    assert table([sale])[0].split() == ["Brand", "Limits", "Active", "until"]
    assert table([sale], show_discount=True) == [
        "Brand   Discount  Limits  Active until",
        "Nike",
        "  Sale  30–50%    --      24 Dec 2026",
    ]


def test_table_fits_the_terminal_by_cutting_titles_and_limits():
    long = offer(title="A long title " * 8, flags=("members", "in_store", "referral"))

    lines = table([long], width=70)

    assert max(len(line) for line in lines) <= 70
    assert lines[2].count("…") == 2
    assert lines[2].endswith("24 Dec 2026")


def test_every_flag_that_limits_an_offer_has_words_for_the_table():
    limiting = {**listing.FLAG_ROWS["Needs"][0], **listing.FLAG_ROWS["Type"][0]}

    assert sorted(listing.LIMITS) == sorted(limiting)


def rendered(offers: list[dict], width: int | None = None) -> list[str]:
    return printed(listing.render_details(offers, "NZD", TODAY, width))


def test_details_labels_each_detail_of_an_offer():
    offers = listing.prepare(
        [
            offer(
                title="Students: extra £15 off £100+",
                code="STUDENT15",
                percent_off=None,
                amount_off=span(15, 15),
                min_spend=100,
                currency="USD",
                starts="2026-12-20",
                conditions="Verify with UNiDAYS",
                excludes="Sale items",
                flags=("sitewide", "free_shipping", "verification"),
            ),
        ],
        "NZD",
        RATES,
        TODAY,
    )

    assert rendered(offers) == [
        "Nike",
        "  Students: extra £15 off £100+   code STUDENT15",
        "    Discount  ≈ NZD 30 off (USD 15)",
        "    Min spend ≈ NZD 200 (USD 100)",
        "    Starts    tomorrow",
        "    Ends      Dec 24, in 5 days",
        "    Covers    everything in the store",
        "    Extras    free shipping",
        "    Needs     proof of status like a student ID",
        "    Excludes  Sale items",
        "    Note      Verify with UNiDAYS",
        "    Received  Dec 17",
    ]


def test_details_shows_a_plan_price_with_its_credit_and_comparison():
    offers = listing.prepare(
        [
            offer(
                title="Standard plan for $0.99/month for 4 months + $20 voucher",
                code=None,
                price=price(0.99, 8.99, "month", 4),
                percent_off=None,
                credit=20,
                currency="NZD",
                comparison="The voucher buys a book you keep.",
                flags=("no_current_plan",),
            ),
        ],
        "NZD",
        RATES,
        TODAY,
    )

    assert rendered(offers)[2:] == [
        "    Price     NZD 0.99/month for 4 months, usually NZD 8.99/month",
        "    Discount  89% off, saves NZD 32 in total",
        "    Credit    NZD 20",
        "    Compared  The voucher buys a book you keep.",
        "    Ends      Dec 24, in 5 days",
        "    Needs     no current plan (past members qualify)",
        "    Received  Dec 17",
    ]


def test_details_leaves_out_rows_an_offer_has_no_value_for():
    offers = listing.prepare([offer(code=None, expires=None)], "NZD", RATES, TODAY)

    assert rendered(offers) == [
        "Nike",
        "  25% off sitewide",
        "    Discount  25% off",
        "    Ends      no end date",
        "    Received  Dec 17",
    ]


def test_details_wraps_long_values_under_their_own_column():
    offers = listing.prepare(
        [offer(conditions="Selected styles in store and online only")],
        "NZD",
        RATES,
        TODAY,
    )

    assert rendered(offers, width=40)[4:6] == [
        "    Note      Selected styles in store",
        "              and online only",
    ]


def test_details_dims_labels_and_leaves_values_at_full_strength():
    offers = listing.prepare([offer()], "NZD", RATES, TODAY)
    console = Console(width=200, force_terminal=True, color_system="standard")

    with console.capture() as capture:
        for line in listing.render_details(offers, "NZD", TODAY):
            console.print(line)

    assert "\x1b[2m    Discount  \x1b[0m\x1b[1;32m25% off\x1b[0m" in capture.get()


def test_every_flag_has_a_row_in_the_list_output():
    shown = [name for phrases, _ in listing.FLAG_ROWS.values() for name in phrases]

    assert sorted(shown) == sorted(FLAGS)


def test_span_text_reads_flat_ranged_and_open_discounts():
    assert listing.span_text(span(25, 25)) == "25%"
    assert listing.span_text(span(12.5, 12.5)) == "12.5%"
    assert listing.span_text(span(30, 50)) == "30–50%"
    assert listing.span_text(span(None, 60)) == "up to 60%"
    assert listing.span_text(span(20, 20), "NZD") == "NZD 20"
    assert listing.span_text(span(10, 1234.5), "NZD") == "NZD 10–1,234.50"
    assert listing.span_text(span(None, 100), "USD") == "up to USD 100"


def test_discount_text_shows_the_sort_value_for_every_kind_of_discount():
    def discount(**fields):
        prepared = listing.prepare([offer(**fields)], "NZD", RATES, TODAY)[0]
        return listing.discount_text(prepared, "NZD").plain

    assert discount(percent_off=span(None, 60)) == "up to 60% off"
    assert discount(percent_off=None, amount_off=span(20, 20), currency="NZD") == "NZD 20 off"
    assert discount(percent_off=None, amount_off=span(None, 10), currency="EUR") == (
        "up to EUR 10 off"
    )
    assert discount(percent_off=span(20, 20), amount_off=span(5, 5), currency="USD") == (
        "20% off + ≈ NZD 10 off (USD 5)"
    )
    assert discount(percent_off=None, amount_off=span(None, 50), currency="USD") == (
        "up to ≈ NZD 100 off (USD 50)"
    )
    assert discount(percent_off=None, amount_off=span(10, 50), currency="USD") == (
        "≈ NZD 20–100 off (USD 10–50)"
    )
    assert discount(percent_off=None) == ""
