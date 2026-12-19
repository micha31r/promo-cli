import imaplib
import stat

import pytest
from keyring.errors import PasswordSetError

from promo import account, fx, output


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_HOME", str(tmp_path))
    monkeypatch.delenv("PROMO_GMAIL_ADDRESS", raising=False)
    monkeypatch.delenv("PROMO_GMAIL_APP_PASSWORD", raising=False)
    monkeypatch.delenv("PROMO_CURRENCY", raising=False)

    saved = {}
    monkeypatch.setattr(
        account.keyring,
        "get_password",
        lambda service, user: saved.get((service, user)),
    )
    monkeypatch.setattr(
        account.keyring,
        "set_password",
        lambda service, user, password: saved.__setitem__((service, user), password),
    )
    monkeypatch.setattr(account.webbrowser, "open", lambda url: True)
    monkeypatch.setattr(account, "check_claude", lambda: True)
    monkeypatch.setattr(account, "locale_currency", lambda: "NZD")
    monkeypatch.setattr(account.fx, "fetch", fake_fetch)
    return saved


def fake_fetch(currency: str) -> fx.Rates:
    if currency not in ("NZD", "USD", "EUR"):
        raise fx.UnknownCurrency(f"{currency} has no exchange rates. Enter another code.")
    return fx.Rates(base=currency, date="2026-12-18", fetched_at=0, quotes={})


def answer(monkeypatch, inputs: list[str], passwords: list[str]) -> None:
    monkeypatch.setattr(output, "ask", lambda prompt: inputs.pop(0))
    monkeypatch.setattr(output, "ask_secret", lambda prompt: passwords.pop(0))


def test_gmail_login_prefers_environment_variables(monkeypatch):
    monkeypatch.setenv("PROMO_GMAIL_ADDRESS", "env@gmail.com")
    monkeypatch.setenv("PROMO_GMAIL_APP_PASSWORD", "envpassword")

    assert account.gmail_login() == ("env@gmail.com", "envpassword")


def test_gmail_login_uses_the_saved_login():
    account.save_login("you@gmail.com", "abcdefghijklmnop")

    assert account.gmail_login() == ("you@gmail.com", "abcdefghijklmnop")


def test_gmail_login_asks_for_setup_when_nothing_is_saved():
    with pytest.raises(account.SetupNeeded):
        account.gmail_login()


def test_save_login_falls_back_to_a_private_file_when_the_keychain_refuses(monkeypatch):
    def refuse(service, user, password):
        raise PasswordSetError("Can't store password on keychain: (-25308, 'Unknown Error')")

    monkeypatch.setattr(account.keyring, "set_password", refuse)

    location = account.save_login("you@gmail.com", "abcdefghijklmnop")

    assert str(account.config_file()) in location
    assert stat.S_IMODE(account.config_file().stat().st_mode) == 0o600
    assert account.gmail_login() == ("you@gmail.com", "abcdefghijklmnop")


def test_save_login_keeps_the_password_out_of_the_file_when_the_keychain_works():
    account.save_login("you@gmail.com", "abcdefghijklmnop")

    assert account.read_config() == {"gmail_address": "you@gmail.com"}


def test_setup_connects_and_saves_after_gmail_accepts(monkeypatch, isolated):
    monkeypatch.setattr(account, "count_promos", lambda address, password, days: 412)
    answer(monkeypatch, ["you@gmail.com", "", ""], ["abcd efgh ijkl mnop"])

    assert account.setup(30) == 412
    assert account.saved_login() == ("you@gmail.com", "abcdefghijklmnop")
    assert isolated[(account.KEYRING_SERVICE, "you@gmail.com")] == "abcdefghijklmnop"


def test_setup_asks_again_after_a_rejected_password(monkeypatch, isolated):
    attempts = []

    def count_promos(address, password, days):
        attempts.append(password)
        if password == "wrong":
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        return 7

    monkeypatch.setattr(account, "count_promos", count_promos)
    answer(monkeypatch, ["you@gmail.com", "n", ""], ["wrong", "right"])

    assert account.setup(30) == 7
    assert attempts == ["wrong", "right"]
    assert isolated[(account.KEYRING_SERVICE, "you@gmail.com")] == "right"


def test_setup_stops_without_saving_after_repeated_rejections(monkeypatch, isolated):
    def reject(address, password, days):
        raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")

    monkeypatch.setattr(account, "count_promos", reject)
    answer(monkeypatch, ["you@gmail.com", "y"], ["a", "b", "c"])

    assert account.setup(30) is None
    assert isolated == {}
    assert account.saved_login() == (None, None)


def test_setup_keeps_an_existing_login_when_asked(monkeypatch):
    account.save_login("you@gmail.com", "abcdefghijklmnop")
    monkeypatch.setattr(account, "count_promos", lambda address, password, days: 3)
    answer(monkeypatch, ["", ""], [])

    assert account.setup(30) == 3


def test_setup_saves_the_main_currency_after_rejecting_bad_codes(monkeypatch):
    monkeypatch.setattr(account, "count_promos", lambda address, password, days: 3)
    account.save_login("you@gmail.com", "abcdefghijklmnop")
    answer(monkeypatch, ["", "dollars", "xyz", "eur"], [])

    account.setup(30)

    assert account.main_currency() == "EUR"
    assert account.saved_login() == ("you@gmail.com", "abcdefghijklmnop")


def test_main_currency_prefers_the_environment_then_the_config(monkeypatch):
    assert account.main_currency() == account.DEFAULT_CURRENCY

    account.update_config(currency="NZD")
    assert account.main_currency() == "NZD"

    monkeypatch.setenv("PROMO_CURRENCY", "gbp")
    assert account.main_currency() == "GBP"


def test_saving_a_login_keeps_the_main_currency():
    account.update_config(currency="NZD")

    account.save_login("you@gmail.com", "abcdefghijklmnop")

    assert account.read_config() == {"currency": "NZD", "gmail_address": "you@gmail.com"}
