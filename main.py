import os
import re
from typing import Any, Dict, List
from urllib.parse import urlparse, parse_qs

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field
from youtube_transcript_api import YouTubeTranscriptApi


app = FastAPI(title="YouTube Transcript API")

API_KEY = os.getenv("TRANSCRIPT_API_KEY")


class TranscriptRequest(BaseModel):
    url: str = Field(..., min_length=1)
    language: str = Field(default="en", min_length=2, max_length=10)
    include_segments: bool = True
    preserve_formatting: bool = False


def require_api_key(x_api_key: str) -> None:
    if not API_KEY:
        raise HTTPException(
            status_code=500,
            detail="Server is missing TRANSCRIPT_API_KEY environment variable",
        )

    if x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Unauthorized")


def extract_video_id(value: str) -> str:
    value = value.strip()

    if re.fullmatch(r"[a-zA-Z0-9_-]{11}", value):
        return value

    parsed = urlparse(value)
    hostname = parsed.netloc.lower()

    if "youtube.com" in hostname:
        query = parse_qs(parsed.query)

        if "v" in query:
            video_id = query["v"][0]
            if re.fullmatch(r"[a-zA-Z0-9_-]{11}", video_id):
                return video_id

        parts = parsed.path.strip("/").split("/")
        for part in parts:
            if re.fullmatch(r"[a-zA-Z0-9_-]{11}", part):
                return part

    if "youtu.be" in hostname:
        video_id = parsed.path.strip("/").split("/")[0]
        if re.fullmatch(r"[a-zA-Z0-9_-]{11}", video_id):
            return video_id

    raise ValueError("Could not extract a valid YouTube video ID")


def build_language_priority(language: str) -> List[str]:
    language = language.strip() or "en"

    if language == "en":
        return ["en"]

    return [language, "en"]


@app.get("/health")
def health() -> Dict[str, Any]:
    return {
        "success": True,
        "service": "youtube-transcript-api-service",
        "authConfigured": bool(API_KEY),
    }


@app.post("/transcript")
def get_transcript(
    request: TranscriptRequest,
    x_api_key: str = Header(default=""),
) -> Dict[str, Any]:
    require_api_key(x_api_key)

    try:
        video_id = extract_video_id(request.url)
        languages = build_language_priority(request.language)

        ytt_api = YouTubeTranscriptApi()

        fetched = ytt_api.fetch(
            video_id,
            languages=languages,
            preserve_formatting=request.preserve_formatting,
        )

        raw_segments = fetched.to_raw_data()

        full_text = " ".join(
            segment.get("text", "")
            for segment in raw_segments
            if segment.get("text")
        )

        return {
            "success": True,
            "videoId": video_id,
            "requestedLanguage": request.language,
            "returnedLanguage": fetched.language_code,
            "returnedLanguageName": fetched.language,
            "isGenerated": fetched.is_generated,
            "segmentsCount": len(raw_segments),
            "text": full_text,
            "segments": raw_segments if request.include_segments else [],
        }

    except Exception as error:
        error_name = error.__class__.__name__

        if error_name == "VideoUnavailable":
            status_code = 404
        elif error_name in ["TranscriptsDisabled", "NoTranscriptFound"]:
            status_code = 422
        elif error_name in ["RequestBlocked", "IpBlocked"]:
            status_code = 429
        else:
            status_code = 400

        raise HTTPException(
            status_code=status_code,
            detail={
                "success": False,
                "errorType": error_name,
                "message": str(error),
            },
        )
