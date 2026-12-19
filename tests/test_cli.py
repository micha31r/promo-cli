import pytest

from promo import cli, extract


@pytest.mark.parametrize(
    "command",
    [
        ["setup"],
        ["analyse"],
        ["ask", "anything for shoes?"],
    ],
)
def test_commands_that_need_claude_code_say_how_to_get_it(command, monkeypatch, capsys):
    monkeypatch.setattr(extract.shutil, "which", lambda name: None)

    assert cli.main(command) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"{extract.CLAUDE_MISSING}\n"
