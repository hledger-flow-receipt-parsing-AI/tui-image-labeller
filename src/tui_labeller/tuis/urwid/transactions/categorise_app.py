"""Categorise bank transactions: one rule per group of rows.

The screen shows one group of uncategorised rows at a time with the rule
being made as a sentence (``Rule: expense where ‹payee› ‹contains› …  −  +``,
one line per condition) and the category under it.  The rule is checked
against every row of the finance root a moment after the last key: it is
saved only when it is the single rule on every row it matches, so the store
stays one-hot.  When it is not, a red banner says so and explains why from
the rules' conditions and the rows' fields, and shows what Alt+w (this rule
wins) and Alt+y (this rule yields) would do, worked out on a copy of the
rules.

Keys: Enter saves and shows the next group (on a condition line: goes to
the category); Tab completes the category from the matching ones;
Shift+Tab moves between the rule and the category; on a condition line ←
/ → go to its field, its op, the value and the − / + icons, ↑ / ↓ on the
field or op pick another from the dropdown, elsewhere move between the
lines; Enter on − / + removes this condition / adds one under it; ↓ from
the category goes through the rows; Alt+n opens the category tree (new
categories); Alt+s skips the group; Alt+p goes back; Esc quits.  With a
conflict: Alt+w makes the rule win over the rules it conflicts with (they
get an ``unless``), Alt+y makes it yield to them (it gets the ``unless``),
Alt+g gives the other rule's rows another category.  The keys that move
the cursor from where it is stand in the top right, the keys that decide or
edit in the bottom right: each a list, one key a line (icon, key, what it
does).

A category typed that does not exist, with one that does one letter away
(``abbonnement`` / ``abonnement``), shows that one in the list under the
category, the letter that differs marked.  When the category is spelt
several ways that all exist (siblings one letter apart), a line asks to
collapse them into one: Alt+m lists them, ↑ / ↓ and Enter pick the one that
stays (the rules and sub-categories of the others move to it), Esc keeps
them apart.
"""

from __future__ import annotations

import re
from typing import Any, Callable

import urwid
from hledger_core.categorisation.rules import (
    WIN,
    YIELD,
    CategorisationSession,
    Condition,
    DecisionPreview,
    Draft,
    Group,
    ProbeReport,
    RowView,
    Rule,
    inside,
    rule_sentence,
    why_rule,
)
from hledger_core.categorisation.rules.session import AcceptResult
from typeguard import typechecked

from tui_labeller.categories.category_store import (
    CUT_PART_KEYS,
    SEPARATOR,
    CategoryStore,
    Span,
    Spellings,
    cut_to_separator,
    letter_difference,
)
from tui_labeller.categories.category_yaml import CategorySaveError
from tui_labeller.tuis.urwid.category_question.CategoryTreeScreen import (
    CategoryTreeScreen,
)
from tui_labeller.tuis.urwid.question_app.palette import setup_palette
from tui_labeller.tuis.urwid.transactions.categorise_undo import (
    UndoHistory,
)

FIELDS: tuple[str, ...] = (
    "payee",
    "description",
    "counter_account",
    "text",
    "amount",
    "own_account",
    "date",
)
OPS: tuple[str, ...] = ("contains", "starts_with", "equals")
NEW_CONDITION = ("text", "contains")  # an ``and`` line added with +
MAX_SUGGESTIONS = 5
MAX_MATCHES = 6
MAX_OTHER_RULES = 2  # other rules explained in full under the banner
# Rows the other rules have too (white and yellow): as many as the screen
# shows, built up to this many.
MAX_SHARED_ROWS = 200
# Typing in the rule: the letters show at once; the rule is checked against
# every row when no key came for this long (a key that saves or decides
# checks first).
PROBE_DELAY = 0.15
RULE_LABEL = "Rule:     "  # as wide as "Category: "
PALETTE: list[tuple[str, str, str]] = [
    ("ok", "light green", "black"),
    ("conflict", "light red", "black"),
    ("banner", "white,bold", "dark red"),
    ("choice", "black", "light gray"),
    ("legend", "yellow", "black"),
    # A key in the top right (where the cursor goes from here).
    ("key", "black", "light gray"),
    ("title", "white", "dark blue"),
    ("dim", "dark gray", "black"),
    ("rows", "light gray", "black"),
    # White: this rule's side (its rows, its category); yellow: the other
    # rules' side.  A row both have is half white, half yellow.
    ("white_row", "white", "black"),
    ("yellow_row", "yellow", "black"),
    # The row under the cursor in the list; the part of a condition line
    # under the cursor (field, op, − or +).
    ("row_focus", "black", "light gray"),
    ("choice_focus", "black", "yellow"),
    # The letter by which two categories differ (one letter apart).
    ("letter_off", "black", "light magenta"),
]
# Bottom right: the keys that decide or edit (drawn as a list by
# ``key_list``; two spaces between keys here).  The keys that move the
# cursor are in the top right, for the place the cursor is at.
LEGEND = (
    "Enter save+next  Tab complete category"
    "  Alt+n new category  Alt+s skip  Alt+p back  Alt+u undo  Esc quit"
)
# The keys by name and their icons (an Alt key has none).  Both key lists
# (top right: move the cursor; bottom right: decide or edit) show one key
# a line: its icon, its name, what it does.
KEY_ICONS: dict[str, str] = {
    "Left": "\u2190",
    "Right": "\u2192",
    "Up": "\u2191",
    "Down": "\u2193",
    "Up/Down": "\u2191\u2193",
    "Shift+Tab": "\u21e7\u21e5",
    "Enter": "\u23ce",
    "Tab": "\u21e5",
    "Esc": "\u238b",
}
KEY_NAMES: dict[str, str] = {icon: name for name, icon in KEY_ICONS.items()}
# Only when the rule overlaps another rule: then they do something.
CONFLICT_LEGEND = (
    "  Alt+w this rule wins  Alt+y this rule yields  Alt+g other rule's"
    " category"
)
# Only when the category is spelt several ways that all exist.
SPELLINGS_LEGEND = "  Alt+m collapse spellings"
COLLAPSE_LEGEND = "↑/↓ pick  Enter collapse into it  Esc keep them apart"


@typechecked
def legend_keys(text: str) -> list[tuple[str, str]]:
    """The keys of a bottom-bar text (``Enter save+next  Tab complete …``, two
    spaces between keys) as (key name, what it does)."""
    keys: list[tuple[str, str]] = []
    for item in re.split(r" {2,}", text.strip()):
        key, _space, meaning = item.partition(" ")
        keys.append((KEY_NAMES.get(key.replace("/", ""), key), meaning))
    return keys


@typechecked
def key_list(keys: list[tuple[str, str]]) -> list[Any] | str:
    """*keys* (name, what it does) as a list, one key a line: its icon as a key
    cap (an Alt key has none), its name, what it does.

    The names are right-aligned, so what the keys do starts in one
    column.
    """
    width = max((len(name) for name, _meaning in keys), default=0)
    markup: list[Any] = []
    for name, meaning in keys:
        if markup:
            markup.append("\n")
        icon = KEY_ICONS.get(name)
        markup.append(("key", f" {icon:<2} ") if icon else " " * 4)
        markup.append(("legend", f" {name:>{width}} {meaning}"))
    return markup or ""


@typechecked
def common_start(*, paths: list[str]) -> str:
    """The longest start all *paths* share (compared without case), in the
    spelling of the first."""
    if not paths:
        return ""
    first = paths[0]
    length = len(first)
    for other in paths[1:]:
        length = min(length, len(other))
        for index in range(length):
            if first[index].lower() != other[index].lower():
                length = index
                break
    return first[:length]


@typechecked
def percent(value: float) -> str:
    return f"{round(value * 100)}%"


@typechecked
def rule_ids(rules: list[Rule]) -> str:
    return ", ".join(f"#{rule.id}" for rule in rules)


@typechecked
def marked(text: str, *, span: Span | None, style: str | None) -> list[Any]:
    """*text* in *style*, the letters of *span* in the ``letter_off`` style (an
    empty span marks nothing: that side has no letter there)."""
    if span is None or span[0] == span[1]:
        return [(style, text) if style else text]
    start, end = span
    parts: list[Any] = []
    for part, part_style in (
        (text[:start], style),
        (text[start:end], "letter_off"),
        (text[end:], style),
    ):
        if part:
            parts.append((part_style, part) if part_style else part)
    return parts


@typechecked
def marked_against(
    text: str, *, others: list[str], style: str | None
) -> list[Any]:
    """*text* with the letter marked by which it differs from the first of
    *others* one letter away from it (as it is when there is none)."""
    for other in others:
        difference = letter_difference(a=text, b=other)
        if difference is not None:
            return marked(text, span=difference[0], style=style)
    return marked(text, span=None, style=style)


@typechecked
def part_at(text: str, *, position: int) -> tuple[str, int]:
    """The part of path *text* (between ``:``) that has *position*, and where
    that part starts."""
    start = text.rfind(SEPARATOR, 0, position) + 1
    end = text.find(SEPARATOR, position)
    stop = end if end >= 0 else len(text)
    return text[start:stop], start


@typechecked
def joined(items: list[list[Any]]) -> list[Any]:
    """``a``, ``a and b``, ``a, b and c``."""
    markup: list[Any] = []
    for index, item in enumerate(items):
        if index:
            markup.append(" and " if index == len(items) - 1 else ", ")
        markup.extend(item)
    return markup


class CategoryEdit(urwid.Edit):
    """The category field: typing filters the categories, Tab completes
    (the common start of the matches, else the first match).  ↓ / ↑ go
    through the choices and fill each one in: the AI suggestions while
    nothing is typed (the best one is in the field to begin with, so ↓ ↓
    gives the second), else the matching categories; ↑ past the first
    brings back what was typed.  Typing goes on from the category filled
    in; Enter saves it.  A prefilled suggestion is replaced by the first key
    typed (unless it was picked with ↓)."""

    def __init__(
        self,
        *,
        store: CategoryStore,
        on_pick: Callable[[], None] | None = None,
        on_filtered: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(("legend", "Category: "), "")
        self.store = store
        self.matches: list[str] = []
        # A category typed that does not exist: the ones one letter away.
        self.near: list[str] = []
        self.suggestions: list[str] = []  # the AI's, best first
        self.highlighted: int = -1  # the choice filled in (-1: none)
        self.prefilled: bool = False
        self.from_suggestions = False  # the choices are the AI suggestions
        self._choices: list[str] = []  # fixed while going through them
        self._typed = ""
        self._typed_prefilled = False
        self._on_pick = on_pick
        # The matches are worked out again (after the text changed): the
        # list under the field is drawn from them.
        self._on_filtered = on_filtered

    def set_prefill(self, *, text: str) -> None:
        self._reset_walk()
        self.set_edit_text(text)
        self.set_edit_pos(len(text))
        self.prefilled = bool(text)
        self.refilter()

    def take(self, *, text: str) -> None:
        self._reset_walk()
        self.set_edit_text(text)
        self.set_edit_pos(len(text))
        self.prefilled = False
        self.refilter()

    def refilter(self) -> None:
        self._refilter()
        if self._on_filtered is not None:
            self._on_filtered()

    def _refilter(self) -> None:
        text = self.edit_text.strip()
        # A prefill is the AI's, not a filter typed: the AI suggestions are
        # the choices then (↓), the matching categories once typing starts.
        self.matches = (
            self.store.matches(text=text)[:MAX_MATCHES]
            if text and not self.prefilled
            else []
        )
        if text and self.store.exists(path=text):
            self.matches = [m for m in self.matches if m != text]
        self.near = (
            [
                path
                for path in self.store.one_letter_off(path=text)
                if path not in self.matches
            ][:MAX_MATCHES]
            if text and not self.store.exists(path=text)
            else []
        )
        self.highlighted = -1

    def complete(self) -> None:
        """Tab: extend the text to what every matching category starts
        with; when that adds nothing, take the first match."""
        text = self.edit_text.strip()
        if not text:
            return
        candidates = self.store.matches(text=text)
        if not candidates:
            return
        start = common_start(paths=candidates)
        if len(start) > len(text):
            self.take(text=start)
            return
        if self.matches:
            self.take(text=self.matches[0])

    # ------------------------------------------------ going through choices
    def _reset_walk(self) -> None:
        self.highlighted = -1
        self._choices = []
        self.from_suggestions = False

    def can_step(self, step: int) -> bool:
        """Whether ↓ (*step* 1) or ↑ (-1) fills in a choice (or brings back
        what was typed) rather than moving the cursor on, as ``_step``."""
        if self.highlighted < 0:
            if step < 0:
                return False
            from_ai = self.prefilled or not self.edit_text.strip()
            return bool(
                (self.suggestions if from_ai else self.matches) or self.near
            )
        return self.highlighted + step < len(self._choices)

    def _step(self, step: int) -> bool:
        """Fill in the next (*step* 1) or previous (-1) choice; False when
        there is none that way (the key then moves the cursor on)."""
        if self.highlighted < 0:
            if step < 0:
                return False
            text = self.edit_text.strip()
            if self.prefilled or not text:
                choices, from_ai = list(self.suggestions), True
            else:
                choices, from_ai = list(self.matches), False
            choices += [path for path in self.near if path not in choices]
            if not choices:
                return False
            self._choices, self.from_suggestions = choices, from_ai
            self._typed, self._typed_prefilled = self.edit_text, self.prefilled
        index = self.highlighted + step
        if index >= len(self._choices):
            return False
        self.highlighted = index
        if index < 0:  # back to what was typed
            text, prefilled = self._typed, self._typed_prefilled
            self._reset_walk()
        else:
            text, prefilled = self._choices[index], False
        self.set_edit_text(text)
        self.set_edit_pos(len(text))
        self.prefilled = prefilled
        if self._on_pick is not None:
            self._on_pick()
        if self._on_filtered is not None:
            self._on_filtered()
        return True

    def _commit(self) -> None:
        """The choice filled in becomes the text typed: keys go on from it."""
        if self.highlighted < 0:
            return
        self._reset_walk()
        self.refilter()
        if self._on_pick is not None:
            self._on_pick()

    def keypress(self, size: tuple[int], key: str) -> str | None:
        if key in ("down", "up"):
            if self._step(1 if key == "down" else -1):
                return None
            self._commit()  # past the last choice: on to the rows
            return key
        self._commit()
        if key == "tab":
            self.complete()
            return None
        if key in CUT_PART_KEYS:
            # Ctrl+Delete: the rest of this part and its ':' go.
            position = self.edit_pos
            text = cut_to_separator(text=self.edit_text, position=position)
            if text != self.edit_text:
                self.set_edit_text(text)
                self.set_edit_pos(position)
                self.prefilled = False
                self.refilter()
            return None
        if self.prefilled and len(key) == 1 and key.isprintable():
            self.take(text="")
        elif self.prefilled and key in ("backspace", "delete"):
            self.take(text="")
            return None
        result = super().keypress(size, key)
        self.refilter()
        return result

    @property
    def filled(self) -> str | None:
        """The choice ↓ / ↑ filled in (None: none)."""
        if 0 <= self.highlighted < len(self._choices):
            return self._choices[self.highlighted]
        return None

    def near_first(self) -> bool:
        """The first category one letter away is the first choice of ↓."""
        text = self.edit_text.strip()
        firsts = (
            self.suggestions if self.prefilled or not text else self.matches
        )
        return bool(self.near) and not firsts

    def typed_letter(self, *, path: str) -> list[Any]:
        """The part of what is typed that differs from *path* (one letter
        away), its letter marked."""
        typed = self.edit_text.strip().lower()
        difference = letter_difference(a=typed, b=path)
        if difference is None:
            return [typed]
        (start, end), _theirs = difference
        part, at = part_at(typed, position=start)
        return marked(part, span=(start - at, end - at), style=None)

    def dropdown_text(self) -> list[Any]:
        if not self.matches and not self.near:
            return [("dim", "")]
        filled = self.filled
        parts: list[Any] = []
        for path in self.matches:
            picked = not self.from_suggestions and path == filled
            style = "dropdown_selected" if picked else "dim"
            parts.append((style, f"  {path}"))
            parts.append("\n")
        typed = self.edit_text.strip().lower()
        for path in self.near:
            style = "dropdown_selected" if path == filled else None
            difference = letter_difference(a=typed, b=path)
            span = difference[1] if difference is not None else None
            parts.append((style, "  ") if style else "  ")
            parts.extend(marked(path, span=span, style=style))
            parts.append(("dim", "   one letter off what you typed: "))
            parts.extend(self.typed_letter(path=path))
            parts.append("\n")
        return parts[:-1]


class TwoColourRow(urwid.Text):
    """A row two rules have: the left half of what the terminal shows in
    *left*, the right half in *right*."""

    def __init__(self, text: str, *, left: str, right: str) -> None:
        self._plain = text
        self._colours = (left, right)
        self._middle = -1
        super().__init__(text, wrap="clip")

    def render(self, size: tuple[int], focus: bool = False) -> Any:
        middle = min(len(self._plain), size[0]) // 2
        if middle != self._middle:
            self._middle = middle
            left, right = self._colours
            self.set_text(
                [(left, self._plain[:middle]), (right, self._plain[middle:])]
            )
        return super().render(size, focus)


class RowItem(urwid.WidgetWrap):
    """A row of the list: ↓/↑ go through the rows."""

    def __init__(self, *, row: RowView, widget: urwid.Widget) -> None:
        self.row = row
        super().__init__(widget)

    def selectable(self) -> bool:
        return True

    def keypress(self, size: tuple[int], key: str) -> str | None:
        return key


class LazyRows(urwid.ListWalker):
    """The lines of the row list, made into widgets only when they are shown (a
    broad rule can match thousands of rows; a screen shows a few dozen)."""

    def __init__(self) -> None:
        self._makers: list[Callable[[], urwid.Widget]] = []
        self.keys: list[str | None] = []  # the row id per line (None: text)
        self.selectable: list[bool] = []
        self._made: dict[int, urwid.Widget] = {}
        self.focus = 0

    def set_lines(
        self,
        lines: list[tuple[Callable[[], urwid.Widget], str | None, bool]],
        *,
        focus: int,
    ) -> None:
        self._makers = [maker for maker, _key, _selectable in lines]
        self.keys = [key for _maker, key, _selectable in lines]
        self.selectable = [selectable for _m, _k, selectable in lines]
        self._made = {}
        self.focus = focus
        self._modified()

    def __len__(self) -> int:
        return len(self._makers)

    def __getitem__(self, position: int) -> urwid.Widget:
        if not 0 <= position < len(self._makers):
            raise IndexError(position)
        if position not in self._made:
            self._made[position] = self._makers[position]()
        return self._made[position]

    def __iter__(self) -> Any:
        return (self[position] for position in range(len(self._makers)))

    def next_position(self, position: int) -> int:
        if position + 1 >= len(self._makers):
            raise IndexError(position)
        return position + 1

    def prev_position(self, position: int) -> int:
        if position <= 0:
            raise IndexError(position)
        return position - 1

    def set_focus(self, position: int) -> None:
        self.focus = position
        self._modified()

    def positions(self, reverse: bool = False) -> range:
        count = len(self._makers)
        return range(count - 1, -1, -1) if reverse else range(count)


class LoopingList(urwid.ListBox):
    """The rows: ↓ on the last row goes to the first, ↑ on the first to the
    last."""

    def keypress(self, size: tuple[int, int], key: str) -> str | None:
        if key in ("down", "up"):
            flags = getattr(self.body, "selectable", None)
            places = (
                [index for index, flag in enumerate(flags) if flag]
                if isinstance(flags, list)
                else [
                    index
                    for index, widget in enumerate(self.body)
                    if widget.selectable()
                ]
            )
            if places:
                here = self.focus_position
                if key == "down" and here >= places[-1]:
                    self.set_focus(places[0], coming_from="above")
                    return None
                if key == "up" and here <= places[0]:
                    self.set_focus(places[-1], coming_from="below")
                    return None
        return super().keypress(size, key)


class Chooser(urwid.Text):
    """The field or the op of a condition: ← / → reach it, ↑ / ↓ pick
    another (the dropdown under the line shows them), Enter goes back to
    the value."""

    def __init__(
        self,
        *,
        options: tuple[str, ...],
        value: str,
        on_change: Callable[[], None],
    ) -> None:
        self.options = options if value in options else options + (value,)
        self.index = self.options.index(value)
        self._on_change = on_change
        super().__init__(self._label())

    @property
    def value(self) -> str:
        return self.options[self.index]

    def _label(self) -> str:
        return f"‹{self.value}›"

    def selectable(self) -> bool:
        return True

    def keypress(self, size: tuple[int], key: str) -> str | None:
        if key in ("up", "down"):
            step = -1 if key == "up" else 1
            index = min(max(self.index + step, 0), len(self.options) - 1)
            if index != self.index:
                self.index = index
                self.set_text(self._label())
                self._on_change()
            return None
        return key


class IconButton(urwid.Text):
    """``−`` or ``+`` at the end of a condition line: Enter (or Space) presses
    it.

    A button that cannot be used is grey and is skipped.
    """

    def __init__(self, icon: str, *, on_press: Callable[[], None]) -> None:
        self.enabled = True
        self._on_press = on_press
        super().__init__(f" {icon} ")

    def selectable(self) -> bool:
        return self.enabled

    def keypress(self, size: tuple[int], key: str) -> str | None:
        if key in ("enter", " "):
            self._on_press()
            return None
        return key


class ValueEdit(urwid.Edit):
    """The value of a condition: as wide as its text, so the − / + icons
    stand right after it (a long value wraps in the room that is left)."""

    def __init__(self, value: str, *, reserved: Callable[[], int]) -> None:
        self._reserved = reserved
        super().__init__("", value)

    def pack(self, size: Any = None, focus: bool = False) -> tuple[int, int]:
        width = len(self.edit_text) + 1
        if size:
            width = min(width, max(1, size[0] - self._reserved()))
        return (width, 1)


class ConditionLine(urwid.WidgetWrap):
    """One condition of the rule: ``‹field› ‹op› value  −  +``.  ← / → go
    from part to part (← at the start of the value to the op, then the
    field; → at its end to −, then +), ↑ / ↓ on the field or the op pick
    another from the dropdown shown under the line.  A line without a value
    is not part of the rule; ``any_of`` values stand between ``|``."""

    FIELD, OP, VALUE, MINUS, PLUS = 1, 3, 5, 6, 7

    def __init__(
        self,
        *,
        field: str,
        op: str,
        value: str,
        on_change: Callable[[], None],
        on_add: Callable[[ConditionLine], None],
        on_remove: Callable[[ConditionLine], None],
    ) -> None:
        self.head = ""
        self.head_text = urwid.Text(("legend", ""))
        self.field_chooser = Chooser(
            options=FIELDS, value=field, on_change=on_change
        )
        self.op_chooser = Chooser(
            options=OPS
            + (("any_of",) if op == "any_of" else ()),  # only as loaded
            value=op if op in OPS + ("any_of",) else OPS[0],
            on_change=on_change,
        )
        self.value_edit = ValueEdit(value, reserved=self._reserved)
        self.minus = IconButton("−", on_press=lambda: on_remove(self))
        self.plus = IconButton("+", on_press=lambda: on_add(self))
        self._minus_map = urwid.AttrMap(self.minus, "legend", "choice_focus")
        self.columns = urwid.Columns(
            [
                ("pack", self.head_text),
                (
                    "pack",
                    urwid.AttrMap(self.field_chooser, "choice", "choice_focus"),
                ),
                (1, urwid.Text(" ")),
                (
                    "pack",
                    urwid.AttrMap(self.op_chooser, "choice", "choice_focus"),
                ),
                (1, urwid.Text(" ")),
                ("pack", urwid.AttrMap(self.value_edit, "input")),
                (3, self._minus_map),
                (3, urwid.AttrMap(self.plus, "legend", "choice_focus")),
            ]
        )
        self.columns.focus_position = self.VALUE
        urwid.connect_signal(
            self.value_edit, "postchange", lambda *_args: on_change()
        )
        super().__init__(self.columns)

    # ------------------------------------------------------ the parts
    @property
    def field(self) -> str:
        return self.field_chooser.value

    @property
    def op(self) -> str:
        return self.op_chooser.value

    @property
    def edit_text(self) -> str:
        return self.value_edit.edit_text

    @property
    def edit_pos(self) -> int:
        return self.value_edit.edit_pos

    def set_edit_text(self, text: str) -> None:
        self.value_edit.set_edit_text(text)

    @property
    def part(self) -> str:
        """The part under the cursor: field, op, value, minus or plus."""
        return {
            self.FIELD: "field",
            self.OP: "op",
            self.VALUE: "value",
            self.MINUS: "minus",
            self.PLUS: "plus",
        }.get(self.columns.focus_position, "value")

    def focus_value(self) -> None:
        self.columns.focus_position = self.VALUE

    def set_head(self, *, head: str) -> None:
        self.head = head
        self.head_text.set_text(("legend", head))

    def set_removable(self, removable: bool) -> None:
        """Grey out − (and skip it) when this is the rule's only line."""
        self.minus.enabled = removable
        self._minus_map.set_attr_map({None: "legend" if removable else "dim"})
        if not removable and self.columns.focus_position == self.MINUS:
            self.columns.focus_position = self.PLUS

    def shown(self) -> str:
        """The line as it reads (without the icons): tests and messages."""
        return f"{self.head}‹{self.field}› ‹{self.op}› {self.edit_text}"

    def _reserved(self) -> int:
        """What the parts other than the value take of the line."""
        return len(self.head) + len(self.field) + len(self.op) + 4 + 2 + 6

    def condition(self) -> Condition | None:
        value = self.edit_text.strip()
        if not value:
            return None
        if self.op == "any_of":
            values = tuple(v.strip() for v in value.split("|") if v.strip())
            if not values:
                return None
            return Condition(
                field=self.field,
                op="any_of",
                value=values,
                case_sensitive=False,
            )
        if self.field == "amount" and self.op == "equals":
            try:
                value = str(float(value.replace(",", ".")))
            except ValueError:
                pass
        return Condition(
            field=self.field, op=self.op, value=value, case_sensitive=False
        )

    # ------------------------------------------------------ keys, screen
    def keypress(self, size: tuple[int], key: str) -> str | None:
        if key == "enter" and self.part in ("field", "op"):
            self.focus_value()  # the pick is made: back to the value
            return None
        return self.columns.keypress(size, key)

    def move_cursor_to_coords(self, size: Any, col: Any, row: Any) -> bool:
        """Coming from the line above or below (or the category): the cursor
        goes to the value, never onto a field or op by chance."""
        self.focus_value()
        return True

    def _dropdown(self, focus: bool) -> urwid.Text | None:
        if not focus or self.part not in ("field", "op"):
            return None
        chooser = (
            self.field_chooser if self.part == "field" else self.op_chooser
        )
        indent = len(self.head) + (
            0 if self.part == "field" else len(self.field) + 3
        )
        markup: list[Any] = []
        for index, option in enumerate(chooser.options):
            style = "dropdown_selected" if index == chooser.index else "dim"
            markup += [" " * indent, (style, f" {option} "), "\n"]
        return urwid.Text(markup[:-1], wrap="clip")

    def rows(self, size: tuple[int], focus: bool = False) -> int:
        dropdown = self._dropdown(focus)
        extra = dropdown.rows(size) if dropdown is not None else 0
        return self.columns.rows(size, focus) + extra

    def render(self, size: tuple[int], focus: bool = False) -> Any:
        canvas = self.columns.render(size, focus)
        dropdown = self._dropdown(focus)
        if dropdown is None:
            return canvas
        return urwid.CanvasCombine(
            [(canvas, None, True), (dropdown.render(size), None, False)]
        )


class _Loop(urwid.MainLoop):
    """The main loop; after every batch of keys it calls *after_input* (the
    keys shown top right depend on where the cursor went)."""

    def __init__(
        self, *args: Any, after_input: Callable[[], None], **kwargs: Any
    ) -> None:
        self._after_input = after_input
        super().__init__(*args, **kwargs)

    def process_input(self, keys: Any) -> bool:
        handled = super().process_input(keys)
        self._after_input()
        return handled


class CategoriseApp:
    @typechecked
    def __init__(
        self,
        *,
        session: CategorisationSession,
        category_store: CategoryStore,
        model_note: str = "",
        screen: Any | None = None,
        on_exit: Callable[[], None] | None = None,
    ) -> None:
        self.session = session
        self.store = category_store
        self.model_note = model_note
        self._on_exit = on_exit
        self.lines: list[ConditionLine] = []
        self.report: ProbeReport | None = None
        self.previews: dict[str, DecisionPreview] = {}
        self.finished = False
        self._probe_alarm: Any = None
        # The status speaks about the category typed (unknown, missing, or
        # back from the tree): it goes when that category is changed.
        self._status_about_category = False
        # Alt+g: another category for the other rule (its rows, yellow).
        self.retarget_edit: CategoryEdit | None = None
        self.retarget_rule: Rule | None = None
        self.retarget_matches = urwid.Text("", wrap="clip")
        # Alt+m: the spellings of the category in the field, all existing.
        self.spellings: Spellings | None = None
        self.kept_apart: set[tuple[str, ...]] = set()  # Esc: not asked again
        self.collapse_choices: list[str] = []
        self.collapse_index = 0
        self.collapse_text = urwid.Text("", wrap="clip")
        self._conflict_legend = False
        self._usage_of: dict[str, tuple[int, int]] = {}
        # Collapses tried (each may change the categories file, also when
        # no rule is renamed).
        self.collapses = 0

        self.title = urwid.Text(("title", ""), wrap="clip")
        # Top right: the keys that move the cursor from where it is (a list).
        self.navigation = urwid.Text("")
        self.group_text = urwid.Text("", wrap="clip")
        self.rule_pile = urwid.Pile([])
        self.category = CategoryEdit(
            store=category_store,
            on_pick=self._category_picked,
            on_filtered=self._show_dropdown,
        )
        self.matches_text = urwid.Text("", wrap="clip")
        self.suggestions_text = urwid.Text(("ai_suggestions", ""), wrap="clip")
        self.takes_text = urwid.Text(("rows", ""), wrap="clip")
        # The rows: as many as the screen has room for, the rest a ↓ away.
        self.row_walker = LazyRows()
        self.row_list = LoopingList(self.row_walker)
        self._shared: dict[int, list[RowView]] = {}
        self.verdict_text = urwid.Text("", wrap="clip")
        self.verdict = urwid.AttrMap(self.verdict_text, None)
        # The explanation under a red banner: Text widgets rebuilt at every
        # probe (rows clip at the edge of the terminal, sentences wrap).
        self.conflict_pile = urwid.Pile([])
        self.status = urwid.Text("", wrap="space")
        pack = "pack"
        self.pile = urwid.Pile(
            [
                (pack, self.group_text),
                (pack, self.rule_pile),
                (pack, urwid.AttrMap(self.category, "input")),
                (pack, self.matches_text),
                (pack, self.suggestions_text),
                (pack, urwid.Divider("─")),
                (pack, self.takes_text),
                ("weight", 1, self.row_list),
                (pack, urwid.Divider("─")),
                (pack, self.verdict),
                (pack, self.conflict_pile),
            ]
        )
        self.RULE_POS = 1
        self.CATEGORY_POS = 2
        self.LIST_POS = 7
        # The status is in the bottom bar: a tall explanation can never
        # push it off the screen.  Beside it, bottom right, the keys that
        # decide or edit as a list.
        self.legend = urwid.Text(key_list(legend_keys(LEGEND)))
        self.footer = urwid.Pile(
            [
                urwid.Columns(
                    [("weight", 1, self.status), ("pack", self.legend)],
                    dividechars=2,
                )
            ]
        )
        self.header = urwid.Columns(
            [("weight", 1, self.title), ("pack", self.navigation)],
            dividechars=2,
        )
        self.frame = urwid.Frame(
            body=self.pile,
            header=self.header,
            footer=self.footer,
        )
        urwid.connect_signal(
            self.category, "postchange", self._category_changed
        )
        loop_kwargs = {} if screen is None else {"screen": screen}
        self.loop = _Loop(
            self.frame,
            setup_palette() + PALETTE,
            after_input=self._show_navigation,
            unhandled_input=self._unhandled,
            input_filter=self._filter,
            handle_mouse=False,
            **loop_kwargs,
        )
        self.show_group()
        # Alt+u: every key that changed something is a step back.
        self.undo = UndoHistory(app=self)
        self.undo.mark()

    # ---------------------------------------------------------- render
    @property
    def group(self) -> Group | None:
        return self.session.current

    def show_group(self) -> None:
        self._cancel_probe()
        group = self.group
        if group is None:
            self._finish()
            return
        draft = self.session.draft()
        self.previews = {}  # of the group before: not valid any more
        self.report = None
        self._set_lines([self._line(c) for c in draft.match], focus=0)
        self.category.suggestions = [
            path
            for path, _p in self.session.suggestions(group=group)[
                :MAX_SUGGESTIONS
            ]
        ]
        self.category.set_prefill(text=draft.target)
        index, count = self.session.position()
        self.title.set_text(
            (
                "title",
                (
                    f" Categorise transactions — group {index}/{count},"
                    f" {self.session.remaining_rows} row(s) left "
                ),
            )
        )
        word = "expense" if group.direction == "debit" else "income"
        part = f", part {group.part}" if group.part else ""
        self.group_text.set_text(
            f"{group.field} {group.label()!r}{part}: {group.n} {word}"
            f" row(s), total {group.total:.2f}"
        )
        self._show_suggestions(group)
        self.status.set_text("")
        self._refresh_probe()
        self.pile.focus_position = self.CATEGORY_POS
        self._show_navigation()

    def _line(self, condition: Condition) -> ConditionLine:
        value = (
            " | ".join(condition.value)
            if isinstance(condition.value, tuple)
            else condition.value
        )
        return self._new_line(
            field=condition.field, op=condition.op, value=value
        )

    def _new_line(self, *, field: str, op: str, value: str) -> ConditionLine:
        return ConditionLine(
            field=field,
            op=op,
            value=value,
            on_change=self._value_changed,
            on_add=self._add_line,
            on_remove=self._remove_line,
        )

    def _set_lines(self, lines: list[ConditionLine], *, focus: int) -> None:
        """Put *lines* in the rule, the first reading ``Rule: expense where``,
        the others ``and``, the cursor on line *focus*."""
        group = self.group
        word = (
            "income"
            if group is not None and group.direction == "credit"
            else "expense"
        )
        first = f"{RULE_LABEL}{word} where "
        for number, line in enumerate(lines):
            line.set_head(
                head=first if number == 0 else "and ".rjust(len(first))
            )
            # − is grey on the only line: a rule needs a condition.
            line.set_removable(len(lines) > 1)
        self.lines = lines
        self.rule_pile.contents = [
            (line, self.rule_pile.options()) for line in lines
        ]
        if lines:
            self.rule_pile.focus_position = min(focus, len(lines) - 1)

    def _show_suggestions(self, group: Group) -> None:
        suggestions = self.session.suggestions(group=group)
        if not suggestions:
            self.suggestions_text.set_text(
                (
                    "ai_suggestions",
                    f"AI suggestions: none {self.model_note}".rstrip(),
                )
            )
            return
        # The one ↓ / ↑ filled in the category is marked.
        picked = (
            self.category.highlighted if self.category.from_suggestions else -1
        )
        markup: list[Any] = [("ai_suggestions", "AI suggestions:  ")]
        for index, (path, p) in enumerate(suggestions[:MAX_SUGGESTIONS]):
            if index:
                markup.append(("ai_suggestions", "   "))
            style = "dropdown_selected" if index == picked else "ai_suggestions"
            markup.append((style, f"{path} ({percent(p)})"))
        self.suggestions_text.set_text(markup)

    def _category_picked(self) -> None:
        """↓ / ↑ filled a choice in the category (or that ended)."""
        group = self.group
        if group is not None:
            self._show_suggestions(group)

    @property
    def line_index(self) -> int:
        """The condition line the cursor is on (or was on last)."""
        return self.rule_pile.focus_position if self.lines else 0

    def draft(self) -> Draft | None:
        group = self.group
        conditions = [c for c in (line.condition() for line in self.lines) if c]
        if group is None or not conditions:
            return None
        return Draft(
            direction=group.direction,
            match=conditions,
            target=self.category.edit_text.strip(),
        )

    def _refresh_probe(self) -> None:
        self.previews = {}
        self.conflict_pile.contents = []
        draft = self.draft()
        if draft is None:
            self.report = None
            self._shared = {}
            self._verdict(("conflict", "Type a value for the rule."))
            self.takes_text.set_text("")
            self._set_legend(conflict=False)
            self._show_rows(report=None)
            return
        self.report = self.session.probe(draft=draft)
        report = self.report
        self._show_takes(report)
        if not report.matched:
            self._verdict(("conflict", "✗ matches no transaction"))
        elif report.is_one_hot:
            self._verdict(
                (
                    "ok",
                    (
                        "✓ one-hot: no other rule matches any row this rule"
                        " matches"
                    ),
                )
            )
        else:
            counts = sorted(
                {len(rules) + 1 for _row, rules in report.conflicts}
            )
            many = " or ".join(str(n) for n in counts)
            self._verdict(
                f" ✗ NOT ONE-HOT: {len(report.conflicts)} row(s) would"
                f" get {many} rules. Enter does not save this rule:"
                " Alt+w or Alt+y below, or change the rule. ",
                banner=True,
            )
            self.previews = self.session.previews(draft=draft, report=report)
            self._explain_conflicts(draft=draft, report=report)
        if report.is_one_hot:
            self._shared = {}
        self._set_legend(conflict=not report.is_one_hot)
        self._show_rows(report=report)

    def _set_legend(self, *, conflict: bool | None = None) -> None:
        if conflict is not None:
            self._conflict_legend = conflict
        if self.collapse_choices:
            self.legend.set_text(key_list(legend_keys(COLLAPSE_LEGEND)))
            return
        text = LEGEND + (CONFLICT_LEGEND if self._conflict_legend else "")
        if self.spellings is not None:
            text += SPELLINGS_LEGEND
        # Bottom right, one key a line.
        self.legend.set_text(key_list(legend_keys(text)))

    def _verdict(self, markup: Any, *, banner: bool = False) -> None:
        self.verdict_text.set_text(markup)
        self.verdict.set_attr_map({None: "banner" if banner else None})

    def _show_takes(self, report: ProbeReport) -> None:
        gained = report.gained
        group = self.group
        lines = [f"Takes {len(gained)} uncategorised row(s):"]
        if group is not None:
            taken = {row.row_id for row in gained}
            left = sum(1 for row in group.rows if row.row_id not in taken)
            if left == group.n:
                lines.append(
                    f"None of this group's {group.n} row(s) is taken by this"
                    " rule."
                )
            elif left:
                lines.append(
                    f"{left} of this group's {group.n} row(s) not taken by"
                    " this rule (they come back later)."
                )
        self.takes_text.set_text(("rows", "\n".join(lines)))

    def _show_rows(self, *, report: ProbeReport | None) -> None:
        """The list: the rows this rule takes (white) or, once rows are put
        in groups by hand, every row of the group, indented and coloured
        per group; then the rows another rule has too (half white, half
        yellow).  The row under the cursor stays under it."""
        focused = self.focused_row()
        keep = focused.row.row_id if focused is not None else None
        lines: list[tuple[Callable[[], urwid.Widget], str | None, bool]] = []
        focus_map: dict[Any, str] = {
            None: "row_focus",
            "white_row": "row_focus",
            "rows": "row_focus",
        }

        def add(row: RowView, markup: Any) -> None:
            def make() -> urwid.Widget:
                text = urwid.Text(markup, wrap="clip")
                return urwid.AttrMap(
                    RowItem(row=row, widget=text), None, focus_map=focus_map
                )

            lines.append((make, row.row_id, True))

        def add_shared(row: RowView) -> None:
            def make() -> urwid.Widget:
                return urwid.AttrMap(
                    RowItem(
                        row=row,
                        widget=TwoColourRow(
                            row.one_line(), left="white_row", right="yellow_row"
                        ),
                    ),
                    None,
                    focus_map={
                        "white_row": "row_focus",
                        "yellow_row": "row_focus",
                    },
                )

            lines.append((make, row.row_id, True))

        def add_text(markup: Any) -> None:
            lines.append((lambda: urwid.Text(markup, wrap="clip"), None, False))

        gained = report.gained if report is not None else ()
        for row in gained:
            add(row, ("white_row", row.one_line()))
        for rule_id, rows in self._shared.items():
            add_text(
                [
                    f"{len(rows)} row(s) #{rule_id} has too (",
                    ("white_row", "white: this rule"),
                    ", ",
                    ("yellow_row", f"yellow: #{rule_id}"),
                    "):",
                ]
            )
            for row in rows[:MAX_SHARED_ROWS]:
                add_shared(row)
            if len(rows) > MAX_SHARED_ROWS:
                add_text(("dim", f"  … {len(rows) - MAX_SHARED_ROWS} more"))
        keys = [key for _make, key, _selectable in lines]
        selectable = [flag for _make, _key, flag in lines]
        if keep is not None and keep in keys:
            focus = keys.index(keep)
        else:
            focus = selectable.index(True) if True in selectable else 0
        self.row_walker.set_lines(lines, focus=focus)

    def focused_row(self) -> RowItem | None:
        """The row under the cursor of the list (also when the list does not
        have the keys)."""
        if not len(self.row_walker):
            return None
        item = self.row_walker.get_focus()[0]
        inner = getattr(item, "original_widget", None)
        return inner if isinstance(inner, RowItem) else None

    def list_rows(self) -> list[str]:
        """The text of every row of the list, as shown (tests)."""
        texts = []
        for item in self.row_walker:
            inner = getattr(item, "original_widget", item)
            widget = inner._w if isinstance(inner, RowItem) else inner
            texts.append(widget.get_text()[0])
        return texts

    # ------------------------------------------------- the explanation
    def _add(self, markup: Any, *, wrap: str = "space") -> None:
        self.conflict_pile.contents.append(
            (urwid.Text(markup, wrap=wrap), self.conflict_pile.options())
        )

    def _explain_conflicts(self, *, draft: Draft, report: ProbeReport) -> None:
        """Per other rule: the rule and why both match (from the
        conditions; for a row when they prove nothing).  Then, in the
        user's words, what Alt+w and Alt+y give the white and the yellow
        rows (``self.previews``: worked out on a copy of the rules), and
        the rows the other rules have too, each once, half white and half
        yellow.  The white rows are the ones under "Takes"."""
        self.conflict_pile.contents = []
        win, give = self.previews[WIN], self.previews[YIELD]
        mine = draft.rule()
        others = report.conflicting_rules()
        shared = self._shared_rows(report=report, others=others)
        for other in others[:MAX_OTHER_RULES]:
            now, _after = win.kept(rule_id=other.id)
            self._add(
                [
                    ("conflict", "Other rule "),
                    rule_sentence(other),
                    ("dim", f"   (takes {now} row(s) now)"),
                ]
            )
            proven = self._proof(mine=mine, other=other)
            if proven:
                self._add(f"  Why: {proven}")
            elif shared.get(other.id):
                row = shared[other.id][0]
                self._add(f"  Why, for {row.one_line()}", wrap="clip")
                self._because(row=row, mine=mine, other=other)
        if len(others) > MAX_OTHER_RULES:
            rest = others[MAX_OTHER_RULES:]
            self._add(
                (
                    "conflict",
                    f"… and {len(rest)} more rule(s): {rule_ids(rest)}",
                )
            )
        self._outcomes(draft=draft, win=win, give=give)
        self._add(
            [
                ("legend", "Alt+g: "),
                (
                    f"give the rows of #{others[0].id} another category"
                    f" (now {others[0].target})"
                ),
            ]
        )
        # The rows the other rules have too are in the list (half white,
        # half yellow), after this rule's own rows.
        self._shared = {
            other.id: shared[other.id] for other in others if other.id in shared
        }

    @staticmethod
    def _shared_rows(
        *, report: ProbeReport, others: list[Rule]
    ) -> dict[int, list[RowView]]:
        """The rows this rule and another rule both match, each once: under the
        first of the other rules (in the order of *others*)."""
        order = {rule.id: index for index, rule in enumerate(others)}
        shared: dict[int, list[RowView]] = {}
        for row, rules in report.conflicts:
            first = min(rules, key=lambda rule: order.get(rule.id, len(order)))
            shared.setdefault(first.id, []).append(row)
        return shared

    @staticmethod
    def _proof(*, mine: Rule, other: Rule) -> str:
        """Why the two rules overlap, when their conditions prove it."""
        ours = inside(inner=other, outer=mine)
        theirs = inside(inner=mine, outer=other)
        name = f"#{other.id}"
        if ours and theirs:
            return f"this rule and {name} match the same rows: {ours}"
        if ours:
            return f"every row of {name} also matches this rule: {ours}"
        if theirs:
            return f"every row of this rule also matches {name}: {theirs}"
        return ""

    def _because(self, *, row: RowView, mine: Rule, other: Rule) -> None:
        name = f"#{other.id}:"
        width = max(len("this rule:"), len(name))
        self._add(
            (
                "dim",
                f"      {'this rule:':<{width}} {why_rule(rule=mine, row=row)}",
            )
        )
        self._add(
            ("dim", f"      {name:<{width}} {why_rule(rule=other, row=row)}")
        )

    def _outcome_warnings(self, preview: DecisionPreview) -> list[str]:
        warnings = []
        if preview.left:
            warnings.append(f"{len(preview.left)} row(s) left without a rule")
        if preview.double:
            warnings.append(
                f"{len(preview.double)} row(s) still with several rules"
            )
        if preview.rule is None:
            warnings.append("it would still be refused")
        return warnings

    @staticmethod
    def _categories(
        paths: list[str], *, style: str, against: str = ""
    ) -> list[Any]:
        """*paths* once each, in *style*, between commas; a path one letter
        away from *against* has that letter marked."""
        markup: list[Any] = []
        for path in dict.fromkeys(paths):
            if markup:
                markup.append(", ")
            if path:
                markup.extend(
                    marked_against(path, others=[against], style=style)
                )
            else:
                markup.append(("dim", "none"))
        return markup

    def _outcomes(
        self, *, draft: Draft, win: DecisionPreview, give: DecisionPreview
    ) -> None:
        """What each key gives the white and the yellow rows, in the user's
        words: "Get category X if you select W (they had Y)"."""
        target = draft.target or "(the category you type)"
        before = {row.row_id: now for row, now, _after in win.rows}
        had = [
            before[row.row_id][0].target if before[row.row_id] else ""
            for row in win.taken
        ]
        white = len(win.taken) - len(win.moved)
        kept = [rule.target for _row, rule in give.stay]
        # One letter apart from what the other side has: that letter marked.
        target_markup = marked_against(
            target, others=[*had, *kept], style="white_row"
        )
        line: list[Any] = [
            ("legend", "Alt+w: "),
            (
                f"the white rows ({white}) and the white-yellow rows"
                f" ({len(win.moved)}) get "
            ),
            *target_markup,
            "   (they had: ",
            *self._categories(
                sorted(had, key=lambda path: (path != "", path)),
                style="yellow_row",
                against=draft.target,
            ),
            ")",
        ]
        emptied = [
            rule
            for rule in win.conflicting
            if win.kept(rule_id=rule.id)[1] == 0
        ]
        if emptied:
            verb = "books" if len(emptied) == 1 else "book"
            line.append(f"; {rule_ids(emptied)} then {verb} no row any more")
        self._add(line)
        for warning in self._outcome_warnings(win):
            self._add(("conflict", "       ✗ " + warning))
        self._add(
            [
                ("legend", "Alt+y: "),
                f"the white-yellow rows ({len(give.stay)}) keep ",
                *self._categories(
                    kept, style="yellow_row", against=draft.target
                ),
                f"; the white rows ({len(give.taken)}) get ",
                *target_markup,
            ]
        )
        for warning in self._outcome_warnings(give):
            self._add(("conflict", "       ✗ " + warning))
        if draft.target and kept and set(kept) == {draft.target}:
            self._add(
                (
                    "ok",
                    (
                        "Same category either way: Alt+w / Alt+y only decide"
                        " which rule books the white-yellow rows."
                    ),
                )
            )

    def _value_changed(self, *_args: Any) -> None:
        self._schedule_probe()

    def _schedule_probe(self) -> None:
        """Check the rule a moment after the last key, not at every key: the
        letters are on screen at once."""
        self._cancel_probe()
        self._probe_alarm = self.loop.set_alarm_in(
            PROBE_DELAY, lambda *_args: self._run_probe()
        )
        self._verdict(("dim", "… checking the rule"))

    def _cancel_probe(self) -> None:
        if self._probe_alarm is not None:
            self.loop.remove_alarm(self._probe_alarm)
            self._probe_alarm = None

    def _run_probe(self) -> None:
        self._probe_alarm = None
        self._refresh_probe()

    def _flush_probe(self) -> None:
        """A check still to come runs now (before a key that saves, decides or
        moves a row, so it works on the rule as typed)."""
        if self._probe_alarm is not None:
            self._cancel_probe()
            self._refresh_probe()

    def _category_changed(self, *_args: Any) -> None:
        if self._status_about_category:
            self._status_about_category = False
            self.status.set_text("")
        draft = self.draft()
        if (
            self._probe_alarm is None
            and self.previews
            and self.report is not None
            and draft is not None
            and self.report.draft.match == tuple(draft.match)
            and self.report.draft.direction == draft.direction
        ):
            # Only the category changed: the rows each way out moves stay
            # the same; the Alt+w line names the new category.
            self._explain_conflicts(draft=draft, report=self.report)

    def _show_dropdown(self) -> None:
        """The list under the category, then the question about the category's
        spellings when it has several that all exist."""
        markup = self.category.dropdown_text()
        self.spellings = self._spellings_to_ask()
        if self.spellings is not None:
            question = self._spellings_question(self.spellings)
            markup = (
                question
                if markup == [("dim", "")]
                else [*markup, "\n", *question]
            )
        self.matches_text.set_text(markup)
        self._set_legend()

    def _spellings_to_ask(self) -> Spellings | None:
        text = self.category.edit_text.strip()
        if not text:
            return None
        for spellings in self.store.spellings_along(path=text):
            if spellings.paths not in self.kept_apart:
                return spellings
        return None

    def _spellings_question(self, spellings: Spellings) -> list[Any]:
        paths = list(spellings.paths)
        items = [
            marked_against(
                path, others=[o for o in paths if o != path], style="conflict"
            )
            for path in paths
        ]
        lead = "Both " if len(paths) == 2 else ""
        verb = " exist" if len(paths) == 2 else " all exist"
        return [
            ("conflict", lead),
            *joined(items),
            ("conflict", f"{verb}, one letter apart. Collapse into 1 option? "),
            ("legend", "Alt+m"),
            ("conflict", ": pick the one that stays."),
        ]

    # ------------------------------------------------------------ keys
    def _filter(self, keys: list[Any], raw: list[int]) -> list[Any]:
        kept: list[Any] = []
        for key in keys:
            # What the key before changed becomes an undo step.
            cut = self.undo.note()
            if cut:
                self.status.set_text(("conflict", cut))
            if self.collapse_choices:
                self._collapse_key(key)
                continue
            if isinstance(key, str) and (
                key.startswith("meta ") or key == "enter"
            ):
                self._flush_probe()
            if self.retarget_edit is not None:
                # The Alt+g prompt has the keys: Enter saves, Esc stops.
                if key == "meta g":
                    self._start_retarget(step=True)
                elif key == "meta n":
                    self._open_tree(edit=self.retarget_edit)
                elif key in CUT_PART_KEYS or not (
                    isinstance(key, str) and key.startswith("meta ")
                ):
                    kept.append(key)
                continue
            if key in ("meta u", "meta U"):
                self._undo()
                continue
            if key == "meta g":
                self._start_retarget()
            elif key == "meta s":
                self.session.skip()
                self.show_group()
            elif key == "meta w":
                self._accept(win=True)
            elif key == "meta y":
                self._accept(yield_to=True)
            elif key == "meta n":
                self._open_tree()
            elif key == "meta p":
                self.session.previous()
                self.show_group()
            elif key == "meta m":
                self._start_collapse()
            else:
                kept.append(key)
        return kept

    def _unhandled(self, key: Any) -> None:
        if self.retarget_edit is not None:
            if key == "enter":
                self._save_retarget()
            elif key == "esc":
                self._stop_retarget()
                self.status.set_text("")
            return
        if key == "enter":
            if self.pile.focus_position == self.RULE_POS:
                self.pile.focus_position = self.CATEGORY_POS
            else:
                self._accept()
        elif key == "shift tab":
            self.pile.focus_position = (
                self.CATEGORY_POS
                if self.pile.focus_position in (self.RULE_POS, self.LIST_POS)
                else self.RULE_POS
            )
        elif key == "esc":
            self._quit()

    def feed(self, key: str, *, wait: bool = True) -> None:
        """One key as the main loop would deliver it (tests); with *wait* the
        check of the rule a key started runs at once, as if the user paused."""
        for kept in self._filter([key], []):
            if self.loop.widget.keypress((120, 40), kept) is not None:
                self._unhandled(kept)
        if wait:
            self._flush_probe()
        self._show_navigation()

    # ------------------------------------------- keys that move the cursor
    def navigation_keys(self) -> list[tuple[str, str]]:
        """(key, where it takes the cursor) from where the cursor is now:

        shown top right; the keys that decide or edit are in the bottom
        bar.
        """
        if self.collapse_choices:
            return []  # Alt+m: its keys are in the bottom bar
        if self.retarget_edit is not None:
            edit = self.retarget_edit
            keys = [("↓", "next choice")] if edit.can_step(1) else []
            if edit.can_step(-1):
                keys.append(("↑", "choice before"))
            return keys
        position = self.pile.focus_position
        if position == self.RULE_POS and self.lines:
            return self._rule_navigation()
        if position == self.CATEGORY_POS:
            return self._category_navigation()
        if position == self.LIST_POS:
            return [("↑↓", "rows"), ("⇧⇥", "category")]
        return []

    def _rule_navigation(self) -> list[tuple[str, str]]:
        index = self.line_index
        line = self.lines[index]
        part = line.part
        if part in ("field", "op"):
            keys = [("↑↓", f"pick {part}")]
            if part == "op":
                keys.append(("←", "field"))
            keys.append(("→", "op" if part == "field" else "value"))
            keys.append(("⏎", "value"))
            return keys
        minus = line.minus.enabled
        if part == "value":
            keys = [("←", "op"), ("→", "− / + icons" if minus else "+ icon")]
        elif part == "minus":
            keys = [("←", "value"), ("→", "+ icon")]
        else:
            keys = [("←", "− icon" if minus else "value")]
        if index > 0:
            keys.append(("↑", "line above"))
        last = index == len(self.lines) - 1
        keys.append(("↓", "category" if last else "line below"))
        keys.append(("⇧⇥", "category"))
        if part == "value":
            keys.append(("⏎", "category"))
        return keys

    def _category_navigation(self) -> list[tuple[str, str]]:
        category = self.category
        keys: list[tuple[str, str]] = []
        if category.can_step(1):
            keys.append(("↓", "next choice"))
        elif any(self.row_walker.selectable):
            keys.append(("↓", "rows"))
        if category.can_step(-1):
            typed = category.highlighted == 0
            keys.append(("↑", "as it was" if typed else "choice before"))
        else:
            keys.append(("↑", "rule"))
        keys.append(("⇧⇥", "rule"))
        return keys

    def _show_navigation(self) -> None:
        """The keys that move the cursor, top right, one a line: icon, key,
        where it takes the cursor (``⇧⇥ Shift+Tab rule``)."""
        self.navigation.set_text(
            key_list(
                [
                    (KEY_NAMES[icon], place)
                    for icon, place in self.navigation_keys()
                ]
            )
        )

    # --------------------------------------------------------- actions
    def _add_line(self, after: ConditionLine) -> None:
        """+: an ``and`` condition under *after*, the cursor in its value (←
        reaches its field and op)."""
        if self.group is None:
            return
        field, op = NEW_CONDITION
        at = (
            self.lines.index(after) + 1
            if after in self.lines
            else len(self.lines)
        )
        lines = list(self.lines)
        lines.insert(at, self._new_line(field=field, op=op, value=""))
        self._set_lines(lines, focus=at)
        self.pile.focus_position = self.RULE_POS
        self.status.set_text(
            (
                "ok",
                (
                    "Added an 'and' condition: type its value (← for its field"
                    " and op)."
                ),
            )
        )
        self._refresh_probe()

    def _remove_line(self, line: ConditionLine) -> None:
        """−: this condition goes (a rule keeps at least one)."""
        if len(self.lines) <= 1 or line not in self.lines:
            self.status.set_text(
                ("conflict", "A rule needs at least one condition.")
            )
            return
        at = self.lines.index(line)
        lines = [other for other in self.lines if other is not line]
        self._set_lines(lines, focus=max(at - 1, 0))
        self.lines[self.line_index].focus_value()
        self.status.set_text(("ok", "Removed the condition."))
        self._refresh_probe()

    def _accept(self, *, win: bool = False, yield_to: bool = False) -> None:
        draft = self.draft()
        if draft is None:
            self.status.set_text(("conflict", "The rule needs a value."))
            return
        if not draft.target:
            self._category_status(
                ("conflict", "Type a category (Alt+n creates a new one).")
            )
            self.pile.focus_position = self.CATEGORY_POS
            return
        if not self.store.exists(path=draft.target):
            self._category_status(self._unknown_category(draft.target))
            return
        conflicting: list[Rule] = []
        if yield_to:
            conflicting = self.session.probe(draft=draft).conflicting_rules()
            draft = self.session.yielded(draft=draft)
        result = self.session.accept(draft=draft, win=win)
        if not result.ok:
            self._refresh_probe()
            self.status.set_text(
                (
                    "conflict",
                    (
                        f"Not saved: {len(result.probe.conflicts)} row(s)"
                        " would get a second rule (the red banner): Alt+w"
                        " this rule wins, Alt+y it yields, or change the"
                        " rule."
                    ),
                )
            )
            return
        saved = self._saved_message(result=result, yielded_to=conflicting)
        self.show_group()
        self.status.set_text(("ok", saved))

    def _unknown_category(self, path: str) -> list[Any]:
        """Unknown category; the one a letter away, when there is one."""
        near = self.category.near
        if not near:
            return [
                ("conflict", f"Unknown category {path!r}: Alt+n creates it.")
            ]
        difference = letter_difference(a=path.lower(), b=near[0])
        where = (
            "↓ fills it in"
            if self.category.near_first()
            else "it is in the list under the category"
        )
        return [
            ("conflict", f"Unknown category {path!r} (you typed "),
            *self.category.typed_letter(path=near[0]),
            ("conflict", "); one letter off, it exists: "),
            *marked(
                near[0],
                span=difference[1] if difference is not None else None,
                style="conflict",
            ),
            ("conflict", f" ({where}). Alt+n creates {path!r}."),
        ]

    def _rows_of(self, rule: Rule) -> int:
        return self.session.rows_of(rule_id=rule.id)

    def _saved_message(
        self, *, result: AcceptResult, yielded_to: list[Rule]
    ) -> str:
        """What changed: the rule saved, the rules narrowed (and what they
        keep) or yielded to."""
        rule = result.rule
        assert rule is not None
        text = (
            f"Saved rule {rule_sentence(rule)}"
            f" (takes {len(result.probe.matched)} row(s))"
        )
        if result.narrowed:
            kept = ", ".join(
                f"#{r.id} keeps {self._rows_of(r)} row(s)"
                for r in result.narrowed
            )
            text += f"; {len(result.narrowed)} rule(s) narrowed: {kept}"
        if yielded_to:
            kept = ", ".join(
                f"#{r.id} keeps its {self._rows_of(r)} row(s)"
                for r in yielded_to
            )
            text += f"; yields to {len(yielded_to)} rule(s): {kept}"
        return text

    def _category_status(self, markup: Any) -> None:
        """A status about the category typed: it goes when the category is
        changed, so it never speaks about a category that is not there."""
        self.status.set_text(markup)
        self._status_about_category = True

    def _open_tree(self, *, edit: CategoryEdit | None = None) -> None:
        def use(path: str) -> None:
            self.loop.widget = self.frame
            if edit is not None:  # the Alt+g prompt
                edit.take(text=path)
                return
            self.category.take(text=path)
            self.pile.focus_position = self.CATEGORY_POS
            self._category_status(
                (
                    "ok",
                    f"Category {path}: press Enter to store, Alt+n to change.",
                )
            )

        def cancel() -> None:
            self.loop.widget = self.frame

        self.loop.widget = CategoryTreeScreen(
            store=self.store,
            typed_text=(edit or self.category).edit_text,
            on_use=use,
            on_cancel=cancel,
        )

    # ------------------------------------- Alt+g: the other rule's category
    def _start_retarget(self, *, step: bool = False) -> None:
        """A prompt in the bottom bar for another category of the first other
        rule (Alt+g again: the next one), filled in with its category now."""
        report = self.report
        others = (
            report.conflicting_rules()
            if report is not None and not report.is_one_hot
            else []
        )
        if not others:
            self.status.set_text(
                (
                    "conflict",
                    (
                        "Alt+g gives another rule's rows another category, when"
                        " this rule overlaps that rule."
                    ),
                )
            )
            return
        index = 0
        if step and self.retarget_rule is not None:
            ids = [rule.id for rule in others]
            if self.retarget_rule.id in ids:
                index = (ids.index(self.retarget_rule.id) + 1) % len(others)
        self._stop_retarget()
        rule = others[index]
        rows = self.previews[WIN].kept(rule_id=rule.id)[0]
        edit = CategoryEdit(
            store=self.store,
            on_filtered=lambda: self.retarget_matches.set_text(
                edit.dropdown_text()
            ),
        )
        more = ", Alt+g next rule" if len(others) > 1 else ""
        edit.set_caption(
            (
                "legend",
                f"Category for #{rule.id} ({rows} row(s){more}): ",
            )
        )
        edit.take(text=rule.target)
        self.retarget_edit = edit
        self.retarget_rule = rule
        options = self.footer.options()
        self.footer.contents[0:0] = [
            (urwid.AttrMap(edit, "input"), options),
            (self.retarget_matches, options),
        ]
        self.footer.focus_position = 0
        self.frame.focus_position = "footer"
        self.status.set_text(
            (
                "ok",
                (
                    "Enter saves the category for every row of"
                    f" #{rule.id}, Esc stops (Tab completes, Alt+n tree)."
                ),
            )
        )

    def _stop_retarget(self) -> None:
        if self.retarget_edit is None:
            return
        self.footer.contents[0:2] = []
        self.retarget_matches.set_text("")
        self.retarget_edit = None
        self.frame.focus_position = "body"

    def _save_retarget(self) -> None:
        edit, rule = self.retarget_edit, self.retarget_rule
        if edit is None or rule is None:
            return
        path = edit.edit_text.strip()
        if not self.store.exists(path=path):
            self.status.set_text(
                ("conflict", f"Unknown category {path!r}: Alt+n creates it.")
            )
            return
        self._stop_retarget()
        if path == rule.target:
            self.status.set_text(("ok", f"#{rule.id} keeps {path}."))
            return
        rows = self.previews[WIN].kept(rule_id=rule.id)[0]
        changed = self.session.retarget(rule_id=rule.id, target=path)
        self.retarget_rule = changed
        self._refresh_probe()
        self.status.set_text(
            (
                "ok",
                (
                    f"#{rule.id} now gives its {rows} row(s) {path} (was"
                    f" {rule.target})."
                ),
            )
        )

    # ------------------------------ Alt+m: collapse spellings into one
    def _usage(self, path: str) -> tuple[int, int]:
        """How many rules give *path* or a category under it, and their
        rows."""
        ids = {
            rule.id
            for rule in self.session.store.rules
            if not rule.is_account_target
            and (rule.target == path or rule.target.startswith(f"{path}:"))
        }
        rows = self.session.rows_of_rules(rule_ids=ids) if ids else 0
        return len(ids), rows

    def _start_collapse(self) -> None:
        """The spellings of the category, most used first, in the bottom
        bar: ↑ / ↓ pick the one that stays, Enter collapses, Esc keeps them
        apart."""
        spellings = self.spellings
        if spellings is None or self.retarget_edit is not None:
            self.status.set_text(
                (
                    "conflict",
                    (
                        "Alt+m collapses the spellings of the category, when"
                        " several one letter apart all exist."
                    ),
                )
            )
            return
        usage = {path: self._usage(path) for path in spellings.paths}
        self.collapse_choices = sorted(
            spellings.paths,
            key=lambda path: (-usage[path][1], -usage[path][0], path),
        )
        self._usage_of = usage
        self.collapse_index = 0
        self.footer.contents[0:0] = [
            (self.collapse_text, self.footer.options())
        ]
        self._show_collapse()
        self._set_legend()
        self.status.set_text("")

    def _show_collapse(self) -> None:
        chosen = self.collapse_choices[self.collapse_index]
        width = max(len(path) for path in self.collapse_choices)
        markup: list[Any] = [
            (
                "legend",
                (
                    "Collapse into 1 option? Pick the one that stays (↑/↓,"
                    " Enter); the rules and sub-categories of the others"
                    " move to it. Esc: keep them apart."
                ),
            )
        ]
        for index, path in enumerate(self.collapse_choices):
            rules, rows = self._usage_of[path]
            picked = index == self.collapse_index
            style = "choice_focus" if picked else None
            used = f"{rules} rule(s), {rows} row(s)" if rules else "no rule"
            markup.append("\n")
            markup.append((style, " ▸ ") if picked else "   ")
            markup.extend(
                marked_against(
                    path, others=[] if picked else [chosen], style=style
                )
            )
            pad = " " * (width - len(path) + 3)
            markup.append(
                (style, f"{pad}{used}") if style else ("dim", f"{pad}{used}")
            )
        self.collapse_text.set_text(markup)

    def _stop_collapse(self) -> None:
        if not self.collapse_choices:
            return
        self.collapse_choices = []
        self.footer.contents[0:1] = []
        self.collapse_text.set_text("")
        self._set_legend()

    def _collapse_key(self, key: Any) -> None:
        """The keys while the spellings are listed: every other key does
        nothing."""
        count = len(self.collapse_choices)
        if key in ("up", "down"):
            step = -1 if key == "up" else 1
            self.collapse_index = (self.collapse_index + step) % count
            self._show_collapse()
        elif key == "enter":
            self._collapse(keep=self.collapse_choices[self.collapse_index])
        elif key == "esc":
            spellings = self.spellings
            self._stop_collapse()
            if spellings is not None:
                self.kept_apart.add(spellings.paths)
                names = ", ".join(spellings.paths)
                self._show_dropdown()
                self.status.set_text(
                    (
                        "ok",
                        f"Kept apart: {names} (not asked again this session).",
                    )
                )

    def _collapse(self, *, keep: str) -> None:
        """The other spellings into *keep*: their sub-categories are added
        under *keep*, their rules get *keep* instead, then they are removed
        from the categories (in that order: a step that fails leaves the
        categories a rule needs)."""
        drop = [path for path in self.collapse_choices if path != keep]
        self._stop_collapse()
        self.collapses += 1
        moved: list[str] = []
        try:
            for path in drop:
                moved += self.store.merge_into(source=path, target=keep)
        except (CategorySaveError, ValueError, OSError) as error:
            self.status.set_text(("conflict", f"Nothing collapsed: {error}"))
            return
        renamed: list[Rule] = []
        try:
            for path in drop:
                renamed += self.session.rename_category(old=path, new=keep)
        except Exception as error:  # the rules file: the old names stay
            self.status.set_text(
                (
                    "conflict",
                    (
                        f"The rules could not be saved ({error}): {keep} has"
                        " the sub-categories of the others, which stay."
                    ),
                )
            )
            self._refresh_probe()
            return
        kept_apart: list[str] = []
        for path in drop:
            try:
                self.store.remove(path=path)
            except (CategorySaveError, ValueError, OSError):
                kept_apart.append(path)
        text = self.category.edit_text.strip()
        for path in drop:
            if text == path or text.startswith(f"{path}{SEPARATOR}"):
                cut = len(path)
                text = keep + text[cut:]
                if self.category.prefilled:
                    self.category.set_prefill(text=text)
                else:
                    self.category.take(text=text)
        self._refresh_probe()
        self._show_dropdown()
        message = (
            f"Collapsed {', '.join(drop)} into {keep}: {len(renamed)} rule(s)"
            f" renamed, {len(moved)}"
            f" sub-categor{'y' if len(moved) == 1 else 'ies'} added under it."
        )
        if kept_apart:
            message += (
                f" Could not remove {', '.join(kept_apart)} from the"
                " categories."
            )
        self.status.set_text(("conflict" if kept_apart else "ok", message))

    def _undo(self) -> None:
        """Alt+u: take the last change back; a saved rule comes back on its
        group, as it was saved, to be changed."""
        if self.loop.widget is not self.frame:
            return  # the category tree is open
        label = self.undo.undo()
        if label is None:
            self.status.set_text(("conflict", "Nothing to undo."))
            return
        self.status.set_text(
            ("ok", f"Undone: {label} (Alt+u again goes further back).")
        )
        self._show_navigation()  # the keys of where the cursor is now

    def _finish(self) -> None:
        self.finished = True
        self.title.set_text(("title", " Every transaction is categorised "))
        self._quit()

    def _quit(self) -> None:
        if self._on_exit is not None:
            self._on_exit()
        raise urwid.ExitMainLoop()

    def run(self) -> None:
        if self.finished:
            return
        try:
            self.loop.run()
        except urwid.ExitMainLoop:
            pass
