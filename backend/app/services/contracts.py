"""JSON Schema validation against the published contracts in /schemas."""

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError, best_match
from referencing import Registry, Resource

from app.errors import ValidationFailed

SYSTEM_FIELDS = ("id", "version", "merged_into_id", "attachments")


def _format(error: ValidationError) -> dict[str, str]:
    # For anyOf/oneOf the most relevant sub-error explains the problem better than the parent.
    best = best_match([error]) or error
    path = "/" + "/".join(str(p) for p in best.absolute_path)
    return {"path": path, "message": best.message}


class ContractValidator:
    def __init__(self, schemas_dir: Path) -> None:
        deal = json.loads((schemas_dir / "deal.schema.json").read_text())
        contact = json.loads((schemas_dir / "contact.schema.json").read_text())
        registry: Registry[Any] = Registry().with_resources(
            [
                (deal["$id"], Resource.from_contents(deal)),
                (contact["$id"], Resource.from_contents(contact)),
            ]
        )
        self._deal = Draft202012Validator(deal, registry=registry)
        self._contact = Draft202012Validator(contact, registry=registry)

    @staticmethod
    def _check(validator: Draft202012Validator, data: Any, what: str) -> None:
        errors = sorted(validator.iter_errors(data), key=lambda e: list(map(str, e.path)))
        if errors:
            raise ValidationFailed(
                f"{what} does not match its schema", [_format(e) for e in errors]
            )

    def validate_deal(self, data: Any, *, allow_system_fields: bool = False) -> None:
        self._check(self._deal, data, "Deal")
        if not allow_system_fields:
            present = [f for f in SYSTEM_FIELDS if f in data]
            if present:
                raise ValidationFailed(
                    "System fields are assigned by the CRM",
                    [{"path": f"/{f}", "message": "not accepted on input"} for f in present],
                )

    def validate_contact(self, data: Any) -> None:
        self._check(self._contact, data, "Contact")
