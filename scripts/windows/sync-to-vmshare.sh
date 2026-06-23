#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Sync the active Access Automation Platform repo into the Windows VM share.

Usage:
  scripts/windows/sync-to-vmshare.sh [--apply] [--vmshare /home/bhavesh/vmshare]

Default mode is a dry run. Pass --apply to update:
  /home/bhavesh/vmshare/access-automation-platform

The script intentionally excludes local secrets, git metadata, build outputs,
dependency folders, caches, and generated evidence. It is meant to refresh the
Windows-visible source tree before running:
  Z:\access-automation-platform\scripts\windows\run-desktop-mvp.ps1
EOF
}

apply=false
vmshare_root="${AAP_VMSHARE_ROOT:-/home/bhavesh/vmshare}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --apply)
      apply=true
      shift
      ;;
    --vmshare)
      vmshare_root="${2:-}"
      if [[ -z "$vmshare_root" ]]; then
        echo "--vmshare requires a path" >&2
        exit 2
      fi
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd -- "$script_dir/../.." && pwd)"
target_dir="$vmshare_root/access-automation-platform"

if ! command -v rsync >/dev/null 2>&1; then
  echo "rsync is required for vmshare sync." >&2
  exit 1
fi

rsync_args=(
  -a
  --delete
  --itemize-changes
  --exclude .git/
  --exclude .env
  --exclude .env.*
  --exclude .dotnet/
  --exclude .nuget/
  --exclude '**/.venv/'
  --exclude backend/.venv/
  --exclude backend/var/
  --exclude frontend/node_modules/
  --exclude frontend/dist/
  --exclude frontend/tsconfig.tsbuildinfo
  --exclude '*.log'
  --exclude '**/bin/'
  --exclude '**/obj/'
  --exclude '**/__pycache__/'
  --exclude '**/.pytest_cache/'
  --exclude '**/.mypy_cache/'
  --exclude '**/.ruff_cache/'
  --exclude '**/.DS_Store'
  --exclude evidence/
  --exclude var/
)

if [[ "$apply" == false ]]; then
  rsync_args+=(--dry-run)
fi

echo "Source: $repo_root/"
echo "Target: $target_dir/"
if [[ "$apply" == false ]]; then
  echo "Mode: dry run. Re-run with --apply to write to the VM share."
else
  mkdir -p "$target_dir"
  echo "Mode: apply."
fi

rsync "${rsync_args[@]}" "$repo_root/" "$target_dir/"
