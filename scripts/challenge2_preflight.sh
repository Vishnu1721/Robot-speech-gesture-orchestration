#!/usr/bin/env bash
# Read-only. Run on approved Jetson SSH session, not on your Mac.
set -u
hostname
uname -m
cat /etc/os-release
cat /etc/nv_tegra_release 2>/dev/null || true
free -h
df -h /
command -v nvidia-smi >/dev/null && nvidia-smi || true
python3 --version
python3 -c 'import torch; print("torch",torch.__version__,"cuda",torch.version.cuda,"available",torch.cuda.is_available())' || true
du -sh ~/.cache/huggingface/hub 2>/dev/null || true
find ~/.cache/huggingface/hub -maxdepth 1 -type d -name '*personaplex*' 2>/dev/null || true
if command -v ros2 >/dev/null; then
  printf '\nROS tooling: '; command -v ros2
  printf '\nAsk team to source the approved AimDK environment and confirm interfaces.\n'
fi
