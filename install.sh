#!/bin/sh
# Installs the promo command, then starts its guided setup.
#
#   curl -fsSL https://raw.githubusercontent.com/micha31r/promo-cli/main/install.sh | sh
#
# Running it again updates promo to the latest version.
set -eu

SOURCE="${PROMO_SOURCE:-https://github.com/micha31r/promo-cli/archive/refs/heads/main.zip}"

case "$(uname -s)" in
    Darwin | Linux)
        ;;
    *)
        echo "promo runs on macOS and Linux."
        exit 1
        ;;
esac

if ! command -v claude >/dev/null 2>&1; then
    echo "Claude Code must be installed. Visit https://claude.com/claude-code"
    exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
    echo "Installing uv, which installs promo and the Python it runs on..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi

echo "Installing promo..."
uv tool install --quiet --reinstall "$SOURCE"
uv tool update-shell >/dev/null 2>&1 || true
PATH="$(uv tool dir --bin):$PATH"
export PATH
echo "promo is installed."
echo

# With `curl | sh`, this script's input is the download, so setup reads its answers
# from the terminal instead.
if (exec </dev/tty) 2>/dev/null; then
    promo setup </dev/tty
else
    echo "Run \`promo setup\` to connect Claude Code and Gmail."
fi
