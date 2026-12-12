"""
Coletor de Clubes por Liga no Transfermarkt.

Navega pelas páginas das ligas configuradas e extrai a tabela principal de clubes:
- Código e Nome da Liga
- Nome do Clube
- URL do Clube no Transfermarkt
- Plantel (nº de jogadores), Média de Idade, Estrangeiros e Valor de Mercado Total

Salva os resultados em:
- scrapers/transfermarkt/teams_to_scrape.csv
- scrapers/transfermarkt/data/teams_to_scrape.json
"""
import csv
import json
import os
import sys
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.leagues import transfermarkt_leagues
from core.scrape_options import ScrapeOptions, load_json, parse_scrape_options

BASE_URL = "https://www.transfermarkt.com.br"
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(CURRENT_DIR, "data")
CSV_OUTPUT = os.path.join(CURRENT_DIR, "teams_to_scrape.csv")
JSON_OUTPUT = os.path.join(DATA_DIR, "teams_to_scrape.json")

# Catálogo completo (fonte única: core/leagues.py). A seleção efetiva vem de --league.
LEAGUES = transfermarkt_leagues()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://www.transfermarkt.com.br/",
    "Connection": "keep-alive",
}


def fetch_page(url, retries=3, delay=2):
    """Realiza requisição HTTP com tentativas e tratamento de erros."""
    for attempt in range(1, retries + 1):
        try:
            response = requests.get(url, headers=HEADERS, timeout=15)
            if response.status_code == 200:
                return response.text
            print(f"       [!] Tentativa {attempt}: status HTTP {response.status_code}")
        except Exception as e:
            print(f"       [!] Tentativa {attempt}: falha de conexão: {e}")
        time.sleep(delay * attempt)
    return None


def extract_teams_from_league(code, league_info):
    """Extrai os dados da tabela de clubes de uma liga."""
    url = league_info["url"]
    league_name = league_info["name"]

    print(f"\n[*] Extraindo clubes de [{code}] {league_name}...")
    html = fetch_page(url)
    if not html:
        print(f"    [!] Não foi possível baixar a página de {league_name}.")
        return []

    soup = BeautifulSoup(html, "html.parser")

    # Localiza a tabela com a classe 'items' correspondente aos clubes
    target_table = None
    for t in soup.find_all("table", class_="items"):
        header_text = " ".join([th.get_text(strip=True) for th in t.find_all("th")])
        if "Clube" in header_text and ("Plantel" in header_text or "valor de mercado" in header_text):
            target_table = t
            break

    if not target_table:
        print(f"    [!] Tabela principal de clubes não encontrada em {league_name}.")
        return []

    teams = []
    tbody = target_table.find("tbody")
    if not tbody:
        return []

    for row in tbody.find_all("tr"):
        # Célula com o nome e link do clube
        club_td = row.find("td", class_="hauptlink")
        if not club_td:
            continue
        link = club_td.find("a")
        if not link or not link.get("href"):
            continue

        club_name = link.get_text(strip=True)
        club_rel_url = link.get("href")
        club_full_url = urljoin(BASE_URL, club_rel_url)

        # Captura colunas adicionais da tabela caso existam
        all_tds = [td.get_text(strip=True) for td in row.find_all("td")]
        squad_size = all_tds[2] if len(all_tds) > 2 else ""
        avg_age = all_tds[3] if len(all_tds) > 3 else ""
        foreigners = all_tds[4] if len(all_tds) > 4 else ""
        total_market_value = all_tds[6] if len(all_tds) > 6 else (all_tds[5] if len(all_tds) > 5 else "")

        teams.append({
            "league_code": code,
            "league_name": league_name,
            "club_name": club_name,
            "club_url": club_full_url,
            "squad_size": squad_size,
            "avg_age": avg_age,
            "foreigners": foreigners,
            "total_market_value": total_market_value,
        })

    print(f"    [+] {len(teams)} clubes identificados com sucesso!")
    return teams


def scrape_all_teams(options: ScrapeOptions = None):
    options = options or parse_scrape_options()
    selected = transfermarkt_leagues(options.leagues)
    os.makedirs(DATA_DIR, exist_ok=True)
    new_teams = []

    print("=" * 80)
    print(" INICIANDO MAPEAMENTO DE CLUBES NO TRANSFERMARKT")
    print(f" {options.describe()}")
    print("=" * 80)

    for code, info in selected.items():
        teams = extract_teams_from_league(code, info)
        new_teams.extend(teams)
        time.sleep(1.2)  # Pausa respeitosa entre ligas

    # Mescla com as ligas já mapeadas (coletar a liga Y amanhã não apaga a liga X de hoje).
    # Se uma liga selecionada falhar (0 clubes), preserva o mapeamento anterior dela.
    fetched_codes = {t["league_code"] for t in new_teams}
    previous = load_json(JSON_OUTPUT, [])
    kept = [t for t in previous if t.get("league_code") not in fetched_codes]
    all_teams = kept + new_teams

    # Salva em CSV
    with open(CSV_OUTPUT, "w", encoding="utf-8-sig", newline="") as f:
        fieldnames = [
            "league_code", "league_name", "club_name", "club_url",
            "squad_size", "avg_age", "foreigners", "total_market_value",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(all_teams)

    # Salva em JSON
    with open(JSON_OUTPUT, "w", encoding="utf-8") as f:
        json.dump(all_teams, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 80)
    print(f"[+] MAPEAMENTO FINALIZADO!")
    print(f"    -> Ligas processadas nesta execução: {len(selected)}")
    print(f"    -> Clubes extraídos nesta execução: {len(new_teams)} (total no mapa: {len(all_teams)})")
    print(f"    -> Arquivo CSV salvo em: {CSV_OUTPUT}")
    print(f"    -> Arquivo JSON salvo em: {JSON_OUTPUT}")
    print("=" * 80)


if __name__ == "__main__":
    scrape_all_teams()
