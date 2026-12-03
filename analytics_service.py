"""Servicio OOP para métricas, historial y gráficas de asignaciones."""

from collections import Counter, defaultdict
import re
from typing import Optional

from agenda_service import AgendaService, strip_accents_lower
from assignments_service import AssignmentsService, parse_date_iso
from config_service import AppConfig, default_config
from matching_service import NameMatcherService


class AnalyticsService:
    """Genera KPIs, series para gráficas y detalle filtrable desde SQLite."""

    def __init__(
        self,
        agenda_service: Optional[AgendaService] = None,
        assignments_service: Optional[AssignmentsService] = None,
        config: Optional[AppConfig] = None,
        matcher: Optional[NameMatcherService] = None,
    ):
        self.config = config or default_config
        self.agenda_service = agenda_service or AgendaService(config=self.config)
        self.assignments_service = assignments_service or AssignmentsService(
            agenda_service=self.agenda_service, config=self.config
        )
        self.matcher = matcher or NameMatcherService(aliases=self.config.custom_aliases)

    @staticmethod
    def classify_status(presento: str) -> str:
        val = strip_accents_lower(presento)
        if val == 'si':
            return 'Presentada'
        if val == 'no':
            return 'No Presentada'
        return 'Por Presentar'

    @staticmethod
    def normalize_assignment_category(titulo: str) -> str:
        """Agrupa asignaciones eliminando numeración inicial (ej. '4 Empiece...' -> 'Empiece...')."""
        txt = ' '.join(str(titulo or '').strip().split())
        if not txt:
            return 'Sin especificar'
        cleaned = re.sub(r'^\d+\s*[.\-]?\s*', '', txt).strip()
        return cleaned or txt

    def build_dashboard_data(
        self,
        nombre: str = '',
        fecha_inicio: str = '',
        fecha_fin: str = '',
        sala: str = '',
        rol: str = '',
        estado: str = '',
    ) -> dict:
        """Calcula métricas, datasets de gráficas y registros filtrados del historial."""
        raw_records = self.assignments_service.read_records()
        agenda_records = self.agenda_service.read_records()
        official_names = sorted(
            {r['nombre'] for r in agenda_records if r.get('nombre')},
            key=strip_accents_lower,
        )

        # Normalizar nombres oficiales y métricas base sobre todo el historial
        enriched: list[dict] = []
        all_names_set: set[str] = set()
        all_dates: list[str] = []

        for r in raw_records:
            raw_nom = str(r.get('Nombre') or '').strip()
            raw_cubre = str(r.get('¿Quién cubre?') or '').strip()

            nom_match = raw_nom
            if raw_nom and official_names:
                matched, _, mtype = self.matcher.find_best_match(raw_nom, official_names)
                if mtype != 'no_encontrado':
                    nom_match = matched

            cubre_match = raw_cubre
            if raw_cubre and official_names:
                matched_c, _, mtype_c = self.matcher.find_best_match(raw_cubre, official_names)
                if mtype_c != 'no_encontrado':
                    cubre_match = matched_c

            fecha_iso = r.get('fecha_iso') or parse_date_iso(r.get('Fecha', ''))
            if fecha_iso:
                all_dates.append(fecha_iso)

            estado_row = self.classify_status(r.get('Presentó', ''))
            es_titular = str(r.get('Es titular') or '').strip() == 'Sí'
            rol_label = 'Responsable' if es_titular else 'Ayudante'
            sala_clean = str(r.get('Sala') or '').strip() or 'Sin sala'
            titulo_full = str(r.get('Titulo en el Programa') or r.get('Asignación') or '').strip()
            categoria = self.normalize_assignment_category(titulo_full)

            if nom_match:
                all_names_set.add(nom_match)
            if cubre_match:
                all_names_set.add(cubre_match)

            enriched.append({
                'row_num': r.get('row_num'),
                'fecha': r.get('Fecha', ''),
                'fecha_iso': fecha_iso,
                'fecha_friendly': self.config.format_friendly_date(fecha_iso) if fecha_iso else r.get('Fecha', ''),
                'asignacion': r.get('Asignación', ''),
                'titulo': titulo_full,
                'categoria': categoria,
                'nombre': nom_match,
                'nombre_original': raw_nom,
                'presento': r.get('Presentó', ''),
                'estado': estado_row,
                'es_titular': 'Sí' if es_titular else 'No',
                'rol': rol_label,
                'sala': sala_clean,
                'quien_cubre': cubre_match,
                'comentarios': r.get('Comentarios', ''),
                'enlace': r.get('Enlace', ''),
            })

        # Aplicar filtros solicitados
        f_nom = strip_accents_lower(nombre)
        f_inicio = parse_date_iso(fecha_inicio) if fecha_inicio else ''
        f_fin = parse_date_iso(fecha_fin) if fecha_fin else ''
        f_sala = strip_accents_lower(sala)
        f_rol = strip_accents_lower(rol)
        f_estado = strip_accents_lower(estado)

        filtered: list[dict] = []
        for item in enriched:
            if f_nom:
                nom_l = strip_accents_lower(item['nombre'])
                orig_l = strip_accents_lower(item['nombre_original'])
                cub_l = strip_accents_lower(item['quien_cubre'])
                if f_nom not in (nom_l, orig_l, cub_l):
                    continue
            if f_inicio and (not item['fecha_iso'] or item['fecha_iso'] < f_inicio):
                continue
            if f_fin and (not item['fecha_iso'] or item['fecha_iso'] > f_fin):
                continue
            if f_sala and strip_accents_lower(item['sala']) != f_sala:
                continue
            if f_rol and strip_accents_lower(item['rol']) != f_rol:
                continue
            if f_estado and strip_accents_lower(item['estado']) != f_estado:
                continue
            filtered.append(item)

        # KPIs
        presentadas = sum(1 for x in filtered if x['estado'] == 'Presentada')
        no_presentadas = sum(1 for x in filtered if x['estado'] == 'No Presentada')
        por_presentar = sum(1 for x in filtered if x['estado'] == 'Por Presentar')

        sala_principal = sum(1 for x in filtered if 'principal' in strip_accents_lower(x['sala']))
        segunda_sala = sum(1 for x in filtered if 'segunda' in strip_accents_lower(x['sala']))

        responsable = sum(1 for x in filtered if x['rol'] == 'Responsable')
        ayudante = sum(1 for x in filtered if x['rol'] == 'Ayudante')
        con_cobertura = sum(1 for x in filtered if bool(x['quien_cubre']))

        unique_participants = {
            (x['quien_cubre'] or x['nombre'])
            for x in filtered
            if (x['quien_cubre'] or x['nombre'])
        }

        # Series para gráficas
        cat_counts = Counter(x['categoria'] for x in filtered)
        cat_sorted = cat_counts.most_common()

        by_date_map: dict[str, dict[str, int]] = defaultdict(lambda: {'resp': 0, 'ayu': 0, 'total': 0})
        for x in filtered:
            d_key = x['fecha_iso'] or 'Sin fecha'
            by_date_map[d_key]['total'] += 1
            if x['rol'] == 'Responsable':
                by_date_map[d_key]['resp'] += 1
            else:
                by_date_map[d_key]['ayu'] += 1
        date_keys = sorted(k for k in by_date_map.keys() if k != 'Sin fecha')
        if 'Sin fecha' in by_date_map:
            date_keys.append('Sin fecha')

        # Ranking por publicador (responsable / ayudante / cubriendo)
        pub_stats: dict[str, dict[str, int]] = defaultdict(lambda: {'resp': 0, 'ayu': 0, 'cubre': 0, 'total': 0})
        sub_counts: Counter = Counter()
        for x in filtered:
            if x['quien_cubre']:
                sub_name = x['quien_cubre']
                sub_counts[sub_name] += 1
                pub_stats[sub_name]['cubre'] += 1
                pub_stats[sub_name]['total'] += 1
            elif x['nombre']:
                p_name = x['nombre']
                if x['rol'] == 'Responsable':
                    pub_stats[p_name]['resp'] += 1
                else:
                    pub_stats[p_name]['ayu'] += 1
                pub_stats[p_name]['total'] += 1

        top_pubs = sorted(
            pub_stats.items(),
            key=lambda kv: (-kv[1]['total'], strip_accents_lower(kv[0])),
        )[:12]

        top_subs = sub_counts.most_common(10)

        # Ordenar tabla detalle: fecha más reciente primero
        detail_sorted = sorted(
            filtered,
            key=lambda x: (x.get('fecha_iso') or '', int(x.get('row_num') or 0)),
            reverse=True,
        )

        return {
            'kpis': {
                'total': len(filtered),
                'total_general': len(enriched),
                'publicadores_distintos': len(unique_participants),
                'con_cobertura': con_cobertura,
                'presentadas': presentadas,
                'no_presentadas': no_presentadas,
                'por_presentar': por_presentar,
                'sala_principal': sala_principal,
                'segunda_sala': segunda_sala,
                'responsable': responsable,
                'ayudante': ayudante,
            },
            'charts': {
                'by_status': {
                    'labels': ['Presentadas', 'No Presentadas', 'Por Presentar'],
                    'values': [presentadas, no_presentadas, por_presentar],
                },
                'by_room': {
                    'labels': ['Sala Principal', 'Segunda Sala'],
                    'values': [sala_principal, segunda_sala],
                },
                'by_role': {
                    'labels': ['Responsable (Titular)', 'Ayudante'],
                    'values': [responsable, ayudante],
                },
                'by_assignment_type': {
                    'labels': [k for k, _ in cat_sorted],
                    'values': [v for _, v in cat_sorted],
                },
                'by_date': {
                    'labels': [self.config.format_friendly_date(k) if k != 'Sin fecha' else k for k in date_keys],
                    'iso_dates': date_keys,
                    'responsable': [by_date_map[k]['resp'] for k in date_keys],
                    'ayudante': [by_date_map[k]['ayu'] for k in date_keys],
                    'totales': [by_date_map[k]['total'] for k in date_keys],
                },
                'top_publishers': {
                    'labels': [k for k, _ in top_pubs],
                    'como_responsable': [v['resp'] for _, v in top_pubs],
                    'como_ayudante': [v['ayu'] for _, v in top_pubs],
                    'cubriendo': [v['cubre'] for _, v in top_pubs],
                },
                'top_substitutes': {
                    'labels': [k for k, _ in top_subs],
                    'values': [v for _, v in top_subs],
                },
            },
            'filter_options': {
                'nombres': sorted(all_names_set, key=strip_accents_lower),
                'fecha_min': min(all_dates) if all_dates else '',
                'fecha_max': max(all_dates) if all_dates else '',
            },
            'records': detail_sorted,
        }
