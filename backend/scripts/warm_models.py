"""Download, SHA-256 verify, and load all default CPU models before an offline presentation."""
from app.media import whisper_model
from app import semantic
from app.vision import encoder

if __name__ == "__main__":
    encoder()
    print("CLIP image encoder ready", flush=True)
    whisper_model()
    print("Whisper speech model ready", flush=True)
    semantic.encoder()
    print("MiniLM retrieval encoder ready", flush=True)
