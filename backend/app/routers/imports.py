import csv
from io import StringIO

import re

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.feedback import FeedbackCreate, FeedbackImportRow
from app.security import get_current_user
from app.services.feedback_service import create_feedback
from app.services.feedback_update_events import publish_feedback_update

router = APIRouter(prefix="/api/feedback/import", tags=["feedback import"])
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_IMPORT_ROWS = 1000
@router.post("")
async def import_csv(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=415, detail="CSV files are supported for record import")
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds the 10 MB upload limit")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8 encoded") from exc

    reader = csv.DictReader(StringIO(content))
    normalize_header = lambda header: re.sub(r"[^a-z0-9]+", "_", header.strip().lower()).strip("_")
    headers = {normalize_header(header) for header in (reader.fieldnames or []) if header}
    required = {"customer_name", "message"}
    if not required.issubset(headers):
        raise HTTPException(
            status_code=422,
            detail={"message": "CSV requires customer_name and message headers", "required_headers": sorted(required)},
        )

    created_ids = []
    errors = []
    records_seen = 0
    for row_number, raw_row in enumerate(reader, start=2):
        if row_number > MAX_IMPORT_ROWS + 1:
            errors.append({"row": row_number, "error": f"Import is limited to {MAX_IMPORT_ROWS} records"})
            break
        records_seen += 1
        normalized = {normalize_header(key or ""): (value or "").strip() for key, value in raw_row.items()}
        try:
            record = FeedbackImportRow.model_validate(normalized)
            item = create_feedback(db, FeedbackCreate(**record.model_dump()), current_user.business_id)
            created_ids.append(item.id)
        except (ValidationError, ValueError, SQLAlchemyError) as exc:
            db.rollback()
            detail = str(exc)
            errors.append({"row": row_number, "error": detail})

    if created_ids:
        # Imports finish their existing synchronous analysis before returning;
        # one event of each kind refreshes open Priority Score and Action pages.
        latest_feedback_id = created_ids[-1]
        publish_feedback_update(current_user.business_id, "action_available", latest_feedback_id)
        publish_feedback_update(current_user.business_id, "analysis_completed", latest_feedback_id)

    return {
        "filename": file.filename,
        "records_seen": records_seen,
        "created_count": len(created_ids),
        "created_feedback_ids": created_ids,
        "error_count": len(errors),
        "errors": errors,
        "analysis_applied": True,
    }


@router.post("/pdf-preview")
async def preview_pdf(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=415, detail="Upload a PDF document")
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds the 10 MB upload limit")
    try:
        from pypdf import PdfReader
        from io import BytesIO

        reader = PdfReader(BytesIO(raw))
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:
        raise HTTPException(status_code=422, detail="PDF text could not be extracted") from exc
    return {
        "filename": file.filename,
        "page_count": len(pages),
        "pages": [{"page": index + 1, "text": text} for index, text in enumerate(pages)],
        "records_created": 0,
        "limitation": "PDF text is returned for review only. Generic PDFs do not define reliable customer, product, date, or feedback fields; map them explicitly before creating feedback records.",
    }
