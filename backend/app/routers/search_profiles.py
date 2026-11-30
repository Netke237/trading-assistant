"""CRUD for saved search profiles (MOBILE-P0 T6, #729). The snapshot is opaque JSON."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.search_profile import SearchProfileModel

router = APIRouter(prefix='/api/search-profiles', tags=['search-profiles'])

MAX_SNAPSHOT_BYTES = 256 * 1024
MAX_ID_LEN = 128
MAX_NAME_LEN = 200


def _non_empty(v: str, what: str) -> str:
    if not v.strip():
        raise ValueError(f'{what} must not be empty')
    return v


class _ProfileFields(BaseModel):
    name: str = Field(max_length=MAX_NAME_LEN)
    snapshot: dict[str, Any]
    schema_version: int = Field(ge=0)

    @field_validator('name')
    @classmethod
    def _name(cls, v: str) -> str:
        return _non_empty(v, 'name')

    @field_validator('snapshot')
    @classmethod
    def _snapshot(cls, v: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(v, ensure_ascii=False).encode('utf-8')) > MAX_SNAPSHOT_BYTES:
            raise ValueError(f'snapshot larger than {MAX_SNAPSHOT_BYTES} bytes')
        return v


class ProfileCreate(_ProfileFields):
    id: str = Field(max_length=MAX_ID_LEN)

    @field_validator('id')
    @classmethod
    def _id(cls, v: str) -> str:
        return _non_empty(v, 'id')


class ProfileReplace(_ProfileFields):
    pass


def _out(row: SearchProfileModel) -> dict:
    def iso(d: datetime | None) -> str | None:
        if d is None:
            return None
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.isoformat()

    return {
        'id': row.id,
        'name': row.name,
        'snapshot': row.snapshot,
        'schema_version': row.schema_version,
        'created_at': iso(row.created_at),
        'updated_at': iso(row.updated_at),
    }


@router.get('')
async def list_profiles(db: AsyncSession = Depends(get_db)) -> list[dict]:
    result = await db.execute(
        select(SearchProfileModel).order_by(SearchProfileModel.created_at, SearchProfileModel.id)
    )
    return [_out(r) for r in result.scalars().all()]


@router.post('', status_code=201)
async def create_profile(body: ProfileCreate, db: AsyncSession = Depends(get_db)) -> dict:
    """Create; an existing id is an idempotent no-op returning the stored row (never overwritten)."""
    existing = await db.get(SearchProfileModel, body.id)
    if existing is not None:
        return _out(existing)
    row = SearchProfileModel(
        id=body.id, name=body.name, snapshot=body.snapshot, schema_version=body.schema_version,
    )
    db.add(row)
    try:
        await db.commit()
    except IntegrityError:
        # Concurrent create of the same id: the loser returns the winner's row.
        await db.rollback()
        row = await db.get(SearchProfileModel, body.id)
        if row is None:
            raise
    await db.refresh(row)
    return _out(row)


@router.put('/{profile_id}')
async def replace_profile(profile_id: str, body: ProfileReplace, db: AsyncSession = Depends(get_db)) -> dict:
    row = await db.get(SearchProfileModel, profile_id)
    if row is None:
        raise HTTPException(status_code=404, detail='search profile not found')
    row.name = body.name
    row.snapshot = body.snapshot
    row.schema_version = body.schema_version
    row.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(row)
    return _out(row)


@router.delete('/{profile_id}', status_code=204)
async def delete_profile(profile_id: str, db: AsyncSession = Depends(get_db)) -> Response:
    row = await db.get(SearchProfileModel, profile_id)
    if row is not None:
        await db.delete(row)
        await db.commit()
    return Response(status_code=204)
