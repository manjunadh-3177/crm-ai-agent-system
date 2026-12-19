"""CSV import and export."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import HTTPException, UploadFile, status
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.agents.lead_intelligence import score_contact
from app.models import Account, Contact, Deal, Product
from app.schemas.crm import (
    AccountCreate,
    ContactCreate,
    ImportPreviewResponse,
    ImportResultResponse,
    ImportRowError,
    ProductCreate,
)
from app.services.audit import log_audit
from app.services.consent import record_consent

MAX_IMPORT_BYTES = 5_000_000
MAX_IMPORT_ROWS = 10_000
MAX_REPORTED_ERRORS = 200
PREVIEW_ROWS = 5

Row = dict[str, str]


@dataclass(frozen=True, slots=True)
class _ImportSpec:
    """How one kind of CSV file is read."""

    model: type[Any]
    schema: type[BaseModel]
    unique_field: str
    # Field -> other header names that mean the same thing.
    fields: dict[str, tuple[str, ...]]
    required: tuple[tuple[str, ...], ...]


_SPECS: dict[str, _ImportSpec] = {
    "contacts": _ImportSpec(
        model=Contact,
        schema=ContactCreate,
        unique_field="email",
        fields={
            "first_name": ("first", "given_name", "firstname"),
            "last_name": ("last", "surname", "family_name", "lastname"),
            "name": ("full_name", "contact_name", "contact"),
            "email": ("email_address", "work_email", "e_mail"),
            "phone": ("phone_number", "mobile", "mobile_phone", "telephone"),
            "job_title": ("title", "position", "role"),
            "account": ("company", "account_name", "company_name", "organization"),
            "description": ("notes",),
            "consent_email": ("email_consent", "email_opt_in"),
            "consent_sms": ("sms_consent", "sms_opt_in"),
        },
        required=(("email",), ("first_name", "name")),
    ),
    "accounts": _ImportSpec(
        model=Account,
        schema=AccountCreate,
        unique_field="name",
        fields={
            "name": ("company", "account", "account_name", "company_name"),
            "domain": ("website", "url"),
            "industry": ("sector",),
        },
        required=(("name",),),
    ),
    "products": _ImportSpec(
        model=Product,
        schema=ProductCreate,
        unique_field="sku",
        fields={
            "name": ("product", "product_name"),
            "sku": ("code", "product_code"),
            "price": ("unit_price", "amount"),
            "currency": (),
            "description": (),
        },
        required=(("name",), ("sku",), ("price",)),
    ),
}


# --- Import -------------------------------------------------------------------


async def read_upload(file: UploadFile) -> bytes:
    """Read an uploaded file without accepting an unbounded one."""
    content = await file.read(MAX_IMPORT_BYTES + 1)
    if len(content) > MAX_IMPORT_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"The file is larger than {MAX_IMPORT_BYTES // 1_000_000} MB. Split it and import each part.",
        )
    return content


def preview_csv(content: bytes, *, entity: str) -> ImportPreviewResponse:
    """Return the headers, the first rows and a suggested mapping."""
    headers, rows = _read_csv(content)
    return ImportPreviewResponse(
        headers=headers,
        rows=rows[:PREVIEW_ROWS],
        row_count=len(rows),
        suggested_map=suggest_column_map(headers, _SPECS[entity]),
    )


def suggest_column_map(headers: list[str], spec: _ImportSpec) -> dict[str, str]:
    """Match file headers to fields by name, ignoring case, spaces and order."""
    by_name: dict[str, str] = {}
    for header in headers:
        by_name.setdefault(re.sub(r"[^a-z0-9]+", "_", header.lower()).strip("_"), header)
    mapping: dict[str, str] = {}
    for field, aliases in spec.fields.items():
        match = next((by_name[name] for name in (field, *aliases) if name in by_name), None)
        if match is not None and match not in mapping.values():
            mapping[field] = match
    return mapping


def check_csv(
    content: bytes, *, entity: str, column_map: dict[str, str] | None = None
) -> tuple[list[Row], dict[str, str]]:
    """Read a file and decide which column fills which field. Raises when the file cannot be imported."""
    spec = _SPECS[entity]
    headers, rows = _read_csv(content)
    mapping = _check_mapping(column_map, headers, spec) if column_map else suggest_column_map(headers, spec)
    for options in spec.required:
        if not any(option in mapping for option in options):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"The file needs a column for {' or '.join(options).replace('_', ' ')}.",
            )
    return rows, mapping


async def run_import(
    db: AsyncSession,
    *,
    entity: str,
    content: bytes,
    team_id: UUID,
    actor_id: str | None = None,
    column_map: dict[str, str] | None = None,
) -> ImportResultResponse:
    """Import every valid row. A bad row is reported and does not stop the others."""
    spec = _SPECS[entity]
    rows, mapping = check_csv(content, entity=entity, column_map=column_map)
    column = getattr(spec.model, spec.unique_field)
    seen = set(await db.scalars(select(func.lower(column)).where(spec.model.team_id == team_id)))
    create: Callable[[Row], Awaitable[None]] = _Creator(db, spec, team_id=team_id, actor_id=actor_id).create
    created = skipped = failed = 0
    errors: list[ImportRowError] = []

    for number, raw_row in enumerate(rows, start=2):
        values = {field: raw_row.get(header, "") for field, header in mapping.items()}
        key = values.get(spec.unique_field, "").lower()
        message = None
        if key and key in seen:
            skipped += 1
            message = f"Skipped: this {spec.unique_field} already exists."
        else:
            try:
                # A savepoint keeps the earlier rows when this one is rejected by the database.
                async with db.begin_nested():
                    await create(values)
                created += 1
                seen.add(key)
            except ValidationError as exc:
                failed += 1
                message = _explain(exc)
            except IntegrityError:
                failed += 1
                message = "This row conflicts with an existing record."
            except DataError:
                failed += 1
                message = "This row has characters that cannot be saved."
        if message and len(errors) < MAX_REPORTED_ERRORS:
            errors.append(ImportRowError(row_number=number, message=message, row=raw_row))

    await log_audit(
        db,
        action="import.completed",
        entity_type=entity,
        actor_type="user",
        team_id=team_id,
        actor_id=actor_id,
        metadata={"created": created, "skipped": skipped, "failed": failed},
    )
    await db.commit()
    return ImportResultResponse(entity=entity, created=created, skipped=skipped, failed=failed, errors=errors)


class _Creator:
    """Turns a row into a record."""

    def __init__(self, db: AsyncSession, spec: _ImportSpec, *, team_id: UUID, actor_id: str | None) -> None:
        self.db = db
        self.spec = spec
        self.team_id = team_id
        self.actor_id = actor_id
        self._accounts: dict[str, UUID] = {}

    async def create(self, values: Row) -> None:
        values = {field: value for field, value in values.items() if value}
        account_name = values.pop("account", None)
        full_name = values.pop("name", None) if self.spec.model is Contact else None
        if full_name:
            first, _, last = full_name.partition(" ")
            values.setdefault("first_name", first)
            values.setdefault("last_name", last.strip())
        record = self.spec.model(team_id=self.team_id, **self.spec.schema.model_validate(values).model_dump())
        if not isinstance(record, Contact):
            self.db.add(record)
            await self.db.flush()
            return

        if account_name:
            record.account_id = await self._account_id(account_name)
        record.lead_score, record.lead_tier, record.lead_reason = score_contact(record)
        self.db.add(record)
        await self.db.flush()
        for channel in ("email", "sms"):
            if getattr(record, f"consent_{channel}"):
                await record_consent(
                    self.db, record, channel=channel, granted=True, source="import", actor_id=self.actor_id
                )

    async def _account_id(self, name: str) -> UUID:
        """Link to the account with this name, creating it when there is none."""
        key = name.lower()
        account_id = self._accounts.get(key)
        # The cached account may have been rolled back together with the row that created it.
        if account_id is None or await self.db.scalar(select(Account.id).where(Account.id == account_id)) is None:
            account_id = await self.db.scalar(
                select(Account.id).where(Account.team_id == self.team_id, func.lower(Account.name) == key).limit(1)
            )
        if account_id is None:
            account = Account(team_id=self.team_id, name=name[:255])
            self.db.add(account)
            await self.db.flush()
            account_id = account.id
        self._accounts[key] = account_id
        return account_id


def _read_csv(content: bytes) -> tuple[list[str], list[Row]]:
    try:
        text = content.decode("utf-8-sig")
        # Spreadsheets write semicolons or tabs in some languages.
        delimiter = max(",;\t", key=text.partition("\n")[0].count)
        reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
        headers = [header for header in (reader.fieldnames or []) if header and header.strip()]
        if not headers:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The file has no header row.")
        rows: list[Row] = []
        for raw in reader:
            row = {header: _unescape((raw.get(header) or "").strip()) for header in headers}
            if any(row.values()):
                rows.append(row)
            if len(rows) > MAX_IMPORT_ROWS:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"The file has more than {MAX_IMPORT_ROWS:,} rows. Split it and import each part.",
                )
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Save the file as UTF-8 CSV and try again."
        ) from exc
    except csv.Error as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The file is not a valid CSV.") from exc
    return headers, rows


def _check_mapping(column_map: dict[str, str], headers: list[str], spec: _ImportSpec) -> dict[str, str]:
    mapping = {field: header for field, header in column_map.items() if header}
    for field, header in mapping.items():
        if field not in spec.fields:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown field: {field}.")
        if header not in headers:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=f"The file has no column named {header}."
            )
    return mapping


def _explain(error: ValidationError) -> str:
    """Turn validation errors into one readable sentence per field."""
    problems = []
    for item in error.errors():
        field = str(item["loc"][0]).replace("_", " ") if item["loc"] else "row"
        text = "is required" if item["type"] == "missing" else item["msg"].removeprefix("Value error, ")
        problems.append(f"{field}: {text}")
    return "; ".join(problems)


# --- Export -------------------------------------------------------------------


async def export_csv(db: AsyncSession, entity: str, *, team_id: UUID, actor_id: str | None = None) -> str:
    """Export all records of one kind. The result can be imported again."""
    headers, rows = await _EXPORTS[entity](db, team_id)
    await log_audit(
        db,
        action="export.generated",
        entity_type=entity,
        actor_type="user",
        team_id=team_id,
        actor_id=actor_id,
        metadata={"rows": len(rows)},
    )
    await db.commit()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(headers)
    writer.writerows([_escape(value) for value in row] for row in rows)
    return buffer.getvalue()


Export = tuple[list[str], list[Iterable[Any]]]


async def _export_contacts(db: AsyncSession, team_id: UUID) -> Export:
    contacts = await db.scalars(
        select(Contact)
        .options(selectinload(Contact.account))
        .where(Contact.team_id == team_id)
        .order_by(Contact.created_at)
    )
    headers = [
        "first_name",
        "last_name",
        "email",
        "phone",
        "job_title",
        "account",
        "description",
        "consent_email",
        "consent_sms",
    ]
    return headers, [
        (
            contact.first_name,
            contact.last_name,
            contact.email,
            contact.phone,
            contact.job_title,
            contact.account.name if contact.account else None,
            contact.description,
            contact.consent_email,
            contact.consent_sms,
        )
        for contact in contacts
    ]


async def _export_accounts(db: AsyncSession, team_id: UUID) -> Export:
    accounts = await db.scalars(select(Account).where(Account.team_id == team_id).order_by(Account.created_at))
    return ["name", "domain", "industry"], [(account.name, account.domain, account.industry) for account in accounts]


async def _export_products(db: AsyncSession, team_id: UUID) -> Export:
    products = await db.scalars(select(Product).where(Product.team_id == team_id).order_by(Product.created_at))
    return ["name", "sku", "description", "price", "currency"], [
        (product.name, product.sku, product.description, product.price, product.currency) for product in products
    ]


async def _export_deals(db: AsyncSession, team_id: UUID) -> Export:
    deals = await db.scalars(
        select(Deal)
        .options(selectinload(Deal.stage), selectinload(Deal.contact), selectinload(Deal.account))
        .where(Deal.team_id == team_id)
        .order_by(Deal.created_at)
    )
    headers = [
        "name",
        "amount",
        "currency",
        "probability",
        "expected_close_date",
        "stage",
        "contact_email",
        "account_name",
    ]
    return headers, [
        (
            deal.name,
            deal.amount,
            deal.currency,
            deal.probability,
            deal.expected_close_date,
            deal.stage.name,
            deal.contact.email if deal.contact else None,
            deal.account.name if deal.account else None,
        )
        for deal in deals
    ]


_EXPORTS: dict[str, Callable[[AsyncSession, UUID], Awaitable[Export]]] = {
    "contacts": _export_contacts,
    "accounts": _export_accounts,
    "products": _export_products,
    "deals": _export_deals,
}


def _escape(value: Any) -> str:
    """Stop spreadsheets from running a cell as a formula. Phone numbers are safe as they are."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    text = str(value)
    is_number = re.fullmatch(r"[+-]?\d+(\.\d+)?", text) is not None
    return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) and not is_number else text


def _unescape(value: str) -> str:
    """Undo ``_escape`` when an exported file is imported again."""
    return value[1:] if re.match(r"'[=+\-@]", value) else value
