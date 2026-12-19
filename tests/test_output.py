from promo import output


def type_keys(keys: str) -> tuple[str, str]:
    remaining = list(keys)
    echoed = []

    password = output.read_masked(
        lambda: remaining.pop(0) if remaining else "",
        echoed.append,
    )
    return password, "".join(echoed)


def test_each_character_shows_as_a_star():
    assert type_keys("abcd efgh\n") == ("abcd efgh", "*********\n")


def test_backspace_removes_the_last_character_and_its_star():
    assert type_keys("abx\x7fc\n") == ("abc", "***\b \b*\n")


def test_backspace_on_an_empty_field_writes_nothing():
    assert type_keys("\x7fa\n") == ("a", "*\n")


def test_ctrl_u_clears_the_field():
    assert type_keys("ab\x15cd\n") == ("cd", "**\b \b\b \b**\n")


def test_arrow_keys_stay_out_of_the_password():
    assert type_keys("a\x1b[Db\x1bOC\n") == ("ab", "**\n")


def test_end_of_input_finishes_the_line():
    assert type_keys("abc") == ("abc", "***\n")
