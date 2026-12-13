#!/usr/bin/env bash
# Shallow-fetch official upstream ROS 2 documentation repositories into the XDG cache.
# Upstream repositories are NOT vendored into git; upstream LICENSE/NOTICE files are preserved.
#
# Repositories fetched:
#   - https://github.com/ros2/ros2_documentation.git (CC-BY-4.0)
#   - https://github.com/ros2/design.git             (Apache-2.0)

set -euo pipefail

DEFAULT_DEST="${XDG_CACHE_HOME:-$HOME/.cache}/ventuno-operator/ros2-docs"
DEST_DIR="$DEFAULT_DEST"

ROS2_DOCS_URL="${ROS2_DOCS_URL:-https://github.com/ros2/ros2_documentation.git}"
ROS2_DESIGN_URL="${ROS2_DESIGN_URL:-https://github.com/ros2/design.git}"

usage() {
  cat <<EOF
Usage: $(basename "$0") [--dest DIR] [-h|--help]

Shallow-fetch official ros2/ros2_documentation (CC-BY-4.0) and ros2/design (Apache-2.0)
into ${DEFAULT_DEST} with upstream LICENSE/NOTICE files preserved.

Options:
  --dest DIR    Override target cache directory (default: ${DEFAULT_DEST})
  -h, --help    Show this help message and exit
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dest)
      if [[ $# -lt 2 || -z "${2:-}" ]]; then
        echo "Error: --dest requires a directory path" >&2
        exit 2
      fi
      DEST_DIR="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if ! command -v git >/dev/null 2>&1; then
  echo "Error: git is required to fetch upstream ROS 2 documentation." >&2
  exit 1
fi

mkdir -p "$DEST_DIR"

fetch_repo() {
  local name="$1"
  local url="$2"
  local license_name="$3"
  local target="$DEST_DIR/$name"

  if [[ -d "$target/.git" ]]; then
    echo "Updating $name ($license_name) in $target ..."
    git -C "$target" fetch --depth 1 origin
    local default_branch
    default_branch="$(git -C "$target" symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null | sed 's|^origin/||' || true)"
    if [[ -n "$default_branch" ]]; then
      git -C "$target" checkout -B "$default_branch" "origin/$default_branch"
    else
      git -C "$target" reset --hard FETCH_HEAD
    fi
  elif [[ -e "$target" ]]; then
    echo "Error: $target already exists and is not a git checkout; remove or move it first." >&2
    exit 1
  else
    echo "Cloning $name ($license_name) into $target ..."
    git clone --depth 1 --single-branch "$url" "$target"
  fi

  local found_legal=0
  local legal_file
  for legal_file in "$target"/LICENSE* "$target"/NOTICE* "$target"/COPYING*; do
    if [[ -f "$legal_file" ]]; then
      echo "  Preserved upstream notice: $legal_file"
      found_legal=1
    fi
  done
  if [[ "$found_legal" -eq 0 ]]; then
    echo "Warning: No top-level LICENSE/NOTICE file found in $target" >&2
  fi
}

fetch_repo "ros2_documentation" "$ROS2_DOCS_URL" "CC-BY-4.0"
fetch_repo "design" "$ROS2_DESIGN_URL" "Apache-2.0"

echo ""
echo "ROS 2 upstream docs cached under: $DEST_DIR"
echo "vq-docs and ventuno_op.config auto-include this directory when it exists."
