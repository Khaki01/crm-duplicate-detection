"""The revised schemas must accept the supplied data unchanged and reject bad input."""

import json
from pathlib import Path
from typing import Any

import pytest

from app.config import REPO_ROOT, Settings
from app.errors import ValidationFailed
from app.services.contracts import ContractValidator

MOCK = json.loads((REPO_ROOT / "mock.json").read_text(encoding="utf-8"))
VALIDATOR = ContractValidator(Settings().schemas_dir)


def request(**changes: Any) -> dict[str, Any]:
    body = dict(MOCK["requests"][0]["body"])
    body.pop("request_id")
    return body | changes


def test_schemas_are_valid_json_schema() -> None:
    from jsonschema import Draft202012Validator

    for name in ("deal.schema.json", "contact.schema.json"):
        Draft202012Validator.check_schema(json.loads(Path(REPO_ROOT, "schemas", name).read_text()))


@pytest.mark.parametrize("contact", MOCK["initial_state"]["contacts"], ids=lambda c: str(c["id"]))
def test_initial_contacts_are_valid(contact: dict[str, Any]) -> None:
    VALIDATOR.validate_contact(contact)


@pytest.mark.parametrize("deal", MOCK["initial_state"]["deals"], ids=lambda d: str(d["id"]))
def test_initial_deals_are_valid(deal: dict[str, Any]) -> None:
    VALIDATOR.validate_deal(deal, allow_system_fields=True)


@pytest.mark.parametrize(
    "body", [r["body"] for r in MOCK["requests"]], ids=lambda b: str(b["request_id"])
)
def test_every_mock_request_is_valid_without_request_id(body: dict[str, Any]) -> None:
    payload = {k: v for k, v in body.items() if k != "request_id"}
    VALIDATOR.validate_deal(payload)


@pytest.mark.parametrize(
    ("payload", "path"),
    [
        (request(contacts=[]), "/contacts"),
        (request(contacts=[{"contact": {"id": 1}, "is_primary": False}]), "/contacts"),
        (
            request(contacts=[{"contact": {"id": 1}, "is_primary": True},
                              {"contact": {"id": 2}, "is_primary": True}]),
            "/contacts",
        ),
        (request(contacts=[{"contact": {"id": 1, "first_name": "X"}, "is_primary": True}]),
         "/contacts/0/contact"),
        (request(contacts=[{"contact": {"phones": []}, "is_primary": True}]),
         "/contacts/0/contact"),
        (request(opportunity=100), ""),
        (request(stage_id="new"), "/stage_id"),
        (request(custom_fields={"signed_agreement": [1]}), "/custom_fields/signed_agreement"),
    ],
    ids=["no-contacts", "no-primary", "two-primaries", "reference-with-details",
         "contact-without-identity", "amount-without-currency", "stage-format", "file-field-type"],
)  # fmt: skip
def test_invalid_payloads(payload: dict[str, Any], path: str) -> None:
    with pytest.raises(ValidationFailed) as error:
        VALIDATOR.validate_deal(payload)
    assert any(d["path"].startswith(path) for d in error.value.details), error.value.details


def test_whatsapp_is_a_messenger_channel() -> None:
    VALIDATOR.validate_contact(
        {"id": 1, "im": [{"value_type": "WHATSAPP", "value": "+971501234567"}]}
    )
