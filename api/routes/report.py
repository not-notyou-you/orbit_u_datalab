# api/routes/report.py
"""GET /api/datasets/{id}/report - laporan PDF komprehensif (report.md).

Generasinya sinkron, bukan job/job_id + polling: laporan hanya membaca
statistik dan chart agregat yang sudah murah dihitung (query DB + PNG kecil
lewat matplotlib), beda dari job ETL yang bisa berjam-jam. Pola ini konsisten
dengan download_dataset() di datasets.py (ZIP dataset), bukan pola job
background di dataset_manager.py yang dipakai untuk pipeline ingesti."""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from api.deps import get_db
from etl.database_client import DatabaseClient
from etl.dataset_manager import DatasetManager
from etl.report_generator import ReportGenerationError, ReportGenerator

Audience = Literal["engineer", "analyst", "weather"]
_AUDIENCE_DESC = ("Who the report is for: engineer (pipeline/quality, default), analyst (statistics), "
                  "weather (early-warning bulletin)")


def _download_name(slug: str, audience: str, ext: str) -> str:
    return f"{slug}_report.{ext}" if audience == "engineer" else f"{slug}_{audience}_report.{ext}"

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/{dataset_id}/report", summary="Comprehensive PDF report for a dataset")
def get_dataset_report(
    dataset_id: int,
    force: bool = Query(False, description="Skip the cache and regenerate the report"),
    audience: Audience = Query("engineer", description=_AUDIENCE_DESC),
    db: DatabaseClient = Depends(get_db),
) -> FileResponse:
    info = DatasetManager(db).get_dataset(dataset_id)
    if info is None:
        raise HTTPException(404, f"Dataset {dataset_id} not found")

    try:
        pdf_path = ReportGenerator(dataset_id, db, audience).generate(force=force)
    except ReportGenerationError as exc:
        raise HTTPException(400, str(exc)) from exc

    from etl import folder_manager as fm
    filename = _download_name(fm.slugify(info['name']), audience, "pdf")
    return FileResponse(str(pdf_path), filename=filename, media_type="application/pdf")


@router.get("/{dataset_id}/report/json", summary="Report summary in JSON format (Section 10)")
def get_dataset_report_json(
    dataset_id: int,
    force: bool = Query(False, description="Skip the cache and regenerate the report"),
    audience: Audience = Query("engineer", description=_AUDIENCE_DESC),
    db: DatabaseClient = Depends(get_db),
) -> FileResponse:
    """JSON ditulis di samping PDF (stem sama) oleh ReportGenerator, jadi
    endpoint ini memakai cache yang sama dengan endpoint PDF."""
    info = DatasetManager(db).get_dataset(dataset_id)
    if info is None:
        raise HTTPException(404, f"Dataset {dataset_id} not found")

    try:
        pdf_path = ReportGenerator(dataset_id, db, audience).generate(force=force)
        json_path = pdf_path.with_suffix(".json")
        if not json_path.exists():  # laporan cache lama (v1) tanpa JSON
            json_path = ReportGenerator(dataset_id, db, audience).generate(force=True).with_suffix(".json")
    except ReportGenerationError as exc:
        raise HTTPException(400, str(exc)) from exc

    from etl import folder_manager as fm
    filename = _download_name(fm.slugify(info['name']), audience, "json")
    return FileResponse(str(json_path), filename=filename, media_type="application/json")
