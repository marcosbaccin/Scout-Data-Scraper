"""
⚽ Scout Data Intelligence API (FastAPI)

API RESTful para consulta, filtragem, inteligência e análise avançada de dados
de atletas monitorados nas 11 principais ligas globais de futebol:
- /players: Busca e listagem com filtros avançados por papel tático, liga, clube e valuation.
- /players/{id}: Dossiê cadastral detalhado com características qualitativas das 4 fontes.
- /players/{id}/dossier: Dossiê analítico com Radar Chart P90 e percentis ranqueados por posição.
- /players/{id}/similar: Motor vetorial de similaridade de atletas na mesma função tática.
- /analytics/rankings: Rankings e líderes por métrica volumétrica e P90.
- /analytics/compare: Comparativo lado a lado de múltiplos atletas para scout comparado.
- /metadata: Filtros e opções dinâmicas para preenchimento de UIs e dashboards.
- /explorer/*: Explorador configurável — faixas (mín–máx) por estatística, recortes, percentis, ficha e CSV.
"""
import json
import os
import sqlite3
import sys
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
import pandas as pd
from pydantic import BaseModel, Field

# Ajusta path para importar módulos da raiz do projeto
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.append(BASE_DIR)

from analytics_engine import ScoutAnalyticsEngine, RADAR_METRICS_BY_ROLE
from api.explorer import router as explorer_router
from core.nationalities import (
    nationality_alpha2,
    nationality_pt,
    nationality_variants,
    normalize_nationality,
)
from core.security import install_security, load_security_settings
from core.settings import DB_PATH
from explorer_engine import ExplorerError, get_engine as get_explorer_engine

SECURITY = load_security_settings()

app = FastAPI(
    title="⚽ Scout Data Intelligence API",
    version="2.1",
    description="API RESTful de Scouting Esportivo de Alto Desempenho nas 11 Principais Ligas Globais",
    # Em produção a documentação interativa fica desligada (DOCS_ENABLED=true para reativar).
    docs_url="/docs" if SECURITY.docs_enabled else None,
    redoc_url="/redoc" if SECURITY.docs_enabled else None,
    openapi_url="/openapi.json" if SECURITY.docs_enabled else None,
)

app.include_router(explorer_router)

# Autenticação (API key / Basic Auth), rate limit, headers de segurança e CORS restrito por ALLOWED_ORIGINS.
install_security(app, SECURITY)


@app.get("/health", tags=["Status"], include_in_schema=False)
def health():
    """Liveness/readiness para load balancers e Docker HEALTHCHECK (sem autenticação, sem dados sensíveis)."""
    db_ok = os.path.exists(DB_PATH)
    return JSONResponse({"status": "ok" if db_ok else "degraded", "database": db_ok}, status_code=200 if db_ok else 503)

engine_analytics = ScoutAnalyticsEngine(db_path=DB_PATH)


def get_db_connection() -> sqlite3.Connection:
    if not os.path.exists(DB_PATH):
        raise HTTPException(status_code=503, detail="Banco de dados scout.db não inicializado.")
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def safe_json_loads(val: Any) -> Any:
    if not val or not isinstance(val, str):
        return val
    try:
        return json.loads(val)
    except Exception:
        return val


# =============================================================================
# SCHEMAS PYDANTIC
# =============================================================================
class PlayerSummary(BaseModel):
    mapping_id: Optional[int] = None
    profile_id: Optional[int] = None
    name: str
    full_name: Optional[str] = None
    scout_role: str
    scout_category: str
    position_raw: Optional[str] = None
    current_team: Optional[str] = None
    current_league: Optional[str] = None
    birth_date: Optional[str] = None
    nationality: Optional[str] = None
    nationality_label: Optional[str] = None
    nationality_code: Optional[str] = None
    market_value_eur: Optional[int] = None
    market_value_raw: Optional[str] = None
    sofascore_id: Optional[int] = None
    fbref_id: Optional[str] = None
    transfermarkt_id: Optional[int] = None
    whoscored_id: Optional[int] = None


class PlayersResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: List[PlayerSummary]


# =============================================================================
# ENDPOINTS PRINCIPAIS
# =============================================================================
@app.get("/", tags=["Status"])
def root():
    conn = get_db_connection()
    try:
        total_mapped = conn.execute("SELECT COUNT(*) FROM player_mapping").fetchone()[0]
    except Exception:
        total_mapped = 0
    finally:
        conn.close()

    return {
        "status": "online",
        "service": "Scout Data Intelligence API",
        "version": "2.1",
        "total_players_tracked": total_mapped,
        "docs_url": "/docs",
    }


@app.get("/metadata", tags=["Metadata"])
def get_metadata():
    """Retorna filtros dinâmicos disponíveis no banco de dados para UIs e formulários."""
    conn = get_db_connection()
    try:
        seasons = [
            r[0] for r in conn.execute(
                "SELECT DISTINCT season FROM sofascore_stats WHERE season IS NOT NULL ORDER BY season DESC"
            ).fetchall()
        ]
        competitions = [
            r[0] for r in conn.execute(
                "SELECT DISTINCT competition FROM sofascore_stats WHERE competition IS NOT NULL ORDER BY competition ASC"
            ).fetchall()
        ]
        leagues = [
            r[0] for r in conn.execute(
                "SELECT DISTINCT current_league FROM v_player_profiles WHERE current_league IS NOT NULL ORDER BY current_league ASC"
            ).fetchall()
        ]
        teams = [
            r[0] for r in conn.execute(
                "SELECT DISTINCT current_team FROM v_player_profiles WHERE current_team IS NOT NULL ORDER BY current_team ASC"
            ).fetchall()
        ]
        nat_counts: Dict[str, int] = {}
        for raw_nat, cnt in conn.execute(
            "SELECT nationality, COUNT(*) FROM v_player_profiles WHERE nationality IS NOT NULL GROUP BY nationality"
        ).fetchall():
            canon = normalize_nationality(raw_nat)
            if canon:
                nat_counts[canon] = nat_counts.get(canon, 0) + int(cnt)
        nationalities = sorted(
            [
                {
                    "value": canon,
                    "label": nationality_pt(canon) or canon,
                    "code": nationality_alpha2(canon),
                    "players": cnt,
                }
                for canon, cnt in nat_counts.items()
            ],
            key=lambda x: (-x["players"], x["label"].casefold()),
        )
    except Exception:
        seasons, competitions, leagues, teams, nationalities = [], [], [], [], []
    finally:
        conn.close()

    roles = [
        {"role": "ST", "category": "ATT", "label": "Centroavante / Homem de Área"},
        {"role": "WNG", "category": "ATT", "label": "Ponta / Atacante de Lado"},
        {"role": "CM_AM", "category": "MID", "label": "Meia Central / Meia Ofensivo"},
        {"role": "DM", "category": "MID", "label": "Volante / Meio-Campo Defensivo"},
        {"role": "FB", "category": "DEF", "label": "Lateral (Direito / Esquerdo)"},
        {"role": "CB", "category": "DEF", "label": "Zagueiro Central"},
        {"role": "GK", "category": "GK", "label": "Goleiro"},
    ]

    return {
        "seasons": seasons,
        "competitions": competitions,
        "leagues": leagues,
        "teams": teams,
        "nationalities": nationalities,
        "roles": roles,
        "categories": ["ATT", "MID", "DEF", "GK"],
    }


@app.get("/players", response_model=PlayersResponse, tags=["Jogadores"])
def list_players(
    name: Optional[str] = Query(None, description="Busca textual por nome do jogador"),
    role: Optional[str] = Query(None, description="Filtrar por Função Tática (ST, WNG, CM_AM, DM, FB, CB, GK)"),
    category: Optional[str] = Query(None, description="Filtrar por Macro-Categoria (ATT, MID, DEF, GK)"),
    league: Optional[str] = Query(None, description="Filtrar por Liga Atual"),
    team: Optional[str] = Query(None, description="Filtrar por Clube Atual"),
    nationality: Optional[str] = Query(None, description="Filtrar por Nacionalidade (ex.: Brazil, Brasil, BR, England, Inglaterra)"),
    min_valuation: Optional[int] = Query(None, description="Valor de mercado mínimo em Euros"),
    max_valuation: Optional[int] = Query(None, description="Valor de mercado máximo em Euros"),
    page: int = Query(1, ge=1, description="Número da página"),
    page_size: int = Query(50, ge=1, le=200, description="Tamanho da página"),
):
    """Lista jogadores com paginação e múltiplos filtros analíticos."""
    conn = get_db_connection()
    where_clauses = ["1=1"]
    params: List[Any] = []

    if name:
        where_clauses.append("(name LIKE ? OR full_name LIKE ?)")
        params.extend([f"%{name}%", f"%{name}%"])
    if role:
        where_clauses.append("scout_role = ?")
        params.append(role.upper())
    if category:
        where_clauses.append("scout_category = ?")
        params.append(category.upper())
    if league:
        where_clauses.append("current_league LIKE ?")
        params.append(f"%{league}%")
    if team:
        where_clauses.append("current_team LIKE ?")
        params.append(f"%{team}%")
    if nationality:
        variants = nationality_variants(nationality)
        if variants:
            placeholders = ",".join("?" for _ in variants)
            where_clauses.append(f"nationality COLLATE NOCASE IN ({placeholders})")
            params.extend(variants)
    if min_valuation is not None:
        where_clauses.append("market_value_eur >= ?")
        params.append(min_valuation)
    if max_valuation is not None:
        where_clauses.append("market_value_eur <= ?")
        params.append(max_valuation)

    where_sql = " AND ".join(where_clauses)

    try:
        # Total count
        count_sql = f"SELECT COUNT(*) FROM v_player_profiles WHERE {where_sql}"
        total = conn.execute(count_sql, params).fetchone()[0]

        # Items paginados
        offset = (page - 1) * page_size
        query_sql = f"""
        SELECT mapping_id, profile_id, name, full_name, scout_role, scout_category,
               position as position_raw, current_team, current_league, birth_date,
               nationality, market_value_eur, market_value_raw,
               sofascore_id, fbref_id, transfermarkt_id, whoscored_id
        FROM v_player_profiles
        WHERE {where_sql}
        ORDER BY market_value_eur DESC NULLS LAST, name ASC
        LIMIT ? OFFSET ?
        """
        rows = conn.execute(query_sql, params + [page_size, offset]).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            nat_canon = normalize_nationality(d.get("nationality"))
            d["nationality"] = nat_canon
            d["nationality_label"] = nationality_pt(nat_canon)
            d["nationality_code"] = nationality_alpha2(nat_canon)
            items.append(d)
    finally:
        conn.close()

    return PlayersResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=items,
    )


@app.get("/players/{player_id}", tags=["Jogadores"])
def get_player_profile(player_id: str):
    """Retorna o perfil cadastral detalhado com características qualitativas das 4 fontes."""
    conn = get_db_connection()
    try:
        # Busca por mapping_id ou profile_id ou sofascore_id
        sql = """
        SELECT *
        FROM v_player_profiles
        WHERE mapping_id = ? OR profile_id = ? OR sofascore_id = ?
        LIMIT 1
        """
        row = conn.execute(sql, [player_id, player_id, player_id]).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Jogador '{player_id}' não encontrado.")

        profile_dict = dict(row)
        nat_canon = normalize_nationality(profile_dict.get("nationality"))
        profile_dict["nationality"] = nat_canon
        profile_dict["nationality_label"] = nationality_pt(nat_canon)
        profile_dict["nationality_code"] = nationality_alpha2(nat_canon)

        # Decodifica características JSON do WhoScored
        profile_dict["player_strengths"] = safe_json_loads(profile_dict.get("player_strengths"))
        profile_dict["player_weaknesses"] = safe_json_loads(profile_dict.get("player_weaknesses"))
        profile_dict["player_style_of_play"] = safe_json_loads(profile_dict.get("player_style_of_play"))
        profile_dict["team_strengths"] = safe_json_loads(profile_dict.get("team_strengths"))
        profile_dict["team_weaknesses"] = safe_json_loads(profile_dict.get("team_weaknesses"))
        profile_dict["team_style"] = safe_json_loads(profile_dict.get("team_style"))

        # Busca características pontuais do SofaScore
        if profile_dict.get("sofascore_id"):
            chars_sql = """
            SELECT polarity, characteristic_name, rank
            FROM v_sofascore_characteristics_named
            WHERE player_id = ?
            ORDER BY rank ASC
            """
            c_rows = conn.execute(chars_sql, [profile_dict["sofascore_id"]]).fetchall()
            profile_dict["sofascore_characteristics"] = [dict(cr) for cr in c_rows]

        return profile_dict
    finally:
        conn.close()


@app.get("/players/{player_id}/dossier", tags=["Analytics & Radar"])
def get_player_dossier(
    player_id: str,
    season: Optional[str] = Query(None, description="Temporada analítica ('latest', 'all', '26/27', '2026', '25/26', '2025'...)"),
    min_minutes: int = Query(450, ge=0, description="Minutos mínimos jogados no universo posicional de percentis"),
    metrics: Optional[List[str]] = Query(None, description="Lista opcional de chaves das 142 estatísticas para os eixos do Radar"),
):
    """
    Retorna o Raio-X & Radar completo do atleta com TODAS as 142 estatísticas agrupadas nas 12 categorias
    (Total/Taxa, Por 90', Média da Função e Percentil Posicional), além dos eixos do Radar e atributos qualitativos.
    """
    dossier = get_explorer_engine().dossier(
        player_identifier=player_id,
        season=season,
        min_minutes=min_minutes,
        radar_metrics=metrics,
    )
    if not dossier:
        raise HTTPException(
            status_code=404,
            detail=f"Dossiê analítico não disponível para '{player_id}' na temporada especificada (min_minutes={min_minutes})."
        )
    return dossier


@app.get("/players/{player_id}/similar", tags=["Analytics & Radar"])
def get_similar_players(
    player_id: str,
    season: Optional[str] = Query(None, description="Temporada para cálculo da similaridade ('latest', 'all', ou temporada específica)"),
    top_n: int = Query(5, ge=1, le=20, description="Quantidade de atletas similares a retornar"),
    min_minutes: int = Query(450, ge=0, description="Minutos mínimos jogados"),
    metrics: Optional[List[str]] = Query(None, description="Lista opcional das 142 estatísticas para ponderar a similaridade"),
    nationality: Optional[str] = Query(None, description="Filtrar atletas similares por nacionalidade"),
):
    """
    Identifica os atletas mais similares na mesma função tática,
    utilizando cálculo de proximidade euclidiana no espaço vetorial de percentis (padrão da função ou eixos customizados do radar).
    """
    similars = get_explorer_engine().similar(
        player_identifier=player_id,
        season=season,
        top_n=top_n,
        min_minutes=min_minutes,
        metrics=metrics,
        nationality=nationality,
    )
    return {
        "target_player": player_id,
        "count": len(similars),
        "similar_players": similars,
    }


@app.get("/analytics/rankings", tags=["Analytics & Radar"])
def get_metric_rankings(
    metric: str = Query("goals", description="Qualquer uma das 142 estatísticas do catálogo (ex: goals, expected_goals, assists, key_passes, tackles, saves_pct, top_speed, fbref_team_ppm...)"),
    mode: str = Query("auto", pattern="^(auto|p90|total)$", description="Critério do ranking: 'auto' (p90 se aplicável), 'p90' (por 90 min) ou 'total' (valor agregado / taxa)"),
    order: str = Query("desc", pattern="^(desc|asc)$", description="Direção: 'desc' (maiores) ou 'asc' (menores)"),
    role: Optional[str] = Query(None, description="Filtrar por função tática (ST, WNG, CM_AM, DM, FB, CB, GK)"),
    category: Optional[str] = Query(None, description="Filtrar por macro-categoria (ATT, MID, DEF, GK)"),
    league: Optional[str] = Query(None, description="Filtrar por liga atual"),
    nationality: Optional[str] = Query(None, description="Filtrar por nacionalidade (ex.: Brazil, Brasil, BR, England, Inglaterra)"),
    season: Optional[str] = Query(None, description="Temporada ('latest', 'all', '26/27', '2026', '25/26', '2025'...)"),
    competition: Optional[str] = Query(None, description="Filtrar por competição específica"),
    min_minutes: int = Query(450, ge=0, description="Minutos mínimos jogados no recorte"),
    limit: int = Query(20, ge=1, le=100, description="Quantidade de atletas no ranking (Top N)"),
):
    """
    Retorna o ranking de líderes para qualquer uma das 142 estatísticas coletadas,
    com suporte a ordenação Por 90' ou Total/Taxa e métricas de referência (benchmarks) por posição.
    """
    try:
        return get_explorer_engine().rankings(
            metric=metric,
            mode=mode,
            order=order,
            role=role,
            category=category,
            league=league,
            season=season,
            competition=competition,
            min_minutes=min_minutes,
            limit=limit,
            nationality=nationality,
        )
    except ExplorerError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/analytics/compare", tags=["Analytics & Radar"])
def compare_players(
    player_ids: List[int] = Query(..., description="Lista de mapping_ids para comparação lado a lado"),
    season: Optional[str] = Query(None, description="Temporada analítica ('latest', 'all', ou temporada específica)"),
    min_minutes: int = Query(0, description="Minutos mínimos jogados"),
    metrics: Optional[List[str]] = Query(None, description="Lista opcional das 143 estatísticas para comparar no radar"),
):
    """
    Compara 2 ou mais jogadores lado a lado, devolvendo seus dossiês completos (143 estatísticas) e métricas de radar sobrepostas.
    """
    if len(player_ids) < 2:
        raise HTTPException(status_code=400, detail="Forneça ao menos 2 IDs de jogadores para comparação.")
    if len(player_ids) > 6:
        raise HTTPException(status_code=400, detail="Comparação limitada a no máximo 6 jogadores simultâneos.")

    comparisons = []
    eng = get_explorer_engine()
    for pid in player_ids:
        dossier = eng.dossier(str(pid), season=season, min_minutes=min_minutes, radar_metrics=metrics)
        if dossier:
            comparisons.append(dossier)

    return {
        "count": len(comparisons),
        "players": comparisons,
    }


# =============================================================================
# MONTAGEM DO FRONTEND (DASHBOARD ESTÁTICO)
# =============================================================================
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")
if os.path.exists(FRONTEND_DIR):
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")

    @app.get("/dashboard", include_in_schema=False)
    @app.get("/app", include_in_schema=False)
    def serve_dashboard():
        return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))
