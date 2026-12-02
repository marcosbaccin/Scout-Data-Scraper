"""
Utilitários de padronização e ordenação de temporadas compartilhados entre
os loaders ETL, views SQL, motor analítico e Explorador.

Formato canônico único adotado em todo o banco (`scout.db`):
- Temporadas de calendário europeu/cruzado : `YY/YY` (ex.: `'25/26'`, `'26/27'`, ou ciclos `'23/25'`)
- Temporadas de ano-calendário único       : `YYYY`  (ex.: `'2025'`, `'2026'`)

Variações automaticamente normalizadas na entrada:
- `'2026-2027'`, `'2026/2027'`, `'2026 / 2027'` -> `'26/27'`
- `'2026-27'`, `'2026/27'`, `'26-27'`           -> `'26/27'`
- `'2026'`                                      -> `'2026'`
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any, Dict, Tuple

_SPLIT_SEASON_RE = re.compile(r"^(\d{2}|\d{4})\s*[-/]\s*(\d{2}|\d{4})$")
_SINGLE_YEAR_RE = re.compile(r"^\d{4}$")
_CANONICAL_RE = re.compile(r"^(\d{2}/\d{2}|\d{4})$")


def normalize_season_label(label: Any) -> str:
    """Converte qualquer variação de temporada para o formato canônico `YY/YY` ou `YYYY`."""
    s = str(label or "").strip()
    if not s:
        return ""
    m = _SPLIT_SEASON_RE.match(s)
    if m:
        left, right = m.group(1), m.group(2)
        return f"{left[-2:]}/{right[-2:]}"
    if _SINGLE_YEAR_RE.match(s):
        return s
    return s


def is_canonical_season(label: Any) -> bool:
    """Retorna True se o rótulo já estiver no formato canônico `YY/YY` ou `YYYY`."""
    return bool(_CANONICAL_RE.match(str(label or "").strip()))


def season_year(label: Any) -> int:
    """Ano de encerramento da temporada, para ordenação cronológica ('26/27' -> 2027; '2026' -> 2026)."""
    s = normalize_season_label(label)
    if "/" in s:
        tail = s.split("/")[-1].strip()
        if tail.isdigit():
            return 2000 + int(tail) if len(tail) == 2 else int(tail)
    if s.isdigit():
        return 2000 + int(s) if len(s) == 2 else int(s)
    return 0


# Tabelas do scout.db que possuem coluna `season` e suas chaves únicas lógicas
_SEASON_TABLES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("sofascore_stats", ("player_id", "tournament_id", "season_id", "team_id")),
    ("fbref_outfield_stats", ("player_id", "season", "squad", "comp", "is_national_team")),
    ("fbref_keeper_stats", ("player_id", "season", "squad", "comp", "is_national_team")),
    ("whoscored_player_season_stats", ("player_id", "season", "team", "competition")),
)


def audit_database_seasons(db_path: str) -> Dict[str, Dict[str, Any]]:
    """Audita as tabelas de estatísticas e identifica todos os rótulos fora do padrão canônico."""
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    report: Dict[str, Dict[str, Any]] = {}
    try:
        existing_tables = {
            r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        for table, _ in _SEASON_TABLES:
            if table not in existing_tables:
                continue
            rows = cur.execute(
                f"SELECT season, COUNT(*) FROM {table} GROUP BY season ORDER BY season"
            ).fetchall()
            non_canonical = []
            total_rows = 0
            non_canonical_rows = 0
            for raw_val, cnt in rows:
                total_rows += cnt
                norm = normalize_season_label(raw_val)
                if raw_val != norm:
                    non_canonical.append({"raw": raw_val, "canonical": norm, "count": cnt})
                    non_canonical_rows += cnt
            report[table] = {
                "total_rows": total_rows,
                "distinct_seasons": len(rows),
                "non_canonical_rows": non_canonical_rows,
                "non_canonical_samples": non_canonical,
            }
    finally:
        conn.close()
    return report


def normalize_database_seasons(db_path: str, dry_run: bool = False) -> Dict[str, Dict[str, int]]:
    """Padroniza todos os valores da coluna `season` nas tabelas de estatísticas do SQLite.

    Trata com segurança eventuais colisões de chave UNIQUE (caso a mesma linha já exista
    no formato canônico e no formato antigo, remove a duplicata antiga mantendo a canônica).
    """
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    summary: Dict[str, Dict[str, int]] = {}
    try:
        existing_tables = {
            r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        for table, key_cols in _SEASON_TABLES:
            if table not in existing_tables:
                continue

            distinct_vals = [
                r[0] for r in cur.execute(f"SELECT DISTINCT season FROM {table}")
            ]
            to_update = [
                (raw, normalize_season_label(raw))
                for raw in distinct_vals
                if raw is not None and raw != normalize_season_label(raw)
            ]
            updated = 0
            deduped = 0

            for raw, canonical in to_update:
                if dry_run:
                    cnt = cur.execute(
                        f"SELECT COUNT(*) FROM {table} WHERE season = ?", (raw,)
                    ).fetchone()[0]
                    updated += cnt
                    continue

                if "season" in key_cols:
                    other_cols = [c for c in key_cols if c != "season"]
                    match_expr = " AND ".join(f"a.{c} = b.{c}" for c in other_cols)
                    # Remove linhas antigas que colidiriam com uma linha já no formato canônico
                    del_cur = cur.execute(
                        f"""
                        DELETE FROM {table}
                        WHERE id IN (
                            SELECT a.id FROM {table} a
                            JOIN {table} b ON {match_expr}
                            WHERE a.season = ? AND b.season = ?
                        )
                        """,
                        (raw, canonical),
                    )
                    deduped += del_cur.rowcount

                upd_cur = cur.execute(
                    f"UPDATE {table} SET season = ? WHERE season = ?",
                    (canonical, raw),
                )
                updated += upd_cur.rowcount

            summary[table] = {"updated": updated, "deduped": deduped}

        if not dry_run:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return summary
