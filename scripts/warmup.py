"""Warm up the local LLM: load the model into RAM and prime Ollama's prompt cache.

Makes ONE real classification call with the app's own system prompt and intent catalog, so the
first live request doesn't pay the model-load and long-prompt cost. Exit code 0 = ready.

Usage: python scripts/warmup.py [--timeout 300]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import load_settings  # noqa: E402
from app.handlers import HANDLERS  # noqa: E402
from app.registry import Registry  # noqa: E402
from app.understanding.llm import LLMError, OllamaClient  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=300, help="seconds to allow for the cold call (model load)")
    args = parser.parse_args(argv)
    settings = load_settings()
    cfg = settings.config
    client = OllamaClient(
        settings.ollama_base_url,
        settings.ollama_model,
        timeout_s=args.timeout,
        classify_max_tokens=cfg.llm.classify_max_tokens,
        temperature=cfg.llm.temperature,
        keep_alive=cfg.llm.keep_alive,
    )
    ok, detail = client.health()
    if not ok:
        print(f"NOT READY: {detail}")
        return 1
    registry = Registry.load(settings.path(cfg.app.registry_path), known_handlers=set(HANDLERS))
    t = time.perf_counter()
    try:
        result = client.classify("set something up with the team about the launch", None, registry.all())
    except LLMError as exc:
        print(f"WARM-UP FAILED after {time.perf_counter() - t:.1f}s: {exc}")
        return 1
    secs = time.perf_counter() - t
    names = ", ".join(i.name for i in result.intents) or "none"
    print(f"READY: {settings.ollama_model} answered in {secs:.1f}s (cold call; predicted: {names}).")
    if secs > cfg.llm.timeout_s:
        print(
            f"NOTE: the cold call took longer than llm.timeout_s={cfg.llm.timeout_s:g}s. Warm calls are faster; "
            "if live requests still time out they fall back to embeddings + review."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
