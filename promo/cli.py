import argparse
import imaplib
import json
import sys
from datetime import date, datetime

from rich.markup import escape

from promo import account, claude, extract, fx, gmail, listing, output, schema, store
from promo.output import NAME

DEFAULT_DAYS = 180
INDENT = 3

MAIN_HELP = """\
promo-cli finds the offers in your Gmail promotions that you can still use.

1. `promo setup` connects Claude Code and Gmail and sets your main currency.
2. `promo analyse` has Claude read new promo emails, save each offer, and look up original
   prices online. The first run reads the last 180 days and takes a few minutes. Run it
   again to pick up new emails.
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
Print the saved offers that are still valid, including ones that start later. Amounts in
other currencies are converted to your main currency at the latest daily exchange rates.
Add --without competition to leave out prize draws.

The table has one line per offer, grouped by store, with each store where its first offer
falls in the sort order. The Discount column appears when you sort or filter by percent or
amount, and the Code column when a listed offer has a code. --details prints every detail
of each offer, and --json prints one list in exact sort order.
"""

LIST_EXAMPLES = """\
flags, under the --details row that shows them (Claude sets each one, true or false, for
every offer):
{flags}

examples:
  promo list running shoes --spend 120
  promo list --store nike --details
  promo list --ends-within 3 --sort ends
  promo list --min-percent 40 --without members,annual_plan --sort percent --desc

JSON output:
  {{"today", "main_currency", "rates_date", "analysed_at", "offers": [...]}}. Each offer has
  these fields, null when there is no value:
  store, sender           store name and sender address
  title, code             the deal in a few words, and the checkout code
  price                   {{"now", "usual", "recurring_period", "periods_at_offer_price"}}:
                          the offer price, the usual price, "week", "month" or "year" for
                          a plan, and how many of those periods the offer price lasts
  percent_off             a range such as {{"min": 30, "max": 50}} for 30-50% off; min is
                          null for "up to", and equals max for a flat discount
  amount_off              money off as a range the same way, in `currency`; for a plan, the
                          total saved while the offer price lasts
  credit                  a voucher, cashback or reward to use later, in `currency`
  min_spend               the minimum order, in `currency`
  currency                currency of the amounts above, such as "USD"
  price_main, amount_off_main, credit_main, min_spend_main
                          the same amounts in your main currency
  starts                  YYYY-MM-DD, when the offer starts after its email arrived
  expires                 YYYY-MM-DD, the last day the offer works
  days_left               days until expires; 0 means it ends today
  comparison, sources     how the offer compares with what you can normally get, from a web
                          search, and the pages that support it
  conditions, excludes    other requirements, and what the offer leaves out
  flags, tags             the flags that are true, and search words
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
            return analyse(args.days, args.query, args.reset)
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
        claude.ClaudeError,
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
        description="Read promo emails that haven't been analysed yet and save their offers. "
        "Claude merges repeated offers and looks up original prices online. Emails are grouped "
        "by sender into batches, and the batches run in parallel, each in its own Claude "
        "session. Progress is saved after each batch, so a stopped run continues where it "
        "left off.",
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
        help="Gmail search that finds promo emails (default: %(default)s)",
    )
    analyse_parser.add_argument(
        "--reset",
        action="store_true",
        help="clear all saved emails and offers, then start over",
    )

    list_parser = commands.add_parser(
        "list",
        help="print saved offers that are still valid, with filters",
        description=LIST_HELP,
        epilog=LIST_EXAMPLES.format(flags=flag_help()),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    list_parser.add_argument(
        "words",
        nargs="*",
        help="only offers containing every word, or part of one, in store, sender, title, "
        "code, conditions, flags or tags",
    )

    filters = list_parser.add_argument_group("filters")
    filters.add_argument(
        "--store",
        metavar="NAME",
        help="store name or sender address contains NAME",
    )
    filters.add_argument(
        "--min-percent",
        type=float,
        metavar="N",
        help="the discount reaches N%% or more; ranges count by their top value",
    )
    filters.add_argument(
        "--min-amount",
        type=float,
        metavar="N",
        help="the discount reaches N or more in your main currency; ranges count by their "
        "top value",
    )
    filters.add_argument(
        "--spend",
        type=float,
        metavar="N",
        help="usable on an order of N in your main currency: the minimum spend is N or "
        "less, or there is none",
    )
    filters.add_argument(
        "--ends-within",
        type=day_count,
        metavar="DAYS",
        help="ends within DAYS days; 0 means today",
    )
    filters.add_argument(
        "--with",
        dest="with_flags",
        action="extend",
        type=flag_names,
        default=[],
        metavar="FLAG",
        help="every FLAG is true; separate several with commas",
    )
    filters.add_argument(
        "--without",
        dest="without_flags",
        action="extend",
        type=flag_names,
        default=[],
        metavar="FLAG",
        help="every FLAG is false; separate several with commas",
    )

    shown = list_parser.add_argument_group("output")
    shown.add_argument(
        "--sort",
        choices=listing.SORT_KEYS,
        default="store",
        metavar="KEY",
        help="store (default), ends, received, percent or amount; ascending, with offers "
        "missing the value last. Ranges sort by their top value, then their bottom",
    )
    shown.add_argument("--desc", action="store_true", help="sort descending")
    shown.add_argument("--limit", type=positive_int, metavar="N", help="at most N offers")
    shown.add_argument(
        "--details",
        action="store_true",
        help="print every detail of each offer, such as its price, comparison and conditions",
    )
    shown.add_argument("--json", action="store_true", help="print JSON")
    return parser


def plural(count: int, noun: str) -> str:
    if count == 1:
        return f"1 {noun}"
    return f"{count} {noun}" + ("es" if noun.endswith("ch") else "s")


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def day_count(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def flag_names(text: str) -> list[str]:
    names = [name.strip().lower().replace("-", "_") for name in text.split(",")]
    for name in names:
        if name not in schema.FLAGS:
            choices = ", ".join(schema.FLAGS)
            raise argparse.ArgumentTypeError(f"unknown flag '{name}', choose from {choices}")
    return names


def flag_help() -> str:
    lines = []
    for label, (phrases, _) in listing.FLAG_ROWS.items():
        lines.append(f"  {label}")
        lines += [f"    {name:<16}{schema.FLAGS[name]}" for name in phrases]
    return "\n".join(lines)


def setup() -> int:
    claude.require_claude()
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

    if not output.confirm(" " * INDENT + f"Read the {count} promo emails now?"):
        output.say("Run `promo analyse` when you're ready.", INDENT)
        return 0

    output.say()
    return analyse(DEFAULT_DAYS, gmail.DEFAULT_QUERY, reset=False)


def analyse(days: int, query: str, reset: bool) -> int:
    claude.require_claude()
    login = account.gmail_login()
    currency = account.main_currency()
    today = date.today()

    with store.lock():
        data = store.empty() if reset else store.load()
        data["account"] = login[0]

        with output.status("Getting emails from Gmail"):
            with gmail.connect(*login) as mailbox:
                refs = mailbox.find(gmail.search_query(query, days))
                emails = mailbox.fetch([ref for ref in refs if ref.id not in data["read"]])
        output.say(f"{len(refs)} promo emails from the last {days} days, {len(emails)} new.")

        data["offers"] = store.active(data["offers"], today)
        try:
            failed = read_batches(data, emails, currency, today)
        except KeyboardInterrupt:
            output.fail("Stopped.")
            output.note("Finished batches are saved. Run `promo analyse` to continue.", 2)
            return 130
        store.save(data)

    offers = data["offers"]
    stores = store.store_count(offers)
    output.done(f"{plural(len(offers), 'active offer')} from {plural(stores, 'store')}.")
    output.note("See them with `promo list`.", 2)
    if failed:
        output.note("Run `promo analyse` again to retry what failed.", 2)
    return 1 if failed else 0


def read_batches(
    data: dict,
    emails: list[gmail.Email],
    currency: str,
    today: date,
) -> int:
    """
    Read the batches of each round in parallel and save each one as it finishes. A round
    starts once the one before it is saved. Returns how many batches failed.
    """
    rounds = extract.plan_sessions(emails, extract.SESSION_CHARS)
    total = sum(len(batches) for batches in rounds)
    if not total:
        return 0

    failed = 0
    done = 0
    with output.status(f"Reading {plural(len(emails), 'email')} in {plural(total, 'batch')}"):
        for batches in rounds:
            saved = data["offers"]

            def read(batch: list[gmail.Email]) -> tuple[dict[str, list[dict]], list[dict]]:
                return extract.extract_offers(batch, saved, today, currency)

            for position, result in claude.run_parallel(read, batches):
                label = f"Batch {done + position + 1} of {total}"
                if isinstance(result, Exception):
                    output.fail(f"{label}: {escape(str(result))}")
                    failed += 1
                    continue

                offers, removed = result
                found, skipped = store.add_batch(data, batches[position], offers, removed, today)
                data["analysed_at"] = datetime.now().isoformat(timespec="seconds")
                store.save(data)

                output.done(f"{label}: {plural(found, 'offer')}")
                if skipped:
                    output.note(f"{plural(len(skipped), 'email')} will be read again next run.", 2)
            done += len(batches)
    return failed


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
    offers = listing.prepare(store.active(data["offers"], today), currency, rates, today)
    offers = [offer for offer in offers if listing.matches(offer, filters)]

    offers = listing.ordered(offers, args.sort, args.desc)[: args.limit]

    if args.json:
        result = listing.as_json(offers, data, currency, rates, today)
        print(json.dumps(result, indent=1))
        return 0

    if not data["analysed_at"]:
        output.say("Run `promo analyse` to collect offers.")
        return 0
    if not offers:
        output.say("No offers match.")
        return 0

    width = output.console.width if output.console.is_terminal else None
    if args.details:
        lines = listing.render_details(offers, currency, today, width)
    else:
        by_discount = (
            args.sort in ("percent", "amount")
            or args.min_percent is not None
            or args.min_amount is not None
        )
        lines = listing.render_table(
            offers,
            currency,
            today,
            by_discount,
            width,
        )
    for line in lines:
        output.console.print(line)

    counts = f"{plural(len(offers), 'offer')} from {plural(store.store_count(offers), 'store')}"
    analysed = listing.time_ago(data["analysed_at"], datetime.now())
    output.note(f"\n{counts} · analysed {analysed}")
    return 0
