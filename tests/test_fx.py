import json
import time

import pytest

from promo import fx


@pytest.fixture(autouse=True)
def promo_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_HOME", str(tmp_path))
    return tmp_path


def rates(base: str = "NZD", fetched_at: float | None = None) -> fx.Rates:
    return fx.Rates(
        base=base,
        date="2026-12-18",
        fetched_at=time.time() if fetched_at is None else fetched_at,
        quotes={"USD": 0.5, "JPY": 90.0},
    )


def test_convert_divides_by_the_rate_and_keeps_the_main_currency_as_is():
    nzd = rates()

    assert nzd.convert(10, "USD") == 20
    assert nzd.convert(1500, "JPY") == 16.67
    assert nzd.convert(10, "NZD") == 10


def test_convert_returns_none_without_an_amount_or_a_known_rate():
    nzd = rates()

    assert nzd.convert(None, "USD") is None
    assert nzd.convert(10, None) is None
    assert nzd.convert(10, "XAU") is None


def test_current_reuses_rates_fetched_within_the_hour(monkeypatch):
    fetches = []

    def fake_fetch(currency):
        fetches.append(currency)
        return rates(currency)

    monkeypatch.setattr(fx, "fetch", fake_fetch)

    fx.current("NZD")
    fx.current("NZD")
    fx.current("USD")

    assert fetches == ["NZD", "USD"]


def test_current_falls_back_to_saved_rates_when_the_service_is_down(monkeypatch, promo_home):
    old = rates(fetched_at=0)
    (promo_home / "rates.json").write_text(json.dumps(old.__dict__))

    def fail(currency):
        raise fx.RatesError("Exchange rates are unavailable: timed out")

    monkeypatch.setattr(fx, "fetch", fail)

    assert fx.current("NZD") == old
    with pytest.raises(fx.RatesError):
        fx.current("USD")
