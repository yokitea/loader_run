#!/bin/sh
# LoaderFlow Studio Flatpak launcher.
# Mirrors the runtime env declared in the manifest finish-args so the same values apply
# whether the app is launched from the menu or from a shell.
set -eu

export LOADERFLOW_ROOT="${LOADERFLOW_ROOT:-/app/share/loaderflow}"
export LOADERFLOW_PYTHON="${LOADERFLOW_PYTHON:-/app/share/loaderflow/venv/bin/python3}"
export LOADERFLOW_EDITION="${LOADERFLOW_EDITION:-STUDIO}"

exec /app/bin/loaderflow-studio "$@"
