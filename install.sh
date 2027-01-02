#!/bin/sh
set -eu

name=agent-practice-builds
market=$name-local
id=$name@$market
hosts='claude codex grok agy'
selection=
dry=false
uninstall=false
positional=false

usage() {
	printf '%s\n' 'Usage: ./install.sh [--host auto|all|claude|codex|grok|agy|none|<csv>] [--dry-run] [--uninstall] [-h|--help]' \
		'Repeat --host to select multiple hosts. Default: auto (all detected hosts).' \
		'Use --host none to stage the plugin without registering it.'
}
invalid() {
	usage >&2
	exit 2
}
fail() {
	printf 'install.sh: %s\n' "$*" >&2
	exit 1
}

select_hosts() {
	case $1 in '' | ,* | *, | *,,*) invalid ;; esac
	spec=$1
	while :; do
		token=${spec%%,*}
		case $token in
		auto | all | none)
			[ -z "$selection" ] && [ "$spec" = "$token" ] || invalid
			selection=$token
			;;
		claude | codex | grok | agy)
			case " $selection " in
			' auto ' | ' none ' | ' all ') invalid ;;
			*" $token "*) ;;
			*) selection="${selection:+$selection }$token" ;;
			esac
			;;
		*) invalid ;;
		esac
		[ "$spec" != "$token" ] || break
		spec=${spec#*,}
	done
}

while [ "$#" -gt 0 ]; do
	case $1 in
	--host)
		[ "$#" -ge 2 ] || invalid
		! "$positional" || invalid
		select_hosts "$2"
		shift
		;;
	--host=*)
		! "$positional" || invalid
		select_hosts "${1#*=}"
		;;
	--dry-run) dry=true ;;
	--uninstall) uninstall=true ;;
	-h | --help)
		usage
		exit 0
		;;
	claude | codex | grok | agy)
		[ -z "$selection" ] || invalid
		positional=true
		printf 'Positional host is deprecated. Use --host %s.\n' "$1" >&2
		select_hosts "$1"
		;;
	*) invalid ;;
	esac
	shift
done

case ${selection:=auto} in
auto | all) requested=$hosts ;;
none) requested= ;;
*) requested=$selection ;;
esac
selected=
for host in $requested; do
	if command -v "$host" >/dev/null 2>&1; then
		selected="$selected $host"
	elif [ "$selection" = auto ]; then
		printf 'Skipping %s (missing from PATH).\n' "$host"
	else
		fail "Install the $host CLI and make it available on PATH."
	fi
done
[ -n "$selected" ] || [ "$selection" = none ] || fail 'No host CLI found. Use --host none to stage only.'

stage=${XDG_DATA_HOME:-$HOME/.local/share}/agent-practices/$name
version=$stage/versions/'<content-hash>'
if "$dry"; then
	"$uninstall" || printf 'Stage plugin and Antigravity bundle in %s\n' "$version"
	for host in $selected; do
		case $host in
		claude | codex)
			if "$uninstall"; then
				action=uninstall
				[ "$host" = claude ] || action=remove
				printf '%s plugin %s %s\n%s plugin marketplace remove %s\n' "$host" "$action" "$id" "$host" "$market"
			else
				action=install
				[ "$host" = claude ] || action=add
				printf '%s plugin marketplace add %s (or refresh existing registration)\n%s plugin %s %s\n' "$host" "$version" "$host" "$action" "$id"
				[ "$host" != codex ] || printf 'agent-ops trust-codex-hooks --plugin %s\n' "$id"
			fi
			;;
		grok)
			printf 'grok plugin uninstall --confirm --keep-data <matching entry> (if installed)\n'
			"$uninstall" || printf 'grok plugin install %s/plugin --trust\n' "$version"
			;;
		agy)
			if "$uninstall"; then
				printf 'agy plugin uninstall %s\n' "$name"
			else
				printf 'agy plugin validate --strict %s/agy\nagy plugin install %s/agy\n' "$version" "$version"
			fi
			;;
		esac
	done
	printf 'Install wait-for-cpu, build-queue, build-codegraph, clean-scratch, init-sidecar, audit-tests, test-roi, review-harness, audit-comments, verify-features, feature-drift, verification-receipt and check-live-links in %s\n' "${HOME}/.local/bin"
	exit 0
fi

snapshot_git() {
	env -i PATH="$PATH" HOME="$work" GIT_CONFIG_NOSYSTEM=1 git -C "$work" "$@"
}

publish() {
	root=$(CDPATH='' cd -P "$(dirname "$0")" && pwd -P)
	mkdir -p "$stage/versions"
	work=$(mktemp -d "$stage/versions/.stage.XXXXXXXX")
	mkdir -p "$work/.agents/plugins" "$work/.claude-plugin"
	cp "$root/.agents/plugins/marketplace.json" "$work/.agents/plugins/"
	cp "$root/.claude-plugin/marketplace.json" "$work/.claude-plugin/"
	cp -R "$root/plugin" "$work/plugin"
	find "$work/plugin" -name __pycache__ -type d -prune -exec rm -rf {} +
	cp -R "$work/plugin" "$work/agy"
	rm "$work/agy/hooks/hooks.json"
	# Git hashes names, contents and executable bits independent of checkout path and timestamps.
	snapshot_git init -q --template=
	snapshot_git add -f -- .agents .claude-plugin plugin agy
	hash=$(snapshot_git write-tree)
	rm -rf "$work/.git"
	version=$stage/versions/$hash
	printf '%s\n' "$hash" >"$work/BUILD"
	if [ -e "$version" ]; then
		[ -f "$version/BUILD" ] || fail "Incomplete staged version at $version"
	else
		mv "$work" "$version"
	fi
}

query() {
	json=$("$host" plugin "$@" --json) || fail "$host plugin $* --json failed"
}
filter() {
	printf '%s\n' "$json" | jq -er --arg id "$id" --arg market "$market" --arg name "$name" "$1"
}
trust_codex_hooks() {
	help=$(agent-ops trust-codex-hooks --help 2>&1) || help=
	case "$help" in
	*--plugin*) agent-ops trust-codex-hooks --plugin "$id" || fail 'Codex hook trust failed' ;;
	*) printf '%s\n' "warning: agent-ops trust-codex-hooks --plugin is unavailable; trust $id hooks in Codex by hand" >&2 ;;
	esac
}

# The dollar names in these filters are jq variables passed by filter().
# shellcheck disable=SC2016
marketplace_host() {
	case $host in
	claude)
		path_filter='[.[] | select(.name == $market) | .path][0] // ""'
		count_filter='[.[] | select(.id == $id and (.scope // "user") == "user")] | length'
		;;
	codex)
		path_filter='[.marketplaces[] | select(.name == $market) | .root][0] // ""'
		count_filter='[.installed[] | select(.pluginId == $id)] | length'
		;;
	esac
	query marketplace list
	path=$(filter "$path_filter") || fail "Invalid $host marketplace list"
	query list
	count=$(filter "$count_filter") || fail "Invalid $host plugin list"
	if "$uninstall" || [ "$path" != "$version" ]; then
		if [ "$count" -gt 0 ]; then
			case $host in
			claude) claude plugin uninstall --scope user --keep-data "$id" ;;
			codex) codex plugin remove "$id" ;;
			esac
			count=0
		fi
		if [ -n "$path" ]; then "$host" plugin marketplace remove "$market"; fi
		path=
	fi
	if ! "$uninstall"; then
		case $host in
		claude)
			if [ -z "$path" ]; then
				claude plugin marketplace add "$version" --scope user
			else
				claude plugin marketplace update "$market"
			fi
			if [ "$count" -eq 0 ]; then
				claude plugin install --scope user "$id"
			else
				claude plugin update --scope user "$id"
			fi
			;;
		codex)
			if [ -z "$path" ]; then codex plugin marketplace add "$version"; fi
			if [ "$count" -eq 0 ]; then codex plugin add "$id"; fi
			;;
		esac
	fi
	query list
	verify_count "$count_filter"
	if [ "$host" = codex ] && ! "$uninstall"; then trust_codex_hooks; fi
}

verify_count() {
	count=$(filter "$1") || fail "Invalid $host plugin list"
	[ "$count" = "$expected" ] || fail "Expected $expected $name entries in $host, found $count"
}

# shellcheck disable=SC2016
local_host() {
	count_filter='[.[] | select(.name == $name)] | length'
	query list
	count=$(filter "$count_filter") || fail "Invalid $host plugin list"
	case $host in
	grok)
		while [ "$count" -gt 0 ]; do
			# Grok removes a whole source repository when several plugins share it.
			safe=$(filter '[.[] | select(.name == $name) | .repo_key // empty] as $keys |
				[.[] | select(.name != $name and (.repo_key as $key | $keys | index($key)))] | length')
			[ "$safe" -eq 0 ] || fail "Grok lists another plugin in a $name repository"
			grok plugin uninstall --confirm --keep-data "$name"
			query list
			left=$(filter "$count_filter")
			[ "$left" -lt "$count" ] || fail 'Grok did not remove the selected entry'
			count=$left
		done
		if ! "$uninstall"; then grok plugin install "$version/plugin" --trust; fi
		;;
	agy)
		if "$uninstall"; then
			if [ "$count" -gt 0 ]; then agy plugin uninstall "$name"; fi
		else
			agy plugin validate --strict "$version/agy"
			agy plugin install "$version/agy"
		fi
		;;
	esac
	query list
	verify_count "$count_filter"
}

install_helpers() {
	root=$(CDPATH='' cd -P "$(dirname "$0")" && pwd -P)
	dest=${HOME}/.local/bin
	[ -f "$root/scripts/wait-for-cpu" ] || return 0
	set -- build-codegraph build_queue.py wait-for-cpu clean-scratch clean_scratch.py
	for helper; do
		[ -f "$root/scripts/$helper" ] || fail "Missing helper $helper"
	done
	command -v python3 >/dev/null || fail 'Missing python3'
	mkdir -p "$dest"
	# The commands import this package, so it goes in before any of them.
	sh "$root/scripts/install-helper-package" "$dest" || fail 'Cannot install the practice_builds package'
	for helper; do
		shift
		target=$dest/$helper
		if [ -L "$target" ]; then rm -f "$target" || fail "Cannot unlink $target"; fi
		[ ! -e "$target" ] || [ -f "$target" ] || fail "Helper destination is not a regular file: $target"
		cp "$root/scripts/$helper" "$target" || fail "Cannot copy $target"
		[ -f "$target" ] && [ ! -L "$target" ] || fail "Helper is not a regular copy: $target"
		set -- "$@" "$target"
	done
	if [ -f "$root/scripts/build-queue" ]; then
		cp "$root/scripts/build-queue" "$dest/build-queue"
		set -- "$@" "$dest/build-queue"
	fi
	if [ -f "$root/scripts/init-sidecar" ] && [ -f "$root/scripts/init_sidecar.py" ]; then
		cp "$root/scripts/init-sidecar" "$dest/init-sidecar"
		cp "$root/scripts/init_sidecar.py" "$dest/init_sidecar.py"
		set -- "$@" "$dest/init-sidecar" "$dest/init_sidecar.py"
	fi
	for helper in audit-tests audit_tests.py test-roi test_roi.py review-harness review_harness.py audit-comments audit_comments.py verify-features verify_features.py feature-drift feature_drift.py feature_drift_parse.py verification-receipt verification_receipt.py check-live-links check_live_links.py; do
		if [ -L "$dest/$helper" ]; then rm -f "$dest/$helper"; fi
		cp "$root/scripts/$helper" "$dest/$helper"
		set -- "$@" "$dest/$helper"
	done
	python3 -c 'import os, sys
for path in sys.argv[1:]:
    os.chmod(path, 0o755)' "$@"
	sh "$root/scripts/install-helper-package" --remove-dropped "$dest" || fail 'Cannot remove dropped helpers'
}

if "$uninstall" && [ -z "$selected" ]; then exit 0; fi
for tool in flock jq; do command -v "$tool" >/dev/null || fail "Missing $tool"; done
work=
cleanup() {
	status=$?
	if [ -n "$work" ]; then rm -rf -- "$work"; fi
	if [ "$status" -ne 0 ]; then exit 1; fi
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$stage"
exec 9>"$stage/.lock"
flock 9 || fail 'Could not lock staging directory'
expected=0
if ! "$uninstall"; then
	command -v git >/dev/null || fail 'Missing git'
	publish
	expected=1
fi
for host in $selected; do
	case $host in
	claude | codex) marketplace_host 9>&- ;;
	grok | agy) local_host 9>&- ;;
	esac
done
if ! "$uninstall"; then install_helpers; fi
