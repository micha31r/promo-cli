import fcntl
import json
import os
import re
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from promo.gmail import Email


class StoreBusy(Exception):
    pass


def data_dir() -> Path:
    return Path(os.environ.get("PROMO_HOME") or Path.home() / ".promo")


def data_file() -> Path:
    return data_dir() / "promos.json"


def empty() -> dict:
    return {
        "account": None,
        "analysed_at": None,
        "read": {},
        "offers": [],
    }


def load() -> dict:
    path = data_file()
    if not path.exists():
        return empty()
    return {**empty(), **json.loads(path.read_text())}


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
            raise StoreBusy("Another `promo analyse` is already running.")
        yield


def add_batch(
    data: dict,
    emails: list[Email],
    results: dict[str, list[dict]],
    today: date,
) -> tuple[int, list[str]]:
    """
    Add the offers Claude found and mark those emails as read. Returns how many offers
    were found and the ids of emails Claude skipped, which stay unread.
    """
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
                    "domain": email.domain,
                    "email_id": email.id,
                    "thread_id": email.thread_id,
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
    Keep the newest copy of each offer: the same code from the same store, or the same
    title when there is no code.
    """
    newest = {}
    for offer in sorted(offers, key=lambda offer: offer["received"]):
        if offer["code"]:
            key = (offer["domain"], "code", offer["code"].upper())
        else:
            key = (offer["domain"], "title", re.sub(r"[^a-z0-9]+", " ", offer["title"].lower()))
        newest[key] = offer
    return list(newest.values())


def search(offers: list[dict], query: str) -> list[dict]:
    words = query.lower().split()
    return [offer for offer in offers if all(word in haystack(offer) for word in words)]


def haystack(offer: dict) -> str:
    fields = [
        offer["store"],
        offer["domain"],
        offer["title"],
        offer["code"] or "",
        offer["conditions"],
        " ".join(offer["tags"]),
    ]
    return " ".join(fields).lower()


def end_order(offer: dict) -> tuple:
    return (offer["expires"] is None, offer["expires"] or "", offer["title"].lower())


def by_store(offers: list[dict]) -> list[tuple[str, list[dict]]]:
    """
    Group offers by sender domain, labelled with the store name Claude used most often,
    since separate batches can name the same store differently.
    """
    groups = defaultdict(list)
    for offer in offers:
        groups[offer["domain"]].append(offer)

    labelled = []
    for group in groups.values():
        names = Counter(offer["store"] for offer in group if offer["store"])
        label = names.most_common(1)[0][0] if names else group[0]["domain"]
        labelled.append((label, sorted(group, key=end_order)))
    return sorted(labelled, key=lambda pair: pair[0].lower())


def store_count(offers: list[dict]) -> int:
    return len({offer["domain"] for offer in offers})
