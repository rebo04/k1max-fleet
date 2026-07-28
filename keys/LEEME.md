# Llaves SSH del fleet

Created by Arturo Rebolledo

`id_rsa_k1max` es la llave privada que abre root en las nueve impresoras K1 Max.
Viene incluida a propósito: los operadores de Telamon necesitan que el dashboard
pueda levantar Moonraker solo, y copiar archivos a mano en cada PC era un paso
que se iba a olvidar.

## Por eso este repositorio es PRIVADO

Mientras esta llave esté aquí, **el repositorio no puede volverse público**.
Una llave privada en un repo público la levantan bots automatizados en minutos,
y rotarla después no sirve: queda en el historial de git y en cualquier copia
que ya se haya hecho.

Si algún día hace falta publicar el código, primero hay que sacar esta carpeta
del historial completo (`git filter-repo`), no solo borrar el archivo.

## Cómo se usa

No hay que hacer nada. La primera vez que corre el dashboard o
`scripts/fix_moonraker.py`, la llave se copia sola a `~/.ssh/id_rsa_k1max` con
permisos 600.

Ese paso es necesario, no cosmético: `git clone` escribe los archivos con
permisos 644, y OpenSSH se niega a usar una llave privada que otros usuarios
puedan leer (*"UNPROTECTED PRIVATE KEY FILE"*).

Para usar otra llave, apunta la variable de entorno `K1MAX_SSH_KEY` a su ruta.

## Si hay que rotarla

1. Generar una nueva: `ssh-keygen -t rsa -b 4096 -f id_rsa_k1max_nueva`
   (RSA obligatorio — el dropbear 2019.78 de estas impresoras no soporta Ed25519)
2. Empujar la pública a las nueve. `ssh-copy-id` **no funciona** en este firmware
   porque busybox no trae `sftp-server`; hay que pasarla con `cat`:
   ```
   cat keys/id_rsa_k1max_nueva.pub | ssh -i keys/id_rsa_k1max \
     -o PubkeyAcceptedAlgorithms=+ssh-rsa root@<ip> \
     'cat >> /root/.ssh/authorized_keys'
   ```
3. Reemplazar los archivos de esta carpeta y borrar `~/.ssh/id_rsa_k1max` en cada
   PC para que se reinstale la nueva.
