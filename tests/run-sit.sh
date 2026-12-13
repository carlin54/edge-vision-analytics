#!/usr/bin/env bash
# System integration test runner.
#   ./tests/run-sit.sh                      all tiers
#   ./tests/run-sit.sh --tier e2e           one tier: integration | e2e | visual | a11y | perf
#   ./tests/run-sit.sh --tier docs          regenerate docs/images/manual (README screenshots)
#   ./tests/run-sit.sh --keep               leave the stack running afterwards
#   ./tests/run-sit.sh --tier visual -- --update-baselines   extra args go to pytest
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
COMPOSE=(docker compose -f docker-compose.test.yml -p eva-sit)
TIER=all
KEEP=false
PYTEST_ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --tier) TIER="$2"; shift 2 ;;
    --keep) KEEP=true; shift ;;
    --) shift; PYTEST_ARGS=("$@"); break ;;
    *) echo "unknown arg $1"; exit 2 ;;
  esac
done

case "$TIER" in
  all) TIERS=(integration e2e visual a11y perf) ;;
  integration|e2e|visual|a11y|perf|docs) TIERS=("$TIER") ;;
  *) echo "Unknown tier: $TIER (integration, e2e, visual, a11y, perf, docs, all)"; exit 2 ;;
esac

mkdir -p test-results
cleanup() {
  if [[ "$KEEP" == false ]]; then
    "${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

if [[ "${SKIP_BUILD:-0}" != 1 ]]; then
  echo "=== Building images ==="
  "${COMPOSE[@]}" build
fi

echo "=== Starting stack ==="
"${COMPOSE[@]}" up -d --wait postgres rabbitmq redis django django-worker frontend

STATUS=0
for t in "${TIERS[@]}"; do
  echo "=== Tier: $t ==="
  if [[ "$t" == docs ]]; then
    # Regenerates the README manual screenshots into docs/images/manual.
    "${COMPOSE[@]}" run --rm -v "$ROOT/docs/images:/docs-images" runner python capture_screenshots.py || STATUS=1
    continue
  fi
  "${COMPOSE[@]}" run --rm runner pytest "$t" -v --tb=short -p no:cacheprovider \
    --junitxml="/results/$t.xml" --html="/results/$t.html" --self-contained-html \
    "${PYTEST_ARGS[@]}" || STATUS=1
done

if [[ $STATUS -ne 0 ]]; then
  echo "=== Logs (failure) ==="
  "${COMPOSE[@]}" logs --tail=80 django django-worker frontend > test-results/stack.log 2>&1 || true
  echo "Stack logs: test-results/stack.log"
fi
echo "Reports: test-results/"
exit $STATUS
