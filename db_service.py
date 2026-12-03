"""Capa de persistencia SQLite local (100% sin dependencias de la nube)."""

from contextlib import contextmanager
import os
import sqlite3
import tempfile
from typing import Iterator


class SQLiteDatabase:
    """Administra conexiones, esquema e índices de la base de datos SQLite local."""

    def __init__(self, db_path: str):
        self.db_path = os.path.abspath(db_path)
        parent = os.path.dirname(self.db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        return conn

    @contextmanager
    def read_connection(self) -> Iterator[sqlite3.Connection]:
        """Context manager de solo lectura que siempre cierra la conexión SQLite."""
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Context manager transaccional con commit/rollback automático."""
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        """Crea tablas e índices si aún no existen."""
        with self.transaction() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS publicadores (
                    id_todos INTEGER PRIMARY KEY AUTOINCREMENT,
                    nombre TEXT NOT NULL,
                    telefono TEXT NOT NULL DEFAULT '',
                    estatus TEXT NOT NULL DEFAULT '1',
                    genero TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
                );

                CREATE INDEX IF NOT EXISTS idx_publicadores_estatus
                    ON publicadores(estatus);

                CREATE TABLE IF NOT EXISTS asignaciones (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fecha TEXT NOT NULL,
                    fecha_iso TEXT NOT NULL,
                    asignacion TEXT NOT NULL,
                    nombre TEXT NOT NULL,
                    presento TEXT NOT NULL DEFAULT '',
                    es_titular TEXT NOT NULL DEFAULT 'Sí',
                    sala TEXT NOT NULL DEFAULT 'Sala Principal',
                    comentarios TEXT NOT NULL DEFAULT '',
                    titulo_programa TEXT NOT NULL DEFAULT '',
                    quien_cubre TEXT NOT NULL DEFAULT '',
                    enlace TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
                );

                CREATE INDEX IF NOT EXISTS idx_asignaciones_fecha_iso
                    ON asignaciones(fecha_iso);

                CREATE INDEX IF NOT EXISTS idx_asignaciones_sala
                    ON asignaciones(sala);

                CREATE TABLE IF NOT EXISTS presidentes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nombre TEXT NOT NULL,
                    telefono TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
                );
                """
            )

    def get_stats(self) -> dict:
        """Devuelve conteos de tablas y tamaño en disco de la base local."""
        with self.read_connection() as conn:
            pub_count = conn.execute("SELECT COUNT(*) FROM publicadores").fetchone()[0]
            asig_count = conn.execute("SELECT COUNT(*) FROM asignaciones").fetchone()[0]
            pres_count = conn.execute("SELECT COUNT(*) FROM presidentes").fetchone()[0]
        size_kb = round(os.path.getsize(self.db_path) / 1024, 1) if os.path.exists(self.db_path) else 0.0
        return {
            'db_path': self.db_path,
            'db_filename': os.path.basename(self.db_path),
            'size_kb': size_kb,
            'publicadores': pub_count,
            'asignaciones': asig_count,
            'presidentes': pres_count,
        }

    def export_backup_bytes(self) -> bytes:
        """Genera una copia íntegra y consistente de la base de datos SQLite en bytes."""
        fd, tmp_path = tempfile.mkstemp(suffix='.db')
        os.close(fd)
        try:
            src = self.connect()
            dst = sqlite3.connect(tmp_path)
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
            with open(tmp_path, 'rb') as fh:
                return fh.read()
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
