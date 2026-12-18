#!/bin/sh
set -eu

# Format the Antigravity CLI terminal title from the JSON state on stdin.
# Prints one plain-text line showing agent state, session title, and workspace.
title=$(jq -r '
  def clean:
    tostring
    | gsub("[\\r\\n\\t]+"; " ")
    | gsub("  +"; " ")
    | sub("^ "; "")
    | sub(" $"; "");

  def dir_name:
    if . == "" then ""
    elif . == "/" then "/"
    else sub("[/\\\\]+$"; "") | split("/") | last | split("\\") | last
    end;

  (
    if .tool_confirmation_pending == true then "🔔"
    else
      ((.agent_state | if type == "string" and length > 0 then . else "idle" end) as $state
      | ({
          initializing: "🚀",
          authenticating: "🔐",
          thinking: "🤔",
          working: "⚡",
          tool_use: "🔧",
          reviewing: "👀",
          error: "❌",
          idle: "💤"
        }[$state] // "🤖"))
    end
  ) as $icon
  | (.conversation_title | if type == "string" then clean else "" end) as $session
  | ([.workspace.current_dir, .workspace.project_dir, .cwd]
      | map(select(type == "string" and length > 0))
      | first // ""
      | clean
      | dir_name) as $workspace
  | (if $session != "" then $session else "agy" end) as $label
  | if $workspace != "" and $workspace != $label then
      "\($icon) \($label) · \($workspace)"
    else
      "\($icon) \($label)"
    end
' 2>/dev/null || true)

if [ -n "$title" ]; then
  printf '%s\n' "$title"
else
  printf '🤖 agy\n'
fi
