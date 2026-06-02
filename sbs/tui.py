import webbrowser
from textual.app import App, ComposeResult
from textual.screen import Screen
from textual.widgets import (
    Header, TabbedContent, TabPane, DataTable, Static, Button,
)
from textual.containers import Horizontal
from textual.message import Message
from textual.worker import Worker, WorkerState
from textual import work
from textual.binding import Binding

from sbs.api import (
    Config, fetch_bazaar, filter_items,
    compute_margin_flips, compute_rebound_flips,
    fetch_all_weekly_avgs, load_rebound_cache, save_rebound_cache,
    build_placeholder_rows,
)


MARGIN_COLUMNS = ["Item", "Margin %", "Sell Price", "Buy Price", "Buy Vol", "Sell Vol", "Link"]
REBOUND_COLUMNS = ["Item", "Rebound %", "Sell Price", "Weekly Avg", "Vol", "Link"]


class ReboundProgress(Message):
    def __init__(self, current: int, total: int) -> None:
        super().__init__()
        self.current = current
        self.total = total


class SBSScreen(Screen):
    BINDINGS = [
        Binding("r", "refresh", "Refresh"),
        Binding("ctrl+q", "quit", "Quit"),
        Binding("tab", "focus_next", "Focus Next", show=False),
        Binding("shift+tab", "focus_previous", "Focus Prev", show=False),
    ]

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
        self.filter_mode = "all"
        self.products: dict = {}
        self.filtered_items: dict = {}
        self.rebound_avgs: dict | None = None
        self.rebound_stale = True

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="action-bar"):
            yield Button("R) Refresh Rebound", id="refresh-btn", variant="primary")
        with TabbedContent(id="filter-tabs", initial="all"):
            with TabPane("All Items", id="all"):
                yield Static("")
            with TabPane("Enchantments", id="enchantments"):
                yield Static("")
            with TabPane("Shards", id="shards"):
                yield Static("")
        with TabbedContent(id="main-tabs", initial="margin"):
            with TabPane("Margin", id="margin"):
                yield DataTable(id="margin-table")
            with TabPane("Rebound", id="rebound"):
                yield Static(id="rebound-warning", classes="hidden")
                yield DataTable(id="rebound-table")
        yield Static(id="status-bar")

    def on_mount(self) -> None:
        margin_table = self.query_one("#margin-table", DataTable)
        margin_table.add_columns(*MARGIN_COLUMNS)
        margin_table.cursor_type = "row"

        rebound_table = self.query_one("#rebound-table", DataTable)
        rebound_table.add_columns(*REBOUND_COLUMNS)
        rebound_table.cursor_type = "row"

        self.load_initial_data()

    def load_initial_data(self) -> None:
        status = self.query_one("#status-bar", Static)
        status.update("Fetching bazaar data...")

        try:
            self.products = fetch_bazaar(self.config)
            self.apply_filter()
            self.populate_margin_tab()

            cached = load_rebound_cache(self.config)
            if cached is not None:
                self.rebound_avgs = cached
                self.rebound_stale = False
                self.populate_rebound_tab()
            else:
                self.rebound_stale = True
                self.populate_rebound_placeholders()
                warning = self.query_one("#rebound-warning", Static)
                warning.remove_class("hidden")
                warning.update("⚠ Rebound data outdated — press R to refresh")

            status.update(
                f"Ready  |  min_price={self.config.min_price:,}  "
                f"min_vol={self.config.min_vol:,}  "
                f"margin≥{self.config.min_margin*100:.0f}%  "
                f"rebound≥{self.config.min_rebound*100:.0f}%"
            )
        except Exception as e:
            status.update(f"Error: {e}")

    def apply_filter(self) -> None:
        self.filtered_items = filter_items(
            self.products, self.filter_mode, self.config
        )

    def populate_margin_tab(self) -> None:
        table = self.query_one("#margin-table", DataTable)
        table.clear()
        flips = compute_margin_flips(self.filtered_items, self.config)
        if not flips:
            table.add_row("No margin flips found", "", "", "", "", "", "")
            return
        for f in flips:
            table.add_row(
                f["name"],
                f"{f['pct']:.1f}%",
                f"{f['buy_price']:,.0f}",
                f"{f['sell_price']:,.0f}",
                f"{f['buy_vol']:,}",
                f"{f['sell_vol']:,}",
                f["link"],
            )

    def populate_rebound_tab(self) -> None:
        table = self.query_one("#rebound-table", DataTable)
        table.clear()
        if self.rebound_avgs is None:
            self.populate_rebound_placeholders()
            return
        flips = compute_rebound_flips(
            self.filtered_items, self.rebound_avgs, self.config
        )
        if not flips:
            table.add_row("No rebound flips found", "", "", "", "", "")
            return
        for f in flips:
            table.add_row(
                f["name"],
                f"{f['pct']:.1f}%",
                f"{f['buy_price']:,.0f}" if f['buy_price'] else "—",
                f"{f['week_avg']:,.1f}" if f['week_avg'] else "—",
                f"{f['buy_vol']:,}",
                f["link"],
            )

    def populate_rebound_placeholders(self) -> None:
        table = self.query_one("#rebound-table", DataTable)
        table.clear()
        rows = build_placeholder_rows(self.filtered_items)
        if not rows:
            table.add_row("No items match filters", "", "", "", "", "")
            return
        for r in rows:
            table.add_row(
                r["name"],
                "—",
                "—",
                "—",
                f"{r['buy_vol']:,}",
                "—",
            )

    def on_tabbed_content_tab_activated(
        self, event: TabbedContent.TabActivated
    ) -> None:
        if not self.products:
            return
        if event.tabbed_content.id == "filter-tabs":
            self.filter_mode = event.pane.id
            self.apply_filter()
            self.populate_margin_tab()
            if self.rebound_stale:
                self.populate_rebound_placeholders()
            else:
                self.populate_rebound_tab()
        elif (event.tabbed_content.id == "main-tabs"
              and event.pane.id == "rebound"):
            self.check_rebound_warning()

    def check_rebound_warning(self) -> None:
        warning = self.query_one("#rebound-warning", Static)
        if self.rebound_stale:
            warning.remove_class("hidden")
        else:
            warning.add_class("hidden")

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        table = event.data_table
        row_key = event.row_key
        row = table.get_row(row_key)
        link = row[-1]
        if link and link != "—" and link != "":
            webbrowser.open(link)

    def action_refresh(self) -> None:
        self.start_rebound_refresh()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "refresh-btn":
            self.start_rebound_refresh()

    def start_rebound_refresh(self) -> None:
        if not self.filtered_items:
            self.query_one("#status-bar", Static).update("No items to scan")
            return
        self.fetch_rebound_data()

    @work(thread=True, exclusive=True)
    def fetch_rebound_data(self) -> dict:
        product_ids = [
            data["product_id"] for data in self.filtered_items.values()
        ]
        progress_callback = lambda c, t: self.post_message(
            ReboundProgress(c, t)
        )
        return fetch_all_weekly_avgs(
            product_ids, self.config, progress_callback
        )

    def on_rebound_progress(self, event: ReboundProgress) -> None:
        status = self.query_one("#status-bar", Static)
        status.update(
            f"Fetching rebound data... {event.current}/{event.total} items"
        )

    def on_worker_state_changed(self, event: Worker.StateChanged) -> None:
        if event.worker.name != "fetch_rebound_data":
            return
        if event.state == WorkerState.SUCCESS:
            result = event.worker.result
            if result:
                save_rebound_cache(result)
                self.rebound_avgs = result
                self.rebound_stale = False
                self.populate_rebound_tab()
                warning = self.query_one("#rebound-warning", Static)
                warning.add_class("hidden")
            self.query_one("#status-bar", Static).update(
                f"Rebound data refreshed ({len(result) if result else 0} items)"
            )
        elif event.state == WorkerState.ERROR:
            self.query_one("#status-bar", Static).update(
                "Rebound fetch failed — check connection"
            )


class SBSApp(App):
    TITLE = "sbs — SkyBlock Bazaar Scanner"

    CSS = """
    Screen {
        background: $surface;
    }

    #action-bar {
        height: 1;
        padding: 0 1;
        background: $panel;
        align: center middle;
    }

    #action-bar Button {
        margin: 0 1;
    }

    #filter-tabs {
        height: 3;
    }

    #main-tabs {
        height: 1fr;
    }

    DataTable {
        height: 1fr;
    }

    #rebound-warning {
        height: 1;
        background: $boost;
        color: $text;
        padding: 0 1;
        text-align: center;
        text-style: bold;
    }

    #rebound-warning.hidden {
        display: none;
    }

    #status-bar {
        height: 1;
        dock: bottom;
        background: $panel;
        color: $text;
        padding: 0 1;
    }
    """

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config

    def on_mount(self) -> None:
        self.push_screen(SBSScreen(self.config))
