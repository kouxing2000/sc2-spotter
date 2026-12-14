# S10f (2v2 teammate, 2026-12-13): can Windows PowerShell 5.1 speak with a OneCore voice (Kangkang) through WinRT?
# Writes a WAV file (nothing is played) and prints the voices WinRT lists. The text comes in
# $env:S10F_TEXT (like the coach: a script file without a BOM is read as cp1252 by PowerShell 5.1).
# Run: $env:S10F_TEXT = "..."; powershell -NoProfile -ExecutionPolicy Bypass -File docs\2v2-spikes\s10f_voice.ps1 -Out out.wav
param([string]$Out = "$env:TEMP\s10f_kangkang.wav", [string]$Name = "Kangkang")
$ErrorActionPreference = "Stop"
$sw = [Diagnostics.Stopwatch]::StartNew()
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$type) {
    $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result
}
$synth = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
"voices: " + (([Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | ForEach-Object { $_.DisplayName + " (" + $_.Language + ")" }) -join "; ")
$voice = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object { $_.DisplayName -like "*$Name*" } | Select-Object -First 1
if (-not $voice) { "no voice like $Name"; exit 2 }
$synth.Voice = $voice
$stream = Await ($synth.SynthesizeTextToStreamAsync($env:S10F_TEXT)) ([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
$reader = New-Object Windows.Storage.Streams.DataReader($stream.GetInputStreamAt(0))
$size = [uint32]$stream.Size
$null = Await ($reader.LoadAsync($size)) ([uint32])
$bytes = New-Object byte[] $size
$reader.ReadBytes($bytes)
[IO.File]::WriteAllBytes($Out, $bytes)
"voice used: " + $voice.DisplayName + "; wav bytes: " + $size + "; ms: " + $sw.ElapsedMilliseconds
# a WAV header: bytes 24..27 sample rate, 40..43 data length (PCM)
$rate = [BitConverter]::ToInt32($bytes, 24); $bps = [BitConverter]::ToInt32($bytes, 28)
"sample rate: $rate; seconds of audio: " + [math]::Round(($size - 44) / $bps, 2)
