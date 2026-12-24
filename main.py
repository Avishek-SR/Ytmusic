from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from ytmusicapi import YTMusic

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
