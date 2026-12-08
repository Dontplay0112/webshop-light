#!/usr/bin/env bash
set -eu

usage() {
    cat <<'EOF'
Usage: ./webshop.sh <command> [options]

  install   Install the Python environment from uv.lock. Accepts --python and --extra.
  setup     Install dependencies and prepare the data, search index, and reward model.
            Use --size all for the full catalog or --download to fetch missing data.
  text      Shop in the terminal. Enter search[...] or click[...], or type quit to exit.
  web       Start the Flask website. Open http://127.0.0.1:3000/fixed_0 for task 0.

Run ./webshop.sh <command> --help to see the options for that command.
EOF
}

case "${1:-help}" in
    help|-h|--help) usage; exit 0 ;;
    install) subcommand=install ;;
    setup|prepare) subcommand=prepare ;;
    text) subcommand=text ;;
    web|serve) subcommand=serve ;;
    *) usage >&2; exit 2 ;;
esac
shift

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if ! command -v uv >/dev/null; then
    echo "Install uv and add it to PATH before running this command." >&2
    exit 127
fi
if [[ $subcommand == install ]]; then
    exec uv sync --locked --project "$project_dir" "$@"
fi

uv_args=(run --locked --project "$project_dir")
if [[ $subcommand == prepare ]]; then
    for arg in "$@"; do
        if [[ $arg == --download ]]; then
            uv_args+=(--extra download)
            break
        fi
    done
fi
exec uv "${uv_args[@]}" webshop "$subcommand" "$@"
