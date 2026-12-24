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

    # "audio" -> best m4a/aac for native iOS AVPlayer background playback
    # "video" -> single mp4 file with both video+audio for native VideoPlayer/AVPlayer
    if media == "video":
        fmt = "best[ext=mp4][vcodec!=none][acodec!=none]/best[ext=mp4]/best"
    else:
        fmt = "bestaudio[ext=m4a]/bestaudio/best"

    ydl_opts = {
        "format": fmt,
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "extract_flat": False,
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
            stream_url = info.get("url")
            if not stream_url:
                raise HTTPException(status_code=404, detail="Could not extract stream URL")

            return {
                "videoId": video_id,
                "title": info.get("title"),
                "duration": info.get("duration"),
                "streamUrl": stream_url,
                "ext": info.get("ext", "m4a" if media == "audio" else "mp4"),
                "media": media,
            }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
