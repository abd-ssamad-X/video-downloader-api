import yt_dlp
import re
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, HttpUrl

app = FastAPI(
    title="Social Media Downloader API",
    description="Extract direct download links from Instagram, Twitter/X, and TikTok using yt-dlp",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ─── Models ────────────────────────────────────────────────────────────────────

class DownloadRequest(BaseModel):
    url: str
    quality: str = "best"  # "best", "worst", or a specific height like "720"


class MediaFormat(BaseModel):
    format_id: str
    quality: str | None
    ext: str
    url: str
    filesize: int | None = None


class DownloadResponse(BaseModel):
    title: str
    thumbnail: str | None
    duration: float | None
    platform: str
    media_type: str        # "video" or "image"
    direct_url: str        # best single URL
    formats: list[MediaFormat]


# ─── Helpers ───────────────────────────────────────────────────────────────────

PLATFORM_PATTERNS = {
    "instagram": r"(instagram\.com|instagr\.am)",
    "twitter":   r"(twitter\.com|x\.com|t\.co)",
    "tiktok":    r"(tiktok\.com|vm\.tiktok\.com)",
}


def detect_platform(url: str) -> str:
    for name, pattern in PLATFORM_PATTERNS.items():
        if re.search(pattern, url, re.IGNORECASE):
            return name
    return "unknown"


def build_ydl_opts(quality: str) -> dict:
    """Build yt-dlp options.  We ask for the direct URL only (no actual download)."""

    # Format selector logic
    if quality == "best":
        fmt = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"
    elif quality == "worst":
        fmt = "worstvideo+worstaudio/worst"
    elif quality.isdigit():
        fmt = f"bestvideo[height<={quality}]+bestaudio/best[height<={quality}]"
    else:
        fmt = "best"

    return {
        "format": fmt,
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,          # never actually download
        "extract_flat": False,
        "noplaylist": True,
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
        },
    }


def extract_info(url: str, quality: str) -> dict:
    opts = build_ydl_opts(quality)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    return info


# ─── Routes ────────────────────────────────────────────────────────────────────

@app.get("/")
def root():
    return {
        "message": "Social Media Downloader API is running 🚀",
        "docs": "/docs",
        "endpoints": {
            "extract": "POST /extract",
            "health":  "GET  /health",
        },
    }


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/extract", response_model=DownloadResponse)
def extract(body: DownloadRequest):
    url = body.url.strip()
    platform = detect_platform(url)

    if platform == "unknown":
        raise HTTPException(
            status_code=400,
            detail="URL not supported. Only Instagram, Twitter/X, and TikTok are supported.",
        )

    try:
        info = extract_info(url, body.quality)
    except yt_dlp.utils.DownloadError as e:
        raise HTTPException(status_code=422, detail=f"yt-dlp error: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Unexpected error: {str(e)}")

    # Determine media type
    vcodec = info.get("vcodec", "none")
    acodec = info.get("acodec", "none")
    media_type = "video" if vcodec and vcodec != "none" else "image"

    # Build formats list
    raw_formats = info.get("formats") or []
    formats: list[MediaFormat] = []
    for f in raw_formats:
        direct = f.get("url")
        if not direct:
            continue
        formats.append(
            MediaFormat(
                format_id=f.get("format_id", ""),
                quality=f.get("format_note") or f.get("height") and f"{f['height']}p",
                ext=f.get("ext", ""),
                url=direct,
                filesize=f.get("filesize") or f.get("filesize_approx"),
            )
        )

    # Best single URL — prefer the merged/requested format url
    best_url = info.get("url") or (formats[-1].url if formats else "")
    if not best_url:
        raise HTTPException(status_code=422, detail="Could not extract a direct URL.")

    return DownloadResponse(
        title=info.get("title") or "Untitled",
        thumbnail=info.get("thumbnail"),
        duration=info.get("duration"),
        platform=platform,
        media_type=media_type,
        direct_url=best_url,
        formats=formats,
    )


# ─── Entry point (local dev) ────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
