"""
Coletor de Clubes por Liga no WhoScored.

Navega pelas páginas das ligas configuradas e extrai a tabela principal de classificação:
- Código e Nome da Liga
- ID do Time no WhoScored (teams/<id>/show/...)
- Nome do Clube
- URL do Clube no WhoScored
- Estatísticas de Classificação (Jogos, Vitórias, Empates, Derrotas, GM, GS, SG, Pontos)

Salva os resultados em:
- scrapers/whoscored/teams_to_scrape.csv
- scrapers/whoscored/data/teams_to_scrape.json
"""
import csv
import json
import os
import re
import sys
import time
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from seleniumbase import Driver

sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.leagues import whoscored_leagues
from core.scrape_options import ScrapeOptions, load_json, parse_scrape_options

BASE_URL = "https://br.whoscored.com"
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(CURRENT_DIR, "data")
CSV_OUTPUT = os.path.join(CURRENT_DIR, "teams_to_scrape.csv")
JSON_OUTPUT = os.path.join(DATA_DIR, "teams_to_scrape.json")

# Catálogo completo (fonte única: core/leagues.py). A seleção efetiva vem de --league.
LEAGUES = whoscored_leagues()


def _clean_int(val):
    if not val:
        return None
    val_clean = re.sub(r"[^\d-]", "", str(val))
    try:
        return int(val_clean)
    except ValueError:
        return None


def extract_teams_from_league(driver, code, league_info):
    url = league_info["url"]
    league_name = league_info["name"]

    print(f"\n[*] Acessando [{code}] {league_name}...")
    try:
        driver.uc_open_with_reconnect(url, reconnect_time=4)
        time.sleep(5)
    except Exception as e:
        print(f"    [!] Erro ao abrir URL da liga {league_name}: {e}")
        return []

    soup = BeautifulSoup(driver.page_source, "html.parser")

    # Localiza todas as tabelas de classificação (geral, conferências leste/oeste, etc.)
    standings_tables = soup.find_all("table", id=lambda x: x and "standings" in x)
    if not standings_tables:
        # Fallback para qualquer tabela com colunas de classificação
        standings_tables = [
            t for t in soup.find_all("table")
            if "Time" in " ".join([th.get_text(strip=True) for th in t.find_all("th")])
        ]

    if not standings_tables:
        print(f"    [!] Nenhuma tabela de classificação encontrada em {league_name}.")
        return []

    teams = []
    seen_ids = set()

    for table in standings_tables:
        tbody = table.find("tbody")
        if not tbody:
            continue

        for row in tbody.find_all("tr"):
            team_a = row.find("a", href=lambda h: h and "/teams/" in h)
            if not team_a:
                continue

            rel_href = team_a.get("href")
            team_name = team_a.get_text(strip=True)
            if not team_name or not rel_href:
                continue

            full_url = urljoin(BASE_URL, rel_href)

            # Extrai o ID numérico do clube no WhoScored (/teams/<id>/show/...)
            m_id = re.search(r"/teams/(\d+)/", full_url)
            whoscored_team_id = int(m_id.group(1)) if m_id else None

            if whoscored_team_id and whoscored_team_id in seen_ids:
                continue
            if whoscored_team_id:
                seen_ids.add(whoscored_team_id)

            # Extrai colunas da classificação (Time, J, V, E, D, GM, GS, SG, Pts)
            tds = [td.get_text(strip=True) for td in row.find_all("td")]
            # Localiza o índice da coluna que contém o nome do time
            team_idx = -1
            for i, td_text in enumerate(tds):
                if team_name in td_text:
                    team_idx = i
                    break

            teams.append({
                "whoscored_team_id": whoscored_team_id,
                "league_code": code,
                "league_name": league_name,
                "team_name": team_name,
                "team_url": full_url,
            })

    print(f"    [+] {len(teams)} clubes identificados com sucesso!")
    return teams


def scrape_all_teams(options: ScrapeOptions = None):
    options = options or parse_scrape_options()
    selected = whoscored_leagues(options.leagues)
    os.makedirs(DATA_DIR, exist_ok=True)
    new_teams = []

    print("=" * 80)
    print(" INICIANDO MAPEAMENTO DE CLUBES NO WHOSCORED")
    print(f" {options.describe()}")
    print("=" * 80)

    driver = Driver(uc=True, headless=True)
    try:
        for code, info in selected.items():
            teams = extract_teams_from_league(driver, code, info)
            new_teams.extend(teams)
            time.sleep(2)  # Pausa respeitosa entre ligas
    finally:
        print("\n[*] Fechando sessão do navegador...")
        driver.quit()

    # Mescla com as ligas já mapeadas (coletar a liga Y amanhã não apaga a liga X de hoje).
    # Se uma liga selecionada falhar (0 clubes), preserva o mapeamento anterior dela.
    fetched_codes = {t["league_code"] for t in new_teams}
    previous = load_json(JSON_OUTPUT, [])
    kept = [t for t in previous if t.get("league_code") not in fetched_codes]
    all_teams = kept + new_teams

    # Salva em CSV
    fieldnames = [
        "whoscored_team_id", "league_code", "league_name", "team_name", "team_url"
    ]
    with open(CSV_OUTPUT, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(all_teams)

    # Salva em JSON
    with open(JSON_OUTPUT, "w", encoding="utf-8") as f:
        json.dump(all_teams, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 80)
    print(f"[+] MAPEAMENTO WHOSCORED FINALIZADO!")
    print(f"    -> Ligas processadas nesta execução: {len(selected)}")
    print(f"    -> Clubes extraídos nesta execução: {len(new_teams)} (total no mapa: {len(all_teams)})")
    print(f"    -> Arquivo CSV salvo em: {CSV_OUTPUT}")
    print(f"    -> Arquivo JSON salvo em: {JSON_OUTPUT}")
    print("=" * 80)


if __name__ == "__main__":
    scrape_all_teams()
