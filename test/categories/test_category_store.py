"""CategoryStore: the category tree behind the dropdown and the new-category
screen.  Matching finds a category from any remembered fragment; additions
are previewed, checked for look-alikes and saved to the categories file."""

from pathlib import Path
from typing import Any, Dict

import pytest
import yaml

from tui_labeller.categories import category_store
from tui_labeller.categories.category_store import CategoryStore
from tui_labeller.categories.category_yaml import CategorySaveError


def _tree() -> Dict[str, Any]:
    return {
        "groceries": {"ah": {}, "ekoplaza": {}},
        "repairs": {
            "bike": {},
            "car": {},
            "house": {"kitchen": {"plumbing": {}}},
        },
        "restaurant": {},
        "transportation": {"benzine": {}},
    }


def _store() -> CategoryStore:
    return CategoryStore(hierarchy=_tree())


def test_paths_lists_every_node_including_parents() -> None:
    assert _store().paths() == [
        "groceries",
        "groceries:ah",
        "groceries:ekoplaza",
        "repairs",
        "repairs:bike",
        "repairs:car",
        "repairs:house",
        "repairs:house:kitchen",
        "repairs:house:kitchen:plumbing",
        "restaurant",
        "transportation",
        "transportation:benzine",
    ]


def test_exists_is_case_insensitive_and_false_for_empty() -> None:
    store = _store()
    assert store.exists(path="groceries:ah")
    assert store.exists(path=" Groceries:AH ")
    assert store.exists(path="repairs")
    assert not store.exists(path="")
    assert not store.exists(path="groceries:lidl")
    assert not store.exists(path="groceries:")


def test_children_are_alphabetical_and_empty_path_is_the_root() -> None:
    store = _store()
    assert store.children(path="") == [
        "groceries",
        "repairs",
        "restaurant",
        "transportation",
    ]
    assert store.children(path="repairs") == ["bike", "car", "house"]
    assert store.children(path="restaurant") == []
    assert store.children(path="nope") == []


def test_tree_with_none_leaves_is_read_like_empty_dicts() -> None:
    store = CategoryStore(hierarchy={"a": {"b": None}, "c": None})
    assert store.paths() == ["a", "a:b", "c"]
    assert store.exists(path="a:b")
    assert store.children(path="a:b") == []


def test_empty_text_matches_everything() -> None:
    store = _store()
    assert store.matches(text="") == store.paths()
    assert store.matches(text="  ") == store.paths()
    assert store.matches(text="*") == store.paths()


def test_matches_rank_exact_then_prefix_then_segment_then_contains() -> None:
    store = CategoryStore(
        hierarchy={
            "car": {},
            "carwash": {},
            "repairs": {"car": {}, "oscar": {}},
            "scarf": {},
        }
    )
    assert store.matches(text="car") == [
        "car",  # exact
        "carwash",  # path starts with the text
        "repairs:car",  # a segment starts with the text
        "repairs:oscar",  # contains
        "scarf",
    ]


def test_a_fragment_finds_a_deep_category() -> None:
    assert _store().matches(text="plumb") == ["repairs:house:kitchen:plumbing"]


def test_matching_ignores_case_and_handles_a_colon_in_the_text() -> None:
    store = _store()
    assert store.matches(text="GROC") == [
        "groceries",
        "groceries:ah",
        "groceries:ekoplaza",
    ]
    assert store.matches(text="house:kit") == [
        "repairs:house:kitchen",
        "repairs:house:kitchen:plumbing",
    ]


def test_wildcard_chunks_must_occur_in_order() -> None:
    store = _store()
    assert store.matches(text="gro*plaza") == ["groceries:ekoplaza"]
    assert store.matches(text="plaza*gro") == []
    assert store.matches(text="rep*kit*") == [
        "repairs:house:kitchen",
        "repairs:house:kitchen:plumbing",
    ]


def test_no_match_is_an_empty_list() -> None:
    assert _store().matches(text="grocries") == []


def test_deepest_existing_ancestor() -> None:
    store = _store()
    assert store.deepest_existing_ancestor(path="repairs:garden:shed") == (
        "repairs",
        "garden:shed",
    )
    assert store.deepest_existing_ancestor(path="x:y") == ("", "x:y")
    assert store.deepest_existing_ancestor(path="repairs:bike") == (
        "repairs:bike",
        "",
    )
    assert store.deepest_existing_ancestor(path="") == ("", "")
    assert store.deepest_existing_ancestor(path=":Repairs::Garden:") == (
        "repairs",
        "garden",
    )


def test_plan_lists_every_node_that_would_be_created() -> None:
    plan = _store().plan_addition(parent="repairs", text="garden:shed")
    assert plan.error is None
    assert plan.full_path == "repairs:garden:shed"
    assert plan.created == ("repairs:garden", "repairs:garden:shed")
    assert not plan.already_exists


def test_plan_under_the_root_and_through_existing_nodes() -> None:
    store = _store()
    assert store.plan_addition(parent="", text="Travel").created == ("travel",)
    plan = store.plan_addition(parent="", text="repairs:house:roof")
    assert plan.created == ("repairs:house:roof",)


@pytest.mark.parametrize(
    "parent, text",
    [
        ("repairs", ""),
        ("repairs", "   "),
        ("repairs", "a::b"),
        ("repairs", ":a"),
        ("repairs", "a:"),
        ("repairs", "a-b"),
        ("repairs", "a b"),
        ("nope", "a"),
    ],
)
def test_plan_reports_an_error(parent: str, text: str) -> None:
    plan = _store().plan_addition(parent=parent, text=text)
    assert plan.error
    assert plan.created == ()
    assert not plan.already_exists


def test_plan_for_an_existing_path() -> None:
    plan = _store().plan_addition(parent="repairs", text="bike")
    assert plan.error is None
    assert plan.already_exists
    assert plan.created == ()
    assert plan.full_path == "repairs:bike"


def test_look_alike_by_spelling_and_by_prefix() -> None:
    store = _store()
    assert store.plan_addition(parent="", text="grocries").look_alikes == (
        "groceries",
    )
    assert store.plan_addition(parent="", text="transport").look_alikes == (
        "transportation",
    )
    assert store.plan_addition(
        parent="repairs", text="bikes:chain"
    ).look_alikes == ("repairs:bike",)


def test_distinct_names_are_not_look_alikes() -> None:
    store = _store()
    assert store.plan_addition(parent="repairs", text="boat").look_alikes == ()
    assert store.plan_addition(parent="", text="travel").look_alikes == ()


def test_same_name_elsewhere_is_reported() -> None:
    store = _store()
    plan = store.plan_addition(parent="restaurant", text="ah")
    assert plan.same_name_elsewhere == ("groceries:ah",)
    assert plan.look_alikes == ()
    assert (
        store.plan_addition(parent="groceries", text="lidl").same_name_elsewhere
        == ()
    )


def test_add_in_memory_mutates_the_given_tree() -> None:
    tree = _tree()
    store = CategoryStore(hierarchy=tree)

    created = store.add(path="repairs:garden:shed")

    assert created == ["repairs:garden", "repairs:garden:shed"]
    assert tree["repairs"]["garden"] == {"shed": {}}
    assert store.exists(path="repairs:garden:shed")
    assert store.add(path="repairs:garden:shed") == []


def test_add_rejects_an_invalid_path() -> None:
    with pytest.raises(ValueError):
        _store().add(path="repairs::x")


def test_add_writes_the_file_and_updates_the_shared_tree(
    tmp_path: Path,
) -> None:
    path = tmp_path / "categories.yaml"
    path.write_text(yaml.safe_dump(_tree()), encoding="utf-8")
    tree = _tree()
    store = CategoryStore(hierarchy=tree, yaml_path=str(path))

    store.add(path="repairs:house:kitchen:tap")

    on_disk = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert on_disk["repairs"]["house"]["kitchen"] == {
        "plumbing": {},
        "tap": {},
    }
    assert tree["repairs"]["house"]["kitchen"] == {"plumbing": {}, "tap": {}}


def test_add_keeps_an_edit_made_in_an_editor_meanwhile(
    tmp_path: Path,
) -> None:
    path = tmp_path / "categories.yaml"
    path.write_text(yaml.safe_dump(_tree()), encoding="utf-8")
    tree = _tree()
    store = CategoryStore(hierarchy=tree, yaml_path=str(path))

    edited = _tree()
    edited["hobby"] = {"music": {}}
    path.write_text(yaml.safe_dump(edited), encoding="utf-8")

    store.add(path="repairs:boat")

    on_disk = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert on_disk["hobby"] == {"music": {}}
    assert on_disk["repairs"]["boat"] == {}
    assert store.exists(path="hobby:music")
    assert tree["hobby"] == {"music": {}}


def test_failed_save_changes_neither_file_nor_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "categories.yaml"
    original = yaml.safe_dump(_tree())
    path.write_text(original, encoding="utf-8")
    tree = _tree()
    store = CategoryStore(hierarchy=tree, yaml_path=str(path))

    def refuse(**_kwargs: object) -> None:
        raise CategorySaveError("disk full")

    monkeypatch.setattr(category_store, "save_categories", refuse)
    with pytest.raises(CategorySaveError):
        store.add(path="repairs:boat")

    assert path.read_text(encoding="utf-8") == original
    assert tree == _tree()


# ------------------------------------------------- one letter apart


@pytest.mark.parametrize(
    "a, b, spans",
    [
        ("kwarttgeld", "kwartgeld", ((5, 6), (5, 5))),  # a letter too many
        ("kwartgeld", "kwarttgeld", ((5, 5), (5, 6))),  # a letter missing
        ("kwartgeld", "kwartgelt", ((8, 9), (8, 9))),  # a letter changed
        ("a:kwartgeld", "a:kwartgelt", ((10, 11), (10, 11))),
    ],
)
def test_letter_difference_says_which_letter(
    a: str, b: str, spans: object
) -> None:
    assert category_store.letter_difference(a=a, b=b) == spans


@pytest.mark.parametrize(
    "a, b",
    [
        ("kwartgeld", "kwartgeld"),  # the same
        ("kwartgeld", "kwrtgelt"),  # two letters
        ("periode:2024", "periode:2025"),  # a year: different on purpose
        ("club1", "club2"),
        ("a:bc", "abc"),  # a colon: another depth
        ("a:b", "a:"),
    ],
)
def test_not_one_letter_apart(a: str, b: str) -> None:
    assert not category_store.one_letter_apart(a=a, b=b)


def _spelt() -> Dict[str, Any]:
    return {
        "kwartgeld": {"periode": {"sportclub": {}, "tijdschrift": {}}},
        "kwarttgeld": {"periode": {"vrijetijd": {}}},
        "kwartgelt": {},
        "ledenclub": {"periode": {}},
    }


def test_one_letter_off_finds_existing_paths_at_the_same_depth() -> None:
    store = CategoryStore(hierarchy=_spelt())
    assert store.one_letter_off(path="kwarttgeld:periode:sportclub") == [
        "kwartgeld:periode:sportclub"
    ]
    assert store.one_letter_off(path="kwartgeld:periode:tijdschrif") == [
        "kwartgeld:periode:tijdschrift"
    ]
    assert store.one_letter_off(path="ledenclub:periode:sportclub") == []
    assert store.one_letter_off(path="") == []


def test_spellings_along_a_path_follow_a_chain_of_siblings() -> None:
    store = CategoryStore(hierarchy=_spelt())
    found = store.spellings_along(path="kwarttgeld:periode:vrijetijd")
    assert len(found) == 1
    # kwarttgeld and kwartgelt are two letters apart, both one from
    # kwartgeld.
    assert found[0].parent == ""
    assert found[0].paths == ("kwartgeld", "kwartgelt", "kwarttgeld")
    assert store.spellings_along(path="ledenclub:periode") == []
    # Only the parts that exist count.
    assert store.spellings_along(path="kwartgeldd") == []


def test_with_path_is_a_copy_with_the_path_added() -> None:
    store = CategoryStore(hierarchy=_spelt())
    view = store.with_path(path="ledenclub:periode:klok")
    assert view.exists(path="ledenclub:periode:klok")
    assert not store.exists(path="ledenclub:periode:klok")


def test_merge_into_then_remove_collapses_two_spellings(
    tmp_path: Path,
) -> None:
    path = tmp_path / "categories.yaml"
    path.write_text(yaml.safe_dump(_spelt()), encoding="utf-8")
    tree = _spelt()
    store = CategoryStore(hierarchy=tree, yaml_path=str(path))

    created = store.merge_into(source="kwarttgeld", target="kwartgeld")
    assert created == ["kwartgeld:periode:vrijetijd"]
    store.remove(path="kwarttgeld")

    on_disk = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert on_disk["kwartgeld"] == {
        "periode": {"sportclub": {}, "tijdschrift": {}, "vrijetijd": {}}
    }
    assert "kwarttgeld" not in on_disk and "kwarttgeld" not in tree
    assert store.exists(path="kwartgeld:periode:vrijetijd")


def test_merge_refuses_a_path_into_itself_or_a_missing_one() -> None:
    store = CategoryStore(hierarchy=_spelt())
    for source, target in (
        ("kwartgeld", "kwartgeld:periode"),
        ("kwartgeld", "kwartgeld"),
        ("nergens", "kwartgeld"),
    ):
        with pytest.raises(ValueError):
            store.merge_into(source=source, target=target)
    with pytest.raises(ValueError):
        store.remove(path="nergens")
    assert not store.exists(path="repairs:boat")


@pytest.mark.parametrize(
    "position, expected",
    [
        (0, "periode:sportclub"),  # the whole first part and its ':'
        (3, "kwaperiode:sportclub"),  # from the middle of a part
        (9, "kwartgeldperiode:sportclub"),  # on the ':': only the ':'
        (18, "kwartgeld:periode:"),  # the last part: up to the end
        (27, "kwartgeld:periode:sportclub"),  # at the end: nothing
    ],
)
def test_cut_to_separator(position: int, expected: str) -> None:
    text = "kwartgeld:periode:sportclub"
    assert (
        category_store.cut_to_separator(text=text, position=position)
        == expected
    )
