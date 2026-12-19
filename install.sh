#!/bin/sh
# Installs promo-cli, then starts its guided setup.
#
#   curl -fsSL https://raw.githubusercontent.com/micha31r/promo-cli/main/install.sh | sh
#
# Running it again updates promo-cli to the latest version.
set -eu

SOURCE="${PROMO_SOURCE:-https://github.com/micha31r/promo-cli/archive/refs/heads/main.zip}"

if [ -t 1 ]; then
    NAME="$(printf '\033[1;35mpromo-cli\033[0m')"
    CHECK="$(printf '\033[32m✓\033[0m')"
else
    NAME="promo-cli"
    CHECK="✓"
fi

case "$(uname -s)" in
    Darwin | Linux)
        ;;
    *)
        echo "$NAME runs on macOS and Linux."
        exit 1
        ;;
esac

if ! command -v claude >/dev/null 2>&1; then
    echo "Claude Code must be installed. Visit https://claude.com/claude-code"
    exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
    echo "Installing uv..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi

echo "Installing $NAME..."
uv tool install --quiet --reinstall "$SOURCE"
uv tool update-shell >/dev/null 2>&1 || true
PATH="$(uv tool dir --bin):$PATH"
export PATH
echo "$CHECK $NAME is installed."
echo

# With `curl | sh`, this script's input is the download, so setup reads its answers
# from the terminal instead.
if (exec </dev/tty) 2>/dev/null; then
    promo setup </dev/tty
else
    echo "Next, run \`promo setup\`."
fi
