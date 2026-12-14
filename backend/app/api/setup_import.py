"""
Excel bulk setup (Super Admin only): services/setup_import.py does the work.

GET  /org/setup-import/template   the template (.xlsx) with the Master lists as dropdowns
POST /org/setup-import/check      check a filled file: errors, or what would be created (nothing saved)
POST /org/setup-import/errors     the same file with the errors highlighted (.xlsx)
POST /org/setup-import            import it: everything is created in one transaction, or nothing

Manual entry is unchanged; projects are created ready to kick off and are never kicked off here.
"""

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from app.api.ownership import account
from app.database.database import SessionLocal
from app.services import audit
from app.services import setup_import as S

router = APIRouter(prefix="/org/setup-import", tags=["Excel setup (Super Admin)"])


def _super_admin(request: Request) -> dict:
    me = account(request)
    if me.get("role") != "client":
        raise HTTPException(status_code=403, detail="Only the Super Admin can set up from Excel.")
    return me


async def _read(file: UploadFile) -> bytes:
    name = (file.filename or "").lower()
    if not name.endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="Upload an Excel workbook (.xlsx).")
    data = await file.read(S.MAX_BYTES + 1)
    if len(data) > S.MAX_BYTES:
        raise HTTPException(status_code=413, detail="The file is larger than 5 MB.")
    return data


def _file_problem(e: S.ImportError_) -> HTTPException:
    return HTTPException(status_code=400, detail=str(e))


def _xlsx(data: bytes, filename: str) -> Response:
    return Response(content=data, media_type=S.XLSX_TYPE,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/template")
def template(request: Request):
    _super_admin(request)
    db = SessionLocal()
    try:
        data = S.build_template(db)
    finally:
        db.close()
    return _xlsx(data, "ShelfVoice-setup-template.xlsx")


@router.post("/check")
async def check(request: Request, file: UploadFile = File(...)):
    _super_admin(request)
    data = await _read(file)
    try:
        result = await run_in_threadpool(S.execute, request, data, save=False)
    except S.ImportError_ as e:
        raise _file_problem(e)
    return result


@router.post("/errors")
async def errors(request: Request, file: UploadFile = File(...)):
    _super_admin(request)
    data = await _read(file)
    try:
        result = await run_in_threadpool(S.execute, request, data, save=False)
    except S.ImportError_ as e:
        raise _file_problem(e)
    marked = await run_in_threadpool(S.error_workbook, data, result["errors"])
    base = (file.filename or "setup.xlsx").rsplit(".", 1)[0]
    return _xlsx(marked, f"{base}-errors.xlsx")


@router.post("", status_code=201)
async def run_import(request: Request, file: UploadFile = File(...)):
    _super_admin(request)
    data = await _read(file)
    try:
        result = await run_in_threadpool(S.execute, request, data, save=True)
    except S.ImportError_ as e:
        raise _file_problem(e)
    if not result["ok"]:
        raise HTTPException(status_code=400, detail={"code": "import_invalid", "message": "Nothing was saved: fix the problems "
                                                     "listed and upload the file again.", "errors": result["errors"],
                                                     "summary": result["summary"]})
    c = result["summary"]["counts"]
    audit.note(request, summary=f"Set up from Excel: {c['categories']} categories, {c['products']} products, "
                                f"{c['recipes']} recipes, {c['projects']} projects, {c['plans']} survey plans, "
                                f"{c['questions']} questions", details={"counts": c})
    return result
