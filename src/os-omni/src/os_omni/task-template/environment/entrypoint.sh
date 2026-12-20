#!/bin/bash
set -euo pipefail
mkdir -p /vm /var/log/os-omni
test -c /dev/kvm || { echo 'OS-Omni requires /dev/kvm.' >&2; exit 1; }
test -f /base-image/linux.qcow2 || { echo 'Mount a prepared, standalone linux.qcow2 in OS_OMNI_VM_DIR.' >&2; exit 1; }
qemu-img info --output=json /base-image/linux.qcow2 | python -c '
import json
import sys

image = json.load(sys.stdin)
if image.get("format") != "qcow2" or image.get("backing-filename"):
    sys.exit("OS_OMNI_VM_DIR must contain a standalone qcow2 disk without a backing file.")
'
rm -f /run/os-omni.ready /vm/working.qcow2
sha256sum /base-image/linux.qcow2 > /var/log/os-omni/base-image.sha256
if [ -n "${OS_OMNI_VM_SHA256:-}" ]; then
    actual=$(cut -d ' ' -f 1 /var/log/os-omni/base-image.sha256)
    test "$actual" = "$OS_OMNI_VM_SHA256" || { echo 'VM image checksum mismatch.' >&2; exit 1; }
fi
qemu-img create -f qcow2 -F qcow2 -b /base-image/linux.qcow2 /vm/working.qcow2
qemu-system-x86_64 -machine q35 -enable-kvm -cpu host -smp 2 -m 4096 \
    -drive file=/vm/working.qcow2,format=qcow2,if=virtio \
    -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:15000-:${OS_OMNI_GUEST_RUNTIME_PORT:-5001}" \
    -device e1000,netdev=net0,romfile= -vga std -display none \
    -qmp unix:/vm/qmp.sock,server=on,wait=off -monitor none -serial file:/var/log/os-omni/serial.log \
    > /var/log/os-omni/qemu.log 2>&1 &
vm_pid=$!
trap 'kill "$vm_pid" 2>/dev/null || true; wait "$vm_pid" 2>/dev/null || true' EXIT
python /opt/os-omni-adapter/bootstrap.py
wait "$vm_pid"
