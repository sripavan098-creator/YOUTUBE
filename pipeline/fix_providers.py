import os
from pathlib import Path

# Read .env to see what keys are configured
env_path = Path(".env")
if not env_path.exists():
    print("ERROR: .env not found")
    exit(1)

env_content = env_path.read_text()

# Check what's configured
has_nvidia = "NVIDIA_API_KEY" in env_content
has_openrouter = "OPENROUTER_API_KEY" in env_content

print(f"NVIDIA key: {'✓ configured' if has_nvidia else '✗ missing'}")
print(f"OpenRouter key: {'✓ configured' if has_openrouter else '✗ missing'}")

if not has_nvidia:
    print("\nAdd to .env:")
    print("NVIDIA_API_KEY=your_key_here")
    print("NVIDIA_MODEL=meta/llama-3.3-70b-instruct")  # Current working model

if not has_openrouter:
    print("\nAdd to .env:")
    print("OPENROUTER_API_KEY=your_key_here")
    print("OPENROUTER_MODEL=anthropic/claude-sonnet-4-6")  # Good for scripts

# Patch scripts.py to ensure providers are in the right order
scripts_path = Path("pipeline/scripts.py")
content = scripts_path.read_text()

# Make sure the provider cascade includes all available providers
if "_providers()" not in content:
    print("\nERROR: Could not find _providers() function in scripts.py")
    exit(1)

print("\n✓ Provider system found in scripts.py")
print("\nNext steps:")
print("1. Verify your keys are in .env (run: grep -E 'NVIDIA|OPENROUTER' .env)")
print("2. For NVIDIA, use a current model like: meta/llama-3.3-70b-instruct")
print("3. For OpenRouter, use: anthropic/claude-sonnet-4-6 or openai/gpt-4o")
print("4. Test with: python -m pipeline.main --now --only te")
