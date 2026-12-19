import getpass
import imaplib
import json
import os
import webbrowser

import keyring
from keyring.errors import KeyringError

from promo import extract, gmail, store

KEYRING_SERVICE = "promo-cli"
PASSWORD_ATTEMPTS = 3
APP_PASSWORDS_URL = "https://myaccount.google.com/apppasswords"
TWO_STEP_URL = "https://myaccount.google.com/signinoptions/two-step-verification"


class SetupNeeded(Exception):
    pass


def config_file():
    return store.data_dir() / "config.json"


def saved_address() -> str | None:
    path = config_file()
    if not path.exists():
        return None
    return json.loads(path.read_text()).get("gmail_address")


def saved_password(address: str) -> str | None:
    try:
        return keyring.get_password(KEYRING_SERVICE, address)
    except KeyringError:
        return None


def gmail_login() -> tuple[str, str]:
    """
    Environment variables win over the saved login, for machines without a keychain.
    """
    address = os.environ.get("PROMO_GMAIL_ADDRESS", "").strip()
    password = os.environ.get("PROMO_GMAIL_APP_PASSWORD", "").strip()
    if address and password:
        return address, password

    address = saved_address()
    password = saved_password(address) if address else None
    if not password:
        raise SetupNeeded("Gmail isn't connected yet. Run `promo setup`.")
    return address, password


def save_login(address: str, password: str) -> None:
    keyring.set_password(KEYRING_SERVICE, address, password)

    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"gmail_address": address}, indent=1))


def count_promos(address: str, password: str, days: int) -> int:
    with gmail.connect(address, password) as mailbox:
        return len(mailbox.search(gmail.search_query(gmail.DEFAULT_QUERY, days)))


def confirm(question: str, default: bool = True) -> bool:
    hint = "[Y/n]" if default else "[y/N]"
    answer = input(f"{question} {hint} ").strip().lower()
    if not answer:
        return default
    return answer.startswith("y")


def setup(days: int) -> int | None:
    """
    Walk through connecting Claude Code and Gmail. Returns how many promo emails the last
    `days` days hold, or None when setup didn't finish.
    """
    print("1. Claude Code")
    if not check_claude():
        return None

    print("\n2. Gmail")
    return connect_gmail(days)


def check_claude() -> bool:
    print("  Checking that Claude Code answers...", flush=True)
    try:
        extract.run_claude("Reply with the word OK.")
    except extract.ClaudeError as error:
        print(f"  Claude Code didn't answer: {error}")
        print("  Run `claude`, log in with /login, then run `promo setup` again.")
        return False

    print("  Claude Code is ready. promo uses your Claude subscription, not API credits.")
    return True


def connect_gmail(days: int) -> int | None:
    address = saved_address()
    password = saved_password(address) if address else None
    if password and not confirm(f"  Gmail is connected as {address}. Connect again?", False):
        count = count_promos(address, password, days)
        print(f"  Still connected. {count} promo emails in the last {days} days.")
        return count

    print("  promo reads Gmail with an app password: a password only promo uses, which you")
    print("  can revoke at any time. Google needs 2-Step Verification on to create one.")
    address = input("  Gmail address: ").strip()

    if confirm("  Open Google's app password page in your browser?"):
        webbrowser.open(APP_PASSWORDS_URL)
    else:
        print(f"  Open {APP_PASSWORDS_URL}")
    print('  Name the password "promo", click Create and copy the 16-character password.')
    print("  If Google says app passwords aren't available, turn on 2-Step Verification:")
    print(f"  {TWO_STEP_URL}")

    for _ in range(PASSWORD_ATTEMPTS):
        password = getpass.getpass("  App password (hidden): ").replace(" ", "")
        print("  Checking with Gmail...", flush=True)
        try:
            count = count_promos(address, password, days)
        except imaplib.IMAP4.error:
            print("  Gmail rejected that address and password. Paste the password again.")
            continue

        try:
            save_login(address, password)
        except KeyringError as error:
            print(f"  Connected, but this machine has no keychain to save to: {error}")
            print("  Set PROMO_GMAIL_ADDRESS and PROMO_GMAIL_APP_PASSWORD instead (see README).")
            return None

        print(f"  Connected. {count} promo emails in the last {days} days.")
        print("  The app password is saved in your system keychain.")
        return count

    print(f"  Gmail rejected the login {PASSWORD_ATTEMPTS} times. Check the address, then run")
    print("  `promo setup` again. Work and school accounts can block app passwords.")
    return None
