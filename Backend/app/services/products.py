"""Product catalog service layer."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DealLineItem, Product
from app.schemas.crm import BulkDeleteRequest, BulkOperationResponse, ProductCreate, ProductUpdate
from app.services.audit import log_audit
from app.services.lookups import require_in_team


async def list_products(db: AsyncSession, *, team_id: UUID) -> list[Product]:
    """Return the catalog, newest first."""
    result = await db.execute(select(Product).where(Product.team_id == team_id).order_by(Product.created_at.desc()))
    return list(result.scalars())


async def create_product(
    db: AsyncSession, payload: ProductCreate, *, team_id: UUID, actor_id: str | None = None
) -> Product:
    """Add a product."""
    await _require_unused_sku(db, payload.sku, team_id=team_id)
    product = Product(team_id=team_id, **payload.model_dump())
    db.add(product)
    await db.flush()
    await _audit(db, product, "product.created", actor_id=actor_id)
    await db.commit()
    return product


async def update_product(
    db: AsyncSession, product_id: UUID, payload: ProductUpdate, *, team_id: UUID, actor_id: str | None = None
) -> Product:
    """Change a product. Existing line items keep the price they were sold at."""
    product = await require_in_team(db, Product, product_id, team_id=team_id)
    changes = payload.model_dump(exclude_unset=True)
    if "sku" in changes and changes["sku"] != product.sku:
        await _require_unused_sku(db, changes["sku"], team_id=team_id)
    for field, value in changes.items():
        setattr(product, field, value)
    await _audit(db, product, "product.updated", actor_id=actor_id, updated_fields=sorted(changes))
    await db.commit()
    return product


async def delete_product(db: AsyncSession, product_id: UUID, *, team_id: UUID, actor_id: str | None = None) -> None:
    """Delete a product that no deal uses."""
    product = await require_in_team(db, Product, product_id, team_id=team_id)
    if await _ids_in_use(db, {product_id}, team_id=team_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This product is used on a deal and cannot be deleted."
        )
    await _audit(db, product, "product.deleted", actor_id=actor_id)
    await db.delete(product)
    await db.commit()


async def bulk_delete_products(
    db: AsyncSession, payload: BulkDeleteRequest, *, team_id: UUID, actor_id: str | None = None
) -> BulkOperationResponse:
    """Delete products, skipping any that are used on a deal."""
    ids = set(payload.ids)
    deletable = ids - await _ids_in_use(db, ids, team_id=team_id)
    products = list(await db.scalars(select(Product).where(Product.team_id == team_id, Product.id.in_(deletable))))
    for product in products:
        await _audit(db, product, "product.deleted", actor_id=actor_id)
        await db.delete(product)
    await db.commit()
    return BulkOperationResponse(processed=len(products), skipped=len(ids) - len(products))


async def _ids_in_use(db: AsyncSession, ids: set[UUID], *, team_id: UUID) -> set[UUID]:
    return set(
        await db.scalars(
            select(DealLineItem.product_id).where(DealLineItem.team_id == team_id, DealLineItem.product_id.in_(ids))
        )
    )


async def _require_unused_sku(db: AsyncSession, sku: str, *, team_id: UUID) -> None:
    if await db.scalar(select(Product.id).where(Product.team_id == team_id, Product.sku == sku)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A product with this SKU already exists.")


async def _audit(
    db: AsyncSession, product: Product, action: str, *, actor_id: str | None = None, **metadata: Any
) -> None:
    await log_audit(
        db,
        action=action,
        entity_type="product",
        entity_id=str(product.id),
        actor_type="user",
        actor_id=actor_id,
        team_id=product.team_id,
        metadata={"sku": product.sku, "name": product.name, **metadata},
    )
