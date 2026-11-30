#!/bin/sh
set -eu

usage() {
	printf '%s\n' 'Usage: sh install.sh {claude|codex|grok|agy}'
}

case "$#:${1-}" in
1:--help | 1:-h)
	usage
	exit 0
	;;
1:claude | 1:codex | 1:grok | 1:agy) ;;
*)
	usage >&2
	exit 2
	;;
esac

if ! command -v "$1" >/dev/null 2>&1; then
	printf 'Install the %s CLI and make it available on PATH.\n' "$1" >&2
	exit 127
fi

root=$(CDPATH='' cd -P "$(dirname "$0")" && pwd -P)
case "$1" in
claude) exec claude plugin install agent-practice-builds --marketplace "$root" ;;
codex)
	codex plugin marketplace add "$root"
	exec codex plugin add agent-practice-builds@agent-practice-builds-local
	;;
grok) exec grok plugin install "$root/plugin" --trust ;;
agy) exec agy plugin install "$root/plugin" ;;
esac
