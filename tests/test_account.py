import imaplib

import pytest

from promo import account


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_HOME", str(tmp_path))
    monkeypatch.delenv("PROMO_GMAIL_ADDRESS", raising=False)
    monkeypatch.delenv("PROMO_GMAIL_APP_PASSWORD", raising=False)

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
    return saved


def answer(monkeypatch, inputs: list[str], passwords: list[str]) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt="": inputs.pop(0))
    monkeypatch.setattr(account.getpass, "getpass", lambda prompt="": passwords.pop(0))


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


def test_setup_connects_and_saves_after_gmail_accepts(monkeypatch, isolated):
    monkeypatch.setattr(account, "check_claude", lambda: True)
    monkeypatch.setattr(account, "count_promos", lambda address, password, days: 412)
    answer(monkeypatch, ["you@gmail.com", ""], ["abcd efgh ijkl mnop"])

    assert account.setup(30) == 412
    assert account.saved_address() == "you@gmail.com"
    assert isolated[(account.KEYRING_SERVICE, "you@gmail.com")] == "abcdefghijklmnop"


def test_setup_asks_again_after_a_rejected_password(monkeypatch, isolated):
    attempts = []

    def count_promos(address, password, days):
        attempts.append(password)
        if password == "wrong":
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        return 7

    monkeypatch.setattr(account, "check_claude", lambda: True)
    monkeypatch.setattr(account, "count_promos", count_promos)
    answer(monkeypatch, ["you@gmail.com", "n"], ["wrong", "right"])

    assert account.setup(30) == 7
    assert attempts == ["wrong", "right"]
    assert isolated[(account.KEYRING_SERVICE, "you@gmail.com")] == "right"


def test_setup_gives_up_without_saving_after_repeated_rejections(monkeypatch, isolated):
    def reject(address, password, days):
        raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")

    monkeypatch.setattr(account, "check_claude", lambda: True)
    monkeypatch.setattr(account, "count_promos", reject)
    answer(monkeypatch, ["you@gmail.com", "y"], ["a", "b", "c"])

    assert account.setup(30) is None
    assert isolated == {}
    assert account.saved_address() is None


def test_setup_keeps_an_existing_login_when_asked(monkeypatch):
    account.save_login("you@gmail.com", "abcdefghijklmnop")
    monkeypatch.setattr(account, "check_claude", lambda: True)
    monkeypatch.setattr(account, "count_promos", lambda address, password, days: 3)
    answer(monkeypatch, [""], [])

    assert account.setup(30) == 3
