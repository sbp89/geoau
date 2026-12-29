"""
Generador de Informe Ejecutivo y de Campo HTML/PDF con Doble Vista Satelital Sincronizada — GeoAu
"""
import base64
from concurrent.futures import ThreadPoolExecutor
import html
import io
import math
import re
import ssl
from typing import Any, Dict, List, Optional, Tuple
import urllib.request
from PIL import Image, ImageDraw, ImageFont


LAYER_REPORT_META: Dict[str, Dict[str, Any]] = {
    "paleo_subsurface": {
        "title": "Mapa Integrado de Prospección Aurífera",
        "caption": (
            "Distribución espacial del potencial aurífero en superficie y subsuelo "
            "dentro del área evaluada."
        ),
        "gradient": "linear-gradient(90deg, #0d0887 0%, #7e03a8 32%, #ec48b9 55%, #f89540 80%, #f0f921 100%)",
        "ticks": ["0% Fondo", "Drenaje", "Terrazas", "Anomalía", "100% Núcleo Au"],
        "reading": (
            "Púrpura oscuro = fondo sin interés · Fucsia/Magenta = zona de drenaje · "
            "Naranja = terrazas y corredores · <strong>Amarillo-Oro = núcleo prioritario de interés aurífero</strong>."
        ),
    },
    "gold_hotspots": {
        "title": "Prospección Superficial (Escala 5 Colores)",
        "caption": (
            "Distribución superficial de indicios minerales prioritarios sobre áreas visibles del terreno."
        ),
        "gradient": "linear-gradient(90deg, #10b981 0%, #eab308 38%, #f97316 68%, #ef4444 88%, #fef08a 100%)",
        "ticks": ["36% Baja", "55% Media", "68% Alta", "80% Muy Alta", "100% Núcleo"],
        "reading": (
            "Verde = indicio débil · Amarillo = zona media · Naranja = foco probable · "
            "<strong>Rojo/Dorado = núcleo superficial prioritario</strong>."
        ),
    },
    "prospectivity_thermal": {
        "title": "Mapa de Calor de Prospectividad",
        "caption": "Distribución continua del potencial aurífero integrado sobre el área evaluada.",
        "gradient": "linear-gradient(90deg, #1d4ed8 0%, #06b6d4 30%, #eab308 62%, #ef4444 100%)",
        "ticks": ["Bajo", "Moderado", "Alto", "Muy Alto"],
        "reading": "Azul/Cian = fondo mineral bajo · Amarillo = transición · <strong>Naranja/Rojo = máxima favorabilidad</strong>.",
    },
    "prospectivity": {
        "title": "Índice de Potencial Aurífero",
        "caption": "Gradiente de favorabilidad mineral, relieve estructural y contexto geológico regional.",
        "gradient": "linear-gradient(90deg, #1f1235 0%, #932667 35%, #dd513a 68%, #fcffa4 100%)",
        "ticks": ["25% Bajo", "50% Medio", "75% Alto", "100% Pico"],
        "reading": "Tonos púrpura = respuesta de fondo · Naranja = zona de interés · <strong>Amarillo brillante = pico aurífero</strong>.",
    },
    "gold_classic": {
        "title": "Resalte Dorado de Focos Auríferos",
        "caption": "Resalte visual de concentraciones e indicios prioritarios sobre imagen satelital de alta resolución.",
        "gradient": "linear-gradient(90deg, #78350f 0%, #d97706 45%, #facc15 80%, #fef9c3 100%)",
        "ticks": ["30% Indicio", "60% Favorable", "85% Alta", "100% Núcleo"],
        "reading": "Ámbar tenue = indicios periféricos · <strong>Dorado brillante = concentración aurífera prioritaria</strong>.",
    },
    "alluvial_placer": {
        "title": "Potencial Aluvial en Ríos y Terrazas",
        "caption": "Identificación de terrazas fluviales, barras de grava y drenajes con mayor favorabilidad aluvial.",
        "gradient": "linear-gradient(90deg, #92400e 0%, #f59e0b 45%, #fde047 75%, #0ed7ff 100%)",
        "ticks": ["Gravas Bajas", "Barras Favorables", "Terrazas Altas", "Cauces Activos"],
        "reading": (
            "Ámbar/Dorado = gravas y terrazas fluviales favorables · "
            "<strong>Cian = cuerpos de agua o cauces activos</strong>."
        ),
    },
    "subcanopy_corridors": {
        "title": "Corredores Estructurales bajo Vegetación",
        "caption": "Lineamientos de relieve y trazas de fallas geológicas proyectadas bajo cobertura vegetal.",
        "gradient": "linear-gradient(90deg, #0f172a 0%, #0284c7 50%, #22d3ee 100%)",
        "ticks": ["Fondo Vegetal", "Lineamiento Moderado", "Corredor Estructural"],
        "reading": (
            "<strong>Trazo cian bajo vegetación = corredor estructural o zona de falla cubierta</strong> "
            "(requiere verificación directa en campo o quebradas)."
        ),
    },
    "none": {
        "title": "Referencia Satelital (Terreno Natural)",
        "caption": (
            "Imagen satelital de alta resolución sin capa de colores para orientación visual "
            "de accesos, drenajes y linderos."
        ),
        "gradient": "linear-gradient(90deg, #334155 0%, #64748b 50%, #94a3b8 100%)",
        "ticks": ["Terreno Natural HD"],
        "reading": (
            "Imagen satelital limpia sin capa de colores para ubicar vías, drenajes, "
            "construcciones y linderos en terreno."
        ),
    },
}


# Reglas de saneamiento para proteger la propiedad intelectual en textos heredados del motor
_REPORT_IP_REPLACEMENTS: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(r"\(\s*(?:JRC|HAND|SAR|DEM|SWIR|SCL|BOA|STAC|ASTER|Landsat|Sentinel[- ]?\d)[^)]*\)", re.IGNORECASE), ""),
    (re.compile(r"\b(?:5|cinco)[- ]sensores\b", re.IGNORECASE), "análisis integrado"),
    (re.compile(r"\bSentinel[- ]?[12](?:\s+L2A)?(?:\s+MSI)?(?:\s+SAR)?(?:\s+RTC)?(?:\s+Cloudless)?\b", re.IGNORECASE), "plataforma satelital"),
    (re.compile(r"\bCopernicus(?:\s+DEM)?(?:\s+GLO-30)?\b", re.IGNORECASE), "modelo de relieve"),
    (re.compile(r"\bTERRA\s+ASTER(?:\s+L1T)?\b|\bASTER\b", re.IGNORECASE), "archivo mineralógico"),
    (re.compile(r"\bLandsat(?:\s+8/9)?\b", re.IGNORECASE), "imagen satelital"),
    (re.compile(r"\bJRC(?:\s+Global\s+Surface\s+Water)?(?:\s+1984[–-]2020)?\b", re.IGNORECASE), "memoria fluvial histórica"),
    (re.compile(r"\bHAND(?:\s+GLO-30)?\b", re.IGNORECASE), "altura sobre drenaje"),
    (re.compile(r"\bSAR(?:\s+RTC)?(?:\s+VV/VH)?\b", re.IGNORECASE), "señal de subsuelo"),
    (re.compile(r"\bDEM(?:\s+30\s*m)?\b|\bGLO-30\b", re.IGNORECASE), "relieve del terreno"),
    (re.compile(r"\bSWIR(?:\s+Al-OH)?\b", re.IGNORECASE), "respuesta mineral"),
    (re.compile(r"\bAl-OH\b", re.IGNORECASE), "arcillas minerales"),
    (re.compile(r"\bFe³⁺\b|\bFeOx\b|\bFe3\+\b", re.IGNORECASE), "óxidos de hierro"),
    (re.compile(r"\bgossan\b", re.IGNORECASE), "zona oxidada"),
    (re.compile(r"\bNubes\s+SCL\b|\bESA\s+SCL\b|\bSCL\b", re.IGNORECASE), "cobertura nubosa"),
    (re.compile(r"\bBOA\b", re.IGNORECASE), "superficial"),
    (re.compile(r"\b16[- ]?bits?\b", re.IGNORECASE), "alta precisión"),
    (re.compile(r"\bSTAC\b|\bCOG\b", re.IGNORECASE), "catálogo satelital"),
    (re.compile(r"\bK-Means\+{0,2}\b|\bRandom\s+Forest\b|\bRBF-SVM\b|\bSVM\b", re.IGNORECASE), "clasificación mineral"),
    (re.compile(r"\bKappa\b|\bConcordancia\s*κ?\b", re.IGNORECASE), "consistencia espacial"),
    (re.compile(r"\bGanancia\s+espacial\b", re.IGNORECASE), "enfoque espacial"),
    (re.compile(r"\bTrazabilidad\s+Científica\b", re.IGNORECASE), "Alcance del Estudio"),
    (re.compile(r"\bVNIR\b|\bTIR\b|\bNDVI\b|\bNDWI\b", re.IGNORECASE), "cobertura superficial"),
    (re.compile(r"\(\s*[\s+/·,;:-]*\)", re.IGNORECASE), ""),
]


def _clean_report_text(txt: Any) -> str:
    """Depura términos técnicos internos del motor para entregar redacción ejecutiva limpia."""
    raw = str(txt or "").strip()
    if not raw:
        return ""
    out = raw
    for pattern, repl in _REPORT_IP_REPLACEMENTS:
        out = pattern.sub(repl, out)
    # Limpiar separadores huérfanos y espacios repetidos
    out = re.sub(r"\(\s+", "(", out)
    out = re.sub(r"\s+\)", ")", out)
    out = re.sub(r"\(\s*\)", "", out)
    out = re.sub(r"(?:\s*[+/]\s*){2,}", " / ", out)
    out = re.sub(r"\s{2,}", " ", out)
    out = re.sub(r"\s+([,.;:])", r"\1", out)
    out = out.strip(" -·/+,;:")
    return out


def _build_report_field_plan(
    deposit_model: str,
    p1_cnt: int,
    targets_cnt: int,
    free_cnt: int,
    n_runap: int,
    is_open_ocean: bool = False,
) -> Tuple[str, List[Dict[str, Any]]]:
    """Genera narrativa ejecutiva y 3 fases prácticas de campo libres de detalles técnicos internos."""
    if is_open_ocean:
        narrative = (
            "El polígono evaluado se ubica en entorno marino abierto sin superficie terrestre exploratoria viable. "
            "No se recomienda desplegar actividades de verificación de campo sobre este cuadrante."
        )
        phases = [
            {
                "phase": "Fase 1 · Reubicación del Área",
                "actions": [
                    "Verificar las coordenadas ingresadas (latitud/longitud) y su sistema de referencia.",
                    "Ajustar el polígono hacia zona continental de interés geológico o minero.",
                ],
            },
            {
                "phase": "Fase 2 · Delimitación Preliminar",
                "actions": [
                    "Trazar los linderos del lote o cuadrante sobre la vista satelital de referencia.",
                    "Ejecutar una nueva evaluación ejecutiva sobre el sector continental definido.",
                ],
            },
            {
                "phase": "Fase 3 · Validación Documental",
                "actions": [
                    "Revisar accesos viales, drenajes y restricciones territoriales antes de programar visita.",
                    "Confirmar viabilidad catastral ante las autoridades mineras competentes.",
                ],
            },
        ]
        return narrative, phases

    env_clause = (
        f" Se identifican {n_runap} alerta(s) ambiental(es) que deben verificarse prioritariamente antes de intervenir."
        if n_runap > 0
        else ""
    )

    if targets_cnt <= 0:
        narrative = (
            "El tamizaje preliminar no delimitó focos concentrados por encima del umbral prioritario en el área evaluada."
            f"{env_clause} Se sugiere realizar un reconocimiento regional rápido para validar condiciones locales del terreno."
        )
        phases = [
            {
                "phase": "Fase 1 · Revisión de Gabinete",
                "actions": [
                    "Contrastar la referencia satelital natural con vías, drenajes y cobertura vegetal local.",
                    "Revisar la situación catastral ANM y ambiental RUNAP de los predios colindantes.",
                ],
            },
            {
                "phase": "Fase 2 · Reconocimiento de Campo",
                "actions": [
                    "Recorrer quebradas, cortes viales y claros del terreno en busca de indicios visibles.",
                    "Registrar afloramientos, gravas o zonas oxidadas con posicionamiento GPS directo.",
                ],
            },
            {
                "phase": "Fase 3 · Decisión de Seguimiento",
                "actions": [
                    "Tomar muestras de control únicamente donde exista evidencia geológica favorable.",
                    "Si el entorno resulta estéril, priorizar otros cuadrantes vecinos con mayor potencial.",
                ],
            },
        ]
        return narrative, phases

    is_alluvial = deposit_model in ("aluvial_placer", "auto_dual")
    narrative = (
        f"Se priorizaron {targets_cnt} foco(s) de verificación ({p1_cnt} de Prioridad 1 y {free_cnt} en área libre)."
        f"{env_clause} El plan siguiente organiza el trabajo en terreno de forma secuencial para validar "
        "la presencia real de mineralización, acotar riesgos legales y optimizar costos de exploración."
    )

    if is_alluvial:
        field_phase2_actions = [
            "Navegar a los puntos GPS P1 usando la vista satelital de referencia para definir accesos.",
            "Inspeccionar terrazas, drenajes y gravas mediante cateo exploratorio y lavado de control.",
            "Tomar muestras representativas en zonas alteradas o contactos rocosos si hay afloramientos.",
        ]
    else:
        field_phase2_actions = [
            "Navegar a los puntos GPS P1 usando la vista satelital de referencia para definir rutas seguras.",
            "Levantar observaciones geológicas directas sobre vetas, fracturas y zonas oxidadas.",
            "Ejecutar muestreo físico sistemático en afloramientos o trincheras con registro fotográfico.",
        ]

    phase1_actions = [
        "Validar linderos, accesos y permisos de ingreso con propietarios o comunidad local.",
        (
            "Verificar con rigor el límite ambiental RUNAP antes de cualquier labor física."
            if n_runap > 0
            else "Confirmar la vigencia catastral ANM y estado jurídico de los focos de mayor interés."
        ),
    ]

    phase3_actions = [
        "Remitir las muestras recolectadas a un laboratorio certificado para confirmar ley de oro.",
        "Integrar resultados de campo y laboratorio para decidir estudios detallados o solicitud minera.",
    ]

    phases = [
        {"phase": "Fase 1 · Validación Legal y Accesos", "actions": phase1_actions},
        {"phase": "Fase 2 · Verificación y Muestreo", "actions": field_phase2_actions},
        {"phase": "Fase 3 · Laboratorio y Decisión", "actions": phase3_actions},
    ]
    return narrative, phases


def build_layer_legend_html(overlay_key: str) -> str:
    cfg = LAYER_REPORT_META.get(overlay_key) or {
        "title": "Mapa de Prospección GeoAu",
        "gradient": "linear-gradient(90deg, #1e293b 0%, #38bdf8 50%, #fde047 100%)",
        "ticks": ["Bajo", "Medio", "Alto", "Máximo"],
        "reading": "Escala relativa de la capa seleccionada dentro del área evaluada.",
    }
    ticks_html = "".join(f"<span>{html.escape(str(t))}</span>" for t in cfg.get("ticks", []))
    symbols = (
        "Símbolos: <strong style='color:#047857;'>Perímetro verde/amarillo</strong> = área evaluada · "
        "<strong style='color:#dc2626;'>Pines #1..</strong> = focos prioritarios · "
        "<strong style='color:#0284c7;'>Líneas cian</strong> = fallas geológicas · "
        "<strong style='color:#7e22ce;'>Polígono violeta</strong> = título minero ANM · "
        "<strong style='color:#b91c1c;'>Polígono rojo</strong> = restricción RUNAP."
    )
    return (
        f"<div><strong>Cómo leer el mapa ({html.escape(cfg['title'])}):</strong> {cfg['reading']}</div>"
        f"<div class='plasma-bar' style='background:{cfg['gradient']};'></div>"
        f"<div class='plasma-ticks'>{ticks_html}</div>"
        f"<div style='margin-top:4px;color:#475569;font-size:9.8px;'>{symbols}</div>"
    )


def _load_font(size: int = 12, bold: bool = False) -> ImageFont.ImageFont:
    """Carga fuente portátil compatible con Linux VPS y Windows sin rutas fijas."""
    candidates = (
        ["DejaVuSans-Bold.ttf", "arialbd.ttf", "seguisb.ttf", "LiberationSans-Bold.ttf"]
        if bold
        else ["DejaVuSans.ttf", "arial.ttf", "segoeui.ttf", "LiberationSans-Regular.ttf"]
    )
    for fname in candidates:
        try:
            return ImageFont.truetype(fname, size=size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _text_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> int:
    try:
        box = draw.textbbox((0, 0), text, font=font)
        return max(1, int(box[2] - box[0]))
    except Exception:
        return max(1, len(text) * 7)


def _decimal_to_dms(deg: float, is_lat: bool) -> str:
    val = float(deg)
    abs_v = abs(val)
    d = int(abs_v)
    m_flt = (abs_v - d) * 60.0
    m = int(m_flt)
    s = (m_flt - m) * 60.0
    hem = ("N" if val >= 0 else "S") if is_lat else ("E" if val >= 0 else "W")
    return f"{d}°{m:02d}'{s:04.1f}\"{hem}"


def _decode_data_uri_rgba(uri: Optional[str]) -> Optional[Image.Image]:
    if not uri or not isinstance(uri, str):
        return None
    try:
        b64_part = uri.split(",", 1)[1] if "," in uri else uri
        raw = base64.b64decode(b64_part)
        return Image.open(io.BytesIO(raw)).convert("RGBA")
    except Exception:
        return None


def _lon_to_merc_norm(lon: float) -> float:
    return (float(lon) + 180.0) / 360.0


def _lat_to_merc_norm(lat: float) -> float:
    lat_c = max(-85.05112878, min(85.05112878, float(lat)))
    sin_lat = math.sin(math.radians(lat_c))
    return 0.5 - math.log((1.0 + sin_lat) / (1.0 - sin_lat)) / (4.0 * math.pi)


def _expand_merc_to_aspect(
    bbox: List[float],
    width_px: int,
    height_px: int,
    pad_ratio: float = 0.22,
) -> Tuple[Tuple[float, float, float, float], Tuple[float, float, float, float]]:
    """
    Calcula (roi_merc, view_merc) en coordenadas Web Mercator normalizadas [0,1]:
    - roi_merc: (rx0, ry0, rx1, ry1) del bbox estudiado
    - view_merc: (vx0, vy0, vx1, vy1) con margen contextual y relación de aspecto exacta width_px/height_px
    """
    min_lon, min_lat, max_lon, max_lat = [float(x) for x in bbox]
    mx0 = _lon_to_merc_norm(min_lon)
    mx1 = _lon_to_merc_norm(max_lon)
    my0 = _lat_to_merc_norm(max_lat)
    my1 = _lat_to_merc_norm(min_lat)
    span_x = max(mx1 - mx0, 1e-7)
    span_y = max(my1 - my0, 1e-7)
    roi_merc = (mx0, my0, mx1, my1)

    vx0 = mx0 - span_x * pad_ratio
    vx1 = mx1 + span_x * pad_ratio
    vy0 = my0 - span_y * pad_ratio
    vy1 = my1 + span_y * pad_ratio

    cur_w = max(vx1 - vx0, 1e-7)
    cur_h = max(vy1 - vy0, 1e-7)
    target_aspect = float(width_px) / max(float(height_px), 1.0)
    cur_aspect = cur_w / cur_h
    cx = 0.5 * (vx0 + vx1)
    cy = 0.5 * (vy0 + vy1)

    if cur_aspect < target_aspect:
        new_w = cur_h * target_aspect
        vx0, vx1 = cx - 0.5 * new_w, cx + 0.5 * new_w
    elif cur_aspect > target_aspect:
        new_h = cur_w / target_aspect
        vy0, vy1 = cy - 0.5 * new_h, cy + 0.5 * new_h

    return roi_merc, (vx0, vy0, vx1, vy1)


def _merc_to_view_px(
    lon: float,
    lat: float,
    view_merc: Tuple[float, float, float, float],
    width_px: int,
    height_px: int,
) -> Tuple[int, int]:
    vx0, vy0, vx1, vy1 = view_merc
    mx = _lon_to_merc_norm(lon)
    my = _lat_to_merc_norm(lat)
    px = int(round(((mx - vx0) / max(vx1 - vx0, 1e-9)) * (width_px - 1)))
    py = int(round(((my - vy0) / max(vy1 - vy0, 1e-9)) * (height_px - 1)))
    return px, py


def _tile_url_for_basemap(basemap_key: str, z: int, x: int, y: int) -> Tuple[str, Optional[str]]:
    """Retorna (base_tile_url, optional_labels_tile_url) coincidiendo con GeoAu."""
    lbl_url = f"https://mt1.google.com/vt/lyrs=h&x={x}&y={y}&z={z}"
    if basemap_key in ("google_sat", "google_hybrid", ""):
        return f"https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}", lbl_url
    if basemap_key == "esri_sat":
        return f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", lbl_url
    if basemap_key == "s2_cloudless":
        return f"https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2024_3857/default/GoogleMapsCompatible/{z}/{y}/{x}.jpg", lbl_url
    if basemap_key == "topo":
        return f"https://tile.opentopomap.org/{z}/{x}/{y}.png", None
    if basemap_key == "dark_geo":
        return f"https://a.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}@2x.png", None
    return f"https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}", lbl_url


def _ssl_ctx_tiles() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _fetch_tile_rgba(url: str, timeout: float = 2.2) -> Optional[Image.Image]:
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) GeoAu/2.5"},
        )
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx_tiles()) as resp:
            raw = resp.read()
        return Image.open(io.BytesIO(raw)).convert("RGBA")
    except Exception:
        return None


def _fetch_hd_basemap_and_labels(
    view_merc: Tuple[float, float, float, float],
    width_px: int,
    height_px: int,
    basemap_key: str = "google_sat",
    show_labels: bool = True,
) -> Tuple[Optional[Image.Image], Optional[Image.Image]]:
    """Descarga y ensambla teselas Web Mercator HD reales para fondo satelital y etiquetas."""
    vx0, vy0, vx1, vy1 = view_merc
    span_x = max(vx1 - vx0, 1e-8)

    ideal_z = int(round(math.log2(max(width_px * 1.12 / (256.0 * span_x), 1.0))))
    z = max(11, min(18, ideal_z))

    def _tile_bounds(zoom: int) -> Tuple[int, int, int, int, int]:
        n = 1 << zoom
        x0 = max(0, int(math.floor(vx0 * n)))
        x1 = min(n - 1, int(math.floor(vx1 * n)))
        y0 = max(0, int(math.floor(vy0 * n)))
        y1 = min(n - 1, int(math.floor(vy1 * n)))
        return x0, x1, y0, y1, n

    tx0, tx1, ty0, ty1, n_tiles = _tile_bounds(z)
    while ((tx1 - tx0 + 1) * (ty1 - ty0 + 1) > 36) and z > 10:
        z -= 1
        tx0, tx1, ty0, ty1, n_tiles = _tile_bounds(z)

    nx = tx1 - tx0 + 1
    ny = ty1 - ty0 + 1
    if nx <= 0 or ny <= 0 or nx * ny > 36:
        return None, None

    coords = [(tx, ty) for ty in range(ty0, ty1 + 1) for tx in range(tx0, tx1 + 1)]
    sample_base, sample_lbl = _tile_url_for_basemap(basemap_key, z, tx0, ty0)
    want_labels = bool(show_labels and sample_lbl)

    def _download_pair(tx: int, ty: int) -> Tuple[int, int, Optional[Image.Image], Optional[Image.Image]]:
        b_url, l_url = _tile_url_for_basemap(basemap_key, z, tx, ty)
        b_im = _fetch_tile_rgba(b_url)
        if b_im is None and basemap_key in ("google_sat", "google_hybrid", ""):
            b_im = _fetch_tile_rgba(
                f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{ty}/{tx}"
            )
        l_im = _fetch_tile_rgba(l_url) if (want_labels and l_url) else None
        return tx, ty, b_im, l_im

    base_canvas = Image.new("RGBA", (nx * 256, ny * 256), (11, 17, 32, 255))
    lbl_canvas = Image.new("RGBA", (nx * 256, ny * 256), (0, 0, 0, 0)) if want_labels else None
    hits = 0
    lbl_hits = 0

    with ThreadPoolExecutor(max_workers=min(12, len(coords))) as pool:
        for tx, ty, b_im, l_im in pool.map(lambda xy: _download_pair(xy[0], xy[1]), coords):
            ox = (tx - tx0) * 256
            oy = (ty - ty0) * 256
            if b_im is not None:
                if b_im.size != (256, 256):
                    b_im = b_im.resize((256, 256), Image.Resampling.BILINEAR)
                base_canvas.paste(b_im, (ox, oy))
                hits += 1
            if l_im is not None and lbl_canvas is not None:
                if l_im.size != (256, 256):
                    l_im = l_im.resize((256, 256), Image.Resampling.BILINEAR)
                lbl_canvas.paste(l_im, (ox, oy), l_im)
                lbl_hits += 1

    if hits == 0:
        return None, None

    px0 = (vx0 * n_tiles - tx0) * 256.0
    py0 = (vy0 * n_tiles - ty0) * 256.0
    px1 = (vx1 * n_tiles - tx0) * 256.0
    py1 = (vy1 * n_tiles - ty0) * 256.0
    crop_box = (px0, py0, px1, py1)

    base_out = base_canvas.crop(crop_box).resize((width_px, height_px), Image.Resampling.LANCZOS)
    lbl_out = (
        lbl_canvas.crop(crop_box).resize((width_px, height_px), Image.Resampling.LANCZOS)
        if (lbl_canvas is not None and lbl_hits > 0)
        else None
    )
    return base_out, lbl_out


def _draw_dashed_line(
    draw: ImageDraw.ImageDraw,
    pts: List[Tuple[int, int]],
    fill: Tuple[int, int, int, int],
    width: int = 2,
    dash_px: int = 10,
    gap_px: int = 6,
) -> None:
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        dx = x1 - x0
        dy = y1 - y0
        seg_len = math.hypot(dx, dy)
        if seg_len < 1.0:
            continue
        pos = 0.0
        while pos < seg_len:
            end = min(seg_len, pos + dash_px)
            t0 = pos / seg_len
            t1 = end / seg_len
            draw.line(
                [(x0 + dx * t0, y0 + dy * t0), (x0 + dx * t1, y0 + dy * t1)],
                fill=fill,
                width=width,
            )
            pos = end + gap_px


def _draw_geojson_merc(
    draw: ImageDraw.ImageDraw,
    geojson_obj: Optional[Dict[str, Any]],
    view_merc: Tuple[float, float, float, float],
    width_px: int,
    height_px: int,
    outline_rgba: Tuple[int, int, int, int],
    width: int = 2,
    fill_rgba: Optional[Tuple[int, int, int, int]] = None,
    dashed: bool = False,
) -> None:
    if not geojson_obj:
        return
    features: List[Dict[str, Any]] = []
    gtype = geojson_obj.get("type")
    if gtype == "FeatureCollection":
        features = geojson_obj.get("features") or []
    elif gtype == "Feature":
        features = [geojson_obj]
    elif gtype in ("Polygon", "MultiPolygon", "LineString", "MultiLineString"):
        features = [{"geometry": geojson_obj}]

    def _draw_ring(ring: List[Any], closed: bool) -> None:
        pts = [
            _merc_to_view_px(float(c[0]), float(c[1]), view_merc, width_px, height_px)
            for c in ring
            if isinstance(c, (list, tuple)) and len(c) >= 2
        ]
        if len(pts) < 2:
            return
        if closed and len(pts) >= 3:
            if fill_rgba is not None:
                draw.polygon(pts, fill=fill_rgba)
            closed_pts = pts + [pts[0]]
            if dashed:
                _draw_dashed_line(draw, closed_pts, outline_rgba, width=width)
            else:
                draw.line(closed_pts, fill=outline_rgba, width=width)
        else:
            if dashed:
                _draw_dashed_line(draw, pts, outline_rgba, width=width)
            else:
                draw.line(pts, fill=outline_rgba, width=width)

    for feat in features[:160]:
        geom = (feat or {}).get("geometry") or {}
        gt = geom.get("type")
        coords = geom.get("coordinates") or []
        if gt == "Polygon" and coords:
            _draw_ring(coords[0], closed=True)
        elif gt == "MultiPolygon":
            for poly in coords:
                if poly:
                    _draw_ring(poly[0], closed=True)
        elif gt == "LineString":
            _draw_ring(coords, closed=False)
        elif gt == "MultiLineString":
            for line in coords:
                _draw_ring(line, closed=False)


def _resolve_bbox(meta: Dict[str, Any]) -> List[float]:
    bbox = meta.get("bbox")
    if not (isinstance(bbox, list) and len(bbox) == 4):
        c_lat = float(meta.get("center_lat", 7.08))
        c_lon = float(meta.get("center_lon", -74.70))
        d = 0.018
        bbox = [c_lon - d, c_lat - d, c_lon + d, c_lat + d]
    return [float(x) for x in bbox]


def _prepare_base_canvas_and_labels(
    analysis: Dict[str, Any],
    bbox: List[float],
    view_merc: Tuple[float, float, float, float],
    width_px: int,
    height_px: int,
    basemap_key: str = "google_sat",
    show_labels: bool = True,
    use_remote_tiles: bool = True,
) -> Tuple[Image.Image, Optional[Image.Image]]:
    """Obtiene una sola vez el lienzo satelital HD y sus etiquetas geográficas para reutilizar en ambos mapas."""
    ro = analysis.get("raster_overlays") or {}
    rx0, ry0 = _merc_to_view_px(bbox[0], bbox[3], view_merc, width_px, height_px)
    rx1, ry1 = _merc_to_view_px(bbox[2], bbox[1], view_merc, width_px, height_px)
    rw = max(2, rx1 - rx0)
    rh = max(2, ry1 - ry0)

    canvas: Optional[Image.Image] = None
    labels_img: Optional[Image.Image] = None
    if use_remote_tiles:
        canvas, labels_img = _fetch_hd_basemap_and_labels(
            view_merc, width_px, height_px, basemap_key=basemap_key, show_labels=show_labels
        )

    if canvas is None:
        canvas = Image.new("RGBA", (width_px, height_px), (15, 23, 42, 255))
        fb_img = _decode_data_uri_rgba(ro.get("rgb_natural_432")) or _decode_data_uri_rgba(ro.get("rgb_swir_12_8a_4"))
        if fb_img is not None:
            fb_res = fb_img.resize((rw, rh), Image.Resampling.BICUBIC)
            canvas.alpha_composite(fb_res, dest=(rx0, ry0))

    return canvas, labels_img


def _render_map_jpeg_from_base(
    analysis: Dict[str, Any],
    base_canvas: Image.Image,
    labels_img: Optional[Image.Image],
    bbox: List[float],
    view_merc: Tuple[float, float, float, float],
    overlay_key: str = "paleo_subsurface",
    opacity: float = 0.84,
    show_anm: bool = True,
    show_fallas: bool = True,
    show_runap: bool = True,
    show_targets: bool = True,
    show_pins: bool = True,
    compact_pins: bool = False,
    width_px: int = 880,
    height_px: int = 620,
    max_bytes: int = 190_000,
) -> str:
    """
    Compone un mapa JPEG optimizado a partir de un lienzo satelital base y capa de etiquetas ya descargados.
    """
    ro = analysis.get("raster_overlays") or {}
    meta = analysis.get("metadata") or {}
    vec = analysis.get("vector_layers") or {}
    targets = analysis.get("targets") or []

    rx0, ry0 = _merc_to_view_px(bbox[0], bbox[3], view_merc, width_px, height_px)
    rx1, ry1 = _merc_to_view_px(bbox[2], bbox[1], view_merc, width_px, height_px)
    rw = max(2, rx1 - rx0)
    rh = max(2, ry1 - ry0)

    canvas = base_canvas.copy()

    # Capa temática activa dentro del recuadro exacto del estudio
    if overlay_key != "none":
        overlay_img = _decode_data_uri_rgba(ro.get(overlay_key))
        if overlay_img is not None:
            ov = overlay_img.resize((rw, rh), Image.Resampling.BICUBIC)
            r, g, b, a = ov.split()
            op_clamped = max(0.05, min(1.0, float(opacity)))
            a = a.point(lambda v: int(v * op_clamped))
            ov_layer = Image.new("RGBA", (width_px, height_px), (0, 0, 0, 0))
            ov_layer.paste(Image.merge("RGBA", (r, g, b, a)), (rx0, ry0))
            canvas = Image.alpha_composite(canvas, ov_layer)

    # Vectores geológicos, catastrales y perímetro del área
    v_layer = Image.new("RGBA", (width_px, height_px), (0, 0, 0, 0))
    draw = ImageDraw.Draw(v_layer)

    if show_anm:
        anm_all_fc = vec.get("titulos_vigentes") or {}
        anm_raw_list = anm_all_fc.get("features") or []
        anm_in_list = [f for f in anm_raw_list if ((f or {}).get("properties") or {}).get("_geoau_scope") != "nearby"]
        anm_nb_list = [f for f in anm_raw_list if ((f or {}).get("properties") or {}).get("_geoau_scope") == "nearby"]
        if anm_nb_list:
            _draw_geojson_merc(
                draw, {"type": "FeatureCollection", "features": anm_nb_list}, view_merc, width_px, height_px,
                outline_rgba=(192, 132, 252, 200), width=2, fill_rgba=(192, 132, 252, 14), dashed=True,
            )
        if anm_in_list:
            _draw_geojson_merc(
                draw, {"type": "FeatureCollection", "features": anm_in_list}, view_merc, width_px, height_px,
                outline_rgba=(168, 85, 247, 235), width=2, fill_rgba=(168, 85, 247, 28),
            )
    if show_runap:
        _draw_geojson_merc(
            draw, vec.get("areas_protegidas_runap"), view_merc, width_px, height_px,
            outline_rgba=(239, 68, 68, 240), width=2, fill_rgba=(239, 68, 68, 42), dashed=True,
        )
        _draw_geojson_merc(
            draw, vec.get("zonas_restringidas"), view_merc, width_px, height_px,
            outline_rgba=(249, 115, 22, 235), width=2, fill_rgba=(249, 115, 22, 30), dashed=True,
        )
    if show_fallas:
        _draw_geojson_merc(
            draw, vec.get("fallas"), view_merc, width_px, height_px,
            outline_rgba=(0, 229, 255, 235), width=2, dashed=True,
        )
    if show_targets:
        _draw_geojson_merc(
            draw, analysis.get("targets_geojson") or vec.get("targets"), view_merc, width_px, height_px,
            outline_rgba=(253, 224, 71, 225), width=2, fill_rgba=(249, 115, 22, 36),
        )

    # Perímetro del lote o cuadrante evaluado (con halo sutil para alto contraste en terreno natural)
    if meta.get("is_custom_polygon") and meta.get("roi_geojson"):
        _draw_geojson_merc(
            draw, meta.get("roi_geojson"), view_merc, width_px, height_px,
            outline_rgba=(15, 23, 42, 165), width=5, dashed=False,
        )
        _draw_geojson_merc(
            draw, meta.get("roi_geojson"), view_merc, width_px, height_px,
            outline_rgba=(16, 185, 129, 255), width=3, dashed=True,
        )
    else:
        quad_pts = [(rx0, ry0), (rx1, ry0), (rx1, ry1), (rx0, ry1), (rx0, ry0)]
        draw.line(quad_pts, fill=(15, 23, 42, 150), width=5)
        _draw_dashed_line(
            draw, quad_pts,
            fill=(253, 224, 71, 250), width=3, dash_px=12, gap_px=7,
        )

    canvas = Image.alpha_composite(canvas, v_layer)

    # Etiquetas geográficas sobre la capa térmica o terreno natural
    if labels_img is not None:
        canvas = Image.alpha_composite(canvas, labels_img)

    # Anotaciones y HUD legibles al imprimirse en 2 columnas
    hud_layer = Image.new("RGBA", (width_px, height_px), (0, 0, 0, 0))
    hud = ImageDraw.Draw(hud_layer)
    font_pin = _load_font(13, bold=True)
    font_sm = _load_font(13, bold=True)
    font_xs = _load_font(12, bold=False)
    font_badge = _load_font(14, bold=True)

    # Pines de focos (#1 · XX% en mapa de análisis; #1 limpio en referencia satelital)
    if show_pins:
        placed_boxes: List[Tuple[int, int, int, int]] = []
        for t in targets[:12]:
            pk_lat = t.get("peak_lat", t.get("lat"))
            pk_lon = t.get("peak_lon", t.get("lon"))
            if pk_lat is None or pk_lon is None:
                continue
            px, py = _merc_to_view_px(float(pk_lon), float(pk_lat), view_merc, width_px, height_px)
            px = max(24, min(width_px - 24, px))
            py = max(48, min(height_px - 48, py))

            p_code = str(t.get("priority_code", "P2"))
            if p_code == "P1":
                pill_fill = (220, 38, 38, 245)
                pill_out = (253, 224, 71, 255)
            elif p_code == "P2":
                pill_fill = (234, 88, 12, 242)
                pill_out = (255, 237, 213, 245)
            else:
                pill_fill = (202, 138, 4, 240)
                pill_out = (254, 249, 195, 245)

            hud.ellipse([px - 5, py - 5, px + 5, py + 5], fill=(255, 255, 255, 255), outline=pill_fill, width=2)
            rank_str = str(t.get("rank", ""))
            if compact_pins:
                tag = f"#{rank_str}"
            else:
                pct = int(round(float(t.get("score_max", 0)) * 100))
                tag = f"#{rank_str} · {pct}%"
            tw = _text_width(hud, tag, font_pin) + 14
            th = 22

            cand_offsets = [(10, -11), (10, 10), (-tw - 10, -11), (10, -34), (-tw - 10, 10)]
            bx0, by0 = px + 10, py - 11
            for ox, oy in cand_offsets:
                cx0 = max(10, min(width_px - tw - 10, px + ox))
                cy0 = max(46, min(height_px - th - 46, py + oy))
                cx1, cy1 = cx0 + tw, cy0 + th
                overlaps = any(not (cx1 < ax0 or cx0 > ax1 or cy1 < ay0 or cy0 > ay1) for (ax0, ay0, ax1, ay1) in placed_boxes)
                bx0, by0 = cx0, cy0
                if not overlaps:
                    break

            bx1, by1 = bx0 + tw, by0 + th
            placed_boxes.append((bx0 - 2, by0 - 2, bx1 + 2, by1 + 2))
            hud.rounded_rectangle([bx0, by0, bx1, by1], radius=9, fill=pill_fill, outline=pill_out, width=2)
            hud.text((bx0 + 7, by0 + 3), tag, fill=(255, 255, 255, 255), font=font_pin)

    # Centro del cuadrante / lote
    c_lat = float(meta.get("center_lat", 0.5 * (bbox[1] + bbox[3])))
    c_lon = float(meta.get("center_lon", 0.5 * (bbox[0] + bbox[2])))
    cpx, cpy = _merc_to_view_px(c_lon, c_lat, view_merc, width_px, height_px)
    if 0 <= cpx < width_px and 0 <= cpy < height_px:
        hud.ellipse([cpx - 4, cpy - 4, cpx + 4, cpy + 4], fill=(11, 15, 23, 225), outline=(253, 224, 71, 245), width=2)

    # HUD Superior: título y rosa de vientos
    badge_title = (LAYER_REPORT_META.get(overlay_key) or {}).get("title") or "Mapa GeoAu"
    badge_w = min(width_px - 76, _text_width(hud, badge_title, font_badge) + 22)
    hud.rounded_rectangle([12, 12, 12 + badge_w, 40], radius=8, fill=(11, 17, 32, 230), outline=(245, 158, 11, 225), width=1)
    hud.text((23, 18), badge_title, fill=(248, 250, 252, 255), font=font_badge)

    n_w = max(44, _text_width(hud, "N ▲", font_sm) + 16)
    hud.rounded_rectangle([width_px - n_w - 12, 12, width_px - 12, 40], radius=8, fill=(11, 17, 32, 230), outline=(148, 163, 184, 210), width=1)
    hud.text((width_px - n_w - 4, 18), "N ▲", fill=(251, 191, 36, 255), font=font_sm)

    # HUD Inferior Izquierda: escala métrica fiel al viewport Web Mercator
    vx0, _, vx1, _ = view_merc
    view_ground_m = max((vx1 - vx0) * 40075016.686 * max(math.cos(math.radians(c_lat)), 0.1), 10.0)
    m_per_px = view_ground_m / float(width_px)
    scale_opts_m = [25, 50, 100, 200, 250, 500, 1000, 2000, 3000, 5000]
    scale_m = min(scale_opts_m, key=lambda m: abs((m / m_per_px) - 115.0))
    bar_w = max(50, min(180, int(round(scale_m / m_per_px))))
    scale_lbl = f"{scale_m // 1000} km" if scale_m >= 1000 and scale_m % 1000 == 0 else f"{scale_m} m"

    lbl_w = _text_width(hud, scale_lbl, font_xs) + 14
    hud.rounded_rectangle(
        [12, height_px - 42, 26 + bar_w + lbl_w, height_px - 12],
        radius=7, fill=(11, 17, 32, 230), outline=(148, 163, 184, 165), width=1,
    )
    hud.line([(20, height_px - 26), (20 + bar_w, height_px - 26)], fill=(251, 191, 36, 255), width=3)
    hud.line([(20, height_px - 31), (20, height_px - 21)], fill=(251, 191, 36, 255), width=2)
    hud.line([(20 + bar_w, height_px - 31), (20 + bar_w, height_px - 21)], fill=(251, 191, 36, 255), width=2)
    hud.text((28 + bar_w, height_px - 34), scale_lbl, fill=(248, 250, 252, 255), font=font_xs)

    # HUD Inferior Derecha: coordenada central
    coord_txt = f"Centro: {c_lat:.5f}, {c_lon:.5f} · Satélite HD"
    cw = _text_width(hud, coord_txt, font_xs) + 20
    hud.rounded_rectangle(
        [width_px - cw - 12, height_px - 42, width_px - 12, height_px - 12],
        radius=7, fill=(11, 17, 32, 230), outline=(148, 163, 184, 165), width=1,
    )
    hud.text((width_px - cw - 2, height_px - 34), coord_txt, fill=(226, 232, 240, 255), font=font_xs)

    merged = Image.alpha_composite(canvas, hud_layer).convert("RGB")

    encode_attempts = [
        (82, 0),
        (75, 0),
        (68, 0),
        (60, 2),
        (52, 2),
    ]
    for q_val, subs in encode_attempts:
        buf = io.BytesIO()
        merged.save(buf, format="JPEG", quality=q_val, subsampling=subs, optimize=True)
        raw_bytes = buf.getvalue()
        if len(raw_bytes) <= max_bytes or q_val == 52:
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            return f"data:image/jpeg;base64,{b64}"

    return ""


def build_report_map_pair_jpeg_b64(
    analysis: Dict[str, Any],
    overlay_key: str = "paleo_subsurface",
    basemap_key: str = "google_sat",
    opacity: float = 0.84,
    show_labels: bool = True,
    show_anm: bool = True,
    show_fallas: bool = True,
    show_runap: bool = True,
    show_targets: bool = True,
    width_px: int = 880,
    height_px: int = 620,
    use_remote_tiles: bool = True,
) -> Tuple[str, str]:
    """
    Descarga teselas satelitales HD y etiquetas UNA sola vez y compone dos imágenes sincronizadas:
    (analysis_map_uri, reference_map_uri).
    """
    meta = analysis.get("metadata") or {}
    bbox = _resolve_bbox(meta)
    _, view_merc = _expand_merc_to_aspect(bbox, width_px, height_px, pad_ratio=0.22)
    base_canvas, labels_img = _prepare_base_canvas_and_labels(
        analysis, bbox, view_merc, width_px, height_px,
        basemap_key=basemap_key, show_labels=show_labels, use_remote_tiles=use_remote_tiles,
    )

    analysis_map_uri = _render_map_jpeg_from_base(
        analysis=analysis,
        base_canvas=base_canvas,
        labels_img=labels_img,
        bbox=bbox,
        view_merc=view_merc,
        overlay_key=overlay_key,
        opacity=opacity,
        show_anm=show_anm,
        show_fallas=show_fallas,
        show_runap=show_runap,
        show_targets=show_targets,
        show_pins=show_targets,
        compact_pins=False,
        width_px=width_px,
        height_px=height_px,
        max_bytes=190_000,
    )

    reference_map_uri = _render_map_jpeg_from_base(
        analysis=analysis,
        base_canvas=base_canvas,
        labels_img=labels_img,
        bbox=bbox,
        view_merc=view_merc,
        overlay_key="none",
        opacity=1.0,
        show_anm=False,
        show_fallas=False,
        show_runap=False,
        show_targets=False,
        show_pins=show_targets,
        compact_pins=True,
        width_px=width_px,
        height_px=height_px,
        max_bytes=190_000,
    )
    return analysis_map_uri, reference_map_uri


def build_faithful_report_map_jpeg_b64(
    analysis: Dict[str, Any],
    overlay_key: str = "paleo_subsurface",
    basemap_key: str = "google_sat",
    opacity: float = 0.84,
    show_labels: bool = True,
    show_anm: bool = True,
    show_fallas: bool = True,
    show_runap: bool = True,
    show_targets: bool = True,
    width_px: int = 880,
    height_px: int = 620,
    use_remote_tiles: bool = True,
) -> str:
    """Wrapper retrocompatible que retorna únicamente la imagen principal de análisis."""
    meta = analysis.get("metadata") or {}
    bbox = _resolve_bbox(meta)
    _, view_merc = _expand_merc_to_aspect(bbox, width_px, height_px, pad_ratio=0.22)
    base_canvas, labels_img = _prepare_base_canvas_and_labels(
        analysis, bbox, view_merc, width_px, height_px,
        basemap_key=basemap_key, show_labels=show_labels, use_remote_tiles=use_remote_tiles,
    )
    return _render_map_jpeg_from_base(
        analysis=analysis,
        base_canvas=base_canvas,
        labels_img=labels_img,
        bbox=bbox,
        view_merc=view_merc,
        overlay_key=overlay_key,
        opacity=opacity,
        show_anm=show_anm,
        show_fallas=show_fallas,
        show_runap=show_runap,
        show_targets=show_targets,
        show_pins=show_targets,
        compact_pins=False,
        width_px=width_px,
        height_px=height_px,
        max_bytes=190_000,
    )


def _recommended_target_action(t: Dict[str, Any], deposit_model: str) -> str:
    in_runap = bool(t.get("is_env_restricted") or t.get("in_protected_area"))
    if in_runap:
        return "Verificar límite ambiental (RUNAP / restringido) antes de intervenir."
    if not bool(t.get("is_free_area", True)):
        return "Área titulada o en solicitud ANM: validar titularidad, cesión o acuerdo."

    alt_txt = _clean_report_text(t.get("dominant_alteration") or "")
    is_aluv = ("Paleocanal" in alt_txt) or ("Aluvial" in alt_txt) or deposit_model in ("aluvial_placer", "auto_dual")
    p_code = str(t.get("priority_code") or "")
    if p_code == "P1":
        if is_aluv:
            return "Prioritario P1 (Área Libre): apique / cateo en gravas y trazado en campo."
        return "Prioritario P1 (Área Libre): mapeo estructural y muestreo físico de veta/roca."
    if p_code == "P2":
        return "Prioritario P2: verificación geológica en campo y muestra de control."
    return "Seguimiento exploratorio P3: reconocimiento superficial."


def _extract_lot_vertices(roi_geojson: Optional[Dict[str, Any]]) -> List[Tuple[float, float]]:
    if not isinstance(roi_geojson, dict):
        return []
    geom = roi_geojson.get("geometry") if roi_geojson.get("type") == "Feature" else roi_geojson
    if not isinstance(geom, dict):
        return []
    gtype = geom.get("type")
    coords = geom.get("coordinates") or []
    ring: List[Any] = []
    if gtype == "Polygon" and coords:
        ring = coords[0]
    elif gtype == "MultiPolygon" and coords and coords[0]:
        ring = coords[0][0]
    pts: List[Tuple[float, float]] = []
    for c in ring:
        if isinstance(c, (list, tuple)) and len(c) >= 2:
            pts.append((float(c[1]), float(c[0])))  # (lat, lon)
    if len(pts) > 2 and abs(pts[0][0] - pts[-1][0]) < 1e-6 and abs(pts[0][1] - pts[-1][1]) < 1e-6:
        pts.pop()
    return pts


def _build_paired_vertices_html(verts: List[Tuple[float, float]], roi_area_ha: Any) -> str:
    """Tabla compacta de vértices del lote organizada en 2 columnas emparejadas."""
    if not verts:
        return ""
    verts_show = verts[:24]
    extra_note = f" (mostrando 24 de {len(verts)} vértices)" if len(verts) > 24 else ""
    mid = (len(verts_show) + 1) // 2
    left_v = verts_show[:mid]
    right_v = verts_show[mid:]
    rows_html = ""
    for i in range(mid):
        l_lat, l_lon = left_v[i]
        l_dms = f"{_decimal_to_dms(l_lat, True)} · {_decimal_to_dms(l_lon, False)}"
        left_cells = (
            f"<td><strong>V{i + 1}</strong></td>"
            f"<td class='mono'>{l_lat:.6f}, {l_lon:.6f}<br><small style='color:#475569;'>{html.escape(l_dms)}</small></td>"
        )
        if i < len(right_v):
            r_lat, r_lon = right_v[i]
            r_dms = f"{_decimal_to_dms(r_lat, True)} · {_decimal_to_dms(r_lon, False)}"
            right_cells = (
                f"<td><strong>V{mid + i + 1}</strong></td>"
                f"<td class='mono'>{r_lat:.6f}, {r_lon:.6f}<br><small style='color:#475569;'>{html.escape(r_dms)}</small></td>"
            )
        else:
            right_cells = "<td></td><td></td>"
        rows_html += f"<tr>{left_cells}{right_cells}</tr>"
    return (
        f"<div class='vertices-wrap'>"
        f"<div style='font-size:10.8px;font-weight:700;color:#065f46;margin-bottom:3px;'>"
        f"📐 Perímetro del Lote Evaluado{extra_note} ({roi_area_ha} ha)</div>"
        f"<table class='compact-tbl'><thead><tr><th>Vért.</th><th>WGS84 / GMS</th><th>Vért.</th><th>WGS84 / GMS</th></tr></thead>"
        f"<tbody>{rows_html}</tbody></table></div>"
    )


def build_standalone_html_report(analysis: Dict[str, Any]) -> str:
    """Genera un informe ejecutivo y de campo compacto, listo para imprimir/PDF, con doble vista satelital."""
    meta = analysis.get("metadata", {})
    prosp = analysis.get("prospectivity_summary", {})
    diag = analysis.get("diagnostics", {})
    sgc = analysis.get("sgc_metrics", {})
    legal = analysis.get("legal_status", {})
    targets = analysis.get("targets", [])
    plan = analysis.get("geoai_plan", {})
    audit = analysis.get("methodology_audit", {})
    fav_info = analysis.get("favorability_info", {})
    vec = analysis.get("vector_layers", {})
    comp = prosp.get("component_scores", {})
    st_stats = prosp.get("structural_stats", {})
    sub = prosp.get("subsurface_summary") or {}
    verdict = prosp.get("gold_verdict") or {}
    tiers = prosp.get("color_scale_tiers") or []

    deposit_model = str(fav_info.get("deposit_model") or audit.get("deposit_model_key") or "auto_dual")
    model_label = _clean_report_text(audit.get("deposit_model_label") or deposit_model.replace("_", " ").title())
    is_open_ocean = bool(diag.get("is_open_ocean", False))

    default_overlay = "paleo_subsurface"
    main_map_uri, ref_map_uri = build_report_map_pair_jpeg_b64(
        analysis,
        overlay_key=default_overlay,
        basemap_key="google_sat",
        opacity=0.84,
        show_labels=True,
        show_anm=True,
        show_fallas=True,
        show_runap=True,
        show_targets=True,
    )
    main_map_cap = (
        f"<strong>{html.escape(LAYER_REPORT_META[default_overlay]['title'])}:</strong> "
        f"{html.escape(LAYER_REPORT_META[default_overlay]['caption'])}"
    )
    main_map_legend = build_layer_legend_html(default_overlay)

    roi_name = html.escape(_clean_report_text(meta.get("roi_name", "Cuadrante Evaluado")) or "Cuadrante Evaluado")
    c_lat = float(meta.get("center_lat", 0.0))
    c_lon = float(meta.get("center_lon", 0.0))
    center_dms = f"{_decimal_to_dms(c_lat, True)} · {_decimal_to_dms(c_lon, False)}"

    roi_km_val = float(meta.get("roi_size_km") or 4.0)
    roi_area_ha = meta.get("roi_area_ha") or round((roi_km_val ** 2) * 100.0, 2)
    if meta.get("is_custom_polygon"):
        roi_dim_lbl = "Polígono de Lote / Finca"
    elif roi_km_val < 1.0:
        side_m = int(round(roi_km_val * 1000))
        roi_dim_lbl = f"{side_m}×{side_m} m"
    else:
        roi_dim_lbl = f"{roi_km_val:g}×{roi_km_val:g} km"

    # Colores del veredicto ejecutivo
    lv = verdict.get("level_code", "")
    if lv in ("MUY_ALTA", "ALTA"):
        v_bg, v_bdr, v_ink = "#ecfdf5", "#10b981", "#065f46"
    elif lv == "MODERADA":
        v_bg, v_bdr, v_ink = "#fffbeb", "#f59e0b", "#92400e"
    else:
        v_bg, v_bdr, v_ink = "#f1f5f9", "#64748b", "#334155"

    v_headline = html.escape(
        _clean_report_text(verdict.get("headline") or prosp.get("classification_label") or "Estudio Completado")
    )
    v_explain = html.escape(
        _clean_report_text(verdict.get("plain_explanation") or plan.get("executive_narrative") or "")
    )

    # KPI Legal / Ambiental consolidado
    anm_feats = (vec.get("titulos_vigentes") or {}).get("features") or []
    anm_inside_feats = [f for f in anm_feats if ((f or {}).get("properties") or {}).get("_geoau_scope") != "nearby"]
    anm_nearby_feats = [f for f in anm_feats if ((f or {}).get("properties") or {}).get("_geoau_scope") == "nearby"]
    runap_feats = (vec.get("areas_protegidas_runap") or {}).get("features") or []
    restr_feats = (vec.get("zonas_restringidas") or {}).get("features") or []
    n_runap = max(int(legal.get("environmental_restrictions_count") or 0), len(runap_feats))
    n_ethnic = max(int(legal.get("ethnic_restricted_count") or 0), len(restr_feats))
    free_cnt = int(prosp.get("free_targets_count") or sum(1 for t in targets if t.get("is_free_area", True)))
    p1_cnt = sum(1 for t in targets if t.get("priority_code") == "P1")

    if (n_runap + n_ethnic) > 0:
        legal_kpi_val = "Alerta Ambiental"
        legal_kpi_col = "#b91c1c"
        legal_kpi_sub = f"{n_runap} RUNAP / {n_ethnic} Restring. · {len(anm_inside_feats)} título(s) ANM"
    elif len(anm_inside_feats) > 0:
        legal_kpi_val = "Libre RUNAP"
        legal_kpi_col = "#1d4ed8"
        legal_kpi_sub = f"{free_cnt} foco(s) libre(s) · {len(anm_inside_feats)} título(s) ANM en área"
    else:
        legal_kpi_val = "Viable (Área Libre)"
        legal_kpi_col = "#065f46"
        legal_kpi_sub = (
            f"Libre en sector ({len(anm_nearby_feats)} título(s) aledaño(s))"
            if anm_nearby_feats
            else "Sin traslape RUNAP ni títulos ANM vigentes"
        )

    # Vértices del lote (solo si es polígono personalizado) en 2 columnas emparejadas
    lot_vertices_html = ""
    if meta.get("is_custom_polygon"):
        verts = _extract_lot_vertices(meta.get("roi_geojson"))
        lot_vertices_html = _build_paired_vertices_html(verts, roi_area_ha)

    # Tabla de Blancos Prioritarios para Campo
    rows_targets = ""
    for t in targets[:18]:
        pk_lat = float(t.get("peak_lat", t["lat"]))
        pk_lon = float(t.get("peak_lon", t["lon"]))
        dms_pair = f"{_decimal_to_dms(pk_lat, True)} · {_decimal_to_dms(pk_lon, False)}"
        leg_st = _clean_report_text(t.get("legal_state", "Área Libre")) or "Área Libre"
        in_runap = bool(t.get("is_env_restricted") or t.get("in_protected_area"))
        is_free = (not in_runap) and bool(t.get("is_free_area", True))
        if in_runap:
            leg_col, leg_bg = "#991b1b", "#fee2e2"
        elif is_free:
            leg_col, leg_bg = "#065f46", "#d1fae5"
        else:
            leg_col, leg_bg = "#1e40af", "#dbeafe"
        env_badge = "<span class='pill-err'>⛔ En RUNAP</span>" if in_runap else "<span class='pill-ok'>✅ Libre RUNAP</span>"
        gmaps_url = f"https://www.google.com/maps?q={pk_lat},{pk_lon}"
        rec_action = _recommended_target_action(t, deposit_model)
        alt_clean = _clean_report_text(t.get("dominant_alteration", "")) or "Indicio superficial"

        rows_targets += (
            f"<tr>"
            f"<td><strong>{html.escape(str(t.get('id', '#' + str(t.get('rank', '')))))}</strong><br>"
            f"<small>{html.escape(str(t.get('priority_code', '')))}</small></td>"
            f"<td><a href='{gmaps_url}' target='_blank' style='color:#b45309;text-decoration:none;font-weight:700;'>"
            f"{pk_lat:.6f}, {pk_lon:.6f} ↗</a><br><small class='mono' style='color:#475569;'>{html.escape(dms_pair)}</small></td>"
            f"<td><strong>{round(float(t.get('score_max', 0)) * 100, 1)}%</strong><br><small>{t.get('area_ha', 0)} ha</small></td>"
            f"<td>{html.escape(alt_clean)}</td>"
            f"<td><span style='background:{leg_bg};color:{leg_col};padding:1px 6px;border-radius:99px;font-size:9.6px;font-weight:700;display:inline-block;'>{html.escape(leg_st)}</span><br><div style='margin-top:2px;'>{env_badge}</div></td>"
            f"<td>{html.escape(rec_action)}</td>"
            f"</tr>"
        )
    if not rows_targets:
        rows_targets = "<tr><td colspan='6'>No se delimitaron focos puntuales sobre el umbral configurado en esta área.</td></tr>"

    # Barras de 4 pilares ejecutivos + tabla compacta de distribución
    pillars = [
        ("Indicios Minerales", float(comp.get("spectral", 0)), "#f59e0b"),
        ("Relieve y Estructura", float(comp.get("structural", 0)), "#0ea5e9"),
        ("Contexto Geológico", float(comp.get("geological_sgc", 0)), "#10b981"),
        ("Señal de Subsuelo", float(comp.get("geophysical", 0)), "#8b5cf6"),
    ]
    pillars_html = ""
    for p_lbl, p_val, p_col in pillars:
        w_pct = max(0.0, min(100.0, p_val))
        pillars_html += (
            f"<div class='pillar-row'>"
            f"<div class='pillar-meta'><span>{html.escape(p_lbl)}</span><strong>{p_val:.1f}%</strong></div>"
            f"<div class='pillar-track'><div class='pillar-fill' style='width:{w_pct:.1f}%;background:{p_col};'></div></div>"
            f"</div>"
        )

    rows_tiers = ""
    for tr in tiers:
        hex_c = html.escape(str(tr.get("color_hex", "#64748b")))
        rows_tiers += (
            f"<tr>"
            f"<td><span class='swatch' style='background:{hex_c};'></span> <strong>{html.escape(str(tr.get('short_label', tr.get('label', ''))))}</strong></td>"
            f"<td><strong>{html.escape(str(tr.get('range_label', '')))}</strong></td>"
            f"<td>{tr.get('area_ha', 0)} ha</td>"
            f"<td>{tr.get('pct_of_roi', 0)}%</td>"
            f"</tr>"
        )

    surf = audit.get("surface_breakdown", diag.get("mask_stats", {}))

    # Títulos Mineros ANM y Áreas RUNAP detalladas
    rows_anm = ""
    for f_anm in anm_inside_feats[:10]:
        pr = (f_anm or {}).get("properties") or {}
        ficha = pr.get("_geoau_ficha") if isinstance(pr.get("_geoau_ficha"), dict) else {}
        exp = ficha.get("expediente") or pr.get("CODIGO_EXPEDIENTE") or pr.get("NUMERO_EXPEDIENTE") or pr.get("EXPEDIENTE") or "Vigente"
        tit = ficha.get("titular") or pr.get("NOMBRE_DE_TITULAR") or pr.get("TITULAR") or "Concesión Minera ANM"
        id_doc = ficha.get("identificacion") or ""
        mins = ficha.get("minerales") or pr.get("MINERALES") or "Metales Preciosos / Oro"
        etapa = ficha.get("etapa") or pr.get("ETAPA") or "Vigente"
        modalidad = ficha.get("modalidad") or pr.get("MODALIDAD") or ""
        area_val = ficha.get("area_ha")
        if area_val is None:
            try:
                area_val = round(float(pr.get("AREA_HA") or pr.get("AREA_HECTAREAS") or 0.0), 2)
            except Exception:
                area_val = 0.0
        area_txt = f"{float(area_val):,.2f} ha" if area_val and float(area_val) > 0 else "—"
        f_term = ficha.get("fecha_terminacion_display") or ""
        estado = ficha.get("estado") or pr.get("ESTADO") or "Vigente"
        pto_txt = ficha.get("pto_pti") or ""
        env_txt = ficha.get("instrumento_ambiental") or ""
        req_parts = []
        if pto_txt:
            req_parts.append(f"PTO: {pto_txt}")
        if env_txt:
            req_parts.append(f"Amb.: {env_txt}")
        req_html = "<br><span style='font-size:9.3px;color:#475569;'>" + html.escape(" · ".join(req_parts)) + "</span>" if req_parts else ""
        tit_sub = f"<br><span style='font-size:9.3px;color:#475569;'>{html.escape(str(id_doc))}</span>" if id_doc else ""
        etapa_sub = f"<br><span style='font-size:9.3px;color:#475569;'>{html.escape(str(modalidad))}</span>" if modalidad and modalidad != etapa else ""
        vig_sub = f"<br><span style='font-size:9.3px;color:#475569;'>Vence: {html.escape(str(f_term))}</span>" if f_term else ""
        rows_anm += (
            f"<tr>"
            f"<td><strong>{html.escape(str(exp))}</strong><br><span style='font-size:9.3px;color:#6d28d9;font-weight:700;'>{html.escape(str(estado))}</span></td>"
            f"<td>{html.escape(str(tit))}{tit_sub}</td>"
            f"<td>{html.escape(str(mins))}</td>"
            f"<td>{html.escape(str(etapa))}{etapa_sub}</td>"
            f"<td>{html.escape(area_txt)}{vig_sub}{req_html}</td>"
            f"</tr>"
        )

    nearby_anm_note = (
        f"<p style='font-size:10.4px;color:#475569;margin:4px 0 0;'>🔎 Se visualizan además <strong>{len(anm_nearby_feats)} título(s) minero(s) aledaño(s)</strong> en los alrededores del sector evaluado.</p>"
        if anm_nearby_feats
        else ""
    )
    anm_table_html = (
        (
            f"<table><thead><tr><th>Expediente ANM</th><th>Titular / ID</th><th>Minerales</th><th>Etapa / Modalidad</th><th>Área, Vigencia y Requisitos</th></tr></thead>"
            f"<tbody>{rows_anm}</tbody></table>"
            if rows_anm
            else "<p style='font-size:10.6px;color:#065f46;background:#ecfdf5;padding:6px 10px;border-radius:6px;margin:4px 0;'>✅ No se detectaron títulos mineros vigentes superpuestos dentro del sector evaluado en el catastro ANM consultado.</p>"
        )
        + nearby_anm_note
    )

    runap_notes: List[str] = []
    for f_r in runap_feats[:6]:
        pr = (f_r or {}).get("properties") or {}
        nm = pr.get("ap_nombre") or pr.get("NOMBRE") or "Área Protegida"
        cat = pr.get("ap_categoria") or pr.get("CATEGORIA") or "RUNAP"
        runap_notes.append(f"⛔ <strong>{html.escape(str(nm))}</strong> ({html.escape(str(cat))})")
    for f_z in restr_feats[:6]:
        pr = (f_z or {}).get("properties") or {}
        nm = pr.get("NOMBRE") or pr.get("TIPO") or "Zona Restringida"
        runap_notes.append(f"⚠️ <strong>{html.escape(str(nm))}</strong> (Zona Minera Restringida / Étnica)")
    env_alert_clean = _clean_report_text(legal.get("environmental_alert", "Sin áreas protegidas nacionales superpuestas."))
    runap_html = (
        "<div style='font-size:10.6px;color:#991b1b;background:#fef2f2;border:1px solid #fecaca;padding:6px 10px;border-radius:6px;margin-top:6px;'>"
        + "<br>".join(runap_notes)
        + "</div>"
        if runap_notes
        else "<p style='font-size:10.6px;color:#065f46;margin:5px 0 0;'>✅ <strong>Restricciones Ambientales (RUNAP / Étnicas):</strong> "
        + html.escape(env_alert_clean)
        + "</p>"
    )

    # Plan práctico de verificación (100% libre de detalles técnicos internos)
    field_narrative, field_phases = _build_report_field_plan(
        deposit_model=deposit_model,
        p1_cnt=p1_cnt,
        targets_cnt=len(targets),
        free_cnt=free_cnt,
        n_runap=n_runap,
        is_open_ocean=is_open_ocean,
    )
    phases_html = ""
    for ph in field_phases:
        items = "".join(f"<li>{html.escape(str(act))}</li>" for act in ph.get("actions", []))
        phases_html += f"<div class='phase'><h4>{html.escape(str(ph.get('phase', '')))}</h4><ul>{items}</ul></div>"

    safe_file_slug = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in str(meta.get("roi_name", "GeoAu")))[:48]
    elev_min = st_stats.get("elevation_min_m", "--")
    elev_max = st_stats.get("elevation_max_m", "--")
    slope_mean = st_stats.get("slope_mean_deg", "--")
    dom_litho = _clean_report_text(sgc.get("dominant_lithology", "Consulta regional SGC")) or "Consulta regional SGC"
    litho_cls = _clean_report_text(sgc.get("lithology_class", "Moderada")) or "Moderada"
    legal_summary_clean = _clean_report_text(legal.get("status_summary", "Consulta regional completada"))

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<title>Informe GeoAu — {roi_name}</title>
<style>
  @page {{ size: letter portrait; margin: 9mm 10mm; }}
  * {{ box-sizing: border-box; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }}
  body {{ font-family: 'Segoe UI', Inter, Roboto, Arial, sans-serif; color: #1c2430; margin: 14px auto; max-width: 960px; font-size: 11px; line-height: 1.38; background: #fff; }}
  .mono {{ font-family: 'JetBrains Mono', Consolas, monospace; }}
  .action-bar {{ position: sticky; top: 6px; z-index: 50; background: #0f172a; color: #f8fafc; padding: 8px 12px; border-radius: 8px; display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 12px; box-shadow: 0 6px 20px rgba(15,23,42,0.2); }}
  .action-bar small {{ color: #cbd5e1; font-size: 11px; }}
  .action-btns {{ display: flex; gap: 7px; flex-wrap: wrap; }}
  .btn-print {{ background: #f59e0b; color: #0f172a; border: none; padding: 7px 14px; border-radius: 6px; font-weight: 800; cursor: pointer; font-size: 11.5px; }}
  .btn-save {{ background: #1e293b; color: #f8fafc; border: 1px solid #475569; padding: 7px 12px; border-radius: 6px; font-weight: 700; cursor: pointer; font-size: 11.5px; }}
  header {{ border-bottom: 2.5px solid #f59e0b; padding-bottom: 8px; margin-bottom: 9px; display: flex; justify-content: space-between; align-items: flex-end; gap: 12px; flex-wrap: wrap; }}
  h1 {{ margin: 0 0 2px 0; font-size: 17.5px; color: #0f172a; }}
  h2 {{ font-size: 12.6px; color: #92400e; border-left: 3.5px solid #f59e0b; padding-left: 8px; margin-top: 12px; margin-bottom: 6px; break-after: avoid; page-break-after: avoid; }}
  .verdict-banner {{ background: {v_bg}; border: 1.5px solid {v_bdr}; border-left: 5px solid {v_bdr}; border-radius: 8px; padding: 8px 12px; margin-bottom: 8px; break-inside: avoid; }}
  .verdict-title {{ font-size: 13.5px; font-weight: 800; color: {v_ink}; margin-bottom: 2px; }}
  .verdict-sub {{ font-size: 11px; color: #1e293b; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin: 0 0 10px; break-inside: avoid; }}
  .kpi {{ background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 7px; padding: 7px 9px; }}
  .kpi .lbl {{ font-size: 9px; text-transform: uppercase; color: #64748b; letter-spacing: 0.04em; font-weight: 700; }}
  .kpi .val {{ font-size: 15px; font-weight: 800; color: #0f172a; margin-top: 2px; }}
  .kpi .sub {{ font-size: 9.6px; color: #475569; margin-top: 1px; }}
  .maps-pair-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; break-inside: avoid; }}
  .map-hero-card {{ border: 1.2px solid #cbd5e1; border-radius: 8px; overflow: hidden; background: #0f172a; display: flex; flex-direction: column; }}
  .map-hero-card img {{ display: block; width: 100%; height: auto; }}
  .map-cap {{ background: #f8fafc; color: #334155; padding: 6px 8px; font-size: 9.8px; line-height: 1.3; border-top: 1px solid #cbd5e1; flex: 1; }}
  .plasma-legend {{ margin-top: 6px; padding: 6px 10px; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 7px; font-size: 9.8px; color: #334155; break-inside: avoid; }}
  .plasma-bar {{ height: 8px; border-radius: 99px; margin: 4px 0 3px; }}
  .plasma-ticks {{ display: flex; justify-content: space-between; font-weight: 600; color: #475569; font-size: 9.3px; }}
  .vertices-wrap {{ margin-top: 7px; }}
  .summary-split {{ display: grid; grid-template-columns: 1fr 1.2fr; gap: 10px; align-items: start; break-inside: avoid; }}
  .pillars-card {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 7px; padding: 8px 10px; }}
  .pillar-row {{ margin-bottom: 6px; }}
  .pillar-row:last-child {{ margin-bottom: 0; }}
  .pillar-meta {{ display: flex; justify-content: space-between; font-size: 10.2px; margin-bottom: 2px; }}
  .pillar-track {{ height: 7px; background: #e2e8f0; border-radius: 99px; overflow: hidden; }}
  .pillar-fill {{ height: 100%; border-radius: 99px; }}
  .terrain-note {{ margin-top: 7px; font-size: 9.9px; background: #ffffff; border: 1px solid #cbd5e1; border-radius: 6px; padding: 6px 8px; color: #334155; line-height: 1.38; }}
  .phases-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 6px; }}
  .phase {{ background: #fffbeb; border: 1px solid #fde68a; border-radius: 7px; padding: 7px 9px; break-inside: avoid; }}
  .phase h4 {{ margin: 0 0 3px 0; color: #92400e; font-size: 10.8px; }}
  .phase ul {{ margin: 0; padding-left: 15px; font-size: 9.9px; line-height: 1.34; }}
  .scope-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 9px; margin-top: 8px; break-inside: avoid; }}
  .scope-box {{ border-radius: 7px; padding: 7px 10px; font-size: 10px; line-height: 1.34; }}
  .scope-box.ok {{ background: #ecfdf5; border: 1px solid #a7f3d0; }}
  .scope-box.warn {{ background: #fffbeb; border: 1px solid #fde68a; }}
  .scope-box ul {{ margin: 3px 0 0 0; padding-left: 15px; }}
  .swatch {{ display: inline-block; width: 10px; height: 10px; border-radius: 2px; vertical-align: middle; margin-right: 4px; border: 1px solid rgba(0,0,0,0.2); }}
  .pill-ok {{ background: #d1fae5; color: #065f46; padding: 1px 6px; border-radius: 99px; font-size: 9.4px; font-weight: 700; white-space: nowrap; }}
  .pill-err {{ background: #fee2e2; color: #991b1b; padding: 1px 6px; border-radius: 99px; font-size: 9.4px; font-weight: 700; white-space: nowrap; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 4px; font-size: 10.2px; }}
  thead {{ display: table-header-group; }}
  tr {{ break-inside: avoid; page-break-inside: avoid; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 4px 6px; text-align: left; vertical-align: top; }}
  th {{ background: #0f172a; color: #f8fafc; font-weight: 700; font-size: 9.8px; }}
  tr:nth-child(even) td {{ background: #f8fafc; }}
  .compact-tbl {{ margin-top: 2px; font-size: 9.5px; }}
  .compact-tbl th, .compact-tbl td {{ padding: 3px 5px; }}
  .report-footer {{ margin-top: 10px; padding-top: 6px; border-top: 1px solid #cbd5e1; font-size: 9.2px; color: #64748b; text-align: center; }}
  @media (max-width: 680px) {{
    .maps-pair-grid, .summary-split, .scope-grid, .phases-grid {{ grid-template-columns: 1fr; }}
    .kpi-grid {{ grid-template-columns: repeat(2, 1fr); }}
  }}
  @media print {{
    .no-print {{ display: none !important; }}
    body {{ margin: 0; max-width: none; }}
    h2 {{ break-after: avoid; page-break-after: avoid; }}
  }}
</style>
</head>
<body>
<div class="no-print action-bar">
  <small>💡 En impresión elija <strong>«Guardar como PDF»</strong> y active <strong>«Gráficos de fondo»</strong> para conservar ambos mapas y colores.</small>
  <div class="action-btns">
    <button type="button" class="btn-save" onclick="downloadSelfHtml()">⬇ Guardar .HTML</button>
    <button type="button" class="btn-print" onclick="window.print()">🖨️ Imprimir / Guardar PDF</button>
  </div>
</div>

<header>
  <div>
    <h1>GeoAu — Informe Ejecutivo y de Campo</h1>
    <div style="font-size:10.8px;color:#334155;">
      Zona: <strong>{roi_name}</strong> · Área: <strong>{roi_area_ha} ha</strong> ({roi_dim_lbl}) ·
      Modelo: <strong>{html.escape(model_label)}</strong><br>
      Centro GPS: <strong class="mono">({c_lat:.6f}, {c_lon:.6f})</strong> · <span class="mono">{html.escape(center_dms)}</span>
    </div>
  </div>
  <div style="text-align:right;font-size:10px;color:#64748b;">
    Fecha UTC: {html.escape(str(meta.get('timestamp', '')[:19]))}<br>
    Estudio: <strong>Prospección Satelital GeoAu</strong>
  </div>
</header>

<div class="verdict-banner">
  <div class="verdict-title">{v_headline}</div>
  <div class="verdict-sub">{v_explain}</div>
</div>

<div class="kpi-grid">
  <div class="kpi">
    <div class="lbl">Potencial Aurífero</div>
    <div class="val">{prosp.get('mpi', 0)} / 100</div>
    <div class="sub">Clase {html.escape(str(prosp.get('classification_code', 'Q3')))} · Confianza {html.escape(str(prosp.get('confidence', 'Media')))}</div>
  </div>
  <div class="kpi">
    <div class="lbl">Subsuelo / Paleocanales</div>
    <div class="val">{sub.get('subsurface_mpi', '--')} / 100</div>
    <div class="sub">{sub.get('paleochannel_area_ha', 0)} ha de interés</div>
  </div>
  <div class="kpi">
    <div class="lbl">Focos Detectados</div>
    <div class="val">{len(targets)} focos</div>
    <div class="sub">{p1_cnt} Prioridad 1 · {free_cnt} en área libre</div>
  </div>
  <div class="kpi">
    <div class="lbl">Viabilidad Legal / Ambiental</div>
    <div class="val" style="color:{legal_kpi_col};font-size:13.5px;">{legal_kpi_val}</div>
    <div class="sub">{html.escape(legal_kpi_sub)}</div>
  </div>
</div>

<h2>1. Comparativa Satelital del Área Evaluada</h2>
<div class="maps-pair-grid">
  <div class="map-hero-card">
    <img id="reportMainMapImg" src="{main_map_uri}" alt="Mapa de prospección aurífera GeoAu" />
    <div id="reportMainMapCap" class="map-cap">{main_map_cap}</div>
  </div>
  <div class="map-hero-card">
    <img id="reportRefMapImg" src="{ref_map_uri}" alt="Referencia satelital natural GeoAu" />
    <div id="reportRefMapCap" class="map-cap"><strong>Referencia Satelital (Terreno Natural):</strong> Vista limpia sin capa de colores, con perímetro y puntos clave para orientación en campo.</div>
  </div>
</div>
<div id="reportMainMapLegend" class="plasma-legend">{main_map_legend}</div>
{lot_vertices_html}

<h2>2. Puntos Prioritarios para Verificación en Campo (GPS Directo)</h2>
<table>
  <thead>
    <tr>
      <th>Foco</th>
      <th>Coordenada Pico (WGS84 / GMS)</th>
      <th>Potencial / Área</th>
      <th>Tipo / Evidencia</th>
      <th>Catastro ANM &amp; RUNAP</th>
      <th>Acción Recomendada en Campo</th>
    </tr>
  </thead>
  <tbody>{rows_targets}</tbody>
</table>

<h2>3. Resumen de Evidencia y Condiciones del Terreno</h2>
<div class="summary-split">
  <div class="pillars-card">
    {pillars_html}
    <div class="terrain-note">
      <strong>Roca Caja (SGC):</strong> {html.escape(dom_litho)} ({html.escape(litho_cls)})<br>
      <strong>Fallas cercanas:</strong> {sgc.get('fault_count', 0)} trazas (mín. {sgc.get('nearest_fault_km', 'N/A')} km)<br>
      <strong>Elevación / pendiente:</strong> {elev_min}–{elev_max} msnm · media {slope_mean}°<br>
      <strong>Cobertura:</strong> Área observable {surf.get('valid_rock_soil_pct', 0)}% · Vegetación densa {surf.get('vegetation_masked_pct', 0)}% · Nubes {surf.get('cloud_nodata_pct', 0)}%
    </div>
  </div>
  <div>
    <table class="compact-tbl">
      <thead><tr><th>Nivel</th><th>Rango</th><th>Área</th><th>%</th></tr></thead>
      <tbody>{rows_tiers or "<tr><td colspan='4'>Sin desglose cuantitativo disponible.</td></tr>"}</tbody>
    </table>
  </div>
</div>

<h2>4. Situación Catastral Minera (ANM) y Ambiental (RUNAP)</h2>
<p style="font-size:10.6px;margin:2px 0 5px;">
  <strong>Resumen Catastral (ANM):</strong> {html.escape(legal_summary_clean)}.
</p>
{anm_table_html}
{runap_html}

<h2>5. Plan Práctico de Verificación y Alcance del Estudio</h2>
<p style="font-size:10.6px;margin:2px 0 4px;">{html.escape(field_narrative)}</p>
<div class="phases-grid">
  {phases_html}
</div>
<div class="scope-grid">
  <div class="scope-box ok">
    <strong style="color:#065f46;">✅ Qué entrega este informe</strong>
    <ul>
      <li>Priorización espacial de focos de mayor interés aurífero en superficie y subsuelo.</li>
      <li>Coordenadas GPS de verificación directa para organizar recorridos de campo.</li>
      <li>Referencia satelital limpia para orientación de accesos, drenajes y linderos.</li>
      <li>Cruce preliminar catastral ANM y de alertas ambientales RUNAP sobre el área.</li>
    </ul>
  </div>
  <div class="scope-box warn">
    <strong style="color:#92400e;">🛠️ Validaciones requeridas en terreno</strong>
    <ul>
      <li>Inspección geológica directa sobre afloramientos, drenajes y estructuras del sector.</li>
      <li>Muestreo físico, apiques o cateos de control en los focos priorizados.</li>
      <li>Ensayos certificados de laboratorio para confirmar presencia y ley económica de oro.</li>
      <li>Validación jurídica oficial ante la autoridad minera y ambiental competente.</li>
    </ul>
  </div>
</div>

<div class="report-footer">
  Informe generado con tecnología propietaria GeoAu. Documento de uso exploratorio preliminar; no constituye certificación de reservas ni sustituye verificación oficial ante autoridades mineras o ambientales.
</div>

<script>
function downloadSelfHtml() {{
  const blob = new Blob([document.documentElement.outerHTML], {{ type: 'text/html;charset=utf-8' }});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'Informe_GeoAu_{safe_file_slug}.html';
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1500);
}}
window.addEventListener('load', () => {{
  if (window.__GEOAU_AUTOPRINT__) {{
    setTimeout(() => window.print(), 280);
  }}
}});
</script>
</body>
</html>"""
