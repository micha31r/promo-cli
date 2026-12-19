import shutil
import subprocess
import webbrowser
from datetime import date, datetime
from urllib.parse import quote

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import DataTable, Footer, Input, Static

from promo import store

TITLE_WIDTH = 48
CLIPBOARD_COMMANDS = [
    ["pbcopy"],
    ["wl-copy"],
    ["xclip", "-selection", "clipboard"],
]


class PromoApp(App):
    TITLE = "promo"
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    #summary {
        padding: 0 1;
    }
    #offers {
        height: 1fr;
    }
    #detail {
        height: 5;
        padding: 0 1;
        border-top: solid $primary;
    }
    """
    # The search box keeps focus so typing always searches; actions use keys that
    # don't type text.
    BINDINGS = [
        Binding("up", "move(-1)", show=False, priority=True),
        Binding("down", "move(1)", show=False, priority=True),
        Binding("pageup", "move(-10)", show=False, priority=True),
        Binding("pagedown", "move(10)", show=False, priority=True),
        Binding("enter", "copy_code", "Copy code", priority=True),
        Binding("ctrl+o", "open_email", "Open email", priority=True),
        Binding("ctrl+t", "toggle_sort", "Sort", priority=True),
        Binding("escape", "clear_or_quit", "Clear / quit", priority=True),
    ]

    def __init__(self, data: dict, today: date):
        super().__init__()
        self.account = data["account"]
        self.analysed_at = data["analysed_at"]
        self.today = today
        self.offers = store.active(data["offers"], today)
        self.sort_by_store = True
        self.shown = []

    def compose(self) -> ComposeResult:
        table = DataTable(id="offers", cursor_type="row", zebra_stripes=True)
        table.can_focus = False

        yield Static(id="summary", markup=False)
        yield Input(placeholder="Search offers, such as shoes or coffee", id="search")
        yield table
        yield Static(id="detail", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns("Store", "Offer", "Code", "Ends")
        self.show_offers()
        self.query_one(Input).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.show_offers()

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self.show_detail()

    def show_offers(self) -> None:
        query = self.query_one(Input).value
        matches = store.search(self.offers, query)

        rows = []
        if self.sort_by_store:
            for label, group in store.by_store(matches):
                rows += [(label if index == 0 else "", offer) for index, offer in enumerate(group)]
        else:
            rows = [(offer["store"], offer) for offer in sorted(matches, key=store.end_order)]

        table = self.query_one(DataTable)
        table.clear()
        for store_name, offer in rows:
            table.add_row(
                Text(store_name),
                Text(shorten(offer["title"], TITLE_WIDTH)),
                Text(offer["code"] or ""),
                Text(ends_label(offer, self.today)),
            )
        self.shown = [offer for _, offer in rows]

        self.show_summary(query, len(matches))
        self.show_detail()

    def show_summary(self, query: str, match_count: int) -> None:
        summary = self.query_one("#summary", Static)
        if not self.offers:
            summary.update("No active offers yet. Run `promo analyse` to read your promo emails.")
            return

        if query.strip():
            parts = [f"{match_count} of {len(self.offers)} offers match"]
        else:
            parts = [
                f"{len(self.offers)} active offers",
                f"{store.store_count(self.offers)} stores",
            ]
        if self.analysed_at:
            parts.append(f"analysed {time_ago(self.analysed_at, datetime.now())}")
        parts.append("by store" if self.sort_by_store else "by end date")
        summary.update(" · ".join(parts))

    def show_detail(self) -> None:
        detail = self.query_one("#detail", Static)
        offer = self.selected()
        if offer is None:
            detail.update("")
            return

        code = f"Code {offer['code']}" if offer["code"] else "No code needed"
        lines = [
            f"{offer['store']} · {offer['title']}",
            f"{code} · {dates_detail(offer, self.today)}",
            offer["conditions"] or "No conditions listed",
            f"From \"{offer['subject']}\" · {short_date(offer['received'])} · {offer['domain']}",
        ]
        detail.update("\n".join(lines))

    def selected(self) -> dict | None:
        row = self.query_one(DataTable).cursor_row
        if 0 <= row < len(self.shown):
            return self.shown[row]
        return None

    def action_move(self, delta: int) -> None:
        if not self.shown:
            return
        table = self.query_one(DataTable)
        row = max(0, min(len(self.shown) - 1, table.cursor_row + delta))
        table.move_cursor(row=row)

    def action_copy_code(self) -> None:
        offer = self.selected()
        if offer is None:
            return
        if not offer["code"]:
            self.notify("This offer doesn't need a code.")
            return

        self.copy(offer["code"])
        self.notify(f"Copied {offer['code']}")

    def copy(self, text: str) -> None:
        for command in CLIPBOARD_COMMANDS:
            if shutil.which(command[0]):
                subprocess.run(command, input=text, text=True, check=False)
                return
        self.copy_to_clipboard(text)

    def action_open_email(self) -> None:
        offer = self.selected()
        if offer is None:
            return
        webbrowser.open(gmail_link(self.account, offer["thread_id"]))
        self.notify("Opening the email in your browser.")

    def action_toggle_sort(self) -> None:
        self.sort_by_store = not self.sort_by_store
        self.show_offers()

    def action_clear_or_quit(self) -> None:
        search = self.query_one(Input)
        if search.value:
            search.value = ""
        else:
            self.exit()


def gmail_link(account: str | None, thread_id: str) -> str:
    user = quote(account, safe="@") if account else "0"
    return f"https://mail.google.com/mail/u/{user}/#all/{thread_id}"


def ends_label(offer: dict, today: date) -> str:
    if offer["starts"] and offer["starts"] > today.isoformat():
        return f"starts {short_date(offer['starts'])}"
    if not offer["expires"]:
        return "no end date"
    return f"{short_date(offer['expires'])} · {days_left(offer['expires'], today)}"


def dates_detail(offer: dict, today: date) -> str:
    parts = []
    if offer["starts"] and offer["starts"] > today.isoformat():
        parts.append(f"starts {short_date(offer['starts'])}")
    if offer["expires"]:
        parts.append(f"ends {short_date(offer['expires'])} ({days_left(offer['expires'], today)})")
    else:
        parts.append("no end date")
    return ", ".join(parts)


def days_left(expires: str, today: date) -> str:
    days = (date.fromisoformat(expires) - today).days
    if days <= 0:
        return "today"
    if days == 1:
        return "tomorrow"
    return f"{days} days"


def short_date(iso_date: str) -> str:
    day = date.fromisoformat(iso_date)
    return f"{day:%b} {day.day}"


def shorten(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    return text[: width - 1] + "…"


def time_ago(timestamp: str, now: datetime) -> str:
    minutes = (now - datetime.fromisoformat(timestamp)).total_seconds() / 60
    if minutes < 2:
        return "just now"
    if minutes < 90:
        return f"{round(minutes)} minutes ago"
    if minutes < 36 * 60:
        return f"{round(minutes / 60)} hours ago"
    return f"{round(minutes / (24 * 60))} days ago"
