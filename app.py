from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import secrets
import threading
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import unquote, urlparse

try:
    import yt_dlp
except ImportError:  # pragma: no cover - exercised by manual startup
    yt_dlp = None


ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
IS_VERCEL = bool(os.environ.get("VERCEL"))
DOWNLOAD_DIR = Path(os.environ.get("DOWNLOAD_DIR", "/tmp/video-downloads" if IS_VERCEL else str(ROOT / "downloads")))
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8080"))
AUTH_USERNAME = os.environ.get("APP_USERNAME", "").strip()
AUTH_PASSWORD = os.environ.get("APP_PASSWORD", "")
BROWSER_COOKIE_SOURCES = {"none", "safari", "chrome", "firefox", "edge", "brave", "chromium"}
DOWNLOAD_QUALITIES = {"compatible", "hd", "720", "480", "360", "audio"}
HISTORY_LIMIT = 5

JOBS: dict[str, dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()
HISTORY_LOCK = threading.Lock()


def api_dependency_error() -> Optional[tuple[dict[str, Any], int]]:
    if yt_dlp is None:
        return {"error": "yt-dlp is not installed. Run .venv/bin/python -m pip install -r requirements.txt"}, 500
    return None


def json_response(handler: SimpleHTTPRequestHandler, payload: Any, status: int = 200) -> None:
    body = json.dumps(payload).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def read_json(handler: SimpleHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0"))
    raw = handler.rfile.read(length)
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


def read_wsgi_json(environ: dict[str, Any]) -> dict[str, Any]:
    length = int(environ.get("CONTENT_LENGTH") or "0")
    raw = environ["wsgi.input"].read(length)
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


def auth_enabled() -> bool:
    return bool(AUTH_USERNAME and AUTH_PASSWORD)


def is_authorized(auth_header: Optional[str]) -> bool:
    if not auth_enabled():
        return True
    if not auth_header or not auth_header.startswith("Basic "):
        return False
    try:
        decoded = base64.b64decode(auth_header.removeprefix("Basic "), validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return False
    username, separator, password = decoded.partition(":")
    if not separator:
        return False
    return secrets.compare_digest(username, AUTH_USERNAME) and secrets.compare_digest(password, AUTH_PASSWORD)


def auth_headers() -> list[tuple[str, str]]:
    return [
        ("Content-Type", "text/plain; charset=utf-8"),
        ("WWW-Authenticate", 'Basic realm="Video Download App", charset="UTF-8"'),
    ]


def public_info(info: dict[str, Any]) -> dict[str, Any]:
    duration = info.get("duration")
    uploader = info.get("uploader") or info.get("channel")
    thumbnail = info.get("thumbnail")
    title = info.get("title") or "Untitled video"
    return {
        "title": title,
        "uploader": uploader,
        "duration": duration,
        "thumbnail": thumbnail,
        "webpage_url": info.get("webpage_url"),
    }


def clean_filename(name: str) -> str:
    cleaned = re.sub(r"[^\w.\- ()\[\]]+", "_", name).strip(" ._")
    return cleaned[:140] or "video"


def history_path() -> Path:
    return DOWNLOAD_DIR / "download-history.json"


def read_history_unlocked() -> list[dict[str, Any]]:
    path = history_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)][:HISTORY_LIMIT]


def write_history_unlocked(items: list[dict[str, Any]]) -> None:
    DOWNLOAD_DIR.mkdir(exist_ok=True)
    path = history_path()
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(items[:HISTORY_LIMIT], indent=2), encoding="utf-8")
    tmp_path.replace(path)


def history_record_from_file(path: Path) -> dict[str, Any]:
    downloaded_at = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    return {
        "id": path.name,
        "title": path.stem,
        "filename": path.name,
        "download_url": f"/downloads/{path.name}",
        "downloaded_at": downloaded_at.isoformat(timespec="seconds").replace("+00:00", "Z"),
    }


def download_history() -> list[dict[str, Any]]:
    with HISTORY_LOCK:
        history = read_history_unlocked()
        names = {item.get("filename") for item in history}
        ignored = {history_path().name, history_path().with_suffix(".tmp").name}
        files = sorted(
            (
                path
                for path in DOWNLOAD_DIR.glob("*")
                if path.is_file() and path.name not in ignored and path.name not in names
            ),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        return [*history, *(history_record_from_file(path) for path in files)][:HISTORY_LIMIT]



def add_download_history(info: dict[str, Any], file_path: Path, url: str, quality: str) -> None:
    title = info.get("title") or file_path.stem
    record = {
        "id": uuid.uuid4().hex,
        "title": title,
        "filename": file_path.name,
        "download_url": f"/downloads/{file_path.name}",
        "source_url": info.get("webpage_url") or url,
        "quality": quality,
        "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }
    with HISTORY_LOCK:
        existing = [item for item in read_history_unlocked() if item.get("filename") != file_path.name]
        write_history_unlocked([record, *existing])


def friendly_error(error: Exception, url: str = "", quality: str = "compatible") -> str:
    message = str(error)
    if "HTTP Error 403" in message or "Forbidden" in message:
        if is_youtube_url(url):
            if quality != "compatible":
                return (
                    "YouTube refused this media request with HTTP 403. "
                    "Switch Quality to Compatible MP4, or choose the browser "
                    "where you are logged into YouTube in the cookies menu."
                )
            return (
                "YouTube refused this media request with HTTP 403. "
                "Try choosing the browser where you are logged into YouTube. "
                "If it still fails, this video may require a PO Token or may "
                "be blocked from third-party downloading."
            )
        return (
            "The site refused the video file request with HTTP 403. "
            "If this video needs a logged-in session, choose your browser in "
            "the cookies menu and try again. Also make sure the video is public "
            "or that you have permission to download it."
        )
    if "Sign in" in message or "login" in message.lower():
        return "This video appears to require sign-in. Choose your browser in the cookies menu and try again."
    return message


def ydl_options(browser: str = "none", extra: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    options: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "retries": 3,
        "fragment_retries": 3,
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/125.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        },
    }
    if browser != "none":
        options["cookiesfrombrowser"] = (browser,)
    if extra:
        options.update(extra)
    return options


def set_job(job_id: str, **changes: Any) -> None:
    with JOBS_LOCK:
        JOBS.setdefault(job_id, {}).update(changes)


def get_job(job_id: str) -> Optional[dict[str, Any]]:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        return dict(job) if job else None


def video_info_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    dependency_error = api_dependency_error()
    if dependency_error:
        return dependency_error

    url = str(payload.get("url", "")).strip()
    browser = str(payload.get("browser", "none")).strip().lower()
    if not url:
        return {"error": "Paste a video URL first."}, 400
    if browser not in BROWSER_COOKIE_SOURCES:
        return {"error": "Unknown browser cookie source."}, 400
    if IS_VERCEL and browser != "none":
        return {"error": "Browser cookies are only available when the app runs on your computer."}, 400

    try:
        with yt_dlp.YoutubeDL(ydl_options(browser)) as ydl:
            info = ydl.extract_info(url, download=False)
        return {"video": public_info(info)}, 200
    except Exception as exc:  # noqa: BLE001
        return {"error": friendly_error(exc, url)}, 400


def is_youtube_url(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    return "youtube.com" in host or "youtu.be" in host


def format_selector(url: str, quality: str) -> str:
    if quality == "audio":
        return "bestaudio/best"

    if is_youtube_url(url):
        selectors = {
            "compatible": "best[ext=mp4]/18/best",
            "hd": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/best",
            "720": "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]/best",
            "480": "b[height<=480][ext=mp4]/bv*[height<=480][ext=mp4]+ba[ext=m4a]/best",
            "360": "18/b[height<=360][ext=mp4]/best",
        }
        return selectors.get(quality, selectors["compatible"])

    selectors = {
        "compatible": "best[ext=mp4]/best",
        "hd": "bv*+ba/best",
        "720": "bv*[height<=720]+ba/best[height<=720]/best",
        "480": "bv*[height<=480]+ba/best[height<=480]/best",
        "360": "bv*[height<=360]+ba/best[height<=360]/best",
    }
    return selectors.get(quality, selectors["compatible"])


def youtube_extractor_args(url: str) -> dict[str, Any]:
    if not is_youtube_url(url):
        return {}
    return {"youtube": {"player_client": ["android_vr"]}}


def start_download_payload(payload: dict[str, Any], inline: bool = False) -> tuple[dict[str, Any], int]:
    dependency_error = api_dependency_error()
    if dependency_error:
        return dependency_error

    url = str(payload.get("url", "")).strip()
    mode = str(payload.get("mode", "video"))
    quality = str(payload.get("quality", "compatible")).strip().lower()
    browser = str(payload.get("browser", "none")).strip().lower()
    if mode == "audio":
        quality = "audio"
    if not url:
        return {"error": "Paste a video URL first."}, 400
    if mode not in {"video", "audio"}:
        return {"error": "Unknown download mode."}, 400
    if quality not in DOWNLOAD_QUALITIES:
        return {"error": "Unknown download quality."}, 400
    if browser not in BROWSER_COOKIE_SOURCES:
        return {"error": "Unknown browser cookie source."}, 400
    if IS_VERCEL and browser != "none":
        return {"error": "Browser cookies are only available when the app runs on your computer."}, 400

    job_id = uuid.uuid4().hex
    set_job(job_id, id=job_id, status="queued", progress=0, message="Queued")
    if inline:
        download_worker(job_id, url, quality, browser)
    else:
        thread = threading.Thread(target=download_worker, args=(job_id, url, quality, browser), daemon=True)
        thread.start()
    payload = {"job_id": job_id}
    job = get_job(job_id)
    if job:
        payload["job"] = job
    return payload, 202


def download_worker(job_id: str, url: str, quality: str, browser: str) -> None:
    DOWNLOAD_DIR.mkdir(exist_ok=True)
    set_job(job_id, status="starting", progress=0, message="Preparing download")

    def progress_hook(data: dict[str, Any]) -> None:
        status = data.get("status")
        if status == "downloading":
            downloaded = data.get("downloaded_bytes") or 0
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            progress = round((downloaded / total) * 100, 1) if total else None
            speed = data.get("_speed_str", "").strip()
            eta = data.get("_eta_str", "").strip()
            detail = "Downloading"
            if speed:
                detail += f" at {speed}"
            if eta:
                detail += f", {eta} left"
            set_job(job_id, status="downloading", progress=progress, message=detail)
        elif status == "finished":
            set_job(job_id, status="processing", progress=100, message="Processing file")

    fmt = format_selector(url, quality)
    postprocessors = []
    if quality == "audio":
        postprocessors.append(
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        )

    before = {path.name for path in DOWNLOAD_DIR.glob("*") if path.is_file()}
    options = ydl_options(browser, {
        "format": fmt,
        "outtmpl": str(DOWNLOAD_DIR / "%(title).70s [%(extractor)s-%(id).30s].%(ext)s"),
        "restrictfilenames": False,
        "windowsfilenames": True,
        "progress_hooks": [progress_hook],
        "postprocessors": postprocessors,
        "merge_output_format": "mp4",
        "extractor_args": youtube_extractor_args(url),
    })

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)

        after = [path for path in DOWNLOAD_DIR.glob("*") if path.is_file() and path.name not in before]
        if not after and info:
            requested = info.get("requested_downloads") or []
            after = [Path(item["filepath"]) for item in requested if item.get("filepath")]
        newest = max(after, key=lambda path: path.stat().st_mtime) if after else None
        if newest:
            public_name = clean_filename(newest.name)
            public_path = newest
            if public_name != newest.name:
                public_path = newest.with_name(public_name)
                newest.rename(public_path)
            set_job(
                job_id,
                status="complete",
                progress=100,
                message="Download complete",
                filename=public_path.name,
                download_url=f"/downloads/{public_path.name}",
            )
            add_download_history(info or {}, public_path, url, quality)
        else:
            set_job(job_id, status="complete", progress=100, message="Download complete")
    except Exception as exc:  # noqa: BLE001 - show a useful app-level error to the UI
        set_job(job_id, status="error", progress=0, message=friendly_error(exc, url, quality))


class AppHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def require_auth(self) -> bool:
        if is_authorized(self.headers.get("Authorization")):
            return False
        body = b"Authentication required."
        self.send_response(HTTPStatus.UNAUTHORIZED)
        for key, value in auth_headers():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return True

    def do_GET(self) -> None:
        if self.require_auth():
            return
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self.path = "/static/index.html"
            return SimpleHTTPRequestHandler.do_GET(self)
        if parsed.path.startswith("/static/"):
            return SimpleHTTPRequestHandler.do_GET(self)
        if parsed.path.startswith("/downloads/"):
            requested = unquote(parsed.path.removeprefix("/downloads/"))
            if "/" in requested or "\\" in requested:
                return self.send_error(HTTPStatus.BAD_REQUEST)
            target = DOWNLOAD_DIR / requested
            if not target.exists():
                return self.send_error(HTTPStatus.NOT_FOUND)
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="{target.name}"')
            self.send_header("Content-Length", str(target.stat().st_size))
            self.end_headers()
            with target.open("rb") as file:
                self.copyfile(file, self.wfile)
            return
        if parsed.path.startswith("/api/jobs/"):
            job_id = parsed.path.rsplit("/", 1)[-1]
            job = get_job(job_id)
            if not job:
                return json_response(self, {"error": "Job not found"}, 404)
            return json_response(self, job)
        if parsed.path == "/api/history":
            return json_response(self, {"history": download_history()})
        return self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        if self.require_auth():
            return
        try:
            payload = read_json(self)
        except json.JSONDecodeError:
            return json_response(self, {"error": "Invalid JSON"}, 400)

        if self.path == "/api/info":
            response_payload, status = video_info_payload(payload)
            return json_response(self, response_payload, status)

        if self.path == "/api/download":
            response_payload, status = start_download_payload(payload)
            return json_response(self, response_payload, status)

        return self.send_error(HTTPStatus.NOT_FOUND)


def wsgi_response(
    start_response: Any,
    payload: bytes,
    status: int = 200,
    headers: Optional[list[tuple[str, str]]] = None,
) -> list[bytes]:
    response_headers = headers or []
    response_headers.append(("Content-Length", str(len(payload))))
    start_response(f"{status} {HTTPStatus(status).phrase}", response_headers)
    return [payload]


def wsgi_json(start_response: Any, payload: Any, status: int = 200) -> list[bytes]:
    body = json.dumps(payload).encode("utf-8")
    return wsgi_response(start_response, body, status, [("Content-Type", "application/json; charset=utf-8")])


def wsgi_auth_required(environ: dict[str, Any], start_response: Any) -> Optional[list[bytes]]:
    if is_authorized(environ.get("HTTP_AUTHORIZATION")):
        return None
    return wsgi_response(start_response, b"Authentication required.", 401, auth_headers())


def serve_wsgi_file(start_response: Any, path: Path, as_attachment: bool = False) -> list[bytes]:
    if not path.exists() or not path.is_file():
        return wsgi_json(start_response, {"error": "Not found"}, 404)
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    headers = [("Content-Type", content_type)]
    if as_attachment:
        headers.append(("Content-Disposition", f'attachment; filename="{path.name}"'))
    return wsgi_response(start_response, path.read_bytes(), 200, headers)


def vercel_wsgi_app(environ: dict[str, Any], start_response: Any) -> list[bytes]:
    method = environ.get("REQUEST_METHOD", "GET").upper()
    path = environ.get("PATH_INFO") or "/"

    try:
        auth_response = wsgi_auth_required(environ, start_response)
        if auth_response is not None:
            return auth_response

        if method == "GET":
            if path == "/":
                return serve_wsgi_file(start_response, STATIC_DIR / "index.html")
            if path.startswith("/static/"):
                requested = unquote(path.removeprefix("/static/"))
                if "/" in requested or "\\" in requested:
                    return wsgi_json(start_response, {"error": "Bad request"}, 400)
                return serve_wsgi_file(start_response, STATIC_DIR / requested)
            if path.startswith("/downloads/"):
                requested = unquote(path.removeprefix("/downloads/"))
                if "/" in requested or "\\" in requested:
                    return wsgi_json(start_response, {"error": "Bad request"}, 400)
                return serve_wsgi_file(start_response, DOWNLOAD_DIR / requested, as_attachment=True)
            if path.startswith("/api/jobs/"):
                job_id = path.rsplit("/", 1)[-1]
                job = get_job(job_id)
                if not job:
                    return wsgi_json(start_response, {"error": "Job not found"}, 404)
                return wsgi_json(start_response, job)
            if path == "/api/history":
                return wsgi_json(start_response, {"history": download_history()})
            return wsgi_json(start_response, {"error": "Not found"}, 404)

        if method == "POST":
            try:
                payload = read_wsgi_json(environ)
            except json.JSONDecodeError:
                return wsgi_json(start_response, {"error": "Invalid JSON"}, 400)

            if path == "/api/info":
                response_payload, status = video_info_payload(payload)
                return wsgi_json(start_response, response_payload, status)
            if path == "/api/download":
                response_payload, status = start_download_payload(payload, inline=IS_VERCEL)
                return wsgi_json(start_response, response_payload, status)
            return wsgi_json(start_response, {"error": "Not found"}, 404)

        return wsgi_json(start_response, {"error": "Method not allowed"}, 405)
    except Exception as exc:  # noqa: BLE001
        return wsgi_json(start_response, {"error": str(exc)}, 500)


# Vercel's Python runtime looks for a top-level WSGI app named `app`.
app = vercel_wsgi_app
application = app
handler = app


def main() -> None:
    os.chdir(ROOT)
    DOWNLOAD_DIR.mkdir(exist_ok=True)
    server = ThreadingHTTPServer((HOST, PORT), AppHandler)
    print(f"Video Download App running at http://{HOST}:{PORT}")
    print("Press Ctrl+C to stop.")
    server.serve_forever()


if __name__ == "__main__":
    main()
