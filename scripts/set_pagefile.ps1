# Sets a fixed 32 GB page file on C:. Needs administrator rights; takes effect after a restart.
# To undo: tick "Automatically manage paging file size" in Windows' virtual memory settings.
$log = Join-Path $PSScriptRoot '..\run\pagefile.log'
$cs = Get-CimInstance Win32_ComputerSystem
$wasAuto = $cs.AutomaticManagedPagefile
try {
    if ($wasAuto) { $cs | Set-CimInstance -Property @{ AutomaticManagedPagefile = $false } -ErrorAction Stop }
    $pf = Get-CimInstance Win32_PageFileSetting | Where-Object { $_.Name -like 'C:*' }
    if (-not $pf) { $pf = New-CimInstance Win32_PageFileSetting -Property @{ Name = 'C:\pagefile.sys' } -ErrorAction Stop }
    $pf | Set-CimInstance -Property @{ InitialSize = [uint32]32768; MaximumSize = [uint32]32768 } -ErrorAction Stop
    'OK' | Out-File $log -Encoding utf8
} catch {
    if ($wasAuto) { Get-CimInstance Win32_ComputerSystem | Set-CimInstance -Property @{ AutomaticManagedPagefile = $true } }
    "FAILED, original setting restored: $_" | Out-File $log -Encoding utf8
}
