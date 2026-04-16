# ClipAI Backend

FastAPI backend that processes sports highlight videos using Gemini AI + FFmpeg.

## Setup

### 1. Environment variables
Copy `.env.example` to `.env` and fill in:
- `GEMINI_API_KEY` — from Google AI Studio (aistudio.google.com)
- `SUPABASE_URL` — from your Supabase project settings
- `SUPABASE_SERVICE_KEY` — service role key from Supabase

### 2. Supabase bucket
Create a public bucket called `highlights` in your Supabase project.

### 3. Deploy to Railway
1. Push this folder to a GitHub repo
2. Go to railway.app → New Project → Deploy from GitHub
3. Add the 3 environment variables in Railway settings
4. Railway auto-detects Dockerfile and deploys

### 4. Call from Lovable
```js
const res = await fetch("https://your-app.railway.app/process-highlight", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({
    video_url: "https://your-supabase-url/storage/v1/object/public/videos/input.mp4",
    sport: "football",
    job_id: "optional-custom-id"
  })
})
const data = await res.json()
// data.highlight_url — final video URL
// data.clips_found   — number of clips
// data.duration_seconds — highlight length
```

## API

### POST /process-highlight
**Body:**
```json
{
  "video_url": "string",
  "sport": "football | basketball | mma | volleyball | tennis | swimming | other",
  "job_id": "optional string"
}
```
**Response:**
```json
{
  "job_id": "uuid",
  "highlight_url": "https://...",
  "clips_found": 6,
  "duration_seconds": 42.3
}
```

### GET /health
Returns `{"status": "ok"}`
