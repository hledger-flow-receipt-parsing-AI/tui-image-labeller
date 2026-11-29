"""The tag backlog screen: receipts and bank transactions, one per line.
Nothing else is on the screen but the column names above the list and one
line of keys below it.

Keys: ↑/↓ move (PgUp/PgDn, Home/End); e puts the line in an event (a window
with the events, a new one first to make) or, when it is in one, takes it
out; t opens the tags (new, or one of the list: Enter puts it on the line or
takes it off, Alt+←/→ sorts the list by name or by use, Delete deletes a
tag); f marks the line followable or not; Enter opens the photo of the
line's receipt, Esc closes it; Ctrl+F searches the selected column in a bar
above the list (Enter goes back to the list, Esc or one more Backspace on
an empty bar ends the search); Alt+←/→ select a column, Shift+←/→ make it
narrower or wider (remembered); q quits.

A line is: date, event | bookkeeping category | tags, amount, an eye when
followable, a receipt when there is a photo, description.  The event column
draws each event as a bar over its days, with its name; a line that is in
the event has a twig to the bar.

The state is hledger_core.tag_backlog.TagBacklogSession; this module only
draws it and turns keys into its calls.
"""

from __future__ import annotations

import json
import os
from datetime import date
from typing import Any, Callable

import urwid
from hledger_core.tag_backlog import (
    BY_NAME,
    BY_USE,
    COLUMN_AMOUNT,
    COLUMN_CATEGORY,
    COLUMN_DATE,
    COLUMN_DESCRIPTION,
    COLUMN_EVENT,
    COLUMN_TAGS,
    COLUMNS,
    TAG_ORDERS,
    BacklogItem,
    TagBacklogSession,
)
from hledger_core.tagging import TagDefinition, normalize_tag
from typeguard import typechecked

from tui_labeller.tuis.urwid.question_app.palette import setup_palette

PALETTE: list[tuple[str, str, str]] = [
    ("header", "dark cyan", "black"),
    ("column", "black", "dark cyan"),
    ("legend", "yellow", "black"),
    ("line", "light gray", "black"),
    ("cursor", "black", "light cyan"),
    ("ok", "light green", "black"),
    ("problem", "light red", "black"),
    ("picker", "white", "dark blue"),
    ("picker_cursor", "black", "light cyan"),
    ("search", "white", "dark gray"),
]
# Kept short: it has to fit a terminal 120 columns wide.
LEGEND = (
    "e event  t tag  f follow  c category  r edit  Enter photo  Ctrl+F"
    " search  Alt+←/→ column  Shift+←/→ width  q quit"
)
SEARCH_LEGEND = (
    "Type to search (* for anything)  Alt+←/→ column  ↑/↓ to what is found"
    "  Esc end the search"
)
RECEIPT_LEGEND = "Esc closes the receipt"
CSV = "🏦"
EYE = "👁"
RECEIPT = "🧾"
ICON_WIDTH = 3  # an icon and the room after it
PAGE = 10
# How often an open receipt window gets its events handled (moved,
# resized, closed) while the list has the keyboard.
PUMP_SECONDS = 0.2
# How often the screen asks whether the list was read again.
POLL_SECONDS = 0.25
# The list read again (None: as it is), nothing more to come, a message.
Update = tuple[list[BacklogItem] | None, bool, str]
Background = Callable[[], Update | None]
# urwid's colour names as terminal codes (text; 10 more: background).
COLOUR_CODES = {
    "black": 30,
    "dark red": 31,
    "dark green": 32,
    "brown": 33,
    "dark blue": 34,
    "dark magenta": 35,
    "dark cyan": 36,
    "light gray": 37,
    "dark gray": 90,
    "light red": 91,
    "light green": 92,
    "yellow": 93,
    "light blue": 94,
    "light magenta": 95,
    "light cyan": 96,
    "white": 97,
}
# Shows the receipt of an item: (shown, message for the status line).
ShowReceipt = Callable[[BacklogItem], tuple[bool, str]]
# Handles the receipt window's events; False once it is closed.
Pump = Callable[[], bool]
# The columns Shift+←/→ make narrower and wider, and how wide at first.
DEFAULT_WIDTHS = {COLUMN_EVENT: 16, COLUMN_CATEGORY: 24, COLUMN_TAGS: 20}
MIN_WIDTH = 4
MAX_WIDTH = 60
SEPARATOR = "| "
TAG_ORDER_ICONS = {BY_NAME: "⇅ A–Z", BY_USE: "⇅ most used"}
NEW = "\x00new"  # the value of the "+ New ..." row of a picker
# The rows that ask how far another category goes for a bank row.
ONE_LINE = "\x00one"
WHOLE_RULE = "\x00rule"
# The rows of an event's own menu.
EDIT = "\x00edit"
DELETE = "\x00delete"
# What opens that menu: a terminal cannot tell Shift+Enter from Enter, so
# → (as for any submenu) and Alt+Enter do it; "shift enter" for a terminal
# that does say so.
EVENT_MENU_KEYS = ("right", "meta enter", "shift enter")
# An event as its bar is drawn: name, label, first day, last day, lane.
Bar = tuple[str, str, date, date, int]

# The functions that make a line are called for every line of the list
# (thousands, at each key of a search): no type checks at run time there.


def fit(*, text: str, width: int) -> str:
    """*text* in *width* columns (cut with "…")."""
    if width <= 0:
        return ""
    if len(text) > width:
        text = text[: width - 1] + "…"
    return f"{text:<{width}}"


def icon_cell(*, icon: str) -> str:
    """*icon* (or nothing) in a cell ICON_WIDTH wide."""
    return icon + " " * (ICON_WIDTH - urwid.calc_width(icon, 0, len(icon)))


# (from a bank CSV, followable, has a receipt photo) -> the three icons.
ICONS = {
    (row, eye, receipt): (
        icon_cell(icon=CSV if row else "")
        + icon_cell(icon=EYE if eye else "")
        + icon_cell(icon=RECEIPT if receipt else "")
    )
    for row in (False, True)
    for eye in (False, True)
    for receipt in (False, True)
}


@typechecked
def lanes_of(*, events: list[TagDefinition]) -> dict[str, int]:
    """The bar of each event (by name) gets a lane: events whose days overlap
    stand beside each other."""
    last_day: list[date] = []
    lanes: dict[str, int] = {}
    for event in sorted(events, key=lambda d: (d.start, d.end, d.name)):
        for lane, day in enumerate(last_day):
            if day < event.start:
                break
        else:
            lane = len(last_day)
            last_day.append(event.end)
        last_day[lane] = event.end
        lanes[event.name] = lane
    return lanes


@typechecked
def bars_of(*, events: list[TagDefinition]) -> list[Bar]:
    """The events as their bars are drawn, the first lane first."""
    lanes = lanes_of(events=events)
    return sorted(
        ((d.name, d.label, d.start, d.end, lanes[d.name]) for d in events),
        key=lambda bar: (bar[4], bar[2]),
    )


def event_cell(
    *,
    item: BacklogItem,
    before: BacklogItem | None,
    after: BacklogItem | None,
    bars: list[Bar],
) -> str:
    """The event column of *item*'s line: per lane the piece of the bar of
    the event whose days hold the item's day (┐ on its first line, ┘ on its
    last: *before* and *after* are the lines around it), a twig (─) when
    the item is in the event, then the names.  An item in an event outside
    its days has a twig and the name, no bar."""
    day = item.day
    pieces: list[str] = []
    names = []
    for name, label, start, end, lane in bars:
        covered = start <= day <= end
        inside = name in item.tags
        if not covered and not inside:
            continue
        names.append(label)
        while len(pieces) <= lane:
            pieces.append("  ")
        if covered:
            first = before is None or not start <= before.day <= end
            last = after is None or not start <= after.day <= end
            if first == last:
                bar = "┤" if inside else "│"
            else:
                bar = "┐" if first else "┘"
            pieces[lane] = ("─" if inside else " ") + bar
        elif pieces[lane] == "  ":
            pieces[lane] = "─╴"
    if not names:
        return ""
    lanes = max(bar[4] for bar in bars) + 1
    pieces += ["  "] * (lanes - len(pieces))
    return "".join(pieces) + " " + "+".join(names)


def segments(
    *,
    day: str,
    event: str | None,
    category: str,
    tags: str,
    amount: str,
    icons: str,
    description: str,
    widths: dict[str, int],
) -> list[tuple[str, str]]:
    """A line as (column, text) pieces ("" between the columns); no event
    column when *event* is None."""
    parts = [("", " "), (COLUMN_DATE, f"{day:<10}"), ("", " ")]
    if event is not None:
        parts += [
            (COLUMN_EVENT, fit(text=event, width=widths[COLUMN_EVENT])),
            ("", " " + SEPARATOR),
        ]
    parts += [
        (COLUMN_CATEGORY, fit(text=category, width=widths[COLUMN_CATEGORY])),
        ("", " " + SEPARATOR),
        (COLUMN_TAGS, fit(text=tags, width=widths[COLUMN_TAGS])),
        ("", " "),
        (COLUMN_AMOUNT, amount),
        ("", " " + icons),
        (COLUMN_DESCRIPTION, description),
    ]
    return parts


def item_line(
    *,
    item: BacklogItem,
    tags: list[str],
    event: str | None,
    widths: dict[str, int],
) -> str:
    """One line of the list: date, event | category | tags, amount, the
    eye (followable), the receipt (it has a photo), description."""
    return "".join(
        text
        for _column, text in segments(
            day=item.day.isoformat(),
            event=event,
            category=item.category,
            tags=", ".join(tags),
            amount=f"{item.amount:>10.2f} {item.currency:<4}",
            icons=ICONS[item.has_row, item.followable, item.has_receipt],
            description=item.title,
            widths=widths,
        )
    )


@typechecked
def header_markup(
    *, events: bool, widths: dict[str, int], selected: str
) -> list[tuple[str, str]]:
    """The column names above the list, the selected one marked."""
    return [
        ("column" if column == selected else "header", text)
        for column, text in segments(
            day="date",
            event="event" if events else None,
            category="category",
            tags="tags",
            amount=f"{'amount':>10} {'':<4}",
            icons=" " * (3 * ICON_WIDTH),
            description="description",
            widths=widths,
        )
    ]


@typechecked
def load_view(*, path: str | None) -> dict[str, Any]:
    """What the screen remembered (column widths, the selected column, the line
    it was on); nothing when there is no such file."""
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            view = json.load(handle)
    except (OSError, ValueError):
        return {}
    return view if isinstance(view, dict) else {}


@typechecked
def save_view(*, path: str | None, view: dict[str, Any]) -> None:
    if not path:
        return
    try:
        with open(path + ".writing", "w", encoding="utf-8") as handle:
            json.dump(view, handle, indent=2)
        os.replace(path + ".writing", path)
    except OSError:
        pass  # how the screen looked is not worth stopping for


@typechecked
def page_rows(*, canvas: Any) -> list[list[list[str]]]:
    """A drawn screen as rows of (colour codes, text): what the next start
    paints before the program is loaded."""
    colours = {
        name: f"{COLOUR_CODES[text]};{COLOUR_CODES[background] + 10}"
        for name, text, background in PALETTE
    }
    return [
        [
            [colours.get(attr, ""), part.decode("utf-8", "replace")]
            for attr, _charset, part in row
        ]
        for row in canvas.content()
    ]


class Line(urwid.Text):
    """A list line the ListBox can put its focus on."""

    _selectable = True

    def keypress(self, size: tuple[int, ...], key: str) -> str | None:
        return key


class ChoicePicker(urwid.WidgetWrap):
    """A window with a list: ↑/↓ choose, Enter takes, Esc cancels; other
    keys go to *on_key* with the row's value.  Its rows are (value, text);
    the value NEW is the row that makes a new one.

    With *typing*, the letters typed keep only the rows whose value holds
    them (as an autocomplete does; the NEW row stays and shows them);
    Backspace takes a letter back."""

    @typechecked
    def __init__(
        self,
        *,
        title: str,
        choices: list[tuple[str, str]],
        on_pick: Callable[[str], None],
        on_cancel: Callable[[], None],
        on_key: Callable[[str, str], None] | None = None,
        focus: int = 0,
        note: str = "",
        title_align: str = "center",
        height: int = 14,
        typing: bool = False,
        query: str = "",
        arm_keys: tuple[str, ...] = ("delete",),
    ) -> None:
        self.title = title
        self._choices = choices
        self._on_pick = on_pick
        self._on_cancel = on_cancel
        self._on_key = on_key
        self._note = note
        self._typing = typing
        self._arm_keys = arm_keys
        self.query = query
        self.armed = ""  # the row one more arming key deletes
        self.values: list[str] = []
        self.texts: list[str] = []
        self.walker = urwid.SimpleFocusListWalker([])
        self.note = urwid.Text(note)
        box = urwid.LineBox(
            urwid.Pile(
                [
                    urwid.BoxAdapter(
                        urwid.ListBox(self.walker),
                        max(1, min(height, len(choices))),
                    ),
                    self.note,
                ]
            ),
            title=title,
            title_align=title_align,
        )
        super().__init__(urwid.AttrMap(box, "picker"))
        self._show(focus=focus if not query else None)

    def _show(self, *, focus: int | None = None) -> None:
        """The rows the typed letters leave; the cursor on *focus*, else on the
        first row that is not NEW."""
        query = self.query.lower()
        shown = [
            (
                value,
                f'{text} "{self.query}"' if value == NEW and query else text,
            )
            for value, text in self._choices
            if value == NEW or query in value.lower()
        ]
        self.values = [value for value, _text in shown]
        self.texts = [text for _value, text in shown]
        self.walker[:] = [
            urwid.AttrMap(
                Line(text, wrap="clip"), "picker", focus_map="picker_cursor"
            )
            for text in self.texts
        ]
        if not shown:
            return
        if focus is None:
            others = [n for n, value in enumerate(self.values) if value != NEW]
            focus = others[0] if others else 0
        self.walker.set_focus(max(0, min(focus, len(shown) - 1)))

    @property
    def value(self) -> str:
        return self.values[self.walker.focus]

    def focus_on(self, *, value: str) -> None:
        if value in self.values:
            self.walker.set_focus(self.values.index(value))

    def arm(self, *, warning: str) -> None:
        """The row under the cursor is deleted by the same key once more; any
        other key calls it off."""
        self.armed = self.value
        self.note.set_text(("problem", warning))

    def keypress(self, size: tuple[int, ...], key: str) -> str | None:
        if key not in self._arm_keys and self.armed:
            self.armed = ""
            self.note.set_text(self._note)
        if key == "esc":
            self._on_cancel()
        elif key == "enter" and self.values:
            self._on_pick(self.value)
        elif key == "up":
            if self.walker.focus > 0:
                self.walker.set_focus(self.walker.focus - 1)
        elif key == "down":
            if self.walker.focus < len(self.values) - 1:
                self.walker.set_focus(self.walker.focus + 1)
        elif self._typing and key == "backspace":
            self.query = self.query[:-1]
            self._show()
        elif (
            self._typing
            and isinstance(key, str)
            and len(key) == 1
            and key.isprintable()
            and key != " "
        ):
            self.query += key
            self._show()
        elif self._on_key is not None and self.values:
            self._on_key(key, self.value)
        return None


class DefinitionForm(urwid.WidgetWrap):
    """A small form: Tab/↓ next field, Shift+Tab/↑ previous, Enter
    makes it (*on_submit* gets the values and answers an error, or ""),
    Esc cancels; Ctrl+↑/↓ and PgUp/PgDn go to *on_scroll*."""

    @typechecked
    def __init__(
        self,
        *,
        title: str,
        fields: list[tuple[str, str, str]],
        on_submit: Callable[[dict[str, str]], str],
        on_cancel: Callable[[], None],
        on_scroll: Callable[[int], None] | None = None,
        hint: str = "Enter make it  Esc cancel",
    ) -> None:
        self.ids = [field_id for field_id, _label, _value in fields]
        self.edits = {
            field_id: urwid.Edit(("picker", f"{label:<20}"), value)
            for field_id, label, value in fields
        }
        for edit in self.edits.values():
            edit.set_edit_pos(len(edit.edit_text))
        self._on_submit = on_submit
        self._on_cancel = on_cancel
        self._on_scroll = on_scroll
        self.error = urwid.Text(hint)
        self._hint = hint
        rows: list[Any] = [
            urwid.AttrMap(edit, "picker", focus_map="picker_cursor")
            for edit in self.edits.values()
        ]
        rows.append(self.error)
        self.pile = urwid.Pile(rows)
        self.pile.focus_position = 0
        super().__init__(
            urwid.AttrMap(urwid.LineBox(self.pile, title=title), "picker")
        )

    def values(self) -> dict[str, str]:
        return {
            field_id: edit.edit_text.strip()
            for field_id, edit in self.edits.items()
        }

    def keypress(self, size: tuple[int, ...], key: str) -> str | None:
        count = len(self.ids)
        scroll = {
            "ctrl up": -1,
            "ctrl down": 1,
            "page up": -PAGE,
            "page down": PAGE,
        }
        if key == "esc":
            self._on_cancel()
        elif key == "enter":
            problem = self._on_submit(self.values())
            if problem:
                self.error.set_text(("problem", problem))
        elif key in scroll:
            if self._on_scroll is not None:
                self._on_scroll(scroll[key])
        elif key in ("tab", "down"):
            self.pile.focus_position = (self.pile.focus_position + 1) % count
        elif key in ("shift tab", "up"):
            self.pile.focus_position = (self.pile.focus_position - 1) % count
        else:
            return super().keypress(size, key)
        return None


@typechecked
def parse_day(*, text: str, what: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as error:
        raise ValueError(
            f"{what}: a date like 2025-01-31, not {text!r}"
        ) from error


class TagBacklogApp:
    @typechecked
    def __init__(
        self,
        *,
        session: TagBacklogSession,
        note: str = "",
        screen: Any | None = None,
        on_exit: Callable[[], None] | None = None,
        show_receipt: ShowReceipt | None = None,
        pump: Pump | None = None,
        close_receipt: Callable[[], None] | None = None,
        view_path: str | None = None,
        notice: str = "",
        background: Background | None = None,
        page_path: str | None = None,
        edit_receipt: Callable[[BacklogItem], str] | None = None,
    ) -> None:
        self.session = session
        self._show_receipt_of = show_receipt
        self._pump = pump
        self._pumping = False
        self._close_receipt_window = close_receipt
        self.receipt_open = False
        self._on_exit = on_exit
        self._view_path = view_path
        self._page_path = page_path
        # While the list is read by another process: what it says in the
        # line of keys, and where the list read again comes from.
        self._notice = notice
        self._background = background
        self._polling = False
        self._edit_receipt_of = edit_receipt
        view = load_view(path=view_path)
        self.widths = dict(DEFAULT_WIDTHS)
        for column, width in (view.get("widths") or {}).items():
            if column in self.widths and isinstance(width, int):
                self.widths[column] = max(MIN_WIDTH, min(MAX_WIDTH, width))
        self.tag_order = view.get("tag_order")
        if self.tag_order not in TAG_ORDERS:
            self.tag_order = BY_NAME
        if view.get("column") in COLUMNS:
            session.set_search(column=view["column"])
        # The line the cursor was on; kept until the list holds it.
        self._wanted = view.get("item")
        if isinstance(self._wanted, str) and session.go_to_item(
            item_id=self._wanted
        ):
            self._wanted = None
        self.header = urwid.Text("", wrap="clip")
        self.search_edit = urwid.Edit("", "")
        self.search_row = urwid.AttrMap(self.search_edit, "search")
        self.searching = False  # the search bar has the keys
        self._quiet = False  # set_edit_text by the code, not the user
        urwid.connect_signal(self.search_edit, "postchange", self._search_typed)
        self.walker = urwid.SimpleFocusListWalker([])
        self.listbox = urwid.ListBox(self.walker)
        self.footer = urwid.Text(("legend", LEGEND), wrap="clip")
        self._message: tuple[str, str] | None = (
            ("problem", note) if note else None
        )
        # One line widget per item, made once (thousands of items), and
        # what it was drawn from (drawn again only when that changes).
        self._lines: dict[int, urwid.AttrMap] = {}
        self._drawn: dict[int, tuple] = {}
        self._bars: list[Bar] = []
        self._event_names: set[str] = set()
        # The line a window is about (shown as the cursor while the
        # window has the keys), the form under the list and the line the
        # list was scrolled to while it is open.
        self._target: BacklogItem | None = None
        self._form: DefinitionForm | None = None
        self._peek = 0
        self.frame = urwid.Frame(
            body=self.listbox, header=self.header, footer=self.footer
        )
        loop_kwargs = {} if screen is None else {"screen": screen}
        self.loop = urwid.MainLoop(
            self.frame,
            setup_palette() + PALETTE,
            input_filter=self._filter,
            unhandled_input=lambda key: None,
            handle_mouse=False,
            **loop_kwargs,
        )
        self._events_changed()
        self._rebuild_list()
        self._show_footer()

    # ---------------------------------------------------------- drawing
    def _events_changed(self) -> None:
        events = self.session.events
        self._bars = bars_of(events=events)
        self._event_names = {event.name for event in events}
        self._drawn.clear()

    def _line_of(self, item: BacklogItem) -> urwid.AttrMap:
        widget = self._lines.get(id(item))
        if widget is None:
            widget = urwid.AttrMap(
                Line("", wrap="clip"), "line", focus_map="cursor"
            )
            self._lines[id(item)] = widget
        return widget

    def _rebuild_list(self) -> None:
        """The lines of the items shown (another search)."""
        self.walker[:] = [self._line_of(item) for item in self.session.visible]
        self._redraw_all()

    def _redraw_all(self) -> None:
        for index in range(len(self.session.visible)):
            self._draw_line(index=index)
        self._show_current()

    def _draw_line(self, *, index: int) -> None:
        visible = self.session.visible
        item = visible[index]
        event = None
        if self._bars:
            event = event_cell(
                item=item,
                before=visible[index - 1] if index else None,
                after=visible[index + 1] if index + 1 < len(visible) else None,
                bars=self._bars,
            )
        tags = [tag for tag in item.tags if tag not in self._event_names]
        attr = "cursor" if item is self._target else "line"
        drawn_from = (
            tuple(tags),
            item.followable,
            item.category,
            event,
            # What an edited receipt, or the list read again, can change.
            item.day,
            item.amount,
            item.title,
            item.kind,
            tuple(self.widths.values()),
            attr,
        )
        if self._drawn.get(id(item)) == drawn_from:
            return
        self._drawn[id(item)] = drawn_from
        widget = self.walker[index]
        widget.base_widget.set_text(
            item_line(item=item, tags=tags, event=event, widths=self.widths)
        )
        widget.set_attr_map({None: attr})

    def _show_current(self) -> None:
        session = self.session
        self.header.set_text(
            header_markup(
                events=bool(self._bars),
                widths=self.widths,
                selected=session.search_column,
            )
        )
        if session.current is not None:
            self.listbox.set_focus(session.index)
            # The highlighted line in the middle: what comes before and after.
            self.listbox.set_focus_valign("middle")

    def _redraw_current(self) -> None:
        if self.session.current is not None:
            self._draw_line(index=self.session.index)
        self._show_current()

    def _layout(self) -> None:
        """The search bar above the column names while a search is on, the form
        under the list while an event is made."""
        session = self.session
        if self.searching or session.filtering:
            self.search_edit.set_caption(
                ("search", f"Search {session.search_column}: ")
            )
            self.frame.header = urwid.Pile([self.search_row, self.header])
        else:
            self.frame.header = self.header
        self.frame.footer = (
            self._form if self._form is not None else self.footer
        )
        if self._form is not None:
            self.frame.focus_position = "footer"
        elif self.searching:
            self.frame.focus_position = "header"
        else:
            self.frame.focus_position = "body"

    def _say(self, message: str, *, problem: bool = True) -> None:
        if message:
            self._message = ("problem" if problem else "ok", message)

    def _show_footer(self) -> None:
        if self._message is not None:
            self.footer.set_text(self._message)
        elif self.searching:
            self.footer.set_text(("legend", SEARCH_LEGEND))
        elif self.receipt_open:
            self.footer.set_text(("legend", RECEIPT_LEGEND))
        elif self._notice:
            self.footer.set_text(("legend", self._notice))
        else:
            self.footer.set_text(("legend", LEGEND))

    # ------------------------------------------------------------- keys
    def _filter(self, keys: list[Any], raw: list[int]) -> list[Any]:
        """Every key on its own, in order: a key that opens a window or the
        search bar sends the keys after it there (keys typed fast, or pasted,
        arrive together)."""
        for key in keys:
            self._dispatch(key)
        return []

    def _size(self) -> tuple[int, int]:
        size = getattr(self.loop, "screen_size", None)
        return tuple(size) if size else (120, 40)

    def _dispatch(self, key: Any) -> None:
        self._message = None
        if self.loop.widget is not self.frame:
            self.loop.widget.keypress(self._size(), key)  # a window
        elif self._form is not None:
            self.frame.keypress(self._size(), key)
        elif self.searching:
            self._search_key(key)
        else:
            self._handle(key)
        self._show_footer()

    def _handle(self, key: Any) -> None:
        """What *key* means on the list."""
        session = self.session
        steps = {
            "up": -1,
            "down": 1,
            "page up": -PAGE,
            "page down": PAGE,
            "home": -len(session.items),
            "end": len(session.items),
        }
        if key in steps:
            self._move(steps[key])
        elif key in ("e", "E"):
            self._event_key()
        elif key in ("t", "T"):
            self._open_tag_picker()
        elif key in ("f", "F"):
            if session.current is not None:
                self._say(session.toggle_followable(item=session.current))
                self._redraw_current()
        elif key in ("c", "C"):
            self._open_category_picker()
        elif key in ("r", "R"):
            self._edit_receipt()
        elif key == "enter":
            self._show_receipt()
        elif key == "ctrl f":
            self._open_search()
        elif key in ("meta left", "meta right"):
            self._select_column(step=-1 if key == "meta left" else 1)
        elif key in ("shift left", "shift right"):
            self._resize(step=-1 if key == "shift left" else 1)
        elif key == "esc":
            if self.receipt_open:
                self._close_receipt()
            elif session.filtering:
                self._end_search()
        elif key in ("q", "Q"):
            self._quit()

    def feed(self, key: str) -> None:
        """One key as the main loop would deliver it (tests)."""
        self._filter([key], [])

    def _move(self, step: int) -> None:
        self.session.move(step=step)
        self._show_current()

    # ---------------------------------------------------- the columns
    def _select_column(self, *, step: int) -> None:
        """Alt+←/→: the column searched and made wider or narrower."""
        session = self.session
        was_filtering = session.filtering
        session.next_column(
            step=step, skip=[] if self._bars else [COLUMN_EVENT]
        )
        if was_filtering:
            self._rebuild_list()
        else:
            self._show_current()
        self._layout()

    def _resize(self, *, step: int) -> None:
        """Shift+←/→: the line after the selected column moves."""
        column = self.session.search_column
        if column not in self.widths:
            reason = (
                "takes the room that is left"
                if column == COLUMN_DESCRIPTION
                else "has a fixed width"
            )
            self._say(f"The {column} column {reason}.")
            return
        width = max(MIN_WIDTH, min(MAX_WIDTH, self.widths[column] + step))
        if width == self.widths[column]:
            return
        self.widths[column] = width
        self._redraw_all()
        self._save_view()

    def _save_view(self) -> None:
        item = self.session.current
        save_view(
            path=self._view_path,
            view={
                "widths": self.widths,
                "column": self.session.search_column,
                "tag_order": self.tag_order,
                "item": item.item_id if item is not None else None,
            },
        )

    # ----------------------------------------------------- the receipt
    def _show_receipt(self) -> None:
        """Enter: the photo of the line's receipt, in the labeller's
        window."""
        item = self.session.current
        if item is None:
            return
        if not item.has_receipt:
            self._say("This line has no receipt photo.")
            return
        if self._show_receipt_of is None:
            self._say("No receipt window here.")
            return
        shown, message = self._show_receipt_of(item)
        if not shown:
            self._say(message)
            return
        self.receipt_open = True
        self._start_pump()

    def _edit_receipt(self) -> None:
        """r: the receipt of the line in its own editor.  The editor takes
        the terminal: this screen steps aside and comes back after it."""
        item = self.session.current
        if item is None:
            return
        if not item.has_receipt:
            self._say("This line has no receipt to edit.")
            return
        if self._edit_receipt_of is None:
            self._say("No receipt editor here.")
            return
        self._close_receipt()
        screen = self.loop.screen
        aside = bool(getattr(screen, "started", False))
        if aside:
            screen.stop()
        try:
            problem = self._edit_receipt_of(item)
        finally:
            if aside:
                screen.start()
                screen.clear()
        self._say(problem)

    def _close_receipt(self) -> None:
        self.receipt_open = False
        if self._close_receipt_window is not None:
            self._close_receipt_window()

    def _start_pump(self) -> None:
        """Let the receipt window move, resize and close while the list has the
        keyboard (nothing else runs its event loop)."""
        if self._pump is None or self._pumping:
            return

        def tick(loop: Any, _data: Any) -> None:
            try:
                alive = bool(self._pump())
            except Exception:  # the window is gone or broken
                alive = False
            if alive and self.receipt_open:
                loop.set_alarm_in(PUMP_SECONDS, tick)
                return
            self._pumping = False
            if self.receipt_open:  # closed in its own window
                self.receipt_open = False
                self._show_footer()

        self._pumping = True
        self.loop.set_alarm_in(PUMP_SECONDS, tick)

    # ------------------------------------------------------ the search
    def _set_search_text(self, text: str) -> None:
        self._quiet = True
        try:
            self.search_edit.set_edit_text(text)
            self.search_edit.set_edit_pos(len(text))
        finally:
            self._quiet = False

    def _open_search(self) -> None:
        """Ctrl+F: the bar above the list, for the selected column."""
        self.searching = True
        self._set_search_text(self.session.search_text)
        self._layout()

    def _search_key(self, key: Any) -> None:
        steps = {"up": -1, "down": 1, "page up": -PAGE, "page down": PAGE}
        if key == "enter":
            self.searching = False  # the search stays, the list has the keys
            self._layout()
        elif key == "esc" or (
            key == "backspace" and not self.search_edit.edit_text
        ):
            self._end_search()
        elif key in ("meta left", "meta right"):
            self._select_column(step=-1 if key == "meta left" else 1)
        elif key in steps:
            # Through what is found, with the keys of the list from here
            # on (the search stays; Ctrl+F types in it again).
            self.searching = False
            self._layout()
            self._move(steps[key])
        elif isinstance(key, str):
            self.search_edit.keypress((self._size()[0],), key)

    def _end_search(self) -> None:
        """Out of the search: the whole list again."""
        self.searching = False
        self._set_search_text("")
        self.session.set_search(text="")
        self._rebuild_list()
        self._layout()

    def _search_typed(self, *_args: Any) -> None:
        """The list follows each key typed in the search bar."""
        if self._quiet:
            return
        self.session.set_search(text=self.search_edit.edit_text)
        self._rebuild_list()

    # ---------------------------------------------------- the windows
    def _set_target(self, item: BacklogItem | None) -> None:
        """The line a window is about looks like the cursor while the window
        has the keys."""
        visible = self.session.visible
        changed = [i for i in (self._target, item) if i is not None]
        self._target = item
        for one in changed:
            if one in visible:
                self._draw_line(index=visible.index(one))

    def _popup(self, widget: Any, *, width: int = 60) -> None:
        self.loop.widget = urwid.Overlay(
            widget,
            self.frame,
            align="center",
            width=("relative", width),
            valign="middle",
            height="pack",
            min_width=40,
        )

    def _back(self) -> None:
        """Close the window or the form: the list has the keys again."""
        self.loop.widget = self.frame
        self._form = None
        self._set_target(None)
        self._layout()
        self._redraw_current()

    # ------------------------------------------------------ the events
    def _event_key(self) -> None:
        """e: out of the one event the line is in, else the window."""
        session = self.session
        item = session.current
        if item is None:
            return
        mine = session.events_of(item=item)
        if len(mine) == 1:
            self._say(session.toggle_tag(item=item, tag=mine[0].name))
            self._redraw_current()
            return
        self._open_event_picker(item=item)

    def _open_event_picker(self, *, item: BacklogItem) -> None:
        """The events to put the line in: those of its days first, then a
        new one to make, then the others.  → (or Alt+Enter) on an event:
        change or delete it."""
        session = self.session
        first: list[tuple[str, str]] = []
        rest: list[tuple[str, str]] = []
        for event, inside in session.event_choices(item=item):
            row = (
                event.name,
                f"{'✓' if inside else ' '} {event.name}  {event.period_text()}",
            )
            near = inside or event.covers(day=item.day)
            (first if near else rest).append(row)

        def pick(name: str) -> None:
            if name == NEW:
                self.loop.widget = self.frame
                self._open_event_form(item=item)
                return
            self._say(session.toggle_tag(item=item, tag=name))
            self._back()

        def other_key(key: str, name: str) -> None:
            if key in EVENT_MENU_KEYS and name != NEW:
                self._open_event_menu(item=item, name=name)

        self._set_target(item)
        self._popup(
            ChoicePicker(
                title="Event",
                choices=first + [(NEW, "+ New event…")] + rest,
                on_pick=pick,
                on_cancel=self._back,
                on_key=other_key,
                note="Enter in/out  → edit or delete",
            )
        )

    def _open_event_menu(self, *, item: BacklogItem, name: str) -> None:
        """What can be done with an event itself: other name or days, or
        delete it (d, and d once more)."""
        session = self.session

        def again() -> None:
            self._open_event_picker(item=item)

        def delete() -> None:
            if menu.armed != DELETE:
                menu.focus_on(value=DELETE)
                menu.arm(
                    warning=(
                        f"d once more: {session.items_in(name=name)} line(s)"
                        f" out of {name}, and the event gone."
                    )
                )
                return
            problem = session.delete_event(name=name)
            self._events_changed()
            self._back()
            self._redraw_all()
            self._say(problem)

        def pick(action: str) -> None:
            if action == DELETE:
                delete()
                return
            self.loop.widget = self.frame
            event = next(d for d in session.events if d.name == name)
            self._open_event_form(item=item, event=event)

        def other_key(key: str, _action: str) -> None:
            if key in ("d", "D"):
                delete()
            elif key == "left":
                again()

        menu = ChoicePicker(
            title=name,
            choices=[
                (EDIT, "Edit name and dates"),
                (DELETE, "Delete the event  (d)"),
            ],
            on_pick=pick,
            on_cancel=again,
            on_key=other_key,
            arm_keys=("d", "D", "enter"),
        )
        self._popup(menu)

    def _open_event_form(
        self, *, item: BacklogItem, event: TagDefinition | None = None
    ) -> None:
        """A new event (or *event* to change), in a form under the list so
        the lines stay in sight: Ctrl+↑/↓ scroll them."""
        session = self.session
        day = item.day.isoformat()

        def submit(values: dict[str, str]) -> str:
            try:
                name = normalize_tag(text=values["name"])
                if not name:
                    return "The event needs a name."
                wanted = TagDefinition(
                    name=name,
                    start=parse_day(text=values["from"], what="From"),
                    end=parse_day(text=values["to"], what="To"),
                )
                if event is None:
                    session.add_definition(definition=wanted)
            except (ValueError, OSError) as error:
                return str(error)
            if event is None:
                self._say(session.toggle_tag(item=item, tag=name))
            else:
                problem = session.change_event(name=event.name, changed=wanted)
                if problem:
                    return problem
            self._events_changed()
            self._back()
            self._redraw_all()
            return ""

        def scroll(step: int) -> None:
            count = len(session.visible)
            if count:
                self._peek = max(0, min(count - 1, self._peek + step))
                self.listbox.set_focus(self._peek)
                self.listbox.set_focus_valign("middle")

        self._peek = session.index
        self._set_target(item)
        self._form = DefinitionForm(
            title="New event" if event is None else f"Edit {event.name}",
            fields=[
                ("name", "Name", "" if event is None else event.name),
                (
                    "from",
                    "From (YYYY-MM-DD)",
                    day if event is None else event.start.isoformat(),
                ),
                (
                    "to",
                    "To (YYYY-MM-DD)",
                    day if event is None else event.end.isoformat(),
                ),
            ],
            on_submit=submit,
            on_cancel=self._back,
            on_scroll=scroll,
            hint=(
                "Tab next  Enter make it  Ctrl+↑/↓ scroll the list  Esc cancel"
            ),
        )
        self._layout()

    # --------------------------------------------------- the category
    def _open_category_picker(self) -> None:
        """c: another bookkeeping category for the line; letters typed
        keep the categories that hold them."""
        session = self.session
        item = session.current
        if item is None:
            return
        problem = session.category_problem(item=item)
        paths: list[str] = []
        if not problem:
            paths, problem = session.categories()
        if problem:
            self._say(problem)
            return

        def pick(path: str) -> None:
            if path == NEW:
                if not picker.query:
                    picker.note.set_text(
                        ("problem", "Type the new category first (a:b:c).")
                    )
                    return
                path, problem = session.add_category(path=picker.query)
                if problem:
                    picker.note.set_text(("problem", problem))
                    return
            lines = session.lines_of_rule(item=item)
            if lines > 1:
                self._ask_how_far(item=item, category=path, lines=lines)
            else:
                # Its rule books nothing else (or there is no rule): no
                # question to ask.
                self._change_category(
                    item=item, category=path, whole_rule=lines == 1
                )

        picker = ChoicePicker(
            title="Category",
            choices=[(NEW, "+ New category…")] + [(p, p) for p in paths],
            on_pick=pick,
            on_cancel=self._back,
            typing=True,
            note="Type to find  Enter takes it",
        )
        picker.focus_on(value=item.category)
        self._set_target(item)
        self._popup(picker)

    def _ask_how_far(
        self, *, item: BacklogItem, category: str, lines: int
    ) -> None:
        """A bank row whose rule books other lines too: this line only, or
        all of them."""

        def pick(answer: str) -> None:
            self._change_category(
                item=item, category=category, whole_rule=answer == WHOLE_RULE
            )

        self._popup(
            ChoicePicker(
                title=category,
                choices=[
                    (ONE_LINE, "This line only"),
                    (WHOLE_RULE, f"All {lines} lines its rule books"),
                ],
                on_pick=pick,
                on_cancel=self._back,
            )
        )

    def _change_category(
        self, *, item: BacklogItem, category: str, whole_rule: bool
    ) -> None:
        problem = self.session.change_category(
            item=item, category=category, whole_rule=whole_rule
        )
        self._back()
        self._redraw_all()  # other lines of the rule changed with it
        self._say(problem)

    # -------------------------------------------------------- the tags
    def _open_tag_picker(self, *, focus_tag: str = "", query: str = "") -> None:
        """t: a new tag, or the known ones: Enter puts the tag on the line
        or takes it off; letters typed keep the tags that hold them."""
        session = self.session
        item = session.current
        if item is None:
            return
        mine = session.plain_tags(item=item)
        tags = session.known_tags(by=self.tag_order)
        choices = [(NEW, "+ New tag…")] + [
            (tag, f"{'✓' if tag in mine else ' '} {tag}  ({count})")
            for tag, count in tags
        ]

        def pick(tag: str) -> None:
            if tag == NEW:
                self._open_tag_form(item=item, name=picker.query)
                return
            self._say(session.toggle_tag(item=item, tag=tag))
            self._back()

        def other_key(key: str, tag: str) -> None:
            if key in ("meta left", "meta right"):
                step = -1 if key == "meta left" else 1
                index = TAG_ORDERS.index(self.tag_order) + step
                self.tag_order = TAG_ORDERS[index % len(TAG_ORDERS)]
                self._save_view()
                self._open_tag_picker(focus_tag=tag, query=picker.query)
            elif key == "delete" and tag != NEW:
                self._delete_tag(tag=tag, picker=picker)

        picker = ChoicePicker(
            title=TAG_ORDER_ICONS[self.tag_order],
            title_align="right",
            choices=choices,
            on_pick=pick,
            on_cancel=self._back,
            on_key=other_key,
            focus=1,
            typing=True,
            query=query,
            note="Type to find  Enter on/off  Delete deletes  Alt+←/→ order",
        )
        if focus_tag:
            picker.focus_on(value=focus_tag)
        self._set_target(item)
        self._popup(picker)

    def _delete_tag(self, *, tag: str, picker: ChoicePicker) -> None:
        """Delete, and Delete once more: the tag off every item and out of
        tags.yaml."""
        session = self.session
        if picker.armed != tag:
            count = dict(session.known_tags()).get(tag, 0)
            picker.arm(
                warning=f"Delete once more: {tag} off {count} item(s) and gone."
            )
            return
        problem = session.delete_tag(tag=tag)
        self._drawn.clear()
        self._redraw_all()
        self._open_tag_picker()
        if problem:
            self._say(problem)

    def _open_tag_form(self, *, item: BacklogItem, name: str = "") -> None:
        session = self.session

        def submit(values: dict[str, str]) -> str:
            name = normalize_tag(text=values["name"])
            if not name:
                return "The tag needs a name."
            if session.is_event(name=name):
                return f"{name} is an event: e puts the line in it."
            known = {tag for tag, _count in session.known_tags()}
            if name not in known:
                try:
                    session.add_definition(definition=TagDefinition(name=name))
                except (ValueError, OSError) as error:
                    return str(error)
            if name not in item.tags:
                self._say(session.toggle_tag(item=item, tag=name))
            self._back()
            return ""

        self._popup(
            DefinitionForm(
                title="New tag",
                fields=[("name", "Name", name)],
                on_submit=submit,
                on_cancel=self._back,
            )
        )

    # ------------------------------------------- the list read again
    def take_update(self, update: Update) -> None:
        """What the process that reads the list has: the list (new lines
        come in, the cursor stays on its line), and whether it is done."""
        items, done, message = update
        session = self.session
        if items is not None:
            was_empty = not session.items
            session.replace_items(items=items)
            if isinstance(self._wanted, str) and session.go_to_item(
                item_id=self._wanted
            ):
                self._wanted = None
            if not was_empty:
                self._wanted = None  # the user is somewhere else by now
            alive = {id(item) for item in session.items}
            for gone in [key for key in self._lines if key not in alive]:
                del self._lines[gone]
                self._drawn.pop(gone, None)
            self._rebuild_list()
        if done:
            self._notice = ""
            self._background = None
        if message:
            self._say(message)
        self._show_footer()

    def watch(self, *, background: Background, notice: str = "") -> None:
        """The list is being read again: take what *background* has, and
        say *notice* in the line of keys until it is done."""
        self._background = background
        self._notice = notice
        self._start_background()
        self._show_footer()

    def _start_background(self) -> None:
        def tick(loop: Any, _data: Any) -> None:
            if self._background is None:
                self._polling = False
                return
            try:
                update = self._background()
            except Exception as error:  # the screen goes on as it is
                update = (
                    None,
                    True,
                    f"The list is not read again: {type(error).__name__}",
                )
            if update is not None:
                self.take_update(update)
            if self._background is not None:
                loop.set_alarm_in(POLL_SECONDS, tick)
            else:
                self._polling = False

        if self._background is not None and not self._polling:
            self._polling = True
            self.loop.set_alarm_in(0, tick)

    # ------------------------------------------------------------ run
    def _save_page(self) -> None:
        """The screen as the next start shows it at once: the list, without
        a search, a window or a message."""
        if not self._page_path:
            return
        if self.searching or self.session.filtering:
            self._end_search()
        self.receipt_open = False
        self._message = None
        self._show_footer()
        columns, lines = self._size()
        canvas = self.frame.render((columns, lines), focus=True)
        save_view(
            path=self._page_path,
            view={"size": [columns, lines], "rows": page_rows(canvas=canvas)},
        )

    def _quit(self) -> None:
        self._save_view()
        self._save_page()
        if self._on_exit is not None:
            self._on_exit()
        raise urwid.ExitMainLoop()

    def run(self) -> None:
        self._start_background()
        try:
            self.loop.run()
        except urwid.ExitMainLoop:
            pass
