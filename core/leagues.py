"""
Catálogo central das 11 ligas monitoradas (fonte única de verdade).

Mapeia códigos canônicos (`ING`, `ESP`, `ITA`, `ALE`, `FRA`, `BRA`, `ARA`,
`HOL`, `POR`, `EUA`, `MEX`) e aliases comuns para os identificadores específicos
de cada uma das 4 fontes (SofaScore, FBref, Transfermarkt e WhoScored).
"""
from __future__ import annotations

import argparse
from typing import Dict, List, Optional, Sequence

LEAGUES: Dict[str, Dict[str, object]] = {
    "ING": {
        "code": "ING",
        "name": "Premier League",
        "country_pt": "Inglaterra",
        "sofascore": {"name": "England", "t_id": 17, "s_id": 96668},
        "fbref": {"country": "ENG"},
        "transfermarkt": {
            "name": "Premier League",
            "url": "https://www.transfermarkt.com.br/premier-league/startseite/wettbewerb/GB1",
        },
        "whoscored": {
            "name": "Inglaterra - Premier League",
            "url": "https://br.whoscored.com/regions/252/tournaments/2/inglaterra-premier-league",
        },
    },
    "ESP": {
        "code": "ESP",
        "name": "LaLiga",
        "country_pt": "Espanha",
        "sofascore": {"name": "Spain", "t_id": 8, "s_id": 97268},
        "fbref": {"country": "ESP"},
        "transfermarkt": {
            "name": "LaLiga",
            "url": "https://www.transfermarkt.com.br/laliga/startseite/wettbewerb/ES1",
        },
        "whoscored": {
            "name": "Espanha - LaLiga",
            "url": "https://br.whoscored.com/regions/206/tournaments/4/espanha-laliga",
        },
    },
    "ITA": {
        "code": "ITA",
        "name": "Serie A",
        "country_pt": "Itália",
        "sofascore": {"name": "Italy", "t_id": 23, "s_id": 95836},
        "fbref": {"country": "ITA"},
        "transfermarkt": {
            "name": "Serie A",
            "url": "https://www.transfermarkt.com.br/serie-a/startseite/wettbewerb/IT1",
        },
        "whoscored": {
            "name": "Itália - Serie A",
            "url": "https://br.whoscored.com/regions/108/tournaments/5/it%C3%A1lia-serie-a",
        },
    },
    "ALE": {
        "code": "ALE",
        "name": "Bundesliga",
        "country_pt": "Alemanha",
        "sofascore": {"name": "Germany", "t_id": 35, "s_id": 97464},
        "fbref": {"country": "GER"},
        "transfermarkt": {
            "name": "Bundesliga",
            "url": "https://www.transfermarkt.com.br/bundesliga/startseite/wettbewerb/L1",
        },
        "whoscored": {
            "name": "Alemanha - Bundesliga",
            "url": "https://br.whoscored.com/regions/81/tournaments/3/alemanha-bundesliga",
        },
    },
    "FRA": {
        "code": "FRA",
        "name": "Ligue 1",
        "country_pt": "França",
        "sofascore": {"name": "France", "t_id": 34, "s_id": 96127},
        "fbref": {"country": "FRA"},
        "transfermarkt": {
            "name": "Ligue 1",
            "url": "https://www.transfermarkt.com.br/ligue-1/startseite/wettbewerb/FR1",
        },
        "whoscored": {
            "name": "França - Ligue 1",
            "url": "https://br.whoscored.com/regions/74/tournaments/22/fran%C3%A7a-ligue-1",
        },
    },
    "BRA": {
        "code": "BRA",
        "name": "Brasileirão Série A",
        "country_pt": "Brasil",
        "sofascore": {"name": "Brazil", "t_id": 325, "s_id": 87678},
        "fbref": {"country": "BRA"},
        "transfermarkt": {
            "name": "Campeonato Brasileiro Série A",
            "url": "https://www.transfermarkt.com.br/campeonato-brasileiro-serie-a/startseite/wettbewerb/BRA1",
        },
        "whoscored": {
            "name": "Brasil - Brasileirão",
            "url": "https://br.whoscored.com/regions/31/tournaments/95/brasil-brasileir%C3%A3o",
        },
    },
    "ARA": {
        "code": "ARA",
        "name": "Saudi Pro League",
        "country_pt": "Arábia Saudita",
        "sofascore": {"name": "Saudi Arabia", "t_id": 955, "s_id": 99275},
        "fbref": {"country": "KSA"},
        "transfermarkt": {
            "name": "Saudi Pro League",
            "url": "https://www.transfermarkt.com.br/saudi-pro-league/startseite/wettbewerb/SA1",
        },
        "whoscored": {
            "name": "Arábia Saudita - Pro League",
            "url": "https://br.whoscored.com/regions/194/tournaments/282/ar%C3%A1bia-saudita-pro-league",
        },
    },
    "HOL": {
        "code": "HOL",
        "name": "Eredivisie",
        "country_pt": "Países Baixos",
        "sofascore": {"name": "Netherlands", "t_id": 37, "s_id": 96143},
        "fbref": {"country": "NED"},
        "transfermarkt": {
            "name": "Eredivisie",
            "url": "https://www.transfermarkt.com.br/eredivisie/startseite/wettbewerb/NL1",
        },
        "whoscored": {
            "name": "Países Baixos - Eredivisie",
            "url": "https://br.whoscored.com/regions/155/tournaments/13/pa%C3%ADses-baixos-eredivisie",
        },
    },
    "POR": {
        "code": "POR",
        "name": "Liga Portugal",
        "country_pt": "Portugal",
        "sofascore": {"name": "Portugal", "t_id": 238, "s_id": 97436},
        "fbref": {"country": "POR"},
        "transfermarkt": {
            "name": "Liga Portugal",
            "url": "https://www.transfermarkt.com.br/liga-portugal/startseite/wettbewerb/PO1",
        },
        "whoscored": {
            "name": "Portugal - Liga Portugal",
            "url": "https://br.whoscored.com/regions/177/tournaments/21/portugal-liga-portugal",
        },
    },
    "EUA": {
        "code": "EUA",
        "name": "Major League Soccer",
        "country_pt": "Estados Unidos",
        "sofascore": {"name": "USA (MLS)", "t_id": 242, "s_id": 86668},
        "fbref": {"country": "USA"},
        "transfermarkt": {
            "name": "Major League Soccer",
            "url": "https://www.transfermarkt.com.br/major-league-soccer/startseite/wettbewerb/MLS1",
        },
        "whoscored": {
            "name": "EUA - Major League Soccer",
            "url": "https://br.whoscored.com/regions/233/tournaments/85/seasons/10957/stages/24960/show/eua-major-league-soccer-2026",
        },
    },
    "MEX": {
        "code": "MEX",
        "name": "Liga MX",
        "country_pt": "México",
        "sofascore": {"name": "Mexico (Liga MX)", "t_id": 11621, "s_id": 96191},
        "fbref": {"country": "MEX"},
        "transfermarkt": {
            "name": "Liga MX Apertura",
            "url": "https://www.transfermarkt.com.br/liga-mx-apertura/startseite/wettbewerb/MEXA",
        },
        "whoscored": {
            "name": "México - Liga MX",
            "url": "https://br.whoscored.com/regions/142/tournaments/103/m%C3%A9xico-liga-mx",
        },
    },
}

ALL_LEAGUE_CODES: List[str] = list(LEAGUES.keys())

LEAGUE_ALIASES: Dict[str, str] = {
    # Códigos canônicos
    **{code: code for code in LEAGUES},
    # Códigos FIFA/FBref/Inglês
    "ENG": "ING",
    "GB1": "ING",
    "ENGLAND": "ING",
    "PREMIER LEAGUE": "ING",
    "ES1": "ESP",
    "SPAIN": "ESP",
    "LALIGA": "ESP",
    "IT1": "ITA",
    "ITALY": "ITA",
    "SERIE A": "ITA",
    "GER": "ALE",
    "L1": "ALE",
    "GERMANY": "ALE",
    "BUNDESLIGA": "ALE",
    "FR1": "FRA",
    "FRANCE": "FRA",
    "LIGUE 1": "FRA",
    "BRA1": "BRA",
    "BRAZIL": "BRA",
    "BRASIL": "BRA",
    "BRASILEIRAO": "BRA",
    "KSA": "ARA",
    "SA1": "ARA",
    "SAUDI": "ARA",
    "SAUDI ARABIA": "ARA",
    "NED": "HOL",
    "NL1": "HOL",
    "NETHERLANDS": "HOL",
    "EREDIVISIE": "HOL",
    "PO1": "POR",
    "PORTUGAL": "POR",
    "LIGA PORTUGAL": "POR",
    "USA": "EUA",
    "MLS": "EUA",
    "MLS1": "EUA",
    "USA (MLS)": "EUA",
    "MEXA": "MEX",
    "MEXICO": "MEX",
    "LIGA MX": "MEX",
    "MEXICO (LIGA MX)": "MEX",
}


def resolve_league_code(value: str) -> str:
    """Resolve um código ou alias para o código canônico de 3 letras (ex.: 'ENG' -> 'ING')."""
    key = (value or "").strip().upper()
    if key in LEAGUE_ALIASES:
        return LEAGUE_ALIASES[key]
    valid = ", ".join(ALL_LEAGUE_CODES)
    raise ValueError(f"Liga desconhecida: '{value}'. Códigos válidos: {valid}")


def resolve_leagues(raw: Optional[str | Sequence[str]] = None) -> List[str]:
    """Normaliza `--league` (None/'all' ou lista separada por vírgula) em códigos canônicos únicos."""
    if raw is None:
        return list(ALL_LEAGUE_CODES)
    if isinstance(raw, str):
        cleaned = raw.strip()
        if not cleaned or cleaned.lower() == "all":
            return list(ALL_LEAGUE_CODES)
        tokens = [tok.strip() for tok in cleaned.split(",") if tok.strip()]
    else:
        tokens = [str(tok).strip() for tok in raw if str(tok).strip()]
        if not tokens or any(t.lower() == "all" for t in tokens):
            return list(ALL_LEAGUE_CODES)

    resolved: List[str] = []
    for tok in tokens:
        code = resolve_league_code(tok)
        if code not in resolved:
            resolved.append(code)
    return resolved


def sofascore_leagues_config(league_codes: Optional[Sequence[str]] = None) -> Dict[str, Dict[str, int]]:
    codes = resolve_leagues(league_codes)
    out: Dict[str, Dict[str, int]] = {}
    for code in codes:
        cfg = LEAGUES[code]["sofascore"]
        out[cfg["name"]] = {"t_id": cfg["t_id"], "s_id": cfg["s_id"], "code": code}
    return out


def fbref_countries(league_codes: Optional[Sequence[str]] = None) -> List[str]:
    codes = resolve_leagues(league_codes)
    return [LEAGUES[code]["fbref"]["country"] for code in codes]


def transfermarkt_leagues(league_codes: Optional[Sequence[str]] = None) -> Dict[str, Dict[str, str]]:
    codes = resolve_leagues(league_codes)
    return {code: dict(LEAGUES[code]["transfermarkt"]) for code in codes}


def whoscored_leagues(league_codes: Optional[Sequence[str]] = None) -> Dict[str, Dict[str, str]]:
    codes = resolve_leagues(league_codes)
    return {code: dict(LEAGUES[code]["whoscored"]) for code in codes}


def parse_league_arg(argv: Optional[Sequence[str]] = None) -> List[str]:
    """Lê `--league` da linha de comando dos loaders e retorna os códigos canônicos."""
    parser = argparse.ArgumentParser(description="Filtro de liga para carga ETL.")
    parser.add_argument(
        "--league",
        default="all",
        help="Liga(s) a carregar separadas por vírgula (ex.: ING,ESP). Padrão: all.",
    )
    ns, _ = parser.parse_known_args(list(argv) if argv is not None else None)
    return resolve_leagues(ns.league)
