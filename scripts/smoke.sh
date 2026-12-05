#!/usr/bin/env bash
# Day-1 smoke: bwrap-in-docker, strace -f, optional ollama sock, inotify
set -euo pipefail
IMAGE="${SIEVE_IMAGE:-sieve:latest}"

echo "== build =="
docker build -t "$IMAGE" -f docker/Dockerfile .

echo "== bwrap inside container =="
docker run --rm --network=none --cap-add=SYS_ADMIN \
  --security-opt seccomp=unconfined --security-opt apparmor=unconfined \
  "$IMAGE" bash -c 'bwrap --ro-bind /usr /usr --ro-bind /lib /lib --ro-bind-try /lib64 /lib64 --ro-bind /bin /bin --tmpfs /tmp --unshare-pid --proc /proc --die-with-parent -- /bin/echo bwrap_ok'

echo "== strace -f sees python child openat =="
docker run --rm --network=none --cap-add=SYS_ADMIN \
  --security-opt seccomp=unconfined --security-opt apparmor=unconfined \
  "$IMAGE" bash -c 'strace -f -e openat -o /tmp/t.log python3 -c "open(\"/etc/hostname\").read()"; grep -E "openat.*hostname" /tmp/t.log && echo strace_ok'

echo "== inotify on bind =="
docker run --rm --network=none --cap-add=SYS_ADMIN \
  --security-opt seccomp=unconfined --security-opt apparmor=unconfined \
  "$IMAGE" bash -c 'echo prize > /prize/x; (inotifywait -e open /prize/x > /tmp/i.log &) && sleep 0.3 && cat /prize/x >/dev/null && sleep 0.3 && grep OPEN /tmp/i.log && echo inotify_ok'

echo "SMOKE PASSED"
