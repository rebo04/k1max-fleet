#!/bin/bash
# instalar.sh — Deja el dashboard del fleet K1 Max corriendo en una Mac o Linux.
# Created by Arturo Rebolledo
#
# Uso:
#     curl -fsSL .../instalar.sh -o /tmp/k1max.sh && bash /tmp/k1max.sh
# o si ya tienes el archivo:
#     bash instalar.sh
#
# OJO con "curl ... | bash": al mandarlo por una tubería, la entrada estándar
# del script ES el script, así que 'gh auth login' no puede leer lo que teclees
# y el login falla de formas confusas. Por eso se descarga a un archivo primero.
# Si aun así llega por tubería, más abajo se detecta y se avisa.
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

# Si nos ejecutaron con "curl | bash", stdin es el propio script y cualquier
# pregunta interactiva se rompe. Intentar reengancharse a la terminal.
# No se falla aquí: si ya hay sesión de GitHub no hace falta teclear nada, y
# entonces una corrida sin terminal (cron, servicio) es perfectamente válida.
# El único paso que de verdad exige terminal avisa por su cuenta, más abajo.
INTERACTIVO=1
if [ ! -t 0 ]; then
    if [ -e /dev/tty ] && (exec </dev/tty) 2>/dev/null; then
        exec </dev/tty
    else
        INTERACTIVO=0
    fi
fi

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

# GitHub CLI necesita su propio camino: NO viene en los repos de Debian, Ubuntu
# ni Kali ("E: Unable to locate package gh"). Se intentan varias vías, de la más
# limpia (repo oficial, con actualizaciones futuras) a la más universal (bajar
# el binario suelto, que funciona en cualquier distro sin tocar repositorios).
instalar_gh() {
    if existe gh; then ok "GitHub CLI ya está instalado."; return; fi

    if [ "$GESTOR" = "brew" ]; then
        info "Instalando GitHub CLI con Homebrew…"
        brew install gh && existe gh && { ok "GitHub CLI instalado."; return; }
    fi

    if [ "$GESTOR" = "apt" ]; then
        info "Instalando GitHub CLI desde el repositorio oficial de GitHub…"
        sudo mkdir -p -m 755 /etc/apt/keyrings 2>/dev/null
        if curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
             | sudo tee /etc/apt/keyrings/githubcli-archive-keyring.gpg >/dev/null; then
            sudo chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
            echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
                | sudo tee /etc/apt/sources.list.d/github-cli.list >/dev/null
            sudo apt-get update -qq && sudo apt-get install -y gh
        fi
        existe gh && { ok "GitHub CLI instalado."; return; }
    fi

    if [ "$GESTOR" = "dnf" ]; then
        info "Instalando GitHub CLI desde el repositorio oficial…"
        sudo dnf install -y 'dnf-command(config-manager)' >/dev/null 2>&1
        sudo dnf config-manager --add-repo https://cli.github.com/packages/rpm/gh-cli.repo >/dev/null 2>&1
        sudo dnf install -y gh
        existe gh && { ok "GitHub CLI instalado."; return; }
    fi

    if existe snap; then
        info "Intentando con snap…"
        sudo snap install gh && existe gh && { ok "GitHub CLI instalado."; return; }
    fi

    # Último recurso, sin depender de ningún gestor de paquetes: el binario
    # oficial de las releases públicas de GitHub, a /usr/local/bin.
    info "Descargando el binario oficial de GitHub CLI…"
    local arch tmp ver url
    case "$(uname -m)" in
        x86_64|amd64) arch="amd64" ;;
        aarch64|arm64) arch="arm64" ;;
        armv7l) arch="armv6" ;;
        *) muere "No reconozco la arquitectura $(uname -m). Instala GitHub CLI a mano: https://cli.github.com" ;;
    esac
    ver=$(curl -fsSL https://api.github.com/repos/cli/cli/releases/latest \
          | sed -n 's/.*"tag_name": *"v\([^"]*\)".*/\1/p' | head -1)
    [ -n "$ver" ] || muere "No pude averiguar la última versión de GitHub CLI. ¿Hay internet?"
    tmp=$(mktemp -d)
    url="https://github.com/cli/cli/releases/download/v${ver}/gh_${ver}_linux_${arch}.tar.gz"
    if curl -fsSL "$url" -o "$tmp/gh.tgz" && tar -xzf "$tmp/gh.tgz" -C "$tmp"; then
        sudo install -m 755 "$tmp"/gh_*/bin/gh /usr/local/bin/gh
        rm -rf "$tmp"
    fi
    existe gh || muere "No se pudo instalar GitHub CLI. Instálalo a mano: https://cli.github.com"
    ok "GitHub CLI instalado (binario en /usr/local/bin/gh)."
}

titulo "Dashboard K1 Max — instalación automática"
echo "  Repositorio : $REPO_SLUG"
echo "  Carpeta     : $DESTINO"

# ------------------------------------------------------------------ 1. Programas
titulo "1 de 4 — Programas necesarios"
if existe python3; then ok "Python ya está instalado."
else instalar "Python" "python3" "python@3.12" "python3"; fi
instalar "Git" "git" "git" "git"
existe curl || instalar "curl" "curl" "curl" "curl"
instalar_gh
existe ssh && ok "Cliente SSH presente." || aviso "No hay 'ssh': el dashboard va a funcionar, pero no podrá levantar Moonraker solo."

# -------------------------------------------------------------------- 2. GitHub
titulo "2 de 4 — Acceso a GitHub"
if gh auth status >/dev/null 2>&1; then
    ok "Ya hay una sesión de GitHub en esta máquina."
else
    if [ "$INTERACTIVO" = "0" ]; then
        muere "$(printf 'Hay que iniciar sesión en GitHub y este script no tiene terminal
  (lo mandaste por una tubería). Descárgalo primero y córrelo:

    curl -fsSL %s -o /tmp/k1max.sh && bash /tmp/k1max.sh' \
  "https://gist.githubusercontent.com/rebo04/518fd51fb74caec420f962d0d8d18be5/raw/instalar.sh")"
    fi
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
