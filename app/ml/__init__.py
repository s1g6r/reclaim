"""Model loading. Default = placeholder. Swap yours in with:

    export RECLAIM_MODEL="app.ml.my_model:MyModel"
"""
import importlib
import os

from .interface import CATEGORIES, COLOR_VOCAB, CONFIRM_THRESHOLD, ItemAnalysis, ReclaimModel  # noqa: F401

_model = None


def get_model() -> ReclaimModel:
    global _model
    if _model is None:
        spec = os.environ.get("RECLAIM_MODEL", "app.ml.placeholder:PlaceholderModel")
        module_name, class_name = spec.split(":")
        cls = getattr(importlib.import_module(module_name), class_name)
        _model = cls()
    return _model
