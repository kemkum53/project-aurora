#!/usr/bin/env bash
# Update the installed hub (Docker or service): install.sh --update. Settings, memory and devices stay.
exec "$(dirname "$0")/install.sh" --update "$@"
