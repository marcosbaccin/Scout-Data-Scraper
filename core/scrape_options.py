"""
Opções compartilhadas de coleta (scraping) usadas por `main.py` e por todos os spiders.

    --league ING,ESP    coleta apenas as ligas indicadas (padrão: todas as 11)
    --nationality BR    somente brasileiros (padrão, comportamento histórico em produção)
    --nationality all   todas as nacionalidades
    --refresh           descarta o checkpoint das ligas selecionadas e recoleta (atualização mensal)

Para retomar uma coleta interrompida, rode o mesmo comando SEM `--refresh`: os checkpoints
guardam o que já foi concluído e continuam de onde pararam.
"""
from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from core.leagues import ALL_LEAGUE_CODES, resolve_leagues
from core.nationalities import is_brazil

NAT_BR = "BR"
NAT_ALL = "all"

_BR_TOKENS = {"br", "bra", "brazil", "brasil", "brasileiros", "brasileira"}
_ALL_TOKENS = {"all", "*", "todas", "todos", "any"}


@dataclass(frozen=True)
class ScrapeOptions:
    leagues: Tuple[str, ...] = tuple(ALL_LEAGUE_CODES)
    nationality: str = NAT_BR
    refresh: bool = False

    @property
    def br_only(self) -> bool:
        return self.nationality == NAT_BR

    @property
    def all_leagues(self) -> bool:
        return set(self.leagues) == set(ALL_LEAGUE_CODES)

    def describe(self) -> str:
        leagues = "todas as 11 ligas" if self.all_leagues else ", ".join(self.leagues)
        nat = "somente brasileiros" if self.br_only else "todas as nacionalidades"
        mode = " | modo ATUALIZAÇÃO (--refresh)" if self.refresh else ""
        return f"Ligas: {leagues} | Nacionalidade: {nat}{mode}"


def normalize_nationality_scope(value: Optional[str]) -> str:
    """'BR'/'brasil'/'bra' -> 'BR'; 'all'/'todas' -> 'all'. Outros valores ainda não são suportados."""
    token = (value or NAT_BR).strip().lower()
    if token in _BR_TOKENS:
        return NAT_BR
    if token in _ALL_TOKENS:
        return NAT_ALL
    raise ValueError(
        f"Nacionalidade '{value}' não suportada. Use 'BR' (somente brasileiros) ou 'all' (todas)."
    )


def add_scrape_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--league", default="all",
        help="Liga(s) a coletar, separadas por vírgula (ex.: ING,ESP). Padrão: all. Veja `python main.py leagues`.",
    )
    parser.add_argument(
        "--nationality", default=NAT_BR,
        help="'BR' (padrão, somente brasileiros) ou 'all' (todas as nacionalidades).",
    )
    parser.add_argument(
        "--refresh", action="store_true",
        help="Descarta o checkpoint das ligas selecionadas e recoleta tudo (atualização periódica).",
    )


def options_from_namespace(ns: argparse.Namespace) -> ScrapeOptions:
    return ScrapeOptions(
        leagues=tuple(resolve_leagues(getattr(ns, "league", "all"))),
        nationality=normalize_nationality_scope(getattr(ns, "nationality", NAT_BR)),
        refresh=bool(getattr(ns, "refresh", False)),
    )


def parse_scrape_options(argv: Optional[Sequence[str]] = None) -> ScrapeOptions:
    """Lê as opções de coleta de `argv` ignorando argumentos desconhecidos (ex.: --characteristics-only)."""
    parser = argparse.ArgumentParser(add_help=False)
    add_scrape_arguments(parser)
    ns, _ = parser.parse_known_args(list(argv) if argv is not None else None)
    return options_from_namespace(ns)


def build_cli_args(options: ScrapeOptions) -> List[str]:
    """Converte `ScrapeOptions` nos argumentos repassados aos scripts dos spiders."""
    args = ["--league", "all" if options.all_leagues else ",".join(options.leagues),
            "--nationality", options.nationality]
    if options.refresh:
        args.append("--refresh")
    return args


def scope_satisfies(stored: Optional[str], requested: str) -> bool:
    """Um checkpoint coletado com escopo `stored` serve para o escopo `requested`?

    Checkpoints antigos (sem marcação) só continham brasileiros. Coleta 'all' serve para qualquer
    pedido; coleta 'BR' só serve para pedido 'BR'.
    """
    stored = stored or NAT_BR
    return stored == NAT_ALL or stored == requested


def keep_player(nationality_value: Optional[str], options: ScrapeOptions) -> bool:
    """Filtro de nacionalidade: em modo BR só passa brasileiro; em modo 'all' passa todo mundo."""
    return (not options.br_only) or is_brazil(nationality_value)


def load_json(path: str, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
