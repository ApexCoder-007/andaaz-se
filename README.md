# Andaaz Se

Turn a family cooking clip ("thoda sa ghee", "ek chutki", "until it smells right") into beginner-friendly recipe step cards with timestamps and **Andaaz Alert** badges.

## Problem
Heirloom recipes live in elders' heads and hands. They cook by *andaaz* (estimation), so the recipe is lost without a way to translate vague cues into measurable steps. Andaaz Se transcribes the clip, flags every ambiguous cue, and gives a concrete starting quantity, time or sensory check.

## Architecture
```mermaid
flowchart LR
  U[React + Vite UI] -- 1 presign --> L[AWS Lambda<br/>Function URL]
  U -- 2 PUT clip --> S3[(Amazon S3)]
  L -- 3 start job --> T[Amazon Transcribe<br/>hi-IN + en-IN]
  T -- transcript JSON --> S3
  U -- 4 poll status --> L
  L -- read transcript --> S3
  U -- 5 extract --> L
  L -- Converse API --> B[Amazon Bedrock<br/>Nova / Claude]
  B -- strict JSON steps --> L --> U
```

## Run locally (no AWS needed)
```bash
# terminal 1
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
LOCAL_MOCK=true python lambda_function.py            # Windows PowerShell: $env:LOCAL_MOCK="true"; python lambda_function.py

# terminal 2
cd frontend
npm install
npm run dev                                          # http://localhost:5173
```
Click **Try Sample: Dadi's Gajar ka Halwa**.

## Deploy
```bash
cd backend && BUCKET=<unique-name> bash deploy.sh
```
Put the printed Function URL in `frontend/.env` as `VITE_API_URL`, then `npm run build`.

`LOCAL_MOCK=true` returns canned results; `LOCAL_MOCK=false` uses real S3, Transcribe and Bedrock. In live mode the sample button skips S3 and Transcribe but still calls Bedrock on the built-in transcript.

## Output schema
`[{ step, time, instruction, ambiguous_cue, confidence: high|medium|low, tip }]`

The backend validates and normalizes the model output to this schema. The `extract()` function can be swapped for a Strands Agent with no other changes.

## AI Tools Used
- **Claude**: architecture, backend, frontend and prompt design
- **Gemini**: ideation and demo-script brainstorming
- **Amazon Bedrock (Nova / Claude)**: runtime transcript-to-recipe extraction
