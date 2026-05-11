# Audio Privacy Redactor

Audio Privacy Redactor is a local FastAPI web app for finding and removing sensitive information from audio recordings. It transcribes uploaded audio with Whisper, detects private details in the transcript, maps those detections back to timestamps, and exports a redacted MP3 plus a JSON report.

## Features

- Upload an audio file from the browser.
- Transcribe English audio with OpenAI Whisper.
- Detect common private information such as emails, phone numbers, dates, ID numbers, long numbers, names, addresses, companies, and spoken cue-based details.
- Choose a redaction level:
  - `basic`: emails and phone numbers.
  - `standard`: emails, phone numbers, dates, IDs, and long numbers.
  - `strict`: standard detections plus names, addresses, companies, project names, and additional cue-based redactions.
- Replace sensitive audio ranges with either a beep or silence.
- Review the original audio, redacted audio, detected items, timeline, transcript, and processing metadata.
- Download the redacted MP3 and JSON report.
- Manually submit redaction ranges through the API for review workflows.

## Project Structure

```text
.
|-- app.py                         # FastAPI app and API routes
|-- privacy_redactor/
|   |-- audio_redaction.py          # Whisper transcription and audio redaction logic
|   `-- pii_detector.py             # PII detection rules
|-- static/
|   |-- index.html                  # Browser UI
|   |-- app.js                      # Frontend behavior
|   `-- styles.css                  # UI styles
|-- requirements.txt                # Python dependencies
`-- run_app.cmd                     # Windows helper script
```

The app creates local runtime folders such as `uploads/`, `outputs/`, `models/`, and `.ffmpeg-bin/`. These can become large and are intentionally ignored by Git.

## Requirements

- Python 3.10 or newer.
- A working internet connection for the first run if the Whisper model is not already downloaded.
- Enough disk space for Whisper model files and temporary audio outputs.

## Setup

Create and activate a virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Install dependencies:

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## Run the App

Start the FastAPI server:

```powershell
uvicorn app:app --host 0.0.0.0 --port 8010
```

Then open:

```text
http://localhost:8010
```

On Windows, you can also run:

```powershell
.\run_app.cmd
```

## Whisper Model

By default, the app loads the `small` Whisper model. You can choose another model with the `WHISPER_MODEL` environment variable:

```powershell
$env:WHISPER_MODEL = "base"
uvicorn app:app --host 0.0.0.0 --port 8010
```

Common options include `tiny`, `base`, `small`, `medium`, and `large`. Larger models may be more accurate but take more disk space, memory, and processing time.

## API Endpoints

- `GET /` serves the web UI.
- `GET /api/health` checks whether the server and redactor are loaded.
- `POST /api/redact` uploads and redacts an audio file.
- `POST /api/manual-redact` applies user-provided redaction ranges to a previously uploaded source file.
- `GET /api/file/{filename}` downloads generated output files.
- `GET /api/source/{filename}` returns the original uploaded source audio.

## Git Notes

The repository should commit source code and lightweight project files only. Generated audio, reports, downloaded models, local FFmpeg binaries, uploads, outputs, caches, and virtual environments are excluded by `.gitignore`.
