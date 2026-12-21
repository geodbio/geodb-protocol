#!/bin/bash
# emulate the chat sandbox: 2 vCPU, ~7 GB RAM. usage: bash capped.sh --seed 1 [--methods a0,b20]
cd "$(dirname "$0")" || exit 1
systemd-run --user --wait --pipe -p MemoryMax=7G -p CPUQuota=200% -p WorkingDirectory="$PWD" "$PWD/venv/bin/python" run.py "$@"
