"""CPU-only, zero-shot visual inspection with an immutable CLIP model revision."""
from functools import lru_cache
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps

from app.weights import clip_weights

ASSETS = Path(__file__).parent / "assets"
# One prompt per candidate. These are the inputs to the shipped text embeddings.
DAMAGE = {
    "scratch": "a close-up photograph of long paint scratches on a car panel",
    "dent": "a photograph of a dented vehicle door or fender",
    "broken bumper": "a photograph of a cracked torn bumper on a damaged car",
    "windshield damage": "a close-up photograph of a broken cracked vehicle windshield",
    "side impact": "a photograph of a car with side impact collision damage",
    "rear impact": "a photograph of a car with rear end collision damage",
    "property water damage": "an insurance evidence photograph of water damage inside a house",
    "property fire damage": "an insurance evidence photograph of a burned house with fire damage",
    "property storm damage": "a photograph of hail or wind damage on a house roof",
    "no visible damage": "a photograph of an intact vehicle or house with no visible damage",
    "unrelated or unclear": "a screenshot or illustration or unrelated object instead of a damage photograph",
}
SEVERITY = {
    "minor": "an insurance photograph showing slight cosmetic damage and minor scratches",
    "moderate": "an insurance photograph showing a localized broken component requiring repairs",
    "severe": "an insurance photograph showing extensive major structural destruction after an accident or disaster",
}


@lru_cache(maxsize=1)
def encoder():
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    path = clip_weights()
    return ort.InferenceSession(path, sess_options=options, providers=["CPUExecutionProvider"])


def _rank(vector: np.ndarray, labels: dict, candidates: np.ndarray):
    similarities = np.dot(candidates, vector) * 100
    relative = np.exp(similarities - np.max(similarities))
    probabilities = relative / relative.sum()
    index = int(np.argmax(probabilities))
    return list(labels)[index], float(probabilities[index])


def inspect_image(image: Image.Image) -> dict:
    crop = ImageOps.fit(image.convert("RGB"), (224, 224), method=Image.Resampling.BICUBIC)
    pixels = np.asarray(crop, dtype=np.float32) / 255
    pixels = (pixels - [0.48145466, 0.4578275, 0.40821073]) / [0.26862954, 0.26130258, 0.27577711]
    tensor = pixels.transpose(2, 0, 1)[None].astype(np.float32)
    vector = encoder().run(["image_embeds"], {"pixel_values": tensor})[0][0]
    vector /= max(float(np.linalg.norm(vector)), 1e-10)
    with np.load(ASSETS / "visual_labels.npz", allow_pickle=False) as weights:
        damage, support = _rank(vector, DAMAGE, weights["damage"])
        severity, agreement = _rank(vector, SEVERITY, weights["severity"])
    uncertain = damage in {"unrelated or unclear", "no visible damage"} or support < 0.45
    if uncertain or agreement < 0.60:
        severity = "undetermined"
    return {
        "summary": f"Closest visual category: {damage}.",
        "severity": severity,
        "observations": [
            f"CLIP compared the central image crop against {len(DAMAGE)} prompts; relative support for '{damage}' was {support:.0%}.",
            "Confirm the location and extent of damage from the original image before authorizing payment.",
        ],
        "confidence": round(min(0.39 if uncertain else 0.69, support), 2),
    }
