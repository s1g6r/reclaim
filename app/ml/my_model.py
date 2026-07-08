"""YOUR MODEL GOES HERE.
================================================================================

This is a skeleton. The method bodies are empty on purpose — fill them in as you
build each piece. Until then, keep using the placeholder (don't set RECLAIM_MODEL).

To activate this file once you've filled it in:
    export RECLAIM_MODEL="app.ml.my_model:MyModel"
    uvicorn app.main:app --reload

The app calls exactly two methods (analyze_image, embed_text). Everything below
that is your internal structure — split it however you like; the private helpers
here are just a suggested breakdown of the four sub-tasks.

Build order that lets you test incrementally:
    1. classify_category   ← your trained classifier (the real project)
    2. extract_colors      ← copy from placeholder.py, it already works
    3. embed_image / embed_text  ← load CLIP, return its vectors
    4. read_name_tag       ← OCR, add last

At each step you can run the app: anything you haven't filled in yet can just
return the placeholder's value so intake still works while you iterate.
"""
from .interface import (
    CATEGORIES,
    COLOR_VOCAB,
    ItemAnalysis,
    ReclaimModel,
)

# Suggested: reuse the placeholder's real color + embedding code while you build
# the parts that need training, then delete these imports as you replace them.
# from .placeholder import PlaceholderModel


class MyModel(ReclaimModel):
    def __init__(self):
        """Load weights ONCE here (called at server startup, not per request).

        e.g.
            self.classifier = load_your_classifier("weights/category.pt")
            self.clip = load_clip("ViT-B-32")
            self.ocr = PaddleOCR(lang="en")
        """
        # TODO: load your models/weights
        pass

    # ---- the two methods the app actually calls -------------------------------

    def analyze_image(self, image_bytes: bytes) -> ItemAnalysis:
        """Run the full intake pipeline on one photo. Called at /intake/analyze."""
        category, confidence = self.classify_category(image_bytes)
        colors = self.extract_colors(image_bytes)
        ocr_name = self.read_name_tag(image_bytes)
        embedding = self.embed_image(image_bytes)
        return ItemAnalysis(
            category=category,
            category_confidence=confidence,
            colors=colors,
            ocr_name=ocr_name,
            embedding=embedding,
            is_placeholder=False,  # leave False so the "placeholder" banner disappears
        )

    def embed_text(self, query: str) -> list:
        """Embed a parent's search text / report. MUST share the vector space
        with embed_image() (e.g. both from CLIP). Called on search + report."""
        # TODO: return self.clip.encode_text(query).tolist()
        raise NotImplementedError

    # ---- internal sub-pipeline (split however you like) -----------------------

    def classify_category(self, image_bytes: bytes) -> tuple[str, float]:
        """Your trained classifier. Return (category, confidence 0..1).
        category MUST be one of interface.CATEGORIES."""
        # TODO: run classifier, map argmax -> CATEGORIES[i], return (label, prob)
        raise NotImplementedError

    def extract_colors(self, image_bytes: bytes) -> list:
        """1-3 names from interface.COLOR_VOCAB, most dominant first.
        The placeholder's version already works — copy it."""
        # TODO: k-means on item pixels -> nearest color-vocab name
        raise NotImplementedError

    def read_name_tag(self, image_bytes: bytes) -> str:
        """OCR any name written on a tag, else "". PRIVATE — never shown publicly.
        Return "" if no OCR yet; name matching degrades gracefully to typed input."""
        # TODO: run OCR, clean up, return best-guess name or ""
        return ""

    def embed_image(self, image_bytes: bytes) -> list:
        """Vector for semantic search. Same space as embed_text()."""
        # TODO: return self.clip.encode_image(img).tolist()
        raise NotImplementedError


# Sanity check you can run standalone: python -m app.ml.my_model
if __name__ == "__main__":
    print("CATEGORIES:", CATEGORIES)
    print("COLOR_VOCAB:", COLOR_VOCAB)
    print("Fill in the TODOs, then: export RECLAIM_MODEL=app.ml.my_model:MyModel")