"""The contract the model must return, and the field catalogue the UI renders.

``SCHEMA_VERSION`` is stamped on every extraction row. Change the shape below and
you must bump it, or accuracy movements stop being attributable.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = "invoice-v1"


class ExtractedValue(BaseModel):
    """A single value plus the text the model claims it read it from.

    ``source_snippet`` is not decoration. The grounding stage looks for it in the
    document's text layer, and a value whose snippet cannot be found there is
    treated as a probable fabrication regardless of how plausible it looks.
    """

    model_config = ConfigDict(extra="ignore")

    value: str | None = None
    source_snippet: str | None = None

    @field_validator("value", "source_snippet", mode="before")
    @classmethod
    def _stringify(cls, v: Any) -> str | None:
        # Models sometimes return a bare number for an amount. Coerce rather
        # than fail — the transcription is still usable.
        if v is None:
            return None
        if isinstance(v, (int, float)):
            return str(v)
        text = str(v).strip()
        return text or None


class ExtractedLineItemModel(BaseModel):
    model_config = ConfigDict(extra="ignore")

    description: str | None = None
    quantity: str | None = None
    unit_price: str | None = None
    amount: str | None = None
    source_snippet: str | None = None

    @field_validator(
        "description", "quantity", "unit_price", "amount", "source_snippet", mode="before"
    )
    @classmethod
    def _stringify(cls, v: Any) -> str | None:
        if v is None:
            return None
        if isinstance(v, (int, float)):
            return str(v)
        text = str(v).strip()
        return text or None


class InvoiceExtraction(BaseModel):
    """What ``extract_invoice.txt`` asks for, one-to-one."""

    model_config = ConfigDict(extra="ignore")

    unreadable: bool = False
    reason: str | None = None

    vendor_name: ExtractedValue = Field(default_factory=ExtractedValue)
    vendor_address: ExtractedValue = Field(default_factory=ExtractedValue)
    vendor_tax_id: ExtractedValue = Field(default_factory=ExtractedValue)
    vendor_bank_account: ExtractedValue = Field(default_factory=ExtractedValue)

    invoice_number: ExtractedValue = Field(default_factory=ExtractedValue)
    purchase_order_number: ExtractedValue = Field(default_factory=ExtractedValue)
    issue_date: ExtractedValue = Field(default_factory=ExtractedValue)
    due_date: ExtractedValue = Field(default_factory=ExtractedValue)
    currency: ExtractedValue = Field(default_factory=ExtractedValue)

    subtotal: ExtractedValue = Field(default_factory=ExtractedValue)
    tax_amount: ExtractedValue = Field(default_factory=ExtractedValue)
    discount_amount: ExtractedValue = Field(default_factory=ExtractedValue)
    shipping_amount: ExtractedValue = Field(default_factory=ExtractedValue)
    total_amount: ExtractedValue = Field(default_factory=ExtractedValue)

    line_items: list[ExtractedLineItemModel] = Field(default_factory=list)


class FieldSpec(BaseModel):
    """Presentation and typing metadata for one field.

    Kept server-side so the review pane's grouping and ordering follow the
    extraction schema instead of drifting from it in a second copy.
    """

    name: str
    label: str
    data_type: Literal["string", "number", "date", "currency"]
    group: Literal["vendor", "invoice_details", "amounts"]
    required: bool = False
    # Amount fields participate in the reconciliation equation.
    reconciles: bool = False


FIELD_CATALOGUE: list[FieldSpec] = [
    FieldSpec(name="vendor_name", label="Name", data_type="string", group="vendor", required=True),
    FieldSpec(name="vendor_address", label="Address", data_type="string", group="vendor"),
    FieldSpec(name="vendor_tax_id", label="Tax ID", data_type="string", group="vendor"),
    FieldSpec(name="vendor_bank_account", label="Bank account", data_type="string", group="vendor"),
    FieldSpec(
        name="invoice_number",
        label="Number",
        data_type="string",
        group="invoice_details",
        required=True,
    ),
    FieldSpec(
        name="purchase_order_number", label="PO number", data_type="string", group="invoice_details"
    ),
    FieldSpec(
        name="issue_date", label="Issued", data_type="date", group="invoice_details", required=True
    ),
    FieldSpec(name="due_date", label="Due", data_type="date", group="invoice_details"),
    FieldSpec(
        name="currency",
        label="Currency",
        data_type="string",
        group="invoice_details",
        required=True,
    ),
    FieldSpec(
        name="subtotal", label="Subtotal", data_type="currency", group="amounts", reconciles=True
    ),
    FieldSpec(
        name="tax_amount", label="Tax", data_type="currency", group="amounts", reconciles=True
    ),
    FieldSpec(
        name="discount_amount",
        label="Discount",
        data_type="currency",
        group="amounts",
        reconciles=True,
    ),
    FieldSpec(
        name="shipping_amount",
        label="Shipping",
        data_type="currency",
        group="amounts",
        reconciles=True,
    ),
    FieldSpec(
        name="total_amount",
        label="Total",
        data_type="currency",
        group="amounts",
        required=True,
        reconciles=True,
    ),
]

FIELD_SPECS: dict[str, FieldSpec] = {spec.name: spec for spec in FIELD_CATALOGUE}
FIELD_ORDER: list[str] = [spec.name for spec in FIELD_CATALOGUE]
REQUIRED_FIELDS: list[str] = [spec.name for spec in FIELD_CATALOGUE if spec.required]


def spec_for(field_name: str) -> FieldSpec:
    return FIELD_SPECS.get(
        field_name,
        FieldSpec(
            name=field_name,
            label=field_name.replace("_", " ").title(),
            data_type="string",
            group="invoice_details",
        ),
    )


def _value_schema(description: str) -> dict[str, Any]:
    return {
        "type": "object",
        "description": description,
        "properties": {
            "value": {"type": ["string", "null"]},
            "source_snippet": {
                "type": ["string", "null"],
                "description": "Verbatim text from the document containing this value.",
            },
        },
        "required": ["value", "source_snippet"],
        "additionalProperties": False,
    }


def strict_json_schema() -> dict[str, Any]:
    """A hand-built schema for provider structured-output modes.

    Written by hand rather than taken from ``model_json_schema()`` because the
    structured-output dialect is narrower than full JSON Schema: every object
    needs ``additionalProperties: false`` and every property listed in
    ``required``, with optionality expressed as a nullable type. Generating it
    from Pydantic and then patching it up is the version of this that breaks
    quietly when the model changes.
    """
    line_item_cell = {"type": ["string", "null"]}
    return {
        "type": "object",
        "properties": {
            "unreadable": {"type": "boolean"},
            "reason": {"type": ["string", "null"]},
            **{spec.name: _value_schema(spec.label) for spec in FIELD_CATALOGUE},
            "line_items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "description": line_item_cell,
                        "quantity": line_item_cell,
                        "unit_price": line_item_cell,
                        "amount": line_item_cell,
                        "source_snippet": line_item_cell,
                    },
                    "required": [
                        "description",
                        "quantity",
                        "unit_price",
                        "amount",
                        "source_snippet",
                    ],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["unreadable", "reason", *FIELD_ORDER, "line_items"],
        "additionalProperties": False,
    }
