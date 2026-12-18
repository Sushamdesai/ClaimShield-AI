"""Regenerate the checked-in visual prompt vectors with the pinned CLIP text encoder.

Run from backend: python -m scripts.build_visual_labels (requires tokenizers).
"""
import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

from app.vision import ASSETS, DAMAGE, SEVERITY
from app.weights import CLIP_REPO as MODEL, CLIP_REV as REVISION


def build():
    tokenizer = Tokenizer.from_file(hf_hub_download(MODEL, "tokenizer.json", revision=REVISION))
    weights = hf_hub_download(MODEL, "onnx/text_model_quantized.onnx", revision=REVISION)
    session = ort.InferenceSession(weights, providers=["CPUExecutionProvider"])
    groups = {}
    for key, prompts in (("damage", DAMAGE), ("severity", SEVERITY)):
        rows = []
        for prompt in prompts.values():
            tokens = np.array([tokenizer.encode(prompt).ids], dtype=np.int64)
            vector = session.run(["text_embeds"], {"input_ids": tokens})[0][0]
            rows.append(vector / np.linalg.norm(vector))
        groups[key] = np.stack(rows)
    np.savez_compressed(ASSETS / "visual_labels.npz", **groups)


if __name__ == "__main__":
    build()
