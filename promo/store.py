import fcntl
import json
import os
import re
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from promo.gmail import Email, message_link

# Offers saved by an older version have fields in shapes that filters can't read.
VERSION = 5


class StoreBusy(Exception):
    pass


def data_dir() -> Path:
    return Path(os.environ.get("PROMO_HOME") or Path.home() / ".promo")


def data_file() -> Path:
    return data_dir() / "promos.json"


def empty() -> dict:
    return {
        "version": VERSION,
        "account": None,
        "analysed_at": None,
        "read": {},
        "offers": [],
    }


def load() -> dict:
    """
    Data saved by an older version comes back empty, so `promo analyse` reads every email
    again and records the current fields.
    """
    path = data_file()
    if not path.exists():
        return empty()

    data = json.loads(path.read_text())
    if data.get("version") != VERSION:
        return empty()
    return {**empty(), **data}


def save(data: dict) -> None:
    """
    Write to a temporary file and rename it over the old one, so a crash mid-write
    leaves the previous version intact.
    """
    path = data_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=1))
    os.replace(temporary, path)


@contextmanager
def lock():
    data_dir().mkdir(parents=True, exist_ok=True)
    with open(data_dir() / "lock", "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise StoreBusy("`promo analyse` is already running in another terminal.")
        yield


def add_batch(
    data: dict,
    emails: list[Email],
    results: dict[str, list[dict]],
    removed: list[dict],
    today: date,
) -> tuple[int, list[str]]:
    """
    Add the offers Claude found, remove the saved ones it replaced or found had ended, and
    mark those emails as read. Returns how many offers were found and the ids of emails
    Claude skipped, which stay unread.
    """
    data["offers"] = [
        offer for offer in data["offers"] if not any(offer is old for old in removed)
    ]

    found = 0
    skipped = []
    for email in emails:
        if email.id not in results:
            skipped.append(email.id)
            continue

        data["read"][email.id] = email.received
        for offer in results[email.id]:
            data["offers"].append(
                {
                    **offer,
                    "sender": email.address,
                    "email_id": email.id,
                    "gmail_link": message_link(data["account"], email.id),
                    "subject": email.subject,
                    "received": email.received,
                }
            )
            found += 1

    data["offers"] = dedupe(active(data["offers"], today))
    return found, skipped


def active(offers: list[dict], today: date) -> list[dict]:
    today_text = today.isoformat()
    return [offer for offer in offers if not offer["expires"] or offer["expires"] >= today_text]


def dedupe(offers: list[dict]) -> list[dict]:
    """
    Keep the newest copy of each offer with the same store, title and code. Claude merges
    reworded repeats, so two titles that share a code are different deals.
    """
    newest = {}
    for offer in sorted(offers, key=lambda offer: offer["received"]):
        key = (
            offer["store"].lower(),
            re.sub(r"[^a-z0-9]+", " ", offer["title"].lower()),
            (offer["code"] or "").upper(),
        )
        newest[key] = offer
    return list(newest.values())


def store_count(offers: list[dict]) -> int:
    return len({offer["store"].lower() for offer in offers})
