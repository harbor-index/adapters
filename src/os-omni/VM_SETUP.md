# OS-Omni Linux v3 guest for Harbor

Prepare **one** standalone `linux.qcow2` on the Docker host. All trials mount
its directory read-only and cold-boot a new writable overlay. The adapter
doesn't distribute a prepared disk or download a VM at trial startup.

Run the following blocks in one Bash session, starting in `src/os-omni`, on
x86-64 Linux. Use a dedicated, private directory outside the repository. Allow
roughly 100 GB free for the archive (~13 GB), extracted VMware files (~27 GB),
50 GiB virtual disk and scratch space. Each VM uses 2 vCPUs and 4096 MiB RAM,
in addition to container overhead. For Debian/Ubuntu the preparation tools are
`ca-certificates curl git tar zstd qemu-utils libguestfs-tools guestfs-tools`. Install Docker
Engine with Compose v2 or later, `uv` and Harbor for the smoke trial.

## 1. Fetch and verify both inputs

The [Linux v3 archive](https://huggingface.co/datasets/Cloudriver/OS-Omni-VM/tree/b9a9f4d94abee86360067d3da7d288c821d10241/linux/v3)
and [upstream runtime](https://github.com/OS-Copilot/OS-Omni/blob/7dbf4b63a8bc1ea6c68f154caceb3ace5aa5ade1/platforms/linux/guest/runtime_server.py)
have separate SHA-256 pins. Stop on a mismatch; do not substitute another
release from `main`.

```bash
set -euo pipefail
previous_umask=$(umask)
umask 077
adapter=$PWD
work="$HOME/os-omni-linux-v3"
mkdir "$work"                 # start with a new directory
cd "$work"
archive=os-omni-linux-ubuntu-x86-vm-20260831-v3.tar.zst
curl -fL --retry 3 -o "$archive" \
  "https://huggingface.co/datasets/Cloudriver/OS-Omni-VM/resolve/b9a9f4d94abee86360067d3da7d288c821d10241/linux/v3/$archive"
echo "8444f2e7396c3a0d64e989e4ee81906a3cf548b0ec3facdac364a012474381be  $archive" | sha256sum -c -
revision=7dbf4b63a8bc1ea6c68f154caceb3ace5aa5ade1
git init -q upstream
git -C upstream fetch --depth=1 https://github.com/OS-Copilot/OS-Omni.git "$revision"
git -C upstream show "$revision:platforms/linux/guest/runtime_server.py" > runtime_server.py
echo 'ff3d3529127520210910f9d9f115b8d5cc2e6b49855a39f38155e9be00df0d2f  runtime_server.py' | sha256sum -c -
```

## 2. Flatten the complete VMware chain

Keep the two descriptors and both sets of split extents together. As in
[upstream's headless guide](https://github.com/OS-Copilot/OS-Omni/blob/7dbf4b63a8bc1ea6c68f154caceb3ace5aa5ade1/docs/linux_headless.md),
convert the **active child** `-000001.vmdk`, not an `-s001.vmdk` extent
or just the parent. The first command after extraction should show the parent
`Ubuntu-cl3-compact.vmdk` and a 50 GiB virtual disk.

```bash
tar --zstd -xf "$archive"
child=Ubuntu-x86/Ubuntu-cl3-compact-000001.vmdk
qemu-img info -f vmdk --backing-chain "$child"
mkdir prepared
disk="$work/prepared/linux.qcow2"
qemu-img convert -p -f vmdk -O qcow2 "$child" "$disk"
qemu-img info --backing-chain "$disk"
```

The last command must show one qcow2 with no backing file. Do not boot it
directly. No VMware snapshot names or saved QEMU RAM state are needed.

## 3. Provision the powered-off disk

Use `virt-customize` with networking disabled. It runs a small libguestfs
appliance; it does not boot the desktop or require guest SSH. The commands
below select X11 auto-login for the benchmark account, then run the checked-in
[`prepare-guest.sh`](src/os_omni/guest/prepare-guest.sh) **as `user`**, not
root. The v3 guest already contained Flask, Pillow and PyAutoGUI in the
development setup. If any are missing, stop and check the input; the offline
step must not fetch new packages.

```bash
export LIBGUESTFS_BACKEND=direct
if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then
  export LIBGUESTFS_BACKEND_SETTINGS=force_tcg
fi
cat > provision.sh <<'GUEST'
#!/bin/sh
set -eu
gdm=/etc/gdm3/custom.conf
grep -qx '\[daemon\]' "$gdm"
sed -i -E '/^[[:space:]]*(WaylandEnable|AutomaticLoginEnable|AutomaticLogin)[[:space:]]*=/d' "$gdm"
sed -i '/^\[daemon\]$/a WaylandEnable=false\nAutomaticLoginEnable=true\nAutomaticLogin=user' "$gdm"
chmod 0644 /var/tmp/prepare-guest.sh /var/tmp/runtime_server.py
runuser -u user -- env HOME=/home/user XDG_CONFIG_HOME=/home/user/.config \
  PIP_NO_INDEX=1 bash /var/tmp/prepare-guest.sh /var/tmp/runtime_server.py
test -x /home/user/os-omni-runtime/start.sh
test -s /home/user/.config/autostart/os-omni-runtime.desktop
rm /var/tmp/prepare-guest.sh /var/tmp/runtime_server.py
GUEST
virt-customize --no-network --format=qcow2 -a "$disk" \
  --upload "$adapter/src/os_omni/guest/prepare-guest.sh:/var/tmp/prepare-guest.sh" \
  --upload "$work/runtime_server.py:/var/tmp/runtime_server.py" \
  --run "$work/provision.sh"
qemu-img check -f qcow2 "$disk"
chmod 0444 "$disk"
(cd prepared && sha256sum linux.qcow2) > linux.qcow2.sha256
cat linux.qcow2.sha256
umask "$previous_umask"
```

Keep the resulting manifest **outside** the mounted directory with the run
records. Independent builds can differ at the byte level (filesystem metadata,
timestamps and qcow2 allocation). Distribute the same disk and trusted manifest
to workers for identical runs; don't recompute an expected hash on every boot.

## 4. Choose the accelerator and run one Oracle trial

```bash
cd "$adapter"
export OS_OMNI_VM_DIR="$work/prepared"
read -r OS_OMNI_VM_SHA256 _ < "$work/linux.qcow2.sha256"
export OS_OMNI_VM_SHA256
unset OS_OMNI_ACCEL                      # default: KVM, requires /dev/kvm
# export OS_OMNI_ACCEL=tcg               # instead, opt in on a host without KVM

uv run --locked os-omni --source-dir "$work/upstream" \
  --task-ids linux.vscode.update_heading --require-oracles --output-dir "$work/smoke"
harbor --version
docker compose version
harbor run -e docker -a oracle -n 1 -p "$work/smoke/linux-vscode-update-heading"
```

Set `OS_OMNI_ACCEL=tcg` **in the host environment before invoking Harbor**.
Compose then omits `/dev/kvm` entirely and QEMU uses
`-accel tcg,thread=multi -cpu Nehalem`. KVM uses `-accel kvm -cpu host`;
there is no automatic fallback.
TCG is slower. Use `OS_OMNI_VM_DIR` as an absolute path on the daemon host.
Keep the default token and guest port (5001) paired with the guest script;
the runtime is forwarded only on container loopback. Building the container
and some task initializers still need network access.

The entrypoint verifies the disk SHA-256 **before** inspecting or booting it.
An unset or empty override selects the reference disk SHA-256
`9a76998d058e12e1a6019882cd5c8c74e9a103f634310b7b5ec4e67d5409020f`;
it never disables verification. If the checksum fails, check the manifest and
mount. On boot, the runtime must report `HEALTHY`, PyAutoGUI available and
a 1920×1080 screenshot. Inspect `/var/log/os-omni/qemu.log` in the container
and `/home/user/os-omni-runtime/runtime.log` in the guest if startup stalls.

Record the disk hash, accelerator, adapter Git revision, Harbor version/revision
and job result together. The reference disk was cold-booted under QEMU 8.2.2
TCG. The historical 48-task Oracle job used a pool of TCG guests restored
from a `baseline` snapshot, not this per-trial cold-boot Compose setup.
It does not establish KVM results or validate an independently rebuilt disk.
