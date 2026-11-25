#!/usr/bin/env bash
# Kept for older notes: the Docker settings are written by install.sh now.
exec "$(dirname "$0")/install.sh" --docker --configure-only "$@"
