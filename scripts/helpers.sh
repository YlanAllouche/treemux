#!/usr/bin/env bash

get_option() {
	local option="$1"
	local default_value="$2"
	local result

	result=$(tmux show-option -gqv "$option" 2>/dev/null)
	if [ -z "$result" ]; then
		printf '%s\n' "$default_value"
	else
		printf '%s\n' "$result"
	fi
}
