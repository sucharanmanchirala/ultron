# Read or set a Windows radio (WiFi or Bluetooth).
#   ultron_radio.ps1 Bluetooth        -> "Bluetooth <name> On|Off"
#   ultron_radio.ps1 Bluetooth on     -> "Bluetooth <name> Allowed"
# Exit code 1 when there is no such radio.
param(
    [string]$Kind = 'All',
    [string]$State = ''
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime

$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($op, $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    $task.Wait(-1) | Out-Null
    $task.Result
}

$null = [Windows.Devices.Radios.Radio, Windows.System.Devices, ContentType = WindowsRuntime]
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$want = @($radios | Where-Object { $Kind -eq 'All' -or $_.Kind.ToString() -eq $Kind })

if ($want.Count -eq 0) {
    Write-Output 'none'
    exit 1
}

if ($State) {
    $target = if ($State -in @('on', 'On', '1', 'true')) {
        [Windows.Devices.Radios.RadioState]::On
    } else {
        [Windows.Devices.Radios.RadioState]::Off
    }
    foreach ($r in $want) {
        $status = Await ($r.SetStateAsync($target)) ([Windows.Devices.Radios.RadioAccessStatus])
        Write-Output ('{0} {1} {2}' -f $r.Kind, $r.Name, $status)
    }
} else {
    foreach ($r in $want) {
        Write-Output ('{0} {1} {2}' -f $r.Kind, $r.Name, $r.State)
    }
}
