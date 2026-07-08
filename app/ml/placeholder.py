"""PLACEHOLDER MODEL — delete this file's registration once your model exists.

What's real vs. fake in here:

  REAL:  color extraction. Dominant-color clustering with Pillow is classical
         CV, not ML — you may well keep this in production and let your model
         handle category/OCR/embedding only.

  REAL:  the embedding *mechanism*. It's a hashed bag-of-words vector, which
         is crude but lives in a consistent text space, so search and visual
         matching genuinely work in the demo. Your model replaces this with
         CLIP-style image/text encoders in a shared space.

  FAKE:  category. Deterministic pseudo-prediction from the image hash, with
         deliberately low confidence so the UI shows the "confirm manually"
         state — exactly what a real low-confidence prediction looks like.

  FAKE:  ocr_name. Always returns "" (no OCR). Tier-1 name matching still
         works because volunteers can type the tag name at intake.
"""
import hashlib
import io
import re

from PIL import Image

from .interface import CATEGORIES, COLOR_VOCAB, ItemAnalysis, ReclaimModel

EMBED_DIM = 64

# Reference RGB anchors for mapping pixels to the controlled color vocabulary.
_COLOR_ANCHORS = {
    "black": (20, 20, 20), "white": (245, 245, 245), "gray": (128, 128, 128),
    "red": (200, 40, 40), "orange": (235, 120, 30), "yellow": (235, 205, 50),
    "green": (55, 140, 70), "blue": (50, 100, 200), "navy": (25, 35, 90),
    "purple": (120, 60, 160), "pink": (235, 130, 170), "brown": (115, 75, 45),
    "beige": (215, 195, 160),
}


def _nearest_color(rgb):
    r, g, b = rgb
    best, best_d = "gray", 10 ** 9
    for name, (ar, ag, ab) in _COLOR_ANCHORS.items():
        d = (r - ar) ** 2 + (g - ag) ** 2 + (b - ab) ** 2
        if d < best_d:
            best, best_d = name, d
    return best


def _tokenize(text):
    return [t for t in re.split(r"[^a-z0-9]+", text.lower()) if len(t) > 1]


def hashed_bow_embedding(text: str) -> list:
    """Hash each token into a signed slot of a fixed vector, then L2-normalize.
    Crude, but image-side and text-side use the same scheme => same space."""
    vec = [0.0] * EMBED_DIM
    for tok in _tokenize(text):
        h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
        idx, sign = h % EMBED_DIM, 1.0 if (h >> 8) % 2 == 0 else -1.0
        vec[idx] += sign
    norm = sum(v * v for v in vec) ** 0.5
    return [v / norm for v in vec] if norm else vec


class PlaceholderModel(ReclaimModel):
    def analyze_image(self, image_bytes: bytes) -> ItemAnalysis:
        # --- colors: real classical CV ---
        colors = []
        try:
            img = Image.open(io.BytesIO(image_bytes)).convert("RGB").resize((64, 64))
            quant = img.quantize(colors=5, method=Image.Quantize.FASTOCTREE).convert("RGB")
            counts = {}
            for rgb in quant.getdata():
                counts[rgb] = counts.get(rgb, 0) + 1
            seen = []
            for rgb, _ in sorted(counts.items(), key=lambda kv: -kv[1]):
                name = _nearest_color(rgb)
                if name not in seen:
                    seen.append(name)
                if len(seen) == 3:
                    break
            # Drop white if it's likely just the background mat and not the only color.
            colors = [c for c in seen if c != "white"] or seen
            colors = colors[:2]
        except Exception:
            colors = ["gray"]

        # --- category: FAKE — stable hash-based guess, low confidence on purpose ---
        h = int(hashlib.md5(image_bytes).hexdigest(), 16)
        category = CATEGORIES[h % (len(CATEGORIES) - 1)]  # skip "other"
        confidence = 0.35 + (h % 20) / 100.0              # 0.35–0.54: always "please confirm"

        embedding = hashed_bow_embedding(category + " " + " ".join(colors))
        return ItemAnalysis(
            category=category,
            category_confidence=round(confidence, 2),
            colors=colors,
            ocr_name="",
            embedding=embedding,
            is_placeholder=True,
        )

    def embed_text(self, query: str) -> list:
        return hashed_bow_embedding(query)


assert set(_COLOR_ANCHORS) <= set(COLOR_VOCAB)
