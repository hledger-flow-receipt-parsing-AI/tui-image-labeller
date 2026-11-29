"""The new-category screen: the whole category tree, so the user sees what
already exists, with a deliberate way to add a category under any node.

While adding, the category typed is in the tree itself, where it will be:
the branches and the leaf it creates are highlighted, nothing else is.
"""

from dataclasses import dataclass
from typing import Any, Callable, List, Optional, Set, Tuple

import urwid
from typeguard import typechecked

from tui_labeller.categories.category_store import (
    CUT_PART_KEYS,
    SEPARATOR,
    AdditionPlan,
    CategoryStore,
    cut_to_separator,
)
from tui_labeller.categories.category_yaml import CategorySaveError

ROOT = ""
ROOT_LABEL = "(top level)"
PAGE_ROWS = 10
ATTR_CURSOR = "dropdown_selected"
# While adding: the categories that Enter creates, and the typing cursor.
ATTR_NEW = "new_category"
ATTR_TYPING = "new_category_cursor"
BROWSING_LEGEND = (
    "Up/Down move   Right/Left open/close   n new child here\n"
    "Enter use this category   Esc back"
)
ADDING_LEGEND = "Enter create   Esc stop adding"
_EDIT_KEYS = ("backspace", "delete", "left", "right", "home", "end")


@dataclass(frozen=True)
class TreeRow:
    path: str
    depth: int
    has_children: bool
    expanded: bool


@typechecked
def visible_tree_rows(
    *, store: CategoryStore, expanded: Set[str]
) -> List[TreeRow]:
    """The rows to draw: the root row, then every category whose ancestors
    are all expanded, children alphabetical."""
    rows: List[TreeRow] = [
        TreeRow(
            path=ROOT,
            depth=0,
            has_children=bool(store.children(path=ROOT)),
            expanded=True,
        )
    ]

    def walk(parent: str, depth: int) -> None:
        for name in store.children(path=parent):
            path = f"{parent}{SEPARATOR}{name}" if parent else name
            has_children = bool(store.children(path=path))
            is_open = has_children and path in expanded
            rows.append(
                TreeRow(
                    path=path,
                    depth=depth,
                    has_children=has_children,
                    expanded=is_open,
                )
            )
            if is_open:
                walk(path, depth + 1)

    walk(ROOT, 1)
    return rows


@typechecked
def _row_lead(*, row: TreeRow, is_cursor: bool) -> str:
    """What stands before the name: the cursor marker, the indentation and
    the open / closed icon of a branch."""
    marker = "> " if is_cursor else "  "
    if row.path == ROOT:
        return marker
    icon = "  "
    if row.has_children:
        icon = "- " if row.expanded else "+ "
    return f"{marker}{'    ' * (row.depth - 1)}{icon}"


@typechecked
def _row_name(*, row: TreeRow) -> str:
    return ROOT_LABEL if row.path == ROOT else row.path.split(SEPARATOR)[-1]


@typechecked
def _row_label(*, row: TreeRow, is_cursor: bool) -> str:
    return f"{_row_lead(row=row, is_cursor=is_cursor)}{_row_name(row=row)}"


@typechecked
def _typing_markup(*, name: str, at: int, style: Optional[str]) -> List[Any]:
    """*name* in *style* with the typing cursor on letter *at* (a space after
    the name when *at* is at its end)."""
    after = at + 1
    letter = name[at:after] or " "
    parts: List[Any] = [
        (style, name[:at]),
        (ATTR_TYPING, letter),
        (style, name[after:]),
    ]
    return [part for part in parts if part[1]]


class CategoryTreeScreen(urwid.WidgetWrap):
    """Full-screen tree of the categories.

    Browsing: arrows move and open/close branches, Enter uses the
    highlighted category, ``n`` adds a child under it, Esc goes back.
    Adding: type the new part (``:`` creates several levels), Enter creates
    it and reports it through *on_use*.

    Every key is consumed: the questionnaire behind this screen must not
    see any of them.
    """

    @typechecked
    def __init__(
        self,
        *,
        store: CategoryStore,
        typed_text: str,
        on_use: Callable[[str], Any],
        on_cancel: Callable[[], Any],
    ) -> None:
        self.store = store
        self._on_use = on_use
        self._on_cancel = on_cancel
        self.expanded: Set[str] = set()
        self.cursor_path: str = ROOT
        self.adding: bool = False
        self.status: str = ""
        # What is typed while adding (shown in the tree, not on its own).
        self.input = urwid.Edit("")

        self._walker = urwid.SimpleFocusListWalker([])
        self._hint = urwid.Text("")
        self._legend = urwid.Text("")
        self._footer = urwid.Pile([])
        self._frame = urwid.Frame(
            body=urwid.ListBox(self._walker),
            header=urwid.Pile(
                [
                    urwid.Text(("navigation", "New category")),
                    urwid.Divider("─"),
                ]
            ),
            footer=self._footer,
        )
        super().__init__(self._frame)

        # Start at the deepest existing part of what was typed in the
        # field; whatever follows it is what the user wants to add.
        existing, remainder = store.deepest_existing_ancestor(
            path=typed_text.replace("*", "")
        )
        self.cursor_path = existing
        self._expand_to(path=existing)
        if remainder:
            self.adding = True
            self.input.set_edit_text(remainder)
            self.input.set_edit_pos(len(remainder))
        self._refresh()

    def selectable(self) -> bool:
        return True

    def mouse_event(self, *_args: Any, **_kwargs: Any) -> bool:
        """Keyboard only: a click must not move focus inside the frame."""
        return True

    # ------------------------------------------------------------- state

    def _expand_to(self, *, path: str) -> None:
        """Open *path* and all its ancestors."""
        if not path:
            return
        segments = path.split(SEPARATOR)
        for end in range(1, len(segments) + 1):
            self.expanded.add(SEPARATOR.join(segments[:end]))

    def _rows(self) -> List[TreeRow]:
        return visible_tree_rows(store=self.store, expanded=self.expanded)

    def _cursor_index(self, *, rows: List[TreeRow]) -> int:
        for index, row in enumerate(rows):
            if row.path == self.cursor_path:
                return index
        return 0

    def _plan(self) -> AdditionPlan:
        return self.store.plan_addition(
            parent=self.cursor_path, text=self.input.edit_text
        )

    def _refresh(self) -> None:
        footer: List[urwid.Widget] = [urwid.Divider("─")]
        if self.adding:
            self._show_adding()
        else:
            self._show_browsing()
            where = self.cursor_path or ROOT_LABEL
            self._hint.set_text(f"n: add a category under {where}")
            footer += [self._hint, urwid.Divider("─")]
        legend: List[Any] = []
        if self.status:
            legend += [("error", self.status), "\n"]
        legend.append(ADDING_LEGEND if self.adding else BROWSING_LEGEND)
        self._legend.set_text(legend)
        footer.append(urwid.AttrMap(self._legend, "navigation"))
        self._footer.contents = [
            (widget, self._footer.options()) for widget in footer
        ]
        self._frame.focus_position = "body"

    def _show_browsing(self) -> None:
        rows = self._rows()
        index = self._cursor_index(rows=rows)
        self.cursor_path = rows[index].path
        self._walker[:] = [
            urwid.AttrMap(
                urwid.Text(
                    _row_label(row=row, is_cursor=position == index),
                    wrap="clip",
                ),
                ATTR_CURSOR if position == index else None,
            )
            for position, row in enumerate(rows)
        ]
        self._walker.set_focus(index)

    def _typed_paths(self) -> Tuple[List[str], str, int]:
        """The paths along what is typed (from the node it is added under), the
        path of the part the typing cursor is in ('' for a part not typed yet,
        after a ``:``) and where in that part the cursor is."""
        text = self.input.edit_text.lower()
        position = self.input.edit_pos
        parts = text.split(SEPARATOR)
        index = text[:position].count(SEPARATOR)
        at = position - (text.rfind(SEPARATOR, 0, position) + 1)
        paths: List[str] = []
        walked = self.cursor_path
        typing = ""
        for number, part in enumerate(parts):
            if part:
                walked = f"{walked}{SEPARATOR}{part}" if walked else part
                paths.append(walked)
            if number == index:
                typing = walked if part else ""
        return paths, typing, at

    def _show_adding(self) -> None:
        """The tree as it will be: the categories Enter creates are in it,
        highlighted (the typing cursor in the part being typed); what
        exists already looks as always."""
        paths, typing, at = self._typed_paths()
        end = paths[-1] if paths else self.cursor_path
        view = self.store.with_path(path=end) if paths else self.store
        new = {path for path in paths if not self.store.exists(path=path)}
        expanded = set(self.expanded)
        self._expand_into(expanded=expanded, path=self.cursor_path)
        for path in paths[:-1]:
            expanded.add(path)
        rows = visible_tree_rows(store=view, expanded=expanded)
        # A part not typed yet (just after a ``:``): an empty new row under
        # the last part typed, with the cursor in it.
        after_colon = typing == "" and self.input.edit_text[
            : self.input.edit_pos
        ].endswith(SEPARATOR)
        widgets: List[urwid.Widget] = []
        focus = 0
        for row in rows:
            name = _row_name(row=row)
            style = ATTR_NEW if row.path in new else None
            markup: List[Any] = [_row_lead(row=row, is_cursor=False)]
            if row.path == typing and typing:
                markup += _typing_markup(name=name, at=at, style=style)
                focus = len(widgets)
            else:
                markup.append((style, name) if style else name)
            widgets.append(urwid.Text(markup, wrap="clip"))
            if after_colon and row.path == end:
                lead = _row_lead(
                    row=TreeRow(
                        path="-",
                        depth=row.depth + 1,
                        has_children=False,
                        expanded=False,
                    ),
                    is_cursor=False,
                )
                focus = len(widgets)
                widgets.append(
                    urwid.Text([lead, (ATTR_TYPING, " ")], wrap="clip")
                )
        self._walker[:] = widgets
        self._walker.set_focus(focus)

    @staticmethod
    def _expand_into(*, expanded: Set[str], path: str) -> None:
        if not path:
            return
        segments = path.split(SEPARATOR)
        for stop in range(1, len(segments) + 1):
            expanded.add(SEPARATOR.join(segments[:stop]))

    # -------------------------------------------------------------- keys

    def keypress(self, size: Tuple[int, int], key: str) -> None:
        if self.adding:
            self._adding_key(maxcol=size[0], key=key)
        else:
            self._browsing_key(key=key)
        return None

    def _browsing_key(self, *, key: str) -> None:
        rows = self._rows()
        index = self._cursor_index(rows=rows)
        row = rows[index]
        last = len(rows) - 1
        if key == "esc":
            self._on_cancel()
            return
        if key == "enter":
            if row.path != ROOT:
                self._on_use(row.path)
            return
        if key == "n":
            self.adding = True
            self._expand_to(path=row.path)
        elif key == "up":
            index = max(0, index - 1)
        elif key == "down":
            index = min(last, index + 1)
        elif key == "page up":
            index = max(0, index - PAGE_ROWS)
        elif key == "page down":
            index = min(last, index + PAGE_ROWS)
        elif key == "home":
            index = 0
        elif key == "end":
            index = last
        elif key == "right":
            if row.has_children and not row.expanded:
                self.expanded.add(row.path)
            elif row.has_children:
                index = min(last, index + 1)
        elif key == "left":
            if row.path != ROOT and row.expanded:
                self.expanded.discard(row.path)
            elif row.path != ROOT:
                parent = SEPARATOR.join(row.path.split(SEPARATOR)[:-1])
                index = next(
                    position
                    for position, other in enumerate(rows)
                    if other.path == parent
                )
        else:
            return
        self.cursor_path = rows[index].path
        self._refresh()

    def _adding_key(self, *, maxcol: int, key: str) -> None:
        if key == "esc":
            self.adding = False
            self.input.set_edit_text("")
            self.status = ""
            self._refresh()
            return
        if key == "enter":
            self._confirm_addition()
            return
        before = (self.input.edit_text, self.input.edit_pos)
        if key in _EDIT_KEYS:
            self.input.keypress((maxcol,), key)
        elif key in CUT_PART_KEYS:
            position = self.input.edit_pos
            self.input.set_edit_text(
                cut_to_separator(text=self.input.edit_text, position=position)
            )
            self.input.set_edit_pos(position)
        elif len(key) == 1:
            character = key.lower()
            if character.isascii() and (
                character.isalnum() or character in f"_{SEPARATOR}"
            ):
                self.input.keypress((maxcol,), character)
        if (self.input.edit_text, self.input.edit_pos) != before:
            self.status = ""
            self._refresh()
        elif self.status and len(key) == 1:
            self.status = ""
            self._refresh()

    def _confirm_addition(self) -> None:
        plan = self._plan()
        if plan.error is not None:
            return
        if plan.already_exists:
            self._on_use(plan.full_path)
            return
        try:
            self.store.add(path=plan.full_path)
        except (CategorySaveError, ValueError, OSError) as error:
            # Nothing was written; keep the screen so the user can retry.
            self.status = f"Could not save: {error}"
            self._refresh()
            return
        self._on_use(plan.full_path)
