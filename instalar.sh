#!/bin/bash
# instalar.sh — Deja el dashboard del fleet K1 Max corriendo en una Mac o Linux.
# Created by Arturo Rebolledo
#
# Uso:
#     curl -fsSL https://gist.githubusercontent.com/rebo04/518fd51fb74caec420f962d0d8d18be5/raw/instalar.sh | bash
# o si ya tienes el archivo:
#     bash instalar.sh
#
# Instala lo que falte, te autentica con GitHub, clona el repositorio y levanta
# el servidor. Se puede volver a correr sin problema.

set -u

REPO_SLUG="rebo04/k1max-fleet"
DESTINO="$HOME/k1max-fleet"

titulo() { printf '\n\033[36m==================================================\n  %s\n==================================================\033[0m\n' "$1"; }
ok()     { printf '  \033[32m[ok]\033[0m %s\n' "$1"; }
info()   { printf '  \033[90m...\033[0m %s\n' "$1"; }
aviso()  { printf '  \033[33m[!]\033[0m %s\n' "$1"; }
muere()  { printf '\n  \033[31m[ERROR]\033[0m %s\n\n' "$1"; exit 1; }

existe() { command -v "$1" >/dev/null 2>&1; }

# Detectar con qué se instalan cosas en esta máquina.
if existe brew;      then GESTOR="brew"
elif existe apt-get; then GESTOR="apt"
elif existe dnf;     then GESTOR="dnf"
else                      GESTOR=""
fi

instalar() {   # instalar <nombre-visible> <comando> <paquete-brew> <paquete-apt>
    local nombre="$1" comando="$2" pkg_brew="$3" pkg_apt="$4"
    if existe "$comando"; then ok "$nombre ya está instalado."; return; fi
    case "$GESTOR" in
        brew) info "Instalando $nombre con Homebrew…"; brew install "$pkg_brew" ;;
        apt)  info "Instalando $nombre con apt (pide tu contraseña)…"
              sudo apt-get update -qq && sudo apt-get install -y "$pkg_apt" ;;
        dnf)  info "Instalando $nombre con dnf (pide tu contraseña)…"
              sudo dnf install -y "$pkg_apt" ;;
        *)    muere "Falta $nombre y no encontré con qué instalarlo. Instálalo a mano." ;;
    esac
    existe "$comando" || muere "Se instaló $nombre pero el sistema no lo encuentra. Abre una terminal nueva y repite."
    ok "$nombre instalado."
}

titulo "Dashboard K1 Max — instalación automática"
echo "  Repositorio : $REPO_SLUG"
echo "  Carpeta     : $DESTINO"

# ------------------------------------------------------------------ 1. Programas
titulo "1 de 4 — Programas necesarios"
if existe python3; then ok "Python ya está instalado."
else instalar "Python" "python3" "python@3.12" "python3"; fi
instalar "Git"        "git" "git"       "git"
instalar "GitHub CLI" "gh"  "gh"        "gh"
existe ssh && ok "Cliente SSH presente." || aviso "No hay 'ssh': el dashboard va a funcionar, pero no podrá levantar Moonraker solo."

# -------------------------------------------------------------------- 2. GitHub
titulo "2 de 4 — Acceso a GitHub"
if gh auth status >/dev/null 2>&1; then
    ok "Ya hay una sesión de GitHub en esta máquina."
else
    echo
    aviso "El repositorio es privado, así que hay que iniciar sesión una sola vez."
    echo "      Elige:  GitHub.com  ->  HTTPS  ->  Login with a web browser"
    echo
    gh auth login || muere "No se completó el inicio de sesión en GitHub."
    gh auth status >/dev/null 2>&1 || muere "No se completó el inicio de sesión en GitHub."
    ok "Sesión iniciada."
fi
gh auth setup-git >/dev/null 2>&1 || true

# ------------------------------------------------------------------- 3. Archivos
titulo "3 de 4 — Descargando el proyecto"
if [ -d "$DESTINO/.git" ]; then
    info "Ya existe; actualizando…"
    git -C "$DESTINO" pull --ff-only || muere "No se pudo actualizar. ¿Hay cambios locales sin guardar?"
    ok "Actualizado."
else
    [ -e "$DESTINO" ] && muere "Ya existe $DESTINO y no es un clon de git. Muévela o bórrala y repite."
    gh repo clone "$REPO_SLUG" "$DESTINO" || muere "Falló la descarga del repositorio."
    ok "Descargado."
fi

# ------------------------------------------------------------------- 4. Arrancar
titulo "4 de 4 — Levantando el dashboard"
cd "$DESTINO" || muere "No se pudo entrar a $DESTINO"
echo
printf '  \033[32mYa quedó. Abajo sale la dirección para compartir en el taller.\033[0m\n'
printf '  \033[33mDEJA ESTA VENTANA ABIERTA. Ctrl+C para detener.\033[0m\n'
echo
echo "  La próxima vez basta con:  cd $DESTINO && python3 dashboard/server.py"
echo

exec python3 dashboard/server.py
