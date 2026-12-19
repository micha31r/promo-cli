import imaplib
import json
import locale
import os
import re
import webbrowser
from pathlib import Path

import keyring
from keyring.errors import KeyringError
from rich.markup import escape

from promo import extract, fx, gmail, output, store
from promo.output import NAME

KEYRING_SERVICE = "promo-cli"
PASSWORD_ATTEMPTS = 3
APP_PASSWORDS_URL = "https://myaccount.google.com/apppasswords"
TWO_STEP_URL = "https://myaccount.google.com/signinoptions/two-step-verification"
DEFAULT_CURRENCY = "USD"
INDENT = 3


class SetupNeeded(Exception):
    pass


def config_file():
    return store.data_dir() / "config.json"


def read_config() -> dict:
    path = config_file()
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def update_config(**changes: str | None) -> None:
    """
    Merge `changes` into the config file; a value of None removes that setting. The file
    can hold the app password, so it is created readable by the owner only.
    """
    config = {**read_config(), **changes}
    config = {key: value for key, value in config.items() if value is not None}

    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(descriptor, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(json.dumps(config, indent=1))


def saved_login() -> tuple[str | None, str | None]:
    config = read_config()
    address = config.get("gmail_address")
    if not address:
        return None, None

    try:
        password = keyring.get_password(KEYRING_SERVICE, address)
    except KeyringError:
        password = None
    return address, password or config.get("gmail_app_password")


def save_login(address: str, password: str) -> str:
    """
    Save to the system keychain, or to the config file when the keychain refuses.
    Returns a description of where the password went.
    """
    try:
        keyring.set_password(KEYRING_SERVICE, address, password)
    except KeyringError:
        update_config(gmail_address=address, gmail_app_password=password)
        shown_path = str(config_file()).replace(str(Path.home()), "~", 1)
        return f"{shown_path}, readable only by you"

    update_config(gmail_address=address, gmail_app_password=None)
    return "your keychain"


def gmail_login() -> tuple[str, str]:
    """
    Environment variables win over the saved login, for machines set up without
    `promo setup`.
    """
    address = os.environ.get("PROMO_GMAIL_ADDRESS", "").strip()
    password = os.environ.get("PROMO_GMAIL_APP_PASSWORD", "").strip()
    if address and password:
        return address, password

    address, password = saved_login()
    if not address or not password:
        raise SetupNeeded("Connect Gmail first: run `promo setup`.")
    return address, password


def main_currency() -> str:
    return (
        os.environ.get("PROMO_CURRENCY", "").strip().upper()
        or read_config().get("currency")
        or DEFAULT_CURRENCY
    )


def count_promos(address: str, password: str, days: int) -> int:
    with gmail.connect(address, password) as mailbox:
        return len(mailbox.search(gmail.search_query(gmail.DEFAULT_QUERY, days)))


def setup(days: int) -> int | None:
    """
    Connect Claude Code and Gmail. Returns how many promo emails the last `days` days
    hold, or None when setup stopped early.
    """
    output.heading("1. Claude Code")
    if not check_claude():
        return None

    output.heading("2. Gmail")
    count = connect_gmail(days)
    if count is None:
        return None

    output.heading("3. Currency")
    choose_currency()
    return count


def check_claude() -> bool:
    try:
        with output.status("Checking Claude Code"):
            extract.run_claude("Reply with the word OK.")
    except extract.ClaudeError as error:
        output.fail(f"Claude Code didn't respond: {escape(str(error))}", INDENT)
        output.note("Log in by running `claude`, then run `promo setup` again.", INDENT + 2)
        return False

    output.done("Claude Code is ready.", INDENT)
    output.note(
        f"{NAME} uses your Claude subscription instead of additional API credits.",
        INDENT + 2,
    )
    return True


def connect_gmail(days: int) -> int | None:
    address, password = saved_login()
    question = f"Gmail is connected as {escape(address or '')}. Connect a different account?"
    if password and not output.confirm(" " * INDENT + question, default=False):
        with output.status("Connecting to Gmail"):
            count = count_promos(address, password, days)
        output.done(f"Connected to {escape(address)}.", INDENT)
        output.note(f"{count} promo emails from the last {days} days.", INDENT + 2)
        return count

    output.say(
        f"Create an app password for {NAME} to connect to your Gmail without requiring "
        "your password.",
        INDENT,
    )
    address = output.ask(" " * INDENT + "Gmail address: ")
    if output.confirm(" " * INDENT + "Open the app password page in your browser?"):
        webbrowser.open(APP_PASSWORDS_URL)
    else:
        output.say(APP_PASSWORDS_URL, INDENT)
    output.say('Name it "promo-cli", click Create, then paste the password here.', INDENT)
    output.note(f"App passwords require 2-Step Verification: {TWO_STEP_URL}", INDENT + 2)

    for _ in range(PASSWORD_ATTEMPTS):
        password = output.ask_secret(" " * INDENT + "App password: ").replace(" ", "")
        try:
            with output.status("Connecting to Gmail"):
                count = count_promos(address, password, days)
        except imaplib.IMAP4.error:
            output.fail("Gmail rejected this password. Paste it again.", INDENT)
            continue

        location = save_login(address, password)
        output.done(f"Connected to {escape(address)}.", INDENT)
        output.note(f"{count} promo emails from the last {days} days.", INDENT + 2)
        output.note(f"Password saved in {escape(location)}.", INDENT + 2)
        return count

    output.fail(f"Gmail rejected the password {PASSWORD_ATTEMPTS} times.", INDENT)
    output.note(
        "Check the address and run `promo setup` again. Work and school accounts can block "
        "app passwords.",
        INDENT + 2,
    )
    return None


def choose_currency() -> None:
    default = read_config().get("currency") or locale_currency()
    hint = f" [dim]\\[{default}][/]" if default else ", such as USD or EUR"
    while True:
        answer = output.ask(" " * INDENT + f"Main currency{hint}: ").upper() or default
        if not answer or not re.fullmatch(r"[A-Z]{3}", answer):
            output.fail("Enter a 3-letter currency code, such as USD.", INDENT)
            continue

        try:
            with output.status("Checking exchange rates"):
                fx.fetch(answer)
        except fx.UnknownCurrency as error:
            output.fail(escape(str(error)), INDENT)
            continue
        break

    update_config(currency=answer)
    output.done(f"Amounts show in {answer}.", INDENT)
    output.note("Other currencies convert at daily rates from frankfurter.dev.", INDENT + 2)


def locale_currency() -> str | None:
    """
    Read the currency of the user's locale, such as NZD for en_NZ, then restore the
    process's own setting.
    """
    saved = locale.setlocale(locale.LC_MONETARY)
    try:
        locale.setlocale(locale.LC_MONETARY, "")
        code = locale.localeconv()["int_curr_symbol"].strip()
    except locale.Error:
        return None
    finally:
        locale.setlocale(locale.LC_MONETARY, saved)
    return code if re.fullmatch(r"[A-Z]{3}", code) else None
