"""Undo for the categorise screen (Alt+u): every key that changed something is
one step back, in order, and an undo brings that moment back.

Before each key the screen's state is noted: the rules (and what this
sitting did with them), the group shown, the rule's lines and the category
typed.  When a key changed any of it, the state from before that key is a
step.  Typing is one step per burst (keys that follow each other within
``UNDO_PAUSE`` seconds in the same field, or picks on the same field or op),
so one undo takes back a word, not a letter.

An undo of a saved rule takes it out of the rules file again (and gives
back the rules it narrowed) and shows its group with the rule as it was
saved, to change it.  A collapse of category spellings (Alt+m) also changes
``categories.yaml``, which an undo does not bring back: the steps before a
collapse are dropped, so Alt+u never goes back past one.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from hledger_core.categorisation.rules import SessionState
from typeguard import typechecked

UNDO_PAUSE = 1.0  # seconds: typing after a pause this long is a new step
COALESCED = ("pick:", "value:", "category")  # kinds that merge into bursts
COLLAPSE_CUT = (
    "Collapsing spellings cannot be undone: Alt+u goes back as far as"
    " the collapse."
)


@typechecked
@dataclass(frozen=True)
class Snapshot:
    """The screen at one moment, as an undo brings it back."""

    session: SessionState
    version: int  # of the rules store (changes with every rule change)
    collapses: int  # Alt+m collapses so far (an undo never passes one)
    group_key: tuple[str, str, str] | None
    lines: tuple[tuple[str, str, str], ...]  # (field, op, value) per line
    line_index: int
    category: str
    prefilled: bool
    focus: int
    at: float  # when it was noted

    def signature(self) -> tuple[Any, ...]:
        state = self.session
        return (
            self.version,
            state.index,
            state.skipped,
            state.splits,
            self.group_key,
            self.lines,
            self.category,
        )


@dataclass
class Step:
    before: Snapshot  # what an undo of this step brings back
    kind: str
    label: str  # what is undone, for the status line
    last: float  # when the last change of the step (its burst) was made


@typechecked
def describe(before: Snapshot, now: Snapshot) -> tuple[str, str]:
    """(kind, label) of what changed from *before* to *now*."""
    if now.version != before.version:
        old = {rule.id: rule for rule in before.session.rules}
        added = [rule for rule in now.session.rules if rule.id not in old]
        if added:
            ids = ", ".join(f"#{rule.id}" for rule in added)
            return "rules", f"saving rule {ids}"
        retargeted = [
            rule
            for rule in now.session.rules
            if rule.id in old and rule.target != old[rule.id].target
        ]
        if retargeted:
            ids = ", ".join(f"#{rule.id}" for rule in retargeted)
            return "rules", f"the new category of {ids}"
        return "rules", "the change of the rules"
    if (
        now.session.index != before.session.index
        or now.session.skipped != before.session.skipped
        or now.session.splits != before.session.splits
        or now.group_key != before.group_key
    ):
        if len(now.session.skipped) > len(before.session.skipped):
            return "group", "skipping the group"
        return "group", "going to another group"
    if len(now.lines) != len(before.lines):
        if len(now.lines) > len(before.lines):
            return "lines", "adding a condition"
        return "lines", "removing a condition"
    for index, (was, new) in enumerate(zip(before.lines, now.lines)):
        if was[:2] != new[:2]:
            return f"pick:{index}", "the choice of field or op"
        if was[2] != new[2]:
            return f"value:{index}", "typing in the rule"
    if now.category != before.category:
        return "category", "the category typed"
    return "other", "a change"


class UndoHistory:
    """The steps Alt+u takes back, newest last.

    ``note()`` before every
    key, ``undo()`` for Alt+u.
    """

    def __init__(
        self,
        *,
        app: Any,
        clock: Callable[[], float] = time.monotonic,
        pause: float = UNDO_PAUSE,
    ) -> None:
        self.app = app
        self.steps: list[Step] = []
        self.clock = clock  # tests set their own
        self._pause = pause
        self._before: Snapshot | None = None

    # ------------------------------------------------------------ noting
    def capture(self) -> Snapshot:
        app = self.app
        session = app.session
        group = app.group
        return Snapshot(
            session=session.state(),
            version=session.store.version,
            collapses=int(getattr(app, "collapses", 0)),
            group_key=session.key_of(group) if group is not None else None,
            lines=tuple(
                (line.field, line.op, line.edit_text) for line in app.lines
            ),
            line_index=app.line_index,
            category=app.category.edit_text,
            prefilled=bool(app.category.prefilled),
            focus=int(app.pile.focus_position),
            at=self.clock(),
        )

    def mark(self) -> None:
        """This moment is where the next change starts from."""
        self._before = self.capture()

    def note(self) -> str | None:
        """Before each key: what changed since the last note becomes a
        step (or joins the burst it belongs to).  Returns a message when
        the steps were dropped (a collapse of spellings)."""
        before = self._before
        now = self.capture()
        self._before = now
        if before is None or before.signature() == now.signature():
            if before is not None and now.collapses != before.collapses:
                self.steps.clear()
                return COLLAPSE_CUT
            return None
        if now.collapses != before.collapses:
            self.steps.clear()
            return COLLAPSE_CUT
        kind, label = describe(before, now)
        changed_at = before.at  # the key that made the change came then
        top = self.steps[-1] if self.steps else None
        if (
            top is not None
            and top.kind == kind
            and kind.startswith(COALESCED)
            and changed_at - top.last < self._pause
        ):
            top.last = changed_at  # the same burst: one step for all of it
            return None
        self.steps.append(
            Step(before=before, kind=kind, label=label, last=changed_at)
        )
        return None

    # ------------------------------------------------------------- undo
    def undo(self) -> str | None:
        """Take the last step back; what was undone (None: nothing)."""
        if not self.steps:
            return None
        step = self.steps.pop()
        restore(self.app, step.before)
        self._before = self.capture()
        return step.label


def restore(app: Any, snapshot: Snapshot) -> None:
    """Bring *snapshot* back on the screen of *app*: the rules (when they
    differ: the file is written again), the group, the lines and the
    category, the cursor where it was."""
    app._cancel_probe()
    session = app.session
    state = session.state()
    if (
        snapshot.session.rules != state.rules
        or snapshot.session.index != state.index
        or snapshot.session.skipped != state.skipped
        or snapshot.session.splits != state.splits
        or snapshot.session.added != state.added
    ):
        session.restore(state=snapshot.session)
    if snapshot.group_key is not None:
        session.go_to(key=snapshot.group_key)
    if app.group is None:
        return
    app.show_group()
    app._set_lines(
        [
            app._new_line(field=field, op=op, value=value)
            for field, op, value in snapshot.lines
        ],
        focus=snapshot.line_index,
    )
    category = app.category
    category.take(text=snapshot.category)
    category.prefilled = snapshot.prefilled
    category.refilter()
    focus = snapshot.focus
    if focus not in (app.RULE_POS, app.CATEGORY_POS):
        focus = app.CATEGORY_POS  # the rows list may be another now
    app.pile.focus_position = focus
    app._refresh_probe()
