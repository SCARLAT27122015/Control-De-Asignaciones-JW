"""Configuración centralizada de la aplicación cargada desde .env y config.json."""

from calendar import FRIDAY, MONDAY, SATURDAY, SUNDAY, THURSDAY, TUESDAY, WEDNESDAY
from dataclasses import dataclass, field
from datetime import date, timedelta
import json
import locale
import os
from typing import Optional

try:
    from dotenv import load_dotenv, set_key
except ImportError:  # Fallback seguro si aún no se instala python-dotenv
    load_dotenv = None
    set_key = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

WEEKDAY_MAP = {
    'monday': MONDAY, 'lunes': MONDAY, '0': MONDAY,
    'tuesday': TUESDAY, 'martes': TUESDAY, '1': TUESDAY,
    'wednesday': WEDNESDAY, 'miercoles': WEDNESDAY, 'miércoles': WEDNESDAY, '2': WEDNESDAY,
    'thursday': THURSDAY, 'jueves': THURSDAY, '3': THURSDAY,
    'friday': FRIDAY, 'viernes': FRIDAY, '4': FRIDAY,
    'saturday': SATURDAY, 'sabado': SATURDAY, 'sábado': SATURDAY, '5': SATURDAY,
    'sunday': SUNDAY, 'domingo': SUNDAY, '6': SUNDAY,
}

DEFAULT_CUSTOM_ALIASES = {
    'maritza de mtz': 'Maritza Camacho Lopez',
    'maritza de martinez': 'Maritza Camacho Lopez',
    'janahi de jesus': 'Jahaziel Janai González Flores',
    'janai de jesus': 'Jahaziel Janai González Flores',
}

MESES_BY_LANG = {
    'es': [
        'enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio',
        'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre',
    ],
    'en': [
        'January', 'February', 'March', 'April', 'May', 'June',
        'July', 'August', 'September', 'October', 'November', 'December',
    ],
}


def _parse_env_file_fallback(env_path: str) -> None:
    """Lee pares KEY=VALUE de un archivo .env sin sobrescribir variables ya presentes."""
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, 'r', encoding='utf-8') as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, val = line.split('=', 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
    except Exception:
        pass


def _load_json_config(base_dir: str) -> dict:
    path = os.path.join(base_dir, 'config.json')
    if not os.path.exists(path):
        return {}
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


@dataclass
class AppConfig:
    """Modelo OOP de configuración general del sistema."""

    base_dir: str = BASE_DIR
    congregation_name: str = 'Balcones del Sur'
    sheet_id: str = '1LN7rjZMv2a0Tm6K-71m18TpHAWctkOe3pkN7oGW7L2E'
    sheet_name_assignments: str = 'Asignaciones'
    sheet_name_agenda: str = 'todos'
    sheet_name_presidents: str = 'Presidentes'
    coordinator_name: str = 'Diego Francisco'
    coordinator_phone: str = '2227167508'
    meeting_weekday: str = 'WEDNESDAY'
    meeting_window_days: int = 14
    app_language: str = 'es'
    app_locale: str = 'es_ES.UTF-8,Spanish_Spain.1252'
    whatsapp_country_code: str = '52'
    gemini_api_key: str = ''
    gemini_models: tuple[str, ...] = ('gemini-3.5-flash-lite', 'gemini-flash-latest', 'gemini-2.5-flash')
    google_credentials_file: str = 'credentials.json'
    google_apps_script_url: str = ''
    custom_aliases: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_CUSTOM_ALIASES))

    @classmethod
    def from_env(cls, base_dir: str = BASE_DIR, env_file: Optional[str] = None) -> 'AppConfig':
        """Carga configuración desde .env, variables de entorno y config.json."""
        env_path = env_file or os.path.join(base_dir, '.env')
        if load_dotenv is not None and os.path.exists(env_path):
            load_dotenv(env_path, override=False)
        else:
            _parse_env_file_fallback(env_path)

        json_cfg = _load_json_config(base_dir)

        def get_val(key: str, default: str = '') -> str:
            env_v = os.environ.get(key)
            if env_v is not None and str(env_v).strip() != '':
                return str(env_v).strip()
            json_v = json_cfg.get(key)
            if json_v is not None and str(json_v).strip() != '':
                return str(json_v).strip()
            return default

        raw_window = get_val('MEETING_WINDOW_DAYS', '14')
        try:
            window_days = max(0, int(raw_window))
        except ValueError:
            window_days = 14

        raw_models = get_val('GEMINI_MODELS', 'gemini-3.5-flash-lite,gemini-flash-latest,gemini-2.5-flash')
        models = tuple(m.strip() for m in raw_models.split(',') if m.strip()) or (
            'gemini-3.5-flash-lite',
            'gemini-flash-latest',
            'gemini-2.5-flash',
        )

        aliases = dict(DEFAULT_CUSTOM_ALIASES)
        raw_aliases = get_val('CUSTOM_ALIASES_JSON', '')
        if raw_aliases:
            try:
                parsed = json.loads(raw_aliases)
                if isinstance(parsed, dict):
                    aliases.update({str(k).lower().strip(): str(v).strip() for k, v in parsed.items()})
            except Exception:
                pass
        elif isinstance(json_cfg.get('CUSTOM_ALIASES'), dict):
            aliases.update({str(k).lower().strip(): str(v).strip() for k, v in json_cfg['CUSTOM_ALIASES'].items()})

        return cls(
            base_dir=base_dir,
            congregation_name=get_val('CONGREGATION_NAME', 'Balcones del Sur'),
            sheet_id=get_val('GOOGLE_SHEET_ID', '1LN7rjZMv2a0Tm6K-71m18TpHAWctkOe3pkN7oGW7L2E'),
            sheet_name_assignments=get_val('SHEET_NAME_ASIGNACIONES', 'Asignaciones'),
            sheet_name_agenda=get_val('SHEET_NAME_AGENDA', 'todos'),
            sheet_name_presidents=get_val('SHEET_NAME_PRESIDENTES', 'Presidentes'),
            coordinator_name=get_val('COORDINATOR_NAME', 'Diego Francisco'),
            coordinator_phone=get_val('COORDINATOR_PHONE', '2227167508'),
            meeting_weekday=get_val('MEETING_WEEKDAY', 'WEDNESDAY'),
            meeting_window_days=window_days,
            app_language=get_val('APP_LANGUAGE', 'es').lower(),
            app_locale=get_val('APP_LOCALE', 'es_ES.UTF-8,Spanish_Spain.1252'),
            whatsapp_country_code=''.join(ch for ch in get_val('WHATSAPP_COUNTRY_CODE', '52') if ch.isdigit()) or '52',
            gemini_api_key=get_val('GEMINI_API_KEY', ''),
            gemini_models=models,
            google_credentials_file=get_val('GOOGLE_CREDENTIALS_FILE', 'credentials.json'),
            google_apps_script_url=get_val('GOOGLE_APPS_SCRIPT_URL', ''),
            custom_aliases=aliases,
        )

    @property
    def coordinator(self) -> dict[str, str]:
        return {'nombre': self.coordinator_name, 'telefono': self.coordinator_phone}

    @property
    def meeting_weekday_int(self) -> int:
        key = str(self.meeting_weekday or 'WEDNESDAY').strip().lower()
        return WEEKDAY_MAP.get(key, WEDNESDAY)

    def apply_locale(self) -> Optional[str]:
        """Intenta aplicar la configuración regional configurada en APP_LOCALE."""
        candidates = [c.strip() for c in str(self.app_locale or '').split(',') if c.strip()]
        for loc in candidates:
            try:
                return locale.setlocale(locale.LC_TIME, loc)
            except Exception:
                continue
        return None

    def get_default_dates(self, ref_date: Optional[date] = None) -> tuple[str, str]:
        """Calcula el próximo día de reunión configurado y el fin de ventana en ISO."""
        today = ref_date or date.today()
        target_wd = self.meeting_weekday_int
        days_ahead = (target_wd - today.weekday()) % 7
        next_meeting = today + timedelta(days=days_ahead)
        end_date = next_meeting + timedelta(days=self.meeting_window_days)
        return next_meeting.strftime('%Y-%m-%d'), end_date.strftime('%Y-%m-%d')

    def format_friendly_date(self, fecha_iso: str) -> str:
        """Formatea YYYY-MM-DD según APP_LANGUAGE (por defecto español legible)."""
        try:
            from datetime import datetime
            dt = datetime.strptime(str(fecha_iso).strip()[:10], '%Y-%m-%d')
            lang = self.app_language if self.app_language in MESES_BY_LANG else 'es'
            meses = MESES_BY_LANG[lang]
            if lang == 'en':
                return f"{meses[dt.month - 1]} {dt.day}, {dt.year}"
            return f"{dt.day} de {meses[dt.month - 1]} {dt.year}"
        except Exception:
            return str(fecha_iso)

    def resolve_sheet_id(self, candidate: Optional[str] = None) -> str:
        val = str(candidate or '').strip()
        return val or self.sheet_id

    def get_gemini_api_key(self) -> str:
        if self.gemini_api_key:
            return self.gemini_api_key
        cfg = _load_json_config(self.base_dir)
        return str(cfg.get('GEMINI_API_KEY') or os.environ.get('GEMINI_API_KEY') or '').strip()

    def save_env_updates(self, updates: dict[str, str], env_file: Optional[str] = None) -> 'AppConfig':
        """Guarda ajustes generales en .env y actualiza las propiedades de esta instancia."""
        env_path = env_file or os.path.join(self.base_dir, '.env')
        if not os.path.exists(env_path):
            with open(env_path, 'w', encoding='utf-8') as fh:
                fh.write("# Configuración local de la aplicación\n")

        allowed = {
            'CONGREGATION_NAME', 'GOOGLE_SHEET_ID',
            'SHEET_NAME_ASIGNACIONES', 'SHEET_NAME_AGENDA', 'SHEET_NAME_PRESIDENTES',
            'COORDINATOR_NAME', 'COORDINATOR_PHONE',
            'MEETING_WEEKDAY', 'MEETING_WINDOW_DAYS',
            'APP_LANGUAGE', 'APP_LOCALE', 'WHATSAPP_COUNTRY_CODE',
        }
        for key, raw_val in (updates or {}).items():
            if key not in allowed:
                continue
            val = str(raw_val or '').strip()
            os.environ[key] = val
            if set_key is not None:
                set_key(env_path, key, val)
            else:
                self._write_env_key_fallback(env_path, key, val)

        refreshed = AppConfig.from_env(base_dir=self.base_dir, env_file=env_path)
        self.__dict__.update(refreshed.__dict__)
        return self

    @staticmethod
    def _write_env_key_fallback(env_path: str, key: str, value: str) -> None:
        lines = []
        found = False
        if os.path.exists(env_path):
            with open(env_path, 'r', encoding='utf-8') as fh:
                lines = fh.read().splitlines()
        new_lines = []
        for ln in lines:
            if ln.strip().startswith(f"{key}="):
                new_lines.append(f'{key}="{value}"')
                found = True
            else:
                new_lines.append(ln)
        if not found:
            new_lines.append(f'{key}="{value}"')
        with open(env_path, 'w', encoding='utf-8') as fh:
            fh.write("\n".join(new_lines) + "\n")

    def to_public_dict(self) -> dict:
        """Devuelve configuración segura (sin exponer llaves secretas) para ajustes de UI."""
        return {
            'congregation_name': self.congregation_name,
            'sheet_id': self.sheet_id,
            'sheet_name_assignments': self.sheet_name_assignments,
            'sheet_name_agenda': self.sheet_name_agenda,
            'sheet_name_presidents': self.sheet_name_presidents,
            'coordinator_name': self.coordinator_name,
            'coordinator_phone': self.coordinator_phone,
            'meeting_weekday': self.meeting_weekday,
            'meeting_window_days': self.meeting_window_days,
            'app_language': self.app_language,
            'app_locale': self.app_locale,
            'whatsapp_country_code': self.whatsapp_country_code,
        }


default_config = AppConfig.from_env()
