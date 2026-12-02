"""Punto de entrada HTTP (Flask) — exclusivamente enrutamiento hacia servicios OOP."""

import io
import os

from flask import Flask, jsonify, render_template, request, send_file

from agenda_service import (
    APPS_SCRIPT_TEMPLATE,
    AgendaService,
    AgendaValidationError,
    MissingWriteCredentialsError,
)
from analytics_service import AnalyticsService
from assignments_service import AssignmentsService
from board_extractor_service import BoardExtractorService
from config_service import AppConfig
from matching_service import NameMatcherService
from presidents_service import PresidentsService
from whatsapp_service import WhatsAppService
from wol_service import WolManifestService

# Configuración y servicios OOP
config = AppConfig.from_env()
config.apply_locale()

matcher_service = NameMatcherService(aliases=config.custom_aliases)
agenda_svc = AgendaService(config=config)
assignments_svc = AssignmentsService(config=config)
analytics_svc = AnalyticsService(config=config, matcher=matcher_service)
wol_svc = WolManifestService()
board_svc = BoardExtractorService(config=config, matcher=matcher_service)
whatsapp_svc = WhatsAppService(config=config, matcher=matcher_service)
presidents_svc = PresidentsService(config=config, matcher=matcher_service)

app = Flask(__name__)


def _json_error(exc: Exception):
    """Mapea excepciones de dominio a respuestas HTTP JSON consistentes."""
    msg = str(exc).strip() or repr(exc)
    if isinstance(exc, MissingWriteCredentialsError):
        return jsonify({'success': False, 'code': 'NO_WRITE_CREDENTIALS', 'error': msg}), 400
    if isinstance(exc, AgendaValidationError):
        return jsonify({'success': False, 'code': 'VALIDATION_ERROR', 'error': msg}), 400
    return jsonify({'success': False, 'error': msg}), 500


# ==================== Vistas y Configuración ====================
@app.route('/')
def index():
    default_start, default_end = config.get_default_dates()
    return render_template(
        'index.html',
        default_start=default_start,
        default_end=default_end,
        default_sheet_id=config.sheet_id,
        default_sup=config.coordinator,
        app_config=config.to_public_dict(),
    )


@app.route('/api/settings', methods=['GET'])
def api_settings_get():
    return jsonify({'success': True, 'settings': config.to_public_dict()})


@app.route('/api/settings', methods=['PUT'])
def api_settings_update():
    try:
        data = request.get_json() or {}
        mapping = {
            'congregation_name': 'CONGREGATION_NAME',
            'sheet_id': 'GOOGLE_SHEET_ID',
            'coordinator_name': 'COORDINATOR_NAME',
            'coordinator_phone': 'COORDINATOR_PHONE',
            'meeting_weekday': 'MEETING_WEEKDAY',
            'meeting_window_days': 'MEETING_WINDOW_DAYS',
            'app_language': 'APP_LANGUAGE',
            'whatsapp_country_code': 'WHATSAPP_COUNTRY_CODE',
        }
        updates = {env_k: data[ui_k] for ui_k, env_k in mapping.items() if ui_k in data}
        config.save_env_updates(updates)
        config.apply_locale()
        return jsonify({'success': True, 'settings': config.to_public_dict()})
    except Exception as exc:
        return _json_error(exc)


# ==================== Recordatorios WhatsApp y Lectura de Tableros ====================
@app.route('/api/load-assignments', methods=['POST'])
def api_load_assignments():
    try:
        data = request.get_json() or {}
        result = whatsapp_svc.process_assignments(
            sheet_id=data.get('sheet_id'),
            start_date=data.get('start_date'),
            end_date=data.get('end_date'),
            sup_nombre=data.get('sup_nombre'),
            sup_tel=data.get('sup_tel'),
        )
        return jsonify({'success': True, 'data': result})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/extract-board', methods=['POST'])
def api_extract_board():
    try:
        if 'file' not in request.files:
            return jsonify({'success': False, 'error': 'No se adjuntó ningún archivo'}), 400
        file = request.files['file']
        if not file.filename:
            return jsonify({'success': False, 'error': 'Archivo no seleccionado'}), 400

        mime_map = {
            '.pdf': 'application/pdf',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.png': 'image/png',
            '.webp': 'image/webp',
        }
        _, ext = os.path.splitext(file.filename.lower())
        mime_type = mime_map.get(ext, file.mimetype or 'image/png')

        result = board_svc.extract_from_file(
            file_bytes=file.read(),
            mime_type=mime_type,
            sheet_id=request.form.get('sheet_id'),
        )
        return jsonify({'success': True, 'data': result})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/official-names')
def api_official_names():
    try:
        names = agenda_svc.get_official_names(request.args.get('sheet_id'))
        return jsonify({'success': True, 'names': names})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


@app.route('/api/send-single', methods=['POST'])
def api_send_single():
    try:
        data = request.get_json() or {}
        msg = data.get('mensaje')
        phone = data.get('telefono')
        if not msg or not phone:
            return jsonify({'success': False, 'error': 'Falta el mensaje o el teléfono'}), 400

        whatsapp_svc.send_automated(
            msg=msg,
            phone=phone,
            waiting_time=int(data.get('waiting_time', 18)),
            tab_close=bool(data.get('tab_close', True)),
        )
        return jsonify({'success': True, 'message': f'Mensaje enviado con éxito a {phone}'})
    except Exception as exc:
        return jsonify({'success': False, 'error': str(exc)}), 500


# ==================== Agenda de Publicadores ====================
@app.route('/api/agenda', methods=['GET'])
def api_agenda_list():
    try:
        active_only = str(request.args.get('active_only', 'false')).lower() == 'true'
        records = agenda_svc.read_records(request.args.get('sheet_id'))
        records.sort(key=lambda r: (r.get('nombre') or '').lower())
        active_count = sum(1 for r in records if str(r.get('estatus', '1')) == '1')
        inactive_count = len(records) - active_count
        if active_only:
            records = [r for r in records if str(r.get('estatus', '1')) == '1']
        return jsonify({
            'success': True,
            'records': records,
            'total': len(records),
            'active_count': active_count,
            'inactive_count': inactive_count,
            'write_status': agenda_svc.get_write_status(),
        })
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/agenda/write-status', methods=['GET'])
def api_agenda_write_status():
    return jsonify({
        'success': True,
        'write_status': agenda_svc.get_write_status(),
        'apps_script_template': APPS_SCRIPT_TEMPLATE,
    })


@app.route('/api/agenda/config-apps-script', methods=['POST'])
def api_agenda_config_apps_script():
    try:
        url = str((request.get_json() or {}).get('url', '')).strip()
        if url and not (url.startswith('https://script.google.com/') or url.startswith('https://')):
            return jsonify({'success': False, 'error': 'La URL debe comenzar con https://'}), 400
        return jsonify({'success': True, 'write_status': agenda_svc.configure_apps_script(url)})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/agenda/template', methods=['GET'])
def api_agenda_template():
    raw_bytes, mimetype, filename = agenda_svc.build_template_file(
        fmt=request.args.get('format') or 'xlsx',
        sheet_name=config.sheet_name_agenda,
    )
    return send_file(io.BytesIO(raw_bytes), mimetype=mimetype, as_attachment=True, download_name=filename)


@app.route('/api/agenda/upload/analyze', methods=['POST'])
def api_agenda_upload_analyze():
    try:
        if 'file' not in request.files:
            return jsonify({'success': False, 'error': 'No se adjuntó ningún archivo.'}), 400
        file = request.files['file']
        sheet_id = request.form.get('sheet_id')
        mode = (request.form.get('mode') or '').strip()
        auto_commit = str(request.form.get('auto_commit', 'false')).lower() == 'true'

        analysis = agenda_svc.analyze_upload(file.read(), file.filename or '', sheet_id=sheet_id, mode=mode)
        if analysis['step'] == 'ready' and auto_commit:
            commit_res = agenda_svc.commit_upload(sheet_id, analysis['mode'], analysis['rows'])
            return jsonify({'success': True, 'step': 'committed', 'data': commit_res})
        return jsonify({'success': True, **analysis})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/agenda/upload/commit', methods=['POST'])
def api_agenda_upload_commit():
    try:
        data = request.get_json() or {}
        result = agenda_svc.commit_upload(
            sheet_id=data.get('sheet_id'),
            mode=data.get('mode', 'append'),
            rows_to_upload=data.get('rows') or [],
        )
        return jsonify({'success': True, 'data': result})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/agenda/publishers', methods=['POST'])
def api_agenda_create_publisher():
    try:
        data = request.get_json() or {}
        result = agenda_svc.create_publisher(
            sheet_id=data.get('sheet_id'),
            nombre=data.get('nombre', ''),
            telefono=data.get('telefono', ''),
            genero=data.get('genero', data.get('género', '')),
            force=bool(data.get('force', False)),
        )
        return jsonify({'success': True, **result})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/agenda/publishers/<int:id_todos>', methods=['PUT'])
def api_agenda_update_publisher(id_todos: int):
    try:
        data = request.get_json() or {}
        result = agenda_svc.update_publisher(
            sheet_id=data.get('sheet_id'),
            id_todos=id_todos,
            nombre=data.get('nombre', ''),
            telefono=data.get('telefono', ''),
            genero=data.get('genero', data.get('género', '')),
            estatus=data.get('estatus', '1'),
            force=bool(data.get('force', False)),
        )
        return jsonify({'success': True, **result})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/agenda/publishers/<int:id_todos>/status', methods=['PATCH'])
def api_agenda_toggle_status(id_todos: int):
    try:
        data = request.get_json() or {}
        updated = agenda_svc.set_status(
            sheet_id=data.get('sheet_id'),
            id_todos=id_todos,
            estatus=data.get('estatus', '0'),
        )
        return jsonify({'success': True, 'publisher': updated})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/agenda/publishers/<int:id_todos>', methods=['DELETE'])
def api_agenda_delete_publisher(id_todos: int):
    try:
        data = request.get_json(silent=True) or {}
        deleted = agenda_svc.delete_publisher(
            sheet_id=request.args.get('sheet_id') or data.get('sheet_id'),
            id_todos=id_todos,
        )
        return jsonify({'success': True, 'deleted': deleted})
    except Exception as exc:
        return _json_error(exc)


# ==================== Asignaciones Semanales ====================
@app.route('/api/assignments', methods=['GET'])
def api_assignments_list():
    try:
        page_arg = request.args.get('page')
        page_size_arg = request.args.get('page_size')
        result = assignments_svc.list_view(
            sheet_id=request.args.get('sheet_id'),
            scope=(request.args.get('scope') or 'current_week').strip(),
            week=(request.args.get('week') or '').strip(),
            page=int(page_arg) if page_arg and page_arg.isdigit() else None,
            page_size=int(page_size_arg) if page_size_arg and page_size_arg.isdigit() else 50,
        )
        return jsonify({'success': True, **result})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/assignments/individual', methods=['POST'])
def api_assignments_create_individual():
    try:
        data = request.get_json() or {}
        result = assignments_svc.create_individual(
            sheet_id=data.get('sheet_id'),
            fecha=data.get('fecha', ''),
            asignacion_tipo=data.get('asignacion_tipo', ''),
            numero=data.get('numero', ''),
            sala=data.get('sala', 'Sala Principal'),
            nombre_titular=data.get('nombre_titular', ''),
            tiene_ayudante=bool(data.get('tiene_ayudante', False)),
            nombre_ayudante=data.get('nombre_ayudante', ''),
            comentarios=data.get('comentarios', ''),
            enlace=data.get('enlace', ''),
            titulo_programa=data.get('titulo_programa', ''),
        )
        return jsonify({'success': True, **result})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/assignments/upload', methods=['POST'])
def api_assignments_upload_board():
    try:
        data = request.get_json() or {}
        result = assignments_svc.upload_board(
            sheet_id=data.get('sheet_id'),
            rows=data.get('rows') or [],
            mode=(data.get('mode') or '').strip(),
        )
        return jsonify({'success': True, **result})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/assignments/cover', methods=['PATCH'])
def api_assignments_set_cover():
    try:
        data = request.get_json() or {}
        result = assignments_svc.set_cover(
            sheet_id=data.get('sheet_id'),
            row_num=data.get('row_num'),
            fecha=data.get('fecha', ''),
            asignacion=data.get('asignacion', ''),
            nombre_original=data.get('nombre_original', ''),
            es_titular=data.get('es_titular', ''),
            sala=data.get('sala', ''),
            quien_cubre=data.get('quien_cubre', ''),
            presento=data.get('presento'),
        )
        return jsonify({'success': True, **result})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/assignments/row', methods=['PUT'])
def api_assignments_update_row():
    try:
        data = request.get_json() or {}
        result = assignments_svc.update_row(
            sheet_id=data.get('sheet_id'),
            row_num=data.get('row_num'),
            match_hint=data.get('match_hint') or {},
            updated_data=data.get('updated_data') or data,
        )
        return jsonify({'success': True, **result})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/assignments/row', methods=['DELETE'])
def api_assignments_delete_row():
    try:
        data = request.get_json(silent=True) or {}
        row_num = request.args.get('row_num') or data.get('row_num')
        row_num_int = int(row_num) if row_num is not None and str(row_num).strip() else None
        match_hint = data.get('match_hint') or {
            'fecha': request.args.get('fecha', ''),
            'asignacion': request.args.get('asignacion', ''),
            'nombre': request.args.get('nombre', ''),
            'es_titular': request.args.get('es_titular', ''),
            'sala': request.args.get('sala', ''),
        }
        result = assignments_svc.delete_row(
            sheet_id=request.args.get('sheet_id') or data.get('sheet_id'),
            row_num=row_num_int,
            match_hint=match_hint,
        )
        return jsonify({'success': True, **result})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/assignments/whatsapp-preview', methods=['POST'])
def api_assignments_whatsapp_preview():
    try:
        data = request.get_json() or {}
        item = whatsapp_svc.preview_single_assignment(
            sheet_id=data.get('sheet_id'),
            fecha_raw=data.get('fecha_iso') or data.get('fecha', ''),
            row_num=data.get('row_num'),
            nombre=data.get('nombre', ''),
            sala=data.get('sala', ''),
            es_titular=data.get('es_titular', ''),
            asignacion=data.get('asignacion', ''),
            sup_nombre=data.get('sup_nombre'),
            sup_tel=data.get('sup_tel'),
        )
        return jsonify({'success': True, 'item': item})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/assignments/attendance', methods=['PATCH'])
def api_assignments_attendance():
    try:
        data = request.get_json() or {}
        result = assignments_svc.set_attendance(
            sheet_id=data.get('sheet_id'),
            row_num=data.get('row_num'),
            fecha=data.get('fecha', ''),
            asignacion=data.get('asignacion', ''),
            nombre=data.get('nombre', ''),
            es_titular=data.get('es_titular', ''),
            sala=data.get('sala', ''),
            presento=data.get('presento', ''),
            quien_cubre_actual=data.get('quien_cubre_actual', ''),
        )
        return jsonify({'success': True, **result})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/analytics', methods=['GET'])
def api_analytics_dashboard():
    try:
        data = analytics_svc.build_dashboard_data(
            sheet_id=request.args.get('sheet_id'),
            nombre=(request.args.get('nombre') or '').strip(),
            fecha_inicio=(request.args.get('fecha_inicio') or '').strip(),
            fecha_fin=(request.args.get('fecha_fin') or '').strip(),
            sala=(request.args.get('sala') or '').strip(),
            rol=(request.args.get('rol') or '').strip(),
            estado=(request.args.get('estado') or '').strip(),
        )
        return jsonify({'success': True, 'data': data})
    except Exception as exc:
        return _json_error(exc)


# ==================== Guía de Actividades (wol.jw.org) ====================
@app.route('/api/wol/manifest', methods=['GET'])
def api_wol_manifest():
    try:
        return jsonify({'success': True, **wol_svc.get_summary()})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/wol/sync', methods=['POST'])
def api_wol_sync():
    try:
        data = request.get_json() or {}
        start_date = str(data.get('start_date', '')).strip()
        end_date = str(data.get('end_date', '')).strip() or start_date
        if not start_date:
            raise AgendaValidationError("Indica una fecha de inicio para actualizar la guía.")
        res = wol_svc.sync_range(start_date, end_date, force_refresh=bool(data.get('force', False)))
        return jsonify({
            'success': True,
            'range': res['range'],
            'added': res['added'],
            'updated': res['updated'],
            'skipped_cached': res['skipped_cached'],
            'total_in_manifest': res['total_in_manifest'],
            'matched_weeks': [
                {
                    'week_start': w['week_start'],
                    'week_end': w['week_end'],
                    'week_title': w['week_title'],
                    'week_url': w['week_url'],
                    'assignments_count': len(w.get('assignments') or []),
                }
                for w in res['matched_weeks']
            ],
        })
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/wol/lookup', methods=['POST'])
def api_wol_lookup():
    try:
        data = request.get_json() or {}
        fecha = str(data.get('fecha', '')).strip()
        if not fecha:
            raise AgendaValidationError("Indica una fecha para consultar.")
        res = wol_svc.get_week_program(fecha, auto_fetch=bool(data.get('auto_fetch', False)))
        return jsonify({'success': True, **res})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/wol/verify-rows', methods=['POST'])
def api_wol_verify_rows():
    try:
        data = request.get_json() or {}
        fecha = str(data.get('fecha', '')).strip()
        if not fecha:
            raise AgendaValidationError("Falta la fecha para verificar contra jw.org.")
        res = wol_svc.verify_and_enrich_rows(
            fecha,
            data.get('rows') or [],
            auto_fetch=bool(data.get('auto_fetch', False)),
        )
        return jsonify({'success': True, **res})
    except Exception as exc:
        return _json_error(exc)


# ==================== Presidentes de Sala ====================
@app.route('/api/presidents', methods=['GET'])
def api_presidents_list():
    try:
        records = presidents_svc.read_records(request.args.get('sheet_id'))
        return jsonify({'success': True, 'records': records, 'total': len(records)})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/presidents', methods=['POST'])
def api_presidents_create():
    try:
        data = request.get_json() or {}
        result = presidents_svc.create(
            sheet_id=data.get('sheet_id'),
            nombre=data.get('nombre', data.get('Nombre', '')),
            telefono=data.get('telefono', data.get('Telefono', '')),
            force=bool(data.get('force', False)),
        )
        return jsonify({'success': True, **result})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/presidents', methods=['PUT'])
def api_presidents_update():
    try:
        data = request.get_json() or {}
        result = presidents_svc.update(
            sheet_id=data.get('sheet_id'),
            row_num=data.get('row_num'),
            match_hint=data.get('match_hint') or {},
            nombre=data.get('nombre', data.get('Nombre', '')),
            telefono=data.get('telefono', data.get('Telefono', '')),
            force=bool(data.get('force', False)),
        )
        return jsonify({'success': True, **result})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/presidents', methods=['DELETE'])
def api_presidents_delete():
    try:
        data = request.get_json(silent=True) or {}
        row_num = request.args.get('row_num') or data.get('row_num')
        row_num_int = int(row_num) if row_num is not None and str(row_num).strip() else None
        match_hint = data.get('match_hint') or {'nombre': request.args.get('nombre', '')}
        result = presidents_svc.delete(
            sheet_id=request.args.get('sheet_id') or data.get('sheet_id'),
            row_num=row_num_int,
            match_hint=match_hint,
        )
        return jsonify({'success': True, **result})
    except Exception as exc:
        return _json_error(exc)


@app.route('/api/presidents/message-preview', methods=['POST'])
def api_presidents_message_preview():
    try:
        data = request.get_json() or {}
        result = presidents_svc.build_message(
            sheet_id=data.get('sheet_id'),
            fecha=data.get('fecha', ''),
            sala=data.get('sala', 'Sala Principal'),
            nombre_presidente=data.get('nombre_presidente', ''),
            telefono_presidente=data.get('telefono_presidente', ''),
            sup_nombre=data.get('sup_nombre'),
            sup_tel=data.get('sup_tel'),
        )
        return jsonify({'success': True, 'data': result})
    except Exception as exc:
        return _json_error(exc)


if __name__ == '__main__':
    print(f"Iniciando servidor web de Asignaciones Vida y Ministerio ({config.congregation_name})...")
    print("Abre tu navegador en: http://127.0.0.1:5000")
    app.run(host='127.0.0.1', port=5000, debug=True)
