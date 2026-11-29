#!/bin/bash
# ── Shorts Pipeline Runner ────────────────────────────────────────────────────
# MODES:
#   ./run_daily.sh           → daemon mode (keeps running 24/7, fires all batches on schedule)
#   ./run_daily.sh --once    → run all 4 batches right now then exit (testing / catch-up)
#   ./run_daily.sh --now     → run batch0 (morning) only
#   ./run_daily.sh --batch1  → run batch1 (lunch) only
#   ./run_daily.sh --batch2  → run batch2 (post-work) only
#   ./run_daily.sh --batch3  → run batch3 (night) only
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$REPO_DIR"

# Activate virtualenv if present
if [ -f "venv/bin/activate" ]; then
    source venv/bin/activate
elif [ -f ".venv/bin/activate" ]; then
    source .venv/bin/activate
fi

# Read shorts_per_day from config.yaml (default 2 if not found)
SPD=$(python3 -c "import yaml; c=yaml.safe_load(open('config.yaml')); print(c.get('shorts_per_day',2))" 2>/dev/null || echo 2)

echo "🚀 Shorts pipeline starting from $REPO_DIR"
echo "   Python: $(python --version)"
echo "   shorts_per_day: $SPD"
echo "   Mode: ${1:-daemon}"

if [ "${1:-}" = "--once" ]; then
    # Run ALL configured batches right now (useful when daemon was down and you need to catch up)
    echo "▶ [batch0] Morning batch..."
    python -m pipeline.main --now
    if [ "$SPD" -ge 2 ]; then
        echo "▶ [batch1] Lunch batch..."
        python -m pipeline.main --batch1
    fi
    if [ "$SPD" -ge 3 ]; then
        echo "▶ [batch2] Post-work batch..."
        python -m pipeline.main --batch2
    fi
    if [ "$SPD" -ge 4 ]; then
        echo "▶ [batch3] Night batch..."
        python -m pipeline.main --batch3
    fi
    echo "▶ Pumping IG queue..."
    python -m pipeline.main --ig
    echo "✅ All $SPD batches complete."
elif [ "${1:-}" = "--now" ]; then
    # batch0 only
    echo "▶ Running batch0 (morning)..."
    python -m pipeline.main --now
    python -m pipeline.main --ig
    echo "✅ Batch0 complete."
elif [ "${1:-}" = "--batch1" ]; then
    echo "▶ Running batch1 (lunch)..."
    python -m pipeline.main --batch1
    python -m pipeline.main --ig
elif [ "${1:-}" = "--batch2" ]; then
    echo "▶ Running batch2 (post-work)..."
    python -m pipeline.main --batch2
    python -m pipeline.main --ig
elif [ "${1:-}" = "--batch3" ]; then
    echo "▶ Running batch3 (night)..."
    python -m pipeline.main --batch3
    python -m pipeline.main --ig
else
    # Daemon mode: scheduler handles all batches + IG pump every 15 min
    echo "▶ Starting daemon (Ctrl+C to stop)..."
    exec python -m pipeline.main
fi
