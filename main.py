from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, HttpUrl
from youtube_transcript_api import YouTubeTranscriptApi, TranscriptsDisabled, NoTranscriptFound
from youtube_transcript_api.formatters import TextFormatter, JSONFormatter
import re
from typing import Optional
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="YouTube Transcript API",
    description="API để lấy transcript từ video YouTube",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class TranscriptRequest(BaseModel):
    url: str
    language: Optional[str] = None  # e.g. "vi", "en" — None = auto
    format: Optional[str] = "text"  # "text" | "json" | "segments"


class TranscriptSegment(BaseModel):
    text: str
    start: float
    duration: float


class TranscriptResponse(BaseModel):
    video_id: str
    language: str
    transcript: str | list


def extract_video_id(url: str) -> str:
    """Trích xuất video ID từ nhiều dạng YouTube URL."""
    patterns = [
        r"(?:v=|\/)([0-9A-Za-z_-]{11}).*",
        r"(?:youtu\.be\/)([0-9A-Za-z_-]{11})",
        r"(?:embed\/)([0-9A-Za-z_-]{11})",
        r"(?:shorts\/)([0-9A-Za-z_-]{11})",
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    raise ValueError(f"Không thể trích xuất video ID từ URL: {url}")


@app.get("/", tags=["Health"])
def root():
    return {"status": "ok", "message": "YouTube Transcript API đang chạy 🚀"}


@app.get("/health", tags=["Health"])
def health():
    return {"status": "healthy"}


@app.post("/transcript", response_model=TranscriptResponse, tags=["Transcript"])
def get_transcript(req: TranscriptRequest):
    """
    Lấy transcript từ một video YouTube.

    - **url**: Link YouTube (hỗ trợ youtube.com, youtu.be, shorts, embed)
    - **language**: Mã ngôn ngữ ưu tiên (ví dụ: "vi", "en"). Mặc định tự động chọn.
    - **format**: Định dạng trả về — `text` (chuỗi thuần), `json` (JSON string), `segments` (danh sách có timestamp)
    """
    try:
        video_id = extract_video_id(req.url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    logger.info(f"Fetching transcript for video_id={video_id}, language={req.language}")

    try:
        transcript_list = YouTubeTranscriptApi.list_transcripts(video_id)

        # Ưu tiên ngôn ngữ người dùng chọn, fallback auto
        if req.language:
            try:
                transcript = transcript_list.find_transcript([req.language])
            except NoTranscriptFound:
                # Thử dùng bản dịch nếu không có bản gốc
                transcript = transcript_list.find_transcript(
                    [t.language_code for t in transcript_list]
                ).translate(req.language)
        else:
            # Lấy transcript đầu tiên có sẵn
            transcript = next(iter(transcript_list))

        fetched = transcript.fetch()
        lang_code = transcript.language_code

    except TranscriptsDisabled:
        raise HTTPException(
            status_code=422,
            detail="Video này đã tắt transcript / subtitle.",
        )
    except NoTranscriptFound:
        raise HTTPException(
            status_code=404,
            detail=f"Không tìm thấy transcript cho ngôn ngữ '{req.language}'.",
        )
    except Exception as e:
        logger.error(f"Lỗi khi lấy transcript: {e}")
        raise HTTPException(status_code=500, detail=f"Lỗi server: {str(e)}")

    fmt = (req.format or "text").lower()

    if fmt == "segments":
        result = [
            {"text": seg.text, "start": seg.start, "duration": seg.duration}
            for seg in fetched
        ]
        return TranscriptResponse(video_id=video_id, language=lang_code, transcript=result)

    elif fmt == "json":
        formatter = JSONFormatter()
        result = formatter.format_transcript(fetched)
        return TranscriptResponse(video_id=video_id, language=lang_code, transcript=result)

    else:  # default: text
        formatter = TextFormatter()
        result = formatter.format_transcript(fetched)
        return TranscriptResponse(video_id=video_id, language=lang_code, transcript=result)


@app.get("/transcript/{video_id}", response_model=TranscriptResponse, tags=["Transcript"])
def get_transcript_by_id(
    video_id: str,
    language: Optional[str] = None,
    format: Optional[str] = "text",
):
    """
    Lấy transcript theo video ID trực tiếp (không cần full URL).
    """
    return get_transcript(
        TranscriptRequest(
            url=f"https://www.youtube.com/watch?v={video_id}",
            language=language,
            format=format,
        )
    )