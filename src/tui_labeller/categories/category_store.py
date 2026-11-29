"""The category tree behind the category dropdown and the new-category
screen: which categories exist, which match a typed fragment, and what
adding a new one would create.

No urwid in here, so everything is testable without a terminal.
"""

import copy
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeVar

from typeguard import typechecked

from tui_labeller.categories.category_yaml import (
    load_categories,
    save_categories,
)

SEPARATOR = ":"
WILDCARD = "*"
# Two sibling names this alike are probably the same category misspelt.
SIMILARITY_CUTOFF = 0.8
_SEGMENT = re.compile(r"^[a-z0-9_]+$")
T = TypeVar("T")
# The part of a name that differs from another name: [start, end).
Span = Tuple[int, int]
# Ctrl+Delete in a category text: cut up to and including the next ':'.
# A terminal may send it as Alt+d (VS Code's terminal does).
CUT_PART_KEYS = ("ctrl delete", "meta d")


@typechecked
def cut_to_separator(*, text: str, position: int) -> str:
    """*text* without what follows *position* up to and including the next
    ``:`` (up to the end when there is none)."""
    found = text.find(SEPARATOR, position)
    stop = len(text) if found < 0 else found + 1
    return text[:position] + text[stop:]


@dataclass(frozen=True)
class AdditionPlan:
    """What adding ``text`` under ``parent`` would do."""

    parent: str
    full_path: str
    created: Tuple[str, ...]
    # Set when nothing may be created (empty name, bad characters, ...).
    error: Optional[str]
    already_exists: bool
    # Existing siblings a new name resembles: probably a typo or duplicate.
    look_alikes: Tuple[str, ...]
    # The same name in another branch: information, not a problem.
    same_name_elsewhere: Tuple[str, ...]


@dataclass(frozen=True)
class Spellings:
    """Sibling categories one letter apart (each from the next one along
    a chain: ``abonement``, ``abonnement``, ``abbonnement``): probably one
    category spelt several ways."""

    parent: str
    names: Tuple[str, ...]  # alphabetical

    @property
    def paths(self) -> Tuple[str, ...]:
        return tuple(
            _join(parent=self.parent, name=name) for name in self.names
        )


@typechecked
def _join(*, parent: str, name: str) -> str:
    return f"{parent}{SEPARATOR}{name}" if parent else name


@typechecked
def letter_difference(*, a: str, b: str) -> Optional[Tuple[Span, Span]]:
    """When *a* and *b* are one letter apart (one letter added, dropped or
    changed), the part of each that differs; the one without the letter has an
    empty span.  None otherwise.

    A digit changed into another digit does not count (``2024`` and
    ``2025`` differ on purpose), nor does a ``:`` (that changes the depth),
    nor an empty part (``a:`` is still being typed).
    """
    if a == b or abs(len(a) - len(b)) > 1:
        return None
    if "" in a.split(SEPARATOR) or "" in b.split(SEPARATOR):
        return None
    start = 0
    while start < min(len(a), len(b)) and a[start] == b[start]:
        start += 1
    after = start + 1
    if len(a) == len(b):
        if a[after:] != b[after:]:
            return None
        if a[start].isdigit() and b[start].isdigit():
            return None
        spans = ((start, start + 1), (start, start + 1))
    elif len(a) > len(b):
        if a[after:] != b[start:]:
            return None
        spans = ((start, start + 1), (start, start))
    else:
        if a[start:] != b[after:]:
            return None
        spans = ((start, start), (start, start + 1))
    (a_start, a_end), (b_start, b_end) = spans
    if SEPARATOR in a[a_start:a_end] + b[b_start:b_end]:
        return None
    return spans


@typechecked
def one_letter_apart(*, a: str, b: str) -> bool:
    return letter_difference(a=a, b=b) is not None


@typechecked
def _merge_tree(*, into: Dict[Any, Any], other: Dict[Any, Any]) -> None:
    """Everything in *other* also in *into* (what *into* has stays)."""
    for key, value in other.items():
        child = value if isinstance(value, dict) else {}
        if not isinstance(into.get(key), dict):
            into[key] = copy.deepcopy(child)
        else:
            _merge_tree(into=into[key], other=child)


@typechecked
def _resembles(*, new: str, existing: str) -> bool:
    if new == existing:
        return False
    if new.startswith(existing) or existing.startswith(new):
        return True
    return SequenceMatcher(None, new, existing).ratio() >= SIMILARITY_CUTOFF


@typechecked
def _contains_in_order(*, path: str, chunks: List[str]) -> bool:
    position = 0
    for chunk in chunks:
        found = path.find(chunk, position)
        if found < 0:
            return False
        position = found + len(chunk)
    return True


@typechecked
def _rank(*, path: str, query: str, chunks: List[str]) -> int:
    """0 exact, 1 path starts with it, 2 a segment starts with it, 3 other."""
    first = chunks[0]
    if path == query:
        return 0
    if path.startswith(first):
        return 1
    if f"{SEPARATOR}{first}" in f"{SEPARATOR}{path}":
        return 2
    return 3


@typechecked
def _insert(*, tree: Dict[Any, Any], segments: List[str]) -> List[str]:
    """Create the missing nodes along *segments*; return their paths."""
    created: List[str] = []
    node = tree
    walked: List[str] = []
    for segment in segments:
        walked.append(segment)
        if segment not in node:
            node[segment] = {}
            created.append(SEPARATOR.join(walked))
        elif not isinstance(node[segment], dict):
            # A bare ``name:`` leaf (None) becomes a parent.
            node[segment] = {}
        node = node[segment]
    return created


class CategoryStore:
    """A view on the category tree, optionally backed by the categories file.

    *hierarchy* is shared with whoever passed it in (the config's
    category namespace): additions are made in place, so they see them
    too.
    """

    @typechecked
    def __init__(
        self, *, hierarchy: Dict[Any, Any], yaml_path: Optional[str] = None
    ) -> None:
        self._hierarchy = hierarchy
        self._yaml_path = yaml_path

    @typechecked
    def _children_of(self, *, path: str) -> Optional[Dict[Any, Any]]:
        """The child mapping of *path* ('' is the root), None if absent."""
        node: Any = self._hierarchy
        if path:
            for segment in path.split(SEPARATOR):
                if not isinstance(node, dict) or segment not in node:
                    return None
                node = node[segment]
        return node if isinstance(node, dict) else {}

    @typechecked
    def paths(self) -> List[str]:
        """Every category, parents included, in tree order (siblings
        alphabetical, children directly under their parent)."""
        found: List[str] = []

        def walk(node: Dict[Any, Any], parent: str) -> None:
            for name in sorted(key for key in node if isinstance(key, str)):
                path = _join(parent=parent, name=name)
                found.append(path)
                child = node[name]
                if isinstance(child, dict):
                    walk(child, path)

        walk(self._hierarchy, "")
        return found

    @typechecked
    def exists(self, *, path: str) -> bool:
        wanted = path.strip().lower()
        if not wanted:
            return False
        return self._children_of(path=wanted) is not None

    @typechecked
    def children(self, *, path: str) -> List[str]:
        """Child names of *path*, alphabetical; '' is the root."""
        node = self._children_of(path=path.strip().lower())
        if node is None:
            return []
        return sorted(key for key in node if isinstance(key, str))

    @typechecked
    def matches(self, *, text: str) -> List[str]:
        """Categories containing *text*, best first.

        ``*`` splits the text into chunks that must occur in that order.
        Empty text matches everything.
        """
        query = text.strip().lower()
        all_paths = self.paths()
        chunks = [chunk for chunk in query.split(WILDCARD) if chunk]
        if not chunks:
            return all_paths
        ranked = [
            (_rank(path=path, query=query, chunks=chunks), index, path)
            for index, path in enumerate(all_paths)
            if _contains_in_order(path=path, chunks=chunks)
        ]
        return [path for _, _, path in sorted(ranked)]

    @typechecked
    def deepest_existing_ancestor(self, *, path: str) -> Tuple[str, str]:
        """Split *path* into (the part that exists, the rest)."""
        segments = [
            segment
            for segment in (
                part.strip() for part in path.lower().split(SEPARATOR)
            )
            if segment
        ]
        existing = 0
        for end in range(1, len(segments) + 1):
            if not self.exists(path=SEPARATOR.join(segments[:end])):
                break
            existing = end
        return (
            SEPARATOR.join(segments[:existing]),
            SEPARATOR.join(segments[existing:]),
        )

    @typechecked
    def one_letter_off(self, *, path: str) -> List[str]:
        """The categories one letter away from *path*, at the same depth (one
        letter added, dropped or changed in one of its parts), in tree
        order."""
        wanted = path.strip().lower()
        if not wanted:
            return []
        return [
            other
            for other in self.paths()
            if letter_difference(a=wanted, b=other) is not None
        ]

    @typechecked
    def spellings_along(self, *, path: str) -> List[Spellings]:
        """For every part of *path* that exists, from the top: it and its
        siblings one letter away from it (or from one another, along a chain),
        when there are any."""
        found: List[Spellings] = []
        parent = ""
        for segment in path.strip().lower().split(SEPARATOR):
            child = _join(parent=parent, name=segment)
            if not segment or not self.exists(path=child):
                break
            siblings = self.children(path=parent)
            group = [segment]
            todo = [segment]
            while todo:
                name = todo.pop()
                for sibling in siblings:
                    if sibling not in group and one_letter_apart(
                        a=name, b=sibling
                    ):
                        group.append(sibling)
                        todo.append(sibling)
            if len(group) > 1:
                found.append(
                    Spellings(parent=parent, names=tuple(sorted(group)))
                )
            parent = child
        return found

    @typechecked
    def with_path(self, *, path: str) -> "CategoryStore":
        """A copy in memory with *path* and its missing parents added: the tree
        as it would be (nothing is saved)."""
        tree = copy.deepcopy(self._hierarchy)
        segments = [
            segment
            for segment in path.strip().lower().split(SEPARATOR)
            if segment
        ]
        if segments:
            _insert(tree=tree, segments=segments)
        return CategoryStore(hierarchy=tree)

    @typechecked
    def plan_addition(self, *, parent: str, text: str) -> AdditionPlan:
        """Preview adding *text* (may contain ':') under *parent* ('' is the
        root).

        Nothing is changed.
        """
        parent = parent.strip().lower()
        raw = text.strip().lower()

        def failed(message: str) -> AdditionPlan:
            return AdditionPlan(
                parent=parent,
                full_path="",
                created=(),
                error=message,
                already_exists=False,
                look_alikes=(),
                same_name_elsewhere=(),
            )

        if not raw:
            return failed("Type a name for the new category.")
        segments = raw.split(SEPARATOR)
        if any(segment == "" for segment in segments):
            return failed(f"A name is missing next to '{SEPARATOR}'.")
        for segment in segments:
            if not _SEGMENT.match(segment):
                return failed(f"Use only a-z, 0-9 and _ in '{segment}'.")
        if parent and not self.exists(path=parent):
            return failed(f"'{parent}' does not exist.")

        all_paths = self.paths()
        created: List[str] = []
        look_alikes: List[str] = []
        elsewhere: List[str] = []
        walked = parent
        for segment in segments:
            child = _join(parent=walked, name=segment)
            if not self.exists(path=child):
                created.append(child)
                # A parent that is itself new has no siblings to resemble.
                for sibling in self.children(path=walked):
                    if _resembles(new=segment, existing=sibling):
                        look_alikes.append(_join(parent=walked, name=sibling))
                elsewhere.extend(
                    path
                    for path in all_paths
                    if path.split(SEPARATOR)[-1] == segment
                )
            walked = child
        return AdditionPlan(
            parent=parent,
            full_path=walked,
            created=tuple(created),
            error=None,
            already_exists=not created,
            look_alikes=tuple(look_alikes),
            same_name_elsewhere=tuple(dict.fromkeys(elsewhere)),
        )

    @typechecked
    def add(self, *, path: str) -> List[str]:
        """Create *path* and its missing parents; return the created paths.

        With a categories file: the file is read again first, so an edit made
        in an editor meanwhile is kept, then saved, and only then is the
        shared tree updated.  A failed save changes nothing.
        """
        plan = self.plan_addition(parent="", text=path)
        if plan.error is not None:
            raise ValueError(plan.error)
        segments = plan.full_path.split(SEPARATOR)

        if self._yaml_path is None:
            return _insert(tree=self._hierarchy, segments=segments)

        fresh = load_categories(yaml_path=self._yaml_path)
        created = _insert(tree=fresh, segments=segments)
        if created:
            save_categories(yaml_path=self._yaml_path, hierarchy=fresh)
        self._hierarchy.clear()
        self._hierarchy.update(fresh)
        return created

    @typechecked
    def merge_into(self, *, source: str, target: str) -> List[str]:
        """Every category under *source* also under *target* (merged with what
        *target* has); return the paths created.

        *source* stays: see
        :meth:`remove`.
        """
        source = source.strip().lower()
        target = target.strip().lower()
        if source == target or target.startswith(f"{source}{SEPARATOR}"):
            raise ValueError(f"Cannot merge {source!r} into {target!r}.")
        for path in (source, target):
            if not self.exists(path=path):
                raise ValueError(f"'{path}' does not exist.")

        def merge(tree: Dict[Any, Any]) -> List[str]:
            view = CategoryStore(hierarchy=tree)
            before = set(view.paths())
            into = view._children_of(path=target)
            other = view._children_of(path=source)
            if into is None or other is None:
                raise ValueError(f"Cannot merge {source!r} into {target!r}.")
            _merge_tree(into=into, other=other)
            return [path for path in view.paths() if path not in before]

        return self._change(edit=merge)

    @typechecked
    def remove(self, *, path: str) -> None:
        """*path* and every category under it go."""
        path = path.strip().lower()
        if not self.exists(path=path):
            raise ValueError(f"'{path}' does not exist.")
        segments = path.split(SEPARATOR)
        parent = SEPARATOR.join(segments[:-1])

        def drop(tree: Dict[Any, Any]) -> None:
            node = CategoryStore(hierarchy=tree)._children_of(path=parent)
            if node is None or segments[-1] not in node:
                raise ValueError(f"'{path}' does not exist.")
            del node[segments[-1]]

        self._change(edit=drop)

    @typechecked
    def _change(self, *, edit: Callable[[Dict[Any, Any]], T]) -> T:
        """Apply *edit* to the tree.

        With a categories file: to the file as
        it is now (an edit made in an editor meanwhile is kept), saved, and
        only then to the shared tree; a failed save changes nothing.
        """
        if self._yaml_path is None:
            return edit(self._hierarchy)
        fresh = load_categories(yaml_path=self._yaml_path)
        result = edit(fresh)
        save_categories(yaml_path=self._yaml_path, hierarchy=fresh)
        self._hierarchy.clear()
        self._hierarchy.update(fresh)
        return result
