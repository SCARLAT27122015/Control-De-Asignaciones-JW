"""
Extractor web de programas semanales (wol.jw.org) con manifiesto local en JSON (wol_manifest.json).
Permite generar/actualizar un manifiesto para un rango de fechas y consultar asignaciones y enlaces
sin hacer peticiones repetidas al sitio web durante la carga de PDFs, formularios o envíos WhatsApp.
"""

import argparse
from datetime import date, datetime
from difflib import SequenceMatcher
from functools import lru_cache
import json
import os
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import requests

import agenda_service

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MANIFEST_PATH = os.path.join(BASE_DIR, 'wol_manifest.json')

WOL_BASE = "https://wol.jw.org"
WOL_LIBRARY_URL = "https://wol.jw.org/es/wol/library/r4/lp-s/biblioteca/gu%C3%ADa-de-actividades"

HTTP_HEADERS = {
    'User-Agent': 'Mozilla/5.0',
    'Accept-Language': 'es-ES,es;q=0.9',
}

MESES_ES = {
    'enero': 1,
    'febrero': 2,
    'marzo': 3,
    'abril': 4,
    'mayo': 5,
    'junio': 6,
    'julio': 7,
    'agosto': 8,
    'septiembre': 9,
    'setiembre': 9,
    'octubre': 10,
    'noviembre': 11,
    'diciembre': 12,
}

BIMESTER_START_MONTHS = {
    1: 'enero',
    2: 'enero',
    3: 'marzo',
    4: 'marzo',
    5: 'mayo',
    6: 'mayo',
    7: 'julio',
    8: 'julio',
    9: 'septiembre',
    10: 'septiembre',
    11: 'noviembre',
    12: 'noviembre',
}


def _fetch_html(url: str, timeout: int = 20) -> str:
    resp = requests.get(url, headers=HTTP_HEADERS, timeout=timeout)
    resp.raise_for_status()
    return resp.text


@lru_cache(maxsize=512)
def resolve_wol_url(href: str) -> str:
    """Convierte un href de wol.jw.org a URL absoluta y resuelve redirecciones /pc/ o /bc/."""
    if not href:
        return ''
    full = urljoin(WOL_BASE, href.strip())
    if '/wol/pc/' in full or '/wol/bc/' in full:
        try:
            resp = requests.get(full, headers=HTTP_HEADERS, timeout=10, allow_redirects=True)
            if resp.status_code < 400 and resp.url:
                return resp.url
        except Exception:
            pass
    return full


def _parse_spanish_date_range(text: str, default_year: int) -> tuple[date, date] | None:
    """
    Parsea textos de rango semanal de wol.jw.org, por ejemplo:
    - '2-8 de noviembre'
    - '30 de noviembre a 6 de diciembre'
    - '28 de diciembre de 2026 a 3 de enero de 2027'
    - '29 de diciembre a 4 de enero'
    """
    clean = agenda_service.strip_accents_lower(text)
    clean = re.sub(r'\s+', ' ', clean).strip()

    m_cross = re.match(
        r'^(\d{1,2})\s+de\s+([a-z]+)(?:\s+de\s+(\d{4}))?\s*(?:a|al|-)\s*(\d{1,2})\s+de\s+([a-z]+)(?:\s+de\s+(\d{4}))?$',
        clean,
    )
    if m_cross:
        d1, m1_s, y1_s, d2, m2_s, y2_s = m_cross.groups()
        m1 = MESES_ES.get(m1_s)
        m2 = MESES_ES.get(m2_s)
        if not m1 or not m2:
            return None
        y1 = int(y1_s) if y1_s else default_year
        if y2_s:
            y2 = int(y2_s)
        elif m2 < m1:
            y2 = y1 + 1
        else:
            y2 = y1
        try:
            return date(y1, m1, int(d1)), date(y2, m2, int(d2))
        except ValueError:
            return None

    m_same = re.match(
        r'^(\d{1,2})\s*[-–a]\s*(\d{1,2})\s+de\s+([a-z]+)(?:\s+de\s+(\d{4}))?$',
        clean,
    )
    if m_same:
        d1, d2, m_s, y_s = m_same.groups()
        m = MESES_ES.get(m_s)
        if not m:
            return None
        y = int(y_s) if y_s else default_year
        try:
            return date(y, m, int(d1)), date(y, m, int(d2))
        except ValueError:
            return None

    return None


def fetch_available_years() -> dict[int, str]:
    """Obtiene el mapa {año: url} desde la página raíz de Guía de actividades."""
    html = _fetch_html(WOL_LIBRARY_URL)
    soup = BeautifulSoup(html, 'html.parser')
    years: dict[int, str] = {}
    for a in soup.select('ul.directory li a, .directory a'):
        text = a.get_text(' ', strip=True)
        href = a.get('href', '')
        m = re.search(r'(\d{4})', text)
        if m and href:
            years[int(m.group(1))] = urljoin(WOL_BASE, href)
    return years


def fetch_bimesters_for_year(year_url: str) -> list[dict]:
    """Obtiene la lista de bimestres disponibles en un año dado."""
    html = _fetch_html(year_url)
    soup = BeautifulSoup(html, 'html.parser')
    bimesters = []
    for a in soup.select('ul.directory li a, .directory a'):
        text = a.get_text(' ', strip=True)
        href = a.get('href', '')
        if not href:
            continue
        slug = href.rstrip('/').split('/')[-1].lower()
        bimesters.append({
            'slug': slug,
            'title': text,
            'url': urljoin(WOL_BASE, href),
        })
    return bimesters


def fetch_weeks_in_bimester(bimester_url: str, default_year: int) -> list[dict]:
    """Lista todas las semanas con su rango de fechas dentro de un bimestre."""
    html = _fetch_html(bimester_url)
    soup = BeautifulSoup(html, 'html.parser')
    weeks = []
    for a in soup.select('ul.directory li a, .directory a'):
        text = a.get_text(' ', strip=True)
        href = a.get('href', '')
        if not href or 'guia de actividades' in agenda_service.strip_accents_lower(text):
            continue
        rng = _parse_spanish_date_range(text, default_year=default_year)
        if not rng:
            continue
        start_d, end_d = rng
        weeks.append({
            'title': text,
            'url': urljoin(WOL_BASE, href),
            'start_date': start_d.strftime('%Y-%m-%d'),
            'end_date': end_d.strftime('%Y-%m-%d'),
        })
    return weeks


def _canonical_assignment_key(title: str) -> str:
    """Normaliza variantes de verbo (Empecemos/Empiece, Hagamos/Haga, Expliquemos/Explique) para emparejar."""
    low = agenda_service.strip_accents_lower(title)
    if 'lectura' in low:
        return 'lectura'
    if 'discurso' in low:
        return 'discurso'
    if 'empiec' in low or 'empec' in low or 'empez' in low or 'primera conversacion' in low:
        return 'empiece'
    if 'revisita' in low or 'segunda conversacion' in low or 'tercera conversacion' in low:
        return 'revisitas'
    if 'discipulo' in low:
        return 'discipulos'
    if 'expliqu' in low or 'explic' in low or 'creencia' in low:
        return 'creencias'
    if 'curso' in low:
        return 'curso'
    if 'escenific' in low:
        return 'escenificacion'
    return re.sub(r'^\d+\.?\s*', '', low).strip()


def _assignment_text_similarity(query_text: str, wol_title: str) -> float:
    """Calcula similitud fuzzy (0..1) ignorando número inicial, tildes, puntuación y variantes verbales."""
    q_clean = re.sub(r'^\s*\d+\.?\s*', '', agenda_service.strip_accents_lower(query_text))
    q_clean = re.sub(r'[^a-z0-9\s]', ' ', q_clean)
    q_clean = ' '.join(q_clean.split())

    w_clean = re.sub(r'^\s*\d+\.?\s*', '', agenda_service.strip_accents_lower(wol_title))
    w_clean = re.sub(r'[^a-z0-9\s]', ' ', w_clean)
    w_clean = ' '.join(w_clean.split())

    if not q_clean or not w_clean:
        return 0.0
    if q_clean == w_clean:
        return 1.0

    # Equivalencia canónica directa (p. ej. "Empiece conversaciones" <-> "Empecemos conversaciones")
    if _canonical_assignment_key(q_clean) == _canonical_assignment_key(w_clean):
        return 0.96

    q_tokens = [t for t in q_clean.split() if t not in ('de', 'la', 'el', 'las', 'los', 'sus', 'nuestras')]
    w_tokens = [t for t in w_clean.split() if t not in ('de', 'la', 'el', 'las', 'los', 'sus', 'nuestras')]
    if not q_tokens:
        q_tokens = q_clean.split()
    if not w_tokens:
        w_tokens = w_clean.split()

    token_scores = []
    for qt in q_tokens:
        best = 0.0
        for wt in w_tokens:
            if qt == wt or (len(qt) >= 3 and (wt.startswith(qt) or qt.startswith(wt))):
                s = 1.0
            else:
                s = SequenceMatcher(None, qt, wt).ratio()
                if s < 0.72:
                    s = 0.0
            if s > best:
                best = s
        token_scores.append(best)

    tok_avg = sum(token_scores) / len(token_scores) if token_scores else 0.0
    seq_sim = SequenceMatcher(None, q_clean, w_clean).ratio()
    contain = 1.0 if (q_clean in w_clean or w_clean in q_clean) else 0.0
    return min(0.99, (0.60 * tok_avg) + (0.25 * seq_sim) + (0.15 * contain))


def format_assignment_links_text(week_url: str, sub_links: list[dict]) -> str:
    """Combina el enlace de la semana (Imagen 5) + los enlaces relacionados (Imagen 7)."""
    lines = [week_url.strip()] if week_url else []
    seen_urls = {week_url.strip()} if week_url else set()
    for link in sub_links or []:
        u = str(link.get('url', '')).strip()
        lbl = str(link.get('label', '')).strip()
        if not u or u in seen_urls:
            continue
        seen_urls.add(u)
        lines.append(f"• {lbl}: {u}" if lbl else u)
    return "\n".join(lines)


def parse_weekly_program(week_url: str) -> dict:
    """
    Extrae de la página de la semana (p. ej. /202026405) la asignación
    'Lectura de la Biblia' y todas las asignaciones de 'SEAMOS MEJORES MAESTROS'
    con sus descripciones y enlaces relacionados.
    """
    html = _fetch_html(week_url)
    soup = BeautifulSoup(html, 'html.parser')
    article = soup.select_one('article, #article')
    if article is None:
        raise ValueError(f"No se encontró el contenido del programa en {week_url}")

    h1 = article.select_one('h1')
    week_heading = h1.get_text(' ', strip=True) if h1 else ''

    elements = article.select('h2, h3, p')
    current_section = ''
    current_asig = None
    extracted = []

    def _flush_current():
        nonlocal current_asig
        if current_asig is not None:
            current_asig['descripcion'] = ' '.join(current_asig.pop('_desc_parts')).strip()
            current_asig['enlace_texto'] = format_assignment_links_text(
                week_url, current_asig['sub_links']
            )
            extracted.append(current_asig)
            current_asig = None

    for el in elements:
        tag = el.name
        text = el.get_text(' ', strip=True)
        norm = agenda_service.strip_accents_lower(text)

        if tag == 'h2':
            _flush_current()
            if 'tesoros de la biblia' in norm:
                current_section = 'tesoros'
            elif 'seamos mejores maestros' in norm:
                current_section = 'maestros'
            elif 'nuestra vida cristiana' in norm:
                current_section = 'vida'
            continue

        if tag == 'h3':
            _flush_current()
            m_num = re.match(r'^\s*(\d+)\.\s*(.+)$', text)
            numero = m_num.group(1) if m_num else ''
            titulo_limpio = m_num.group(2).strip() if m_num else text.strip()

            include = False
            if current_section == 'maestros' and numero:
                include = True
            elif current_section == 'tesoros' and 'lectura de la biblia' in norm:
                include = True

            if include:
                asig_full = f"{numero} {titulo_limpio}".strip() if numero else titulo_limpio
                es_ind = ('lectura' in norm) or ('discurso' in norm)
                current_asig = {
                    'numero': numero,
                    'titulo': titulo_limpio,
                    'asignacion': asig_full,
                    'canonical_key': _canonical_assignment_key(titulo_limpio),
                    'es_individual': es_ind,
                    'seccion': 'Tesoros de la Biblia' if current_section == 'tesoros' else 'Seamos Mejores Maestros',
                    'week_url': week_url,
                    'sub_links': [],
                    '_seen_urls': set(),
                    '_desc_parts': [],
                }
            continue

        if tag == 'p' and current_asig is not None:
            if text:
                current_asig['_desc_parts'].append(text)
            for a in el.select('a[href]'):
                href = a.get('href', '').strip()
                if not href:
                    continue
                resolved = resolve_wol_url(href)
                if resolved and resolved not in current_asig['_seen_urls']:
                    current_asig['_seen_urls'].add(resolved)
                    current_asig['sub_links'].append({
                        'label': a.get_text(' ', strip=True),
                        'url': resolved,
                    })

    _flush_current()
    for item in extracted:
        item.pop('_seen_urls', None)

    return {
        'week_heading': week_heading,
        'week_url': week_url,
        'assignments': extracted,
    }


def _parse_target_date(fecha_str: str) -> date:
    raw = str(fecha_str or '').strip()
    for fmt in ('%Y-%m-%d', '%m/%d/%Y', '%d/%m/%Y'):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"No se pudo interpretar la fecha '{raw}'.")


# ==================== Gestión del Manifiesto JSON Local ====================
def load_manifest(manifest_path: str = MANIFEST_PATH) -> dict:
    """Carga el manifiesto local wol_manifest.json si existe."""
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, dict) and isinstance(data.get('weeks'), list):
                    return data
        except Exception:
            pass
    return {'updated_at': None, 'source': WOL_LIBRARY_URL, 'weeks': []}


def save_manifest(manifest_data: dict, manifest_path: str = MANIFEST_PATH) -> dict:
    """Guarda el manifiesto en wol_manifest.json ordenado cronológicamente por semana."""
    weeks = list(manifest_data.get('weeks') or [])
    weeks.sort(key=lambda w: w.get('week_start', ''))
    payload = {
        'updated_at': datetime.now().isoformat(timespec='seconds'),
        'source': WOL_LIBRARY_URL,
        'total_weeks': len(weeks),
        'weeks': weeks,
    }
    with open(manifest_path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    return payload


def get_manifest_summary(manifest_path: str = MANIFEST_PATH) -> dict:
    """Devuelve resumen del manifiesto actual sin descargar de la web."""
    manifest = load_manifest(manifest_path)
    weeks = manifest.get('weeks', [])
    return {
        'exists': os.path.exists(manifest_path),
        'updated_at': manifest.get('updated_at'),
        'total_weeks': len(weeks),
        'weeks': [
            {
                'week_start': w.get('week_start'),
                'week_end': w.get('week_end'),
                'week_title': w.get('week_title'),
                'week_url': w.get('week_url'),
                'assignments_count': len(w.get('assignments') or []),
            }
            for w in weeks
        ],
    }


def _find_week_in_manifest_data(manifest: dict, target_date: date) -> dict | None:
    target_iso = target_date.strftime('%Y-%m-%d')
    for wk in manifest.get('weeks', []):
        ws = wk.get('week_start', '')
        we = wk.get('week_end', '')
        if ws and we and ws <= target_iso <= we:
            return wk
    return None


def sync_manifest_for_range(
    start_date_str: str,
    end_date_str: str = '',
    force_refresh: bool = False,
    manifest_path: str = MANIFEST_PATH,
) -> dict:
    """
    Descarga de wol.jw.org todas las semanas que se traslapen con [start_date, end_date]
    y las guarda/actualiza en wol_manifest.json (evitando consultar semanas ya descargadas
    salvo que force_refresh=True).
    """
    start_d = _parse_target_date(start_date_str)
    end_d = _parse_target_date(end_date_str) if end_date_str else start_d
    if end_d < start_d:
        start_d, end_d = end_d, start_d

    start_iso = start_d.strftime('%Y-%m-%d')
    end_iso = end_d.strftime('%Y-%m-%d')

    manifest = load_manifest(manifest_path)
    existing_by_start = {w['week_start']: w for w in manifest.get('weeks', []) if w.get('week_start')}

    years_map = fetch_available_years()
    years_to_check = set(range(start_d.year, end_d.year + 1))
    if start_d.month == 1 and start_d.day <= 7:
        years_to_check.add(start_d.year - 1)
    if end_d.month == 12 and end_d.day >= 25:
        years_to_check.add(end_d.year + 1)

    added_count = 0
    updated_count = 0
    skipped_cached = 0
    matched_weeks = []

    for yr in sorted(years_to_check):
        year_url = years_map.get(yr)
        if not year_url:
            continue
        bimesters = fetch_bimesters_for_year(year_url)
        for bim in bimesters:
            weeks_in_bim = fetch_weeks_in_bimester(bim['url'], default_year=yr)
            for wk in weeks_in_bim:
                # Verifica traslape de rangos: wk_start <= end_iso and wk_end >= start_iso
                if not (wk['start_date'] <= end_iso and wk['end_date'] >= start_iso):
                    continue

                ws_key = wk['start_date']
                if not force_refresh and ws_key in existing_by_start:
                    skipped_cached += 1
                    matched_weeks.append(existing_by_start[ws_key])
                    continue

                program = parse_weekly_program(wk['url'])
                entry = {
                    'week_start': wk['start_date'],
                    'week_end': wk['end_date'],
                    'week_title': wk['title'],
                    'week_heading': program['week_heading'],
                    'year': yr,
                    'bimester': bim['title'],
                    'bimester_url': bim['url'],
                    'week_url': wk['url'],
                    'assignments': program['assignments'],
                }
                if ws_key in existing_by_start:
                    updated_count += 1
                else:
                    added_count += 1
                existing_by_start[ws_key] = entry
                matched_weeks.append(entry)

    saved = save_manifest({'weeks': list(existing_by_start.values())}, manifest_path=manifest_path)
    matched_weeks.sort(key=lambda w: w.get('week_start', ''))

    return {
        'range': {'start': start_iso, 'end': end_iso},
        'added': added_count,
        'updated': updated_count,
        'skipped_cached': skipped_cached,
        'matched_weeks': matched_weeks,
        'total_in_manifest': saved['total_weeks'],
        'updated_at': saved['updated_at'],
    }


def get_week_program_for_date(
    fecha_str: str,
    auto_fetch: bool = False,
    manifest_path: str = MANIFEST_PATH,
) -> dict:
    """
    Busca la semana correspondiente en wol_manifest.json.
    Si no existe y auto_fetch=True, descarga únicamente esa semana y la guarda en el manifiesto.
    """
    target = _parse_target_date(fecha_str)
    manifest = load_manifest(manifest_path)
    wk = _find_week_in_manifest_data(manifest, target)
    if wk is not None:
        return {'found': True, 'from_manifest': True, 'week': wk}

    if auto_fetch:
        sync_res = sync_manifest_for_range(
            target.strftime('%Y-%m-%d'),
            target.strftime('%Y-%m-%d'),
            force_refresh=False,
            manifest_path=manifest_path,
        )
        if sync_res['matched_weeks']:
            return {'found': True, 'from_manifest': False, 'week': sync_res['matched_weeks'][0]}

    return {'found': False, 'from_manifest': False, 'week': None}


def match_assignment_to_wol(asignacion_text: str, wol_assignments: list[dict], threshold: float = 0.62) -> dict | None:
    """
    Empareja una asignación del usuario/PDF contra las asignaciones del manifiesto WOL
    usando coincidencia fuzzy (tolerante a falta de número, falta de tildes y errores de escritura).
    """
    if not wol_assignments:
        return None
    raw = str(asignacion_text or '').strip()
    if not raw:
        return None
    m_num = re.match(r'^\s*(\d+)', raw)
    num = m_num.group(1) if m_num else ''

    scored = []
    for wa in wol_assignments:
        text_sim = _assignment_text_similarity(raw, wa.get('titulo') or wa.get('asignacion', ''))
        same_num = bool(num and wa.get('numero') == num)
        scored.append((wa, text_sim, same_num))

    # 1. Mejor candidato con coincidencia de texto >= threshold (priorizando coincidencia de número)
    best_wa, best_sim, best_same_num = max(
        scored,
        key=lambda item: (item[1] + (0.20 if item[2] else 0.0), item[1]),
    )

    if best_sim >= threshold:
        score_pct = int(round(best_sim * 100))
        if not num or best_same_num:
            status = 'exacto' if best_sim >= 0.85 else 'fuzzy'
            return {'match': best_wa, 'status': status, 'score': round(best_sim, 2), 'score_pct': score_pct}
        return {'match': best_wa, 'status': 'numero_difiere', 'score': round(best_sim, 2), 'score_pct': score_pct}

    # 2. Respaldo: si el texto es muy diferente pero el número coincide exactamente
    if num:
        for wa, text_sim, same_num in scored:
            if same_num:
                return {'match': wa, 'status': 'nombre_difiere', 'score': round(text_sim, 2), 'score_pct': int(round(text_sim * 100))}

    return None


def verify_and_enrich_rows(
    fecha_str: str,
    rows: list[dict],
    auto_fetch: bool = False,
    manifest_path: str = MANIFEST_PATH,
) -> dict:
    """
    Ejecuta el double-check de filas (de PDF/Foto o formulario) contra wol_manifest.json
    y rellena la columna 'Enlace' con el enlace semanal + sub-enlaces de cada asignación.
    """
    lookup = get_week_program_for_date(fecha_str, auto_fetch=auto_fetch, manifest_path=manifest_path)
    if not lookup['found']:
        return {
            'manifest_found': False,
            'wol_week': None,
            'rows': [dict(r) for r in rows],
            'warnings': [],
            'matched_count': 0,
            'total_rows': len(rows),
        }

    wol_week = lookup['week']
    wol_list = wol_week.get('assignments') or []

    checked_rows = []
    warnings = []
    matched_count = 0

    for idx, row in enumerate(rows):
        asig_text = row.get('Asignación') or row.get('Titulo en el Programa') or ''
        res = match_assignment_to_wol(asig_text, wol_list)
        enriched = dict(row)

        if res is None:
            enriched['_wol_status'] = 'no_encontrado'
            enriched['_wol_msg'] = (
                f"No coincide con ninguna asignación en WOL ({wol_week['week_title']})."
            )
            if not enriched.get('Enlace'):
                enriched['Enlace'] = wol_week['week_url']
            warnings.append({'index': idx, 'asignacion': asig_text, 'msg': enriched['_wol_msg']})
        else:
            wa = res['match']
            status = res['status']
            enriched['_wol_status'] = status
            enriched['_wol_score_pct'] = res.get('score_pct', 100)
            enriched['_wol_asignacion'] = wa['asignacion']
            enriched['_wol_descripcion'] = wa['descripcion']
            enriched['Enlace'] = wa['enlace_texto']
            if status in ('exacto', 'fuzzy'):
                matched_count += 1
                enriched['_wol_msg'] = (
                    f"Verificado en WOL: {wa['asignacion']}"
                    if status == 'exacto'
                    else f"Emparejado fuzzy ({enriched['_wol_score_pct']}%) con WOL: {wa['asignacion']}"
                )
            else:
                enriched['_wol_msg'] = (
                    f"Diferencia detectada: '{asig_text}' vs '{wa['asignacion']}' en WOL."
                )
                warnings.append({
                    'index': idx,
                    'asignacion': asig_text,
                    'wol_asignacion': wa['asignacion'],
                    'msg': enriched['_wol_msg'],
                })

        checked_rows.append(enriched)

    return {
        'manifest_found': True,
        'from_manifest': lookup['from_manifest'],
        'wol_week': wol_week,
        'rows': checked_rows,
        'warnings': warnings,
        'matched_count': matched_count,
        'total_rows': len(checked_rows),
    }


class WolManifestService:
    """Servicio OOP para sincronizar y consultar la guía oficial de actividades (jw.org)."""

    def __init__(self, manifest_path: str = MANIFEST_PATH):
        self.manifest_path = manifest_path

    def get_summary(self) -> dict:
        return get_manifest_summary(manifest_path=self.manifest_path)

    def sync_range(self, start_date_str: str, end_date_str: str | None = None, force_refresh: bool = False) -> dict:
        return sync_manifest_for_range(
            start_date_str=start_date_str,
            end_date_str=end_date_str,
            force_refresh=force_refresh,
            manifest_path=self.manifest_path,
        )

    def get_week_program(self, fecha_str: str, auto_fetch: bool = False) -> dict:
        return get_week_program_for_date(
            fecha_str=fecha_str,
            auto_fetch=auto_fetch,
            manifest_path=self.manifest_path,
        )

    @staticmethod
    def match_assignment(asignacion_text: str, wol_assignments: list[dict], threshold: float = 0.62) -> dict | None:
        return match_assignment_to_wol(asignacion_text, wol_assignments, threshold=threshold)

    def verify_and_enrich_rows(self, fecha_str: str, rows: list[dict], auto_fetch: bool = False) -> dict:
        return verify_and_enrich_rows(
            fecha_str=fecha_str,
            rows=rows,
            auto_fetch=auto_fetch,
            manifest_path=self.manifest_path,
        )


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Genera o actualiza wol_manifest.json desde wol.jw.org')
    parser.add_argument('--start', required=True, help='Fecha inicio YYYY-MM-DD')
    parser.add_argument('--end', default='', help='Fecha fin YYYY-MM-DD (opcional)')
    parser.add_argument('--force', action='store_true', help='Re-descargar semanas aunque ya existan en el manifiesto')
    args = parser.parse_args()

    res = sync_manifest_for_range(args.start, args.end or args.start, force_refresh=args.force)
    print(json.dumps({
        'range': res['range'],
        'added': res['added'],
        'updated': res['updated'],
        'skipped_cached': res['skipped_cached'],
        'total_in_manifest': res['total_in_manifest'],
        'matched_weeks': [w['week_title'] for w in res['matched_weeks']],
    }, indent=2, ensure_ascii=False))
