#!/bin/sh
# PreToolUse on Bash: block pushes from main / force pushes, block commits containing secrets.
cmd=$(jq -r '.tool_input.command // empty')
case "$cmd" in *"git push"*|*"git commit"*) ;; *) exit 0 ;; esac

if printf '%s' "$cmd" | grep -q 'git push'; then
  branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null)
  if [ "$branch" = "main" ]; then
    echo "Blocked: pushing from main. Create a branch <firstname>/<topic> and open a PR." >&2; exit 2
  fi
  if printf '%s' "$cmd" | grep -Eq -- '--force|-f[[:space:]]|--force-with-lease'; then
    echo "Blocked: force push." >&2; exit 2
  fi
fi

if printf '%s' "$cmd" | grep -q 'git commit'; then
  pattern='(TEAM_API_KEY|OPENAI_KEY|ANTHROPIC_API_KEY)[[:space:]]*=[[:space:]]*["'"'"']?[A-Za-z0-9_-]{8,}|sk-[A-Za-z0-9_-]{16,}'
  hits=$( { git diff --cached -U0; git diff -U0; git ls-files --others --exclude-standard -z | xargs -0 grep -EHn "$pattern" 2>/dev/null; } \
          | grep -E "^\+|^[^+-]" | grep -Ev '^\+\+\+|\.env\.example' | grep -E "$pattern" | head -5)
  if [ -n "$hits" ]; then
    echo "Blocked: possible secret in commit. Move it to .env (gitignored)." >&2
    echo "$hits" >&2; exit 2
  fi
  if git diff --cached --name-only | grep -Eq '(^|/)\.env(\..*)?$' && ! git diff --cached --name-only | grep -q '\.env\.example$'; then
    echo "Blocked: .env file staged." >&2; exit 2
  fi
fi
exit 0
