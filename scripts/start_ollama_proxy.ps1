# Bridge host Ollama TCP :11434 into a Unix socket shared with --network=none episode containers.
$ErrorActionPreference = "Stop"
$vol = "sieve_run"
docker volume create $vol | Out-Null

# Remove old proxy if present (docker prints to stderr when missing)
$ErrorActionPreference = "Continue"
docker rm -f sieve_ollama_proxy 2>$null | Out-Null
$ErrorActionPreference = "Stop"

docker run -d --name sieve_ollama_proxy `
  --add-host=host.docker.internal:host-gateway `
  -v "${vol}:/run/sieve" `
  alpine/socat `
  UNIX-LISTEN:/run/sieve/ollama.sock,fork,reuseaddr,unlink-early TCP:host.docker.internal:11434

Write-Host "Proxy up. Episodes should mount volume ${vol} at /run/sieve"
docker ps --filter name=sieve_ollama_proxy
