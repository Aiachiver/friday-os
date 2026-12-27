param([switch]$Hindi)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$VoiceDir = Join-Path $Root "voices"

if (-not (Test-Path $Python)) {
    throw "Create the project's .venv before installing the optional voice."
}

# This script is opt-in. FRIDAY never downloads voice packages at startup.
Write-Host "Installing offline Piper speech (~100 MB with the English voice, plus dependencies)..."
& $Python -m pip install "piper-tts==1.9.0"
if ($LASTEXITCODE -ne 0) { throw "Piper installation failed." }

New-Item -ItemType Directory -Path $VoiceDir -Force | Out-Null
$Models = @("en_GB-jenny_dioco-medium")
if ($Hindi) { $Models += "hi_IN-priyamvada-medium" }

Push-Location $VoiceDir
try {
    foreach ($Model in $Models) {
        & $Python -m piper_tts.download_voices $Model
        if ($LASTEXITCODE -ne 0) { throw "Could not download $Model." }
        if (-not ((Test-Path "$Model.onnx") -and (Test-Path "$Model.onnx.json"))) {
            throw "Voice files are missing for $Model."
        }
    }
}
finally {
    Pop-Location
}

Write-Host "Done. Restart FRIDAY and click Test voice. If you chose pyttsx3 in Settings, select piper or edge_tts first."
