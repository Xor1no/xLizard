#!/usr/bin/env bash
set -euo pipefail

: "${GITHUB_ACTION_PATH:?GITHUB_ACTION_PATH is not set}"
python_bin="${INPUT_PYTHON:-python}"
export PYTHONPATH="$GITHUB_ACTION_PATH${PYTHONPATH:+:$PYTHONPATH}"

format="${INPUT_FORMAT:-sarif}"
output="${INPUT_OUTPUT:-}"
if [[ -z "$output" ]]; then
    case "$format" in
        sarif) output="xlizard.sarif" ;;
        checkstyle) output="xlizard-checkstyle.xml" ;;
        html) output="xlizard-report.html" ;;
        xml) output="xlizard-report.xml" ;;
        csv) output="xlizard-report.csv" ;;
    esac
fi

cmd=("$python_bin" -m xlizard
    -C "${INPUT_CCN:-20}"
    -a "${INPUT_ARGUMENTS:-3}"
    -L "${INPUT_LENGTH:-1000}"
    -i "${INPUT_IGNORE_WARNINGS:-0}")

case "$format" in
    sarif) cmd+=(--sarif) ;;
    checkstyle) cmd+=(--checkstyle) ;;
    xml) cmd+=(--xml) ;;
    csv) cmd+=(--csv) ;;
    html) cmd+=(--html --report-title "${INPUT_REPORT_TITLE:-xLizard Code Quality Report}") ;;
    text) ;;
    *)
        echo "xlizard action: unsupported format '$format'" >&2
        exit 2
        ;;
esac
if [[ "$format" != "text" ]]; then
    cmd+=(-o "$output")
fi
if [[ "${INPUT_STRICT:-false}" == "true" ]]; then
    cmd+=(--strict)
fi
if [[ -n "${INPUT_WHITELIST:-}" ]]; then
    cmd+=(-W "$INPUT_WHITELIST")
fi
if [[ -n "${INPUT_BASELINE:-}" ]]; then
    cmd+=(--baseline "$INPUT_BASELINE")
fi
if [[ -n "${INPUT_EXTRA_ARGS:-}" ]]; then
    read -r -a extra <<< "$INPUT_EXTRA_ARGS"
    cmd+=("${extra[@]}")
fi
read -r -a paths <<< "${INPUT_PATHS:-.}"
cmd+=("${paths[@]}")

exec "${cmd[@]}"
