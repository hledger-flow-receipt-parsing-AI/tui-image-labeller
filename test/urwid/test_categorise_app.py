"""The transaction categorisation screen, driven key by key.

All payees, descriptions and categories are invented.
"""

from pathlib import Path
from typing import List

import pytest
import urwid
from hledger_core.categorisation.rules import (
    CategorisationSession,
    Condition,
    RowView,
    Rule,
    RuleStore,
)

from tui_labeller.categories.category_store import CategoryStore
from tui_labeller.tuis.urwid.category_question.CategoryTreeScreen import (
    CategoryTreeScreen,
)
from tui_labeller.tuis.urwid.transactions.categorise_app import (
    CategoriseApp,
    CategoryEdit,
    TwoColourRow,
)


def row(
    row_id: str,
    *,
    payee: str,
    description: str = "pas",
    amount: float = 5.0,
    direction: str = "debit",
) -> RowView:
    return RowView(
        row_id=row_id,
        direction=direction,
        payee=payee,
        description=description,
        counter_account="",
        own_account="alex:examplebank:checking",
        amount=amount,
        date="2026-03-01-00-00-00",
    )


ROWS = [
    row("a", payee="Voorbeeld Supermarkt"),
    row("b", payee="Voorbeeld Supermarkt"),
    row("c", payee="Bakker Jansen", description="brood"),
    row(
        "d",
        payee="Werkgever",
        description="salaris",
        amount=-900.0,
        direction="credit",
    ),
]
CATEGORIES = {
    "groceries": {"voorbeeld": {}, "bakker": {}},
    "income": {"salary": {}},
}


def _store(tmp_path: Path, rules: List[Rule] = ()) -> RuleStore:
    return RuleStore(rules=rules, path=str(tmp_path / "rules.yaml"))


def _app(
    tmp_path: Path, *, rules: List[Rule] = (), suggest=None
) -> CategoriseApp:
    session = CategorisationSession(
        store=_store(tmp_path, rules), rows=ROWS, suggest=suggest
    )
    return CategoriseApp(
        session=session,
        category_store=CategoryStore(hierarchy=dict(CATEGORIES)),
        model_note="(no model)",
    )


def _type(app: CategoriseApp, text: str) -> None:
    for char in text:
        app.feed(char)


def _text(widget) -> str:
    return widget.get_text()[0]


def _rule(app: CategoriseApp) -> str:
    """The rule as the screen shows it: every condition line."""
    return "\n".join(line.shown() for line in app.lines)


def _takes(app: CategoriseApp) -> str:
    return _text(app.takes_text)


def _verdict(app: CategoriseApp) -> str:
    return _text(app.verdict_text)


def _explanation(app: CategoriseApp) -> str:
    """The text under the red banner."""
    return "\n".join(w.get_text()[0] for w, _ in app.conflict_pile.contents)


class TestScreen:
    def test_shows_the_largest_group_first_with_its_draft(self, tmp_path):
        app = _app(tmp_path)
        assert "group 1/3, 4 row(s) left" in _text(app.title)
        assert "payee 'Voorbeeld Supermarkt': 2 expense row(s)" in _text(
            app.group_text
        )
        assert app.lines[0].edit_text == "Voorbeeld Supermarkt"
        assert (
            "Rule:     expense where ‹payee› ‹contains› Voorbeeld Supermarkt"
            == _rule(app)
        )
        assert "Takes 2 uncategorised row(s):" in _takes(app)
        assert "✓ one-hot" in _verdict(app)
        assert len(app.list_rows()) == 2
        assert "none (no model)" in _text(app.suggestions_text)

    def test_typing_a_category_and_enter_saves_the_rule(self, tmp_path):
        app = _app(tmp_path)
        _type(app, "groceries:voorbeeld")
        app.feed("enter")
        store = app.session.store
        assert len(store) == 1
        assert store.rules[0].target == "groceries:voorbeeld"
        assert store.rules[0].match == (
            Condition(
                field="payee", op="contains", value="Voorbeeld Supermarkt"
            ),
        )
        assert (tmp_path / "rules.yaml").exists()
        assert "Saved rule #1" in _text(app.status)
        assert "group 1/2, 2 row(s) left" in _text(app.title)

    def test_unknown_category_is_refused(self, tmp_path):
        app = _app(tmp_path)
        _type(app, "groceries:nope")
        app.feed("enter")
        assert len(app.session.store) == 0
        assert "Unknown category" in _text(app.status)

    def test_prefilled_suggestion_is_accepted_with_one_enter(self, tmp_path):
        app = _app(
            tmp_path,
            suggest=lambda g: [
                ("groceries:voorbeeld", 0.9),
                ("groceries:bakker", 0.05),
            ],
        )
        assert app.category.edit_text == "groceries:voorbeeld"
        assert "groceries:voorbeeld (90%)" in _text(app.suggestions_text)
        assert "Alt+" not in _text(app.suggestions_text)
        app.feed("enter")
        assert app.session.store.rules[0].target == "groceries:voorbeeld"

    def test_first_key_replaces_the_prefill(self, tmp_path):
        app = _app(tmp_path, suggest=lambda g: [("groceries:voorbeeld", 0.9)])
        _type(app, "inc")
        assert app.category.edit_text == "inc"
        assert "income" in _text(app.matches_text)

    def test_the_removed_alt_keys_do_nothing(self, tmp_path):
        app = _app(
            tmp_path,
            suggest=lambda g: [
                ("groceries:voorbeeld", 0.6),
                ("groceries:bakker", 0.3),
            ],
        )
        before = _rule(app)
        for key in ("meta a", "meta b", "meta f", "meta o", "meta i"):
            app.feed(key)
        app.feed("meta r")
        app.feed("meta x")
        assert len(app.session.store) == 0
        assert _rule(app) == before
        assert len(app.lines) == 1

    def test_down_fills_in_the_match_and_enter_saves_it(self, tmp_path):
        app = _app(tmp_path)
        _type(app, "bak")
        assert app.category.matches == ["groceries:bakker"]
        app.feed("down")  # fills it in at once
        assert app.category.edit_text == "groceries:bakker"
        assert len(app.session.store) == 0
        app.feed("enter")  # saves it
        assert app.session.store.rules[0].target == "groceries:bakker"

    def test_shift_tab_edits_the_value_and_the_probe_follows(self, tmp_path):
        app = _app(tmp_path)
        app.feed("shift tab")
        assert app.pile.focus_position == app.RULE_POS
        for _ in range(len("Voorbeeld Supermarkt")):
            app.feed("backspace")
        _type(app, "Supermarkt")
        assert "Takes 2 uncategorised" in _takes(app)
        _type(app, "x")
        assert "matches no transaction" in _verdict(app)

    def test_left_reaches_the_op_and_the_field_up_down_pick(self, tmp_path):
        app = _app(tmp_path)
        app.feed("shift tab")
        line = app.lines[0]
        app.feed("home")
        app.feed("left")  # from the start of the value: the op
        assert line.part == "op"
        canvas = line.render((120,), focus=True)
        dropdown = "\n".join(row.decode() for row in canvas.text[1:])
        assert "contains" in dropdown and "starts_with" in dropdown
        app.feed("down")
        assert line.op == "starts_with"
        app.feed("left")  # the field
        assert line.part == "field"
        app.feed("down")
        assert line.field == "description"
        assert "‹description› ‹starts_with›" in _rule(app)
        app.feed("up")
        assert line.field == "payee"
        app.feed("enter")  # the pick is made: back to the value
        assert line.part == "value"
        assert app.pile.focus_position == app.RULE_POS
        # Without focus the dropdown is gone.
        app.feed("shift tab")
        assert line.rows((120,), focus=False) == 1

    def test_skip_shows_the_next_group_and_comes_back_later(self, tmp_path):
        app = _app(tmp_path)
        app.feed("meta s")
        assert "group 1/3" in _text(app.title)
        assert "Bakker Jansen" in _text(app.group_text)
        app.feed("meta p")  # the skipped group sits at the end
        assert "Voorbeeld Supermarkt" in _text(app.group_text)

    def test_conflict_is_refused_until_alt_w(self, tmp_path):
        broad = Rule(
            id=1,
            direction="debit",
            match=(Condition(field="text", op="contains", value="pas"),),
            target="groceries:bakker",
        )
        app = _app(tmp_path, rules=[broad])
        # Only the credit row and the bakker row are uncategorised now; make
        # the draft reach into the rows rule #1 covers.
        assert "Bakker Jansen" in _text(app.group_text) or "Werkgever" in _text(
            app.group_text
        )
        while "Bakker Jansen" not in _text(app.group_text):
            app.feed("meta s")
        app.feed("shift tab")
        for _ in range(len("Bakker Jansen")):
            app.feed("backspace")
        _type(app, "a")  # 'a' is in every payee: conflicts with rule #1
        assert "NOT ONE-HOT" in _verdict(app)
        assert "Alt+w: " in _explanation(app)
        # No condition proves the overlap: a row shows why both match.
        assert "this rule: payee 'Voorbeeld Supermarkt' contains 'a'" in (
            _explanation(app)
        )
        assert "#1:        description 'pas' contains 'pas'" in (
            _explanation(app)
        )
        app.feed("shift tab")
        _type(app, "groceries:voorbeeld")
        app.feed("enter")
        assert len(app.session.store) == 1
        assert "Not saved" in _text(app.status)
        app.feed("meta w")
        assert len(app.session.store) == 2
        assert app.session.store.get(rule_id=1).unless
        assert "1 rule(s) narrowed" in _text(app.status)

    def test_tab_completes_the_common_start_then_walks_the_matches(
        self, tmp_path
    ):
        app = _app(tmp_path)
        _type(app, "groc")
        app.feed("tab")
        assert app.category.edit_text == "groceries"
        assert app.pile.focus_position == app.CATEGORY_POS  # never moves
        app.feed("tab")  # nothing more in common: the first match
        assert app.category.edit_text == "groceries:bakker"
        assert len(app.session.store) == 0
        _type(app, "x")
        app.feed("tab")  # no match: nothing happens
        assert app.category.edit_text == "groceries:bakkerx"

    def test_tab_completion_ignores_case_and_uses_the_highlight(self, tmp_path):
        app = _app(tmp_path)
        _type(app, "GROCERIES:")
        app.feed("down")
        app.feed("down")
        app.feed("tab")
        assert app.category.edit_text == "groceries:voorbeeld"

    def test_alt_y_lets_a_broad_draft_yield_to_the_specific_rule(
        self, tmp_path
    ):
        specific = Rule(
            id=1,
            direction="debit",
            match=(
                Condition(
                    field="payee", op="contains", value="Voorbeeld Supermarkt"
                ),
            ),
            target="groceries:voorbeeld",
        )
        rows = ROWS + [
            row("e", payee="Voorbeeld Bakkerij", description="brood")
        ]
        session = CategorisationSession(
            store=_store(tmp_path, [specific]), rows=rows
        )
        app = CategoriseApp(
            session=session,
            category_store=CategoryStore(hierarchy=dict(CATEGORIES)),
        )
        while "Voorbeeld Bakkerij" not in _text(app.group_text):
            app.feed("meta s")
        app.feed("shift tab")
        for _ in range(len("Voorbeeld Bakkerij")):
            app.feed("backspace")
        _type(app, "Voorbeeld")  # broader than rule #1
        assert "Alt+y: " in _explanation(app)
        app.feed("shift tab")
        _type(app, "groceries:bakker")
        app.feed("meta y")
        store = app.session.store
        assert len(store) == 2
        assert store.get(rule_id=1).unless == ()
        assert store.get(rule_id=2).unless == (specific.match,)
        assert "yields to 1 rule(s)" in _text(app.status)

    def test_long_rows_are_not_cut_by_the_screen_code(self, tmp_path):
        long_rows = [
            row("z", payee="Voorbeeld Supermarkt", description="x" * 200)
        ]
        session = CategorisationSession(store=_store(tmp_path), rows=long_rows)
        app = CategoriseApp(
            session=session,
            category_store=CategoryStore(hierarchy=dict(CATEGORIES)),
        )
        assert "…" not in "\n".join(app.list_rows())
        assert "x" * 200 in "\n".join(app.list_rows())

    def test_alt_n_opens_the_category_tree_and_a_new_category_comes_back(
        self, tmp_path
    ):
        app = _app(tmp_path)
        app.feed("meta n")
        assert isinstance(app.loop.widget, CategoryTreeScreen)
        app.loop.widget.keypress((120, 40), "esc")
        assert app.loop.widget is app.frame

    def test_finishing_the_last_group_ends_the_screen(self, tmp_path):
        app = _app(tmp_path, suggest=lambda g: [("groceries:voorbeeld", 0.9)])
        app.feed("enter")
        app.feed("enter")
        with pytest.raises(urwid.ExitMainLoop):
            app.category.take(text="income:salary")
            app.feed("enter")
        assert app.finished
        assert app.session.remaining_rows == 0

    def test_esc_quits(self, tmp_path):
        app = _app(tmp_path)
        with pytest.raises(urwid.ExitMainLoop):
            app.feed("esc")


class TestCategoryEdit:
    def test_backspace_on_a_prefill_clears_it(self):
        edit = CategoryEdit(store=CategoryStore(hierarchy=dict(CATEGORIES)))
        edit.set_prefill(text="groceries:voorbeeld")
        edit.keypress((40,), "backspace")
        assert edit.edit_text == ""
        assert not edit.prefilled


class TestEditingTheRule:
    def _to_plus(self, app: CategoriseApp) -> None:
        app.feed("end")
        app.feed("right")
        if app.lines[app.line_index].part != "plus":
            app.feed("right")
        assert app.lines[app.line_index].part == "plus"

    def test_plus_adds_an_and_condition_and_minus_removes_it(self, tmp_path):
        app = _app(tmp_path)
        app.feed("shift tab")
        self._to_plus(app)  # − is grey on the only line: → skips it
        app.feed("enter")
        assert len(app.lines) == 2
        assert app.line_index == 1 and app.lines[1].part == "value"
        assert "and ‹text› ‹contains› " in _rule(app)
        # Without a value the line is not part of the rule yet.
        assert "Takes 2 uncategorised" in _takes(app)
        _type(app, "zzz")
        assert "matches no transaction" in _verdict(app)
        for _ in range(3):
            app.feed("backspace")
        # The new line's own field and op: ← from the start of its value.
        app.feed("left")
        app.feed("down")  # contains -> starts_with
        app.feed("left")
        app.feed("down")  # text -> amount
        assert app.lines[0].field == "payee" and app.lines[0].op == "contains"
        assert "and ‹amount› ‹starts_with›" in _rule(app)
        app.feed("enter")  # back to the value
        _type(app, "5")
        assert "Takes 2 uncategorised" in _takes(app)
        app.feed("enter")  # on a condition line: to the category
        assert app.pile.focus_position == app.CATEGORY_POS
        _type(app, "groceries:voorbeeld")
        app.feed("enter")
        assert app.session.store.rules[0].match == (
            Condition(
                field="payee", op="contains", value="Voorbeeld Supermarkt"
            ),
            Condition(field="amount", op="starts_with", value="5"),
        )

    def test_minus_is_grey_on_the_only_line_and_works_on_two(self, tmp_path):
        app = _app(tmp_path)
        line = app.lines[0]
        assert not line.minus.enabled
        assert line._minus_map.attr_map == {None: "dim"}
        app.feed("shift tab")
        self._to_plus(app)
        app.feed("enter")  # two lines: both − can be used
        assert all(other.minus.enabled for other in app.lines)
        app.feed("end")
        app.feed("right")
        assert app.lines[1].part == "minus"
        app.feed("enter")
        assert len(app.lines) == 1
        assert "Removed the condition." in _text(app.status)
        assert not app.lines[0].minus.enabled
        assert _rule(app).startswith("Rule:     expense where ‹payee›")

    def test_up_and_down_move_between_the_lines_and_the_category(
        self, tmp_path
    ):
        app = _app(tmp_path)
        app.feed("shift tab")
        self._to_plus(app)
        app.feed("enter")
        app.feed("up")
        assert app.line_index == 0 and app.lines[0].part == "value"
        app.feed("down")
        assert app.line_index == 1
        app.feed("down")
        assert app.pile.focus_position == app.CATEGORY_POS
        app.feed("shift tab")
        assert app.pile.focus_position == app.RULE_POS


def _overlap_app(tmp_path: Path) -> CategoriseApp:
    """Rule #1 takes the two supermarket rows; the bakery group is up and its
    draft is made broader ('Voorbeeld'), so it reaches into #1."""
    specific = Rule(
        id=1,
        direction="debit",
        match=(
            Condition(
                field="payee", op="contains", value="Voorbeeld Supermarkt"
            ),
        ),
        target="groceries:voorbeeld",
    )
    rows = ROWS + [row("e", payee="Voorbeeld Bakkerij", description="brood")]
    session = CategorisationSession(
        store=_store(tmp_path, [specific]), rows=rows
    )
    app = CategoriseApp(
        session=session,
        category_store=CategoryStore(hierarchy=dict(CATEGORIES)),
    )
    while "Voorbeeld Bakkerij" not in _text(app.group_text):
        app.feed("meta s")
    app.feed("shift tab")
    for _ in range(len("Voorbeeld Bakkerij")):
        app.feed("backspace")
    _type(app, "Voorbeeld")
    app.feed("shift tab")
    _type(app, "groceries:bakker")
    return app


class TestOneHotBanner:
    def test_a_red_banner_says_the_rule_is_not_one_hot(self, tmp_path):
        app = _overlap_app(tmp_path)
        assert "✗ NOT ONE-HOT: 2 row(s) would get 2 rules" in _verdict(app)
        assert app.verdict.attr_map == {None: "banner"}
        app.feed("enter")
        assert len(app.session.store) == 1
        assert "Not saved: 2 row(s) would get a second rule" in _text(
            app.status
        )

    def test_the_banner_explains_why_from_the_conditions(self, tmp_path):
        text = _explanation(_overlap_app(tmp_path))
        assert (
            "Other rule #1 expense where payee contains 'Voorbeeld"
            " Supermarkt' → groceries:voorbeeld   (takes 2 row(s) now)"
            in text
        )
        assert (
            "Why: every row of #1 also matches this rule: 'voorbeeld"
            " supermarkt' contains 'voorbeeld'"
            in text
        )
        # Proven from the conditions: no row needs to show it.
        assert "this rule: payee" not in text

    def test_the_banner_says_what_each_key_gives_in_words(self, tmp_path):
        text = _explanation(_overlap_app(tmp_path))
        assert (
            "Alt+w: the white rows (1) and the white-yellow rows (2) get"
            " groceries:bakker   (they had: none, groceries:voorbeeld); #1"
            " then books no row any more"
            in text
        )
        assert (
            "Alt+y: the white-yellow rows (2) keep groceries:voorbeeld; the"
            " white rows (1) get groceries:bakker"
            in text
        )
        assert "Same category either way" not in text
        assert (
            "Alt+g: give the rows of #1 another category (now"
            " groceries:voorbeeld)"
            in text
        )

    def test_rows_are_white_and_shared_rows_half_white_half_yellow(
        self, tmp_path
    ):
        app = _overlap_app(tmp_path)
        rows = [
            w.original_widget
            for w in app.row_walker
            if hasattr(w, "original_widget")
        ]
        own = [r for r in rows if not isinstance(r._w, TwoColourRow)]
        shared = [r._w for r in rows if isinstance(r._w, TwoColourRow)]
        assert {attr for attr, _n in own[0]._w.get_text()[1]} == {"white_row"}
        assert len(shared) == 2  # the two supermarket rows, each once
        canvas = shared[0].render((120,))
        (line,) = list(canvas.content())
        runs = [(attr, text.decode()) for attr, _cs, text in line]
        text = shared[0]._plain
        assert runs[0] == ("white_row", text[: len(text) // 2])
        assert runs[1][0] == "yellow_row"
        assert any("2 row(s) #1 has too" in t for t in app.list_rows())

    def test_the_same_category_on_both_sides_is_said_plainly(self, tmp_path):
        app = _overlap_app(tmp_path)
        for _ in range(len("groceries:bakker")):
            app.feed("backspace")
        _type(app, "groceries:voorbeeld")
        assert (
            "Same category either way: Alt+w / Alt+y only decide which rule"
            " books the white-yellow rows."
            in _explanation(app)
        )

    def test_after_alt_w_the_status_says_what_changed(self, tmp_path):
        app = _overlap_app(tmp_path)
        app.feed("meta w")
        status = _text(app.status)
        assert (
            "Saved rule #2 expense where payee contains 'Voorbeeld'" in status
        )
        assert "(takes 3 row(s))" in status
        assert "1 rule(s) narrowed: #1 keeps 0 row(s)" in status

    def test_after_alt_y_the_status_says_what_changed(self, tmp_path):
        app = _overlap_app(tmp_path)
        app.feed("meta y")
        status = _text(app.status)
        assert "unless payee contains 'Voorbeeld Supermarkt'" in status
        assert "(takes 1 row(s))" in status
        assert "yields to 1 rule(s): #1 keeps its 2 row(s)" in status

    def test_the_status_stays_in_sight_on_a_short_terminal(self, tmp_path):
        app = _overlap_app(tmp_path)
        app.feed("enter")  # refused: the status says so
        canvas = app.loop.widget.render((120, 16), focus=True)
        screen = "\n".join(line.decode() for line in canvas.text)
        assert "Not saved" in screen


def test_the_win_line_follows_the_category_typed(tmp_path):
    app = _overlap_app(tmp_path)
    app.feed("backspace")  # the category is not prefilled: one letter off
    assert "get groceries:bakke " in _explanation(app)
    _type(app, "r")
    assert "get groceries:bakker " in _explanation(app)


def _fresh_categories_app(tmp_path: Path) -> CategoriseApp:
    """An app whose category tree may be added to (a deep copy: adding must not
    change CATEGORIES for the other tests)."""
    import copy

    session = CategorisationSession(store=_store(tmp_path), rows=ROWS)
    return CategoriseApp(
        session=session,
        category_store=CategoryStore(hierarchy=copy.deepcopy(CATEGORIES)),
    )


class TestBackFromTheCategoryTree:
    def test_a_category_made_with_alt_n_says_enter_stores_it(self, tmp_path):
        app = _fresh_categories_app(tmp_path)
        _type(app, "groceries:nieuw")
        app.feed("enter")
        assert "Alt+n creates it" in _text(app.status)
        app.feed("meta n")
        app.loop.widget.keypress((120, 40), "enter")  # creates it
        assert app.loop.widget is app.frame
        assert app.category.edit_text == "groceries:nieuw"
        status = _text(app.status)
        assert "Alt+n creates it" not in status
        assert (
            "Category groceries:nieuw: press Enter to store, Alt+n to change."
            == status
        )
        app.feed("enter")
        assert app.session.store.rules[0].target == "groceries:nieuw"

    def test_a_category_picked_in_the_tree_says_the_same(self, tmp_path):
        app = _fresh_categories_app(tmp_path)
        app.feed("meta n")
        tree = app.loop.widget
        tree.keypress((120, 40), "down")  # from the root to "groceries"
        tree.keypress((120, 40), "enter")
        assert app.category.edit_text == "groceries"
        assert "press Enter to store, Alt+n to change" in _text(app.status)

    def test_a_category_complaint_goes_when_the_category_changes(
        self, tmp_path
    ):
        app = _fresh_categories_app(tmp_path)
        _type(app, "groceries:bakkerx")
        app.feed("enter")
        assert "Unknown category" in _text(app.status)
        app.feed("backspace")
        assert _text(app.status) == ""


class TestAltG:
    """Another category for the other rule's rows, from the conflict."""

    def test_alt_g_asks_a_category_for_the_other_rule(self, tmp_path):
        app = _overlap_app(tmp_path)
        app.feed("meta g")
        edit = app.retarget_edit
        assert edit is not None and app.frame.focus_position == "footer"
        assert edit.caption == "Category for #1 (2 row(s)): "
        assert edit.edit_text == "groceries:voorbeeld"
        for _ in range(len("voorbeeld")):
            app.feed("backspace")
        _type(app, "bakker")
        app.feed("enter")
        store = app.session.store
        assert store.get(rule_id=1).target == "groceries:bakker"
        assert len(store) == 1  # only re-categorised: the draft is not saved
        assert app.retarget_edit is None
        assert app.frame.focus_position == "body"
        assert (
            "#1 now gives its 2 row(s) groceries:bakker (was"
            " groceries:voorbeeld)."
            == _text(app.status)
        )
        # The conflict is still there, now with the new category.
        assert "Same category either way" in _explanation(app)
        assert (tmp_path / "rules.yaml").exists()

    def test_esc_stops_and_an_unknown_category_is_refused(self, tmp_path):
        app = _overlap_app(tmp_path)
        app.feed("meta g")
        _type(app, "x")
        app.feed("enter")
        assert "Unknown category 'groceries:voorbeeldx'" in _text(app.status)
        assert app.retarget_edit is not None
        app.feed("esc")
        assert app.retarget_edit is None
        assert app.session.store.get(rule_id=1).target == "groceries:voorbeeld"
        assert not app.finished  # Esc stopped the prompt, not the screen

    def test_other_alt_keys_do_nothing_while_asking(self, tmp_path):
        app = _overlap_app(tmp_path)
        app.feed("meta g")
        app.feed("meta w")
        assert len(app.session.store) == 1
        assert app.retarget_edit is not None

    def test_alt_g_without_a_conflict_says_when_it_works(self, tmp_path):
        app = _app(tmp_path)
        app.feed("meta g")
        assert app.retarget_edit is None
        assert "when this rule overlaps" in _text(app.status)

    def test_alt_g_again_asks_for_the_next_other_rule(self, tmp_path):
        rules = [
            Rule(
                id=1,
                direction="debit",
                match=(
                    Condition(field="payee", op="contains", value="Supermarkt"),
                ),
                target="groceries:voorbeeld",
            ),
            Rule(
                id=2,
                direction="debit",
                match=(
                    Condition(field="payee", op="contains", value="Jansen"),
                ),
                target="groceries:bakker",
            ),
        ]
        rows = ROWS + [row("e", payee="Voorbeeld Bakkerij", description="x")]
        session = CategorisationSession(
            store=_store(tmp_path, rules), rows=rows
        )
        app = CategoriseApp(
            session=session,
            category_store=CategoryStore(hierarchy=dict(CATEGORIES)),
        )
        while "Voorbeeld Bakkerij" not in _text(app.group_text):
            app.feed("meta s")
        app.feed("shift tab")
        for _ in range(len("Voorbeeld Bakkerij")):
            app.feed("backspace")
        _type(app, "e")  # in every payee: overlaps #1 and #2
        app.feed("meta g")
        assert app.retarget_rule.id == 1
        assert "Alt+g next rule" in app.retarget_edit.caption
        app.feed("meta g")
        assert app.retarget_rule.id == 2
        assert app.retarget_edit.edit_text == "groceries:bakker"


GROUP_ROWS = [
    row("g1", payee="Voorbeeld Betaaldienst", description="Goed Doel gift jan"),
    row(
        "g2",
        payee="Voorbeeld Betaaldienst",
        description="Sportschool maand februari",
    ),
    row("g3", payee="Voorbeeld Betaaldienst", description="Goed Doel gift mrt"),
    row(
        "g4",
        payee="Voorbeeld Betaaldienst",
        description="Sportschool maand maart",
    ),
    row("g5", payee="Voorbeeld Betaaldienst", description="Goed Doel gift mei"),
    row("g6", payee="Voorbeeld Betaaldienst", description="Goed Doel gift jun"),
    row("g7", payee="Voorbeeld Betaaldienst", description="Goed Doel gift jul"),
    row("g8", payee="Voorbeeld Betaaldienst", description="Goed Doel gift aug"),
]
GROUP_CATEGORIES = {"doel": {}, "sport": {}, "groceries": {}}


def _groups_app(tmp_path: Path) -> CategoriseApp:
    session = CategorisationSession(store=_store(tmp_path), rows=GROUP_ROWS)
    return CategoriseApp(
        session=session,
        category_store=CategoryStore(hierarchy=dict(GROUP_CATEGORIES)),
    )


def _to_list(app: CategoriseApp) -> None:
    """From the category, ↓ goes into the list."""
    app.feed("down")
    assert app.pile.focus_position == app.LIST_POS


class TestTheRowList:
    def test_every_row_is_in_the_list_and_down_loops(self, tmp_path):
        app = _groups_app(tmp_path)
        assert len(app.list_rows()) == 8  # no limit when they fit
        _to_list(app)
        assert app.focused_row().row.row_id == "g1"
        for _ in range(7):
            app.feed("down")
        assert app.focused_row().row.row_id == "g8"
        app.feed("down")  # past the last row: the first again
        assert app.focused_row().row.row_id == "g1"
        app.feed("up")  # before the first: the last
        assert app.focused_row().row.row_id == "g8"
        app.feed("shift tab")  # out of the list, to the category
        assert app.pile.focus_position == app.CATEGORY_POS

    def test_more_rows_than_fit_scroll(self, tmp_path):
        many = [
            row(f"m{i}", payee="Voorbeeld Betaaldienst", description=f"x {i}")
            for i in range(60)
        ]
        session = CategorisationSession(store=_store(tmp_path), rows=many)
        app = CategoriseApp(
            session=session,
            category_store=CategoryStore(hierarchy=dict(GROUP_CATEGORIES)),
        )
        assert len(app.list_rows()) == 60
        _to_list(app)
        for _ in range(45):
            app.feed("down")
        canvas = app.loop.widget.render((120, 40), focus=True)
        screen = "\n".join(line.decode() for line in canvas.text)
        assert "x 45" in screen  # the list scrolled to the cursor


class TestTypingIsNotSlowedDown:
    def test_the_rule_is_checked_after_the_keys_not_at_every_key(
        self, tmp_path
    ):
        app = _app(tmp_path)
        app.feed("shift tab")
        calls = []
        real = app.session.probe
        app.session.probe = lambda **kw: calls.append(1) or real(**kw)
        for _ in range(len("Supermarkt")):
            app.feed("backspace", wait=False)
        # Typed at once, nothing checked yet; the screen says it is coming.
        assert app.lines[0].edit_text == "Voorbeeld "
        assert calls == []
        assert "checking the rule" in _verdict(app)
        app._flush_probe()  # the pause after the last key
        assert len(calls) == 1
        assert "Takes 2 uncategorised" in _takes(app)

    def test_a_key_that_saves_checks_the_rule_as_typed_first(self, tmp_path):
        app = _app(tmp_path)
        app.feed("shift tab")
        for _ in range(len(" Supermarkt")):
            app.feed("backspace", wait=False)
        app.feed("shift tab", wait=False)
        app.category.take(text="groceries:voorbeeld")
        app.feed("enter", wait=False)
        assert app.session.store.rules[0].match[0].value == "Voorbeeld"


def test_the_bottom_bar_has_alt_w_y_g_only_with_a_conflict(tmp_path):
    plain = _app(tmp_path / "plain")
    legend = _text(plain.legend)
    for key in ("Alt+w", "Alt+y", "Alt+g", "Alt+f", "Alt+i", "Alt+x", "Alt+a"):
        assert key not in legend
    # The keys that move the cursor are in the top right, not here.
    for key in ("←", "→", "↑", "↓", "Shift+Tab"):
        assert key not in legend
    assert "Enter save+next" in legend and "Esc quit" in legend
    conflict = _overlap_app(tmp_path / "conflict")
    legend = _text(conflict.legend)
    assert "Alt+w this rule wins" in legend
    assert "Alt+y this rule yields" in legend
    assert "Alt+g other rule's category" in legend


def _suggested_app(tmp_path: Path) -> CategoriseApp:
    return _app(
        tmp_path,
        suggest=lambda g: [
            ("groceries:voorbeeld", 0.6),
            ("groceries:bakker", 0.3),
            ("income:salary", 0.1),
        ],
    )


def _spans(attributes):
    """(start, end, attribute) of urwid's run-length attributes."""
    start = 0
    for attr, length in attributes:
        end = start + length
        yield start, end, attr
        start = end


class TestDownInTheCategory:
    def test_down_down_fills_in_the_second_ai_suggestion(self, tmp_path):
        app = _suggested_app(tmp_path)
        assert app.category.edit_text == "groceries:voorbeeld"  # the best
        app.feed("down")  # the first: as it is, now picked
        assert app.category.edit_text == "groceries:voorbeeld"
        app.feed("down")
        assert app.category.edit_text == "groceries:bakker"
        text, attributes = app.suggestions_text.get_text()
        picked = [
            text[start:end]
            for start, end, attr in _spans(attributes)
            if attr == "dropdown_selected"
        ]
        assert picked == ["groceries:bakker (30%)"]
        assert app.pile.focus_position == app.CATEGORY_POS

    def test_typing_goes_on_from_the_category_filled_in(self, tmp_path):
        app = _suggested_app(tmp_path)
        app.feed("down")
        app.feed("down")
        _type(app, "x")  # not replaced: typed on
        assert app.category.edit_text == "groceries:bakkerx"
        app.feed("backspace")
        assert app.category.edit_text == "groceries:bakker"
        app.feed("enter")
        assert app.session.store.rules[0].target == "groceries:bakker"

    def test_typed_text_goes_through_its_matches_and_up_comes_back(
        self, tmp_path
    ):
        app = _app(tmp_path)
        _type(app, "groc")
        assert app.category.matches[:2] == ["groceries", "groceries:bakker"]
        app.feed("down")
        app.feed("down")
        assert app.category.edit_text == "groceries:bakker"
        # The list stays as it was while going through it.
        assert app.category.matches[:2] == ["groceries", "groceries:bakker"]
        app.feed("up")
        assert app.category.edit_text == "groceries"
        app.feed("up")  # before the first: what was typed
        assert app.category.edit_text == "groc"
        _type(app, "e")
        assert app.category.edit_text == "groce"

    def test_down_past_the_last_choice_goes_on_to_the_rows(self, tmp_path):
        app = _suggested_app(tmp_path)
        for _ in range(3):
            app.feed("down")
        assert app.category.edit_text == "income:salary"
        app.feed("down")
        assert app.pile.focus_position == app.LIST_POS
        assert app.category.edit_text == "income:salary"  # kept

    def test_without_choices_down_goes_to_the_rows(self, tmp_path):
        app = _app(tmp_path)  # no AI, nothing typed
        app.feed("down")
        assert app.pile.focus_position == app.LIST_POS


class TestTheKeysThatMoveTheCursorAreTopRight:
    """Top right: the keys that move the cursor from where it is; bottom
    right: the keys that decide or edit.  Each a list, one key a line:
    icon, key, what it does."""

    def test_top_right_and_bottom_right_one_key_a_line(self, tmp_path):
        app = _app(tmp_path)  # the cursor in the category
        rows = [
            row.decode().rstrip() for row in app.frame.render((120, 40)).text
        ]
        assert rows[0].startswith(" Categorise transactions")
        assert rows[0].endswith("Down rows")
        assert rows[1].endswith("Up rule")
        assert rows[2].endswith("Shift+Tab rule")
        bottom = _text(app.legend).splitlines()
        assert bottom[0].split() == ["⏎", "Enter", "save+next"]
        assert bottom[-1].split() == ["⎋", "Esc", "quit"]
        first = len(rows) - len(bottom)
        for row, line in zip(rows[first:], bottom):
            assert row.endswith(line.rstrip())
        assert not any("←" in row or "↓" in row for row in rows[first:])

    def test_icon_key_and_meaning_aligned_in_columns(self, tmp_path):
        app = _app(tmp_path)
        app.feed("shift tab")  # the value of the only condition
        lines = _text(app.navigation).splitlines()
        parts = [line.split(maxsplit=2) for line in lines]
        assert parts == [
            ["←", "Left", "op"],
            ["→", "Right", "+ icon"],  # − is grey on the only line
            ["↓", "Down", "category"],
            ["⇧⇥", "Shift+Tab", "category"],
            ["⏎", "Enter", "category"],
        ]
        # What the keys do starts in one column.
        assert (
            len({len(line) - len(part[2]) for line, part in zip(lines, parts)})
            == 1
        )
        caps = [attr for attr, _length in app.navigation.get_text()[1]]
        assert "key" in caps and "legend" in caps

    def test_on_the_value_op_and_field(self, tmp_path):
        app = _app(tmp_path)
        app.feed("shift tab")
        assert app.navigation_keys() == [
            ("←", "op"),
            ("→", "+ icon"),  # − is grey on the only line
            ("↓", "category"),
            ("⇧⇥", "category"),
            ("⏎", "category"),
        ]
        app.feed("home")
        app.feed("left")
        assert app.lines[0].part == "op"
        assert app.navigation_keys() == [
            ("↑↓", "pick op"),
            ("←", "field"),
            ("→", "value"),
            ("⏎", "value"),
        ]
        app.feed("left")
        assert app.navigation_keys() == [
            ("↑↓", "pick field"),
            ("→", "op"),
            ("⏎", "value"),
        ]

    def test_on_plus_and_on_a_second_line(self, tmp_path):
        app = _app(tmp_path)
        app.feed("shift tab")
        app.feed("end")
        app.feed("right")
        assert app.lines[0].part == "plus"
        assert app.navigation_keys() == [
            ("←", "value"),
            ("↓", "category"),
            ("⇧⇥", "category"),
        ]
        app.feed("enter")  # + adds a line, the cursor in its value
        assert app.line_index == 1
        assert app.navigation_keys() == [
            ("←", "op"),
            ("→", "− / + icons"),
            ("↑", "line above"),
            ("↓", "category"),
            ("⇧⇥", "category"),
            ("⏎", "category"),
        ]
        app.feed("up")
        assert app.line_index == 0
        assert ("↓", "line below") in app.navigation_keys()

    def test_in_the_category_down_says_choice_until_the_last(self, tmp_path):
        app = _suggested_app(tmp_path)
        assert app.navigation_keys() == [
            ("↓", "next choice"),
            ("↑", "rule"),
            ("⇧⇥", "rule"),
        ]
        app.feed("down")
        assert ("↑", "as it was") in app.navigation_keys()
        app.feed("down")
        assert ("↑", "choice before") in app.navigation_keys()
        app.feed("down")  # the last choice
        assert app.navigation_keys()[0] == ("↓", "rows")

    def test_in_the_rows(self, tmp_path):
        app = _app(tmp_path)
        app.feed("down")
        assert app.pile.focus_position == app.LIST_POS
        assert app.navigation_keys() == [("↑↓", "rows"), ("⇧⇥", "category")]

    def test_the_main_loop_updates_them_after_keys(self, tmp_path):
        app = _app(tmp_path)
        app.loop.screen_size = (120, 40)
        app.loop.process_input(["shift tab"])
        first = _text(app.navigation).splitlines()[0]
        assert first.split() == ["←", "Left", "op"]


# --------------------------------------- spellings one letter apart
SPELT = {
    "groceries": {"voorbeeld": {}, "bakker": {}},
    "kwartgeld": {"periode": {"sportclub": {}}},
    "kwarttgeld": {"periode": {"tijdschrift": {}}},
    "income": {"salary": {}},
}


def _runs(widget, style: str) -> List[str]:
    """The pieces of *widget*'s text drawn in *style*."""
    text, attrs = widget.get_text()
    pieces, at = [], 0
    for attr, length in attrs:
        if attr == style:
            end = at + length
            pieces.append(text[at:end])
        at += length
    return pieces


def _spelt_app(tmp_path: Path, *, with_rules: bool = False) -> CategoriseApp:
    """Two spellings of one top category, both in the categories file; with
    *with_rules* each has a rule (#1 two rows, #2 one row)."""
    import yaml

    path = tmp_path / "categories.yaml"
    path.write_text(yaml.safe_dump(SPELT), encoding="utf-8")
    rules = []
    if with_rules:
        rules = [
            Rule(
                id=1,
                direction="debit",
                match=(
                    Condition(
                        field="payee",
                        op="contains",
                        value="Voorbeeld Supermarkt",
                    ),
                ),
                target="kwartgeld:periode:sportclub",
            ),
            Rule(
                id=2,
                direction="debit",
                match=(Condition(field="text", op="contains", value="brood"),),
                target="kwarttgeld:periode:tijdschrift",
            ),
        ]
    session = CategorisationSession(store=_store(tmp_path, rules), rows=ROWS)
    return CategoriseApp(
        session=session,
        category_store=CategoryStore(
            hierarchy=yaml.safe_load(path.read_text(encoding="utf-8")),
            yaml_path=str(path),
        ),
    )


class TestOneLetterOff:
    def test_a_category_one_letter_off_is_offered_and_down_fills_it_in(
        self, tmp_path
    ):
        app = _spelt_app(tmp_path)
        _type(app, "kwartgeld:periode:sportclubb")
        shown = _text(app.matches_text)
        assert "kwartgeld:periode:sportclub   one letter off" in shown
        # The letter too many is marked in what was typed (then the 't' of
        # the question about kwartgeld / kwarttgeld under it).
        assert _runs(app.matches_text, "letter_off") == ["b", "t"]
        app.feed("down")
        assert app.category.edit_text == "kwartgeld:periode:sportclub"
        app.feed("enter")
        assert (
            app.session.store.rules[0].target == "kwartgeld:periode:sportclub"
        )

    def test_unknown_category_names_the_one_a_letter_away(self, tmp_path):
        app = _spelt_app(tmp_path)
        _type(app, "kwartgeld:periode:sportklub")
        app.feed("enter")
        status = _text(app.status)
        assert "Unknown category 'kwartgeld:periode:sportklub'" in status
        assert (
            "it exists: kwartgeld:periode:sportclub (↓ fills it in)" in status
        )
        assert _runs(app.status, "letter_off") == ["k", "c"]
        assert len(app.session.store) == 0

    def test_the_list_under_the_category_follows_every_key(self, tmp_path):
        app = _app(tmp_path)
        _type(app, "groceries:")
        assert "groceries:bakker" in _text(app.matches_text)
        _type(app, "v")
        assert "groceries:voorbeeld" in _text(app.matches_text)
        assert "bakker" not in _text(app.matches_text)

    def test_the_win_and_yield_lines_mark_the_letter_that_differs(
        self, tmp_path
    ):
        app = _overlap_app(tmp_path)
        for _ in range(len("bakker")):
            app.feed("backspace")
        _type(app, "voorbeelt")  # #1 has groceries:voorbeeld
        marked = [
            piece
            for widget, _options in app.conflict_pile.contents
            for piece in _runs(widget, "letter_off")
        ]
        # Alt+w: what this rule gives (t), what the rows had (d); Alt+y:
        # what they keep (d), what this rule gives (t).
        assert marked == ["t", "d", "d", "t"]


class TestCollapseSpellings:
    def test_both_spellings_existing_ask_to_collapse(self, tmp_path):
        app = _spelt_app(tmp_path)
        _type(app, "kwarttgeld")
        question = _text(app.matches_text)
        assert (
            "Both kwartgeld and kwarttgeld exist, one letter apart. Collapse"
            " into 1 option? Alt+m: pick the one that stays."
            in question
        )
        assert _runs(app.matches_text, "letter_off") == ["t"]
        assert "Alt+m collapse spellings" in _text(app.legend)
        app.feed("backspace")  # kwarttgel does not exist: no question
        assert "Collapse" not in _text(app.matches_text)
        for _ in range(len("kwarttgel")):
            app.feed("backspace")
        _type(app, "kwartgeld")  # the other spelling: the same question
        assert "Collapse into 1 option?" in _text(app.matches_text)
        _type(app, ":periode")
        assert "Collapse into 1 option?" in _text(app.matches_text)

    def test_one_spelling_asks_nothing(self, tmp_path):
        app = _app(tmp_path)
        _type(app, "groceries")
        assert "Collapse" not in _text(app.matches_text)
        assert "Alt+m" not in _text(app.legend)
        app.feed("meta m")
        assert "Alt+m collapses the spellings" in _text(app.status)

    def test_alt_m_lists_them_most_used_first_and_enter_collapses(
        self, tmp_path
    ):
        import yaml

        app = _spelt_app(tmp_path, with_rules=True)
        _type(app, "kwarttgeld:periode")
        app.feed("meta m")
        listed = _text(app.collapse_text)
        assert listed.splitlines()[1:] == [
            " ▸ kwartgeld    1 rule(s), 2 row(s)",
            "   kwarttgeld   1 rule(s), 1 row(s)",
        ]
        assert [
            line.split(maxsplit=2) for line in _text(app.legend).splitlines()
        ] == [
            ["↑↓", "Up/Down", "pick"],
            ["⏎", "Enter", "collapse into it"],
            ["⎋", "Esc", "keep them apart"],
        ]
        app.feed("x")  # other keys do nothing while asking
        assert app.category.edit_text == "kwarttgeld:periode"
        app.feed("enter")

        on_disk = yaml.safe_load(
            (tmp_path / "categories.yaml").read_text(encoding="utf-8")
        )
        assert "kwarttgeld" not in on_disk
        assert on_disk["kwartgeld"] == {
            "periode": {"sportclub": {}, "tijdschrift": {}}
        }
        saved = RuleStore.load(path=str(tmp_path / "rules.yaml"))
        assert saved.get(rule_id=2).target == "kwartgeld:periode:tijdschrift"
        assert app.category.edit_text == "kwartgeld:periode"
        assert (
            _text(app.status)
            == "Collapsed kwarttgeld into kwartgeld: 1 rule(s) renamed, 1"
            " sub-category added under it."
        )
        assert "Collapse" not in _text(app.matches_text)
        assert app.collapses == 1
        assert "1 rule(s) renamed by collapsing" in app.session.summary()

    def test_down_picks_the_other_and_esc_keeps_them_apart(self, tmp_path):
        app = _spelt_app(tmp_path, with_rules=True)
        _type(app, "kwartgeld")
        app.feed("meta m")
        app.feed("down")
        assert " ▸ kwarttgeld" in _text(app.collapse_text)
        app.feed("esc")
        assert app.collapse_choices == []
        assert len(app.footer.contents) == 1  # status beside the keys only
        assert app.store.exists(path="kwarttgeld")
        assert "Kept apart: kwartgeld, kwarttgeld" in _text(app.status)
        assert "Collapse" not in _text(app.matches_text)
        app.feed("meta m")
        assert "Alt+m collapses the spellings" in _text(app.status)

    def test_down_then_enter_keeps_the_less_used_spelling(self, tmp_path):
        app = _spelt_app(tmp_path, with_rules=True)
        _type(app, "kwartgeld")
        app.feed("meta m")
        app.feed("down")
        app.feed("enter")
        assert not app.store.exists(path="kwartgeld")
        assert app.store.exists(path="kwarttgeld:periode:sportclub")
        assert (
            app.session.store.get(rule_id=1).target
            == "kwarttgeld:periode:sportclub"
        )
        assert app.category.edit_text == "kwarttgeld"


class TestCtrlDelete:
    """Ctrl+Delete in a category text: the word up to and including the next
    ':' goes (VS Code's terminal sends Ctrl+Delete as Alt+d)."""

    @pytest.mark.parametrize("key", ["ctrl delete", "meta d"])
    def test_ctrl_delete_cuts_the_part_and_its_colon(self, tmp_path, key):
        app = _spelt_app(tmp_path)
        _type(app, "kwarttgeld:periode:sportclub")
        app.feed("home")
        app.feed(key)
        assert app.category.edit_text == "periode:sportclub"
        assert app.category.edit_pos == 0
        app.feed(key)
        assert app.category.edit_text == "sportclub"
        app.feed(key)
        assert app.category.edit_text == ""

    def test_ctrl_delete_on_a_prefill_keeps_what_is_before_the_cursor(
        self, tmp_path
    ):
        app = _app(tmp_path, suggest=lambda g: [("groceries:voorbeeld", 0.9)])
        assert app.category.prefilled
        for _ in range(len("voorbeeld")):
            app.feed("left")
        app.feed("ctrl delete")
        assert app.category.edit_text == "groceries:"
        assert not app.category.prefilled
        assert "groceries:bakker" in _text(app.matches_text)

    def test_ctrl_delete_works_in_the_alt_g_prompt(self, tmp_path):
        app = _overlap_app(tmp_path)
        app.feed("meta g")
        app.feed("home")
        app.feed("meta d")
        assert app.retarget_edit is not None
        assert app.retarget_edit.edit_text == "voorbeeld"
