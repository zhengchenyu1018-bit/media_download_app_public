# Download Web Videos/Images

A small local web app for downloading web videos and public shared-link images from a pasted URL.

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
- Vercel serverless storage is temporary. For production use with larger downloads, add persistent storage such as Vercel Blob or another object store.
- `Compatible MP4` is the safest YouTube option because it avoids some `ffmpeg` merge requirements.

## Google Cloud Run

This project includes a `Dockerfile` for Google Cloud Run. The container listens on the `PORT` environment variable and stores temporary downloads in `/tmp/video-downloads`.

Deploy from this repository with:

```bash
gcloud run deploy video-download-app \
  --source . \
  --region us-central1 \
  --allow-unauthenticated \
  --memory 2Gi \
  --cpu 2 \
  --timeout 900
```

Cloud Run storage is temporary. Downloaded files can disappear when an instance restarts, so add Google Cloud Storage if you need persistent file storage.

## Compute Engine VM

The app can run on a persistent VM with browser-cookie support. Set `HOST=0.0.0.0` so the VM can accept external traffic, and set `APP_USERNAME` plus `APP_PASSWORD` to protect the downloader with HTTP Basic Auth.

Example service environment:

```text
HOST=0.0.0.0
PORT=8080
DOWNLOAD_DIR=/opt/video-download-app/downloads
APP_USERNAME=admin
APP_PASSWORD=change-this-password
```
