import os
import shutil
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

@app.get("/stream")
def get_stream(
    videoId: str = Query(..., description="YouTube videoId"),
    media: str = Query("audio", description="audio or video"),
):
    video_id = videoId.strip()
    if not video_id:
        raise HTTPException(status_code=400, detail="Missing videoId")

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

    # Copy read-only Render Secret File to writable /tmp so yt-dlp doesn't crash
    secret_cookie = "/etc/secrets/cookies.txt"
    tmp_cookie = "/tmp/cookies.txt"
    if os.path.exists(secret_cookie):
        shutil.copyfile(secret_cookie, tmp_cookie)
        ydl_opts["cookiefile"] = tmp_cookie

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(youtube_url, download=False)
            formats = info.get("formats") or []

            # Filter out storyboard/thumbnail previews (mhtml / jpg / webp / png)
            real_formats = [
                f for f in formats
                if f.get("url")
                and f.get("ext") not in ("mhtml", "jpg", "jpeg", "webp", "png")
                and "storyboard" not in (f.get("format_note") or "").lower()
            ]

            if not real_formats:
                raise HTTPException(
                    status_code=404,
                    detail={
                        "error": "YouTube returned no audio/video formats (only storyboards). Likely PO-token or IP restriction on Render.",
                        "available_exts": list({f.get("ext") for f in formats}),
                    },
                )

            chosen = None
            if media == "video":
                # 1. Combined video + audio
                combined = [
                    f for f in real_formats
                    if f.get("vcodec") != "none" and f.get("acodec") != "none"
                ]
                if combined:
                    mp4s = [f for f in combined if f.get("ext") == "mp4"]
                    chosen = (mp4s or combined)[-1]
                # 2. Fallback: HLS/m3u8 manifest (iOS AVPlayer plays m3u8 natively)
                if not chosen:
                    hls = [
                        f for f in real_formats
                        if "m3u8" in (f.get("protocol") or "")
                    ]
                    if hls:
                        chosen = hls[-1]
            else:
                # Audio-only: prefer m4a (AAC) for iOS AVPlayer background playback
                audios = [
                    f for f in real_formats
                    if f.get("acodec") != "none" and f.get("vcodec") == "none"
                ]
                if audios:
                    m4as = [f for f in audios if f.get("ext") == "m4a"]
                    chosen = (m4as or audios)[-1]

            # Final fallback: any real playable audio/video format
            if not chosen:
                chosen = real_formats[-1]

            stream_url = chosen.get("url")
            if not stream_url:
                raise HTTPException(
                    status_code=404,
                    detail="No playable stream URL found for this video.",
                )

            return {
                "videoId": video_id,
                "title": info.get("title"),
                "duration": info.get("duration"),
                "streamUrl": stream_url,
                "ext": chosen.get("ext") or info.get("ext", "mp4"),
                "media": media,
            }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
