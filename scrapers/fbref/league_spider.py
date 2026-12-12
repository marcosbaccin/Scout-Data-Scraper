import csv
import os
import sys
import time
from bs4 import BeautifulSoup, Comment
from seleniumbase import Driver

# Permite importar o pacote core ao rodar o script a partir da raiz do projeto
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.leagues import fbref_countries
from core.scrape_options import ScrapeOptions, parse_scrape_options

TEAMS_CSV = os.path.join(os.path.dirname(__file__), 'teams_to_scrape.csv')


def country_matches(country_text, targets):
    """A célula de país do FBref ('eng ENG') pertence a algum dos códigos-alvo?"""
    return any(target in (country_text or '') for target in targets)


def merge_teams(existing_rows, new_rows, targets):
    """Substitui as linhas das ligas-alvo e preserva as demais (coleta liga a liga)."""
    kept = [r for r in existing_rows if not country_matches(r.get('country'), targets)]
    return kept + new_rows


def load_existing_teams():
    if not os.path.exists(TEAMS_CSV):
        return []
    try:
        with open(TEAMS_CSV, 'r', encoding='utf-8') as f:
            return list(csv.DictReader(f))
    except Exception:
        return []


def fetch_leagues_and_teams(options: ScrapeOptions = None):
    options = options or parse_scrape_options()
    target_countries = fbref_countries(options.leagues)
    print(f"[*] Inicializando SeleniumBase (Modo UC)... {options.describe()}")

    driver = Driver(uc=True, incognito=True)
    team_urls = []

    try:
        print("[*] Acessando FBref Competitions...")
        driver.uc_open_with_reconnect("https://fbref.com/en/comps/", reconnect_time=6)

        # Tenta resolver o CAPTCHA do Cloudflare se existir
        driver.uc_gui_click_captcha()
        time.sleep(5)

        html = driver.page_source

        if "Just a moment" in html or "Cloudflare" in html:
            print("[!] Cloudflare detectado. Resolva manualmente (30 segundos).")
            time.sleep(30)
            html = driver.page_source

        print("[+] Acesso validado! Extraindo Ligas...")
        soup = BeautifulSoup(html, 'html.parser')

        leagues_table = soup.find('table', id='comps_1_fa_club_league_senior')

        if not leagues_table:
            comments = soup.find_all(string=lambda text: isinstance(text, Comment))
            for comment in comments:
                if 'id="comps_1_fa_club_league_senior"' in comment:
                    comment_soup = BeautifulSoup(comment, 'html.parser')
                    leagues_table = comment_soup.find('table', id='comps_1_fa_club_league_senior')
                    break

        if not leagues_table:
            print("[!] Falha crítica: Tabela de Ligas não localizada no HTML.")
            return

        league_urls = []
        for row in leagues_table.find('tbody').find_all('tr'):
            country_cell = row.find('td', {'data-stat': 'country'})
            gender_cell = row.find('td', {'data-stat': 'gender'})
            last_season_cell = row.find('td', {'data-stat': 'maxseason'})

            if not (country_cell and gender_cell and last_season_cell):
                continue

            country = country_cell.text.strip()
            gender = gender_cell.text.strip()

            if gender == 'M' and country_matches(country, target_countries):
                link_tag = last_season_cell.find('a')
                if link_tag:
                    full_url = f"https://fbref.com{link_tag['href']}"
                    league_urls.append((country, full_url))
                    print(f"    -> Liga Alvo encontrada: {country}")

        if not league_urls:
            print("[!] Nenhuma liga alvo encontrada.")
            return

        for country, league_url in league_urls:
            print(f"\n[*] Acessando liga: {league_url}")
            print("    [zZz] Pausa anti-ban (6 segundos)...")
            time.sleep(6)

            driver.uc_open_with_reconnect(league_url, reconnect_time=4)
            time.sleep(3)

            league_html = driver.page_source
            league_soup = BeautifulSoup(league_html, 'html.parser')

            # find_all captura MÚLTIPLAS tabelas (Ex: MLS Leste e Oeste)
            standings_tables = league_soup.find_all('table', class_='stats_table')

            if not standings_tables:
                comments = league_soup.find_all(string=lambda text: isinstance(text, Comment))
                for comment in comments:
                    if 'class="stats_table"' in comment:
                        comment_soup = BeautifulSoup(comment, 'html.parser')
                        found_tables = comment_soup.find_all('table', class_='stats_table')
                        standings_tables.extend(found_tables)

            if not standings_tables:
                print("    [!] Nenhuma tabela de classificação encontrada para a liga.")
                continue

            for table in standings_tables:
                tbody = table.find('tbody')
                if not tbody:
                    continue

                for row in tbody.find_all('tr'):
                    squad_cell = row.find('td', {'data-stat': 'team'})
                    if squad_cell:
                        link_tag = squad_cell.find('a')
                        if link_tag:
                            team_name = link_tag.text.strip()
                            team_url = f"https://fbref.com{link_tag['href']}"

                            # Evita adicionar o mesmo time duas vezes
                            if not any(t['team'] == team_name for t in team_urls):
                                team_urls.append({"country": country, "team": team_name, "url": team_url})
                                print(f"        - {team_name}")

    except Exception as e:
        print(f"\n[!] Erro durante a execução: {e}")

    finally:
        print("\n[*] Encerrando o navegador...")
        driver.quit()

    if team_urls:
        # Mescla com as ligas já coletadas em execuções anteriores
        all_rows = merge_teams(load_existing_teams(), team_urls, target_countries)
        keys = ["country", "team", "url"]
        with open(TEAMS_CSV, 'w', newline='', encoding='utf-8') as output_file:
            dict_writer = csv.DictWriter(output_file, fieldnames=keys, extrasaction='ignore')
            dict_writer.writeheader()
            dict_writer.writerows(all_rows)
        print(f"[+] Salvo em: {TEAMS_CSV} ({len(all_rows)} clubes no total)")

    print(f"[+] Raspagem finalizada! {len(team_urls)} times mapeados nesta execução.")
    return team_urls


if __name__ == "__main__":
    fetch_leagues_and_teams()
