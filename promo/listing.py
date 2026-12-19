from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from urllib.parse import quote

from rich.text import Text

from promo.extract import FLAGS
from promo.fx import Rates

LABEL_WIDTH = 10

# How each flag reads in `promo list`, by the row it appears on.
FLAG_ROWS = {
    "Covers": (
        {"sitewide": "everything in the store"},
        "green",
    ),
    "Extras": (
        {
            "free_shipping": "free shipping",
            "free_gift": "a free gift",
            "rewards": "points or cashback",
        },
        "green",
    ),
    "Needs": (
        {
            "new_customers": "a first order or new account",
            "members": "a membership or sign-in",
            "subscription": "a recurring plan",
            "annual_plan": "a yearly plan",
            "referral": "a referral link or code",
            "verification": "proof of status like a student ID",
            "payment_method": "a specific card or payment method",
            "multi_buy": "buying more than one item",
            "trade_in": "a trade-in",
            "in_store": "buying in store",
            "app": "buying in the app",
        },
        "magenta",
    ),
}

SORT_KEYS = [
    "store",
    "ends",
    "received",
    "percent",
    "amount",
]


@dataclass
class Filters:
    words: list[str] = field(default_factory=list)
    store: str | None = None
    min_percent: float | None = None
    min_amount: float | None = None
    spend: float | None = None
    ends_within: int | None = None
    with_flags: list[str] = field(default_factory=list)
    without_flags: list[str] = field(default_factory=list)


def store_labels(offers: list[dict]) -> dict[str, str]:
    """
    Name each sender domain after the store name Claude used most often for it, since
    separate batches can name the same store differently.
    """
    names = defaultdict(Counter)
    for offer in offers:
        names[offer["domain"]][offer["store"] or offer["domain"]] += 1
    return {domain: counter.most_common(1)[0][0] for domain, counter in names.items()}


def prepare(offers: list[dict], rates: Rates | None, today: date) -> list[dict]:
    labels = store_labels(offers)
    prepared = []
    for offer in offers:
        currency = offer["currency"]
        prepared.append(
            {
                **offer,
                "store": labels[offer["domain"]],
                "amount_off_main": rates.convert(offer["amount_off"], currency) if rates else None,
                "min_spend_main": rates.convert(offer["min_spend"], currency) if rates else None,
                "days_left": days_left(offer["expires"], today),
            }
        )
    return prepared


def days_left(expires: str | None, today: date) -> int | None:
    if not expires:
        return None
    return (date.fromisoformat(expires) - today).days


def matches(offer: dict, filters: Filters) -> bool:
    """
    An offer whose amount can't be converted to the main currency fails the amount and
    spend filters, since its value is unknown.
    """
    text = searchable_text(offer)
    store_text = f"{offer['store']} {offer['domain']}".lower()
    flags = offer["flags"]
    min_spend = offer["min_spend_main"] if offer["min_spend"] is not None else 0
    days = offer["days_left"]

    checks = [
        all(word.lower() in text for word in filters.words),
        filters.store is None or filters.store.lower() in store_text,
        filters.min_percent is None or (offer["percent_off"] or 0) >= filters.min_percent,
        filters.min_amount is None or (offer["amount_off_main"] or 0) >= filters.min_amount,
        filters.spend is None or (min_spend is not None and min_spend <= filters.spend),
        filters.ends_within is None or (days is not None and days <= filters.ends_within),
        all(flags[name] for name in filters.with_flags),
        not any(flags[name] for name in filters.without_flags),
    ]
    return all(checks)


def searchable_text(offer: dict) -> str:
    fields = [
        offer["store"],
        offer["domain"],
        offer["title"],
        offer["code"] or "",
        offer["conditions"],
        " ".join(offer["tags"]),
        " ".join(flag_names(offer)),
    ]
    return " ".join(fields).lower()


def flag_names(offer: dict) -> list[str]:
    return [name for name in FLAGS if offer["flags"][name]]


def ordered(offers: list[dict], sort: str, descending: bool) -> list[dict]:
    """
    Offers without a value for the sort key, such as no end date, go last in either
    direction. Ties keep end-date order.
    """
    values = {
        "store": lambda offer: offer["store"].lower(),
        "ends": lambda offer: offer["expires"],
        "received": lambda offer: offer["received"],
        "percent": lambda offer: offer["percent_off"],
        "amount": lambda offer: offer["amount_off_main"],
    }
    value = values[sort]

    by_end = sorted(offers, key=lambda offer: (offer["expires"] or "9999", offer["title"].lower()))
    present = [offer for offer in by_end if value(offer) is not None]
    missing = [offer for offer in by_end if value(offer) is None]
    present.sort(key=value, reverse=descending)
    return present + missing


def grouped(offers: list[dict]) -> list[list[dict]]:
    """
    Group by store, placing each group where its first offer falls in the sort order.
    """
    groups = {}
    for offer in offers:
        groups.setdefault(offer["domain"], []).append(offer)
    return list(groups.values())


def gmail_link(account: str | None, thread_id: str) -> str:
    user = quote(account, safe="@") if account else "0"
    return f"https://mail.google.com/mail/u/{user}/#all/{thread_id}"


def as_json(offers: list[dict], data: dict, currency: str, rates: Rates | None) -> dict:
    fields = [
        "store",
        "domain",
        "title",
        "code",
        "percent_off",
        "amount_off",
        "min_spend",
        "currency",
        "amount_off_main",
        "min_spend_main",
        "starts",
        "expires",
        "days_left",
        "conditions",
    ]
    return {
        "main_currency": currency,
        "rates_date": rates.date if rates else None,
        "analysed_at": data["analysed_at"],
        "offers": [
            {
                **{name: offer[name] for name in fields},
                "flags": flag_names(offer),
                "tags": offer["tags"],
                "received": offer["received"],
                "subject": offer["subject"],
                "gmail_link": gmail_link(data["account"], offer["thread_id"]),
            }
            for offer in offers
        ],
    }


def render(offers: list[dict], account: str | None, currency: str, today: date) -> list[Text]:
    lines = []
    for group in grouped(offers):
        if lines:
            lines.append(Text())
        header = Text(group[0]["store"], style="bold")
        header.append(f"  {group[0]['domain']}", style="dim")
        lines.append(header)

        for offer in group:
            lines += offer_lines(offer, account, currency, today)
    return lines


def offer_lines(offer: dict, account: str | None, currency: str, today: date) -> list[Text]:
    link = gmail_link(account, offer["thread_id"])
    title = Text("  ")
    title.append(offer["title"], style=f"bold link {link}")
    if offer["code"]:
        title.append("   code ", style="dim")
        title.append(offer["code"], style="bold yellow")

    rows = [
        savings_row(offer, currency),
        starts_row(offer, today),
        ends_row(offer),
        *flag_rows(offer),
        ("Note", offer["conditions"], "default") if offer["conditions"] else None,
        ("Received", short_date(offer["received"]), "dim"),
    ]

    lines = [title]
    for label, value, style in [row for row in rows if row]:
        line = Text(f"    {label:<{LABEL_WIDTH}}", style="dim")
        line.append(value, style=style)
        lines.append(line)
    return lines


def savings_row(offer: dict, currency: str) -> tuple[str, str, str] | None:
    """
    Shown only for offers in another currency, since the title already states amounts
    in the email's own currency.
    """
    if not offer["currency"] or offer["currency"] == currency:
        return None

    amount = offer["amount_off_main"]
    minimum = offer["min_spend_main"]
    if amount is not None and minimum is not None:
        text = f"≈ {money(amount, currency)} on orders over {money(minimum, currency)}"
        return "Saves", text, "bold green"
    if amount is not None:
        return "Saves", f"≈ {money(amount, currency)}", "bold green"
    if minimum is not None:
        return "Minimum", f"orders over ≈ {money(minimum, currency)}", "green"
    return None


def starts_row(offer: dict, today: date) -> tuple[str, str, str] | None:
    if not offer["starts"] or offer["starts"] <= today.isoformat():
        return None
    return "Starts", short_date(offer["starts"]), "cyan"


def ends_row(offer: dict) -> tuple[str, str, str]:
    days = offer["days_left"]
    if days is None:
        return "Ends", "no end date", "dim"

    if days <= 0:
        text = "today"
    elif days == 1:
        text = "tomorrow"
    else:
        text = f"{short_date(offer['expires'])}, in {days} days"

    if days <= 2:
        return "Ends", text, "bold red"
    if days <= 7:
        return "Ends", text, "yellow"
    return "Ends", text, "default"


def flag_rows(offer: dict) -> list[tuple[str, str, str]]:
    rows = []
    for label, (phrases, style) in FLAG_ROWS.items():
        shown = [phrase for name, phrase in phrases.items() if offer["flags"][name]]
        if shown:
            rows.append((label, ", ".join(shown), style))
    return rows


def money(amount: float, currency: str) -> str:
    return f"{currency} {amount:,.2f}".removesuffix(".00")


def short_date(iso_date: str) -> str:
    day = date.fromisoformat(iso_date[:10])
    return f"{day:%b} {day.day}"


def time_ago(timestamp: str, now: datetime) -> str:
    minutes = (now - datetime.fromisoformat(timestamp)).total_seconds() / 60
    if minutes < 2:
        return "just now"
    if minutes < 90:
        return f"{round(minutes)} minutes ago"
    if minutes < 36 * 60:
        return f"{round(minutes / 60)} hours ago"
    return f"{round(minutes / (24 * 60))} days ago"
