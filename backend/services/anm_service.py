"""
Servicio de Consulta al Catastro Minero Oficial ANM (Colombia) — GeoAuV2
Con respaldo dual entre WebGIS ANM y Visor Público de Catastro Minero.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import math
import re
import ssl
from typing import Any, Dict, List, Optional, Tuple
import urllib.parse
import urllib.request

from shapely.geometry import box as shp_box, shape as shp_shape

from backend.config import (
    ANM_INDIGENA_URLS,
    ANM_RESERVA_URLS,
    ANM_SOLICITUDES_URLS,
    ANM_TITULOS_URLS,
    RUNAP_URLS,
)


class ANMService:
    @staticmethod
    def _is_in_colombia(bbox: List[float]) -> bool:
        c_lon = 0.5 * (bbox[0] + bbox[2])
        c_lat = 0.5 * (bbox[1] + bbox[3])
        return (-82.0 <= c_lon <= -66.5) and (-4.5 <= c_lat <= 13.8)

    @staticmethod
    def _expand_anm_surrounding_bbox(bbox: List[float]) -> List[float]:
        """Expande el cuadro de consulta ANM para visualizar también títulos mineros aledaños al sector."""
        min_lon, min_lat, max_lon, max_lat = [float(x) for x in bbox]
        span_lon = max(max_lon - min_lon, 0.002)
        span_lat = max(max_lat - min_lat, 0.002)
        pad_lon = min(max(span_lon * 1.15, 0.028), 0.09)
        pad_lat = min(max(span_lat * 1.15, 0.028), 0.09)
        return [
            round(min_lon - pad_lon, 6),
            round(min_lat - pad_lat, 6),
            round(max_lon + pad_lon, 6),
            round(max_lat + pad_lat, 6),
        ]

    @staticmethod
    def _clean_text(val: Any, default: str = "") -> str:
        if val is None:
            return default
        txt = re.sub(r"\s+", " ", str(val)).strip()
        if not txt or txt.lower() in ("none", "null", "n/a", "nan", "-"):
            return default
        return txt

    @staticmethod
    def _parse_anm_date(val: Any) -> Tuple[Optional[str], Optional[str], Optional[datetime]]:
        """Convierte fechas ANM (epoch ms o cadena) a (YYYY-MM-DD, DD/MM/YYYY, datetime UTC)."""
        if val is None:
            return None, None, None
        dt: Optional[datetime] = None
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            num = float(val)
            if math.isnan(num) or math.isinf(num):
                return None, None, None
            # ArcGIS devuelve milisegundos desde 1970-01-01 (pueden ser negativos para fechas pre-1970)
            if abs(num) > 1e10:
                ms = num
            else:
                ms = num * 1000.0
            try:
                dt = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=ms)
            except Exception:
                dt = None
        else:
            s = ANMService._clean_text(val)
            if not s:
                return None, None, None
            if re.fullmatch(r"-?\d+(?:\.\d+)?", s):
                return ANMService._parse_anm_date(float(s))
            for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%dT%H:%M:%S"):
                try:
                    dt = datetime.strptime(s[:19], fmt).replace(tzinfo=timezone.utc)
                    break
                except Exception:
                    continue
        if dt is None or dt.year < 1900 or dt.year > 2150:
            return None, None, None
        return dt.strftime("%Y-%m-%d"), dt.strftime("%d/%m/%Y"), dt

    @staticmethod
    def _format_identificacion(tipo_raw: Any, num_raw: Any) -> str:
        tipo_txt = ANMService._clean_text(tipo_raw)
        num_txt = ANMService._clean_text(num_raw)
        if not num_txt:
            return ""
        def _short_type(t: str) -> str:
            tu = t.upper().strip()
            if "NIT" in tu:
                return "NIT"
            if "CÉDULA DE CIUDADAN" in tu or "CEDULA DE CIUDADAN" in tu or tu.startswith("CC"):
                return "CC"
            if "EXTRANJER" in tu or tu.startswith("CE"):
                return "CE"
            if "PASAPORTE" in tu:
                return "PA"
            return t.strip()
        nums = [n.strip() for n in num_txt.split(",") if n.strip()]
        tipos = [_short_type(t) for t in tipo_txt.split(",") if t.strip()] if tipo_txt else []
        pairs: List[str] = []
        for idx, n in enumerate(nums):
            t_lbl = tipos[idx] if idx < len(tipos) else (tipos[0] if len(tipos) == 1 else "")
            pairs.append(f"{t_lbl} {n}".strip())
        return " · ".join(pairs)

    @staticmethod
    def _geometry_metrics(geom: Any) -> Tuple[float, float, Optional[float], Optional[float]]:
        """Retorna (area_ha_est, perimetro_km_est, centroide_lat, centroide_lon) desde geometría WGS84."""
        if geom is None or getattr(geom, "is_empty", True):
            return 0.0, 0.0, None, None
        try:
            rep = geom.representative_point()
            c_lat = round(float(rep.y), 6)
            c_lon = round(float(rep.x), 6)
            cos_lat = max(0.15, math.cos(math.radians(c_lat)))
            m_per_deg_lat = 110574.0
            m_per_deg_lon = 111320.0 * cos_lat
            area_ha = round((float(geom.area) * m_per_deg_lat * m_per_deg_lon) / 10000.0, 2)
            # Aproximación de perímetro en km
            perim_deg = float(geom.length)
            perim_km = round((perim_deg * 0.5 * (m_per_deg_lat + m_per_deg_lon)) / 1000.0, 2)
            return area_ha, perim_km, c_lat, c_lon
        except Exception:
            return 0.0, 0.0, None, None

    @staticmethod
    def build_license_ficha(feat: Dict[str, Any], geom: Any = None, kind: str = "titulo") -> Dict[str, Any]:
        """Construye la ficha estructurada completa de una licencia/solicitud ANM."""
        p = feat.get("properties") or {}
        scope = str(p.get("_geoau_scope") or "inside")
        is_nearby = scope == "nearby"

        if geom is None and feat.get("geometry"):
            try:
                geom = shp_shape(feat["geometry"])
                if not geom.is_valid:
                    geom = geom.buffer(0)
            except Exception:
                geom = None

        geom_area_ha, perim_km, c_lat, c_lon = ANMService._geometry_metrics(geom)

        raw_area = p.get("AREA_HA") if p.get("AREA_HA") is not None else p.get("AREA_HECTAREAS")
        try:
            area_ha = round(float(raw_area), 2) if raw_area is not None and float(raw_area) > 0 else geom_area_ha
        except Exception:
            area_ha = geom_area_ha
        area_km2 = round(area_ha / 100.0, 3) if area_ha > 0 else 0.0

        expediente = ANMService._clean_text(
            p.get("CODIGO_EXPEDIENTE") or p.get("NUMERO_EXPEDIENTE") or p.get("EXPEDIENTE"),
            "Sin código",
        )
        titular = ANMService._clean_text(
            p.get("NOMBRE_DE_TITULAR") or p.get("TITULAR") or p.get("NOMBRE_SOLICITANTE"),
            "Concesionario Minero Registrado",
        )
        titulares_list = [x.strip() for x in titular.split(",") if x.strip()]
        identificacion = ANMService._format_identificacion(
            p.get("TIPO_DE_IDENTIFICACION"),
            p.get("NUMERO_IDENTIFICACION"),
        )
        rmn_titular_id = ANMService._clean_text(
            p.get("IDENTIFICACION_TITULARES") or p.get("IDENTIFICACION_SOLICITANTE")
        )

        estado = ANMService._clean_text(p.get("ESTADO"), "Vigente" if kind == "titulo" else "En evaluación")
        estado_low = estado.lower()
        if any(k in estado_low for k in ("suspend", "tramit", "evaluaci", "solicitud", "prorroga", "prórroga")):
            estado_tone = "warn"
        elif any(k in estado_low for k in ("termin", "cancel", "caduc", "inactiv", "renunc")):
            estado_tone = "expired"
        else:
            estado_tone = "active"

        modalidad = ANMService._clean_text(p.get("MODALIDAD"), "Concesión / Título Minero ANM")
        etapa = ANMService._clean_text(
            p.get("ETAPA"),
            "Evaluación de solicitud" if kind == "solicitud" else "No especificada",
        )
        minerales = ANMService._clean_text(p.get("MINERALES"), "No especificado en capa pública")
        min_up = minerales.upper()
        has_gold = any(tok in min_up for tok in ("ORO", "AURIF", "AURÍF", "METALES PRECIOSOS", "PRECIO"))

        muni = ANMService._clean_text(p.get("MUNICIPIOS") or p.get("MUNICIPIO"))
        depto = ANMService._clean_text(p.get("DEPARTAMENTOS") or p.get("DEPARTAMENTO"))
        ubicacion = ", ".join([x for x in (muni, depto) if x]) or "Colombia (ANM)"
        par_oficina = ANMService._clean_text(p.get("GRUPO_DE_TRABAJO") or p.get("PAR"), "ANM Nacional")

        f_ins_iso, f_ins_disp, _ = ANMService._parse_anm_date(
            p.get("FECHA_DE_INSCRIPCION") or p.get("FECHA_DE_SOLICITUD") or p.get("FECHA_CONTRATO")
        )
        f_term_iso, f_term_disp, f_term_dt = ANMService._parse_anm_date(
            p.get("FECHA_TERMINACION") or p.get("FECHA_EXPIRACION")
        )

        now_utc = datetime.now(timezone.utc)
        vigencia_tone = "muted"
        if f_term_dt is not None:
            delta_days = (f_term_dt - now_utc).days
            if delta_days >= 0:
                years = delta_days // 365
                months = (delta_days % 365) // 30
                if years >= 1:
                    rem = f"{years} año{'s' if years != 1 else ''}" + (f" y {months} mes{'es' if months != 1 else ''}" if months > 0 else "")
                    vigencia_texto = f"Vigente · {rem} restantes"
                    vigencia_tone = "ok"
                elif months >= 1:
                    vigencia_texto = f"Próximo a vencer · {months} mes{'es' if months != 1 else ''} restantes"
                    vigencia_tone = "warn"
                else:
                    vigencia_texto = f"Próximo a vencer · {delta_days} días restantes"
                    vigencia_tone = "warn"
            else:
                past_days = abs(delta_days)
                past_years = past_days // 365
                past_months = (past_days % 365) // 30
                if past_years >= 1:
                    ago = f"{past_years} año{'s' if past_years != 1 else ''}"
                elif past_months >= 1:
                    ago = f"{past_months} mes{'es' if past_months != 1 else ''}"
                else:
                    ago = f"{past_days} días"
                vigencia_texto = f"Plazo cumplido hace {ago} (posible prórroga o liquidación en trámite ANM)"
                vigencia_tone = "warn"
        else:
            vigencia_texto = "Sin fecha de terminación registrada en RMN"

        pto_raw = ANMService._clean_text(p.get("PTO_PTI")).upper()
        if pto_raw in ("PTO", "PTI"):
            pto_label = f"Aprobado / Registrado ({pto_raw})"
            pto_ok: Optional[bool] = True
        elif pto_raw in ("S", "SI", "SÍ", "Y", "YES", "APROBADO"):
            pto_label = "Registrado / Aprobado"
            pto_ok = True
        elif pto_raw and pto_raw not in ("N", "NO"):
            pto_label = ANMService._clean_text(p.get("PTO_PTI"))
            pto_ok = True
        else:
            pto_label = "No registrado en capa pública RMN"
            pto_ok = False

        env_raw = ANMService._clean_text(p.get("INSTRUMENTO_AMBIENTAL")).upper()
        if env_raw in ("Y", "S", "SI", "SÍ", "YES"):
            env_label = "Registrado (Licencia Ambiental / PMA)"
            env_ok: Optional[bool] = True
        elif env_raw in ("N", "NO"):
            env_label = "No registrado en capa pública RMN"
            env_ok = False
        elif env_raw:
            env_label = ANMService._clean_text(p.get("INSTRUMENTO_AMBIENTAL"))
            env_ok = True
        else:
            env_label = "No reportado"
            env_ok = None

        etapa_low = etapa.lower()
        if estado_tone == "expired" or "suspend" in estado_low:
            operabilidad = "Título suspendido o con restricción jurídica — confirmar situación vigente en AnnA Minería."
        elif "explotaci" in etapa_low and pto_ok and env_ok:
            operabilidad = "En etapa de Explotación con PTO e Instrumento Ambiental registrados en RMN."
        elif "explotaci" in etapa_low and (not pto_ok or env_ok is False):
            missing = []
            if not pto_ok:
                missing.append("PTO/PTI")
            if env_ok is False:
                missing.append("Instrumento Ambiental")
            operabilidad = f"Etapa de Explotación, pero sin {' ni '.join(missing)} reportado en la capa pública ANM (verificar vigencia real)."
        elif "construcci" in etapa_low:
            operabilidad = "En etapa de Construcción y Montaje (requiere Licencia Ambiental vigente para inicio de extracción)."
        elif "exploraci" in etapa_low:
            operabilidad = "En etapa de Exploración (para pasar a explotación requiere aprobación de PTO y Licencia Ambiental)."
        else:
            operabilidad = f"Etapa: {etapa} · Verifique obligaciones, pólizas y regalías en el portal oficial AnnA Minería."

        return {
            "kind": kind,
            "expediente": expediente,
            "scope": scope,
            "scope_label": "Aledaño (alrededores del sector)" if is_nearby else "Superpuesto al área estudiada",
            "estado": estado,
            "estado_tone": estado_tone,
            "modalidad": modalidad,
            "etapa": etapa,
            "titular": titular,
            "titulares_count": max(1, len(titulares_list)),
            "identificacion": identificacion,
            "rmn_titular_id": rmn_titular_id,
            "minerales": minerales,
            "has_gold": has_gold,
            "area_ha": area_ha,
            "area_km2": area_km2,
            "perimeter_km": perim_km,
            "centroid_lat": c_lat,
            "centroid_lon": c_lon,
            "fecha_inscripcion": f_ins_iso,
            "fecha_inscripcion_display": f_ins_disp,
            "fecha_terminacion": f_term_iso,
            "fecha_terminacion_display": f_term_disp,
            "vigencia_texto": vigencia_texto,
            "vigencia_tone": vigencia_tone,
            "pto_pti": pto_label,
            "pto_ok": pto_ok,
            "instrumento_ambiental": env_label,
            "env_ok": env_ok,
            "operabilidad_resumen": operabilidad,
            "municipios": muni,
            "departamentos": depto,
            "ubicacion": ubicacion,
            "par_oficina": par_oficina,
            "object_id": p.get("OBJECTID"),
        }

    @staticmethod
    def _tag_anm_scope(
        features: List[Dict[str, Any]],
        roi_box: Any,
        kind: str = "titulo",
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Clasifica cada polígono ANM en intersectado (`inside`) vs. entorno (`nearby`) y adjunta su ficha rica."""
        inside: List[Dict[str, Any]] = []
        nearby: List[Dict[str, Any]] = []
        for feat in features:
            if not isinstance(feat, dict):
                continue
            props = dict(feat.get("properties") or {})
            geom_raw = feat.get("geometry")
            g = None
            is_inside = True
            if geom_raw:
                try:
                    g = shp_shape(geom_raw)
                    if not g.is_valid:
                        g = g.buffer(0)
                    is_inside = bool(roi_box.intersects(g))
                except Exception:
                    g = None
                    is_inside = True
            props["_geoau_scope"] = "inside" if is_inside else "nearby"
            tagged = {**feat, "properties": props}
            props["_geoau_ficha"] = ANMService.build_license_ficha(tagged, geom=g, kind=kind)
            if is_inside:
                inside.append(tagged)
            else:
                nearby.append(tagged)
        return inside, nearby

    @staticmethod
    def _fetch_anm_single(endpoint_url: str, bbox: List[float], timeout_sec: float = 3.8) -> List[Dict[str, Any]] | None:
        min_lon, min_lat, max_lon, max_lat = bbox
        params = {
            "geometry": f"{min_lon},{min_lat},{max_lon},{max_lat}",
            "geometryType": "esriGeometryEnvelope",
            "inSR": "4326",
            "outSR": "4326",
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": "*",
            "returnGeometry": "true",
            "resultRecordCount": "160",
            "f": "geojson",
        }
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

        try:
            url = f"{endpoint_url}/query?{urllib.parse.urlencode(params)}"
            req = urllib.request.Request(url, headers={"User-Agent": "GeoAuV2/2.2"})
            with urllib.request.urlopen(req, timeout=timeout_sec, context=ctx) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if "error" not in data and isinstance(data.get("features"), list):
                    return data["features"]
        except Exception:
            pass

        try:
            params["f"] = "json"
            url = f"{endpoint_url}/query?{urllib.parse.urlencode(params)}"
            req = urllib.request.Request(url, headers={"User-Agent": "GeoAuV2/2.2"})
            with urllib.request.urlopen(req, timeout=timeout_sec, context=ctx) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
                if "error" in raw:
                    return None
                feats: List[Dict[str, Any]] = []
                for f_raw in raw.get("features", []):
                    geom = f_raw.get("geometry") or {}
                    if "rings" in geom:
                        feats.append({
                            "type": "Feature",
                            "properties": f_raw.get("attributes") or {},
                            "geometry": {"type": "Polygon", "coordinates": geom["rings"]},
                        })
                return feats
        except Exception:
            return None

    @staticmethod
    def _fetch_anm_cascade(urls: List[str], bbox: List[float], timeout_sec: float = 3.8) -> List[Dict[str, Any]]:
        for url in urls:
            res = ANMService._fetch_anm_single(url, bbox, timeout_sec)
            if res is not None:
                return res
        return []

    @staticmethod
    def get_cadastre_data(bbox: List[float]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        if not ANMService._is_in_colombia(bbox):
            return (
                {
                    "status_summary": "Jurisdicción Internacional (Fuera de Catastro Minero ANM Colombia)",
                    "active_titles_count": 0,
                    "nearby_titles_count": 0,
                    "applications_count": 0,
                    "restricted_areas_count": 0,
                    "environmental_restrictions_count": 0,
                    "ethnic_restricted_count": 0,
                    "protected_areas_names": [],
                    "environmental_alert": "Fuera de cobertura RUNAP Colombia",
                    "titles_details": [],
                },
                {
                    "titulos_vigentes": {"type": "FeatureCollection", "features": []},
                    "solicitudes_vigentes": {"type": "FeatureCollection", "features": []},
                    "areas_protegidas_runap": {"type": "FeatureCollection", "features": []},
                    "zonas_restringidas": {"type": "FeatureCollection", "features": []},
                },
            )

        surround_bbox = ANMService._expand_anm_surrounding_bbox(bbox)
        roi_box = shp_box(float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))

        with ThreadPoolExecutor(max_workers=5) as ex:
            f_tit = ex.submit(ANMService._fetch_anm_cascade, ANM_TITULOS_URLS, surround_bbox, 3.8)
            f_sol = ex.submit(ANMService._fetch_anm_cascade, ANM_SOLICITUDES_URLS, surround_bbox, 3.6)
            f_res = ex.submit(ANMService._fetch_anm_cascade, ANM_RESERVA_URLS, bbox, 3.2)
            f_etn = ex.submit(ANMService._fetch_anm_cascade, ANM_INDIGENA_URLS, bbox, 3.2)
            f_run = ex.submit(ANMService._fetch_anm_cascade, RUNAP_URLS, bbox, 3.4)
            titulos_raw = f_tit.result()
            solicitudes_raw = f_sol.result()
            reservas = f_res.result()
            etnicas = f_etn.result()
            runap = f_run.result()

        titulos_inside, titulos_nearby = ANMService._tag_anm_scope(titulos_raw, roi_box, kind="titulo")
        solicitudes_inside, solicitudes_nearby = ANMService._tag_anm_scope(solicitudes_raw, roi_box, kind="solicitud")
        titulos_all = titulos_inside + titulos_nearby
        solicitudes_all = solicitudes_inside + solicitudes_nearby

        details = []
        for t in (titulos_inside or titulos_nearby)[:20]:
            p = t.get("properties") or {}
            ficha = p.get("_geoau_ficha") if isinstance(p.get("_geoau_ficha"), dict) else ANMService.build_license_ficha(t)
            details.append({
                "expediente": ficha["expediente"],
                "titular": ficha["titular"],
                "identificacion": ficha["identificacion"],
                "estado": ficha["estado"],
                "modalidad": ficha["modalidad"],
                "etapa": ficha["etapa"],
                "minerales": ficha["minerales"],
                "has_gold": ficha["has_gold"],
                "area_ha": ficha["area_ha"],
                "ubicacion": ficha["ubicacion"],
                "fecha_inscripcion": ficha["fecha_inscripcion"],
                "fecha_terminacion": ficha["fecha_terminacion"],
                "vigencia_texto": ficha["vigencia_texto"],
                "pto_pti": ficha["pto_pti"],
                "instrumento_ambiental": ficha["instrumento_ambiental"],
                "par_oficina": ficha["par_oficina"],
                "scope": ficha["scope"],
            })

        protected_names: List[str] = []
        for rf in runap:
            rp = rf.get("properties") or {}
            nm = str(rp.get("ap_nombre") or rp.get("NOMBRE") or "").strip()
            cat = str(rp.get("ap_categoria") or rp.get("CATEGORIA") or "").strip()
            if nm:
                lbl = f"{nm} ({cat})" if cat else nm
                if lbl not in protected_names:
                    protected_names.append(lbl[:90])
            if len(protected_names) >= 5:
                break

        if runap:
            env_alert = f"⛔ Intersecta {len(runap)} Área(s) Protegida(s) RUNAP: {', '.join(protected_names) or 'Área Ambiental Protegida'}"
        else:
            env_alert = "✅ Sin superposición con áreas protegidas RUNAP"

        nearby_note = f" · {len(titulos_nearby)} título(s) aledaño(s) en alrededores" if len(titulos_nearby) > 0 else ""
        if len(titulos_inside) > 0:
            summary = f"Área con {len(titulos_inside)} Título(s) Minero(s) Vigente(s) en el sector (ANM){nearby_note}"
        elif len(solicitudes_inside) > 0:
            summary = f"Área con {len(solicitudes_inside)} Solicitud(es) en Trámite en el sector (ANM){nearby_note}"
        else:
            summary = f"Área Libre en el sector evaluado (ANM — Solicitable){nearby_note}"

        zonas_restr = list(reservas) + list(etnicas)
        return (
            {
                "status_summary": summary,
                "active_titles_count": len(titulos_inside),
                "nearby_titles_count": len(titulos_nearby),
                "applications_count": len(solicitudes_inside),
                "restricted_areas_count": len(zonas_restr),
                "environmental_restrictions_count": len(runap),
                "ethnic_restricted_count": len(etnicas),
                "protected_areas_names": protected_names,
                "environmental_alert": env_alert,
                "titles_details": details,
            },
            {
                "titulos_vigentes": {"type": "FeatureCollection", "features": titulos_all},
                "solicitudes_vigentes": {"type": "FeatureCollection", "features": solicitudes_all},
                "areas_protegidas_runap": {"type": "FeatureCollection", "features": runap},
                "zonas_restringidas": {"type": "FeatureCollection", "features": zonas_restr},
            },
        )
