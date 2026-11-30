import logging
from contextlib import asynccontextmanager
from typing import Annotated

import psycopg
from fastapi import FastAPI, HTTPException, Query, Request
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from .db import RECOMMENDATIONS
from .events import EmbeddingBasis, InvalidEvent, normalize_registration
from .settings import database_url

log = logging.getLogger(__name__)


class CompanyCard(BaseModel):
    registration_number: str
    company_name: str
    state: str | None
    industry: str | None
    embedding_basis: EmbeddingBasis
    similarity: float


class RecommendationResponse(BaseModel):
    registration_number: str
    source_basis: EmbeddingBasis
    recommendations: list[CompanyCard]


@asynccontextmanager
async def lifespan(app: FastAPI):
    with ConnectionPool(
        database_url(),
        min_size=1,
        max_size=4,
        timeout=2,
        kwargs={
            "row_factory": dict_row,
            "connect_timeout": 3,
            "options": "-c statement_timeout=2000",
        },
    ) as pool:
        app.state.pool = pool
        yield


app = FastAPI(title="Company Recommendations", version="1.0.0", lifespan=lifespan)


@app.get(
    "/companies/{registration_number}/recommendations",
    responses={
        404: {"description": "Company is unknown or struck off"},
        503: {"description": "Recommendations are temporarily unavailable"},
    },
)
def recommendations(
    request: Request,
    registration_number: str,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> RecommendationResponse:
    try:
        registration = normalize_registration(registration_number)
    except InvalidEvent as exc:
        raise HTTPException(422, detail=str(exc)) from exc

    try:
        with request.app.state.pool.connection() as conn:
            result = conn.execute(RECOMMENDATIONS, (limit, registration)).fetchall()
    except (
        psycopg.OperationalError,
        psycopg.errors.QueryCanceled,
        psycopg.errors.UndefinedTable,
    ) as exc:
        log.warning("Recommendation query unavailable: %s", type(exc).__name__)
        raise HTTPException(503, detail="Recommendations temporarily unavailable") from exc

    if not result:
        raise HTTPException(404, detail="Company not found")
    return RecommendationResponse(
        registration_number=registration,
        source_basis=result[0]["source_basis"],
        recommendations=[
            CompanyCard.model_validate(row)
            for row in result
            if row["registration_number"] is not None
        ],
    )
