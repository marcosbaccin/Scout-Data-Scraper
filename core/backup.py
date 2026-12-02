"""
Gerenciamento de backups consistentes do banco SQLite (`scout.db`).

Usa a API nativa `sqlite3.Connection.backup()`, garantindo cópias íntegras mesmo
quando o banco está em modo WAL ou sendo lido por outro processo.

Os backups são armazenados em `backups/` (ignorado pelo Git) com política de
retenção automática (padrão: 15 cópias mais recentes, configurável via
`DB_BACKUP_RETENTION`).
"""
from __future__ import annotations

import datetime as dt
import os
import re
import sqlite3
from typing import Any, Dict, List, Optional

from core.settings import BASE_DIR, DB_PATH

BACKUP_DIR = os.getenv("DB_BACKUP_DIR") or os.path.join(BASE_DIR, "backups")
DEFAULT_MAX_BACKUPS = int(os.getenv("DB_BACKUP_RETENTION", "15"))


def _sanitize_tag(tag: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", (tag or "manual").strip()).strip("-_")
    return (cleaned or "manual")[:40].lower()


def _format_size(size_bytes: int) -> str:
    size = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} TB"


def list_backups(backup_dir: str = BACKUP_DIR) -> List[Dict[str, Any]]:
    """Lista backups existentes em `backup_dir` do mais recente para o mais antigo."""
    if not os.path.isdir(backup_dir):
        return []
    entries: List[Dict[str, Any]] = []
    for name in os.listdir(backup_dir):
        if not (name.startswith("scout_") and name.endswith(".db")):
            continue
        full_path = os.path.join(backup_dir, name)
        if not os.path.isfile(full_path):
            continue
        stat = os.stat(full_path)
        entries.append({
            "filename": name,
            "path": full_path,
            "size_bytes": stat.st_size,
            "size_formatted": _format_size(stat.st_size),
            "modified_at": dt.datetime.fromtimestamp(stat.st_mtime),
        })
    entries.sort(key=lambda item: (item["modified_at"], item["filename"]), reverse=True)
    return entries


def prune_old_backups(backup_dir: str = BACKUP_DIR, max_backups: int = DEFAULT_MAX_BACKUPS) -> List[str]:
    """Remove backups excedentes mantendo apenas os `max_backups` mais recentes."""
    if max_backups <= 0:
        return []
    existing = list_backups(backup_dir)
    removed: List[str] = []
    for item in existing[max_backups:]:
        try:
            os.remove(item["path"])
            removed.append(item["path"])
        except OSError:
            pass
    return removed


def backup_database(
    tag: str = "manual",
    db_path: str = DB_PATH,
    backup_dir: str = BACKUP_DIR,
    max_backups: int = DEFAULT_MAX_BACKUPS,
    verbose: bool = True,
) -> Optional[str]:
    """Cria um backup consistente do SQLite em `backup_dir` e aplica retenção.

    Retorna o caminho do backup criado ou `None` se o banco ainda não existir/estiver vazio.
    """
    if not db_path or not os.path.exists(db_path) or os.path.getsize(db_path) == 0:
        if verbose:
            print(f"[*] Backup ignorado: banco '{db_path}' ainda não existe ou está vazio.")
        return None

    os.makedirs(backup_dir, exist_ok=True)
    safe_tag = _sanitize_tag(tag)
    now = dt.datetime.now()
    base_name = f"scout_{now.strftime('%Y%m%d_%H%M%S')}_{safe_tag}"
    dest_path = os.path.join(backup_dir, f"{base_name}.db")
    if os.path.exists(dest_path):
        dest_path = os.path.join(backup_dir, f"{base_name}_{now.strftime('%f')[:3]}.db")

    tmp_path = f"{dest_path}.tmp"
    src_conn = None
    dst_conn = None
    try:
        src_conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
        dst_conn = sqlite3.connect(tmp_path)
        src_conn.backup(dst_conn)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()

    os.replace(tmp_path, dest_path)
    removed = prune_old_backups(backup_dir=backup_dir, max_backups=max_backups)

    if verbose:
        size_fmt = _format_size(os.path.getsize(dest_path))
        print(f"[✓] Backup criado: {dest_path} ({size_fmt})")
        if removed:
            print(f"    [*] Retenção aplicada: {len(removed)} backup(s) antigo(s) removido(s) (limite={max_backups}).")
    return dest_path


def restore_database(
    backup_path: str,
    db_path: str = DB_PATH,
    backup_dir: str = BACKUP_DIR,
    verbose: bool = True,
) -> str:
    """Restaura `db_path` a partir de `backup_path`, gerando backup prévio de segurança."""
    if not os.path.isfile(backup_path):
        raise FileNotFoundError(f"Arquivo de backup não encontrado: {backup_path}")

    if os.path.exists(db_path) and os.path.getsize(db_path) > 0:
        backup_database(tag="pre-restore", db_path=db_path, backup_dir=backup_dir, verbose=verbose)

    tmp_path = f"{db_path}.restore.tmp"
    src_conn = None
    dst_conn = None
    try:
        src_conn = sqlite3.connect(f"file:{backup_path}?mode=ro", uri=True, timeout=30)
        dst_conn = sqlite3.connect(tmp_path)
        src_conn.backup(dst_conn)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()

    os.replace(tmp_path, db_path)
    if verbose:
        print(f"[✓] Banco restaurado com sucesso a partir de: {backup_path}")
    return db_path
