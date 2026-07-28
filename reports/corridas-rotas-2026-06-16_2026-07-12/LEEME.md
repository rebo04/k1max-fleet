# Corridas rotas: 2026-06-16 → 2026-07-12

Created by Arturo Rebolledo

## Qué son estos archivos

CSVs con **solo el encabezado, cero filas**. No significan "no se imprimió
nada esos días" — significan que la extracción falló y nadie se enteró.

## Qué pasó

`extract_print_history.py` y `extract_range_scrap.py` tenían su propia lista
de IPs hardcodeada, separada de `inventory.ini`. El DHCP del taller reasignó
las direcciones del fleet y esa lista quedó apuntando a IPs que ya no eran
de ninguna impresora. Cada corrida nocturna alcanzaba 0/13 impresoras,
escribía un CSV con solo encabezado y **salía con código 0** — es decir,
launchd la registraba como exitosa. Un archivo vacío es indistinguible de un
día real sin producción, así que el fallo pasó 42 días sin detectarse.

## Qué se arregló (2026-07-28)

- `inventory.ini` es ahora la única fuente de direcciones; los scripts la
  leen vía `scripts/fleet_inventory.py`. Ya no hay dos listas que se
  desincronicen.
- Si **ninguna** impresora responde, la corrida ahora **no escribe nada** y
  sale con código 1, con un mensaje `!!! FATAL` en `cron.log`.
- Si algunas responden y otras no, se escribe el dato pero con una línea
  `WARNING` visible.

## Qué se recuperó y qué no

Moonraker guarda su propio historial en la impresora, así que se pudo
re-extraer hacia atrás:

- **2026-07-13 → 2026-07-27: RECUPERADO.** Las 4 impresoras vivas conservaban
  historial que cubre ese rango. Esos CSVs ya tienen datos reales.
- **2026-06-16 → 2026-07-12: PERDIDO.** Solo K1Max-1 conserva historial tan
  atrás (hasta 2026-05-25). Rellenar el rango con solo esa impresora habría
  producido un dato peor que ninguno: las otras tres aparecerían como
  "alcanzables con 0 trabajos", o sea ociosas, cuando en realidad es que su
  historial ya rotó. Por eso se dejó vacío en vez de inventarlo.

Las filas correspondientes a estos 25 días también se eliminaron de
`daily_summary.csv` (eran filas con `reachable=no` en todas las impresoras,
que contaminaban cualquier promedio o gráfica de tendencia).

Si algún día hace falta el dato de junio, la única fuente que queda es el
historial de K1Max-1 (`http://172.36.6.11:7125/server/history/list`), con la
advertencia de que cubre 1 de 11 impresoras.
