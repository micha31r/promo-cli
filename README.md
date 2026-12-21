# promo-cli

promo-cli finds the offers in your Gmail promotions that you can still use.

Claude Code reads your promo emails and records each offer: the store, code, price, discount,
minimum spend, end date and conditions. For subscriptions and new prices, it also looks up the
original price online and says how the offer compares. `promo list` then filters and sorts the
valid offers in your terminal, with amounts converted to your currency. promo-cli uses your Claude
subscription instead of additional API credits.

Every command prints plain text when piped and has full `--help`, so a coding agent can answer
questions such as "which offers can I use on $120 running shoes?" by running `promo list`.

## Install

You need macOS or Linux, [Claude Code](https://claude.com/claude-code) installed and logged in,
and a Gmail account with 2-Step Verification.

```sh
curl -fsSL https://raw.githubusercontent.com/micha31r/promo-cli/main/install.sh | sh
```

The [install script](install.sh) installs [uv](https://docs.astral.sh/uv/) when it's missing,
installs promo-cli as the `promo` command, and starts `promo setup`. Run it again to update
promo-cli.

To install with uv directly:

```sh
uv tool install https://github.com/micha31r/promo-cli/archive/refs/heads/main.zip
promo setup
```

If a new terminal can't find `promo`, run `uv tool update-shell` and open another terminal. To
uninstall, run `uv tool uninstall promo-cli`.

## Setup

`promo setup` takes four steps:

1. It checks that Claude Code is logged in.
2. It connects promo-cli to Gmail with an app password, then saves the password in your system
   keychain. When the keychain is unavailable, the password goes in `~/.promo/config.json`,
   readable only by your user account.
3. It sets your main currency, suggesting the one from your system's region.
4. It offers to read your promo emails.

Run `promo setup` again to check the connection, switch Gmail accounts or change currency. To
disconnect, revoke the app password at https://myaccount.google.com/apppasswords.

To configure promo-cli without `promo setup`, add these to your shell profile. They take priority
over the saved settings:

```sh
export PROMO_GMAIL_ADDRESS="you@gmail.com"
export PROMO_GMAIL_APP_PASSWORD="abcd efgh ijkl mnop"
export PROMO_CURRENCY="USD"
```

## Usage

```sh
promo setup     # connect Claude Code and Gmail, and set your main currency
promo analyse   # read new promo emails with Claude and save their offers
promo list      # print the saved offers that are still valid
```

### `promo analyse`

| Option | Default | What it does |
|---|---|---|
| `--days N` | 180 | How many days back to look |
| `--query Q` | Promotions, plus words like "voucher" | Gmail search that finds promo emails |
| `--reset` | | Clears all saved emails and offers, then starts over |

Each run analyses only the emails promo-cli hasn't analysed before, whether or not you've opened
them in Gmail. Batches run in parallel, up to 5 at a time, each in its own Claude session. Progress
is saved after every batch, so you can stop with Ctrl-C or at your Claude usage limit and run
`promo analyse` again later to continue. promo-cli never marks emails as read in Gmail.

### `promo list`

```sh
promo list running shoes --spend 120
promo list --min-percent 40 --sort received
promo list --with free_shipping --without members,referral --json
```

The table has one line per offer, grouped by store, with each store where its first offer falls in
the sort order:

```
Brand                                   Code       Limits                             Active until
Audible
  $0.99/month for 4 months + $20 bonus  --         no current plan, subscription      03 Jan 2027
ASOS
  Students: extra £15 off £100+         STUDENT15  min ≈ AUD 202.67, proof of status  27 Dec 2026
Kathmandu
  30-50% off Boxing Day sale            --         --                                 --
```

| Column | Shows | Color |
|---|---|---|
| Brand | The store, then its offers; each title links to the email | Store in light blue |
| Discount | The percent and amount off, when you sort or filter by either | Green |
| Code | The code to enter at checkout, when a listed offer has one | Yellow |
| Limits | The minimum spend, a later start date, and what the offer needs | Magenta |
| Active until | The last day the offer works | Red within 2 days, yellow within 7 |

`--` means the offer has no value for that column. In a terminal, long titles and limits are cut to
fit the window. Piped output is never cut.

Prize draws show `competition` under Limits. Add `--without competition` to leave them out.

### Details

`promo list --details` prints everything about each offer, and takes the same filters:

```
Audible
  $0.99/month for 4 months + $20 bonus
    Price     AUD 0.99/month for 4 months, usually AUD 8.99/month
    Discount  89% off, saves AUD 32 in total
    Credit    AUD 20
    Compared  Saves $32 over 4 months against the usual $8.99 monthly. Monthly picks are
              accessible only while you're a member; the $20 bonus adds a separate audiobook.
    Ends      Jan 3, in 14 days
    Extras    points, credit or cashback
    Needs     no current plan (past members qualify), a recurring plan
    Excludes  Current members and free trial users
    Note      Renews at $8.99/month; voucher expires 31 Jan 2027
    Received  Dec 17
```

| Row | Shows | Color |
|---|---|---|
| Title | The deal in the email's own currency; links to the email | Bold |
| `code` | The code to enter at checkout | Yellow |
| Price | The offer price, how long it lasts, and the usual price | Green |
| Discount | The percent or amount off, converted to your main currency | Green |
| Credit | A voucher, cashback or reward to use later | Green |
| Min spend | The order total the offer needs | Magenta |
| Compared | How the offer compares with what you can normally get | Plain |
| Starts | The first day of an offer that begins later | Cyan |
| Ends | The last day the offer works | Red within 2 days, yellow within 7 |
| Covers, Extras | What the offer includes, from its flags | Green |
| Needs | What you must do or have to use it, from its flags | Magenta |
| Type | Marks a competition | Magenta |
| Excludes | What the offer leaves out | Magenta |
| Note | Other conditions from the email | Plain |
| Received | When the email arrived | Gray |

| Option | What it does |
|---|---|
| `words` | Offers containing every word, or part of one |
| `--store NAME` | Store name or sender address contains NAME |
| `--min-percent N` | The discount reaches N% or more |
| `--min-amount N` | The discount reaches N or more, in your main currency |
| `--spend N` | Usable on an order of N: the minimum spend is N or less, or there is none |
| `--ends-within DAYS` | Ends within DAYS days |
| `--with FLAG` | Every flag is true; separate several with commas |
| `--without FLAG` | Every flag is false; separate several with commas |
| `--sort KEY` | `store` (default), `ends`, `received`, `percent` or `amount`, ascending |
| `--desc` | Sorts descending |
| `--limit N` | At most N offers |
| `--details` | Prints every detail of each offer |
| `--json` | Prints every field as JSON, including research sources and a link to each email |

Words match in the store, sender, title, code, conditions, flags and tags. Exclusions are left out
of the search, so `promo list clearance` skips an offer that excludes clearance.

Offers missing the sort value, such as an offer with no end date, go last in either direction.

When the offer price and the usual price are both known, promo-cli works out the discount from
them. For a plan, the amount is the total saved while the offer price lasts. Vouchers and cashback
count as credit, separate from the discount.

Claude stores each discount as a range, shown as "25% off", "30–50% off" or "up to 60% off". The
percent and amount filters and sorts use the top of the range, so "30–50% off" passes
`--min-percent 40`. When top values are equal, `--desc` puts a flat 50% before "30–50%", and
"30–50%" before "up to 50%".

### Flags

Claude sets each flag, true or false, for every offer.

| Flag | True when the offer | `--details` row |
|---|---|---|
| `sitewide` | Applies to everything the store sells | Covers |
| `free_shipping` | Includes free shipping | Extras |
| `free_gift` | Includes a free gift or item | Extras |
| `rewards` | Gives points, store credit, a voucher or cashback to use later | Extras |
| `new_customers` | Is only for a first order or new account; past customers can't use it | Needs |
| `no_current_plan` | Is only for someone without a current plan, so past members qualify | Needs |
| `members` | Needs a membership, a loyalty account or signing in | Needs |
| `subscription` | Applies to a recurring plan or subscription | Needs |
| `annual_plan` | Needs a yearly plan or commitment | Needs |
| `referral` | Needs someone's referral link or code | Needs |
| `verification` | Needs proof of status, such as student, teacher or military | Needs |
| `payment_method` | Needs a specific card, bank or payment method | Needs |
| `multi_buy` | Needs more than one item; a bundle sold as one product doesn't count | Needs |
| `trade_in` | Needs trading in an item | Needs |
| `in_store` | Is redeemable only in a physical store | Needs |
| `app` | Is redeemable only in the store's app | Needs |
| `competition` | Gives only a chance to win, such as a prize draw | Type |

## How it works

1. promo-cli opens Gmail's All Mail over IMAP, read-only, and downloads every new email from the
   last 180 days that is in Promotions, mentions a discount, such as "voucher", "promo code" or
   "20% off", or has a word such as "gift", "bonus" or "offer" in its subject. Gmail files many
   discounts outside Promotions.
2. Each email becomes plain text. Emails over 20,000 characters keep their start, plus later
   fine-print lines about dates, codes and prices.
3. Emails are grouped by sender address, and each sender's emails go to one batch, so Claude sees
   every repeat of a deal together. Addresses from the same domain share a batch when they fit.
   A sender with more email than one batch holds is split, newest first, across batches that run
   one after another, so each sees the offers the earlier ones saved.
4. Each batch goes to its own `claude -p` session on Sonnet, in a temporary folder holding the
   emails as text files and every offer saved so far. Claude reads the emails, names each store,
   collects the offers, merges repeats, and searches the web to judge subscriptions and new prices.
   Discounts that state their value, such as "10% off", skip the search.
5. Before it returns, the session has a subagent read the same emails and check the draft for
   missed offers and wrong details, then corrects what the emails confirm.

The prompt is a Markdown file you can read and edit: [extract.md](promo/prompts/extract.md). Each
field Claude fills is defined in the output schema, in [schema.py](promo/schema.py).

A session and its subagent can search the web and read the files in the session's own folder. They
run with `--restricted`, which keeps file access inside that folder, and without MCP servers, skills
or settings. promo-cli removes `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` from the environment
to keep them on your subscription. A crafted email can add a wrong offer, replace or remove saved
offers, or influence what Claude searches for.

promo-cli saves the offers with these rules:

| Rule | Reason |
|---|---|
| Offers past their end date are deleted | Only usable offers matter |
| Undated offers stay while likely running, marked "no end date" | Many promos leave it out |
| Claude gives each store one name across its sender addresses | Stores use several addresses |
| A newer email's offer replaces the saved one it repeats | The list keeps the latest details |
| Claude keeps an offer when it's unsure | A missed discount costs more than an extra line |
| Each offer keeps its `sender` and a `gmail_link` to its email | You can check the source |

`promo list` converts amounts to your main currency with the latest daily rates from
[Frankfurter](https://frankfurter.dev), fetched at most once an hour. When the rates are
unreachable, it uses the last saved rates, or shows amounts in their own currencies.

## Data and privacy

promo-cli keeps its data in `~/.promo/`. Set `PROMO_HOME` to use another folder. To start over,
run `promo analyse --reset`.

| File | Contents |
|---|---|
| `promos.json` | Offers, and the ids of emails already read |
| `config.json` | Gmail address, currency, and the app password when the keychain is unavailable |
| `rates.json` | The latest exchange rates |

The text of every analysed email goes to Claude under your Claude account's data settings. The
default search can include emails that aren't promotions, such as a receipt or booking that mentions
a voucher; use `--query category:promotions` to leave those out.

The same session searches the web. Its prompt tells Claude to search for store, product and plan
names only, and to leave out your name, codes and other personal details.

Fetching exchange rates sends your main currency to frankfurter.dev.

Offer titles and conditions come from email senders. An agent reading `promo list` output reads
that text too, so keep your agent's permission prompts on.

## Development

```sh
uv sync
uv run pytest
uv tool install -e .   # the `promo` command runs this folder's code
```
