#!/bin/bash
# Doble clic en Finder para levantar el dashboard del fleet.
# Created by Arturo Rebolledo
cd "$(dirname "$0")/.." || exit 1
echo "Iniciando el dashboard del fleet K1 Max..."
echo "Deja esta ventana abierta mientras lo uses. Ctrl+C para detener."
echo
exec python3 dashboard/server.py "$@"
