Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$BaseDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = Join-Path $BaseDir ".venv\Scripts\python.exe"
$BridgeScript = Join-Path $BaseDir "bridge.py"
$LogFile = Join-Path $BaseDir "bridge.log"
$ErrLogFile = Join-Path $BaseDir "bridge.err.log"

# Single-instance mutex
$createdNew = $false
$mutex = New-Object System.Threading.Mutex($true, "Global\AgyMcpBridgeTrayMutex", [ref]$createdNew)
if (-not $createdNew) {
    exit 0
}

function New-StatusIcon {
    param([System.Drawing.Color]$FillColor)
    $bmp = New-Object System.Drawing.Bitmap 32, 32
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.Clear([System.Drawing.Color]::Transparent)

    $bgBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(255, 32, 36, 44))
    $g.FillEllipse($bgBrush, 1, 1, 30, 30)

    $dotBrush = New-Object System.Drawing.SolidBrush($FillColor)
    $g.FillEllipse($dotBrush, 7, 7, 18, 18)

    $pen = New-Object System.Drawing.Pen([System.Drawing.Color]::White, 2)
    $g.DrawEllipse($pen, 1, 1, 30, 30)

    $pen.Dispose()
    $dotBrush.Dispose()
    $bgBrush.Dispose()
    $g.Dispose()

    $hIcon = $bmp.GetHicon()
    $icon = [System.Drawing.Icon]::FromHandle($hIcon)
    return $icon
}

$script:IconRunning = New-StatusIcon -FillColor ([System.Drawing.Color]::FromArgb(255, 52, 211, 153))
$script:IconStopped = New-StatusIcon -FillColor ([System.Drawing.Color]::FromArgb(255, 148, 163, 184))
$script:BridgeProcess = $null

$notifyIcon = New-Object System.Windows.Forms.NotifyIcon
$notifyIcon.Visible = $true

$menu = New-Object System.Windows.Forms.ContextMenuStrip
$itemStatus = $menu.Items.Add("상태: 확인 중...")
$itemStatus.Enabled = $false
[void]$menu.Items.Add("-")
$itemToggle = $menu.Items.Add("중지")
$itemRestart = $menu.Items.Add("재시작")
$itemLog = $menu.Items.Add("로그 보기")
$itemFolder = $menu.Items.Add("폴더 열기")
[void]$menu.Items.Add("-")
$itemExit = $menu.Items.Add("종료")

$notifyIcon.ContextMenuStrip = $menu

function Test-BridgeRunning {
    return ($null -ne $script:BridgeProcess -and -not $script:BridgeProcess.HasExited)
}

function Update-UI {
    if (Test-BridgeRunning) {
        $notifyIcon.Icon = $script:IconRunning
        $notifyIcon.Text = "agy-mcp Bridge (실행 중)"
        $itemStatus.Text = "상태: 실행 중 (PID $($script:BridgeProcess.Id))"
        $itemToggle.Text = "브릿지 중지"
    } else {
        $notifyIcon.Icon = $script:IconStopped
        $notifyIcon.Text = "agy-mcp Bridge (중지됨)"
        $itemStatus.Text = "상태: 중지됨"
        $itemToggle.Text = "브릿지 시작"
    }
}

function Start-Bridge {
    if (Test-BridgeRunning) { return }
    if (-not (Test-Path $PythonExe) -or -not (Test-Path $BridgeScript)) {
        [System.Windows.Forms.MessageBox]::Show("bridge.py 또는 .venv python을 찾을 수 없습니다.`n$BaseDir", "agy-mcp Bridge", [System.Windows.Forms.MessageBoxButtons]::OK, [System.Windows.Forms.MessageBoxIcon]::Error) | Out-Null
        return
    }
    $stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -Path $LogFile -Value "=== [$stamp] Bridge starting ===" -Encoding UTF8

    try {
        $proc = Start-Process `
            -FilePath $PythonExe `
            -ArgumentList @("-u", "`"$BridgeScript`"") `
            -WorkingDirectory $BaseDir `
            -WindowStyle Hidden `
            -RedirectStandardOutput $LogFile `
            -RedirectStandardError $ErrLogFile `
            -PassThru
        $script:BridgeProcess = $proc
    } catch {
        [System.Windows.Forms.MessageBox]::Show("브릿지 시작 실패: $($_.Exception.Message)", "agy-mcp Bridge", [System.Windows.Forms.MessageBoxButtons]::OK, [System.Windows.Forms.MessageBoxIcon]::Error) | Out-Null
    }
    Update-UI
}

function Stop-Bridge {
    if (Test-BridgeRunning) {
        try {
            Start-Process -FilePath "taskkill.exe" -ArgumentList @("/T", "/F", "/PID", "$($script:BridgeProcess.Id)") -WindowStyle Hidden -Wait | Out-Null
            $script:BridgeProcess.WaitForExit(3000) | Out-Null
        } catch {}
        $stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
        Add-Content -Path $LogFile -Value "=== [$stamp] Bridge stopped ===" -Encoding UTF8
    }
    $script:BridgeProcess = $null
    Update-UI
}

function Open-Log {
    if (-not (Test-Path $LogFile)) {
        New-Item -Path $LogFile -ItemType File -Force | Out-Null
    }
    Start-Process notepad.exe -ArgumentList "`"$LogFile`""
}

$itemToggle.Add_Click({
    if (Test-BridgeRunning) {
        Stop-Bridge
    } else {
        Start-Bridge
    }
})

$itemRestart.Add_Click({
    Stop-Bridge
    Start-Sleep -Milliseconds 300
    Start-Bridge
})

$itemLog.Add_Click({ Open-Log })
$notifyIcon.Add_DoubleClick({ Open-Log })

$itemFolder.Add_Click({
    Start-Process explorer.exe -ArgumentList "`"$BaseDir`""
})

$itemExit.Add_Click({
    $timer.Stop()
    Stop-Bridge
    $notifyIcon.Visible = $false
    $notifyIcon.Dispose()
    $mutex.ReleaseMutex()
    $mutex.Dispose()
    [System.Windows.Forms.Application]::Exit()
})

# Periodic check in case bridge exits unexpectedly
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 3000
$timer.Add_Tick({ Update-UI })
$timer.Start()

Start-Bridge
[System.Windows.Forms.Application]::Run()