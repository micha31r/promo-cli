# promo-cli

promo-cli finds the offers in your Gmail promotions that you can still use.

Claude Code reads your promo emails and records each offer: the store, code, discount, minimum
spend, end date and conditions. `promo list` then filters and sorts the valid offers in your
terminal, with amounts converted to your currency. promo-cli uses your Claude subscription instead
of additional API credits.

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
| `--batch N` | 100 | Emails Claude reads per call |
| `--days N` | 30 | How many days back to look |
| `--query Q` | `category:promotions` | Gmail search that finds promo emails |
| `--reset` | | Clears all saved emails and offers, then starts over |

Each run continues from where the last one stopped and reads the newest emails first. Progress is
saved after every batch, so you can stop with Ctrl-C or at your Claude usage limit and run
`promo analyse` again later. Emails stay unread in Gmail.

### `promo list`

```sh
promo list running shoes --spend 120
promo list --min-percent 40 --sort received
promo list --with free_shipping --without referral --json
```

Offers are grouped by store. Each group appears where its first offer falls in the sort order.

```
ASOS  asos.com
  Students: extra £15 off £100+   code STUDENT15
    Saves     ≈ NZD 35.89 on orders over NZD 239.27
    Ends      Dec 27, in 8 days
    Covers    everything in the store
    Needs     proof of status like a student ID
    Note      Students only, verify with UNiDAYS; order over £100
    Received  Dec 17
```

In a terminal, each row has its own color:

| Row | Shows | Color |
|---|---|---|
| Title | The deal in the email's own currency; links to the email | Bold |
| `code` | The code to enter at checkout | Yellow |
| Saves | The deal in your main currency, for offers in another currency | Green |
| Starts | When an offer that hasn't started yet begins | Cyan |
| Ends | The last day the offer works | Red within 2 days, yellow within 7 |
| Covers, Extras | What the offer includes, from its flags | Green |
| Needs | What you must do or have to use it, from its flags | Magenta |
| Note | Conditions and exclusions from the email | Plain |
| Received | When the email arrived | Gray |

| Option | What it does |
|---|---|
| `words` | Offers containing every word, in store, title, code, conditions, flags or tags |
| `--store NAME` | Store name or domain contains NAME |
| `--min-percent N` | At least N% off |
| `--min-amount N` | At least N off, in your main currency |
| `--spend N` | Usable on an order of N: no minimum spend, or one of N or less |
| `--ends-within DAYS` | Ends within DAYS days |
| `--with FLAG`, `--without FLAG` | Flag is true or false; repeat for more |
| `--sort KEY` | `store` (default), `ends`, `received`, `percent` or `amount`, ascending |
| `--desc` | Sorts descending |
| `--limit N` | At most N offers |
| `--json` | Prints every field as JSON, including a link to each email |

Offers missing the sort value, such as an offer with no end date, go last in either direction.

### Flags

Claude sets each flag, true or false, for every offer.

| Flag | True when the offer |
|---|---|
| `sitewide` | Applies to everything the store sells |
| `free_shipping` | Includes free shipping |
| `free_gift` | Includes a free gift or item |
| `rewards` | Earns points, credit or cashback instead of lowering the price |
| `multi_buy` | Needs more than one item, such as buy one get one |
| `new_customers` | Is only for a first order or a new account |
| `members` | Needs a membership, a loyalty account or signing in |
| `subscription` | Applies to a recurring plan or subscription |
| `annual_plan` | Needs a yearly plan or commitment |
| `referral` | Needs someone's referral link or code |
| `verification` | Needs proof of status, such as student, teacher, military or healthcare |
| `payment_method` | Needs a specific card, bank or payment method |
| `trade_in` | Needs trading in an item |
| `in_store` | Is redeemable only in a physical store |
| `app` | Is redeemable only in the store's app |

## How it works

1. promo-cli opens Gmail's All Mail over IMAP, read-only, and searches
   `(category:promotions) newer_than:30d`.
2. Each email becomes plain text: the start of the email plus later fine-print lines about dates,
   codes and prices.
3. Batches go to `claude -p` on Sonnet with a fixed prompt and a JSON schema. The session runs
   without tools, MCP servers, skills or settings, so a crafted email can at most add a wrong
   offer. promo-cli removes `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` from the session's
   environment to keep it on your subscription.
4. Claude records each offer's discount, minimum spend and their currency as the email states
   them. A bare `$` counts as your main currency unless the email points to another one.
5. promo-cli saves the offers with these rules:

| Rule | Reason |
|---|---|
| Offers past their end date are deleted | They can't be used |
| Offers without an end date are labelled "no end date" | Many promos leave it out |
| Each store keeps the newest copy of an offer, matched by code or title | Stores resend offers |
| Offers are grouped by sender domain, such as `nike.com` | Batches can name a store differently |

`promo list` converts amounts to your main currency with the latest daily rates from
[Frankfurter](https://frankfurter.dev), fetched at most once an hour. When the rates are
unreachable, it uses the last saved rates, or shows amounts in their own currencies.

## Data and privacy

promo-cli keeps its data in `~/.promo/`: offers and read emails in `promos.json`, your Gmail
address and currency in `config.json`, and exchange rates in `rates.json`. Set `PROMO_HOME` to use
another folder. To start over, run `promo analyse --reset`.

The text of every analysed email goes to Claude under your Claude account's data settings.
Fetching exchange rates sends your main currency to frankfurter.dev.

Offer titles and conditions come from email senders. An agent reading `promo list` output reads
that text too, so keep your agent's permission prompts on.

## Development

```sh
uv sync
uv run pytest
uv tool install -e .   # the `promo` command runs this folder's code
```
