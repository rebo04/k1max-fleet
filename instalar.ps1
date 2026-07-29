# instalar.ps1 — Deja el dashboard del fleet K1 Max corriendo en una PC nueva.
# Created by Arturo Rebolledo
#
# Uso (PowerShell, no CMD):
#     irm https://gist.githubusercontent.com/rebo04/518fd51fb74caec420f962d0d8d18be5/raw/instalar.ps1 | iex
# o si ya tienes el archivo:
#     powershell -ExecutionPolicy Bypass -File instalar.ps1
#
# Instala lo que falte (Python, Git, GitHub CLI, cliente OpenSSH), te autentica
# con GitHub, clona el repositorio y levanta el servidor. Se puede volver a
# correr sin problema: lo que ya está, lo deja.

$ErrorActionPreference = "Stop"
$RepoSlug = "rebo04/k1max-fleet"
$Destino  = Join-Path $HOME "k1max-fleet"

function Titulo($t) {
    Write-Host ""
    Write-Host "==================================================" -ForegroundColor Cyan
    Write-Host "  $t" -ForegroundColor Cyan
    Write-Host "==================================================" -ForegroundColor Cyan
}
function Ok($t)    { Write-Host "  [ok] $t" -ForegroundColor Green }
function Info($t)  { Write-Host "  ... $t" -ForegroundColor Gray }
function Aviso($t) { Write-Host "  [!] $t" -ForegroundColor Yellow }
function Muere($t) {
    Write-Host ""
    Write-Host "  [ERROR] $t" -ForegroundColor Red
    Write-Host ""
    Read-Host "  Enter para cerrar"
    exit 1
}

# winget deja los ejecutables nuevos en el PATH del sistema, pero esta ventana
# ya arrancó con el PATH viejo. Sin esto, "python" sigue sin existir aunque
# acabe de instalarse.
function RefrescarPath {
    $m = [System.Environment]::GetEnvironmentVariable("Path", "Machine")
    $u = [System.Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$m;$u"
}

function Existe($cmd) {
    RefrescarPath
    return [bool](Get-Command $cmd -ErrorAction SilentlyContinue)
}

# Windows trae un "python.exe" falso que solo abre la Microsoft Store. Existe en
# el PATH, así que un Get-Command lo da por bueno y el script se saltaría la
# instalación de verdad. La única prueba confiable es ejecutarlo.
function PythonReal {
    foreach ($c in @("py", "python")) {
        if (-not (Existe $c)) { continue }
        try {
            $v = & $c --version 2>&1
            if ($LASTEXITCODE -eq 0 -and "$v" -match "Python 3\.(\d+)") {
                if ([int]$Matches[1] -ge 8) { return $c }
            }
        } catch { }
    }
    return $null
}

function Instalar($nombre, $wingetId, $comando) {
    if (Existe $comando) { Ok "$nombre ya está instalado."; return }
    if (-not (Existe "winget")) {
        Muere ("Falta $nombre y esta PC no tiene winget para instalarlo solo.`n" +
               "  Instálalo a mano y vuelve a correr este script.")
    }
    Info "Instalando $nombre (puede tardar un par de minutos)…"
    winget install -e --id $wingetId --accept-source-agreements --accept-package-agreements --silent | Out-Null
    RefrescarPath
    if (-not (Existe $comando)) {
        Muere ("Se instaló $nombre pero Windows todavía no lo ve.`n" +
               "  CIERRA esta ventana, abre PowerShell de nuevo y repite el comando.")
    }
    Ok "$nombre instalado."
}

Titulo "Dashboard K1 Max — instalación automática"
Write-Host "  Repositorio : $RepoSlug"
Write-Host "  Carpeta     : $Destino"

# ---------------------------------------------------------------- 1. Programas
Titulo "1 de 4 — Programas necesarios"

$py = PythonReal
if ($py) {
    Ok "Python ya está instalado (con '$py')."
} else {
    if (-not (Existe "winget")) {
        Muere ("Falta Python y esta PC no tiene winget.`n" +
               "  Instálalo de https://www.python.org/downloads/ marcando`n" +
               "  'Add python.exe to PATH', y vuelve a correr esto.")
    }
    Info "Instalando Python (puede tardar un par de minutos)…"
    winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements --silent | Out-Null
    RefrescarPath
    $py = PythonReal
    if (-not $py) {
        Muere ("Se instaló Python pero Windows todavía no lo ve.`n" +
               "  CIERRA esta ventana, abre PowerShell de nuevo y repite el comando.")
    }
    Ok "Python instalado."
}

Instalar "Git"        "Git.Git"    "git"
Instalar "GitHub CLI" "GitHub.cli" "gh"

# El cliente OpenSSH es lo que permite reparar Moonraker solo. Instalarlo
# requiere admin; si no lo hay, el dashboard igual sirve, solo que sin reparar.
if (Existe "ssh") {
    Ok "Cliente OpenSSH presente."
} else {
    Info "Activando el cliente OpenSSH…"
    try {
        Add-WindowsCapability -Online -Name OpenSSH.Client~~~~0.0.1.0 -ErrorAction Stop | Out-Null
        RefrescarPath
        Ok "Cliente OpenSSH activado."
    } catch {
        Aviso ("No se pudo activar el cliente OpenSSH (necesita permisos de administrador).`n" +
               "      El dashboard va a funcionar, pero NO podrá levantar Moonraker solo.`n" +
               "      Para arreglarlo después: abre PowerShell COMO ADMINISTRADOR y corre`n" +
               "      Add-WindowsCapability -Online -Name OpenSSH.Client~~~~0.0.1.0")
    }
}

# ------------------------------------------------------------------ 2. GitHub
Titulo "2 de 4 — Acceso a GitHub"
$autenticado = $false
try {
    gh auth status 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) { $autenticado = $true }
} catch { }

if ($autenticado) {
    Ok "Ya hay una sesión de GitHub en esta PC."
} else {
    Write-Host ""
    Aviso "El repositorio es privado, así que hay que iniciar sesión una sola vez."
    Write-Host "      Se va a abrir el navegador. Elige:  GitHub.com  ->  HTTPS  ->  Login with a web browser"
    Write-Host ""
    gh auth login
    gh auth status 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { Muere "No se completó el inicio de sesión en GitHub." }
    Ok "Sesión iniciada."
}
gh auth setup-git 2>&1 | Out-Null   # que git use las credenciales de gh

# ----------------------------------------------------------------- 3. Archivos
Titulo "3 de 4 — Descargando el proyecto"
if (Test-Path (Join-Path $Destino ".git")) {
    Info "Ya existe; actualizando…"
    git -C $Destino pull --ff-only
    Ok "Actualizado."
} else {
    if (Test-Path $Destino) {
        Muere ("Ya existe la carpeta $Destino pero no es un clon de git.`n" +
               "  Muévela o bórrala y vuelve a correr esto.")
    }
    gh repo clone $RepoSlug $Destino
    if ($LASTEXITCODE -ne 0) { Muere "Falló la descarga del repositorio." }
    Ok "Descargado."
}

# ---------------------------------------------------------------- 4. Arrancar
Titulo "4 de 4 — Levantando el dashboard"
Set-Location $Destino

if (-not $py) { $py = PythonReal }
if (-not $py) { Muere "No encontré un Python funcional para arrancar el servidor." }
Write-Host ""
Write-Host "  Ya quedó. Abajo sale la dirección para compartir en el taller." -ForegroundColor Green
Write-Host "  DEJA ESTA VENTANA ABIERTA. Ctrl+C para detener." -ForegroundColor Yellow
Write-Host ""
Write-Host "  La próxima vez no hace falta repetir todo esto: solo haz doble clic en"
Write-Host "  $Destino\dashboard\iniciar-dashboard.bat"
Write-Host ""

& $py "dashboard\server.py"
