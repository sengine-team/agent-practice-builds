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

trust_codex_hooks() {
	help=$(agent-ops trust-codex-hooks --help 2>&1) || help=
	case "$help" in
	*--plugin*) agent-ops trust-codex-hooks --plugin "$1" ;;
	*) printf '%s\n' "warning: agent-ops trust-codex-hooks --plugin is unavailable; trust $1 hooks in Codex by hand" >&2 ;;
	esac
}

root=$(CDPATH='' cd -P "$(dirname "$0")" && pwd -P)
case "$1" in
claude) exec claude plugin install agent-practice-builds --marketplace "$root" ;;
codex)
	codex plugin marketplace add "$root"
	codex plugin add agent-practice-builds@agent-practice-builds-local
	trust_codex_hooks agent-practice-builds@agent-practice-builds-local
	;;
grok) exec grok plugin install "$root/plugin" --trust ;;
agy) exec agy plugin install "$root/plugin" ;;
esac
