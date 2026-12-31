param(
    [string]$Destination = ""
)

$ErrorActionPreference = "Stop"
if (-not $Destination) {
    $Destination = Join-Path $PSScriptRoot "webview2\MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
}
$Destination = [IO.Path]::GetFullPath($Destination)
$destinationDir = Split-Path -Parent $Destination
if ($destinationDir) { New-Item -ItemType Directory -Force -Path $destinationDir | Out-Null }

$url = "https://go.microsoft.com/fwlink/?linkid=2124701"
Write-Host "Downloading Microsoft Edge WebView2 x64 offline installer..."
Write-Host "  from: $url"
Write-Host "  to:   $Destination"
& "$env:SystemRoot\System32\curl.exe" -q --proto "=https" --proto-redir "=https" -L --fail --retry 3 --silent --show-error --output $Destination $url
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $Destination)) {
    throw "WebView2 offline installer download failed (curl exit $LASTEXITCODE)."
}

$signature = Get-AuthenticodeSignature $Destination
if ($signature.Status -ne "Valid" -or
    $signature.SignerCertificate.GetNameInfo('SimpleName', $false) -ne 'Microsoft Corporation' -or
        $signature.SignerCertificate.Subject -notmatch '(^|, )O=Microsoft Corporation(,|$)') {
    throw "WebView2 offline installer is not a valid Microsoft-signed file: $Destination"
}

$size = (Get-Item $Destination).Length
$hash = (Get-FileHash $Destination -Algorithm SHA256).Hash
Write-Host "Downloaded WebView2 offline installer: $size bytes"
Write-Host "SHA256: $hash"
