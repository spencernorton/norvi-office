#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd)"
output="$(realpath -m "${1:?Provide an output directory under /tmp/norvi-office-tests}")"
case "$output" in /tmp/norvi-office-tests/*) ;; *) exit 2 ;; esac
mkdir -p "$output"
cc -std=c11 -Wall -Wextra -Werror -O2 "$root/test_glass.c" -o "$output/test-glass" \
    $(pkg-config --cflags --libs cairo) -lm
"$output/test-glass"
cc -std=c11 -Wall -Wextra -Werror -O2 "$root/test_scroll.c" -o "$output/test-scroll" \
    $(pkg-config --cflags --libs glib-2.0)
"$output/test-scroll"
cc -std=c11 -Wall -Wextra -Werror -O2 -fPIC -shared \
    "$root/header.c" -o "$output/libnorvi-office-header.so" \
    $(pkg-config --cflags --libs gtk+-3.0 gmodule-2.0)
printf '%s\n' "$output/libnorvi-office-header.so"
cc -std=c11 -Wall -Wextra -Werror -O2 "$root/test_menu.c" -o "$output/test-menu" \
    $(pkg-config --cflags --libs gtk+-3.0 gmodule-2.0)
"$output/test-menu"
cc -std=c11 -Wall -Wextra -Werror -O2 "$root/test_lifecycle.c" -o "$output/test-lifecycle" \
    $(pkg-config --cflags --libs gtk+-3.0 gmodule-2.0)
NO_AT_BRIDGE=1 G_DEBUG=fatal-criticals xvfb-run -a dbus-run-session -- "$output/test-lifecycle"
cc -std=c11 -Wall -Wextra -Werror -O2 "$root/test_save_name.c" -o "$output/test-save-name" \
    $(pkg-config --cflags --libs gtk+-3.0 gmodule-2.0)
NO_AT_BRIDGE=1 GSETTINGS_BACKEND=memory xvfb-run -a "$output/test-save-name"
/usr/bin/python3 -m unittest discover -s "$root" -p test_routing.py -v
