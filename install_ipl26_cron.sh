#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="${PYTHON_BIN:-$(command -v python3)}"
SCRIPT_PATH="$SCRIPT_DIR/ipl_2026_scraper.py"
LOG_DIR="$SCRIPT_DIR/logs"
LOG_PATH="$LOG_DIR/scraper_cron.log"
CRON_TAG="# IPL26_DAILY_SCRAPER"

# Ensure logs directory exists
mkdir -p "$LOG_DIR"

CRON_LINE="0 2 * * * cd \"$SCRIPT_DIR\" && \"$PYTHON_BIN\" \"$SCRIPT_PATH\" >> \"$LOG_PATH\" 2>&1 $CRON_TAG"

CURRENT_CRON="$(crontab -l 2>/dev/null || true)"
FILTERED_CRON="$(printf '%s\n' "$CURRENT_CRON" | grep -v 'IPL26_DAILY_SCRAPER' || true)"

{
    printf '%s\n' "$FILTERED_CRON"
    printf '%s\n' "$CRON_LINE"
} | sed '/^[[:space:]]*$/d' | crontab -

printf 'Installed cron entry:\n%s\n' "$CRON_LINE"
printf 'Logs will be written to: %s\n' "$LOG_PATH"
