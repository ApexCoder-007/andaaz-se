import json, os, re, uuid, urllib.parse
import boto3
from botocore.config import Config

MOCK = os.getenv("LOCAL_MOCK", "false").lower() == "true"
BUCKET = os.getenv("BUCKET", "andaaz-se-media")
REGION = os.getenv("AWS_REGION", "us-east-1")
MODEL = os.getenv("BEDROCK_MODEL_ID", "amazon.nova-lite-v1:0")
PIPELINE = {"bucket": BUCKET, "model": MODEL, "region": REGION, "mock": MOCK}

s3 = boto3.client("s3", region_name=REGION, config=Config(signature_version="s3v4"))
transcribe = boto3.client("transcribe", region_name=REGION)
bedrock = boto3.client("bedrock-runtime", region_name=REGION)

MOCK_TRANSCRIPT = """[00:04] Beta, pehle kadhai mein thoda sa ghee daalo, garam hone do
[00:15] Ab aadha kilo kaddukas ki hui gajar daalo aur bhoonte raho
[00:42] Ab doodh daalo, dheemi aanch pe pakne do jab tak gaadha na ho jaye
[01:10] Chini daalo, apne andaaz se, chakh ke dekhna
[01:32] Ek chutki elaichi powder daal do
[01:45] Ek mutthi kaju badam aur kishmish daalo
[02:05] Bas ab tak pakao jab tak khushboo sahi na aaye, ghee kinaron pe chhodne lage"""

MOCK_STEPS = [
    {"step": 1, "time": "00:04", "instruction": "Heat ghee in a heavy-bottomed kadhai on medium heat until warm.", "ambiguous_cue": "thoda sa ghee", "confidence": "medium", "tip": "Use about 2 tablespoons of ghee for 500 g carrots."},
    {"step": 2, "time": "00:15", "instruction": "Add 500 g grated carrots and saute, stirring often.", "ambiguous_cue": None, "confidence": "high", "tip": "Saute 10-12 minutes until the carrots shrink and darken slightly."},
    {"step": 3, "time": "00:42", "instruction": "Pour in milk and simmer on low heat, stirring now and then, until thick.", "ambiguous_cue": "jab tak gaadha na ho jaye", "confidence": "low", "tip": "Use ~500 ml milk; cook 25-30 min until almost no liquid pools when you tilt the pan."},
    {"step": 4, "time": "01:10", "instruction": "Stir in sugar to taste.", "ambiguous_cue": "chini apne andaaz se", "confidence": "low", "tip": "Start with 1/3 cup (~70 g), taste, then add more if needed."},
    {"step": 5, "time": "01:32", "instruction": "Add a pinch of cardamom powder and mix.", "ambiguous_cue": "ek chutki elaichi", "confidence": "medium", "tip": "A pinch is about 1/4 teaspoon."},
    {"step": 6, "time": "01:45", "instruction": "Mix in cashews, almonds and raisins.", "ambiguous_cue": "ek mutthi kaju badam", "confidence": "medium", "tip": "A handful is roughly 1/4 cup (30 g) of mixed nuts."},
    {"step": 7, "time": "02:05", "instruction": "Cook until the halwa is glossy and the ghee separates at the edges.", "ambiguous_cue": "jab tak khushboo sahi na aaye", "confidence": "low", "tip": "Usually ~5 more minutes: look for shiny halwa and a rich, nutty-sweet smell."},
]

SYSTEM = """You convert timestamped transcripts of family cooking (Hindi/Hinglish/English) into beginner recipe steps.
Return ONLY a JSON array, no prose, no markdown. Each item has exactly these keys:
step (int), time ("MM:SS" copied from the transcript line), instruction (clear imperative English),
ambiguous_cue (the exact vague phrase such as "thoda sa ghee", "ek chutki", "until it smells right", else null),
confidence ("high" = exact quantity/time given, "medium" = vague but inferable, "low" = sensory or no quantity),
tip (practical beginner translation with concrete quantity, time or visual cue)."""


def fmt(t):
    return f"{int(t // 60):02d}:{int(t % 60):02d}"


def read_transcript(job):
    body = s3.get_object(Bucket=BUCKET, Key=f"transcripts/{job}.json")["Body"].read()
    lines, cur, start, last = [], [], 0.0, 0.0
    for it in json.loads(body)["results"]["items"]:
        word = it["alternatives"][0]["content"]
        if it["type"] == "punctuation":
            if cur:
                cur[-1] += word
            continue
        t = float(it["start_time"])
        if cur and (t - last > 1.0 or len(cur) >= 14):
            lines.append(f"[{fmt(start)}] {' '.join(cur)}")
            cur = []
        if not cur:
            start = t
        cur.append(word)
        last = float(it["end_time"])
    if cur:
        lines.append(f"[{fmt(start)}] {' '.join(cur)}")
    return "\n".join(lines)


def extract(transcript):
    if MOCK:
        return MOCK_STEPS
    r = bedrock.converse(
        modelId=MODEL,
        system=[{"text": SYSTEM}],
        messages=[{"role": "user", "content": [{"text": transcript}]}],
        inferenceConfig={"maxTokens": 2500, "temperature": 0.2},
    )
    text = r["output"]["message"]["content"][0]["text"]
    raw = json.loads(re.search(r"\[.*\]", text, re.S).group(0))
    return [
        {
            "step": i,
            "time": str(s.get("time", "00:00")),
            "instruction": str(s.get("instruction", "")).strip(),
            "ambiguous_cue": s.get("ambiguous_cue") or None,
            "confidence": s.get("confidence") if s.get("confidence") in ("high", "medium", "low") else "medium",
            "tip": str(s.get("tip") or ""),
        }
        for i, s in enumerate(raw, 1)
    ]


def presign(b):
    name = re.sub(r"[^\w.\-]", "_", b.get("filename", "clip.mp4"))
    key = f"uploads/{uuid.uuid4().hex[:8]}-{name}"
    if MOCK:
        return {"key": key, "upload_url": None}
    url = s3.generate_presigned_url(
        "put_object",
        Params={"Bucket": BUCKET, "Key": key, "ContentType": b.get("type", "application/octet-stream")},
        ExpiresIn=900,
    )
    return {"key": key, "upload_url": url}


def start_transcribe(b):
    if MOCK:
        return {"job": "sample"}
    job = f"andaaz-{uuid.uuid4().hex[:8]}"
    transcribe.start_transcription_job(
        TranscriptionJobName=job,
        Media={"MediaFileUri": f"s3://{BUCKET}/{b['key']}"},
        IdentifyMultipleLanguages=True,
        LanguageOptions=["hi-IN", "en-IN"],
        OutputBucketName=BUCKET,
        OutputKey=f"transcripts/{job}.json",
    )
    return {"job": job}


def status(q):
    job = q.get("job", "sample")
    if job == "sample":
        return {"status": "COMPLETED", "transcript": MOCK_TRANSCRIPT}
    j = transcribe.get_transcription_job(TranscriptionJobName=job)["TranscriptionJob"]
    st = j["TranscriptionJobStatus"]
    if st == "COMPLETED":
        return {"status": st, "transcript": read_transcript(job)}
    return {"status": st, "error": j.get("FailureReason")}


ROUTES = {
    ("POST", "/presign"): lambda b, q: presign(b),
    ("POST", "/transcribe"): lambda b, q: start_transcribe(b),
    ("GET", "/status"): lambda b, q: status(q),
    ("POST", "/extract"): lambda b, q: {"steps": extract(b["transcript"])},
}


def lambda_handler(event, context=None):
    method, path = event["requestContext"]["http"]["method"], event["rawPath"]
    if method == "OPTIONS":
        return {"statusCode": 200, "headers": {}, "body": ""}
    try:
        body = json.loads(event.get("body") or "{}")
        data = ROUTES[(method, path)](body, event.get("queryStringParameters") or {})
        code = 200
    except KeyError:
        data, code = {"error": f"No route {method} {path}"}, 404
    except Exception as e:
        data, code = {"error": str(e)}, 500
    data["pipeline"] = PIPELINE
    return {"statusCode": code, "headers": {"Content-Type": "application/json"}, "body": json.dumps(data)}


if __name__ == "__main__":
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class H(BaseHTTPRequestHandler):
        def _go(self):
            u = urllib.parse.urlparse(self.path)
            n = int(self.headers.get("Content-Length", 0))
            r = lambda_handler({
                "rawPath": u.path,
                "requestContext": {"http": {"method": self.command}},
                "body": self.rfile.read(n).decode() if n else "",
                "queryStringParameters": dict(urllib.parse.parse_qsl(u.query)),
            })
            self.send_response(r["statusCode"])
            cors = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*", "Access-Control-Allow-Methods": "*"}
            for k, v in {**r["headers"], **cors}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(r["body"].encode())
        do_GET = do_POST = do_OPTIONS = _go

    print(f"Andaaz Se API on :8000 (LOCAL_MOCK={MOCK})")
    HTTPServer(("", 8000), H).serve_forever()
