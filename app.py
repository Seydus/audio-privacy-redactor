import os
import json
import shutil
import uuid
from datetime import datetime

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from privacy_redactor.audio_redaction import AudioPrivacyRedactor


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
OUTPUT_DIR = os.path.join(BASE_DIR, "outputs")
STATIC_DIR = os.path.join(BASE_DIR, "static")

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)

app = FastAPI(title="Audio Privacy Redactor")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

redactor: AudioPrivacyRedactor | None = None


class ManualRedactionRequest(BaseModel):
    source_filename: str
    redactions: list[dict]
    replacement: str = "beep"


@app.on_event("startup")
def load_redactor() -> None:
    global redactor
    whisper_model = os.getenv("WHISPER_MODEL", "small")
    redactor = AudioPrivacyRedactor(whisper_model)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "redactor_loaded": redactor is not None,
        "timestamp": datetime.now().isoformat(),
    }


@app.post("/api/redact")
def redact_audio(
    file: UploadFile = File(...),
    mode: str = Form("standard"),
    replacement: str = Form("beep"),
) -> dict:
    if redactor is None:
        raise HTTPException(status_code=503, detail="Redactor is still loading")

    if mode not in {"basic", "standard", "strict"}:
        raise HTTPException(status_code=400, detail="Unsupported redaction mode")

    if replacement not in {"beep", "mute"}:
        raise HTTPException(status_code=400, detail="Unsupported replacement type")

    if not file.content_type or not file.content_type.startswith("audio/"):
        raise HTTPException(status_code=400, detail="Please upload an audio file")

    extension = os.path.splitext(file.filename or "")[1] or ".mp3"
    job_id = str(uuid.uuid4())
    input_name = f"{job_id}{extension}"
    input_path = os.path.join(UPLOAD_DIR, input_name)
    output_name = f"redacted_{job_id}.mp3"
    output_path = os.path.join(OUTPUT_DIR, output_name)
    report_name = f"report_{job_id}.json"
    report_path = os.path.join(OUTPUT_DIR, report_name)

    with open(input_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    try:
        result = redactor.redact_file(
            input_path=input_path,
            output_path=output_path,
            mode=mode,
            replacement=replacement,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    response = {
        "job_id": job_id,
        "original_name": file.filename,
        "source_url": f"/api/source/{input_name}",
        "download_url": f"/api/file/{output_name}",
        "report_url": f"/api/file/{report_name}",
        "redaction_count": result["redaction_count"],
        "pii_found": result["pii_found"],
        "redactions": result["redactions"],
        "transcript": result["transcript"],
        "processing_time": result["processing_time"],
    }

    with open(report_path, "w", encoding="utf-8") as report_file:
        json.dump(response, report_file, indent=2)

    return response


@app.post("/api/manual-redact")
def manual_redact_audio(payload: ManualRedactionRequest) -> dict:
    if redactor is None:
        raise HTTPException(status_code=503, detail="Redactor is still loading")

    if payload.replacement not in {"beep", "mute"}:
        raise HTTPException(status_code=400, detail="Unsupported replacement type")

    source_name = os.path.basename(payload.source_filename)
    source_path = os.path.join(UPLOAD_DIR, source_name)
    if not os.path.exists(source_path):
        raise HTTPException(status_code=404, detail="Original uploaded audio was not found")

    job_id = str(uuid.uuid4())
    output_name = f"reviewed_{job_id}.mp3"
    output_path = os.path.join(OUTPUT_DIR, output_name)
    report_name = f"reviewed_report_{job_id}.json"
    report_path = os.path.join(OUTPUT_DIR, report_name)

    try:
        result = redactor.redact_ranges(
            input_path=source_path,
            output_path=output_path,
            redaction_segments=payload.redactions,
            replacement=payload.replacement,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    response = {
        "job_id": job_id,
        "source_url": f"/api/source/{source_name}",
        "download_url": f"/api/file/{output_name}",
        "report_url": f"/api/file/{report_name}",
        "redaction_count": result["redaction_count"],
        "pii_found": [],
        "redactions": result["redactions"],
        "transcript": "",
        "processing_time": result["processing_time"],
    }

    with open(report_path, "w", encoding="utf-8") as report_file:
        json.dump(response, report_file, indent=2)

    return response


@app.get("/api/file/{filename}")
def download_file(filename: str) -> FileResponse:
    safe_name = os.path.basename(filename)
    file_path = os.path.join(OUTPUT_DIR, safe_name)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="File not found")
    media_type = "application/json" if safe_name.endswith(".json") else "audio/mpeg"
    return FileResponse(file_path, filename=safe_name, media_type=media_type)


@app.get("/api/source/{filename}")
def source_file(filename: str) -> FileResponse:
    safe_name = os.path.basename(filename)
    file_path = os.path.join(UPLOAD_DIR, safe_name)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(file_path, filename=safe_name)


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
