"""Product catalog routes."""

from uuid import UUID

from fastapi import APIRouter, status

from app.models import Product
from app.routers.deps import CurrentUser, Db
from app.schemas.crm import BulkDeleteRequest, BulkOperationResponse, ProductCreate, ProductRead, ProductUpdate
from app.services import products

router = APIRouter(prefix="/products", tags=["products"])


@router.get("", response_model=list[ProductRead])
async def get_products(db: Db, auth: CurrentUser) -> list[Product]:
    """Return the catalog."""
    return await products.list_products(db, team_id=auth.team_id)


@router.post("", response_model=ProductRead, status_code=status.HTTP_201_CREATED)
async def post_product(payload: ProductCreate, db: Db, auth: CurrentUser) -> Product:
    """Add a product."""
    return await products.create_product(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.post("/bulk-delete", response_model=BulkOperationResponse)
async def post_bulk_delete(payload: BulkDeleteRequest, db: Db, auth: CurrentUser) -> BulkOperationResponse:
    """Delete several products."""
    return await products.bulk_delete_products(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.patch("/{product_id}", response_model=ProductRead)
async def patch_product(product_id: UUID, payload: ProductUpdate, db: Db, auth: CurrentUser) -> Product:
    """Change a product."""
    return await products.update_product(db, product_id, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product(product_id: UUID, db: Db, auth: CurrentUser) -> None:
    """Delete a product."""
    await products.delete_product(db, product_id, team_id=auth.team_id, actor_id=auth.user_id)
