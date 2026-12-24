import json
import os
import shutil
from fastapi import FastAPI, File, Form, UploadFile, Depends, HTTPException, status
from fastapi.responses import FileResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt

from config import config
from database import init_db, SessionLocal
from models import RawFile, ProcessedFile, JobLog
from workflow import ExcelWriter, MappingEngine, TransformRegistry

app = FastAPI(title="Excel Matcher API")

# Security
security = HTTPBearer()


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    if not config.jwt_secret:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="JWT_SECRET is not configured",
        )
    token = credentials.credentials
    try:
        payload = jwt.decode(
            token, config.jwt_secret, algorithms=[config.jwt_algorithm]
        )
        return payload
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
        )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.on_event("startup")
def startup_event():
    init_db()
    config.upload_dir.mkdir(parents=True, exist_ok=True)
    config.output_dir.mkdir(parents=True, exist_ok=True)


@app.post("/process", summary="Upload raw Excel and run matcher")
async def process_excel(
    raw_file: UploadFile = File(...),
    info: str = Form("{}"),
    user: dict = Depends(get_current_user),
    db: SessionLocal = Depends(get_db),
):
    try:
        info_data = json.loads(info)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail="info must be valid JSON") from exc
    if not isinstance(info_data, dict):
        raise HTTPException(status_code=422, detail="info must be a JSON object")

    config.upload_dir.mkdir(parents=True, exist_ok=True)
    config.output_dir.mkdir(parents=True, exist_ok=True)

    upload_path = str(config.upload_dir / raw_file.filename)
    with open(upload_path, "wb") as buffer:
        shutil.copyfileobj(raw_file.file, buffer)

    raw_record = RawFile(filename=raw_file.filename, path=upload_path)
    db.add(raw_record)
    db.commit()
    db.refresh(raw_record)

    job_log = JobLog(raw_file_id=raw_record.id, status="pending", message="Job started")
    db.add(job_log)
    db.commit()
    db.refresh(job_log)

    output_path = str(config.output_dir / f"processed_{raw_file.filename}")

    try:
        engine = MappingEngine(registry=TransformRegistry(), writer=ExcelWriter())
        raise NotImplementedError(
            "Wire TemplateSchema and MappingSpec selection into MappingEngine.run()."
        )
    except NotImplementedError as nie:
        job_log.status = "error"
        job_log.message = str(nie)
        db.commit()
        raise HTTPException(status_code=501, detail=str(nie))
    except ValueError as ve:
        job_log.status = "error"
        job_log.message = str(ve)
        db.commit()
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        job_log.status = "error"
        job_log.message = str(e)
        db.commit()
        raise HTTPException(status_code=500, detail="Internal server error")

    processed_record = ProcessedFile(raw_file_id=raw_record.id, output_path=output_path)
    db.add(processed_record)
    job_log.status = "success"
    job_log.message = "Processing completed"
    db.commit()

    return FileResponse(
        output_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=os.path.basename(output_path),
    )
