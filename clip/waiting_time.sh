#!/usr/bin/env bash

# Show the estimated wait time, in hours, for the next pending jobs.

MAX_JOBS=10
MAX_NAME=30

if ! command -v squeue >/dev/null 2>&1; then
    echo "squeue not found" >&2
    exit 1
fi

mapfile -t jobs < <(
    squeue --me -t PD --start -h -o "%i|%S|%j" |
    sort -t'|' -k2,2 |
    head -n "$MAX_JOBS"
)

if [ ${#jobs[@]} -eq 0 ]; then
    echo "No pending jobs."
    exit 0
fi

printf '%-10s %9s  %-19s  %s\n' "JOBID" "WAIT (h)" "START" "NAME"

now=$(date +%s)
for job in "${jobs[@]}"; do
    IFS='|' read -r jobid start name <<< "$job"

    case "$start" in
        N/A|Unknown|None|"")
            wait="N/A"
            ;;
        *)
            if start_epoch=$(date -d "$start" +%s 2>/dev/null); then
                wait=$(awk -v start="$start_epoch" -v now="$now" '
                    BEGIN {
                        seconds = start - now
                        if (seconds < 0) seconds = 0
                        printf "%.1f", seconds / 3600
                    }')
            else
                wait="N/A"
            fi
            ;;
    esac

    if [ "${#name}" -gt "$MAX_NAME" ]; then
        name="${name:0:$((MAX_NAME - 3))}..."
    fi

    printf '%-10s %9s  %-19s  %s\n' "$jobid" "$wait" "$start" "$name"
done
