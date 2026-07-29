# Cómo levantar el dashboard en otra PC

Created by Arturo Rebolledo

---

## LO RÁPIDO: un solo comando

**Windows** — abre **PowerShell** (tecla Windows, escribe `powershell`, Enter) y pega:

```powershell
irm https://gist.githubusercontent.com/rebo04/518fd51fb74caec420f962d0d8d18be5/raw/instalar.ps1 | iex
```

**Mac o Linux** — abre la Terminal y pega:

```bash
curl -fsSL https://gist.githubusercontent.com/rebo04/518fd51fb74caec420f962d0d8d18be5/raw/instalar.sh -o /tmp/k1max.sh && bash /tmp/k1max.sh
```

Eso instala lo que falte (Python, Git, GitHub CLI, cliente SSH), te pide iniciar
sesión en GitHub **una sola vez**, descarga el proyecto y levanta el dashboard.
Al final imprime la dirección para compartir en el taller.

Lo único que tienes que hacer tú es el login de GitHub cuando se abra el
navegador: elige **GitHub.com → HTTPS → Login with a web browser**.

Se puede volver a correr las veces que quieras: lo que ya está instalado lo deja
como está y solo actualiza el proyecto.

> Si Windows bloquea el script por la política de ejecución, corre esto antes:
> `Set-ExecutionPolicy -Scope Process Bypass -Force`

---

## Lo mismo, pero paso a paso

Por si algo falla y quieres hacerlo a mano.

El dashboard corre en **una sola PC** y todos los demás lo abren desde su
navegador. Esa PC tiene que estar:

- conectada a la misma red que las impresoras (la de `172.36.x.x`), y
- encendida mientras alguien quiera usar el dashboard.

No tiene que ser una computadora potente. Cualquier PC de oficina, una laptop
vieja o una Raspberry Pi sirven.

---

## Paso 1 — Instalar Python

**Windows:** descarga Python de <https://www.python.org/downloads/> y, en la
primera pantalla del instalador, **marca la casilla "Add python.exe to PATH"**.
Es el error más común: si no la marcas, nada de lo demás funciona.

**Linux:** ya viene. Si no: `sudo apt install python3 git`

**Mac:** ya viene.

Para comprobar que quedó, abre una terminal (en Windows: tecla Windows, escribe
`cmd`, Enter) y escribe:

```
py --version
```

En Linux/Mac es `python3 --version`. Debe responder algo como `Python 3.11.x`.
Cualquier versión 3.8 o mayor sirve.

**No hay que instalar nada más.** Ni `pip install`, ni librerías, ni Node.
El servidor usa solo lo que Python ya trae.

---

## Paso 2 — Bajar los archivos

### Opción A: descargar el ZIP (la más simple)

1. Abre <https://github.com/rebo04/k1max-fleet>
2. Botón verde **Code** → **Download ZIP**
3. Descomprime el ZIP donde quieras, por ejemplo `C:\k1max-fleet`

### Opción B: con git (permite actualizar después con un comando)

```
git clone https://github.com/rebo04/k1max-fleet.git
```

Para actualizar más adelante: `git pull`

> **El repositorio es privado**, así que las dos opciones piden iniciar sesión
> con una cuenta de GitHub que tenga acceso. Con git, lo más simple es instalar
> [GitHub CLI](https://cli.github.com/) y correr `gh auth login` una vez en esa
> PC; después `git clone` y `git pull` funcionan sin volver a preguntar.
>
> Es privado porque trae la llave SSH de las impresoras dentro (paso 5).

---

## Paso 3 — Arrancarlo

**Windows:** entra a la carpeta `dashboard` y haz **doble clic en
`iniciar-dashboard.bat`**.

**Linux/Mac:** abre una terminal en la carpeta y corre:

```
python3 dashboard/server.py
```

Se abre una ventana negra que muestra algo así:

```
==============================================================
  K1 Max Fleet Dashboard — Created by Arturo Rebolledo
==============================================================
  Impresoras en inventory.ini : 9
  Abre en esta Mac            : http://localhost:8420
  Compartir en el taller      : http://172.36.6.97:8420
  Auto-reparar Moonraker      : SÍ
  Ctrl+C para detener.
==============================================================
```

**Esa ventana negra tiene que quedarse abierta.** Si la cierras, el dashboard se
apaga. Minimízala, no la cierres.

La primera vez, Windows preguntará si permites que Python acepte conexiones.
**Di que sí**, o nadie más en el taller podrá abrir el dashboard.

---

## Paso 4 — Abrirlo

En esa misma PC: <http://localhost:8420>

Desde cualquier otra computadora o celular del taller: la dirección que dice
**"Compartir en el taller"**, por ejemplo `http://172.36.6.97:8420`.
Ese número cambia según la PC donde lo levantes — usa el que te imprima a ti.

---

## Paso 5 — La llave SSH: ya viene incluida

**No tienes que hacer nada.** La llave que abre las impresoras viene dentro del
repositorio (`keys/id_rsa_k1max`) y se instala sola la primera vez que arrancas
el dashboard. Verás una línea así:

```
[setup] Llave SSH instalada en C:\Users\tu_usuario\.ssh\id_rsa_k1max (desde el repo).
```

Por eso **este repositorio es privado** y no puede volverse público: una llave
privada en un repo público la levantan bots en minutos. Ver `keys/LEEME.md`.

**Solo en Windows** hay que activar el cliente SSH una vez:
**Configuración → Aplicaciones → Características opcionales → Agregar →
Cliente OpenSSH**. Sin eso el dashboard funciona, pero no podrá reparar
Moonraker.

Cuando arranque, la ventana debe decir `Auto-reparar Moonraker : SÍ` **sin**
ningún aviso debajo.

---

## Que arranque solo al prender la PC

Mientras alguien tenga que hacer doble clic, el dashboard se va a caer cada vez
que reinicien la máquina. Para dejarlo permanente:

### Windows — Programador de tareas

1. Tecla Windows → escribe `Programador de tareas` → Enter
2. **Crear tarea** (no "tarea básica")
3. Pestaña *General*: ponle nombre, y marca
   **"Ejecutar tanto si el usuario inició sesión como si no"**
4. Pestaña *Desencadenadores* → **Nuevo** → "Al iniciar el equipo"
5. Pestaña *Acciones* → **Nuevo** → Programa: `py`
   → Argumentos: `dashboard\server.py`
   → Iniciar en: `C:\k1max-fleet` (la carpeta donde lo descomprimiste)
6. Aceptar

### Linux — systemd

Crea `/etc/systemd/system/k1max-dashboard.service`:

```ini
[Unit]
Description=K1 Max Fleet Dashboard
After=network.target

[Service]
Type=simple
User=TU_USUARIO
WorkingDirectory=/home/TU_USUARIO/k1max-fleet
ExecStart=/usr/bin/python3 dashboard/server.py
Restart=always

[Install]
WantedBy=multi-user.target
```

Después:

```
sudo systemctl enable --now k1max-dashboard
sudo systemctl status k1max-dashboard
```

---

## Si algo falla

| Qué ves | Qué pasa |
|---|---|
| `py no se reconoce como comando` | Python no quedó en el PATH. Reinstálalo marcando *"Add python.exe to PATH"*. |
| La página abre en esa PC pero no desde otras | El Firewall está bloqueando. Permite Python en la red privada. |
| Todas las impresoras salen en rojo | Esa PC no está en la red de las impresoras. Verifica que su IP empiece con `172.36.` |
| Una sola sale en rojo | Le cambió la IP (córrígela con **Cambiar IP** en su tarjeta) o se le cayó Moonraker (lo repara solo). |
| `Address already in use` | Ya no pasa: el servidor busca solo el siguiente puerto libre y te dice cuál usó. |
| `E: Unable to locate package gh` | GitHub CLI no está en los repos de Debian/Ubuntu/Kali. El instalador ya agrega el repositorio oficial solo; si lo haces a mano, sigue <https://cli.github.com>. |
| El login de GitHub no acepta lo que tecleas | Mandaste el script por una tubería (`\| bash`). Descárgalo primero con `-o /tmp/k1max.sh` y córrelo con `bash /tmp/k1max.sh`. |

---

## Lo único que hay que mantener sincronizado

`inventory.ini` es donde viven las direcciones de las impresoras. Si alguien
corrige una IP desde el dashboard en la PC A, ese cambio queda **solo en la PC A**.

Para pasarlo a las demás, desde la PC A:

```
git add inventory.ini
git commit -m "Nueva IP de K1MAX7"
git push
```

Y en las otras: `git pull`

Si bajaste el ZIP en vez de usar git, copia el archivo `inventory.ini` a mano.
