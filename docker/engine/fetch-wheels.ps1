# Downloads the big wheels for the engine image (PyTorch plus the NVIDIA and Triton wheels
# it pins) into docker/engine/wheels/<variant>, on Windows. Every download resumes where it
# stopped and is checked against its published sha256, so a flaky connection only costs
# time. Small dependencies are left to pip during the build.
# Usage: .\docker\engine\fetch-wheels.ps1 [-Variant cu130|cu128] [-ListOnly]
param(
  [string]$Variant = 'cu130',
  [switch]$ListOnly,
  [int]$Tries = 50
)
# 'Continue', not 'Stop': Windows PowerShell turns redirected curl stderr into errors.
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'

# Keep these in step with the TORCH_* ARGs in the Dockerfile (Python 3.12, Linux x86_64).
$top = [ordered]@{ torch = '2.11.0'; torchvision = '0.26.0'; torchaudio = '2.11.0' }
$glibcMinor = 36   # Debian bookworm

$dest = Join-Path $PSScriptRoot "wheels\$Variant"
$work = Join-Path $dest '.meta'
New-Item -ItemType Directory -Force $dest, $work | Out-Null

function Get-Url([string]$url, [string]$out, [string[]]$headers = @()) {
  $h = @(); foreach ($x in $headers) { $h += '-H'; $h += $x }
  for ($i = 1; $i -le 10; $i++) {
    & curl.exe -fsSL --connect-timeout 30 --max-time 300 @h -o $out $url
    if ($LASTEXITCODE -eq 0) { return }
    Start-Sleep -Seconds 3
  }
  throw "could not fetch $url"
}
function Read-Utf8([string]$path) { [IO.File]::ReadAllText($path, [Text.Encoding]::UTF8) }
function Get-Norm([string]$name) { ($name -replace '[-_.]+', '-').ToLower() }
function Get-VerKey([string]$v) {
  (($v -split '\.') | ForEach-Object { if ($_ -match '^\d+$') { $_.PadLeft(8, '0') } else { $_ } }) -join '.'
}

# Requires-Dist lines of a METADATA file that apply on Linux x86_64 with the given extras.
function Get-Requires([string]$path, [string[]]$extras) {
  $out = @()
  foreach ($line in ((Read-Utf8 $path) -split "`r?`n")) {
    if ($line -eq '') { break }   # end of headers; the description follows
    $rm = [regex]::Match($line, '^Requires-Dist:\s*(?<n>[A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[(?<x>[^\]]*)\])?\s*\(?(?<s>[^;)]*)\)?\s*(;\s*(?<m>.*))?$')
    if (-not $rm.Success) { continue }
    $n = $rm.Groups['n'].Value; $xs = $rm.Groups['x'].Value; $s = $rm.Groups['s'].Value; $m = $rm.Groups['m'].Value
    if ($m) {
      $ex = @([regex]::Matches($m, 'extra\s*==\s*["'']([^"'']+)["'']') | ForEach-Object { Get-Norm $_.Groups[1].Value })
      if ($ex.Count -and -not ($ex | Where-Object { $extras -contains $_ })) { continue }
      if ($m -match '(sys_platform|platform_system)' -and $m -notmatch '["'']linux["'']') { continue }
      $mach = @([regex]::Matches($m, 'platform_machine\s*==\s*["'']([^"'']+)["'']') | ForEach-Object { $_.Groups[1].Value })
      if ($mach.Count -and -not ($mach -contains 'x86_64')) { continue }
    }
    $x = @(); if ($xs) { $x = @($xs -split ',' | ForEach-Object { Get-Norm $_.Trim() }) }
    $pin = $null; $pm = [regex]::Match($s, '^\s*==\s*([^,\s]+)\s*$'); if ($pm.Success) { $pin = $pm.Groups[1].Value }
    if (-not $n) { continue }
    $out += [pscustomobject]@{ name = (Get-Norm $n); extras = $x; pin = $pin }
  }
  $out
}

# pip's preference among wheels of one version: cp312-cp312 > abi3 > none, newest glibc first.
function Get-WheelScore([string]$file) {
  if ($file -notmatch '\.whl$') { return -1 }
  $p = $file.Substring(0, $file.Length - 4).Split('-')
  if ($p.Count -lt 5) { return -1 }
  $py = $p[$p.Count - 3].Split('.'); $abi = $p[$p.Count - 2].Split('.'); $plat = $p[$p.Count - 1].Split('.')
  $best = -1
  foreach ($t in $plat) {
    $ps = -1
    if ($t -eq 'any') { $ps = 0 }
    elseif ($t -match '^manylinux_2_(\d+)_x86_64$') { if ([int]$Matches[1] -le $glibcMinor) { $ps = [int]$Matches[1] } }
    elseif ($t -eq 'manylinux2014_x86_64') { $ps = 17 } elseif ($t -eq 'manylinux2010_x86_64') { $ps = 12 }
    elseif ($t -eq 'manylinux1_x86_64') { $ps = 5 } elseif ($t -eq 'linux_x86_64') { $ps = 1 }
    if ($ps -gt $best) { $best = $ps }
  }
  if ($best -lt 0) { return -1 }
  $g = 0
  if (($py -contains 'cp312') -and ($abi -contains 'cp312')) { $g = 5 }
  elseif (($py -contains 'cp312') -and ($abi -contains 'abi3')) { $g = 4 }
  elseif (($py -contains 'cp312') -and ($abi -contains 'none')) { $g = 3 }
  elseif ((@($py | Where-Object { $_ -in 'py3', 'py312', 'py2' }).Count) -and ($abi -contains 'none')) { $g = 2 }
  if ($g -eq 0) { return -1 }
  if ($best -eq 0) { return $g * 100 }
  $g * 1000 + $best
}

# --- resolve ---------------------------------------------------------------------------
"resolving PyTorch $Variant wheels ..."
$chosen = [ordered]@{}   # name -> record
$queue = New-Object System.Collections.Queue

foreach ($name in $top.Keys) {
  $html = Join-Path $work "$name.html"
  Get-Url "https://download.pytorch.org/whl/$Variant/$name/" $html
  $re = 'href="(?<u>[^"#]*/' + $name + '-' + [regex]::Escape($top[$name]) + '%2B' + $Variant + '-cp312-cp312-manylinux[^"#]*x86_64\.whl)#sha256=(?<h>[0-9a-f]{64})"'
  $m = [regex]::Match((Read-Utf8 $html), $re)
  if (-not $m.Success) { throw "no $name $($top[$name])+$Variant wheel for Python 3.12 on the PyTorch index" }
  $url = $m.Groups['u'].Value
  $rec = [pscustomobject]@{ name = $name; version = "$($top[$name])+$Variant"; file = [uri]::UnescapeDataString(($url -split '/')[-1]); url = $url; sha256 = $m.Groups['h'].Value; size = $null; pinned = $true }
  $chosen[$name] = $rec
  $md = Join-Path $work "$name.metadata"
  Get-Url "$url.metadata" $md
  foreach ($r in (Get-Requires $md @())) { $queue.Enqueue($r) }
}

while ($queue.Count) {
  $r = $queue.Dequeue()
  if (-not $r.name -or $top.Contains($r.name)) { continue }
  # Only follow the big ones: anything pinned, and NVIDIA libraries. pip fetches the rest.
  if (-not $r.pin -and $r.name -notlike 'nvidia-*') { continue }
  if ($chosen.Contains($r.name)) {
    $have = $chosen[$r.name]
    if ($have.pinned -or -not $r.pin) { continue }   # first pin wins; an unpinned pick yields to a pin
  }
  $js = Join-Path $work "$($r.name).json"
  Get-Url "https://pypi.org/simple/$($r.name)/" $js @('Accept: application/vnd.pypi.simple.v1+json')
  $files = @((Read-Utf8 $js | ConvertFrom-Json).files | Where-Object { -not $_.yanked -and $_.filename -like '*.whl' })
  foreach ($f in $files) { $f | Add-Member -NotePropertyName ver -NotePropertyValue ($f.filename.Split('-')[1]) -Force }
  $cands = $files
  if ($r.pin) {
    if ($r.pin.EndsWith('.*')) { $pre = $r.pin.Substring(0, $r.pin.Length - 2); $cands = @($files | Where-Object { $_.ver -eq $pre -or $_.ver.StartsWith("$pre.") }) }
    else { $cands = @($files | Where-Object { $_.ver -eq $r.pin }) }
  }
  $cands = @($cands | Where-Object { (Get-WheelScore $_.filename) -ge 0 })
  if (-not $cands.Count) { throw "no Linux x86_64 wheel for $($r.name) $($r.pin)" }
  $ver = ($cands | Sort-Object { Get-VerKey $_.ver } -Descending | Select-Object -First 1).ver
  $f = $cands | Where-Object { $_.ver -eq $ver } | Sort-Object { Get-WheelScore $_.filename } -Descending | Select-Object -First 1
  $chosen[$r.name] = [pscustomobject]@{ name = $r.name; version = $ver; file = $f.filename; url = $f.url; sha256 = $f.hashes.sha256; size = [int64]$f.size; pinned = [bool]$r.pin }
  $cm = $f.'core-metadata'; if (-not $cm) { $cm = $f.'dist-info-metadata' }
  if ($cm) {
    $md = Join-Path $work "$($r.name).metadata"
    Get-Url "$($f.url).metadata" $md
    foreach ($d in (Get-Requires $md $r.extras)) { $queue.Enqueue($d) }
  }
}

# Sizes for the PyTorch files (their index does not list them).
foreach ($rec in $chosen.Values) {
  if ($rec.size) { continue }
  $hdr = & curl.exe -sSIL --connect-timeout 30 --max-time 60 $rec.url
  $len = $hdr | Where-Object { $_ -match '^content-length:\s*(\d+)' } | Select-Object -Last 1
  if ($len -match '(\d+)') { $rec.size = [int64]$Matches[1] }
}

$list = @($chosen.Values)
$list | ConvertTo-Json -Depth 3 | Set-Content -Encoding utf8 (Join-Path $dest 'wheels.json')
# The build installs every wheel in the folder, so drop ones from an older version set.
if (-not $ListOnly) {
  $keep = @($list | ForEach-Object { $_.file })
  Get-ChildItem $dest -File | Where-Object { ($_.Name -like '*.whl' -or $_.Name -like '*.whl.part') -and ($keep -notcontains ($_.Name -replace '\.part$', '')) } |
    ForEach-Object { "removing old $($_.Name)"; Remove-Item -Force $_.FullName }
}
$list | Sort-Object size -Descending | ForEach-Object { '{0,8:N0} MB  {1}' -f ($_.size / 1MB), $_.file }
'{0} wheels, {1:N2} GB in total' -f $list.Count, (($list | Measure-Object size -Sum).Sum / 1GB)
if ($ListOnly) { exit 0 }

# --- download --------------------------------------------------------------------------
function Test-Sha([string]$path, [string]$sha) { (Get-FileHash $path -Algorithm SHA256).Hash -eq $sha }
$n = 0
foreach ($rec in ($list | Sort-Object size)) {
  $n++
  $out = Join-Path $dest $rec.file
  $part = "$out.part"
  if ((Test-Path $out) -and (Test-Sha $out $rec.sha256)) { "[$n/$($list.Count)] have $($rec.file)"; continue }
  $done = $false
  for ($i = 1; $i -le $Tries -and -not $done; $i++) {
    $t0 = Get-Date
    & curl.exe -fL -sS -C - --connect-timeout 30 --speed-limit 20000 --speed-time 60 -o $part $rec.url
    $code = $LASTEXITCODE
    if (Test-Path $part) {
      $len = (Get-Item $part).Length
      if ($code -eq 0 -or $code -eq 33 -or ($rec.size -and $len -ge $rec.size)) {
        if (Test-Sha $part $rec.sha256) {
          Move-Item -Force $part $out
          "[$n/$($list.Count)] got  $($rec.file) ({0:N0} MB, try $i, {1:N0} s)" -f ($len / 1MB), ((Get-Date) - $t0).TotalSeconds
          $done = $true; continue
        }
        Remove-Item -Force $part
        "[$n/$($list.Count)] checksum mismatch on $($rec.file), starting it over"
      } else {
        "[$n/$($list.Count)] $($rec.file): stopped at {0:N0} of {1:N0} MB (curl $code), resuming" -f ($len / 1MB), ($rec.size / 1MB)
      }
    }
    Start-Sleep -Seconds 5
  }
  if (-not $done) { "gave up on $($rec.file) after $Tries tries; run the script again to continue"; exit 1 }
}
$gb = (Get-ChildItem $dest -Filter *.whl | Measure-Object Length -Sum).Sum / 1GB
'wheelhouse complete: {0} wheels, {1:N2} GB, all checksums match ({2})' -f $list.Count, $gb, $dest
exit 0
