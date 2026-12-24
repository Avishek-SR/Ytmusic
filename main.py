import os
import shutil
import requests
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from ytmusicapi import YTMusic
import yt_dlp

app = FastAPI()
yt = YTMusic()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Public Piped API instances (tried in order)
PIPED_INSTANCES = [
    "https://pipedapi.kavin.rocks",
    "https://pipedapi.tokhmi.xyz",
    "https://pipedapi.moomoo.me",
    "https://api.piped.yt",
    "https://pipedapi.adminforge.de",
]

# Public Invidious API instances (backup if Piped instances fail)
INVIDIOUS_INSTANCES = [
    "https://inv.nadeko.net",
    "https://invidious.nerdvpn.de",
    "https://invidious.jing.rocks",
    "https://yt.artemislena.eu",
]


@app.get("/")
def home():
    return {"status": "online", "message": "ytmusicapi server is running"}


@app.get("/search")
def search_songs(q: str, search_type: str | None = None):
    results = yt.search(q, filter=search_type, limit=20)
    return [
        {
            "videoId": item.get("videoId"),
            "title": item.get("title"),
            "artist": ", ".join(a["name"] for a in item.get("artists", [])),
            "album": item.get("album", {}).get("name") if item.get("album") else "",
            "duration": item.get("duration"),
            "thumbnail": item["thumbnails"][-1]["url"] if item.get("thumbnails") else "",
        }
        for item in results
        if item.get("videoId")
    ]


@app.get("/lyrics/{video_id}")
def get_lyrics(video_id: str):
    watch = yt.get_watch_playlist(videoId=video_id)
    lyrics_id = watch.get("lyrics")
    if not lyrics_id:
        return {"lyrics": "No lyrics found."}
    return yt.get_lyrics(lyrics_id)


def try_piped(video_id: str, media: str) -> dict | None:
    headers = {"User-Agent": "Mozilla/5.0"}
    for base in PIPED_INSTANCES:
        try:
            r = requests.get(f"{base}/streams/{video_id}", headers=headers, timeout=8)
            if r.status_code != 200:
                continue
            data = r.json()

            stream_url = None
            ext = "mp4" if media == "video" else "m4a"

            if media == "video":
                # 1. Prefer HLS (native on iOS AVPlayer with video + audio)
                if data.get("hls"):
                    stream_url = data["hls"]
                    ext = "m3u8"
                # 2. Fallback: combined MP4 (videoOnly == False)
                if not stream_url:
                    video_streams = [
                        s for s in data.get("videoStreams", [])
                        if s.get("url") and not s.get("videoOnly")
                    ]
                    if video_streams:
                        mp4s = [s for s in video_streams if "mp4" in (s.get("mimeType") or "").lower()]
                        chosen = (mp4s or video_streams)[-1]
                        stream_url = chosen["url"]
                        ext = "mp4"
            else:
                # Audio-only: prefer m4a/mp4 (AAC) for iOS AVPlayer background playback
                audio_streams = [
                    s for s in data.get("audioStreams", [])
                    if s.get("url")
                ]
                if audio_streams:
                    m4as = [s for s in audio_streams if "mp4" in (s.get("mimeType") or "").lower() or "m4a" in (s.get("format") or "").lower()]
                    chosen = (m4as or audio_streams)[-1]
                    stream_url = chosen["url"]
                    ext = "m4a"

            if stream_url:
                return {
                    "videoId": video_id,
                    "title": data.get("title"),
                    "duration": data.get("duration"),
                    "streamUrl": stream_url,
                    "ext": ext,
                    "media": media,
                    "source": f"piped:{base}",
                }
        except Exception:
            continue
    return None


def try_invidious(video_id: str, media: str) -> dict | None:
    headers = {"User-Agent": "Mozilla/5.0"}
    for base in INVIDIOUS_INSTANCES:
        try:
            r = requests.get(f"{base}/api/v1/videos/{video_id}", headers=headers, timeout=8)
            if r.status_code != 200:
                continue
            data = r.json()

            stream_url = None
            ext = "mp4" if media == "video" else "m4a"

            if media == "video":
                # Combined video+audio streams in Invidious
                format_streams = [s for s in data.get("formatStreams", []) if s.get("url")]
                if format_streams:
                    mp4s = [s for s in format_streams if "mp4" in (s.get("type") or "").lower()]
                    chosen = (mp4s or format_streams)[-1]
                    stream_url = chosen["url"]
                    ext = "mp4"
                elif data.get("hlsUrl"):
                    stream_url = data["hlsUrl"]
                    ext = "m3u8"
            else:
                # Audio-only adaptive formats
                adaptive = [
                    s for s in data.get("adaptiveFormats", [])
                    if s.get("url") and "audio" in (s.get("type") or "").lower()
                ]
                if adaptive:
                    m4as = [s for s in adaptive if "mp4" in (s.get("type") or "").lower() or "m4a" in (s.get("type") or "").lower()]
                    chosen = (m4as or adaptive)[-1]
                    stream_url = chosen["url"]
                    ext = "m4a"

            if stream_url:
                return {
                    "videoId": video_id,
                    "title": data.get("title"),
                    "duration": data.get("lengthSeconds"),
                    "streamUrl": stream_url,
                    "ext": ext,
                    "media": media,
                    "source": f"invidious:{base}",
                }
        except Exception:
            continue
    return None


@app.get("/stream")
def get_stream(
    videoId: str = Query(..., description="YouTube videoId"),
    media: str = Query("audio", description="audio or video"),
):
    video_id = videoId.strip()
    if not video_id:
        raise HTTPException(status_code=400, detail="Missing videoId")

    # 1. Try Piped proxy instances
    result = try_piped(video_id, media)
    if result:
        return result

    # 2. Try Invidious proxy instances
    result = try_invidious(video_id, media)
    if result:
        return result

    # 3. Last-resort fallback: local yt-dlp (works when running on a residential IP / Mac)
    youtube_url = f"https://www.youtube.com/watch?v={video_id}"
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "extract_flat": False,
        "ignore_no_formats_error": True,
        "extractor_args": {
            "youtube": {
                "player_client": ["ios", "android", "web"]
            }
        },
    }

    secret_cookie = "/etc/secrets/cookies.txt"
    tmp_cookie = "/tmp/cookies.txt"
    if os.path.exists(secret_cookie):
        shutil.copyfile(secret_cookie, tmp_cookie)
        ydl_opts["cookiefile"] = tmp_cookie

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(youtube_url, download=False)
            formats = info.get("formats") or []
            real_formats = [
                f for f in formats
                if f.get("url")
                and f.get("ext") not in ("mhtml", "jpg", "jpeg", "webp", "png")
                and "storyboard" not in (f.get("format_note") or "").lower()
            ]
            if not real_formats:
                raise HTTPException(
                    status_code=404,
                    detail="All Piped/Invidious instances and yt-dlp failed to return a playable stream URL.",
                )

            chosen = None
            if media == "video":
                combined = [f for f in real_formats if f.get("vcodec") != "none" and f.get("acodec") != "none"]
                chosen = (combined or [f for f in real_formats if "m3u8" in (f.get("protocol") or "")] or real_formats)[-1]
            else:
                audios = [f for f in real_formats if f.get("acodec") != "none" and f.get("vcodec") == "none"]
                chosen = (audios or real_formats)[-1]

            return {
                "videoId": video_id,
                "title": info.get("title"),
                "duration": info.get("duration"),
                "streamUrl": chosen["url"],
                "ext": chosen.get("ext") or ("m4a" if media == "audio" else "mp4"),
                "media": media,
                "source": "yt-dlp",
            }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
