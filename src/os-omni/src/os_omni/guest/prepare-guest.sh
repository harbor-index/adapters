#!/bin/bash
# Run as the desktop user inside the official OS-Omni Linux v3 guest.
set -euo pipefail

if [[ $# != 1 || ! -f $1 || $EUID == 0 ]]; then
    echo "Usage (inside the guest, as the desktop user): bash prepare-guest.sh /path/to/runtime_server.py" >&2
    exit 2
fi

# Upstream platforms/linux/guest/runtime_server.py at 7dbf4b63a8bc1ea6c68f154caceb3ace5aa5ade1.
runtime_sha256=ff3d3529127520210910f9d9f115b8d5cc2e6b49855a39f38155e9be00df0d2f
actual_sha256=$(sha256sum < "$1")
if [[ ${actual_sha256%% *} != "$runtime_sha256" ]]; then
    echo "runtime_server.py does not match the adapter's pinned OS-Omni revision." >&2
    exit 2
fi

if ! /usr/bin/python3 -c 'import importlib.util; assert all(importlib.util.find_spec(module) for module in ("flask", "PIL", "pyautogui"))'; then
    /usr/bin/python3 -m pip install --user 'Flask>=2.2' 'Pillow>=10.0' 'PyAutoGUI>=0.9'
fi

runtime_dir="$HOME/os-omni-runtime"
autostart_dir="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
mkdir -p "$runtime_dir" "$autostart_dir"
if ! cmp -s -- "$1" "$runtime_dir/runtime_server.py"; then
    install -m 0644 -- "$1" "$runtime_dir/runtime_server.py"
fi

cat > "$runtime_dir/start.sh" <<'START'
#!/bin/bash
set -euo pipefail
runtime_dir="$HOME/os-omni-runtime"
exec >>"$runtime_dir/runtime.log" 2>&1
export DISPLAY=:0
gdm_authority="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/gdm/Xauthority"
if [[ -r $gdm_authority ]]; then
    export XAUTHORITY="$gdm_authority"
fi

for ((attempt = 0; attempt < 60; attempt++)); do
    if xrandr --output Virtual-1 --mode 1920x1080; then
        break
    fi
    sleep 1
done
if ((attempt == 60)); then
    echo "The 1920x1080 QEMU desktop did not become available." >&2
    exit 1
fi

gsettings set org.gnome.desktop.screensaver lock-enabled false
gsettings set org.gnome.desktop.session idle-delay 0
xset s off -dpms
unset WERKZEUG_RUN_MAIN WERKZEUG_SERVER_FD
exec /usr/bin/python3 "$runtime_dir/runtime_server.py" \
    --host 0.0.0.0 --port 5001 --token "${OS_OMNI_RUNTIME_TOKEN:-linuxbench-runtime-token}"
START
chmod 0755 "$runtime_dir/start.sh"

cat > "$autostart_dir/os-omni-runtime.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=OS-Omni Runtime
Exec="$runtime_dir/start.sh"
X-GNOME-Autostart-enabled=true
DESKTOP
