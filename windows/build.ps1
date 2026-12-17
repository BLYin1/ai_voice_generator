# Build the x64 Windows launcher with the inbox .NET Framework C# compiler.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path -LiteralPath $csc)) { throw "Install .NET Framework 4.8 x64." }
$dist = Join-Path $root "dist"
[void][IO.Directory]::CreateDirectory($dist)
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = Join-Path ([IO.Path]::GetTempPath()) ([IO.Path]::GetRandomFileName())
$exe = Join-Path $dist "AI-Voice-Generator.exe"
try {
    $archive = [IO.Compression.ZipFile]::Open($zip, [IO.Compression.ZipArchiveMode]::Create)
    try {
        $files = @("launch.py","LICENSE","NOTICE.md","app/LICENSE","docs/API.zh-CN.md","docs/Windows.txt",
                   "licenses/IndexTTS-2.5.txt","windows/setup.py","windows/check.py",
                   "windows/python313._pth","windows/sitecustomize.py","windows/assets.json","windows/packages.json")
        # Only the three checked-in public clips may enter the launcher.
        $samples = [IO.File]::ReadAllText((Join-Path $root "windows/samples.json")) | ConvertFrom-Json
        if ($samples.Count -ne 3) { throw "Expected three bundled voices." }
        foreach ($sample in $samples) {
            if ($sample.path -notmatch '^app/mlx_indextts/webui_static/samples/[^/\\:]+\.(mp3|wav)$') {
                throw "Invalid bundled sample path."
            }
            $clip = Join-Path $root $sample.path
            if ((Get-FileHash -Algorithm SHA256 -LiteralPath $clip).Hash -ne $sample.sha256) {
                throw "Bundled sample verification failed: $clip"
            }
            $files += $sample.path
        }
        $files += "windows/samples.json"
        foreach ($file in Get-ChildItem -LiteralPath (Join-Path $root "app\mlx_indextts") -File -Recurse) {
            if ($file.Extension -in @(".py",".html",".js",".css",".png") -and $file.FullName -notmatch '\\(samples|presets|__pycache__)\\') {
                $files += $file.FullName.Substring($root.Length+1).Replace('\','/')
            }
        }
        foreach ($name in ($files | Sort-Object)) {
            $entry = $archive.CreateEntry($name)
            $entry.LastWriteTime = [DateTimeOffset]::Parse("2026-01-01T00:00:00Z")
            $stream = $entry.Open()
            try {
                $source = [IO.File]::OpenRead((Join-Path $root $name))
                try { $source.CopyTo($stream) } finally { $source.Dispose() }
            } finally { $stream.Dispose() }
        }
    } finally { $archive.Dispose() }
    & $csc /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll "/resource:$zip,app.zip" "/out:$exe" (Join-Path $PSScriptRoot "Launcher.cs")
    if ($LASTEXITCODE -ne 0) { throw "Compilation failed." }
    $h = (Get-FileHash -Algorithm SHA256 -LiteralPath $exe).Hash.ToLowerInvariant()
    Set-Content -LiteralPath "$exe.sha256" -Value "$h  AI-Voice-Generator.exe" -Encoding ascii
    Write-Output $exe
} finally { if (Test-Path -LiteralPath $zip) {Remove-Item -LiteralPath $zip} }
