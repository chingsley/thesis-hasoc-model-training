from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Dict, List, Sequence

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from .calibration import temperature_for

logger = logging.getLogger(__name__)

LABELS = ["Normal", "Abuse", "Hate"]
ROUTED_LANGUAGES = ("igbo", "yoruba")
VALID_MODEL_SETS = ("original", "merged")
_MODEL_SET_ALIASES = {
    "original": "original",
    "v1": "original",
    "v1-original": "original",
    "merged": "merged",
    "v2": "merged",
    "v2-merged": "merged",
}


class ModelService:
    def __init__(
        self,
        model_path: str | None = None,
        hf_model_id: str | None = None,
        device: str = "auto",
        max_length: int = 256,
        batch_size: int = 16,
    ) -> None:
        source = hf_model_id or model_path
        if not source:
            raise ValueError("Model source is required.")

        self.model_id = source
        self.max_length = max_length
        self.batch_size = batch_size
        self.tokenizer = AutoTokenizer.from_pretrained(source)
        self.model = AutoModelForSequenceClassification.from_pretrained(source)
        self.model.eval()
        # Fast tokenizers are not safe for concurrent encode() from multiple threads
        # (dashboard fires parallel /explain calls per XAI method).
        self.tokenizer_lock = threading.RLock()

        if device == "auto":
            self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        else:
            self.device = torch.device(device)

        self.model.to(self.device)
        # Hub commit of the loaded weights (None for a local checkpoint).
        self.revision = getattr(self.model.config, "_commit_hash", None)
        self.temperature = temperature_for(self.model_id, self.revision)
        logger.info(
            "Loaded model %s (revision %s) on %s; temperature %.4f",
            self.model_id,
            self.revision,
            self.device,
            self.temperature,
        )

    def predict_batch(self, texts: Sequence[str]) -> List[Dict[str, object]]:
        """Label each text and return calibrated class probabilities.

        The logits are divided by the model's temperature (see calibration.py)
        before the softmax. The label is the same as without the correction.
        Explanations (explain_service) call the model directly and work on its
        unscaled output.
        """
        if not texts:
            return []

        outputs: List[Dict[str, object]] = []
        for start in range(0, len(texts), self.batch_size):
            chunk = list(texts[start : start + self.batch_size])
            with self.tokenizer_lock:
                encoded = self.tokenizer(
                    chunk,
                    padding=True,
                    truncation=True,
                    max_length=self.max_length,
                    return_tensors="pt",
                )
            encoded = {key: value.to(self.device) for key, value in encoded.items()}

            with torch.inference_mode():
                logits = self.model(**encoded).logits
                probabilities = torch.softmax(logits / self.temperature, dim=-1).cpu().numpy()

            for text, probs in zip(chunk, probabilities):
                label_id = int(np.argmax(probs))
                outputs.append(
                    {
                        "text": text,
                        "predicted_label": LABELS[label_id],
                        "probabilities": {
                            "normal": float(probs[0]),
                            "abuse": float(probs[1]),
                            "hate": float(probs[2]),
                        },
                    }
                )

        return outputs


# Chosen by a platform admin in Settings (see model_set_service); overrides
# HF_MODEL_SET for this process.
_runtime_model_set: str | None = None


def normalize_model_set(raw: str) -> str:
    """Map a model set name or alias (v1, v2-merged, ...) to original or merged."""
    mapped = _MODEL_SET_ALIASES.get(raw.strip().lower())
    if mapped is None:
        raise ValueError("Unknown model set {0!r} (expected original or merged)".format(raw))
    return mapped


def env_model_set() -> str | None:
    """The model family named by ``HF_MODEL_SET``: original, merged, or unset."""
    raw = os.getenv("HF_MODEL_SET", "").strip().lower()
    if not raw:
        return None
    mapped = _MODEL_SET_ALIASES.get(raw)
    if mapped is None:
        raise ValueError(
            "Unknown HF_MODEL_SET={0!r} (expected original or merged)".format(raw)
        )
    return mapped


def set_runtime_model_set(model_set: str | None) -> None:
    global _runtime_model_set
    _runtime_model_set = model_set


def effective_model_set() -> str | None:
    """Which published model family the backend serves: the Settings choice, else ``HF_MODEL_SET``."""
    return _runtime_model_set or env_model_set()


def env_for_key(stem: str, prefix: str) -> str | None:
    """Resolve ``STEM_PREFIX`` for the active model set (see ``env_for_key_in_set``)."""
    return env_for_key_in_set(effective_model_set(), stem, prefix)


def env_for_key_in_set(model_set: str | None, stem: str, prefix: str) -> str | None:
    """Resolve ``STEM_PREFIX`` with an optional model set suffix.

    Examples: ``HF_MODEL_ID_IGBO_ORIGINAL``, ``MODEL_PATH_YORUBA_MERGED``.

    For ``merged``, unsuffixed vars are ignored so the original Hub IDs cannot be
    loaded by accident. ``original`` (and unset) may fall back to the unsuffixed
    var used by the current ``.env``.
    """
    prefix = prefix.upper()
    if model_set:
        specific = os.getenv("{0}_{1}_{2}".format(stem, prefix, model_set.upper()), "").strip()
        if specific:
            return specific
        if model_set == "merged":
            return None
    return os.getenv("{0}_{1}".format(stem, prefix), "").strip() or None


def resolve_hf_model_id_for_key(prefix: str) -> str | None:
    """Hub repo ID for metrics/posts, following the active model set."""
    specific = env_for_key("HF_MODEL_ID", prefix)
    if specific:
        return specific
    if effective_model_set() == "merged":
        return None
    return os.getenv("HF_MODEL_ID", "").strip() or None


def resolve_checkpoint_path(model_path: str) -> str:
    path = Path(model_path).expanduser().resolve()
    if not (path / "config.json").exists():
        candidates = sorted(
            [child for child in path.iterdir() if child.is_dir()],
            key=lambda item: item.name,
            reverse=True,
        )
        for candidate in candidates:
            if (candidate / "config.json").exists():
                path = candidate
                break
    if not (path / "config.json").exists():
        raise FileNotFoundError(
            f"MODEL_PATH does not look like a HuggingFace checkpoint: {path}"
        )
    return str(path)


def resolve_model_source_for_key(prefix: str) -> tuple[str | None, str | None]:
    return resolve_model_source_in_set(effective_model_set(), prefix)


def resolve_model_source_in_set(
    model_set: str | None, prefix: str
) -> tuple[str | None, str | None]:
    hf_model_id = env_for_key_in_set(model_set, "HF_MODEL_ID", prefix)
    model_path = env_for_key_in_set(model_set, "MODEL_PATH", prefix)

    if hf_model_id:
        return None, hf_model_id

    if model_path:
        return resolve_checkpoint_path(model_path), None

    return None, None


def resolve_legacy_model_source() -> tuple[str | None, str | None]:
    hf_model_id = os.getenv("HF_MODEL_ID", "").strip() or None
    model_path = os.getenv("MODEL_PATH", "").strip() or None

    if hf_model_id:
        return None, hf_model_id

    if model_path:
        return resolve_checkpoint_path(model_path), None

    return None, None


def resolve_model_source() -> tuple[str | None, str | None]:
    """Backward-compatible single-model resolver."""
    for prefix in ("IGBO", "YORUBA"):
        source = resolve_model_source_for_key(prefix)
        if source != (None, None):
            return source
    return resolve_legacy_model_source()


def model_sources(model_set: str | None) -> Dict[str, str]:
    """Hub ID or checkpoint path per routing key that ``ModelRouter(model_set=...)`` loads.

    Empty when nothing is configured for the set. Raises ``FileNotFoundError``
    when a ``MODEL_PATH_*`` var points at something that is not a checkpoint.
    """
    sources: Dict[str, str] = {}
    for language in ROUTED_LANGUAGES:
        model_path, hf_model_id = resolve_model_source_in_set(model_set, language.upper())
        if model_path or hf_model_id:
            sources[language] = hf_model_id or model_path
    if not sources and model_set != "merged":
        legacy_path, legacy_hf = resolve_legacy_model_source()
        if legacy_path or legacy_hf:
            for language in ROUTED_LANGUAGES:
                sources[language] = legacy_hf or legacy_path
    joint_path, joint_hf = resolve_model_source_in_set(model_set, "JOINT")
    if joint_path or joint_hf:
        sources["joint"] = joint_hf or joint_path
    return sources


class ModelRouter:
    """Routes inference to per-language models with optional joint fallback."""

    def __init__(self, device: str = "auto", model_set: str | None = None) -> None:
        """``model_set`` defaults to the active family (see ``effective_model_set``)."""
        self.device = device
        self.model_set = model_set or effective_model_set()
        self._models: Dict[str, ModelService] = {}
        self._fallback: ModelService | None = None

        for language in ROUTED_LANGUAGES:
            model_path, hf_model_id = resolve_model_source_in_set(self.model_set, language.upper())
            if model_path or hf_model_id:
                self._models[language] = ModelService(
                    model_path=model_path,
                    hf_model_id=hf_model_id,
                    device=device,
                )

        # Legacy unsuffixed vars name the original models, so merged never uses them.
        if not self._models and self.model_set != "merged":
            legacy_path, legacy_hf = resolve_legacy_model_source()
            if legacy_path or legacy_hf:
                shared = ModelService(
                    model_path=legacy_path,
                    hf_model_id=legacy_hf,
                    device=device,
                )
                for language in ROUTED_LANGUAGES:
                    self._models[language] = shared

        joint_path, joint_hf = resolve_model_source_in_set(self.model_set, "JOINT")
        if joint_path or joint_hf:
            self._fallback = ModelService(
                model_path=joint_path,
                hf_model_id=joint_hf,
                device=device,
            )

        if not self._models and not self._fallback:
            if self.model_set == "merged":
                raise ValueError(
                    "HF_MODEL_SET=merged but no *_MERGED model sources are set. "
                    "Upload the retrained checkpoints to new Hub repos "
                    "(do not overwrite the original ones) and set "
                    "HF_MODEL_ID_IGBO_MERGED / HF_MODEL_ID_YORUBA_MERGED "
                    "(and optionally HF_MODEL_ID_JOINT_MERGED)."
                )
            raise ValueError(
                "Configure HF_MODEL_ID_IGBO / HF_MODEL_ID_YORUBA (or legacy HF_MODEL_ID), "
                "or HF_MODEL_ID_JOINT as fallback."
            )

        logger.info(
            "ModelRouter ready: model_set=%s languages=%s fallback=%s device=%s",
            self.model_set,
            {lang: svc.model_id for lang, svc in self._models.items()},
            self._fallback.model_id if self._fallback else None,
            self.inference_device,
        )

    def get(self, language: str) -> ModelService:
        lang = language.lower()
        if lang in self._models:
            return self._models[lang]
        if self._fallback is not None:
            logger.warning(
                "Using joint fallback for language=%s (no dedicated model configured)",
                lang,
            )
            return self._fallback
        raise KeyError(f"No model configured for language={language!r}")

    def resolve_model_id(self, language: str) -> str:
        return self.get(language).model_id

    def used_fallback(self, language: str) -> bool:
        lang = language.lower()
        return lang not in self._models and self._fallback is not None

    def model_map(self) -> Dict[str, str]:
        mapping = {lang: service.model_id for lang, service in self._models.items()}
        if self._fallback is not None:
            mapping["joint"] = self._fallback.model_id
        return mapping

    def temperature_map(self) -> Dict[str, float]:
        """Temperature applied per routing key; 1.0 means uncalibrated."""
        mapping = {lang: service.temperature for lang, service in self._models.items()}
        if self._fallback is not None:
            mapping["joint"] = self._fallback.temperature
        return mapping

    @property
    def inference_device(self) -> str:
        if self._models:
            return str(next(iter(self._models.values())).device)
        if self._fallback is not None:
            return str(self._fallback.device)
        return "unknown"
