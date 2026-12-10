#!/usr/bin/env bash
# The fresh start for the logs (ADMIN_GUIDE.md section 14, REQ-DEV-OPS-007): deletes the guild's raids from before
# TOADS_SYNC_SINCE, everything the analyzer stored for them and the hub pages built from them. Members, claims, named
# characters, badges, grants, assignments, strategy docs, loot, recruitment, bank and reference raids stay.
#
#   sudo -iu toads /opt/toads/scripts/flush-logs.sh             # dry run: prints what would go, deletes nothing
#   sudo -iu toads /opt/toads/scripts/flush-logs.sh --confirm   # backup first, then delete
#
# Set TOADS_SYNC_SINCE=YYYY-MM-DD (the first raid day to keep) in services/worker/.env first: the script refuses
# without it, because the next sync would import the deleted raids straight back. A confirmed run takes a backup
# (scripts/backup.sh, label pre-flush-logs; scripts/restore.sh puts it back), stops the worker and the scheduler so
# no sync runs during the delete, deletes in one transaction, and starts both again with the new setting.
set -euo pipefail

usage() { echo "usage: $0 [--confirm]" >&2; }

main() {
	REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
	# shellcheck source=scripts/backup-lib.sh
	. "$REPO/scripts/backup-lib.sh"
	cd "$REPO"
	local confirm=""
	case "${1:-}" in
	"") ;;
	--confirm) confirm="--confirm" ;;
	*)
		usage
		exit 64
		;;
	esac
	[[ $# -le 1 ]] || { usage; exit 64; }

	local since
	since="$(sed -n 's/^TOADS_SYNC_SINCE=//p' services/worker/.env 2>/dev/null | tail -n 1)"
	if [[ ! "$since" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || [[ "$(date -u -d "$since" +%F 2>/dev/null)" != "$since" ]]; then
		echo "flush-logs: set TOADS_SYNC_SINCE=YYYY-MM-DD (the first raid day to keep) in services/worker/.env first" >&2
		exit 78
	fi

	if [[ -z "$confirm" ]]; then
		echo "flush-logs: dry run: guild raids before $since"
		compose run --rm --no-deps worker toads-worker flush-logs
		return
	fi

	# No deploy may start (and bring the worker or scheduler back) while the flush runs: the deploy's own lock.
	exec 9>"$REPO/.git/deploy.lock"
	flock -n 9 || { echo "flush-logs: a deploy is running; try again when it has finished" >&2; exit 75; }
	echo "flush-logs: taking a backup first"
	"$REPO/scripts/backup.sh" pre-flush-logs
	echo "flush-logs: stopping the worker and the scheduler"
	compose stop scheduler worker
	# Started again whatever happens below, recreated so they read TOADS_SYNC_SINCE.
	trap 'compose up -d --force-recreate worker scheduler' EXIT
	compose run --rm --no-deps worker toads-worker flush-logs --confirm
	echo "flush-logs: done; the scheduler rebuilds Logs, Me and the widgets from the raids left on its first turn"
}

main "$@"
