import pytest

from app.domain.names import (
    COMMENTS,
    LEGAL,
    STUDENT_NAME,
    TITLE,
    NameMatch,
    compare_names,
    extract_student_names,
)


def names(**custom_fields: object) -> list:  # type: ignore[type-arg]
    title = custom_fields.pop("title", None)
    comments = custom_fields.pop("comments", None)
    return extract_student_names(custom_fields, title, comments)  # type: ignore[arg-type]


def test_name_from_title_marker() -> None:
    [name] = names(student_name=None, title="Student: Ray Sam")
    assert (name.raw, name.source) == ("Ray Sam", TITLE)


def test_name_from_comment_marker() -> None:
    [name] = names(comments="Student name: Maya Wood")
    assert (name.raw, name.source) == ("Maya Wood", COMMENTS)


@pytest.mark.parametrize("title", ["Online application", "Second child"])
def test_generic_titles_are_not_names(title: str) -> None:
    assert names(title=title) == []


def test_sources_are_ordered_by_trust_and_deduplicated() -> None:
    found = names(student_legal_name="John Michael Smith", student_name="John Smith",
                  title="Student: Smith John")  # fmt: skip
    assert [n.source for n in found] == [LEGAL, STUDENT_NAME]


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("John Smith", "John Smith", NameMatch.EXACT),
        ("Ray Sam", "Sam Ray", NameMatch.EXACT),
        ("José Pérez", "jose perez", NameMatch.EXACT),
        ("Alex Foxx", "Alex Fox", NameMatch.SIMILAR),
        ("Louis Cruz", "Luis Cruz", NameMatch.SIMILAR),
        ("John Smith", "John Michael Smith", NameMatch.SIMILAR),
        ("Emma Smith", "John Smith", NameMatch.DIFFERENT),
        ("Ethan Shaw", "John Smith", NameMatch.DIFFERENT),
        ("Al Li", "Ed Li", NameMatch.DIFFERENT),  # no typo tolerance for very short tokens
    ],
)
def test_compare(a: str, b: str, expected: NameMatch) -> None:
    assert compare_names(names(student_name=a), names(student_name=b)).result is expected


def test_missing_name() -> None:
    assert compare_names([], names(student_name="John Smith")).result is NameMatch.MISSING


def test_legal_names_decide_when_both_present() -> None:
    a = names(student_legal_name="John Smith", student_name="Johnny")
    b = names(student_legal_name="Jonathan Smith", student_name="Johnny")
    assert compare_names(a, b).result is NameMatch.DIFFERENT
