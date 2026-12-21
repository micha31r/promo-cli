import json
from dataclasses import replace
from datetime import date

from promo import extract, schema
from promo.gmail import Email

TODAY = date(2026, 12, 19)


def make_email(email_id: str, text: str = "25% off") -> Email:
    return Email(
        id=email_id,
        sender='Nike "Deals" <news@email.nike.com>',
        address="news@email.nike.com",
        domain="nike.com",
        subject="Holiday <sale>",
        received="2026-12-17",
        text=text,
    )


def raw_offer(**fields) -> dict:
    defaults = {
        "store": " Nike ",
        "title": "25% off sitewide",
        "code": "SNOW25",
        "price": None,
        "percent_off": {"min": 25, "max": 25},
        "amount_off": None,
        "credit": None,
        "min_spend": None,
        "currency": None,
        "starts": None,
        "expires": "2026-12-24",
        "conditions": "",
        "excludes": " Jordan ",
        "flags": {name: False for name in schema.FLAGS},
        "tags": ["Shoes", " Footwear ", ""],
        "comparison": None,
        "sources": [],
        "replaces": [],
    }
    return {**defaults, **fields}


def test_email_lines_have_the_headers_and_wrap_long_lines():
    lines = extract.email_lines(make_email("a1", text="Short line\n" + "word " * 300))

    assert lines[:6] == [
        "Email a1",
        'From: Nike "Deals" <news@email.nike.com>',
        "Received: 2026-12-17",
        "Subject: Holiday <sale>",
        "",
        "Short line",
    ]
    assert max(len(line) for line in lines) <= extract.LINE_CHARS
    assert " ".join(lines[6:]).split() == ["word"] * 300


def test_clean_offer_normalizes_fields():
    raw = raw_offer(
        code="  ",
        price={
            "now": 0.99,
            "usual": 8.99,
            "recurring_period": "month",
            "periods_at_offer_price": 4,
        },
        percent_off=None,
        amount_off={"min": None, "max": 10},
        credit=20,
        min_spend=75,
        currency="usd",
        expires="Dec 24",
        starts="2026-02-30",
        flags={"free_shipping": True, "members": "yes"},
        comparison=" Saves $32. ",
        sources=["javascript:alert(1)", "https://nike.com/plans"],
    )

    cleaned = extract.clean_offer(raw)

    assert cleaned == {
        "store": "Nike",
        "title": "25% off sitewide",
        "code": None,
        "price": {
            "now": 0.99,
            "usual": 8.99,
            "recurring_period": "month",
            "periods_at_offer_price": 4,
        },
        "percent_off": None,
        "amount_off": {"min": None, "max": 10},
        "credit": 20,
        "min_spend": 75,
        "currency": "USD",
        "starts": None,
        "expires": None,
        "conditions": "",
        "excludes": "Jordan",
        "flags": {name: name == "free_shipping" for name in schema.FLAGS},
        "tags": ["shoes", "footwear"],
        "comparison": "Saves $32.",
        "sources": ["https://nike.com/plans"],
    }


def test_clean_offer_drops_impossible_numbers_and_currencies():
    raw = raw_offer(
        percent_off={"min": 10, "max": 150},
        amount_off={"min": 0, "max": 0},
        min_spend=True,
        currency="dollars",
    )

    cleaned = extract.clean_offer(raw)

    assert cleaned["percent_off"] is None
    assert cleaned["amount_off"] is None
    assert cleaned["min_spend"] is None
    assert cleaned["currency"] is None


def test_range_or_none_reads_a_zero_start_as_open_and_swaps_reversed_ranges():
    assert extract.range_or_none({"min": 0, "max": 50}) == {"min": None, "max": 50}
    assert extract.range_or_none({"min": 50, "max": 30}) == {"min": 30, "max": 50}


def test_range_or_none_keeps_open_and_flat_ranges():
    assert extract.range_or_none({"min": None, "max": 60}, limit=100) == {"min": None, "max": 60}
    assert extract.range_or_none({"min": 30, "max": 50}) == {"min": 30, "max": 50}
    assert extract.range_or_none({"min": -5, "max": 50}) == {"min": None, "max": 50}
    assert extract.range_or_none({"min": 10, "max": None}) is None
    assert extract.range_or_none(25) is None


def test_price_or_none_drops_a_usual_price_that_shows_no_saving():
    price = {
        "now": 108,
        "usual": 108,
        "recurring_period": "fortnight",
        "periods_at_offer_price": 0,
    }

    assert extract.price_or_none(price) == {
        "now": 108,
        "usual": None,
        "recurring_period": None,
        "periods_at_offer_price": None,
    }
    assert extract.price_or_none({"now": None, "usual": 50}) is None
    assert extract.price_or_none(None) is None


def sent_by(address: str, email_id: str, received: str = "2026-12-17") -> Email:
    domain = address.partition("@")[2]
    return replace(
        make_email(email_id, text="x" * 10),
        address=address,
        domain=domain,
        received=received,
    )


def test_sessions_keep_each_sender_whole_and_share_room():
    emails = [
        sent_by("noreply@audible.com", "a1"),
        sent_by("news@ikea.com", "i1"),
        sent_by("noreply@audible.com", "a2"),
        sent_by("deals@audible.com", "a3"),
        sent_by("shop@divoom.com", "d1"),
    ]

    rounds = extract.plan_sessions(emails, size=30)

    assert len(rounds) == 1
    assert sorted(sorted(email.id for email in session) for session in rounds[0]) == [
        ["a1", "a2", "a3"],
        ["d1", "i1"],
    ]


def test_a_sender_too_large_for_one_session_runs_newest_first_over_several_rounds():
    emails = [
        sent_by("news@ikea.com", "old", received="2026-12-01"),
        sent_by("news@ikea.com", "new", received="2026-12-17"),
        sent_by("news@ikea.com", "mid", received="2026-12-10"),
        sent_by("hi@nike.com", "nike"),
    ]

    rounds = extract.plan_sessions(emails, size=20)

    assert [[[email.id for email in session] for session in sessions] for sessions in rounds] == [
        [["new", "mid"], ["nike"]],
        [["old"]],
    ]


def saved_offer(title: str, sender: str = "news@email.nike.com") -> dict:
    return {
        **extract.clean_offer(raw_offer(title=title)),
        "sender": sender,
        "received": "2026-12-10",
    }


def fake_reply(monkeypatch, entries: list[dict], ended: list[str] = ()) -> list[dict]:
    calls = []

    def ask_for_lists(prompt, schema, tools, files):
        assert tools == ("Read", "Grep", "WebSearch", "Agent")
        calls.append({"prompt": prompt, "files": files})
        return {"emails": entries, "ended": list(ended)}

    monkeypatch.setattr(extract, "ask_for_lists", ask_for_lists)
    return calls


def test_email_files_keep_each_sender_together_newest_first(monkeypatch):
    monkeypatch.setattr(extract, "FILE_CHARS", 20)
    emails = [
        sent_by("news@ikea.com", "old", received="2026-12-01"),
        sent_by("hi@nike.com", "nike", received="2026-12-19"),
        sent_by("news@ikea.com", "new", received="2026-12-17"),
        sent_by("hi@adidas.com", "adidas", received="2026-12-18"),
        sent_by("news@ikea.com", "mid", received="2026-12-10"),
    ]

    files = extract.email_files(emails)

    index = json.loads(files.pop(extract.EMAILS_FILE))
    assert [(entry["id"], entry["file"]) for entry in index] == [
        ("nike", "emails/1.txt"),
        ("adidas", "emails/1.txt"),
        ("new", "emails/2.txt"),
        ("mid", "emails/2.txt"),
        ("old", "emails/3.txt"),
    ]
    assert sorted(files) == ["emails/1.txt", "emails/2.txt", "emails/3.txt"]
    for entry in index:
        assert f"Email {entry['id']}\n" in files[entry["file"]]


def test_the_session_gets_the_emails_and_saved_offers_as_files(monkeypatch):
    calls = fake_reply(monkeypatch, [])
    emails = [make_email("a1", text="Code {{currency}}")]

    extract.extract_offers(emails, [saved_offer("20% off sitewide")], TODAY, "NZD")

    prompt, files = calls[0]["prompt"], calls[0]["files"]
    assert "main currency is NZD" in prompt
    assert files[extract.INSTRUCTIONS_FILE] == prompt
    for name in [extract.EMAILS_FILE, f"{extract.EMAILS_FOLDER}/", extract.SAVED_OFFERS_FILE]:
        assert f"`{name}`" in prompt

    index = json.loads(files[extract.EMAILS_FILE])
    assert [(entry["id"], entry["file"]) for entry in index] == [("a1", "emails/1.txt")]
    assert "Code {{currency}}" in files["emails/1.txt"]
    saved = json.loads(files[extract.SAVED_OFFERS_FILE])
    assert [(offer["id"], offer["title"]) for offer in saved] == [("1", "20% off sitewide")]


def test_schema_defines_every_flag():
    offer = schema.BATCH_SCHEMA["properties"]["emails"]["items"]["properties"]["offers"]["items"]
    flags = offer["properties"]["flags"]["properties"]

    assert {name: flag["description"] for name, flag in flags.items()} == schema.FLAGS


def test_extract_offers_keeps_only_requested_ids(monkeypatch):
    entries = [
        {"id": "a1", "offers": [raw_offer()]},
        {"id": "zz", "offers": [raw_offer()]},
    ]
    fake_reply(monkeypatch, entries)

    results, removed = extract.extract_offers(
        [make_email("a1"), make_email("b2")],
        [],
        TODAY,
        "USD",
    )

    assert list(results) == ["a1"]
    assert results["a1"][0]["code"] == "SNOW25"
    assert removed == []


def test_an_offer_replaces_the_saved_offers_it_names(monkeypatch):
    older = saved_offer("20% off sitewide")
    other_address = saved_offer("20% off sitewide", sender="shop@nike.com")
    unrelated = saved_offer("$5 meals", sender="news@ikea.com")
    fake_reply(monkeypatch, [{"id": "a1", "offers": [raw_offer(replaces=["1", "2", "9"])]}])

    _, removed = extract.extract_offers(
        [make_email("a1")],
        [older, other_address, unrelated],
        TODAY,
        "USD",
    )

    assert removed == [older, other_address]


def test_saved_offers_that_have_ended_are_removed(monkeypatch):
    over = saved_offer("Summer sale")
    still_on = saved_offer("Free shipping")
    fake_reply(monkeypatch, [{"id": "a1", "offers": []}], ended=["1"])

    results, removed = extract.extract_offers([make_email("a1")], [over, still_on], TODAY, "USD")

    assert results == {"a1": []}
    assert removed == [over]
