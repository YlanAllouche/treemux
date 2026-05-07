#!/usr/bin/env bash

set -eu

script_dir=$(dirname "$0")
script_dir=$(
	cd "$script_dir"
	pwd
)

. "$script_dir/helpers.sh"

plugin_dir=$(dirname "$script_dir")
width=$(get_option "@treemux_width" "80%")
height=$(get_option "@treemux_height" "60%")
python=$(get_option "@treemux_python" "python3")
base_branch=$(get_option "@treemux_base_branch" "")
debug=$(get_option "@treemux_debug" "0")
cwd=$(tmux display-message -p '#{pane_current_path}')

tmux display-popup -E -w "$width" -h "$height" -d "$cwd" -e "GBS_BASE=$base_branch" -e "GBS_DEBUG=$debug" "$python" "$plugin_dir/treemux.py" --delete
