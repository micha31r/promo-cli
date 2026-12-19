# promo

Find the offers in your Gmail promotions that you can still use.

`promo analyse` has Claude Code read your promo emails and pull out each offer's store, code and
end date. `promo ui` lets you search the offers that haven't expired. Claude runs through your
Claude Code login, so analysing uses your Claude subscription, not API credits.

## Install

You need macOS or Linux, [Claude Code](https://claude.com/claude-code) installed and logged in,
and a Gmail account with 2-Step Verification turned on. Then run:

```sh
curl -fsSL https://raw.githubusercontent.com/micha31r/promo-cli/main/install.sh | sh
```

The [install script](install.sh):

1. Checks that Claude Code is installed.
2. Installs [uv](https://docs.astral.sh/uv/) if you don't have it. uv installs promo and the
   Python it runs on.
3. Installs the `promo` command.
4. Starts `promo setup`, described below.

Run the same command again to update promo. To remove it, run `uv tool uninstall promo-cli`.

To install by hand instead, with uv already installed:

```sh
uv tool install https://github.com/micha31r/promo-cli/archive/refs/heads/main.zip
promo setup
```

If a new terminal can't find `promo`, run `uv tool update-shell` and open another terminal.

## Setup

`promo setup` walks through three steps:

1. It checks that Claude Code is installed and logged in.
2. It connects Gmail with an app password, a password only promo uses. It opens Google's app
   password page for you, tests the password against Gmail, and saves it in your system keychain
   (Keychain on macOS) once Gmail accepts it. Google needs 2-Step Verification on to create an
   app password.
3. It offers to read your promo emails right away.

Run `promo setup` again to check the connection or switch to another Gmail account.

The app password can read and send all of your email. To disconnect promo, revoke the password
at https://myaccount.google.com/apppasswords.

On a machine without a keychain, set the login in your shell profile instead. These variables
take priority over the saved login:

```sh
export PROMO_GMAIL_ADDRESS="you@gmail.com"
export PROMO_GMAIL_APP_PASSWORD="abcd efgh ijkl mnop"
```

## Usage

```sh
promo setup                            # connect Claude Code and Gmail
promo analyse                          # read new promo emails and save their offers
promo ui                               # browse and search your active offers
promo ask "running shoes under $100"   # ask Claude which offers help
```

### `promo analyse`

| Option | Default | What it does |
|---|---|---|
| `--batch N` | 100 | Emails Claude reads in one call |
| `--days N` | 30 | How many days back to look |
| `--query Q` | `category:promotions` | Gmail search that finds promo emails |
| `--reset` | | Forget every email and offer saved so far and start over |

Each run picks up where the last one stopped and keeps reading, newest emails first, until every
promo email in the window is read. Progress is saved after each batch, so Ctrl-C or reaching your
Claude usage limit loses nothing: run `promo analyse` again to continue. If Claude leaves an email
out of its reply, that email is read again on the next run. Your emails stay unread in Gmail.

`analyze` works as well.

### `promo ui`

| Key | What it does |
|---|---|
| Typing | Searches store, offer, code, conditions and tags |
| ↑ ↓, Page Up, Page Down | Moves the selection |
| Enter | Copies the selected offer's code |
| Ctrl+O | Opens the original email in Gmail |
| Ctrl+T | Switches between grouping by store and sorting by end date |
| Esc | Clears the search, or quits when the search is empty |

Tags are words Claude adds to each offer, so searching `shoes` also finds offers that only say
"footwear".

## How it works

1. promo connects to Gmail over IMAP, opens All Mail read-only and runs the Gmail search
   `(category:promotions) newer_than:30d`.
2. Each email is reduced to its sender, subject, date and plain text. The text keeps the start of
   the email plus later fine-print lines about dates, codes and prices.
3. Batches go to `claude -p` on Sonnet with a fixed prompt and a JSON schema. That session has no
   tools, MCP servers, skills or settings, because email text is untrusted: the worst a crafted
   email can do is add a wrong offer. `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` are removed
   from its environment so it always uses your subscription.
4. The offers are saved with these rules:

| Rule | Reason |
|---|---|
| Offers past their end date are deleted | Only usable offers matter |
| Offers with no end date stay, labelled "no end date" | Many promos never state one |
| Each store keeps only the newest copy of an offer | Stores resend the same offer |
| Offers are grouped by sender domain, such as `nike.com` | Batches can name a store differently |

Two offers from one store count as the same offer when they share a code, or, without a code,
the same title.

## Data and privacy

Offers and the list of read emails are saved in `~/.promo/promos.json`, and your Gmail address in
`~/.promo/config.json`. The app password is only in your system keychain, under `promo-cli`. Set
`PROMO_HOME` to keep the files somewhere else. Run `promo analyse --reset`, or delete
`promos.json`, to start over.

The text of every analysed email is sent to Claude under your Claude account's data settings.

## Development

```sh
uv sync
uv run pytest
uv tool install -e .   # a `promo` command that runs this folder's code
```
