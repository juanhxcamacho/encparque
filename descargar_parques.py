# -*- coding: utf-8 -*-
"""
Descarga fotos de parques del IDRD (Sistema Distrital de Parques) para un juego estilo GeoGuessr.

Toma los parques en el orden de la lista (OBJECTID) y se salta los que no tienen foto.
Es incremental: cada vez que lo corres, sigue después del último parque que ya bajó.

Uso:
  python descargar_parques.py              -> agrega 300 parques más
  python descargar_parques.py 100          -> agrega 100 parques más

Salida (en esta carpeta):
  parques.json      lista de parques: id, nombre, localidad, tipo, lat, lon, foto
  fotos/<ID>.jpg    una foto por parque, reducida (lado mayor 1280 px)
  parques.js        la misma lista para el juego (index.html)
  descarga_log.txt  registro de lo que se bajó o falló

Para quitar una foto del juego: en parques.json agrega al parque  "excluido": "motivo"  (no lo borres,
asi la descarga no lo vuelve a bajar) y corre:  python descargar_parques.py --solo-js
"""
import json, os, sys, time, io, urllib.request, urllib.parse
from PIL import Image, ImageOps

SERV = "https://visorsrv.idrd.gov.co/srv/rest/services/ParquesIDRD/Parques/MapServer/0"
AQUI = os.path.dirname(os.path.abspath(__file__))
FOTOS = os.path.join(AQUI, "fotos")
LISTA = os.path.join(AQUI, "parques.json")
LOG = os.path.join(AQUI, "descarga_log.txt")
LADO_MAX = 1280
CALIDAD = 75
LOTE = 50


def log(m):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + m
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def pedir(url, params=None, json_=True, intentos=3):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    for k in range(intentos):
        try:
            with urllib.request.urlopen(url, timeout=90) as r:
                data = r.read()
            return json.loads(data) if json_ else data
        except Exception as e:
            if k == intentos - 1:
                raise
            time.sleep(3 * (k + 1))


def centroide(rings):
    """Centroide del anillo mas grande (lon, lat)."""
    mejor, area_mejor = None, -1
    for ring in rings:
        a = cx = cy = 0.0
        for (x0, y0), (x1, y1) in zip(ring, ring[1:]):
            c = x0 * y1 - x1 * y0
            a += c; cx += (x0 + x1) * c; cy += (y0 + y1) * c
        if a == 0:
            continue
        a /= 2
        if abs(a) > area_mejor:
            area_mejor = abs(a); mejor = (cx / (6 * a), cy / (6 * a))
    if mejor is None:
        xs = [p[0] for r in rings for p in r]; ys = [p[1] for r in rings for p in r]
        mejor = (sum(xs) / len(xs), sum(ys) / len(ys))
    return mejor


def guardar(parques):
    """parques.json (para revisar) y parques.js (lo lee el juego, index.html, sin servidor)."""
    json.dump(parques, open(LISTA, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    with open(os.path.join(AQUI, "parques.js"), "w", encoding="utf-8") as f:
        jugables = [p for p in parques if not p.get("excluido")]   # "excluido": motivo -> no sale en el juego
        f.write("window.PARQUES = " + json.dumps(jugables, ensure_ascii=False) + ";\n")


def main():
    if "--solo-js" in sys.argv:          # regenera parques.js a partir de parques.json (p. ej. tras editarlo a mano)
        guardar(json.load(open(LISTA, encoding="utf-8"))); print("parques.js actualizado"); return
    cantidad = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    os.makedirs(FOTOS, exist_ok=True)
    parques = json.load(open(LISTA, encoding="utf-8")) if os.path.exists(LISTA) else []
    ultimo = max((p["objectid"] for p in parques), default=0)
    log("=== Inicio: %d parques ya descargados, ultimo OBJECTID %d, se agregan %d" % (len(parques), ultimo, cantidad))

    ids = sorted(pedir(SERV + "/query", {"where": "OBJECTID > %d" % ultimo, "returnIdsOnly": "true", "f": "json"})["objectIds"] or [])
    nuevos = 0
    for i in range(0, len(ids), LOTE):
        if nuevos >= cantidad:
            break
        bloque = ids[i:i + LOTE]
        adj = pedir(SERV + "/queryAttachments", {"objectIds": ",".join(map(str, bloque)), "f": "json"})
        fotos = {}
        for g in adj.get("attachmentGroups", []):
            imgs = [a for a in g["attachmentInfos"] if (a.get("contentType") or "").startswith("image/")]
            if imgs:
                fotos[g["parentObjectId"]] = imgs[0]["id"]
        if not fotos:
            continue
        feats = pedir(SERV + "/query", {
            "objectIds": ",".join(map(str, sorted(fotos))), "outFields": "OBJECTID,ID_PARQUE,NOMBRE_PARQ,LOCNOMBRE,TIPOPARQUE",
            "returnGeometry": "true", "outSR": "4326", "f": "json"})["features"]
        for f in sorted(feats, key=lambda f: f["attributes"]["OBJECTID"]):
            if nuevos >= cantidad:
                break
            at = f["attributes"]; oid = at["OBJECTID"]
            rings = (f.get("geometry") or {}).get("rings")
            if not rings:
                log("   sin geometria: OBJECTID %d" % oid); continue
            pid = (at.get("ID_PARQUE") or str(oid)).strip().replace("/", "-")
            if any(p["id"] == pid for p in parques):     # mismo parque en varios poligonos: solo una vez
                continue
            archivo = "fotos/%s.jpg" % pid
            try:
                data = pedir("%s/%d/attachments/%d" % (SERV, oid, fotos[oid]), json_=False)
                im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
                im.thumbnail((LADO_MAX, LADO_MAX))
                im.save(os.path.join(AQUI, archivo), quality=CALIDAD, optimize=True)
            except Exception as e:
                log("   ERROR foto OBJECTID %d: %s" % (oid, e)); continue
            lon, lat = centroide(rings)
            parques.append({"objectid": oid, "id": pid, "nombre": (at.get("NOMBRE_PARQ") or "").strip(),
                            "localidad": (at.get("LOCNOMBRE") or "").strip(), "tipo": (at.get("TIPOPARQUE") or "").strip(),
                            "lat": round(lat, 6), "lon": round(lon, 6), "foto": archivo})
            nuevos += 1
        guardar(parques)
        log("   %d/%d nuevos (hasta OBJECTID %d)" % (nuevos, cantidad, bloque[-1]))

    peso = sum(os.path.getsize(os.path.join(AQUI, p["foto"])) for p in parques if os.path.exists(os.path.join(AQUI, p["foto"])))
    log("=== Fin: %d nuevos, %d en total, fotos %.1f MB" % (nuevos, len(parques), peso / 1e6))


if __name__ == "__main__":
    main()
