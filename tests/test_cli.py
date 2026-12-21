import json
from contextlib import contextmanager
from datetime import date

import pytest

from promo import claude, cli, extract, fx, gmail, schema, store
from promo.gmail import Email, Ref


@pytest.mark.parametrize(
    "command",
    [
        ["setup"],
        ["analyse"],
    ],
)
def test_commands_that_need_claude_code_say_how_to_get_it(command, monkeypatch, capsys):
    monkeypatch.setattr(claude.shutil, "which", lambda name: None)

    assert cli.main(command) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"{claude.CLAUDE_MISSING}\n"


@pytest.fixture
def offline(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_HOME", str(tmp_path))
    monkeypatch.setenv("PROMO_CURRENCY", "NZD")

    def unavailable(currency):
        raise fx.RatesError("Exchange rates are unavailable: offline")

    monkeypatch.setattr(fx, "fetch", unavailable)


def test_list_before_any_analysis_says_how_to_start(offline, capsys):
    assert cli.main(["list"]) == 0

    captured = capsys.readouterr()
    assert captured.out == "Run `promo analyse` to collect offers.\n"
    assert "Amounts stay in their own currencies." in captured.err


def test_list_json_stays_valid_when_rates_are_unavailable(offline, capsys):
    assert cli.main(["list", "--json"]) == 0

    result = json.loads(capsys.readouterr().out)
    assert result == {
        "today": date.today().isoformat(),
        "main_currency": "NZD",
        "rates_date": None,
        "analysed_at": None,
        "offers": [],
    }


def test_flag_filters_accept_commas_repeats_and_hyphens():
    args = cli.build_parser().parse_args(
        ["list", "--without", "members,annual-plan", "--without", "referral"]
    )

    assert args.without_flags == ["members", "annual_plan", "referral"]
    assert cli.build_parser().parse_args(["list"]).without_flags == []


def test_list_help_explains_every_flag():
    help_text = cli.flag_help()

    for name, description in schema.FLAGS.items():
        assert name in help_text
        assert description in help_text


@pytest.fixture
def mailbox(offline, monkeypatch):
    """
    Three promo emails, read one per batch, with Claude and Gmail replaced.
    """
    received = date.today().isoformat()
    refs = [Ref(id=name, uid=name, received=received) for name in ["a", "b", "c"]]

    class Mailbox:
        def find(self, query):
            return refs

        def fetch(self, batch):
            return [
                Email(
                    id=ref.id,
                    sender="Nike <news@nike.com>",
                    address="news@nike.com",
                    domain="nike.com",
                    subject="Sale",
                    received=ref.received,
                    text="Sale",
                )
                for ref in batch
            ]

    @contextmanager
    def connect(address, password):
        yield Mailbox()

    monkeypatch.setenv("PROMO_GMAIL_ADDRESS", "you@gmail.com")
    monkeypatch.setenv("PROMO_GMAIL_APP_PASSWORD", "abcdefghijklmnop")
    monkeypatch.setattr(claude.shutil, "which", lambda name: "/bin/claude")
    monkeypatch.setattr(gmail, "connect", connect)


def found(title: str, **fields) -> dict:
    return extract.clean_offer({"store": "Nike", "title": title, **fields})


def test_analyse_keeps_finished_batches_and_retries_only_the_failed_one(
    mailbox,
    monkeypatch,
    capsys,
):
    failing = {"b"}
    asked = []

    def extract_offers(emails, saved, today, currency):
        asked.append(emails[0].id)
        if emails[0].id in failing:
            raise claude.ClaudeError("Usage limit reached")
        return {email.id: [found(f"Deal {email.id}")] for email in emails}, []

    monkeypatch.setattr(extract, "extract_offers", extract_offers)
    monkeypatch.setattr(extract, "SESSION_CHARS", len("Sale"))

    assert cli.main(["analyse"]) == 1
    assert sorted(store.load()["read"]) == ["a", "c"]
    assert "Usage limit reached" in capsys.readouterr().err

    failing.clear()
    asked.clear()
    assert cli.main(["analyse"]) == 0
    assert asked == ["b"]
    assert len(store.load()["offers"]) == 3


def test_analyse_shows_claude_the_offers_saved_by_earlier_runs(mailbox, monkeypatch):
    seen = []

    def extract_offers(emails, saved, today, currency):
        seen.append([offer["title"] for offer in saved])
        if saved:
            return {emails[0].id: [found("Better deal")]}, saved
        return {emails[0].id: [found("Deal")]}, []

    monkeypatch.setattr(extract, "extract_offers", extract_offers)

    cli.main(["analyse"])
    cli.main(["analyse"])

    assert seen == [[], ["Deal"]]
    assert [offer["title"] for offer in store.load()["offers"]] == ["Better deal"]


def test_list_shows_competitions_unless_filtered_out(mailbox, monkeypatch, capsys):
    def extract_offers(emails, saved, today, currency):
        results = {
            "a": [found("Win a trip", flags={"competition": True})],
            "b": [found("25% off")],
            "c": [],
        }
        return results, []

    monkeypatch.setattr(extract, "extract_offers", extract_offers)
    cli.main(["analyse"])
    capsys.readouterr()

    cli.main(["list"])
    shown = capsys.readouterr()
    cli.main(["list", "--without", "competition"])
    filtered = capsys.readouterr()

    assert "25% off" in shown.out
    assert "Win a trip" in shown.out
    assert "25% off" in filtered.out
    assert "Win a trip" not in filtered.out
