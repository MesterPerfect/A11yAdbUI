#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT"

# Locate virtual environment (prefer repository-local .venv)
VENV_DIR=""
if [ -f "$REPO_ROOT/.venv/bin/python" ]; then
    VENV_DIR="$REPO_ROOT/.venv"
elif [ -f "$HOME/.venv/bin/python" ]; then
    if "$HOME/.venv/bin/python" -c "import a11yadbui" >/dev/null 2>&1; then
        VENV_DIR="$HOME/.venv"
    fi
fi

if [ -z "$VENV_DIR" ]; then
    echo "[ERROR] Virtual environment not found at \"$REPO_ROOT/.venv\"."
    echo "Please run scripts/setup_env.sh first to set up the build environment."
    exit 1
fi

# Verify cx_Freeze is installed
if ! "$VENV_DIR/bin/python" -c "import cx_Freeze" >/dev/null 2>&1; then
    echo "[ERROR] cx_Freeze is not installed in virtual environment \"$VENV_DIR\"."
    echo "Please run scripts/setup_env.sh to install development dependencies."
    exit 1
fi

# Ensure a11yadbui is importable / installed in the virtual environment
if ! "$VENV_DIR/bin/python" -c "import a11yadbui" >/dev/null 2>&1; then
    echo "[INFO] Installing 'a11yadbui' in editable mode into \"$VENV_DIR\" ..."
    "$VENV_DIR/bin/python" -m pip install -e "$REPO_ROOT"
fi

# Verify source language packages exist
if [ ! -f "$REPO_ROOT/languages/en/language.json" ]; then
    echo "[ERROR] Required language file missing: languages/en/language.json"
    exit 1
fi
if [ ! -f "$REPO_ROOT/languages/ar/language.json" ]; then
    echo "[ERROR] Required language file missing: languages/ar/language.json"
    exit 1
fi

# Check if A11yAdbUI is currently running
if pgrep -f "A11yAdbUI" >/dev/null 2>&1; then
    echo "[ERROR] A11yAdbUI is currently running."
    echo "Running instances lock build artifacts and cause build failure."
    echo "Please close A11yAdbUI before building."
    exit 1
fi

# Clean previous build directories before running cx-Freeze
echo "Cleaning previous build artifacts ..."
CLEAN_FAILED=0
if [ -d "$REPO_ROOT/build" ]; then
    echo "Removing build/ ..."
    rm -rf "$REPO_ROOT/build" || CLEAN_FAILED=1
    if [ -d "$REPO_ROOT/build" ]; then
        echo "[ERROR] Failed to remove directory: \"$REPO_ROOT/build\""
        CLEAN_FAILED=1
    fi
fi
if [ -d "$REPO_ROOT/dist" ]; then
    echo "Removing dist/ ..."
    rm -rf "$REPO_ROOT/dist" || CLEAN_FAILED=1
    if [ -d "$REPO_ROOT/dist" ]; then
        echo "[ERROR] Failed to remove directory: \"$REPO_ROOT/dist\""
        CLEAN_FAILED=1
    fi
fi
if [ "$CLEAN_FAILED" -ne 0 ]; then
    echo "[ERROR] Pre-build cleanup failed. Cannot proceed with build while output is locked."
    exit 1
fi

echo "========================================================"
echo "Generating HTML documentation from Markdown ..."
echo "========================================================"
"$VENV_DIR/bin/python" "$REPO_ROOT/scripts/build_docs.py"

echo "========================================================"
echo "Building A11yAdbUI standalone distribution with cx-Freeze"
echo "========================================================"

"$VENV_DIR/bin/python" setup.py build_exe

# Verify executable was produced
TARGET_EXE="$REPO_ROOT/dist/A11yAdbUI/A11yAdbUI"
if [ ! -f "$TARGET_EXE" ] && [ -f "$TARGET_EXE.exe" ]; then
    TARGET_EXE="$TARGET_EXE.exe"
fi

if [ ! -f "$TARGET_EXE" ]; then
    echo "[ERROR] Build completed but executable was not found at: dist/A11yAdbUI/A11yAdbUI"
    exit 1
fi

# Ensure languages directory is prepared in the distribution folder
if [ ! -f "$REPO_ROOT/dist/A11yAdbUI/languages/en/language.json" ]; then
    echo "[INFO] Copying languages directory to distribution output ..."
    mkdir -p "$REPO_ROOT/dist/A11yAdbUI/languages"
    cp -R "$REPO_ROOT/languages/"* "$REPO_ROOT/dist/A11yAdbUI/languages/"
fi

if [ ! -f "$REPO_ROOT/dist/A11yAdbUI/languages/en/language.json" ]; then
    echo "[ERROR] Distribution missing required language files: dist/A11yAdbUI/languages/en/language.json"
    exit 1
fi
if [ ! -f "$REPO_ROOT/dist/A11yAdbUI/languages/ar/language.json" ]; then
    echo "[ERROR] Distribution missing required language files: dist/A11yAdbUI/languages/ar/language.json"
    exit 1
fi

echo "========================================================"
echo "Standalone distribution prepared successfully."
echo "Output directory: dist/A11yAdbUI"
echo "Executable: $TARGET_EXE"
echo "========================================================"
