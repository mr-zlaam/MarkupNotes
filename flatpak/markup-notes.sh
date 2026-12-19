#!/bin/sh
export QT_LOGGING_RULES="qt.qpa.wayland.textinput=false;*.debug=false"
exec python3 /app/share/markup-notes/main.py "$@"
