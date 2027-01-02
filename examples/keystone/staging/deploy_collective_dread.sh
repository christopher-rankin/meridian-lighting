#!/usr/bin/env bash
# Run on Keystone; GitHub API only. No hardware writes during candidate preparation.
set -Eeuo pipefail
umask 077
[[ "$(hostname -s)" == keystone ]] || { echo "Not Keystone"; exit 1; }
RUN="$HOME/Services/meridian-lighting"
SERVICE=meridian-lighting.service
BASE=342d891a431c5624559b284193ce2735e8f128ca
REPO=christopher-rankin/meridian-lighting
PREFIX=examples/keystone/staging
PY="$RUN/.venv/bin/python"
action=${1:-}
arg=${2:-}

wait_online() {
    local out
    for ((i=0;i<30;i++)); do
        if out=$(timeout 5 "$PY" "$RUN/src/engine.py" status 2>/dev/null) &&
            grep -Eq '"status"[[:space:]]*:[[:space:]]*"online"' <<< "$out"; then
            printf '%s\n' "$out"; return 0
        fi
        sleep 2
    done
    journalctl -u "$SERVICE" -n 30 --no-pager >&2
    return 1
}
rollback() {
    local backup=$1
    [[ -d "$backup/runtime" && -f "$backup/candidate/config/engine.original.json" ]] || return 1
    sudo systemctl stop "$SERVICE" || return 1
    "$PY" "$backup/candidate/$PREFIX/promote_collective_dread.py" restore "$backup/candidate" || {
        echo "Hardware restore failed; service remains stopped. Backup: $backup" >&2; return 1;
    }
    local failed
    failed=$(mktemp -d "$backup/failed-XXXXXX") || return 1
    for part in src config profiles sequences; do
        mv "$RUN/$part" "$failed/$part" || return 1
        cp -a "$backup/runtime/$part" "$RUN/$part" || return 1
    done
    cp -a "$backup/runtime/release-commit.txt" "$RUN/release-commit.txt" || return 1
    sudo systemctl start "$SERVICE" || return 1
    wait_online
}
if [[ "$action" == rollback ]]; then
    [[ "$arg" == "$HOME/Backups/meridian-lighting-dread-"* ]] || { echo "Supply exact release backup path"; exit 1; }
    rollback "$arg"; exit
fi
if [[ "$action" == cleanup ]]; then
    [[ -f "$arg/accepted" && "$arg" == "$HOME/Backups/meridian-lighting-dread-"* ]] || { echo "No acceptance marker in release backup"; exit 1; }
    wait_online
    shopt -s nullglob
    targets=()
    for p in "$HOME"/Development/meridian-lighting-expanded-*; do
        [[ -d "$p" && ! -L "$p" && -f "$p/config/engine.original.json" ]] && targets+=("$p")
    done
    for p in "$HOME"/Development/meridian-expanded-tools-*; do
        [[ -d "$p" && ! -L "$p" && -f "$p/stage_expanded_collective_spectrum.py" ]] && targets+=("$p")
    done
    p="$HOME/Development/meridian-lighting-energy-test"
    [[ -d "$p" && ! -L "$p" && -f "$p/src/engine.py" ]] && targets+=("$p")
    if (("${#targets[@]}"==0)); then echo "No matching staging directories."; exit 0; fi
    printf 'Temporary directories to remove:\n%s\n' "${targets[@]}"
    read -r -p "Type DELETE-STAGING to remove these directories: " answer
    [[ "$answer" == DELETE-STAGING ]] || exit 1
    rm -rf -- "${targets[@]}"
    exit
fi
if [[ "$action" == accept ]]; then
    [[ -d "$arg/runtime" && "$arg" == "$HOME/Backups/meridian-lighting-dread-"* ]] || exit 1
    [[ "$(cat "$RUN/release-commit.txt")" == "$(cat "$arg/release-commit.txt")" ]] || exit 1
    wait_online
    "$PY" "$RUN/src/engine.py" play collective-dread
    wait_online
    read -r -p "Confirm visual acceptance and electrical stability (type ACCEPT): " answer
    [[ "$answer" == ACCEPT ]] || exit 1
    "$PY" "$RUN/src/engine.py" profile "$("$PY" "$RUN/src/engine.py" status | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["scheduled_profile"])')"
    wait_online
    date -Is > "$arg/accepted"
    echo "Accepted. Cleanup is now available."
    exit
fi
[[ "$action" == deploy && "$arg" =~ ^[0-9a-f]{40}$ ]] || { echo "Usage: $0 deploy MERGED_SHA | accept BACKUP | cleanup BACKUP | rollback BACKUP"; exit 1; }
[[ "$(cat "$RUN/release-commit.txt")" == "$BASE" ]] || { echo "Unexpected installed release; stop for review"; exit 1; }
wait_online
sudo -v
mkdir -p "$HOME/Backups"
BACKUP=$(mktemp -d "$HOME/Backups/meridian-lighting-dread-XXXXXX")
echo "Backup: $BACKUP"
cp -a "$RUN" "$BACKUP/runtime"
systemctl cat "$SERVICE" > "$BACKUP/service-definition.txt"
printf '%s\n' "$arg" > "$BACKUP/release-commit.txt"
C="$BACKUP/candidate"
mkdir -p "$C/$PREFIX"
for part in src config profiles sequences; do cp -a "$RUN/$part" "$C/$part"; done
for f in src/engine.py src/effects.py src/addressing.py "$PREFIX/prepare_rapid_assimilation.py" "$PREFIX/stage_expanded_collective_spectrum.py" "$PREFIX/promote_collective_dread.py"; do
    curl -fsSL -H 'Accept: application/vnd.github.raw+json' "https://api.github.com/repos/$REPO/contents/$f?ref=$arg" -o "$C/$f"
done
"$PY" "$C/$PREFIX/promote_collective_dread.py" prepare "$C"
"$PY" "$C/src/engine.py" validate
"$PY" "$C/$PREFIX/promote_collective_dread.py" check "$C"
echo "Review verified controller/header, splitter and strip electrical ratings before enabling 60 addresses."
echo "Software cap is 38/255 maximum per component (the accepted staging curve); it is NOT an electrical current guarantee."
read -r -p "Confirm physical load is within verified limits (type LOAD-VERIFIED): " answer
[[ "$answer" == LOAD-VERIFIED ]] || { echo "Candidate retained; production unchanged"; exit 1; }
sudo systemctl stop "$SERVICE"
trap 'rc=$?; trap - ERR INT TERM; echo "Deployment failed; attempting rollback"; rollback "$BACKUP" || echo "Rollback incomplete; inspect $BACKUP"; exit "$rc"' ERR
trap 'trap - ERR INT TERM; rollback "$BACKUP" || echo "Rollback incomplete; inspect $BACKUP"; exit 130' INT TERM
"$PY" "$C/$PREFIX/promote_collective_dread.py" resize "$C"
for part in src profiles sequences; do cp -a "$C/$part/." "$RUN/$part/"; done
cp -a "$C/config/engine.json" "$RUN/config/engine.json"
printf '%s\n' "$arg" > "$RUN/release-commit.txt"
"$PY" "$RUN/src/engine.py" validate
sudo systemctl start "$SERVICE"
wait_online
trap - ERR INT TERM
echo "Production release online. Backup: $BACKUP"
echo "Run: bash $0 accept $BACKUP"
