import argparse
import imaplib
import json
import math
import sys
from datetime import date, datetime

from rich.markup import escape

from promo import account, extract, fx, gmail, listing, output, store
from promo.output import NAME

DEFAULT_BATCH = 100
DEFAULT_DAYS = 30
INDENT = 3

MAIN_HELP = """\
promo-cli finds the offers in your Gmail promotions that you can still use.

1. `promo setup` connects Claude Code and Gmail and sets your main currency.
2. `promo analyse` has Claude read new promo emails and saves each offer. It takes about
   30 seconds per 100 emails. Run it again to pick up new emails.
3. `promo list` prints the saved offers that are still valid, instantly.
"""

MAIN_EXAMPLES = """\
examples:
  promo list shoes
  promo list --min-percent 40 --sort received
  promo list --with free_shipping --without referral --json

Run `promo list --help` for every filter, flag and JSON field.
"""

LIST_HELP = """\
Print the saved offers that are still valid, grouped by store. Amounts in other currencies
are converted to your main currency at the latest daily exchange rates.
"""

LIST_EXAMPLES = """\
flags (Claude sets each one, true or false, for every offer):
{flags}

examples:
  promo list running shoes --spend 120
  promo list --store nike --json
  promo list --ends-within 3 --sort ends
  promo list --min-percent 40 --without annual_plan --sort received --desc --limit 10

JSON output:
  {{"main_currency", "rates_date", "analysed_at", "offers": [...]}}. Each offer has these
  fields, null when unknown:
  store, domain           store name and sender domain
  title, code             the deal in a few words, and the checkout code
  percent_off             such as 25 for 25% off
  amount_off, min_spend   money off and minimum order, in `currency` as the email states
  amount_off_main         amount_off in your main currency
  min_spend_main          min_spend in your main currency
  starts, expires         YYYY-MM-DD; expires is the last day the offer works
  days_left               days until expires; 0 means it ends today
  conditions, tags        requirements and exclusions, and search words
  flags                   the flags that are true
  received, subject       when the email arrived and its subject
  gmail_link              opens the email in Gmail
"""


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "setup":
            return setup()
        if args.command in ("analyse", "analyze"):
            return analyse(args.batch, args.days, args.query, args.reset)
        return list_offers(args)
    except KeyboardInterrupt:
        output.say("\nStopped.")
        return 130
    except imaplib.IMAP4.error as error:
        output.fail(f"Gmail rejected the request: {escape(str(error))}")
        output.note("Reconnect with `promo setup`.", 2)
        return 1
    except (
        account.SetupNeeded,
        store.StoreBusy,
        extract.ClaudeError,
        fx.RatesError,
        OSError,
    ) as error:
        output.error(escape(str(error)))
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="promo",
        description=MAIN_HELP,
        epilog=MAIN_EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(
        title="commands",
        dest="command",
        required=True,
        metavar="command",
    )

    commands.add_parser(
        "setup",
        help="connect Claude Code and Gmail, and set your main currency",
        description="Connect Claude Code and Gmail, and set your main currency. Run it in a "
        "terminal; it asks questions.",
    )

    analyse_parser = commands.add_parser(
        "analyse",
        aliases=["analyze"],
        help="read new promo emails with Claude and save their offers",
        description="Read promo emails that haven't been analysed yet, newest first, and save "
        "their offers. Progress is saved after each batch, so a stopped run continues where "
        "it left off.",
    )
    analyse_parser.add_argument(
        "--batch",
        type=positive_int,
        default=DEFAULT_BATCH,
        metavar="N",
        help=f"emails per Claude call (default: {DEFAULT_BATCH})",
    )
    analyse_parser.add_argument(
        "--days",
        type=positive_int,
        default=DEFAULT_DAYS,
        metavar="N",
        help=f"how many days back to look (default: {DEFAULT_DAYS})",
    )
    analyse_parser.add_argument(
        "--query",
        default=gmail.DEFAULT_QUERY,
        metavar="Q",
        help=f"Gmail search that finds promo emails (default: {gmail.DEFAULT_QUERY})",
    )
    analyse_parser.add_argument(
        "--reset",
        action="store_true",
        help="clear all saved emails and offers, then start over",
    )

    flag_lines = "\n".join(
        f"  {name:<16}{description}" for name, description in extract.FLAGS.items()
    )
    list_parser = commands.add_parser(
        "list",
        help="print saved offers that are still valid, with filters",
        description=LIST_HELP,
        epilog=LIST_EXAMPLES.format(flags=flag_lines),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    list_parser.add_argument(
        "words",
        nargs="*",
        help="only offers containing every word, in store, title, code, conditions, flags "
        "or tags",
    )

    filters = list_parser.add_argument_group("filters")
    filters.add_argument("--store", metavar="NAME", help="store name or domain contains NAME")
    filters.add_argument(
        "--min-percent",
        type=float,
        metavar="N",
        help="at least N%% off",
    )
    filters.add_argument(
        "--min-amount",
        type=float,
        metavar="N",
        help="at least N off, in your main currency",
    )
    filters.add_argument(
        "--spend",
        type=float,
        metavar="N",
        help="usable on an order of N in your main currency: no minimum spend, or one of N "
        "or less",
    )
    filters.add_argument(
        "--ends-within",
        type=int,
        metavar="DAYS",
        help="ends within DAYS days; 0 means today",
    )
    filters.add_argument(
        "--with",
        dest="with_flags",
        action="append",
        type=flag_name,
        default=[],
        metavar="FLAG",
        help="flag is true; repeat for more",
    )
    filters.add_argument(
        "--without",
        dest="without_flags",
        action="append",
        type=flag_name,
        default=[],
        metavar="FLAG",
        help="flag is false; repeat for more",
    )

    shown = list_parser.add_argument_group("output")
    shown.add_argument(
        "--sort",
        choices=listing.SORT_KEYS,
        default="store",
        metavar="KEY",
        help="store (default), ends, received, percent or amount; ascending, with offers "
        "missing the value last",
    )
    shown.add_argument("--desc", action="store_true", help="sort descending")
    shown.add_argument("--limit", type=positive_int, metavar="N", help="at most N offers")
    shown.add_argument("--json", action="store_true", help="print JSON")
    return parser


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}" + ("" if count == 1 else "s")


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def flag_name(text: str) -> str:
    name = text.strip().lower().replace("-", "_")
    if name not in extract.FLAGS:
        raise argparse.ArgumentTypeError(f"choose from {', '.join(extract.FLAGS)}")
    return name


def setup() -> int:
    extract.require_claude()
    if not sys.stdin.isatty():
        output.error("Run `promo setup` in a terminal.")
        return 1

    output.say(f"{NAME} [bold]setup[/]")
    count = account.setup(DEFAULT_DAYS)
    if count is None:
        return 1

    output.heading("4. First run")
    if count == 0:
        output.say("Run `promo analyse` once promo emails arrive.", INDENT)
        return 0

    batches = math.ceil(count / DEFAULT_BATCH)
    question = f"Read the {count} promo emails now?"
    if batches > 1:
        question += f" Claude reads them in {batches} batches."
    if not output.confirm(" " * INDENT + question):
        output.say("Run `promo analyse` when you're ready.", INDENT)
        return 0

    output.say()
    return analyse(DEFAULT_BATCH, DEFAULT_DAYS, gmail.DEFAULT_QUERY, reset=False)


def analyse(batch_size: int, days: int, query: str, reset: bool) -> int:
    extract.require_claude()
    address, password = account.gmail_login()
    currency = account.main_currency()
    today = date.today()

    with store.lock():
        data = store.empty() if reset else store.load()
        data["account"] = address

        with output.status("Searching Gmail"):
            with gmail.connect(address, password) as mailbox:
                refs = mailbox.find(gmail.search_query(query, days))

        new = [ref for ref in refs if ref.id not in data["read"]]
        new.sort(key=lambda ref: ref.received, reverse=True)
        output.say(f"{len(refs)} promo emails from the last {days} days, {len(new)} new.")

        batches = [new[start : start + batch_size] for start in range(0, len(new), batch_size)]
        all_skipped = 0
        try:
            for number, batch in enumerate(batches, start=1):
                label = f"Batch {number} of {len(batches)}"
                with output.status(f"{label}: reading {len(batch)} emails"):
                    with gmail.connect(address, password) as mailbox:
                        emails = mailbox.fetch(batch)
                    results = extract.extract_offers(emails, today, currency)

                found, skipped = store.add_batch(data, emails, results, today)
                data["analysed_at"] = datetime.now().isoformat(timespec="seconds")
                store.save(data)
                all_skipped += len(skipped)
                output.done(f"{label}: {found} offers")
        except (extract.ClaudeError, KeyboardInterrupt) as error:
            message = "Stopped." if isinstance(error, KeyboardInterrupt) else f"Stopped: {error}"
            output.fail(escape(message))
            output.note("Finished batches are saved. Run `promo analyse` to continue.", 2)
            return 130 if isinstance(error, KeyboardInterrupt) else 1

        data["offers"] = store.dedupe(store.active(data["offers"], today))
        store.save(data)

    offers = data["offers"]
    stores = store.store_count(offers)
    output.done(f"{plural(len(offers), 'active offer')} from {plural(stores, 'store')}.")
    if all_skipped:
        output.note(f"{all_skipped} emails will be read again next run.", 2)
    output.note("See them with `promo list`.", 2)
    return 0


def list_offers(args: argparse.Namespace) -> int:
    today = date.today()
    data = store.load()
    currency = account.main_currency()

    try:
        rates = fx.current(currency)
    except fx.RatesError as error:
        rates = None
        output.error(f"{escape(str(error))} Amounts stay in their own currencies.")

    filters = listing.Filters(
        words=args.words,
        store=args.store,
        min_percent=args.min_percent,
        min_amount=args.min_amount,
        spend=args.spend,
        ends_within=args.ends_within,
        with_flags=args.with_flags,
        without_flags=args.without_flags,
    )
    offers = listing.prepare(store.active(data["offers"], today), rates, today)
    offers = [offer for offer in offers if listing.matches(offer, filters)]
    offers = listing.ordered(offers, args.sort, args.desc)[: args.limit]

    if args.json:
        print(json.dumps(listing.as_json(offers, data, currency, rates), indent=1))
        return 0

    if not data["analysed_at"]:
        output.say("Run `promo analyse` to collect offers.")
        return 0
    if not offers:
        output.say("No offers match.")
        return 0

    for line in listing.render(offers, data["account"], currency, today):
        output.console.print(line)

    counts = f"{plural(len(offers), 'offer')} from {plural(store.store_count(offers), 'store')}"
    analysed = listing.time_ago(data["analysed_at"], datetime.now())
    output.note(f"\n{counts} · analysed {analysed}")
    return 0
