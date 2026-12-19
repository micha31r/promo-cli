import argparse
import imaplib
import math
import sys
from datetime import date, datetime

from promo import account, extract, gmail, store
from promo.tui import PromoApp

DEFAULT_BATCH = 100
DEFAULT_DAYS = 30


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="promo",
        description="Find the offers in your Gmail promotions that you can still use.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("setup", help="connect Claude Code and Gmail, step by step")

    analyse_parser = commands.add_parser(
        "analyse",
        aliases=["analyze"],
        help="read new promo emails with Claude and save their offers",
    )
    analyse_parser.add_argument(
        "--batch",
        type=positive_int,
        default=DEFAULT_BATCH,
        help=f"emails per Claude call (default: {DEFAULT_BATCH})",
    )
    analyse_parser.add_argument(
        "--days",
        type=positive_int,
        default=DEFAULT_DAYS,
        help=f"how many days back to look (default: {DEFAULT_DAYS})",
    )
    analyse_parser.add_argument(
        "--query",
        default=gmail.DEFAULT_QUERY,
        help=f"Gmail search that finds promo emails (default: {gmail.DEFAULT_QUERY})",
    )
    analyse_parser.add_argument(
        "--reset",
        action="store_true",
        help="forget every email and offer saved so far and start over",
    )

    commands.add_parser("ui", help="browse your active offers")

    ask_parser = commands.add_parser("ask", help="ask Claude a question about your active offers")
    ask_parser.add_argument("question", nargs="+")

    args = parser.parse_args(argv)
    try:
        if args.command == "setup":
            return setup()
        if args.command in ("analyse", "analyze"):
            return analyse(args.batch, args.days, args.query, args.reset)
        if args.command == "ui":
            return ui()
        return ask(" ".join(args.question))
    except KeyboardInterrupt:
        print("\nStopped. Anything already saved is kept; run the command again to continue.")
        return 130
    except imaplib.IMAP4.error as error:
        print(f"Gmail refused the request: {error}", file=sys.stderr)
        print("Run `promo setup` to connect Gmail again.", file=sys.stderr)
        return 1
    except (account.SetupNeeded, store.StoreBusy, extract.ClaudeError, OSError) as error:
        print(error, file=sys.stderr)
        return 1


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def setup() -> int:
    extract.require_claude()
    if not sys.stdin.isatty():
        print("Run `promo setup` in a terminal: it asks you questions.", file=sys.stderr)
        return 1

    print("promo setup\n")
    count = account.setup(DEFAULT_DAYS)
    if count is None:
        return 1

    print("\n3. First run")
    if count == 0:
        print("  No promo emails to read yet. Run `promo analyse` once some arrive.")
        return 0

    batches = math.ceil(count / DEFAULT_BATCH)
    plural = "es" if batches > 1 else ""
    print(f"  Claude reads {DEFAULT_BATCH} emails per call, so this takes {batches} batch{plural}")
    print("  and uses some of your Claude plan's usage. Ctrl-C stops safely at any point.")
    if not account.confirm("  Read your promo emails now?"):
        print("  Run `promo analyse` whenever you're ready.")
        return 0

    print()
    return analyse(DEFAULT_BATCH, DEFAULT_DAYS, gmail.DEFAULT_QUERY, reset=False)


def analyse(batch_size: int, days: int, query: str, reset: bool) -> int:
    extract.require_claude()
    address, password = account.gmail_login()
    today = date.today()

    with store.lock():
        data = store.empty() if reset else store.load()
        data["account"] = address

        with gmail.connect(address, password) as mailbox:
            refs = mailbox.find(gmail.search_query(query, days))

        unread = [ref for ref in refs if ref.id not in data["read"]]
        unread.sort(key=lambda ref: ref.received, reverse=True)
        print(
            f"{len(refs)} promo emails in the last {days} days: "
            f"{len(refs) - len(unread)} already read, {len(unread)} to go."
        )

        batches = [
            unread[start : start + batch_size] for start in range(0, len(unread), batch_size)
        ]
        all_skipped = 0
        for number, batch in enumerate(batches, start=1):
            with gmail.connect(address, password) as mailbox:
                emails = mailbox.fetch(batch)
            print(f"Batch {number} of {len(batches)}: Claude is reading {len(emails)} emails...")

            try:
                results = extract.extract_offers(emails, today)
            except extract.ClaudeError as error:
                print(f"Stopped: {error}", file=sys.stderr)
                print("Finished batches are saved; run `promo analyse` again to continue.")
                return 1

            found, skipped = store.add_batch(data, emails, results, today)
            data["analysed_at"] = datetime.now().isoformat(timespec="seconds")
            store.save(data)
            all_skipped += len(skipped)
            note = f", {len(skipped)} skipped by Claude" if skipped else ""
            print(f"  {found} offers found{note}.")

        data["offers"] = store.dedupe(store.active(data["offers"], today))
        store.save(data)

    if all_skipped:
        print(f"{all_skipped} emails were skipped and will be read on the next run.")
    offers = data["offers"]
    print(
        f"{len(offers)} active offers from {store.store_count(offers)} stores. "
        "Run `promo ui` to browse them."
    )
    return 0


def ui() -> int:
    PromoApp(store.load(), date.today()).run()
    return 0


def ask(question: str) -> int:
    extract.require_claude()
    today = date.today()
    offers = store.active(store.load()["offers"], today)
    if not offers:
        print("No active offers yet. Run `promo analyse` first.")
        return 1

    print("Asking Claude...", file=sys.stderr)
    print(extract.ask(question, offers, today))
    return 0
