"""Per-cell verdict read and the explicit Adopt click (STOCKS-HORIZON-T2, ticket T2-D; plan 2.2)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from app.services import cell_adopt

router = APIRouter(prefix="/api/stocks/horizon-cells", tags=["horizon-cells"])


class AdoptBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidence_sha256: str
    expected_state_version: str


@router.get("/{strategy}/{direction}/{horizon}")
def get_cell(strategy: str, direction: str, horizon: str) -> dict:
    return cell_adopt.verdict_view(strategy, direction, horizon)


@router.post("/{strategy}/{direction}/{horizon}/adopt")
def adopt_cell(strategy: str, direction: str, horizon: str, body: AdoptBody) -> dict:
    try:
        return cell_adopt.adopt(strategy, direction, horizon, evidence_sha256=body.evidence_sha256,
                                expected_state_version=body.expected_state_version)
    except cell_adopt.AdoptError as exc:
        raise HTTPException(status_code=exc.status, detail={"code": exc.code, "message": exc.message}) from None
