"""Optional local Qwen inference. Run python -m backend.model to fetch the pinned weights."""

import hashlib
import json
import logging
from functools import lru_cache
from pathlib import Path
from threading import Lock
from urllib.request import urlopen

MODEL_NAME = "Qwen2.5-0.5B-Instruct Q4_K_M"
MODEL_PATH = (
    Path(__file__).resolve().parents[1]
    / ".models"
    / "qwen2.5-0.5b-instruct-q4_k_m.gguf"
)
URL = (
    "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/"
    + MODEL_PATH.name
)
SHA256 = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
mutex = Lock()
log = logging.getLogger(__name__)


def verified(path):
    if not path.is_file():
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == SHA256


def install():
    MODEL_PATH.parent.mkdir(exist_ok=True)
    if not verified(MODEL_PATH):
        partial = MODEL_PATH.with_suffix(".part")
        with urlopen(URL, timeout=120) as response, partial.open("wb") as out:
            while chunk := response.read(1024 * 1024):
                out.write(chunk)
        if not verified(partial):
            raise SystemExit("Model checksum mismatch. Discard the partial file.")
        partial.replace(MODEL_PATH)
    print(f"Verified {MODEL_NAME}")


@lru_cache(maxsize=1)
def load():
    if not verified(MODEL_PATH):
        return None
    try:
        from llama_cpp import Llama, LlamaGrammar

        return Llama(
            model_path=str(MODEL_PATH),
            n_ctx=1024,
            n_threads=1,
            n_threads_batch=1,
            n_batch=256,
            verbose=False,
            seed=42,
        ), LlamaGrammar
    except (ImportError, RuntimeError, OSError, ValueError):
        log.warning("Local language model unavailable. Using evidence retrieval.")
        return None


def choose(question, options, context):
    """Only allow a choice among backend-approved, context-relevant options."""
    if not mutex.acquire(timeout=1):
        return None
    try:
        loaded = load()
        if not loaded:
            return None
        model, grammar = loaded
        choices = "\n".join(f"{key}: {value}" for key, value in options.items())
        safe = question.replace("<", " ").replace(">", " ")[:320]
        prompt = (
            "<|im_start|>system\n"
            + context
            + " Reply with one label.\n"
            + choices
            + "<|im_end|>\n<|im_start|>user\n"
            + safe
            + "<|im_end|>\n<|im_start|>assistant\n"
        )
        constraint = grammar.from_string(
            "root ::= " + " | ".join(json.dumps(key) for key in options), verbose=False
        )
        model.reset()
        output = model(
            prompt, max_tokens=12, temperature=0, grammar=constraint, echo=False
        )
        label = output["choices"][0]["text"].strip()
        return label if label in options else None
    except (RuntimeError, ValueError, IndexError, OSError):
        return None
    finally:
        mutex.release()


if __name__ == "__main__":
    install()
