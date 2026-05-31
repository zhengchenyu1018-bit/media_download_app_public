# Video Download App

A small local web app for downloading videos from a pasted URL using `yt-dlp`.

## Setup

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

## Run

```bash
.venv/bin/python app.py
```

Then open:

```text
http://127.0.0.1:8080
```

Downloaded files are saved in `downloads/`.

Only download videos that you own, have permission to download, or are allowed to download under the site's terms.
