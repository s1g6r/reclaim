"""THE MODEL CONTRACT — this is the file that defines what YOUR model plugs into.
================================================================================

The rest of the app never imports your model directly. It only calls the two
methods below through `app.ml.get_model()`. To swap in your trained model:

  1. Create `app/ml/my_model.py` with a class implementing ReclaimModel.
  2. Set the env var  RECLAIM_MODEL=app.ml.my_model:MyModel  (module:Class).
  3. Restart the server. Nothing else in the app changes.

Everything the app knows about an item — category, colors, name-tag text, and
the search embedding — flows through this interface, so your model can be a
single multi-head network or a pipeline of smaller ones; the app doesn't care.

Contract details
----------------
analyze_image(image_bytes) -> ItemAnalysis
    Called once at intake, when a volunteer photographs an item.
    - category: one of CATEGORIES (the intake UI shows this list; add classes
      here and the UI picks them up automatically).
    - category_confidence: 0..1. Below CONFIRM_THRESHOLD the UI forces the
      volunteer to confirm rather than one-tap accept.
    - colors: 1-3 names from COLOR_VOCAB, most dominant first.
    - ocr_name: text found on a name tag, or "" if none. PRIVATE FIELD — the
      app never displays it publicly, it is only used for Tier-1 matching.
    - embedding: fixed-length float vector for semantic search. Any dimension
      is fine as long as embed_text() produces vectors in the SAME space
      (e.g. CLIP image encoder here, CLIP text encoder below).
    - is_placeholder: leave False in your implementation. The stub sets True
      so the UI can show a "placeholder model" banner.

embed_text(query) -> list[float]
    Called when a parent searches ("blue water bottle") or files a missing
    report. Must live in the same vector space as analyze_image embeddings.

Keep both methods synchronous and CPU-safe; the API calls them in a worker
thread. Target < 1.5 s per image on your serving hardware — intake speed is
the whole product.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

# The label set for the classifier you are training. Edit freely — the intake
# UI and seed data read from this list.
CATEGORIES = [
    "hoodie / sweatshirt",
    "jacket / coat",
    "t-shirt / top",
    "water bottle",
    "backpack / bag",
    "lunchbox",
    "hat / beanie",
    "glasses",
    "shoes",
    "gloves / scarf",
    "book / binder",
    "other",
]

# Controlled color vocabulary. Map your extractor's RGB clusters to these.
COLOR_VOCAB = [
    "black", "white", "gray", "red", "orange", "yellow", "green",
    "blue", "navy", "purple", "pink", "brown", "beige", "multicolor",
]

# Below this classifier confidence, intake UI requires explicit confirmation.
CONFIRM_THRESHOLD = 0.75


@dataclass
class ItemAnalysis:
    category: str
    category_confidence: float
    colors: list = field(default_factory=list)
    ocr_name: str = ""
    embedding: list = field(default_factory=list)
    is_placeholder: bool = False


class ReclaimModel(ABC):
    """Implement this with your trained model. See module docstring."""

    @abstractmethod
    def analyze_image(self, image_bytes: bytes) -> ItemAnalysis: ...

    @abstractmethod
    def embed_text(self, query: str) -> list: ...
