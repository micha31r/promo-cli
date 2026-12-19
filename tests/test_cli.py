import json

import pytest

from promo import cli, extract, fx


@pytest.mark.parametrize(
    "command",
    [
        ["setup"],
        ["analyse"],
    ],
)
def test_commands_that_need_claude_code_say_how_to_get_it(command, monkeypatch, capsys):
    monkeypatch.setattr(extract.shutil, "which", lambda name: None)

    assert cli.main(command) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"{extract.CLAUDE_MISSING}\n"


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
        "main_currency": "NZD",
        "rates_date": None,
        "analysed_at": None,
        "offers": [],
    }
