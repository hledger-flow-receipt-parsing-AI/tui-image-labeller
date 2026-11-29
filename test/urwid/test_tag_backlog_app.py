"""The tag backlog screen, driven key by key.

All items, tags and dates are invented.
"""

import json
from datetime import date
from pathlib import Path
from typing import List, Optional, Tuple

import pytest
import urwid
from hledger_core.tag_backlog import (
    BY_USE,
    COLUMN_CATEGORY,
    COLUMN_DESCRIPTION,
    COLUMN_EVENT,
    COLUMN_TAGS,
    KIND_BANK,
    KIND_CARD,
    KIND_RECEIPT,
    BacklogItem,
    TagBacklogSession,
)
from hledger_core.tagging import TagDefinition
from hledger_core.transaction_tags import TransactionTagStore

from tui_labeller.tuis.urwid.transactions.tag_backlog_app import (
    CSV,
    DEFAULT_WIDTHS,
    DELETE,
    EDIT,
    EYE,
    LEGEND,
    NEW,
    ONE_LINE,
    RECEIPT,
    WHOLE_RULE,
    ChoicePicker,
    DefinitionForm,
    TagBacklogApp,
    bars_of,
    event_cell,
    header_markup,
    item_line,
    lanes_of,
    page_rows,
)

TRIP = TagDefinition(
    name="seaside-trip", start=date(2023, 5, 15), end=date(2023, 5, 23)
)
FAIR = TagDefinition(
    name="spring-fair", start=date(2023, 5, 20), end=date(2023, 6, 2)
)
SHED = TagDefinition(name="garden-shed", description="Wood for the shed")


def _item(item_id: str, day: date, title: str, **kwargs) -> BacklogItem:
    values = dict(amount=10.0, currency="EUR", kind=KIND_RECEIPT)
    values.update(kwargs)
    return BacklogItem(item_id=item_id, day=day, title=title, **values)


def _items() -> List[BacklogItem]:
    return [
        _item("receipt:a", date(2023, 5, 1), "Bakery Example", amount=12.5),
        _item(
            "receipt:b",
            date(2023, 5, 16),
            "Beach Cafe",
            amount=40.0,
            kind=KIND_CARD,
            other_ids=("row:b",),
            default_traceable=True,
            category="food:restaurant",
        ),
        _item(
            "row:d",
            date(2023, 5, 20),
            "Ferry | ticket",
            kind=KIND_BANK,
            default_traceable=True,
            tags=["wood"],
        ),
        _item(
            "row:c",
            date(2023, 6, 1),
            "Employer | salary",
            amount=-900.0,
            kind=KIND_BANK,
            default_traceable=True,
        ),
    ]


class Recorder:
    def __init__(self) -> None:
        self.saved: List[Tuple[str, List[str], Optional[bool]]] = []

    def __call__(self, item, tags, traceable) -> None:
        self.saved.append((item.item_id, list(tags), traceable))


class Categories:
    """Stands in for the rules and labels: the categories there are, how
    many lines a line's rule books, and what was asked."""

    def __init__(self) -> None:
        self.paths = ["food:bakery", "food:restaurant", "transport:ferry"]
        self.rule_lines = {"row:d": 3, "receipt:b": 1}
        self.changes: List[Tuple[str, str, bool]] = []
        self.blocked = ""

    def problem(self, *, item) -> str:
        return self.blocked

    def categories(self) -> List[str]:
        return list(self.paths)

    def lines_of_rule(self, *, item) -> int:
        return self.rule_lines.get(item.item_id, 0)

    def add_category(self, *, path: str) -> str:
        if " " in path:
            raise ValueError("no spaces in a category")
        self.paths.append(path)
        return path

    def change(self, *, item, category: str, whole_rule: bool) -> None:
        if category == "transport:ferry" and item.item_id == "receipt:a":
            raise OSError("disk full")
        self.changes.append((item.item_id, category, whole_rule))
        item.category = category


class World:
    def __init__(self, tmp_path: Path, *, definitions=(TRIP, SHED), **kwargs):
        self.recorder = Recorder()
        self.written: List[TagDefinition] = []
        self.removed: List[str] = []
        self.categories = Categories()
        self.session = TagBacklogSession(
            items=_items(),
            store=TransactionTagStore(path=str(tmp_path / "t.yaml")),
            save=self.recorder,
            definitions=list(definitions),
            save_definition=self.written.append,
            remove_definition=self.removed.append,
            categoriser=self.categories,
        )
        self.app = TagBacklogApp(session=self.session, **kwargs)

    def keys(self, *keys: str) -> None:
        for key in keys:
            self.app.feed(key)

    def type(self, text: str) -> None:
        self.keys(*text)

    def screen(self, size: Tuple[int, int] = (120, 16)) -> List[str]:
        canvas = self.app.loop.widget.render(size, focus=True)
        return [row.decode("utf-8") for row in canvas.text]

    def line(self, title: str) -> str:
        (found,) = (row for row in self.screen() if title in row)
        return found

    def item(self, item_id: str) -> BacklogItem:
        return next(i for i in self.session.items if i.item_id == item_id)

    @property
    def popup(self):
        return self.app.loop.widget.top_w


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


WIDTHS = dict(DEFAULT_WIDTHS)


class TestTheLine:
    def test_date_event_category_tags_amount_icons_description(self):
        item = _items()[1]
        assert (
            item_line(
                item=item, tags=["wood", "paint"], event=" ┐ sea", widths=WIDTHS
            )
            == " 2023-05-16  ┐ sea           | food:restaurant          |"
            f" wood, paint               40.00 EUR  {CSV} {EYE} "
            f" {RECEIPT} Beach Cafe"
        )

    def test_no_eye_for_cash_no_receipt_for_a_bank_row(self):
        cash, _card, row, _salary = _items()
        assert EYE not in item_line(item=cash, tags=[], event="", widths=WIDTHS)
        assert RECEIPT in item_line(item=cash, tags=[], event="", widths=WIDTHS)
        line = item_line(item=row, tags=[], event="", widths=WIDTHS)
        assert EYE in line and RECEIPT not in line

    def test_the_csv_icon_first_for_what_comes_from_a_bank_csv(self):
        cash, card, row, _salary = _items()

        def icons(item) -> str:
            line = item_line(item=item, tags=[], event="", widths=WIDTHS)
            return "".join(c for c in line if c in (CSV, EYE, RECEIPT))

        assert icons(cash) == RECEIPT
        assert icons(card) == CSV + EYE + RECEIPT
        assert icons(row) == CSV + EYE

    def test_no_event_column_without_events(self):
        line = item_line(item=_items()[0], tags=[], event=None, widths=WIDTHS)
        assert line.startswith(" 2023-05-01 " + " " * 24 + " | ")

    def test_long_values_are_cut(self):
        item = _items()[1]
        line = item_line(
            item=item,
            tags=["a-very-long-tag", "another-one"],
            event="",
            widths={**WIDTHS, COLUMN_TAGS: 12, COLUMN_CATEGORY: 6},
        )
        assert "| food:… | a-very-long…" in line

    def test_the_header_marks_the_selected_column(self):
        markup = header_markup(
            events=True, widths=WIDTHS, selected=COLUMN_CATEGORY
        )
        assert ("column", f"{'category':<24}") in markup
        assert [attr for attr, text in markup if "event" in text] == ["header"]
        line = "".join(text for _attr, text in markup)
        row = item_line(item=_items()[1], tags=[], event="", widths=WIDTHS)
        assert line.index("category") == row.index("food")
        # In columns of the screen: the receipt icon is two wide.
        assert line.index("description") == urwid.calc_width(
            row, 0, row.index("Beach Cafe")
        )


class TestTheEventBar:
    def cell(self, items, index, events=(TRIP,)):
        return event_cell(
            item=items[index],
            before=items[index - 1] if index else None,
            after=items[index + 1] if index + 1 < len(items) else None,
            bars=bars_of(events=list(events)),
        )

    def test_a_bar_over_the_days_of_the_event_with_its_name(self):
        days = [14, 15, 18, 23, 24]
        items = [_item(f"r:{d}", date(2023, 5, d), "x") for d in days]
        assert [self.cell(items, n) for n in range(5)] == [
            "",
            " ┐ seaside-trip",
            " │ seaside-trip",
            " ┘ seaside-trip",
            "",
        ]

    def test_a_twig_from_the_lines_that_are_in_the_event(self):
        days = [15, 18, 23, 30]
        items = [
            _item(f"r:{d}", date(2023, 5, d), "x", tags=["seaside-trip"])
            for d in days
        ]
        assert [self.cell(items, n) for n in range(4)] == [
            "─┐ seaside-trip",
            "─┤ seaside-trip",
            "─┘ seaside-trip",
            "─╴ seaside-trip",  # in the event, outside its days
        ]

    def test_one_line_of_an_event(self):
        items = [_item("r", date(2023, 5, 18), "x")]
        assert self.cell(items, 0) == " │ seaside-trip"
        items[0].tags = ["seaside-trip"]
        assert self.cell(items, 0) == "─┤ seaside-trip"

    def test_the_short_name_when_there_is_one(self):
        short = TagDefinition(
            name="seaside-trip", short="sea", start=TRIP.start, end=TRIP.end
        )
        items = [_item("r", date(2023, 5, 18), "x")]
        assert self.cell(items, 0, events=[short]) == " │ sea"

    def test_events_that_overlap_stand_beside_each_other(self):
        assert lanes_of(events=[FAIR, TRIP]) == {
            "seaside-trip": 0,
            "spring-fair": 1,
        }
        later = TagDefinition(
            name="later", start=date(2023, 7, 1), end=date(2023, 7, 2)
        )
        assert lanes_of(events=[TRIP, later])["later"] == 0
        days = [16, 21, 30]
        items = [_item(f"r:{d}", date(2023, 5, d), "x") for d in days]
        items[1].tags = ["spring-fair"]
        assert [self.cell(items, n, events=(TRIP, FAIR)) for n in range(3)] == [
            " ┐   seaside-trip",
            " ┘─┐ seaside-trip+spring-fair",
            "   ┘ spring-fair",
        ]


class TestTheScreen:
    def test_only_the_column_names_the_list_and_one_line_of_keys(self, world):
        rows = world.screen()
        assert rows[0].split() == [
            "date",
            "event",
            "|",
            "category",
            "|",
            "tags",
            "amount",
            "description",
        ]
        assert [row[1:11] for row in rows[1:5]] == [
            "2023-05-01",
            "2023-05-16",
            "2023-05-20",
            "2023-06-01",
        ]
        assert all(not row.strip() for row in rows[5:-1])
        assert rows[-1].strip() == LEGEND
        assert len(rows) == 16

    def test_what_a_line_has_is_seen_in_the_list(self, world):
        assert "| wood " in world.line("Ferry")
        assert EYE in world.line("Ferry")
        assert RECEIPT in world.line("Beach Cafe")
        assert " ┐ seaside-trip" in world.line("Beach Cafe")
        assert " ┘ seaside-trip" in world.line("Ferry")

    def test_a_note_shows_until_the_first_key(self, tmp_path):
        world = World(tmp_path, note="Mind the rules file.")
        assert world.screen()[-1].strip() == "Mind the rules file."
        world.keys("down")
        assert world.screen()[-1].strip() == LEGEND

    def test_q_quits_and_esc_does_not(self, world):
        world.keys("esc")
        with pytest.raises(urwid.ExitMainLoop):
            world.keys("q")


class TestEvents:
    def test_the_event_of_the_lines_days_is_first_e_enter_adds(self, world):
        world.keys("down", "e")
        picker = world.popup
        assert isinstance(picker, ChoicePicker)
        assert picker.values == ["seaside-trip", NEW]
        assert picker.value == "seaside-trip"
        world.keys("enter")
        assert world.app.loop.widget is world.app.frame
        assert world.item("receipt:b").tags == ["seaside-trip"]
        assert world.recorder.saved == [("receipt:b", ["seaside-trip"], None)]
        assert "─┐ seaside-trip" in world.line("Beach Cafe")

    def test_e_again_takes_it_out_without_a_window(self, world):
        world.keys("down", "e", "enter", "e")
        assert world.app.loop.widget is world.app.frame
        assert world.item("receipt:b").tags == []
        assert " ┐ seaside-trip" in world.line("Beach Cafe")

    def test_outside_every_event_a_new_one_is_first(self, world):
        world.keys("e")
        assert world.popup.values == [NEW, "seaside-trip"]
        assert world.popup.value == NEW
        world.keys("down", "enter")  # an event of other days can be chosen
        assert world.item("receipt:a").tags == ["seaside-trip"]
        assert "─╴ seaside-trip" in world.line("Bakery Example")

    def test_esc_closes_the_window_and_changes_nothing(self, world):
        world.keys("down", "e", "esc")
        assert world.app.loop.widget is world.app.frame
        assert world.recorder.saved == []

    def test_the_line_the_window_is_about_stays_marked(self, world):
        world.keys("down", "e")
        attrs = [
            row.get_attr_map()[None]
            for row in world.app.walker
            if isinstance(row, urwid.AttrMap)
        ]
        assert attrs == ["line", "cursor", "line", "line"]
        world.keys("esc")
        assert world.app.walker[1].get_attr_map()[None] == "line"

    def test_a_new_event_is_made_and_the_line_is_in_it(self, world):
        world.keys("end", "e")
        assert world.popup.value == NEW
        world.keys("enter")
        form = world.app.frame.footer
        assert isinstance(form, DefinitionForm)
        assert world.app.loop.widget is world.app.frame  # the list in sight
        assert form.values() == {
            "name": "",
            "from": "2023-06-01",
            "to": "2023-06-01",
        }
        world.type("Pay Day")
        world.keys("tab", *["backspace"] * 5)
        world.type("05-30")  # goes into the form: no key of the list
        world.keys("enter")
        made = TagDefinition(
            name="pay-day", start=date(2023, 5, 30), end=date(2023, 6, 1)
        )
        assert world.written == [made]
        assert world.item("row:c").tags == ["pay-day"]
        assert world.app.frame.footer is world.app.footer
        assert "pay-day" in world.line("Employer")
        assert "seaside-trip" in world.line("Beach Cafe")

    def test_a_form_that_cannot_be_made_says_why_and_stays(self, world):
        world.keys("e", "enter", "enter")
        form = world.app.frame.footer
        assert "needs a name" in form.error.text
        world.type("seaside trip")
        world.keys("enter")
        assert "already" in form.error.text
        world.keys("esc")
        assert world.app.frame.footer is world.app.footer
        assert world.written == [] and world.recorder.saved == []

    def test_ctrl_arrows_scroll_the_list_behind_the_form(self, world):
        world.keys("e", "enter")
        world.keys("ctrl down", "ctrl down")
        assert world.app.listbox.focus_position == 2
        assert world.session.index == 0  # the line the event is for
        world.keys("ctrl up")
        assert world.app.listbox.focus_position == 1
        world.type("market")
        world.keys("enter")
        assert world.item("receipt:a").tags == ["market"]
        assert world.app.listbox.focus_position == 0

    def test_in_two_events_the_window_lists_them_first(self, tmp_path):
        world = World(tmp_path, definitions=(TRIP, FAIR, SHED))
        world.item("row:d").tags = ["wood", "seaside-trip", "spring-fair"]
        world.keys("down", "down", "e")
        assert world.popup.values == ["seaside-trip", "spring-fair", NEW]
        assert world.popup.texts[0].startswith("✓ seaside-trip")
        world.keys("enter")
        assert world.item("row:d").tags == ["wood", "spring-fair"]


class TestAnEventItself:
    def menu(self, world):
        world.keys("down", "e", "right")
        return world.popup

    def test_right_on_an_event_opens_its_menu(self, world):
        menu = self.menu(world)
        assert isinstance(menu, ChoicePicker) and menu.title == "seaside-trip"
        assert menu.values == [EDIT, DELETE]
        world.keys("esc")  # back to the events, not out
        assert world.popup.values == ["seaside-trip", NEW]
        world.keys("down", "right")  # nothing to edit on "new"
        assert world.popup.values == ["seaside-trip", NEW]

    def test_alt_enter_opens_it_too(self, world):
        world.keys("down", "e", "meta enter")
        assert world.popup.title == "seaside-trip"
        world.keys("left")
        assert world.popup.title == "Event"

    def test_other_days(self, world):
        self.menu(world)
        world.keys("enter")
        form = world.app.frame.footer
        assert isinstance(form, DefinitionForm)
        assert form.values() == {
            "name": "seaside-trip",
            "from": "2023-05-15",
            "to": "2023-05-23",
        }
        world.keys("tab", "tab", "backspace")
        world.type("4")
        world.keys("enter")
        (event,) = world.session.events
        assert event.end == date(2023, 5, 24)
        assert world.removed == ["seaside-trip"] and world.written == [event]
        assert world.app.frame.footer is world.app.footer
        assert world.recorder.saved == []  # the line was not put in it

    def test_another_name_shows_on_the_lines(self, world):
        world.keys("down", "e", "enter")  # Beach Cafe is in the event
        world.keys("e")  # out again, to open the window
        world.keys("e", "enter", "down")  # in it; the next line
        assert "─┐ seaside-trip" in world.line("Beach Cafe")
        world.keys("e", "right", "enter")
        world.keys(*["backspace"] * len("seaside-trip"))
        world.type("sea")
        world.keys("enter")
        assert world.item("receipt:b").tags == ["sea"]
        assert "─┐ sea " in world.line("Beach Cafe")
        assert " ┘ sea " in world.line("Ferry")

    def test_a_change_that_cannot_be_says_why_and_stays(self, world):
        self.menu(world)
        world.keys("enter", "tab", "backspace")
        world.type("x")
        world.keys("enter")
        form = world.app.frame.footer
        assert "a date like" in form.error.text
        world.keys("esc")
        assert world.session.events == [TRIP]

    def test_d_and_d_once_more_deletes_it(self, world):
        world.keys("down", "e", "enter")  # one line in the event
        world.keys("down", "e", "right", "d")
        menu = world.popup
        assert menu.value == DELETE
        assert "d once more: 1 line(s) out of seaside-trip" in menu.note.text
        assert world.session.events == [TRIP]
        world.keys("d")
        assert world.session.events == []
        assert world.removed == ["seaside-trip"]
        assert world.item("receipt:b").tags == []
        assert world.app.loop.widget is world.app.frame
        assert "event" not in world.screen()[0]  # no event: no column

    def test_another_key_calls_the_delete_off(self, world):
        self.menu(world)
        world.keys("d", "up", "down", "d")
        assert world.session.events == [TRIP]
        assert "d once more" in world.popup.note.text


class TestTheListReadAgain:
    def test_a_notice_stays_until_the_list_is_there(self, tmp_path):
        world = World(tmp_path, notice="Reading…")
        assert world.screen()[-1].strip() == "Reading…"
        world.keys("down")
        assert world.screen()[-1].strip() == "Reading…"
        world.app.take_update((None, True, ""))
        assert world.screen()[-1].strip() == LEGEND

    def test_new_lines_come_in_and_the_cursor_stays(self, world):
        world.keys("down", "down")  # the ferry
        fresh = _items() + [
            _item("receipt:new", date(2023, 5, 2), "New Shop", amount=3.0)
        ]
        fresh[2].category = "transport:ferry"
        world.app.take_update((fresh, True, ""))
        assert len(world.app.walker) == 5
        assert "New Shop" in "\n".join(world.screen())
        assert "| transport:ferry " in world.line("Ferry")
        assert world.session.current.item_id == "row:d"
        assert world.app.listbox.focus_position == 3

    def test_an_empty_list_fills_and_goes_to_the_line_it_was_on(self, tmp_path):
        view = tmp_path / "view.json"
        view.write_text(json.dumps({"item": "row:d"}))
        session = TagBacklogSession(
            items=[],
            store=TransactionTagStore(path=str(tmp_path / "t.yaml")),
            save=Recorder(),
            definitions=[TRIP],
        )
        app = TagBacklogApp(session=session, view_path=str(view), notice="…")
        app.take_update((_items(), False, ""))
        assert session.current.item_id == "row:d"
        app.feed("up")
        app.take_update((_items(), True, ""))  # the user moved: stay there
        assert session.current.item_id == "receipt:b"

    def test_a_reader_that_failed_is_said(self, world):
        world.app.take_update((None, True, "The list could not be read."))
        assert "could not be read" in world.screen()[-1]

    def test_the_page_is_kept_for_the_next_start(self, tmp_path):
        page = tmp_path / "page.json"
        world = World(tmp_path, page_path=str(page))
        world.keys("ctrl f")
        world.type("fer")
        with pytest.raises(urwid.ExitMainLoop):
            world.keys("enter", "q")
        kept = json.loads(page.read_text())
        rows = ["".join(text for _colours, text in row) for row in kept["rows"]]
        # The whole list, without the search that was on.
        assert rows[0].split()[0] == "date"
        assert [row[1:11] for row in rows[1:5]] == [
            "2023-05-01",
            "2023-05-16",
            "2023-05-20",
            "2023-06-01",
        ]
        assert rows[-1].strip() == LEGEND
        colours = {colour for row in kept["rows"] for colour, _text in row}
        assert "30;106" in colours  # the cursor: black on light cyan
        assert "37;40" in colours  # a line: light gray on black


def test_page_rows_of_a_canvas():
    text = urwid.Text([("cursor", "ab"), ("line", "cd"), "ef"])
    assert page_rows(canvas=text.render((6,))) == [
        [["30;106", "ab"], ["37;40", "cd"], ["", "ef"]]
    ]


class TestTags:
    def test_new_first_then_the_tags_an_event_is_none(self, world):
        world.keys("t")
        picker = world.popup
        assert picker.values == [NEW, "garden-shed", "wood"]
        assert picker.value == "garden-shed"
        assert picker.title == "⇅ A–Z"

    def test_enter_puts_the_tag_on_the_line(self, world):
        world.keys("t", "enter")
        assert world.item("receipt:a").tags == ["garden-shed"]
        assert "| garden-shed " in world.line("Bakery Example")
        assert world.app.loop.widget is world.app.frame

    def test_enter_on_a_tag_of_the_line_takes_it_off(self, world):
        world.keys("down", "down", "t")
        assert world.popup.texts[2] == "✓ wood  (1)"
        world.keys("down", "enter")
        assert world.item("row:d").tags == []

    def test_alt_arrows_sort_by_use_and_it_is_remembered(self, tmp_path):
        view = tmp_path / "view.json"
        world = World(tmp_path, view_path=str(view))
        world.keys("t", "down", "meta right")
        picker = world.popup
        assert picker.values == [NEW, "wood", "garden-shed"]
        assert picker.title == "⇅ most used"
        assert picker.value == "wood"  # still on the tag it was on
        assert json.loads(view.read_text())["tag_order"] == BY_USE
        world.keys("meta right")
        assert world.popup.title == "⇅ A–Z"

    def test_a_new_tag(self, world):
        world.keys("t", "up", "enter")
        assert isinstance(world.popup, DefinitionForm)
        world.type("Paint Job")
        world.keys("enter")
        assert world.written == [TagDefinition(name="paint-job")]
        assert world.item("receipt:a").tags == ["paint-job"]
        assert world.app.loop.widget is world.app.frame

    def test_a_new_tag_that_exists_is_just_put_on_the_line(self, world):
        world.keys("t", "up", "enter")
        world.type("wood")
        world.keys("enter")
        assert world.written == []
        assert world.item("receipt:a").tags == ["wood"]

    def test_an_events_name_is_no_tag(self, world):
        world.keys("t", "up", "enter")
        world.type("seaside-trip")
        world.keys("enter")
        assert "is an event" in world.popup.error.text
        assert world.recorder.saved == []

    def test_delete_twice_deletes_the_tag_everywhere(self, world):
        world.keys("t", "down", "delete")
        assert "Delete once more: wood off 1 item(s)" in world.popup.note.text
        assert world.item("row:d").tags == ["wood"]
        world.keys("delete")
        assert world.item("row:d").tags == []
        assert world.popup.values == [NEW, "garden-shed"]
        world.keys("delete", "delete")
        assert world.removed == ["garden-shed"]
        assert world.popup.values == [NEW]
        world.keys("esc")
        assert "wood" not in world.line("Ferry")

    def test_typing_keeps_the_tags_that_hold_the_letters(self, world):
        world.session.toggle_tag(item=world.item("receipt:a"), tag="zinc")
        world.session.toggle_tag(item=world.item("receipt:a"), tag="glaze")
        world.keys("t")
        assert world.popup.values == [
            NEW,
            "garden-shed",
            "glaze",
            "wood",
            "zinc",
        ]
        world.keys("z")
        assert world.popup.values == [NEW, "glaze", "zinc"]
        assert world.popup.value == "glaze"  # Enter takes the first found
        assert world.popup.texts[0] == '+ New tag… "z"'
        world.keys("i")
        assert world.popup.values == [NEW, "zinc"]
        world.keys("backspace", "backspace")
        assert len(world.popup.values) == 5
        world.type("Zi")  # any case
        world.keys("enter")
        assert "zinc" not in world.item("receipt:a").tags  # was on: now off

    def test_what_is_typed_and_not_found_becomes_the_new_tag(self, world):
        world.keys("t")
        world.type("paint")
        assert world.popup.values == [NEW]
        world.keys("enter")
        assert isinstance(world.popup, DefinitionForm)
        assert world.popup.values() == {"name": "paint"}
        world.keys("enter")
        assert world.item("receipt:a").tags == ["paint"]

    def test_the_order_keeps_what_was_typed(self, world):
        world.keys("t", "o", "meta right")
        assert world.popup.query == "o"
        assert world.popup.values == [NEW, "wood"]
        assert world.popup.title == "⇅ most used"

    def test_another_key_between_the_deletes_deletes_nothing(self, world):
        world.keys("t", "down", "delete", "up", "down", "delete")
        assert world.item("row:d").tags == ["wood"]


class TestTheCategory:
    def test_c_lists_the_categories_on_the_one_of_the_line(self, world):
        world.keys("down", "c")
        picker = world.popup
        assert isinstance(picker, ChoicePicker) and picker.title == "Category"
        assert picker.values == [
            NEW,
            "food:bakery",
            "food:restaurant",
            "transport:ferry",
        ]
        assert picker.value == "food:restaurant"

    def test_typing_finds_and_enter_changes_it(self, world):
        world.keys("down", "c")
        world.type("bak")
        assert world.popup.values == [NEW, "food:bakery"]
        world.keys("enter")
        # Its rule books this line only: nothing to ask.
        assert world.categories.changes == [("receipt:b", "food:bakery", True)]
        assert world.app.loop.widget is world.app.frame
        assert "| food:bakery " in world.line("Beach Cafe")
        assert world.session.changed_this_run == 1

    def test_a_line_without_a_rule_just_gets_the_category(self, world):
        world.keys("c")
        world.type("rest")
        world.keys("enter")
        assert world.categories.changes == [
            ("receipt:a", "food:restaurant", False)
        ]

    def test_a_rule_that_books_more_lines_asks_how_far(self, world):
        world.keys("down", "down", "c")
        world.type("ferry")
        world.keys("enter")
        question = world.popup
        assert question.title == "transport:ferry"
        assert question.values == [ONE_LINE, WHOLE_RULE]
        assert question.texts == [
            "This line only",
            "All 3 lines its rule books",
        ]
        assert question.value == ONE_LINE
        world.keys("enter")
        assert world.categories.changes == [("row:d", "transport:ferry", False)]

    def test_all_the_lines_of_the_rule(self, world):
        world.keys("down", "down", "c")
        world.type("ferry")
        world.keys("enter", "down", "enter")
        assert world.categories.changes == [("row:d", "transport:ferry", True)]

    def test_esc_changes_nothing(self, world):
        world.keys("down", "down", "c")
        world.type("ferry")
        world.keys("enter", "esc")
        assert world.categories.changes == []
        assert world.app.loop.widget is world.app.frame
        world.keys("c", "esc")
        assert world.categories.changes == []

    def test_a_new_category_from_what_was_typed(self, world):
        world.keys("c", "up")
        world.keys("enter")  # "+ New category…" with nothing typed
        assert "Type the new category first" in world.popup.note.text
        world.type("pets:food")
        assert world.popup.values == [NEW]
        world.keys("enter")
        assert world.categories.paths[-1] == "pets:food"
        assert world.categories.changes == [("receipt:a", "pets:food", False)]

    def test_a_new_category_that_cannot_be_says_why(self, world):
        world.categories.add_category = lambda path: (_ for _ in ()).throw(
            ValueError("not under an existing one")
        )
        world.keys("c")
        world.type("zzz")
        world.keys("enter")
        assert "not under an existing one" in world.popup.note.text
        assert world.categories.changes == []

    def test_a_line_that_cannot_be_changed_says_why(self, world):
        world.categories.blocked = "Several rules match this line."
        world.keys("c")
        assert world.app.loop.widget is world.app.frame
        assert "Several rules match" in world.screen()[-1]

    def test_a_change_that_fails_is_said(self, world):
        world.keys("c")
        world.type("ferry")
        world.keys("enter")
        assert "Not saved: OSError: disk full" in world.screen()[-1]
        assert world.item("receipt:a").category == ""

    def test_without_rules_and_labels_c_says_so(self, tmp_path):
        session = TagBacklogSession(
            items=_items(),
            store=TransactionTagStore(path=str(tmp_path / "t.yaml")),
            save=Recorder(),
        )
        app = TagBacklogApp(session=session)
        app.feed("c")
        last = app.loop.widget.render((120, 10), focus=True).text[-1].decode()
        assert "Categories cannot be changed here." in last


class TestFollowable:
    def test_f_puts_the_eye_and_f_again_takes_it_away(self, world):
        assert EYE not in world.line("Bakery Example")
        world.keys("f")
        assert EYE in world.line("Bakery Example")
        assert world.item("receipt:a").traceable is True
        world.keys("f")
        assert EYE not in world.line("Bakery Example")
        assert world.item("receipt:a").traceable is None

    def test_a_bank_row_has_the_eye_until_f(self, world):
        world.keys("end", "f")
        assert EYE not in world.line("Employer")
        assert world.item("row:c").traceable is False


class TestSearch:
    def test_ctrl_f_puts_the_bar_above_the_list(self, world):
        world.keys("ctrl f")
        rows = world.screen()
        assert rows[0].startswith("Search description: ")
        assert rows[1].split()[0] == "date"
        world.type("fer")
        rows = world.screen()
        assert rows[0].startswith("Search description: fer")
        assert [row[1:11] for row in rows[2:4]] == ["2023-05-20", " " * 10]

    def test_enter_gives_the_keys_back_to_the_list(self, world):
        world.keys("ctrl f")
        world.type("fer")
        world.keys("enter", "f")
        assert world.item("row:d").traceable is False  # f, not typed
        assert world.screen()[0].startswith("Search description: fer")
        assert world.session.filtering

    def test_esc_ends_the_search_from_the_bar_and_from_the_list(self, world):
        world.keys("ctrl f")
        world.type("fer")
        world.keys("esc")
        assert not world.session.filtering
        assert world.screen()[0].split()[0] == "date"
        world.keys("ctrl f")
        world.type("fer")
        world.keys("enter", "esc")
        assert not world.session.filtering
        assert len(world.app.walker) == 4

    def test_backspace_on_an_empty_bar_ends_it(self, world):
        world.keys("ctrl f")
        world.type("fe")
        world.keys("backspace", "backspace")
        assert world.app.searching and not world.session.filtering
        world.keys("backspace")
        assert not world.app.searching
        assert world.screen()[0].split()[0] == "date"

    def test_arrows_go_through_what_is_found_with_the_lists_keys(self, world):
        world.keys("ctrl f")
        world.type("e")
        world.keys("down")
        assert world.session.index == 1
        # The search stays, and the keys are the list's again.
        assert world.app.search_edit.edit_text == "e"
        assert world.screen()[0].startswith("Search description: e")
        assert not world.app.searching
        world.keys("f")
        assert world.item("receipt:b").traceable is False
        assert world.app.search_edit.edit_text == "e"
        world.keys("up", "t")
        assert isinstance(world.popup, ChoicePicker)
        world.keys("esc", "ctrl f")  # and back into the bar
        world.type("x")
        assert world.session.search_text == "ex"

    def test_alt_arrows_change_the_column_searched(self, world):
        world.keys("ctrl f")
        world.type("wood")
        assert len(world.app.walker) == 0
        world.keys("meta left", "meta left")
        assert world.session.search_column == COLUMN_TAGS
        assert world.screen()[0].startswith("Search tags: wood")
        assert len(world.app.walker) == 1

    def test_keys_that_arrive_together_stay_in_order(self, world):
        world.app._filter(["ctrl f", "f", "e", "r", "enter", "t"], [])
        assert world.session.search_text == "fer"
        assert isinstance(world.popup, ChoicePicker)


class TestColumns:
    def test_alt_arrows_select_a_column(self, world):
        assert world.session.search_column == COLUMN_DESCRIPTION
        world.keys("meta left", "meta left", "meta left")
        assert world.session.search_column == COLUMN_CATEGORY
        _text, attrs = world.app.header.get_text()
        assert ("column", 24) in attrs  # the category column, marked
        world.keys("meta right")
        assert world.session.search_column == COLUMN_TAGS

    def test_without_events_there_is_no_event_column(self, tmp_path):
        world = World(tmp_path, definitions=(SHED,))
        assert "event" not in world.screen()[0]
        world.keys(*["meta left"] * 4)
        assert world.session.search_column == "date"
        world.keys("meta right")
        assert world.session.search_column == COLUMN_CATEGORY

    def test_shift_arrows_move_the_line_after_the_column(self, tmp_path):
        view = tmp_path / "view.json"
        world = World(tmp_path, view_path=str(view))
        world.keys("meta left", "meta left")  # tags
        before = world.screen()[0].index("amount")
        world.keys("shift right", "shift right", "shift right")
        assert world.screen()[0].index("amount") == before + 3
        assert world.line("Ferry").index("10.00") == before + 3 + 1
        world.keys("shift left")
        assert world.app.widths[COLUMN_TAGS] == 22
        assert json.loads(view.read_text())["widths"][COLUMN_TAGS] == 22

    def test_the_widths_the_column_and_the_line_come_back(self, tmp_path):
        view = tmp_path / "view.json"
        world = World(tmp_path, view_path=str(view))
        world.keys("meta left", "meta left", "meta left")  # category
        world.keys(*["shift left"] * 10)
        world.keys("down", "down")
        with pytest.raises(urwid.ExitMainLoop):
            world.keys("q")

        again = World(tmp_path, view_path=str(view))
        assert again.app.widths[COLUMN_CATEGORY] == 14
        assert again.session.search_column == COLUMN_CATEGORY
        assert again.session.current.item_id == "row:d"
        assert again.app.listbox.focus_position == 2

    def test_a_column_cannot_get_too_narrow(self, world):
        world.keys("meta left", "meta left", *["shift left"] * 40)
        assert world.app.widths[COLUMN_TAGS] == 4

    def test_the_other_columns_say_why_not(self, world):
        world.keys("shift right")
        assert "takes the room that is left" in world.screen()[-1]
        world.keys("meta right", "shift right")  # date
        assert "fixed width" in world.screen()[-1]

    def test_a_view_file_that_is_broken_is_ignored(self, tmp_path):
        view = tmp_path / "view.json"
        view.write_text("{not json")
        world = World(tmp_path, view_path=str(view))
        assert world.app.widths == DEFAULT_WIDTHS
        view.write_text(json.dumps({"widths": {COLUMN_EVENT: "wide"}}))
        assert World(tmp_path, view_path=str(view)).app.widths == DEFAULT_WIDTHS


class TestTheReceipt:
    def world(self, tmp_path):
        shown, closed = [], []

        def show(item):
            shown.append(item.item_id)
            return True, "shown"

        world = World(
            tmp_path,
            show_receipt=show,
            close_receipt=lambda: closed.append(True),
        )
        return world, shown, closed

    def test_enter_opens_the_photo_and_esc_closes_it(self, tmp_path):
        world, shown, closed = self.world(tmp_path)
        world.keys("enter")
        assert shown == ["receipt:a"] and world.app.receipt_open
        assert world.screen()[-1].strip() == "Esc closes the receipt"
        world.keys("esc")
        assert closed == [True] and not world.app.receipt_open
        assert world.screen()[-1].strip() == LEGEND

    def test_a_bank_row_has_no_photo(self, tmp_path):
        world, shown, _closed = self.world(tmp_path)
        world.keys("end", "enter")
        assert shown == []
        assert "no receipt photo" in world.screen()[-1]

    def test_a_photo_that_cannot_be_shown_says_why(self, tmp_path):
        world = World(
            tmp_path, show_receipt=lambda item: (False, "No display here.")
        )
        world.keys("enter")
        assert "No display here." in world.screen()[-1]
        assert not world.app.receipt_open

    def test_the_window_closed_by_itself_is_noticed(self, tmp_path):
        alive = [True]
        world = World(
            tmp_path,
            show_receipt=lambda item: (True, ""),
            pump=lambda: alive[0],
        )
        ticks = []
        world.app.loop.set_alarm_in = lambda seconds, tick: ticks.append(tick)
        world.keys("enter")
        ticks.pop()(world.app.loop, None)
        assert world.app.receipt_open and len(ticks) == 1
        alive[0] = False
        ticks.pop()(world.app.loop, None)
        assert not world.app.receipt_open and not ticks


class TestEditingTheReceipt:
    def test_r_hands_the_receipt_to_its_editor(self, tmp_path):
        asked = []
        world = World(
            tmp_path, edit_receipt=lambda item: asked.append(item.item_id) or ""
        )
        world.keys("down", "r")
        assert asked == ["receipt:b"]
        assert world.screen()[-1].strip() == LEGEND

    def test_the_screen_steps_aside_for_the_editor(self, tmp_path):
        steps = []

        class Screen:
            started = True

            def stop(self):
                steps.append("stop")

            def start(self):
                steps.append("start")

            def clear(self):
                steps.append("clear")

        world = World(
            tmp_path, edit_receipt=lambda item: steps.append("editor") or ""
        )
        world.app.loop.screen = Screen()
        world.keys("r")
        assert steps == ["stop", "editor", "start", "clear"]

    def test_a_bank_row_has_no_receipt_to_edit(self, tmp_path):
        asked = []
        world = World(tmp_path, edit_receipt=lambda item: asked.append(1) or "")
        world.keys("end", "r")
        assert asked == []
        assert "no receipt to edit" in world.screen()[-1]

    def test_an_editor_that_failed_is_said(self, tmp_path):
        world = World(tmp_path, edit_receipt=lambda item: "The editor stopped.")
        world.keys("r")
        assert "The editor stopped." in world.screen()[-1]

    def test_the_photo_window_is_closed_first(self, tmp_path):
        closed = []
        world = World(
            tmp_path,
            show_receipt=lambda item: (True, ""),
            close_receipt=lambda: closed.append(True),
            edit_receipt=lambda item: "",
        )
        world.keys("enter", "r")
        assert closed == [True] and not world.app.receipt_open

    def test_the_list_read_again_afterwards_is_taken(self, tmp_path):
        world = World(tmp_path)
        alarms = []
        world.app.loop.set_alarm_in = lambda seconds, tick: alarms.append(tick)
        fresh = _items()
        fresh[0].title = "Bakery Renamed"
        updates = [None, (fresh, True, "")]
        world.app.watch(background=lambda: updates.pop(0), notice="Again…")
        assert world.screen()[-1].strip() == "Again…"
        alarms.pop()(world.app.loop, None)  # nothing yet
        assert len(alarms) == 1
        alarms.pop()(world.app.loop, None)
        assert not alarms  # done: no more asking
        assert "Bakery Renamed" in "\n".join(world.screen())
        assert world.screen()[-1].strip() == LEGEND


def test_a_save_that_fails_is_said_on_the_line_of_keys(tmp_path):
    def failing(item, tags, traceable):
        raise OSError("disk full")

    session = TagBacklogSession(
        items=_items(),
        store=TransactionTagStore(path=str(tmp_path / "t.yaml")),
        save=failing,
        definitions=[TRIP],
    )
    app = TagBacklogApp(session=session)
    app.feed("f")
    last = app.loop.widget.render((120, 10), focus=True).text[-1].decode()
    assert "Not saved: OSError: disk full" in last
    app.feed("down")
    last = app.loop.widget.render((120, 10), focus=True).text[-1].decode()
    assert last.strip() == LEGEND
