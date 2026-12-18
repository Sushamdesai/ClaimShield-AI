"""Generate actual speech files locally on macOS or Linux; never substitute transcripts at recognition."""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "datasets" / "audio"
STATEMENTS = [
    "I was parked on Cedar Street when another vehicle scraped the left rear door. Nobody was injured.",
    "The kitchen ceiling started dripping after the upstairs pipe burst. I turned off the water.",
    "I was stopped at a red light when another car hit the rear bumper. The vehicle is drivable.",
    "A stone hit my windshield on the highway yesterday. I can see a crack near the passenger side.",
    "The repair estimate was twenty five thousand dollars. The impact left a dent on the right side.",
    "My sedan was parked overnight and I found a scratch on the driver door the next morning.",
    "The collision happened in the parking lot. I took pictures and exchanged insurance details.",
    "The storm blew shingles off the roof. Water came into the upstairs bedroom.",
    "I brought the vehicle to Harbor Auto for a written estimate. The mechanic checked the bumper.",
    "I was backing into my driveway when the side panel hit the gate. No one else was involved.",
    "The front bumper is cracked. I have attached a photo and the original repair invoice.",
    "I need to correct my earlier statement. The incident occurred on Tuesday, not Thursday.",
]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    transcripts = []
    for idx, statement in enumerate(STATEMENTS, 1):
        filename = f"statement-{idx:02}.wav"
        with tempfile.TemporaryDirectory() as tmp:
            if shutil.which("espeak-ng") or shutil.which("espeak"):
                raw = Path(tmp) / "voice.wav"
                subprocess.run([shutil.which("espeak-ng") or "espeak", "-s", "147", "-w", str(raw), statement], check=True)
            else:
                raw = Path(tmp) / "voice.aiff"
                subprocess.run(["say", "-r", "152", "-o", str(raw), statement], check=True)
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(raw),
                            "-ar", "16000", "-ac", "1", str(OUT / filename)], check=True)
        transcripts.append({"file": filename, "text": statement, "source": "local synthetic speech"})
    (OUT / "transcripts.json").write_text(json.dumps(transcripts, indent=2) + "\n")


if __name__ == "__main__":
    main()
