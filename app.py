from __future__ import annotations

import base64
import hashlib
import html
import json
import mimetypes
import os
import re
import secrets
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterable, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, unquote, urlencode, urljoin, urlparse
from urllib.request import Request, urlopen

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
APP_NAME = "Download Web Media"
AUTH_USERNAME = os.environ.get("APP_USERNAME", "").strip()
AUTH_PASSWORD = os.environ.get("APP_PASSWORD", "")
INVITE_CODE = os.environ.get("INVITE_CODE", "letmein2024").strip()


def _resolve_cookies_file() -> str:
    """Locate a Netscape cookies.txt for yt-dlp on servers without a browser.

    Supports either COOKIES_FILE (a path, e.g. a mounted Secret Manager volume)
    or YTDLP_COOKIES (the raw file contents, e.g. a secret exposed as an env var).
    """
    path = os.environ.get("COOKIES_FILE", "").strip()
    if path and Path(path).is_file():
        return path
    content = os.environ.get("YTDLP_COOKIES", "")
    if content.strip():
        target = Path(tempfile.gettempdir()) / "yt-dlp-cookies.txt"
        target.write_text(content, encoding="utf-8")
        return str(target)
    return ""


COOKIES_FILE = _resolve_cookies_file()
ACCESS_COOKIE = "access"
ACCESS_MAX_AGE = 30 * 24 * 60 * 60  # 30 days
BROWSER_COOKIE_SOURCES = {"none", "safari", "chrome", "firefox", "edge", "brave", "chromium"}
DOWNLOAD_QUALITIES = {"compatible", "hd", "720", "480", "360", "audio"}
HISTORY_LIMIT = 5
IMAGE_CONTENT_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
    "image/tiff": ".tif",
}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
VIDEO_EXTENSIONS = {".mp4", ".m4v", ".mov", ".webm"}
IMAGE_META_KEYS = {
    "og:image",
    "og:image:url",
    "og:image:secure_url",
    "twitter:image",
    "twitter:image:src",
}
MAX_PAGE_BYTES = 2_000_000
MAX_IMAGE_BYTES = 50_000_000
REQUEST_TIMEOUT = 20

JOBS: dict[str, dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()
HISTORY_LOCK = threading.Lock()
COOKIE_LOCK = threading.Lock()
COOKIE_HEADER_CACHE: dict[tuple[str, str], str] = {}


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
    return False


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
        ("WWW-Authenticate", f'Basic realm="{APP_NAME}", charset="UTF-8"'),
    ]


def invite_required() -> bool:
    return bool(INVITE_CODE)


def access_token() -> str:
    return hashlib.sha256(f"invite:{INVITE_CODE}".encode("utf-8")).hexdigest()


def cookie_has_access(cookie_header: Optional[str]) -> bool:
    if not invite_required():
        return True
    if not cookie_header:
        return False
    try:
        jar = SimpleCookie()
        jar.load(cookie_header)
    except Exception:  # noqa: BLE001
        return False
    morsel = jar.get(ACCESS_COOKIE)
    if morsel is None:
        return False
    return secrets.compare_digest(morsel.value, access_token())


def code_is_valid(code: Optional[str]) -> bool:
    if not code:
        return False
    return secrets.compare_digest(code.strip(), INVITE_CODE)


def access_cookie_header() -> str:
    return (
        f"{ACCESS_COOKIE}={access_token()}; Path=/; Max-Age={ACCESS_MAX_AGE}; "
        "HttpOnly; SameSite=Lax"
    )


def gate_page() -> bytes:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(APP_NAME)}</title>
<style>
  :root {{ color-scheme: light; }}
  body {{
    margin: 0; min-height: 100vh; display: flex; align-items: center;
    justify-content: center;
    font-family: "Instrument Sans", system-ui, -apple-system, sans-serif;
    background: #ffffff; color: #0c1b33;
  }}
  .card {{
    background: #ffffff; padding: 2rem; border-radius: 1rem; width: 330px;
    border: 1px solid rgba(12, 27, 51, 0.14); text-align: center;
  }}
  h1 {{ font-size: 1.2rem; margin: 0 0 .4rem; letter-spacing: -0.02em; }}
  p {{ font-size: .85rem; color: #57688a; margin: 0 0 1.25rem; }}
  input {{
    width: 100%; box-sizing: border-box; padding: .7rem .8rem; border-radius: .75rem;
    border: 1px solid rgba(12, 27, 51, 0.14); background: #ffffff; color: #0c1b33;
    font-size: 1rem; outline: none;
  }}
  input:focus {{ border-color: #2c429b; box-shadow: 0 0 0 3px rgba(44, 66, 155, 0.15); }}
  button {{
    margin-top: .9rem; width: 100%; padding: .7rem; border: none; border-radius: .75rem;
    background: #2c429b; color: white; font-size: .8rem; font-weight: 600;
    letter-spacing: .1em; text-transform: uppercase;
    font-family: "IBM Plex Mono", ui-monospace, monospace; cursor: pointer;
  }}
  button:hover {{ background: #1f3076; }}
  .error {{ color: #b3261e; font-size: .8rem; min-height: 1rem; margin-top: .6rem; }}
</style>
</head>
<body>
  <form class="card" id="gate">
    <h1>{html.escape(APP_NAME)}</h1>
    <p>Enter your invitation code to continue.</p>
    <input id="code" type="password" autocomplete="off" autofocus placeholder="Invitation code">
    <button type="submit">Enter</button>
    <div class="error" id="error"></div>
  </form>
  <script>
    const form = document.getElementById('gate');
    const error = document.getElementById('error');
    form.addEventListener('submit', async (e) => {{
      e.preventDefault();
      error.textContent = '';
      const code = document.getElementById('code').value;
      const res = await fetch('/api/access', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ code }}),
      }});
      if (res.ok) {{
        window.location.reload();
      }} else {{
        error.textContent = 'Invalid invitation code.';
      }}
    }});
  </script>
</body>
</html>""".encode("utf-8")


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


def valid_http_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def validate_browser_source(browser: str) -> Optional[str]:
    if browser not in BROWSER_COOKIE_SOURCES:
        return "Unknown browser cookie source."
    if IS_VERCEL and browser != "none":
        return "Browser cookies are only available when the app runs on your computer."
    if browser != "none" and yt_dlp is None:
        return "yt-dlp is required to read browser cookies. Run .venv/bin/python -m pip install -r requirements.txt"
    return None


def history_path() -> Path:
    return DOWNLOAD_DIR / "download-history.json"


def download_url(filename: str) -> str:
    return f"/downloads/{quote(filename, safe='')}"


def download_preview_url(filename: str) -> str:
    return f"/api/download-preview?file={quote(filename, safe='')}"


def file_preview_type(filename: str) -> Optional[str]:
    suffix = Path(filename).suffix.lower()
    if suffix in IMAGE_EXTENSIONS:
        return "image"
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    return None


def add_history_preview(record: dict[str, Any]) -> dict[str, Any]:
    item = dict(record)
    filename = str(item.get("filename") or "")
    preview_type = str(item.get("preview_type") or "")
    preview_url = str(item.get("preview_url") or "")
    thumbnail = str(item.get("thumbnail") or item.get("thumbnail_url") or "")

    if preview_type and preview_url:
        return item
    if thumbnail:
        item["preview_type"] = "image"
        item["preview_url"] = thumbnail
        return item
    if filename:
        inferred_type = file_preview_type(filename)
        if inferred_type:
            item["preview_type"] = inferred_type
            item["preview_url"] = download_preview_url(filename)
    return item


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
    return add_history_preview({
        "id": path.name,
        "title": path.stem,
        "filename": path.name,
        "download_url": download_url(path.name),
        "downloaded_at": downloaded_at.isoformat(timespec="seconds").replace("+00:00", "Z"),
    })


def download_history() -> list[dict[str, Any]]:
    with HISTORY_LOCK:
        history = [add_history_preview(item) for item in read_history_unlocked()]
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
        "download_url": download_url(file_path.name),
        "source_url": info.get("webpage_url") or url,
        "quality": quality,
        "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }
    if info.get("thumbnail"):
        record["thumbnail"] = info["thumbnail"]
    record = add_history_preview(record)
    with HISTORY_LOCK:
        existing = [item for item in read_history_unlocked() if item.get("filename") != file_path.name]
        write_history_unlocked([record, *existing])


def browser_cookie_header(url: str, browser: str) -> str:
    if browser == "none":
        return ""
    host = urlparse(url).netloc.lower()
    key = (browser, host)
    with COOKIE_LOCK:
        if key in COOKIE_HEADER_CACHE:
            return COOKIE_HEADER_CACHE[key]
    try:
        with yt_dlp.YoutubeDL(ydl_options(browser)) as ydl:
            header = ydl.cookiejar.get_cookie_header(url) or ""
    except Exception as exc:  # noqa: BLE001 - surface a concise app-level message
        raise ValueError(f"Could not read cookies from {browser}. Make sure that browser is installed and you are logged in.") from exc
    with COOKIE_LOCK:
        COOKIE_HEADER_CACHE[key] = header
    return header


def fetch_url_bytes(url: str, max_bytes: int, browser: str = "none") -> tuple[bytes, str, str, str]:
    headers = dict(ydl_options()["http_headers"])
    cookie_header = browser_cookie_header(url, browser)
    if cookie_header:
        headers["Cookie"] = cookie_header
    request = Request(url, headers=headers)
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            data = response.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise ValueError("The file is too large to download here.")
            content_type = response.headers.get_content_type()
            charset = response.headers.get_content_charset() or "utf-8"
            return data, content_type, charset, response.geturl()
    except HTTPError as exc:
        raise ValueError(f"The site returned HTTP {exc.code} while reading the link.") from exc
    except URLError as exc:
        raise ValueError("Could not reach that link. Make sure it is public and starts with http or https.") from exc


def parse_html_attrs(tag: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    attr_re = re.compile(r"""([^\s=/'">]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""")
    for match in attr_re.finditer(tag):
        value = next(group for group in match.groups()[1:] if group is not None)
        attrs[match.group(1).lower()] = html.unescape(value.strip())
    return attrs


def extract_page_title(markup: str) -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", markup, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        return "shared-image"
    title = re.sub(r"\s+", " ", html.unescape(match.group(1))).strip()
    return title or "shared-image"


def unique_urls(urls: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    unique: list[str] = []
    for url in urls:
        candidate = url.strip()
        if candidate and candidate not in seen and valid_http_url(candidate):
            unique.append(candidate)
            seen.add(candidate)
    return unique


def decode_embedded_url(raw_url: str) -> str:
    decoded = html.unescape(raw_url.strip())
    if "\\" in decoded:
        try:
            decoded = json.loads(f'"{decoded}"')
        except json.JSONDecodeError:
            decoded = (
                decoded.replace("\\/", "/")
                .replace("\\u003a", ":")
                .replace("\\u002f", "/")
                .replace("\\u0026", "&")
            )
    return re.split(r"""["'<>\s]""", decoded.strip(), maxsplit=1)[0]


def extract_x_image_urls(markup: str) -> list[str]:
    media_url_pattern = re.compile(
        r"https(?::|\\u003a)(?:(?:/|\\/|\\u002f){2})"
        r"pbs\.twimg\.com(?:(?:/|\\/|\\u002f))media"
        r"(?:(?:/|\\/|\\u002f))[^\"'<>\s]+",
        flags=re.IGNORECASE,
    )
    return unique_urls(decode_embedded_url(match.group(0)) for match in media_url_pattern.finditer(markup))


def is_linkedin_page(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    return host.endswith("linkedin.com") or host.endswith(".linkedin.com")


def is_linkedin_post_media_url(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = unquote(parsed.path).lower()
    if "media.licdn.com" not in host:
        return False
    if any(hint in path for hint in ("profile-displayphoto", "profile-displaybackgroundimage", "company-logo")):
        return False
    return any(
        hint in path
        for hint in (
            "feedshare",
            "ugc-image",
            "article-cover",
            "document-cover",
            "image-shrink",
            "vector-shrink",
            "share-image",
        )
    )


def linkedin_requires_sign_in(markup: str) -> bool:
    lowered = markup.lower()
    return (
        "sign in or join now to see" in lowered
        or "content-unavailable" in lowered
        or '"isaccessibleforfree":false' in lowered
        or "&quot;isaccessibleforfree&quot;:false" in lowered
    )


def extract_linkedin_image_urls(markup: str, base_url: str) -> list[str]:
    urls: list[str] = []
    media_patterns = [
        r"https://media\.licdn\.com/[^\"'<>\s\\]+",
        r"https:\\/\\/media\.licdn\.com\\/[^\"'<>\s\\]+",
    ]
    for pattern in media_patterns:
        urls.extend(decode_embedded_url(match.group(0)) for match in re.finditer(pattern, markup))

    for match in re.finditer(r"<(?:img|source|meta)\b[^>]*>", markup, flags=re.IGNORECASE):
        attrs = parse_html_attrs(match.group(0))
        for attr in ("src", "content", "data-delayed-url", "data-src", "data-ghost-url"):
            value = attrs.get(attr, "").strip()
            if value:
                urls.append(urljoin(base_url, value))

    return unique_urls(url for url in urls if is_linkedin_post_media_url(url))


def extract_meta_image_urls(markup: str, base_url: str) -> list[str]:
    urls: list[str] = []
    linkedin_urls = extract_linkedin_image_urls(markup, base_url) if is_linkedin_page(base_url) else []
    if linkedin_urls:
        return linkedin_urls

    for match in re.finditer(r"<meta\b[^>]*>", markup, flags=re.IGNORECASE):
        attrs = parse_html_attrs(match.group(0))
        key = (attrs.get("property") or attrs.get("name") or attrs.get("itemprop") or "").lower()
        content = attrs.get("content", "").strip()
        if key in IMAGE_META_KEYS and content:
            urls.append(urljoin(base_url, content))
    if is_linkedin_page(base_url):
        return unique_urls(url for url in urls if is_linkedin_post_media_url(url))
    urls.extend(extract_x_image_urls(markup))
    return unique_urls(urls)


def image_extension(content_type: str, url: str) -> str:
    suffix = Path(unquote(urlparse(url).path)).suffix.lower()
    if suffix in set(IMAGE_CONTENT_TYPES.values()) | {".jpeg"}:
        return ".jpg" if suffix == ".jpeg" else suffix
    return IMAGE_CONTENT_TYPES.get(content_type.lower(), ".jpg")


def unique_download_path(stem: str, extension: str) -> Path:
    DOWNLOAD_DIR.mkdir(exist_ok=True)
    base = clean_filename(stem)
    candidate = DOWNLOAD_DIR / f"{base}{extension}"
    if not candidate.exists():
        return candidate
    return DOWNLOAD_DIR / f"{base}-{uuid.uuid4().hex[:8]}{extension}"


def save_image_download(data: bytes, image_url: str, content_type: str, title: str) -> dict[str, Any]:
    if content_type.lower() not in IMAGE_CONTENT_TYPES:
        raise ValueError("That link did not point to a supported image file.")
    parsed_name = Path(unquote(urlparse(image_url).path)).stem
    stem = parsed_name or title or "image"
    path = unique_download_path(stem, image_extension(content_type, image_url))
    path.write_bytes(data)
    add_download_history({"title": title or path.stem, "webpage_url": image_url}, path, image_url, "image")
    return {
        "title": title or path.stem,
        "filename": path.name,
        "download_url": download_url(path.name),
        "source_url": image_url,
        "content_type": content_type,
    }


def image_preview_url(image_url: str, browser: str = "none") -> str:
    params = {"url": image_url}
    if browser != "none":
        params["browser"] = browser
    return f"/api/image-preview?{urlencode(params)}"


def public_image_info(image_url: str, content_type: str, title: str, browser: str = "none") -> dict[str, Any]:
    parsed_name = Path(unquote(urlparse(image_url).path)).stem
    filename = f"{clean_filename(parsed_name or title or 'image')}{image_extension(content_type, image_url)}"
    return {
        "title": title or parsed_name or "shared-image",
        "filename": filename,
        "source_url": image_url,
        "preview_url": image_preview_url(image_url, browser),
        "content_type": content_type,
    }


def resolve_image(url: str, browser: str = "none") -> tuple[bytes, str, str, str]:
    if not url:
        raise ValueError("Paste an image or shared post link first.")
    if not valid_http_url(url):
        raise ValueError("Use a public link that starts with http or https.")

    data, content_type, charset, final_url = fetch_url_bytes(url, MAX_IMAGE_BYTES, browser)
    if content_type.lower() in IMAGE_CONTENT_TYPES:
        title = Path(unquote(urlparse(final_url).path)).stem
        return data, content_type, final_url, title

    if content_type.lower() not in {"text/html", "application/xhtml+xml"}:
        raise ValueError("That link did not contain a supported image.")

    markup = data[:MAX_PAGE_BYTES].decode(charset, errors="replace")
    title = extract_page_title(markup)
    for image_url in extract_meta_image_urls(markup, final_url):
        image_data, image_type, _, image_final_url = fetch_url_bytes(image_url, MAX_IMAGE_BYTES, browser)
        if image_type.lower() in IMAGE_CONTENT_TYPES:
            return image_data, image_type, image_final_url, title
    if is_linkedin_page(final_url):
        if browser == "none" and linkedin_requires_sign_in(markup):
            raise ValueError(
                "This LinkedIn post does not expose a public post image. "
                "Choose the browser where you are logged into LinkedIn in the Cookies menu, then try again."
            )
        raise ValueError("I could not find a downloadable post image in that LinkedIn link.")
    raise ValueError("I could not find a downloadable image in that shared link.")


def image_info_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    url = str(payload.get("url", "")).strip()
    browser = str(payload.get("browser", "none")).strip().lower()
    browser_error = validate_browser_source(browser)
    if browser_error:
        return {"error": browser_error}, 400
    try:
        _, content_type, final_url, title = resolve_image(url, browser)
        return {"image": public_image_info(final_url, content_type, title, browser)}, 200
    except ValueError as exc:
        return {"error": str(exc)}, 400


def image_download_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    url = str(payload.get("image_url") or payload.get("url") or "").strip()
    title = str(payload.get("title") or "").strip()
    browser = str(payload.get("browser", "none")).strip().lower()
    browser_error = validate_browser_source(browser)
    if browser_error:
        return {"error": browser_error}, 400
    try:
        data, content_type, final_url, resolved_title = resolve_image(url, browser)
        image = save_image_download(data, final_url, content_type, title or resolved_title)
        return {"image": image}, 200
    except ValueError as exc:
        return {"error": str(exc)}, 400


def image_preview_bytes(url: str, browser: str = "none") -> tuple[bytes, str]:
    browser_error = validate_browser_source(browser)
    if browser_error:
        raise ValueError(browser_error)
    data, content_type, _, _ = resolve_image(url, browser)
    if content_type.lower() not in IMAGE_CONTENT_TYPES:
        raise ValueError("That link did not point to a supported image file.")
    return data, content_type


def friendly_error(error: Exception, url: str = "", quality: str = "compatible") -> str:
    message = str(error)
    lowered = message.lower()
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
    if "Sign in" in message or "login" in message.lower() or "not a bot" in lowered:
        return (
            "This video requires sign-in. Open “Use my YouTube account”, "
            "paste your cookies.txt, and try again."
        )
    return message


MAX_COOKIE_BYTES = 256 * 1024


def normalize_cookies(cookies_text: str) -> str:
    """Coerce pasted cookie text into a yt-dlp-acceptable Netscape file."""
    text = (cookies_text or "").strip()
    if not text:
        return ""
    first_line = text.splitlines()[0].lstrip()
    if not first_line.startswith("#"):
        text = "# Netscape HTTP Cookie File\n" + text
    return text + "\n"


def write_cookie_tempfile(cookies_text: str) -> Optional[str]:
    """Write per-request cookies to a private temp file; caller must delete it."""
    text = normalize_cookies(cookies_text)
    if not text:
        return None
    fd, path = tempfile.mkstemp(prefix="ytc-", suffix=".txt")
    try:
        os.chmod(path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
    except Exception:
        cleanup_cookie_tempfile(path)
        raise
    return path


def cleanup_cookie_tempfile(path: Optional[str]) -> None:
    if not path:
        return
    try:
        os.unlink(path)
    except OSError:
        pass


def ydl_options(
    browser: str = "none",
    extra: Optional[dict[str, Any]] = None,
    cookiefile: Optional[str] = None,
) -> dict[str, Any]:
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
        deno_path = ROOT / ("deno.exe" if os.name == "nt" else "deno")
    if deno_path.is_file():
        options["js_runtimes"] = {"deno": {"path": str(deno_path)}}
        
        ffmpeg_location = os.environ.get("FFMPEG_LOCATION", "").strip()
    if ffmpeg_location:
        options["ffmpeg_location"] = ffmpeg_location
    # Per-request cookies (the user's own account) take precedence over a
    # server browser profile or a server-wide cookies file.
    if cookiefile:
        options["cookiefile"] = cookiefile
    elif browser != "none":
        options["cookiesfrombrowser"] = (browser,)
    elif COOKIES_FILE:
        options["cookiefile"] = COOKIES_FILE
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
    cookies_text = str(payload.get("cookies", "") or "")
    if not url:
        return {"error": "Paste a video URL first."}, 400
    if browser not in BROWSER_COOKIE_SOURCES:
        return {"error": "Unknown browser cookie source."}, 400
    if IS_VERCEL and browser != "none":
        return {"error": "Browser cookies are only available when the app runs on your computer."}, 400
    if len(cookies_text.encode("utf-8")) > MAX_COOKIE_BYTES:
        return {"error": "Cookies are too large. Paste only your cookies.txt contents."}, 400

    cookie_path = None
    try:
        cookie_path = write_cookie_tempfile(cookies_text)
        with yt_dlp.YoutubeDL(ydl_options(browser, cookiefile=cookie_path)) as ydl:
            info = ydl.extract_info(url, download=False)
        return {"video": public_info(info)}, 200
    except Exception as exc:  # noqa: BLE001
        return {"error": friendly_error(exc, url)}, 400
    finally:
        cleanup_cookie_tempfile(cookie_path)


def is_youtube_url(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    return "youtube.com" in host or "youtu.be" in host


def has_dedicated_extractor(url: str) -> bool:
    """True when a non-generic yt-dlp extractor recognizes this URL."""
    if yt_dlp is None:
        return False
    for extractor in yt_dlp.extractor.gen_extractor_classes():
        if extractor.ie_key() == "Generic":
            continue
        try:
            if extractor.suitable(url):
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def looks_like_image_url(url: str) -> bool:
    return Path(unquote(urlparse(url).path)).suffix.lower() in IMAGE_EXTENSIONS


def resolve_media_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Decide whether a URL is a video or an image and return its preview info.

    Order matters: URLs a dedicated extractor knows (YouTube, X, LinkedIn, ...)
    are tried as video first so photo posts on those sites still fall back to
    the image flow, while unknown pages are tried as image first because a
    plain page fetch is much cheaper than a generic yt-dlp extraction.
    """
    url = str(payload.get("url", "")).strip()
    if not url:
        return {"error": "Paste a video or image URL first."}, 400
    if not valid_http_url(url):
        return {"error": "Use a public link that starts with http or https."}, 400

    if looks_like_image_url(url):
        image_payload, status = image_info_payload(payload)
        if status == 200:
            return {"type": "image", **image_payload}, 200
        return image_payload, status

    if has_dedicated_extractor(url):
        video_payload, status = video_info_payload(payload)
        if status == 200:
            return {"type": "video", **video_payload}, 200
        # Photo posts on mixed-media sites (X, LinkedIn) fail video extraction
        # and should fall back to the image flow, but on video-only sites the
        # thumbnail would be a misleading result - surface the video error.
        if not is_youtube_url(url):
            image_payload, image_status = image_info_payload(payload)
            if image_status == 200:
                return {"type": "image", **image_payload}, 200
        return video_payload, status

    image_payload, status = image_info_payload(payload)
    if status == 200:
        return {"type": "image", **image_payload}, 200
    video_payload, video_status = video_info_payload(payload)
    if video_status == 200:
        return {"type": "video", **video_payload}, 200
    return image_payload, status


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
    return {}


def start_download_payload(payload: dict[str, Any], inline: bool = False) -> tuple[dict[str, Any], int]:
    dependency_error = api_dependency_error()
    if dependency_error:
        return dependency_error

    url = str(payload.get("url", "")).strip()
    mode = str(payload.get("mode", "video"))
    quality = str(payload.get("quality", "compatible")).strip().lower()
    browser = str(payload.get("browser", "none")).strip().lower()
    cookies_text = str(payload.get("cookies", "") or "")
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
    if len(cookies_text.encode("utf-8")) > MAX_COOKIE_BYTES:
        return {"error": "Cookies are too large. Paste only your cookies.txt contents."}, 400

    job_id = uuid.uuid4().hex
    set_job(job_id, id=job_id, status="queued", progress=0, message="Queued")
    if inline:
        download_worker(job_id, url, quality, browser, cookies_text)
    else:
        thread = threading.Thread(
            target=download_worker, args=(job_id, url, quality, browser, cookies_text), daemon=True
        )
        thread.start()
    payload = {"job_id": job_id}
    job = get_job(job_id)
    if job:
        payload["job"] = job
    return payload, 202


def download_worker(job_id: str, url: str, quality: str, browser: str, cookies_text: str = "") -> None:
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
    cookie_path = write_cookie_tempfile(cookies_text)
    options = ydl_options(browser, {
        "format": fmt,
        "outtmpl": str(DOWNLOAD_DIR / "%(title).70s [%(extractor)s-%(id).30s].%(ext)s"),
        "restrictfilenames": False,
        "windowsfilenames": True,
        "progress_hooks": [progress_hook],
        "postprocessors": postprocessors,
        "merge_output_format": "mp4",
        "extractor_args": youtube_extractor_args(url),
    }, cookiefile=cookie_path)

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
                download_url=download_url(public_path.name),
            )
            add_download_history(info or {}, public_path, url, quality)
        else:
            set_job(job_id, status="complete", progress=100, message="Download complete")
    except Exception as exc:  # noqa: BLE001 - show a useful app-level error to the UI
        set_job(job_id, status="error", progress=0, message=friendly_error(exc, url, quality))
    finally:
        cleanup_cookie_tempfile(cookie_path)


class AppHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    # Default to revalidate-every-time caching so browsers never run a stale
    # app.js against a newer index.html after a deploy.
    def send_response(self, code: int, message: Optional[str] = None) -> None:
        self._sent_cache_control = False
        super().send_response(code, message)

    def send_header(self, keyword: str, value: str) -> None:
        if keyword.lower() == "cache-control":
            self._sent_cache_control = True
        super().send_header(keyword, value)

    def end_headers(self) -> None:
        if not getattr(self, "_sent_cache_control", False):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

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

    def serve_gate(self) -> None:
        body = gate_page()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def has_access(self) -> bool:
        return cookie_has_access(self.headers.get("Cookie"))

    def do_GET(self) -> None:
        if self.require_auth():
            return
        if not self.has_access():
            if urlparse(self.path).path.startswith("/api/"):
                return json_response(self, {"error": "Access denied"}, 403)
            self.serve_gate()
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
        if parsed.path == "/api/download-preview":
            requested = parse_qs(parsed.query).get("file", [""])[0]
            if "/" in requested or "\\" in requested:
                return self.send_error(HTTPStatus.BAD_REQUEST)
            target = DOWNLOAD_DIR / requested
            if not target.exists() or not target.is_file():
                return self.send_error(HTTPStatus.NOT_FOUND)
            content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(target.stat().st_size))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            with target.open("rb") as file:
                self.copyfile(file, self.wfile)
            return
        if parsed.path == "/api/image-preview":
            image_url = parse_qs(parsed.query).get("url", [""])[0]
            browser = parse_qs(parsed.query).get("browser", ["none"])[0].strip().lower()
            try:
                data, content_type = image_preview_bytes(image_url, browser)
            except ValueError as exc:
                return json_response(self, {"error": str(exc)}, 400)
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        return self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        if self.require_auth():
            return
        try:
            payload = read_json(self)
        except json.JSONDecodeError:
            return json_response(self, {"error": "Invalid JSON"}, 400)

        if self.path == "/api/access":
            if not code_is_valid(payload.get("code")):
                return json_response(self, {"error": "Invalid invitation code"}, 403)
            body = json.dumps({"ok": True}).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Set-Cookie", access_cookie_header())
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if not self.has_access():
            return json_response(self, {"error": "Access denied"}, 403)

        if self.path == "/api/resolve":
            response_payload, status = resolve_media_payload(payload)
            return json_response(self, response_payload, status)

        if self.path == "/api/info":
            response_payload, status = video_info_payload(payload)
            return json_response(self, response_payload, status)

        if self.path == "/api/download":
            response_payload, status = start_download_payload(payload)
            return json_response(self, response_payload, status)

        if self.path == "/api/image-info":
            response_payload, status = image_info_payload(payload)
            return json_response(self, response_payload, status)

        if self.path == "/api/image-download":
            response_payload, status = image_download_payload(payload)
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
    headers = [("Content-Type", content_type), ("Cache-Control", "no-cache")]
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

        has_access = cookie_has_access(environ.get("HTTP_COOKIE"))

        if method == "POST" and path == "/api/access":
            try:
                payload = read_wsgi_json(environ)
            except json.JSONDecodeError:
                return wsgi_json(start_response, {"error": "Invalid JSON"}, 400)
            if not code_is_valid(payload.get("code")):
                return wsgi_json(start_response, {"error": "Invalid invitation code"}, 403)
            return wsgi_response(
                start_response,
                json.dumps({"ok": True}).encode("utf-8"),
                200,
                [
                    ("Content-Type", "application/json; charset=utf-8"),
                    ("Set-Cookie", access_cookie_header()),
                ],
            )

        if not has_access:
            if method == "GET" and path == "/":
                return wsgi_response(
                    start_response,
                    gate_page(),
                    200,
                    [("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store")],
                )
            return wsgi_json(start_response, {"error": "Access denied"}, 403)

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
            if path == "/api/download-preview":
                requested = parse_qs(environ.get("QUERY_STRING") or "").get("file", [""])[0]
                if "/" in requested or "\\" in requested:
                    return wsgi_json(start_response, {"error": "Bad request"}, 400)
                return serve_wsgi_file(start_response, DOWNLOAD_DIR / requested)
            if path == "/api/image-preview":
                query = parse_qs(environ.get("QUERY_STRING") or "")
                image_url = query.get("url", [""])[0]
                browser = query.get("browser", ["none"])[0].strip().lower()
                try:
                    data, content_type = image_preview_bytes(image_url, browser)
                except ValueError as exc:
                    return wsgi_json(start_response, {"error": str(exc)}, 400)
                return wsgi_response(
                    start_response,
                    data,
                    200,
                    [("Content-Type", content_type), ("Cache-Control", "no-store")],
                )
            return wsgi_json(start_response, {"error": "Not found"}, 404)

        if method == "POST":
            try:
                payload = read_wsgi_json(environ)
            except json.JSONDecodeError:
                return wsgi_json(start_response, {"error": "Invalid JSON"}, 400)

            if path == "/api/resolve":
                response_payload, status = resolve_media_payload(payload)
                return wsgi_json(start_response, response_payload, status)
            if path == "/api/info":
                response_payload, status = video_info_payload(payload)
                return wsgi_json(start_response, response_payload, status)
            if path == "/api/download":
                response_payload, status = start_download_payload(payload, inline=IS_VERCEL)
                return wsgi_json(start_response, response_payload, status)
            if path == "/api/image-info":
                response_payload, status = image_info_payload(payload)
                return wsgi_json(start_response, response_payload, status)
            if path == "/api/image-download":
                response_payload, status = image_download_payload(payload)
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
    print(f"{APP_NAME} running at http://{HOST}:{PORT}")
    print("Press Ctrl+C to stop.")
    server.serve_forever()


if __name__ == "__main__":
    main()
