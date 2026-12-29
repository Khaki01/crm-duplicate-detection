import pytest

from app.domain.normalize import (
    is_blank,
    normalize_email,
    normalize_identifier,
    normalize_im,
    normalize_phone,
)


@pytest.mark.parametrize(
    "raw",
    ["+12025550102", "+1 (202) 555-0102", "+1 202 555 0102", "+1.202.555.0102", "(202) 555-0102"],
)
def test_phone_formats_normalize_to_e164(raw: str) -> None:
    assert normalize_phone(raw, "US") == "+12025550102"


def test_unparseable_phone_falls_back_to_digits() -> None:
    assert normalize_phone("+99 12", None) == "+9912"


def test_email_is_case_insensitive() -> None:
    assert normalize_email("  NINA.BELL@EXAMPLE.ORG ") == "nina.bell@example.org"


def test_im_handle_ignores_at_sign_and_case() -> None:
    assert normalize_im("@Nina_Bell") == "nina_bell"


@pytest.mark.parametrize("value", [None, "", "   ", [], {}])
def test_blank_values(value: object) -> None:
    assert is_blank(value)


@pytest.mark.parametrize("value", [0, False, "0", [0], "x"])
def test_zero_and_false_are_values(value: object) -> None:
    assert not is_blank(value)


def test_identifier_keeps_case_but_trims() -> None:
    assert normalize_identifier(" pi_3AbC ") == "pi_3AbC"
    assert normalize_identifier("") is None
