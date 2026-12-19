"""CSV import and export routes."""

import base64
import json
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile, status
from pydantic import TypeAdapter, ValidationError

from app.jobs import IMPORT_QUEUE_THRESHOLD_BYTES, dispatch_job
from app.routers.deps import CurrentUser, Db
from app.schemas.crm import ImportPreviewResponse, ImportResultResponse
from app.services import import_export

router = APIRouter(tags=["import-export"])

ImportEntity = Literal["contacts", "accounts", "products"]
ExportEntity = Literal["contacts", "accounts", "products", "deals"]
_COLUMN_MAP = TypeAdapter(dict[str, str])


@router.get("/export/{entity}.csv", response_class=Response, responses={200: {"content": {"text/csv": {}}}})
async def get_export(entity: ExportEntity, db: Db, auth: CurrentUser) -> Response:
    """Download records as CSV."""
    content = await import_export.export_csv(db, entity, team_id=auth.team_id, actor_id=auth.user_id)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{entity}.csv"'},
    )


@router.post("/import/{entity}/preview", response_model=ImportPreviewResponse)
async def post_preview(
    entity: ImportEntity, _auth: CurrentUser, file: Annotated[UploadFile, File()]
) -> ImportPreviewResponse:
    """Show what is in a file and how its columns would be used."""
    return import_export.preview_csv(await import_export.read_upload(file), entity=entity)


@router.post("/import/{entity}", response_model=ImportResultResponse)
async def post_import(
    entity: ImportEntity,
    db: Db,
    auth: CurrentUser,
    file: Annotated[UploadFile, File()],
    column_map: Annotated[str | None, Form(description="JSON object: field to column name")] = None,
) -> ImportResultResponse:
    """Import a file. Large files are imported in the background."""
    content = await import_export.read_upload(file)
    mapping = _parse_column_map(column_map)
    if len(content) >= IMPORT_QUEUE_THRESHOLD_BYTES:
        import_export.check_csv(content, entity=entity, column_map=mapping)
        await dispatch_job(
            "csv_import_job",
            team_id=str(auth.team_id),
            entity=entity,
            content_b64=base64.b64encode(content).decode("ascii"),
            actor_id=auth.user_id,
            column_map=mapping,
        )
        return ImportResultResponse(entity=entity, created=0, skipped=0, failed=0, errors=[], queued=True)
    return await import_export.run_import(
        db, entity=entity, content=content, team_id=auth.team_id, actor_id=auth.user_id, column_map=mapping
    )


def _parse_column_map(value: str | None) -> dict[str, str] | None:
    if not value:
        return None
    try:
        return _COLUMN_MAP.validate_python(json.loads(value))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="column_map must be a JSON object of field names."
        ) from exc
