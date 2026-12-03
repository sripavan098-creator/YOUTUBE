"""Show which providers are actually reachable, without printing any key.

Run: python -m pipeline.keys_check [--live]

Without --live it only reports which keys are present and the provider order the
script path will try. With --live it makes one tiny request per provider so you
can see which ones answer and which error.
"""

from __future__ import annotations

import argparse
import os
import sys

import yaml
from dotenv import load_dotenv

from pipeline import scripts
from pipeline.api_resilience import active_providers

ROOT = scripts.ROOT
CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))

KEYS = [
    ("GROQ_API_KEY", "Groq (primary)"),
    ("GROQ_API_KEY_2", "Groq (backup)"),
    ("GEMINI_API_KEY", "Gemini (primary)"),
    ("GEMINI_API_KEY_2", "Gemini (backup)"),
    ("CEREBRAS_API_KEY", "Cerebras"),
    ("NVIDIA_API_KEY", "NVIDIA NIM"),
    ("OPENROUTER_API_KEY", "OpenRouter"),
    ("TOGETHER_API_KEY", "Together"),
    ("UNSPLASH_ACCESS_KEY", "Unsplash (visuals)"),
    ("PEXELS_API_KEY", "Pexels (visuals)"),
    ("PIXABAY_API_KEY", "Pixabay (thumbnail only)"),
]


def _mask(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    return f"{value[:4]}…{value[-4:]} ({len(value)} chars)"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true",
                    help="make one small request per provider")
    args = ap.parse_args(argv)

    load_dotenv(ROOT / ".env")

    print("Keys (" + str(ROOT / ".env") + ")\n")
    for env_name, label in KEYS:
        raw = os.getenv(env_name, "")
        state = _mask(raw) if raw.strip() else "— not set"
        print(f"  {label:22} {env_name:20} {state}")

    print("\nProvider order the script path will try:")
    imported = {name for name, _ in active_providers()}
    for index, (name, fn, model) in enumerate(scripts._providers(CFG), 1):
        live = "ready" if name in imported else "keys missing"
        print(f"  {index}. {name:12} model={model:24} {live}")

    if not args.live:
        print("\nAdd --live to make one real request per provider.")
        return 0

    print("\nLive probe (one short request each):")
    prompt = "Reply with the single word OK."
    for name, fn, model in scripts._providers(CFG):
        if name not in imported:
            continue
        try:
            out = fn("You are a test.", prompt, model, 0.0)
            print(f"  ✅ {name:12} {str(out)[:60]!r}")
        except Exception as exc:  # noqa: BLE001 - report, never raise
            print(f"  ❌ {name:12} {type(exc).__name__}: {str(exc)[:120]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
