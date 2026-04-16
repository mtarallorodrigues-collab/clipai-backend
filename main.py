import os
import uuid
import json
import httpx
import tempfile
import subprocess
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import google.generativeai as genai
from supabase import create_client, Client

app = FastAPI(title="ClipAI Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Clients ---
genai.configure(api_key=os.environ["GEMINI_API_KEY"])
supabase: Client = create_client(
    os.environ["SUPABASE_URL"],
    os.environ["SUPABASE_SERVICE_KEY"]
)

BUCKET = "highlights"


class HighlightRequest(BaseModel):
    video_url: str
    sport: str
    job_id: str | None = None


class HighlightResponse(BaseModel):
    job_id: str
    highlight_url: str
    clips_found: int
    duration_seconds: float


# --- Helpers ---

async def download_video(url: str, dest: Path):
    async with httpx.AsyncClient(timeout=300) as client:
        r = await client.get(url)
        r.raise_for_status()
        dest.write_bytes(r.content)


def ask_gemini_for_timestamps(video_path: Path, sport: str) -> list[dict]:
    model = genai.GenerativeModel("gemini-1.5-pro")

    prompt = f"""You are an expert sports video editor specializing in {sport}.
Watch this video carefully and identify the most exciting and impactful moments.

Return ONLY a valid JSON array with no extra text, no markdown, no explanation.
Format:
[
  {{"start": 12.5, "end": 18.0, "reason": "great goal"}},
  {{"start": 45.2, "end": 51.8, "reason": "amazing dribble"}}
]

Rules:
- Each clip must be between 3 and 15 seconds long
- Select 4 to 8 clips maximum
- Focus on: goals, scores, athletic highlights, intense moments, crowd reactions
- Times must be in seconds as floats
- Return only the JSON array, nothing else"""

    video_file = genai.upload_file(str(video_path))
    response = model.generate_content([prompt, video_file])

    raw = response.text.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
    raw = raw.strip()

    clips = json.loads(raw)
    return clips


def cut_and_merge(video_path: Path, clips: list[dict], output_path: Path):
    tmp_dir = video_path.parent
    clip_files = []

    for i, clip in enumerate(clips):
        clip_path = tmp_dir / f"clip_{i}.mp4"
        duration = clip["end"] - clip["start"]
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(clip["start"]),
            "-i", str(video_path),
            "-t", str(duration),
            "-c:v", "libx264",
            "-c:a", "aac",
            "-preset", "fast",
            "-movflags", "+faststart",
            str(clip_path)
        ]
        subprocess.run(cmd, check=True, capture_output=True)
        clip_files.append(clip_path)

    concat_list = tmp_dir / "concat.txt"
    concat_list.write_text("\n".join(f"file '{f}'" for f in clip_files))

    cmd_merge = [
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_list),
        "-c", "copy",
        str(output_path)
    ]
    subprocess.run(cmd_merge, check=True, capture_output=True)


def get_video_duration(path: Path) -> float:
    cmd = [
        "ffprobe", "-v", "quiet",
        "-print_format", "json",
        "-show_format", str(path)
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(result.stdout)
    return float(data["format"]["duration"])


def upload_to_supabase(file_path: Path, job_id: str) -> str:
    file_name = f"{job_id}/highlight.mp4"
    with open(file_path, "rb") as f:
        supabase.storage.from_(BUCKET).upload(
            file_name,
            f,
            {"content-type": "video/mp4"}
        )
    url = supabase.storage.from_(BUCKET).get_public_url(file_name)
    return url


# --- Route ---

@app.post("/process-highlight", response_model=HighlightResponse)
async def process_highlight(req: HighlightRequest):
    job_id = req.job_id or str(uuid.uuid4())

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        input_video = tmp_path / "input.mp4"
        output_video = tmp_path / "highlight.mp4"

        # 1. Download video
        try:
            await download_video(req.video_url, input_video)
        except Exception as e:
            raise HTTPException(400, f"Failed to download video: {e}")

        # 2. Ask Gemini for best timestamps
        try:
            clips = ask_gemini_for_timestamps(input_video, req.sport)
        except Exception as e:
            raise HTTPException(500, f"Gemini analysis failed: {e}")

        if not clips:
            raise HTTPException(422, "No highlights found in video")

        # 3. Cut and merge with FFmpeg
        try:
            cut_and_merge(input_video, clips, output_video)
        except subprocess.CalledProcessError as e:
            raise HTTPException(500, f"FFmpeg error: {e.stderr.decode()}")

        # 4. Get duration
        duration = get_video_duration(output_video)

        # 5. Upload to Supabase
        try:
            highlight_url = upload_to_supabase(output_video, job_id)
        except Exception as e:
            raise HTTPException(500, f"Upload failed: {e}")

    return HighlightResponse(
        job_id=job_id,
        highlight_url=highlight_url,
        clips_found=len(clips),
        duration_seconds=round(duration, 1)
    )


@app.get("/health")
def health():
    return {"status": "ok"}
