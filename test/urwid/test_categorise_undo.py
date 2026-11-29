"""Undo in the categorise screen (Alt+u): every key that changed something is
one step back.

The screen notes its state before every key; these tests use its own
history, with a clock they move.  All payees, descriptions and
categories are invented.
"""

from pathlib import Path

from hledger_core.categorisation.rules import (
    CategorisationSession,
    Condition,
    RowView,
    Rule,
    RuleStore,
)

from tui_labeller.categories.category_store import CategoryStore
from tui_labeller.tuis.urwid.transactions.categorise_app import CategoriseApp
from tui_labeller.tuis.urwid.transactions.categorise_undo import COLLAPSE_CUT


def row(
    row_id: str, *, payee: str, description: str = "pas", amount: float = 5.0
) -> RowView:
    return RowView(
        row_id=row_id,
        direction="debit",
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
    row("e", payee="Voorbeeld Bakkerij", description="taart"),
]
CATEGORIES = {
    "groceries": {"voorbeeld": {}, "bakker": {}, "andere": {}},
}


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        self.now += 0.01  # keys come fast unless the test pauses
        return self.now


class Driver:
    """The app and its undo history, keys fed as the screen feeds them."""

    def __init__(self, tmp_path: Path, rules=()) -> None:
        self.path = tmp_path / "rules.yaml"
        store = RuleStore(rules=list(rules), path=str(self.path))
        session = CategorisationSession(store=store, rows=ROWS)
        self.app = CategoriseApp(
            session=session,
            category_store=CategoryStore(hierarchy=_copy(CATEGORIES)),
        )
        self.clock = Clock()
        self.history = self.app.undo  # the one Alt+u uses
        self.history.clock = self.clock
        self.history.mark()

    def press(self, *keys: str) -> None:
        for key in keys:
            self.app.feed(key)  # the screen notes what each key changed

    def type(self, text: str) -> None:
        self.press(*text)

    def pause(self, seconds: float = 5.0) -> None:
        self.clock.now += seconds

    def undo(self) -> str | None:
        self.history.note()
        return self.history.undo()

    def saved(self) -> list[Rule]:
        return list(RuleStore.load(path=str(self.path)).rules)

    @property
    def rule(self) -> str:
        return "\n".join(line.shown() for line in self.app.lines)


def _copy(tree: dict) -> dict:
    return {key: _copy(value) for key, value in tree.items()}


def _focus_group(driver: Driver, payee: str) -> None:
    while payee not in driver.app.group_text.get_text()[0]:
        driver.press("meta s")


class TestUndoASave:
    def test_a_saved_rule_comes_back_to_change_it(self, tmp_path):
        driver = Driver(tmp_path)
        app = driver.app
        assert "Voorbeeld Supermarkt" in app.group_text.get_text()[0]
        driver.type("groceries:voorbeeld")
        driver.press("enter")
        assert [r.target for r in driver.saved()] == ["groceries:voorbeeld"]
        assert "Voorbeeld Supermarkt" not in app.group_text.get_text()[0]

        assert driver.undo() == "saving rule #1"
        assert driver.saved() == []  # out of the file again
        assert len(app.session.store) == 0
        # The rule as it was saved, on its group, ready to be changed.
        assert "Voorbeeld Supermarkt" in app.group_text.get_text()[0]
        assert app.category.edit_text == "groceries:voorbeeld"
        assert "‹payee› ‹contains› Voorbeeld Supermarkt" in driver.rule
        assert app.session.added == []
        driver.press("enter")  # saved again
        assert len(driver.saved()) == 1

    def test_two_saves_are_undone_one_after_the_other(self, tmp_path):
        driver = Driver(tmp_path)
        app = driver.app
        driver.type("groceries:voorbeeld")
        driver.press("enter")
        driver.pause()
        driver.type("groceries:bakker")
        driver.press("enter")
        assert len(driver.saved()) == 2
        labels = []
        while len(app.session.store):
            labels.append(driver.undo())
        assert labels[0] == "saving rule #2"
        assert labels[-1] == "saving rule #1"
        assert "Voorbeeld Supermarkt" in app.group_text.get_text()[0]

    def test_a_win_gives_the_narrowed_rule_back(self, tmp_path):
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
        driver = Driver(tmp_path, rules=[specific])
        app = driver.app
        _focus_group(driver, "Voorbeeld Bakkerij")
        driver.press("shift tab")
        driver.press(*["backspace"] * len(" Bakkerij"))
        driver.press("shift tab")
        driver.type("groceries:bakker")
        driver.press("meta w")
        assert app.session.store.get(rule_id=1).unless
        assert driver.undo() == "saving rule #2"
        assert app.session.store.rules == (specific,)
        assert driver.saved() == [specific]


class TestUndoEditing:
    def test_typing_is_one_step_per_burst(self, tmp_path):
        driver = Driver(tmp_path)
        app = driver.app
        driver.type("groc")
        driver.pause()
        driver.type("eries")
        assert app.category.edit_text == "groceries"
        assert driver.undo() == "the category typed"
        assert app.category.edit_text == "groc"
        assert driver.undo() == "the category typed"
        assert app.category.edit_text == ""

    def test_a_condition_added_or_removed_comes_back(self, tmp_path):
        driver = Driver(tmp_path)
        app = driver.app
        driver.press("shift tab", "end", "right")  # on + (− is grey)
        driver.press("enter")
        assert len(app.lines) == 2
        assert driver.undo() == "adding a condition"
        assert len(app.lines) == 1
        assert app.pile.focus_position == app.RULE_POS  # where it was
        driver.press("end", "right")
        driver.press("enter")  # two lines again
        driver.press("end", "right")  # on − of the second line
        driver.press("enter")
        assert len(app.lines) == 1
        assert driver.undo() == "removing a condition"
        assert len(app.lines) == 2

    def test_picks_on_a_field_are_one_step(self, tmp_path):
        driver = Driver(tmp_path)
        app = driver.app
        driver.press("shift tab", "home", "left", "left")  # on the field
        driver.press("down", "down", "down")
        assert app.lines[0].field == "text"
        assert driver.undo() == "the choice of field or op"
        assert app.lines[0].field == "payee"
        assert "Takes 2 uncategorised" in app.takes_text.get_text()[0]

    def test_typing_in_the_rule_is_undone_and_checked_again(self, tmp_path):
        driver = Driver(tmp_path)
        app = driver.app
        driver.press("shift tab")
        driver.type("zzz")
        assert "matches no transaction" in app.verdict_text.get_text()[0]
        assert driver.undo() == "typing in the rule"
        assert app.lines[0].edit_text == "Voorbeeld Supermarkt"
        assert "Takes 2 uncategorised" in app.takes_text.get_text()[0]


class TestUndoOtherActions:
    def test_a_skip_is_undone(self, tmp_path):
        driver = Driver(tmp_path)
        app = driver.app
        first = app.group_text.get_text()[0]
        driver.press("meta s")
        assert app.group_text.get_text()[0] != first
        assert driver.undo() == "skipping the group"
        assert app.group_text.get_text()[0] == first

    def test_another_category_by_alt_g_is_undone(self, tmp_path):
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
        driver = Driver(tmp_path, rules=[specific])
        app = driver.app
        _focus_group(driver, "Voorbeeld Bakkerij")
        driver.press("shift tab")
        driver.press(*["backspace"] * len(" Bakkerij"))
        driver.press("meta g")
        driver.press(*["backspace"] * len("voorbeeld"))
        driver.type("andere")
        driver.press("enter")
        assert app.session.store.get(rule_id=1).target == "groceries:andere"
        assert driver.undo() == "the new category of #1"
        assert app.session.store.get(rule_id=1).target == "groceries:voorbeeld"
        assert driver.saved() == [specific]

    def test_nothing_to_undo(self, tmp_path):
        assert Driver(tmp_path).undo() is None

    def test_a_collapse_of_spellings_is_never_undone(self, tmp_path):
        driver = Driver(tmp_path)
        app = driver.app
        driver.type("groceries:voorbeeld")
        driver.press("enter")
        app.collapses = getattr(app, "collapses", 0) + 1  # as Alt+m does
        assert driver.history.note() == COLLAPSE_CUT
        assert driver.history.steps == []
        assert driver.undo() is None
        assert len(driver.saved()) == 1


class TestTheAltUKey:
    def test_alt_u_brings_the_saved_rule_back(self, tmp_path):
        driver = Driver(tmp_path)
        app = driver.app
        driver.type("groceries:voorbeeld")
        driver.press("enter")
        driver.press("meta u")
        assert driver.saved() == []
        assert "Voorbeeld Supermarkt" in app.group_text.get_text()[0]
        assert app.category.edit_text == "groceries:voorbeeld"
        assert (
            app.status.get_text()[0]
            == "Undone: saving rule #1 (Alt+u again goes further back)."
        )

    def test_shift_alt_u_works_too_and_nothing_left_is_said(self, tmp_path):
        driver = Driver(tmp_path)
        app = driver.app
        driver.type("groceries:voorbeeld")
        driver.pause()
        driver.press("meta U")
        assert app.category.edit_text == ""
        driver.press("meta u")
        assert app.status.get_text()[0] == "Nothing to undo."

    def test_alt_u_is_in_the_bottom_bar(self, tmp_path):
        assert "Alt+u undo" in Driver(tmp_path).app.legend.get_text()[0]

    def test_alt_u_does_nothing_while_the_alt_g_prompt_is_open(self, tmp_path):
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
        driver = Driver(tmp_path, rules=[specific])
        app = driver.app
        _focus_group(driver, "Voorbeeld Bakkerij")
        driver.press("shift tab")
        driver.press(*["backspace"] * len(" Bakkerij"))
        driver.press("meta g")
        driver.press("meta u")
        assert app.retarget_edit is not None  # still asking
        assert app.lines[0].edit_text == "Voorbeeld"
