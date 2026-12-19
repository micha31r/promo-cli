import json
import time
from collections import Counter
import urllib.error
import urllib.request
from dataclasses import dataclass

from promo import store

RATES_URL = "https://api.frankfurter.dev/v2/rates?base={currency}"
MAX_AGE_SECONDS = 60 * 60
TIMEOUT_SECONDS = 10


class RatesError(Exception):
    pass


class UnknownCurrency(RatesError):
    pass


@dataclass
class Rates:
    """
    quotes maps a currency to how much of it one unit of `base` buys.
    """

    base: str
    date: str
    fetched_at: float
    quotes: dict[str, float]

    def convert(self, amount: float | None, currency: str | None) -> float | None:
        if amount is None or not currency:
            return None
        if currency == self.base:
            return amount

        rate = self.quotes.get(currency)
        if not rate:
            return None
        return round(amount / rate, 2)


def cache_file():
    return store.data_dir() / "rates.json"


def fetch(currency: str) -> Rates:
    url = RATES_URL.format(currency=currency)
    request = urllib.request.Request(url, headers={"User-Agent": "promo-cli"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            entries = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code in (404, 422):
            raise UnknownCurrency(f"{currency} has no exchange rates. Enter another code.")
        raise RatesError(f"The exchange rate service returned HTTP {error.code}.")
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        raise RatesError(f"Exchange rates are unavailable: {error}")

    quotes = {entry["quote"]: entry["rate"] for entry in entries if entry.get("rate")}
    dates = Counter(entry["date"] for entry in entries)
    return Rates(
        base=currency,
        date=dates.most_common(1)[0][0] if dates else "",
        fetched_at=time.time(),
        quotes=quotes,
    )


def current(currency: str) -> Rates:
    """
    Return rates fetched within the last hour, fetching new ones when needed. When the
    service is unreachable, older saved rates for the same currency are returned instead.
    """
    cached = read_cache(currency)
    if cached and time.time() - cached.fetched_at < MAX_AGE_SECONDS:
        return cached

    try:
        rates = fetch(currency)
    except RatesError:
        if cached:
            return cached
        raise

    store.data_dir().mkdir(parents=True, exist_ok=True)
    cache_file().write_text(json.dumps(rates.__dict__))
    return rates


def read_cache(currency: str) -> Rates | None:
    try:
        rates = Rates(**json.loads(cache_file().read_text()))
    except (OSError, ValueError, TypeError):
        return None
    return rates if rates.base == currency else None
