# regen_rc_cert.ps1 - refresh ops/tls/rc.pem + rc-key.pem with the canonical
# SAN list. One-stop helper so future cert refreshes don't have to relearn
# which names belong (the s30 mkcert regen had to reconstruct this by hand).
#
# Canonical SAN list = the loopback names below, and nothing else. RC is
# single-machine and loopback-only (OPERATOR ORDER 2026-12-08, "remove
# tailscale as a thing"): no tailnet name, tailnet or LAN address is a SAN,
# and a stale gitignored ops/local_hosts.json is NOT read. The list matches
# core/local_hosts.py LOOPBACK_HOSTS. Legion's existing trust of the mkcert
# root CA covers the new leaf as long as the root doesn't rotate.
#
# Usage (from project root):
#   pwsh -ExecutionPolicy Bypass -File tools\regen_rc_cert.ps1
#   # OR (Windows PowerShell 5.1):
#   powershell -ExecutionPolicy Bypass -File tools\regen_rc_cert.ps1
#
# After regen:
#   1. Restart RC: `echo regen-cert > restart_trigger.txt`
#   2. Verify SAN: openssl x509 -in ops\tls\rc.pem -noout -ext subjectAltName
#   3. From Legion: iwr https://127.0.0.1:8888/api/health  (no -SkipCertificateCheck)

$ErrorActionPreference = 'Stop'

# Resolve project root from the script location (tools\ is one level deep).
$projectRoot = Split-Path -Parent $PSScriptRoot
if (-not $projectRoot) { $projectRoot = (Get-Location).Path }

# Canonical SAN list: loopback only (core/local_hosts.py LOOPBACK_HOSTS).
# mkcert auto-classifies IPs; ordering is just for readability.
$SAN_NAMES = @('localhost', '127.0.0.1', '::1')
$tlsDir = Join-Path $projectRoot 'ops\tls'
if (-not (Test-Path $tlsDir)) {
    New-Item -ItemType Directory -Path $tlsDir | Out-Null
}

$certOut = Join-Path $tlsDir 'rc.pem'
$keyOut  = Join-Path $tlsDir 'rc-key.pem'

# Sanity: mkcert must be on PATH. Don't try to install it - that's a
# one-time setup the operator already did (winget install FiloSottile.mkcert
# + mkcert -install).
$mkcert = Get-Command mkcert -ErrorAction SilentlyContinue
if (-not $mkcert) {
    Write-Host 'mkcert not on PATH. Install: winget install FiloSottile.mkcert ; mkcert -install' -ForegroundColor Red
    exit 1
}

Write-Host ''
Write-Host '=== regenerating RC TLS cert ===' -ForegroundColor Cyan
Write-Host "  cert: $certOut"
Write-Host "  key:  $keyOut"
Write-Host '  SAN:'
foreach ($n in $SAN_NAMES) { Write-Host "    - $n" }
Write-Host ''

# mkcert overwrites in place. Existing cert (if any) is replaced; the
# leaf changes, root CA stays the same so trust survives.
& mkcert -cert-file $certOut -key-file $keyOut @SAN_NAMES
if ($LASTEXITCODE -ne 0) {
    Write-Host "mkcert failed (exit $LASTEXITCODE)" -ForegroundColor Red
    exit $LASTEXITCODE
}

Write-Host ''
Write-Host '=== verify ===' -ForegroundColor Cyan
$openssl = Get-Command openssl -ErrorAction SilentlyContinue
if ($openssl) {
    & openssl x509 -in $certOut -noout -ext subjectAltName
    & openssl x509 -in $certOut -noout -dates
} else {
    Write-Host '  (openssl not on PATH; skipping SAN dump - install with: winget install ShiningLight.OpenSSL.Light)' -ForegroundColor Yellow
}

Write-Host ''
Write-Host '=== next steps ===' -ForegroundColor Cyan
Write-Host '  1. Restart RC to pick up new leaf:  echo regen-cert > restart_trigger.txt'
Write-Host '  2. Sanity-check trust:  iwr https://127.0.0.1:8888/api/health'
Write-Host '     (should return 200 with NO -SkipCertificateCheck flag)'
Write-Host ''
