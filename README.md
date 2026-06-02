# Video Download App

A small local web app for downloading videos from a pasted URL using `yt-dlp`.

## Setup

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

## Run

```bash
.venv/bin/python server.py
```

Then open:

```text
http://127.0.0.1:8080
```

Downloaded files are saved in `downloads/`.

Only download videos that you own, have permission to download, or are allowed to download under the site's terms.

## Vercel

The project includes a Vercel-compatible WSGI `app` exported from `api/index.py` and routes requests through `vercel.json`.

Notes:

- Browser cookie downloads only work when running locally, because Vercel cannot read cookies from your personal browser.
- Hosted iPhone/Chrome downloads use a direct public MP4 redirect to avoid Vercel's temporary storage.
- Sign-in, private, age-restricted, or region-blocked videos need the local computer app with browser-cookie support.
- `Compatible MP4` is the safest hosted option because it avoids some `ffmpeg` merge requirements.
