import json
import re
import textwrap
from collections import defaultdict
from datetime import date
from itertools import groupby

from promo.claude import ask_for_lists, fill, load_prompt
from promo.gmail import Email
from promo.schema import BATCH_SCHEMA, FLAGS, MAX_SOURCES, MAX_TAGS, PERIODS

PROMPT = load_prompt("extract")
TOOLS = ("Read", "Grep", "WebSearch", "Agent")
EMAILS_FILE = "emails.json"
EMAILS_FOLDER = "emails"
SAVED_OFFERS_FILE = "saved_offers.json"

# A copy of the prompt for the subagent that reviews the offers, which can't see the prompt.
INSTRUCTIONS_FILE = "instructions.md"

# The most email text one session reads, about 40k tokens, which leaves Claude plenty of
# room for the saved offers and its research.
SESSION_CHARS = 150_000

# The most email text in one file, about 10k tokens and 1,000 lines, which Claude Code's
# Read tool returns whole.
FILE_CHARS = 40_000

# Claude Code's Read tool cuts lines longer than 2,000 characters.
LINE_CHARS = 1000

# What Claude sees of a saved offer.
SAVED_FIELDS = [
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
    "starts",
    "expires",
    "conditions",
    "excludes",
    "comparison",
    "sources",
    "received",
]


def plan_sessions(emails: list[Email], size: int) -> list[list[list[Email]]]:
    """
    Return the sessions of each round. Each sender's emails stay in one session, which
    sees every repeat of a deal. A sender with more than `size` characters of email is
    split, newest first, across rounds that run one after another, so each part sees the
    offers the earlier parts saved.
    """
    senders = defaultdict(list)
    for email in sorted(emails, key=lambda email: email.received, reverse=True):
        senders[email.address].append(email)

    rounds = []
    for sender_emails in senders.values():
        for number, part in enumerate(split_by_size(sender_emails, size)):
            if number == len(rounds):
                rounds.append([])
            rounds[number].append(part)
    return [pack(parts, size) for parts in rounds]


def split_by_size(emails: list[Email], size: int) -> list[list[Email]]:
    parts = [[]]
    for email in emails:
        if parts[-1] and text_size(parts[-1]) + len(email.text) > size:
            parts.append([])
        parts[-1].append(email)
    return parts


def pack(parts: list[list[Email]], size: int) -> list[list[Email]]:
    """
    Fill sessions largest first. Senders of the same domain go in together when they fit,
    since one store often sends from several addresses.
    """
    units = []
    by_domain = sorted(parts, key=lambda part: part[0].domain)
    for _, domain_parts in groupby(by_domain, key=lambda part: part[0].domain):
        domain_parts = list(domain_parts)
        together = [email for part in domain_parts for email in part]
        units += [together] if text_size(together) <= size else domain_parts

    sessions = []
    for unit in sorted(units, key=text_size, reverse=True):
        room = [session for session in sessions if text_size(session) + text_size(unit) <= size]
        if room:
            room[0].extend(unit)
        else:
            sessions.append(list(unit))
    return sessions


def text_size(emails: list[Email]) -> int:
    return sum(len(email.text) for email in emails)


def extract_offers(
    emails: list[Email],
    saved: list[dict],
    today: date,
    currency: str,
) -> tuple[dict[str, list[dict]], list[dict]]:
    """
    Return the offers found in each email, keyed by email id, and the saved offers to
    remove because a new offer replaces them or an email shows they've ended. Emails
    missing from the result were skipped by Claude and should be read again later.
    """
    saved_by_id = {str(number): offer for number, offer in enumerate(saved, start=1)}
    prompt = fill(PROMPT, today=today.isoformat(), currency=currency)
    files = {
        INSTRUCTIONS_FILE: prompt,
        SAVED_OFFERS_FILE: saved_offers_json(saved_by_id),
        **email_files(emails),
    }

    output = ask_for_lists(prompt, BATCH_SCHEMA, TOOLS, files)
    emails_by_id = {email.id: email for email in emails}
    results = {}
    removed_ids = set(output["ended"])
    for entry in output["emails"]:
        email = emails_by_id.get(entry.get("id"))
        if not email:
            continue

        offers = entry.get("offers", [])
        results[email.id] = [clean_offer(offer) for offer in offers]
        removed_ids |= {saved_id for offer in offers for saved_id in offer.get("replaces", [])}

    removed = [saved for saved_id, saved in saved_by_id.items() if saved_id in removed_ids]
    return results, removed


def email_files(emails: list[Email]) -> dict[str, str]:
    """
    Write the emails into files of up to FILE_CHARS, keeping each sender's emails together
    and newest first, and list every email with its file. Few, full files keep Claude
    reading every email.
    """
    senders = defaultdict(list)
    for email in sorted(emails, key=lambda email: email.received, reverse=True):
        senders[email.address].append(email)

    groups = []
    for sender_emails in senders.values():
        for part in split_by_size(sender_emails, FILE_CHARS):
            if groups and text_size(groups[-1]) + text_size(part) <= FILE_CHARS:
                groups[-1].extend(part)
            else:
                groups.append(list(part))

    index = []
    files = {}
    for number, group in enumerate(groups, start=1):
        name = f"{EMAILS_FOLDER}/{number}.txt"
        index += [
            {
                "id": email.id,
                "file": name,
                "from": email.sender,
                "received": email.received,
                "subject": email.subject,
            }
            for email in group
        ]
        files[name] = "\n".join(line for email in group for line in email_lines(email))
    return {EMAILS_FILE: json.dumps(index, indent=2, ensure_ascii=False), **files}


def email_lines(email: Email) -> list[str]:
    lines = [
        f"Email {email.id}",
        f"From: {email.sender}",
        f"Received: {email.received}",
        f"Subject: {email.subject}",
        "",
    ]
    for line in email.text.splitlines():
        lines += textwrap.wrap(line, LINE_CHARS) or [""]
    return lines + ["", ""]


def saved_offers_json(saved_by_id: dict[str, dict]) -> str:
    offers = [
        {"id": saved_id, **{name: offer[name] for name in SAVED_FIELDS}}
        for saved_id, offer in saved_by_id.items()
    ]
    return json.dumps(offers, indent=2, ensure_ascii=False)


def clean_offer(offer: dict) -> dict:
    tags = [str(tag).strip().lower() for tag in offer.get("tags", [])]
    code = str(offer.get("code") or "").strip()
    currency = str(offer.get("currency") or "").strip().upper()
    flags = offer.get("flags") or {}
    comparison = str(offer.get("comparison") or "").strip()
    sources = [str(url).strip() for url in offer.get("sources", [])]
    sources = [url for url in sources if url.startswith(("https://", "http://"))]

    return {
        "store": str(offer.get("store", "")).strip()[:60],
        "title": str(offer.get("title", "")).strip()[:120],
        "code": code[:40] or None,
        "price": price_or_none(offer.get("price")),
        "percent_off": range_or_none(offer.get("percent_off"), limit=100),
        "amount_off": range_or_none(offer.get("amount_off")),
        "credit": number_or_none(offer.get("credit")) or None,
        "min_spend": number_or_none(offer.get("min_spend")) or None,
        "currency": currency if re.fullmatch(r"[A-Z]{3}", currency) else None,
        "starts": iso_date_or_none(offer.get("starts")),
        "expires": iso_date_or_none(offer.get("expires")),
        "conditions": str(offer.get("conditions", "")).strip()[:300],
        "excludes": str(offer.get("excludes", "")).strip()[:300],
        "flags": {name: flags.get(name) is True for name in FLAGS},
        "tags": [tag for tag in tags if tag][:MAX_TAGS],
        "comparison": comparison[:400] or None,
        "sources": sources[:MAX_SOURCES],
    }


def price_or_none(value: object) -> dict | None:
    """
    A usual price that is no higher than the offer price is dropped, since it shows no
    saving.
    """
    if not isinstance(value, dict):
        return None

    now = number_or_none(value.get("now"))
    if now is None:
        return None

    usual = number_or_none(value.get("usual"))
    period = value.get("recurring_period")
    return {
        "now": now,
        "usual": usual if usual and usual > now else None,
        "recurring_period": period if period in PERIODS else None,
        "periods_at_offer_price": number_or_none(value.get("periods_at_offer_price")) or None,
    }


def range_or_none(value: object, limit: float | None = None) -> dict | None:
    """
    Return {"min", "max"} with a missing min meaning "up to max", so a min of 0 becomes
    None. A reversed range is swapped. A range whose max is missing, 0 or above `limit`
    is dropped.
    """
    if not isinstance(value, dict):
        return None

    low = number_or_none(value.get("min"))
    high = number_or_none(value.get("max"))
    if low is not None and high is not None and low > high:
        low, high = high, low
    if not high or (limit is not None and high > limit):
        return None
    return {"min": low or None, "max": high}


def number_or_none(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return None
    return value


def iso_date_or_none(value: object) -> str | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None
