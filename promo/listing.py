import re
import textwrap
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime

from rich.text import Text

from promo.schema import FLAGS
from promo.fx import Rates

LABEL_WIDTH = 10
ROW_INDENT = 4
MIN_WRAP_WIDTH = 20
COLUMN_GAP = 2
NO_VALUE = "--"
STORE_STYLE = "bold sky_blue1"

# How each flag reads in `promo list --details`, by the row it appears on.
FLAG_ROWS = {
    "Covers": (
        {"sitewide": "everything in the store"},
        "green",
    ),
    "Extras": (
        {
            "free_shipping": "free shipping",
            "free_gift": "a free gift",
            "rewards": "points, credit or cashback",
        },
        "green",
    ),
    "Needs": (
        {
            "new_customers": "a first order or new account",
            "no_current_plan": "no current plan (past members qualify)",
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
    "Type": (
        {"competition": "competition, a chance to win"},
        "magenta",
    ),
}

# The same flags in as few words as possible, for the Limits column of the table.
LIMITS = {
    "competition": "competition",
    "new_customers": "new customers",
    "no_current_plan": "no current plan",
    "members": "members",
    "verification": "proof of status",
    "referral": "referral",
    "payment_method": "specific card",
    "trade_in": "trade-in",
    "in_store": "in store",
    "app": "in app",
    "multi_buy": "2+ items",
    "annual_plan": "yearly plan",
    "subscription": "subscription",
}

MONEY_FIELDS = [
    "price",
    "amount_off",
    "credit",
    "min_spend",
]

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
    Map each store name to its most common spelling, since separate runs can write "NIKE"
    and "Nike". One sender can have several stores, such as a newsletter passing on deals.
    """
    names = defaultdict(Counter)
    for offer in offers:
        names[plain(offer["store"])][offer["store"]] += 1
    return {name: counter.most_common(1)[0][0] for name, counter in names.items()}


def prepare(
    offers: list[dict],
    currency: str,
    rates: Rates | None,
    today: date,
) -> list[dict]:
    """
    Add the fields that filters, sorts and output share. An amount without a currency
    counts as the main currency, the same way Claude reads a bare "$". When the offer price
    and the usual price are both known, they decide the discount: a headline such as "75%
    off" can cover only part of a bundle.
    """
    labels = store_labels(offers)
    prepared = []
    for offer in offers:
        offer = {**offer, **price_discount(offer)}
        has_amount = any(offer[name] for name in MONEY_FIELDS)
        own_currency = offer["currency"] or currency
        prepared.append(
            {
                **offer,
                "store": labels[plain(offer["store"])],
                "currency": own_currency if has_amount else None,
                "amount_off_main": range_to_main(
                    offer["amount_off"],
                    own_currency,
                    currency,
                    rates,
                ),
                "price_main": price_to_main(offer["price"], own_currency, currency, rates),
                "credit_main": to_main(offer["credit"], own_currency, currency, rates),
                "min_spend_main": to_main(offer["min_spend"], own_currency, currency, rates),
                "days_left": days_until(offer["expires"], today),
            }
        )
    return prepared


def price_discount(offer: dict) -> dict:
    """
    Work out the discount from the offer price and the usual price. `saves` is the total
    over the time the offer price lasts, and None when that time is unknown.
    """
    price = offer["price"]
    if not price or not price["usual"]:
        return {"saves": None}

    saves = price["usual"] - price["now"]
    percent = round(100 * saves / price["usual"])
    if percent < 1:
        return {"saves": None}

    if price["recurring_period"]:
        periods = price["periods_at_offer_price"]
        saves = saves * periods if periods else None
    if not saves:
        return {"percent_off": flat(percent), "saves": None}

    saves = round(saves, 2)
    return {
        "percent_off": flat(percent),
        "amount_off": flat(saves),
        "saves": saves,
    }


def to_main(
    amount: float | None,
    own_currency: str,
    currency: str,
    rates: Rates | None,
) -> float | None:
    if own_currency == currency:
        return amount
    return rates.convert(amount, own_currency) if rates else None


def price_to_main(
    price: dict | None,
    own_currency: str,
    currency: str,
    rates: Rates | None,
) -> dict | None:
    if not price:
        return None

    now = to_main(price["now"], own_currency, currency, rates)
    if now is None:
        return None
    return {
        **price,
        "now": now,
        "usual": to_main(price["usual"], own_currency, currency, rates),
    }


def range_to_main(
    span: dict | None,
    own_currency: str,
    currency: str,
    rates: Rates | None,
) -> dict | None:
    if not span:
        return None

    high = to_main(span["max"], own_currency, currency, rates)
    if high is None:
        return None
    return {"min": to_main(span["min"], own_currency, currency, rates), "max": high}


def reaches(span: dict | None, target: float) -> bool:
    return span is not None and span["max"] >= target


def days_until(iso_date: str | None, today: date) -> int | None:
    if not iso_date:
        return None
    return (date.fromisoformat(iso_date) - today).days


def matches(offer: dict, filters: Filters) -> bool:
    """
    Percent and amount filters compare against the top of each range, so "30-50% off"
    passes --min-percent 40. An offer whose amounts can't be converted to the main
    currency fails the amount and spend filters, since its value is unknown.
    """
    text = searchable_text(offer)
    store_text = plain(f"{offer['store']} {offer['sender']}")
    flags = offer["flags"]
    min_spend = offer["min_spend_main"] if offer["min_spend"] is not None else 0
    days = offer["days_left"]

    checks = [
        all(plain(word) in text for word in filters.words),
        filters.store is None or plain(filters.store) in store_text,
        filters.min_percent is None or reaches(offer["percent_off"], filters.min_percent),
        filters.min_amount is None or reaches(offer["amount_off_main"], filters.min_amount),
        filters.spend is None or (min_spend is not None and min_spend <= filters.spend),
        filters.ends_within is None or (days is not None and days <= filters.ends_within),
        all(flags[name] for name in filters.with_flags),
        not any(flags[name] for name in filters.without_flags),
    ]
    return all(checks)


def searchable_text(offer: dict) -> str:
    """
    Exclusions stay out, so searching "clearance" skips an offer that excludes clearance.
    """
    fields = [
        offer["store"],
        offer["sender"],
        offer["title"],
        offer["code"] or "",
        offer["conditions"],
        " ".join(offer["tags"]),
        " ".join(flag_names(offer)),
    ]
    return plain(" ".join(fields))


def plain(text: str) -> str:
    """
    Make "noise-cancelling", "noise cancelling" and "noise_cancelling" match each other.
    """
    return re.sub(r"[-_\s]+", " ", text.lower())


def flag_names(offer: dict) -> list[str]:
    return [name for name in FLAGS if offer["flags"][name]]


def ordered(offers: list[dict], sort: str, descending: bool) -> list[dict]:
    """
    Ranges sort by their top value, then their bottom, so a flat 50% ranks above
    "30-50%" and "up to 50%". Offers without a value for the sort key, such as no end
    date, go last in either direction. Ties keep end-date order.
    """
    values = {
        "store": lambda offer: offer["store"].lower(),
        "ends": lambda offer: offer["expires"],
        "received": lambda offer: offer["received"],
        "percent": lambda offer: range_order(offer["percent_off"]),
        "amount": lambda offer: range_order(offer["amount_off_main"]),
    }
    value = values[sort]

    by_end = sorted(offers, key=lambda offer: (offer["expires"] or "9999", offer["title"].lower()))
    present = [offer for offer in by_end if value(offer) is not None]
    missing = [offer for offer in by_end if value(offer) is None]
    present.sort(key=value, reverse=descending)
    return present + missing


def range_order(span: dict | None) -> tuple[float, float] | None:
    if not span:
        return None
    return span["max"], span["min"] or 0


def grouped(offers: list[dict]) -> list[list[dict]]:
    """
    Group by store name, placing each group where its first offer falls in the sort order.
    """
    groups = {}
    for offer in offers:
        groups.setdefault(offer["store"].lower(), []).append(offer)
    return list(groups.values())


def as_json(
    offers: list[dict],
    data: dict,
    currency: str,
    rates: Rates | None,
    today: date,
) -> dict:
    fields = [
        "store",
        "sender",
        "title",
        "code",
        "price",
        "percent_off",
        "amount_off",
        "credit",
        "min_spend",
        "currency",
        "price_main",
        "amount_off_main",
        "credit_main",
        "min_spend_main",
        "starts",
        "expires",
        "days_left",
        "comparison",
        "sources",
    ]
    return {
        "today": today.isoformat(),
        "main_currency": currency,
        "rates_date": rates.date if rates else None,
        "analysed_at": data["analysed_at"],
        "offers": [
            {
                **{name: offer[name] for name in fields},
                "conditions": offer["conditions"] or None,
                "excludes": offer["excludes"] or None,
                "flags": flag_names(offer),
                "tags": offer["tags"],
                "received": offer["received"],
                "subject": offer["subject"],
                "gmail_link": offer["gmail_link"],
            }
            for offer in offers
        ],
    }


def render_table(
    offers: list[dict],
    currency: str,
    today: date,
    show_discount: bool = False,
    width: int | None = None,
) -> list[Text]:
    """
    One line per offer, under its store. With a `width`, long titles and limits are cut to
    fit. Without one, as when piped, every value is complete.
    """
    show_code = any(offer["code"] for offer in offers)
    columns = {
        "Brand": True,
        "Discount": show_discount,
        "Code": show_code,
        "Limits": True,
        "Active until": True,
    }
    shown = [name for name, visible in columns.items() if visible]

    rows = [[Text.assemble((name, "dim")) for name in shown]]
    for group in grouped(offers):
        rows.append([Text.assemble((group[0]["store"], STORE_STYLE))])
        for offer in group:
            cells = {
                "Brand": table_title(offer),
                "Discount": table_discount(offer, currency),
                "Code": Text.assemble((offer["code"] or "", "yellow")),
                "Limits": limits_text(offer, currency, today),
                "Active until": Text.assemble((full_date(offer["expires"]), ends_style(offer))),
            }
            rows.append([cells[name] or Text.assemble((NO_VALUE, "dim")) for name in shown])

    widths = column_widths(shown, rows, width)
    return [table_line(row, widths) for row in rows]


def column_widths(shown: list[str], rows: list[list[Text]], width: int | None) -> list[int]:
    """
    Titles and limits share the space the other columns leave. Limits get a third of it,
    or more when the titles are short.
    """
    widths = {
        name: max(row[position].cell_len for row in rows if position < len(row))
        for position, name in enumerate(shown)
    }
    if width:
        fixed = sum(size for name, size in widths.items() if name not in ("Brand", "Limits"))
        space = max(width - fixed - COLUMN_GAP * (len(shown) - 1), 2 * MIN_WRAP_WIDTH)
        widths["Limits"] = min(widths["Limits"], max(space // 3, space - widths["Brand"]))
        widths["Brand"] = min(widths["Brand"], space - widths["Limits"])
    return list(widths.values())


def table_line(row: list[Text], widths: list[int]) -> Text:
    cells = []
    for cell, size in zip(row, widths):
        cell.truncate(size, overflow="ellipsis", pad=True)
        cells.append(cell)

    line = Text(" " * COLUMN_GAP).join(cells)
    line.rstrip()
    return line


def table_title(offer: dict) -> Text:
    return Text.assemble("  ", (offer["title"], f"link {offer['gmail_link']}"))


def table_discount(offer: dict, currency: str) -> Text:
    parts = []
    if offer["percent_off"]:
        parts.append(span_text(offer["percent_off"]))
    if offer["amount_off"]:
        parts.append(
            shown_amount(
                offer["amount_off"],
                offer["amount_off_main"],
                offer["currency"],
                currency,
                with_original=False,
            )
        )
    return Text.assemble((", ".join(parts), "green"))


def limits_text(offer: dict, currency: str, today: date) -> Text:
    limits = []
    days = days_until(offer["starts"], today)
    if days is not None and days > 0:
        limits.append(f"from {full_date(offer['starts'])}")
    if offer["min_spend"] is not None:
        converted = offer["min_spend_main"]
        amount = shown_amount(
            flat(offer["min_spend"]),
            flat(converted) if converted is not None else None,
            offer["currency"],
            currency,
            with_original=False,
        )
        limits.append(f"min {amount}")
    limits += [words for name, words in LIMITS.items() if offer["flags"][name]]
    return Text.assemble((", ".join(limits), "magenta"))


def render_details(
    offers: list[dict],
    currency: str,
    today: date,
    width: int | None = None,
) -> list[Text]:
    """
    Long values wrap to `width` under their own column. Without a width, as when piped,
    each value stays on one line.
    """
    lines = []
    for group in grouped(offers):
        if lines:
            lines.append(Text())
        lines.append(Text.assemble((group[0]["store"], STORE_STYLE)))

        for offer in group:
            lines.append(title_line(offer))
            for label, value in offer_rows(offer, currency, today):
                lines += row_lines(label, value, width)
    return lines


def title_line(offer: dict) -> Text:
    line = Text("  ")
    line.append(offer["title"], style=f"bold link {offer['gmail_link']}")
    if offer["code"]:
        line.append("   code ", style="dim")
        line.append(offer["code"], style="bold yellow")
    return line


def row_lines(label: str, value: Text, width: int | None) -> list[Text]:
    indent = ROW_INDENT + LABEL_WIDTH
    parts = [value.plain]
    if width:
        parts = textwrap.wrap(value.plain, max(width - indent, MIN_WRAP_WIDTH))

    lead = f"{'':{ROW_INDENT}}{label:<{LABEL_WIDTH}}"
    lines = []
    for part in parts:
        lines.append(Text.assemble((lead, "dim"), (part, value.style)))
        lead = " " * indent
    return lines


def offer_rows(offer: dict, currency: str, today: date) -> list[tuple[str, Text]]:
    rows = [
        ("Price", price_text(offer, currency)),
        ("Discount", discount_text(offer, currency)),
        ("Credit", money_text(offer, "credit", currency, "bold green")),
        ("Min spend", money_text(offer, "min_spend", currency, "magenta")),
        ("Compared", Text(offer["comparison"] or "")),
        ("Starts", starts_text(offer, today)),
        ("Ends", ends_text(offer)),
        *[(label, flags_text(offer, label)) for label in FLAG_ROWS],
        ("Excludes", Text(offer["excludes"], style="magenta")),
        ("Note", Text(offer["conditions"])),
        ("Received", Text(short_date(offer["received"]), style="dim")),
    ]
    return [(label, value) for label, value in rows if value]


def price_text(offer: dict, currency: str) -> Text:
    price = offer["price"]
    if not price:
        return Text()

    converted = offer["price_main"] or {"now": None, "usual": None}
    period = price["recurring_period"]
    periods = price["periods_at_offer_price"]
    per = f"/{period}" if period else ""
    lasts = ""
    if period and periods:
        plural = "" if periods == 1 else "s"
        lasts = f" for {periods:g} {period}{plural}"

    own_currency = offer["currency"]
    text = amount_text(price["now"], converted["now"], own_currency, currency, per + lasts)
    if price["usual"]:
        usual = amount_text(price["usual"], converted["usual"], own_currency, currency, per)
        text += f", usually {usual}"
    return Text(text, style="bold green")


def discount_text(offer: dict, currency: str) -> Text:
    if offer["saves"]:
        amount = amount_text(
            offer["saves"],
            offer["amount_off_main"]["max"] if offer["amount_off_main"] else None,
            offer["currency"],
            currency,
        )
        over_time = " in total" if offer["price"]["recurring_period"] else ""
        return Text(
            f"{span_text(offer['percent_off'])} off, saves {amount}{over_time}",
            style="bold green",
        )

    parts = []
    if offer["percent_off"]:
        parts.append(f"{span_text(offer['percent_off'])} off")
    if offer["amount_off"]:
        parts.append(
            shown_amount(
                offer["amount_off"],
                offer["amount_off_main"],
                offer["currency"],
                currency,
                after=" off",
            )
        )
    return Text(" + ".join(parts), style="bold green")


def money_text(offer: dict, field: str, currency: str, style: str) -> Text:
    if offer[field] is None:
        return Text()

    own_currency = offer["currency"]
    shown = amount_text(offer[field], offer[f"{field}_main"], own_currency, currency)
    return Text(shown, style=style)


def amount_text(
    amount: float,
    converted: float | None,
    own_currency: str,
    currency: str,
    after: str = "",
) -> str:
    return shown_amount(
        flat(amount),
        flat(converted) if converted is not None else None,
        own_currency,
        currency,
        after,
    )


def flat(amount: float) -> dict:
    return {"min": amount, "max": amount}


def shown_amount(
    span: dict,
    converted: dict | None,
    own_currency: str,
    currency: str,
    after: str = "",
    with_original: bool = True,
) -> str:
    """
    Show money in the main currency, with the email's own amount alongside when it was
    converted. Without a rate, the email's amount shows on its own.
    """
    if own_currency == currency or converted is None:
        return span_text(span, own_currency) + after

    lead = ""
    if span["min"] is None:
        lead = "up to "
        span = flat(span["max"])
        converted = flat(converted["max"])
    original = f" ({span_text(span, own_currency)})" if with_original else ""
    return f"{lead}≈ {span_text(converted, currency)}{after}{original}"


def span_text(span: dict, currency: str | None = None) -> str:
    """
    Format a percentage range as "25%", "30–50%" or "up to 60%", or a money range in
    `currency` as "NZD 10", "NZD 10–50" or "up to NZD 100".
    """
    if currency:
        prefix, suffix, shown = f"{currency} ", "", money_number
    else:
        prefix, suffix, shown = "", "%", lambda value: f"{value:g}"

    high = f"{prefix}{shown(span['max'])}{suffix}"
    if span["min"] is None:
        return f"up to {high}"
    if span["min"] == span["max"]:
        return high
    return f"{prefix}{shown(span['min'])}–{shown(span['max'])}{suffix}"


def money_number(value: float) -> str:
    return f"{value:,.2f}".removesuffix(".00")


def starts_text(offer: dict, today: date) -> Text:
    days = days_until(offer["starts"], today)
    if days is None or days <= 0:
        return Text()
    return Text(day_text(offer["starts"], days), style="cyan")


def ends_text(offer: dict) -> Text:
    days = offer["days_left"]
    if days is None:
        return Text("no end date", style="dim")

    return Text(day_text(offer["expires"], days), style=ends_style(offer))


def ends_style(offer: dict) -> str:
    days = offer["days_left"]
    if days is None or days > 7:
        return ""
    return "bold red" if days <= 2 else "yellow"


def day_text(iso_date: str, days: int) -> str:
    if days <= 0:
        return "today"
    if days == 1:
        return "tomorrow"
    return f"{short_date(iso_date)}, in {days} days"


def flags_text(offer: dict, label: str) -> Text:
    phrases, style = FLAG_ROWS[label]
    shown = [phrase for name, phrase in phrases.items() if offer["flags"][name]]
    return Text(", ".join(shown), style=style)


def full_date(iso_date: str | None) -> str:
    return f"{date.fromisoformat(iso_date):%d %b %Y}" if iso_date else ""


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
