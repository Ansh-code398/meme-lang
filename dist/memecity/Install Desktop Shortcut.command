#!/bin/bash
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
APP_NAME="MEME City.app"
DISPLAY_NAME="MEME City.app"
APP_SRC="$DIR/$APP_NAME"
if [ ! -d "$APP_SRC" ]; then
  echo "Error: $APP_SRC not found"
  exit 1
fi
APPS_DIR="/Applications"
if [ ! -w "$APPS_DIR" ]; then
  APPS_DIR="$HOME/Applications"
  mkdir -p "$APPS_DIR"
fi
DEST_APP="$APPS_DIR/$APP_NAME"
rm -rf "$DEST_APP"
cp -R "$APP_SRC" "$DEST_APP"
mkdir -p "$HOME/Desktop"
DESKTOP_LINK="$HOME/Desktop/$DISPLAY_NAME"
rm -rf "$DESKTOP_LINK"
osascript -e "tell application \"Finder\" to make alias file to POSIX file \"$DEST_APP\" at POSIX file \"$HOME/Desktop\" with properties {name:\"$DISPLAY_NAME\"}" >/dev/null 2>&1 || ln -sfn "$DEST_APP" "$DESKTOP_LINK"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$DEST_APP" >/dev/null 2>&1 || true
echo "Installed $DEST_APP and Desktop shortcut at $DESKTOP_LINK"
