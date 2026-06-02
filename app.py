from __future__ import annotations

from html import escape
import json
import mimetypes
import os
import re
import threading
import uuid
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, quote, unquote, urlparse

try:
    import yt_dlp
except ImportError:  # pragma: no cover - exercised by manual startup
    yt_dlp = None


ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
IS_VERCEL = bool(os.environ.get("VERCEL"))
DOWNLOAD_DIR = Path(os.environ.get("DOWNLOAD_DIR", "/tmp/video-downloads" if IS_VERCEL else str(ROOT / "downloads")))
HOST = "127.0.0.1"
PORT = int(os.environ.get("PORT", "8080"))
BROWSER_COOKIE_SOURCES = {"none", "safari", "chrome", "firefox", "edge", "brave", "chromium"}
DOWNLOAD_QUALITIES = {"compatible", "hd", "720", "480", "360", "audio"}

JOBS: dict[str, dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()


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


def friendly_error(error: Exception, url: str = "", quality: str = "compatible") -> str:
    message = str(error)
    lowered = message.lower()
    if "HTTP Error 403" in message or "Forbidden" in message:
        if is_youtube_url(url):
            if IS_VERCEL:
                return (
                    "YouTube refused this media request. The hosted Vercel app cannot use "
                    "cookies from Chrome on your iPhone, so sign-in, private, age-restricted, "
                    "or region-blocked videos may not download. Try a public video with "
                    "Compatible MP4, or run the app locally on your computer for browser-cookie support."
                )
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
    if (
        "sign in" in lowered
        or "sign-in" in lowered
        or "login" in lowered
        or "private video" in lowered
        or "confirm your age" in lowered
    ):
        if IS_VERCEL:
            return (
                "This video appears to require sign-in. The hosted Vercel app cannot use "
                "cookies from Chrome on your iPhone. Try a public video, or run the app "
                "locally on your computer if you need browser-cookie support."
            )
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


def direct_download_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    dependency_error = api_dependency_error()
    if dependency_error:
        return dependency_error

    url = str(payload.get("url", "")).strip()
    quality = str(payload.get("quality", "compatible")).strip().lower()
    browser = str(payload.get("browser", "none")).strip().lower()
    if not url:
        return {"error": "Paste a video URL first."}, 400
    if browser not in BROWSER_COOKIE_SOURCES:
        return {"error": "Unknown browser cookie source."}, 400

    # Hosted mobile downloads cannot depend on local browser cookies, ffmpeg
    # merges, or temporary Vercel storage. Use a single public MP4 stream.
    if IS_VERCEL:
        browser = "none"
        quality = "compatible"
    elif quality not in DOWNLOAD_QUALITIES:
        return {"error": "Unknown download quality."}, 400

    try:
        options = ydl_options(
            browser,
            {
                "format": format_selector(url, quality),
                "extractor_args": youtube_extractor_args(url),
            },
        )
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)
        media_url = info.get("url")
        if not media_url:
            return {"error": "This video does not expose a single mobile-downloadable MP4 stream."}, 400
        return {"url": media_url, "title": info.get("title") or "video"}, 200
    except Exception as exc:  # noqa: BLE001
        return {"error": friendly_error(exc, url, quality)}, 400


def mobile_fallback_html(source_url: str, error: str) -> bytes:
    safe_url = escape(source_url)
    safe_error = escape(error)
    publer_url = "https://publer.com/tools/youtube-video-downloader"
    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Download fallback</title>
    <style>
      * {{ box-sizing: border-box; }}
      body {{
        margin: 0;
        min-height: 100vh;
        display: grid;
        place-items: center;
        padding: 22px;
        background: #f3f5ef;
        color: #1c2220;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      }}
      main {{
        width: min(620px, 100%);
        background: #fffdfa;
        border: 1px solid #d9ddd3;
        border-radius: 8px;
        padding: 24px;
        box-shadow: 0 20px 60px rgba(28, 34, 32, 0.12);
      }}
      h1 {{ margin: 0 0 12px; font-size: 2rem; line-height: 1; }}
      p {{ color: #66716b; line-height: 1.45; }}
      textarea {{
        width: 100%;
        min-height: 96px;
        border: 1px solid #d9ddd3;
        border-radius: 8px;
        padding: 12px;
        font: inherit;
      }}
      .actions {{ display: grid; gap: 10px; margin-top: 14px; }}
      button, a {{
        min-height: 48px;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        border: 0;
        border-radius: 8px;
        padding: 0 16px;
        font: inherit;
        font-weight: 800;
        text-decoration: none;
      }}
      button {{ color: #ffffff; background: #186b65; }}
      a {{ color: #1c2220; background: #e8ece2; }}
      .error {{ color: #9a4b2f; font-weight: 700; }}
    </style>
  </head>
  <body>
    <main>
      <h1>YouTube blocked the hosted downloader.</h1>
      <p class="error">{safe_error}</p>
      <p>On iPhone Chrome, use the external Publer downloader when YouTube asks the Vercel server to sign in.</p>
      <textarea id="videoUrl" readonly>{safe_url}</textarea>
      <div class="actions">
        <button id="copyButton" type="button">Copy Video URL</button>
        <a href="{publer_url}" target="_blank" rel="noopener">Open Publer Downloader</a>
      </div>
    </main>
    <script>
      document.getElementById("copyButton").addEventListener("click", async () => {{
        const input = document.getElementById("videoUrl");
        try {{
          await navigator.clipboard.writeText(input.value);
          document.getElementById("copyButton").textContent = "Copied";
        }} catch {{
          input.focus();
          input.select();
          document.getElementById("copyButton").textContent = "Select and Copy";
        }}
      }});
    </script>
  </body>
</html>""".encode("utf-8")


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
                download_url=f"/downloads/{quote(public_path.name)}",
            )
        else:
            set_job(job_id, status="complete", progress=100, message="Download complete")
    except Exception as exc:  # noqa: BLE001 - show a useful app-level error to the UI
        set_job(job_id, status="error", progress=0, message=friendly_error(exc, url, quality))


class AppHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self.path = "/static/index.html"
            return SimpleHTTPRequestHandler.do_GET(self)
        if parsed.path == "/api/runtime":
            return json_response(self, {"is_vercel": IS_VERCEL})
        if parsed.path == "/api/direct-download":
            params = parse_qs(parsed.query)
            payload = {key: values[0] for key, values in params.items() if values}
            response_payload, status = direct_download_payload(payload)
            if status != 200:
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                body = mobile_fallback_html(payload.get("url", ""), response_payload.get("error", "Download failed"))
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", response_payload["url"])
            self.end_headers()
            return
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
        return self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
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


def wsgi_text(start_response: Any, text: str, status: int = 200) -> list[bytes]:
    return wsgi_response(start_response, text.encode("utf-8"), status, [("Content-Type", "text/plain; charset=utf-8")])


def wsgi_redirect(start_response: Any, location: str) -> list[bytes]:
    start_response("302 Found", [("Location", location), ("Content-Length", "0")])
    return [b""]


def wsgi_html(start_response: Any, payload: bytes, status: int = 200) -> list[bytes]:
    return wsgi_response(start_response, payload, status, [("Content-Type", "text/html; charset=utf-8")])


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
        if method == "GET":
            if path == "/":
                return serve_wsgi_file(start_response, STATIC_DIR / "index.html")
            if path == "/api/runtime":
                return wsgi_json(start_response, {"is_vercel": IS_VERCEL})
            if path == "/api/direct-download":
                params = parse_qs(environ.get("QUERY_STRING", ""))
                payload = {key: values[0] for key, values in params.items() if values}
                response_payload, status = direct_download_payload(payload)
                if status != 200:
                    return wsgi_html(
                        start_response,
                        mobile_fallback_html(payload.get("url", ""), response_payload.get("error", "Download failed")),
                    )
                return wsgi_redirect(start_response, response_payload["url"])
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
