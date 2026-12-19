import asyncio
from datetime import date

from textual.widgets import DataTable, Static

from promo import tui
from promo.tui import PromoApp

TODAY = date(2026, 12, 19)


def offer(**fields) -> dict:
    defaults = {
        "store": "Nike",
        "title": "25% off sitewide",
        "code": "SNOW25",
        "starts": None,
        "expires": "2026-12-24",
        "conditions": "Min $50",
        "tags": ["shoes", "footwear"],
        "domain": "nike.com",
        "email_id": "a1",
        "thread_id": "a1",
        "subject": "Holiday sale",
        "received": "2026-12-17",
    }
    return {**defaults, **fields}


DATA = {
    "account": "you@gmail.com",
    "analysed_at": "2026-12-19T08:00:00",
    "read": {},
    "offers": [
        offer(),
        offer(title="Free shipping [members]", code=None, expires=None),
        offer(
            store="Uniqlo",
            domain="uniqlo.com",
            title="$10 off $75",
            code="WINTER10",
            tags=["clothing"],
            expires="2027-01-02",
        ),
        offer(store="Old Navy", domain="oldnavy.com", expires="2026-12-01"),
    ],
}


def run(scenario):
    async def main():
        app = PromoApp(DATA, TODAY)
        async with app.run_test(size=(100, 30)) as pilot:
            await scenario(app, pilot)

    asyncio.run(main())


def table_rows(app) -> list[list[str]]:
    table = app.query_one(DataTable)
    return [[str(cell) for cell in table.get_row_at(index)] for index in range(table.row_count)]


def test_lists_active_offers_grouped_by_store():
    async def scenario(app, pilot):
        assert table_rows(app) == [
            ["Nike", "25% off sitewide", "SNOW25", "Dec 24 · 5 days"],
            ["", "Free shipping [members]", "", "no end date"],
            ["Uniqlo", "$10 off $75", "WINTER10", "Jan 2 · 14 days"],
        ]

    run(scenario)


def test_typing_filters_and_escape_clears():
    async def scenario(app, pilot):
        await pilot.press(*"clothing")
        assert [row[1] for row in table_rows(app)] == ["$10 off $75"]
        assert "1 of 3 offers match" in str(app.query_one("#summary", Static).render())

        await pilot.press("escape")
        assert len(table_rows(app)) == 3

    run(scenario)


def test_arrows_move_the_selection_and_update_the_detail():
    async def scenario(app, pilot):
        await pilot.press("down", "down")
        detail = str(app.query_one("#detail", Static).render())
        assert "Uniqlo · $10 off $75" in detail
        assert "Code WINTER10 · ends Jan 2 (14 days)" in detail

    run(scenario)


def test_enter_copies_the_code(monkeypatch):
    copied = []
    monkeypatch.setattr(PromoApp, "copy", lambda self, text: copied.append(text))

    async def scenario(app, pilot):
        await pilot.press("enter")
        assert copied == ["SNOW25"]

    run(scenario)


def test_sort_toggle_orders_by_end_date():
    async def scenario(app, pilot):
        await pilot.press("ctrl+t")
        assert [row[1] for row in table_rows(app)] == [
            "25% off sitewide",
            "$10 off $75",
            "Free shipping [members]",
        ]

    run(scenario)


def test_gmail_link_opens_the_thread_in_the_right_account():
    link = tui.gmail_link("you@gmail.com", "18c2f0a1")

    assert link == "https://mail.google.com/mail/u/you@gmail.com/#all/18c2f0a1"
