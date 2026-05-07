#!/usr/bin/env bash

script_dir=$(dirname "$0")
script_dir=$(
	cd "$script_dir"
	pwd
)

. "$script_dir/scripts/helpers.sh"

switch_key=$(get_option "@treemux_key" "b")
switch_script="$script_dir/scripts/launch_switcher.sh"

if [ "$(printf '%s' "$switch_key" | tr '[:upper:]' '[:lower:]')" != "none" ]; then
	tmux bind-key "$switch_key" run-shell -t "#{pane_id}" "$switch_script"
fi

delete_key=$(get_option "@treemux_delete_key" "B")
delete_script="$script_dir/scripts/launch_delete.sh"

if [ "$(printf '%s' "$delete_key" | tr '[:upper:]' '[:lower:]')" != "none" ]; then
	tmux bind-key "$delete_key" run-shell -t "#{pane_id}" "$delete_script"
fi
