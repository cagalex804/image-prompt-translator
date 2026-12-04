$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$root = Split-Path -Parent $PSScriptRoot
$cache = Join-Path $root '.local'
$runtime = Join-Path $cache 'python'
$python = Join-Path $runtime 'python.exe'
$runtimeUrl = 'https://www.python.org/ftp/python/3.14.10/python-3.14.10-embed-amd64.zip'
$runtimeHash = '90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159'

$lock = $null
$download = $null
$expanded = $null
try {
    if (-not [Environment]::Is64BitOperatingSystem) {
        throw 'This application requires 64-bit Windows.'
    }
    [void][IO.Directory]::CreateDirectory($cache)
    try {
        $lock = [IO.File]::Open((Join-Path $cache 'setup.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    } catch [IO.IOException] {
        throw 'Setup is already running or the folder is not writable. Close any other setup window and retry.'
    }
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        Write-Host 'First launch: downloading the portable Python runtime from python.org...'
        $id = [Guid]::NewGuid().ToString('N')
        $download = Join-Path $cache "python-$id.zip"
        $expanded = Join-Path $cache "python-$id"
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri $runtimeUrl -OutFile $download -TimeoutSec 120
        $hasher = [Security.Cryptography.SHA256]::Create()
        $stream = [IO.File]::OpenRead($download)
        try {
            $digest = [BitConverter]::ToString($hasher.ComputeHash($stream)).Replace('-', '')
        } finally {
            $stream.Dispose()
            $hasher.Dispose()
        }
        if ($digest -ne $runtimeHash) {
            throw 'The Python download failed its SHA-256 check. Retry the download.'
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($download, $expanded)
        $pathFile = Join-Path $expanded 'python314._pth'
        Add-Content -LiteralPath $pathFile -Value @('..\..\app', '..\..\scripts') -Encoding ASCII
        [IO.Directory]::Move($expanded, $runtime)
    }
    & $python -X utf8 -B (Join-Path $PSScriptRoot 'prepare_lexicon.py')
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} catch {
    [Console]::Error.WriteLine("Setup failed: $($_.Exception.Message)")
    exit 1
} finally {
    if ($null -ne $lock) { $lock.Dispose() }
    if ($null -ne $download -and [IO.File]::Exists($download)) {
        [IO.File]::Delete($download)
    }
    if ($null -ne $expanded -and [IO.Directory]::Exists($expanded)) {
        $resolvedCache = [IO.Path]::GetFullPath($cache) + [IO.Path]::DirectorySeparatorChar
        $resolvedExpansion = [IO.Path]::GetFullPath($expanded)
        if ($resolvedExpansion.StartsWith($resolvedCache, [StringComparison]::OrdinalIgnoreCase)) {
            [IO.Directory]::Delete($resolvedExpansion, $true)
        }
    }
}
