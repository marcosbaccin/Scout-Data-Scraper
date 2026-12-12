"""
⚽ Scout Data Scraper & Analytics - Orquestrador Principal do Pipeline

Ponto de entrada único para gerenciamento do ciclo de vida dos dados:
- Status e telemetria dos dados coletados e tabelas no banco de dados.
- Reset e higienização completa para coletas do zero.
- Execução isolada ou em lote dos scrapers (SofaScore, FBref, Transfermarkt, WhoScored).
- Execução dos loaders ETL e resolução de identidades (Entity Matching).
- Inicialização do servidor FastAPI.

Uso:
    python main.py status
    python main.py reset --force
    python main.py scrape all
    python main.py scrape sofascore
    python main.py load all
    python main.py match
    python main.py run-all --reset
    python main.py api --port 8000
"""
import argparse
import os
import subprocess
import sys
import time
from typing import List, Optional

# Garante acesso aos módulos internos
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

from core.backup import BACKUP_DIR, backup_database, list_backups, restore_database
from core.leagues import ALL_LEAGUE_CODES, LEAGUES, resolve_leagues
from core.scrape_options import (
    ScrapeOptions,
    add_scrape_arguments,
    build_cli_args,
    options_from_namespace,
)
from core.reset import (
    get_pipeline_status,
    reset_all_collected_data,
    reset_database,
    reset_sofascore_data,
    reset_fbref_data,
    reset_transfermarkt_data,
    reset_whoscored_data,
    clean_locks_and_temps,
)
from core.seasons import audit_database_seasons, normalize_database_seasons
from core.settings import BASE_DIR, DB_PATH


# Cores ANSI para terminal
class Style:
    HEADER = '\033[95m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    WARNING = '\033[93m'
    FAIL = '\033[91m'
    BOLD = '\033[1m'
    DIM = '\033[2m'
    RESET = '\033[0m'


def print_banner():
    banner = f"""{Style.CYAN}{Style.BOLD}
================================================================================
           SCOUT DATA SCRAPER & ANALYTICS - PIPELINE ORCHESTRATOR           
================================================================================{Style.RESET}"""
    print(banner)


def format_duration(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h}h {m:02d}m {s:02d}s"
    elif m > 0:
        return f"{m}m {s:02d}s"
    return f"{seconds:.1f}s"


class PipelineOrchestrator:
    def __init__(self):
        self.py_exec = sys.executable

    def run_step(self, script_rel_path: str, args: Optional[List[str]] = None, title: str = "") -> bool:
        """Executa um script Python em subprocesso isolado, garantindo liberação de memória e drivers."""
        script_path = os.path.join(BASE_DIR, script_rel_path)
        if not os.path.exists(script_path):
            print(f"{Style.FAIL}[!] Script não encontrado: {script_path}{Style.RESET}")
            return False

        cmd = [self.py_exec, script_path] + (args or [])
        display_title = title or f"Executando {script_rel_path}"

        print(f"\n{Style.BOLD}{Style.BLUE}>>> [ETAPA] {display_title}{Style.RESET}")
        print(f"{Style.DIM}    Comando: {' '.join(cmd)}{Style.RESET}\n")

        start_time = time.time()
        try:
            # Garante UTF-8 nos subprocessos no Windows (evita UnicodeEncodeError em cp1252)
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            # Executa com streaming direto para stdout
            result = subprocess.run(cmd, cwd=BASE_DIR, env=env, check=False)
            elapsed = time.time() - start_time

            if result.returncode == 0:
                print(f"\n{Style.GREEN}[✓] Concluído com sucesso em {format_duration(elapsed)}{Style.RESET}")
                return True
            else:
                print(f"\n{Style.FAIL}[✗] Falha na etapa (Exit Code {result.returncode}) após {format_duration(elapsed)}{Style.RESET}")
                return False
        except Exception as e:
            elapsed = time.time() - start_time
            print(f"\n{Style.FAIL}[!] Erro de execução ({format_duration(elapsed)}): {e}{Style.RESET}")
            return False

    # -------------------------------------------------------------------------
    # COMANDOS DE STATUS E DASHBOARD
    # -------------------------------------------------------------------------
    def show_status(self):
        print_banner()
        print(f"\n{Style.BOLD}📊 STATUS DO ECOSSISTEMA DE DADOS:{Style.RESET}\n")
        st = get_pipeline_status()

        # 1. Banco de Dados
        db = st["database"]
        if db["exists"]:
            print(f"  {Style.GREEN}● Banco de Dados:{Style.RESET} scout.db ({db['size_formatted']})")
            print("    Tabelas no SQLite:")
            for t_name, count in db["tables"].items():
                print(f"      - {t_name:<30}: {Style.BOLD}{count:>7}{Style.RESET} registros")
        else:
            print(f"  {Style.WARNING}○ Banco de Dados: scout.db NÃO CRIADO{Style.RESET}")

        # 2. Scrapers
        print(f"\n  {Style.BOLD}● Armazenamento dos Scrapers (Dumps Brutos e Checkpoints):{Style.RESET}")
        for s_name, data in st["scrapers"].items():
            print(f"    - {s_name.upper():<14}: {Style.CYAN}{data['total_size_formatted']:>9}{Style.RESET} ({data['file_count']} arquivos)")
            if data["key_files"]:
                files_str = ", ".join(data["key_files"][:4])
                if len(data["key_files"]) > 4:
                    files_str += f" (+{len(data['key_files'])-4} arquivos)"
                print(f"      {Style.DIM}Arquivos: {files_str}{Style.RESET}")

        print(f"\n{Style.DIM}Dica: Para resetar os dados e recomeçar do zero, use: python main.py reset --force{Style.RESET}\n")

    # -------------------------------------------------------------------------
    # BACKUPS, LIGAS E PADRONIZAÇÃO DE TEMPORADAS
    # -------------------------------------------------------------------------
    def _auto_backup(self, tag: str, skip: bool = False) -> Optional[str]:
        if skip:
            return None
        return backup_database(tag=tag, db_path=DB_PATH, backup_dir=BACKUP_DIR, verbose=True)

    def create_backup(self, tag: str = "manual"):
        print_banner()
        backup_database(tag=tag, db_path=DB_PATH, backup_dir=BACKUP_DIR, verbose=True)

    def show_backups(self):
        print_banner()
        items = list_backups(BACKUP_DIR)
        print(f"\n{Style.BOLD}💾 BACKUPS DISPONÍVEIS ({BACKUP_DIR}):{Style.RESET}\n")
        if not items:
            print("  Nenhum backup encontrado ainda. Use `python main.py backup` para criar um.")
            return
        for idx, item in enumerate(items, 1):
            ts = item["modified_at"].strftime("%Y-%m-%d %H:%M:%S")
            print(f"  {idx:>2}. {item['filename']:<46} {item['size_formatted']:>9}   ({ts})")
        print()

    def restore_db(self, backup_file: str, force: bool = False):
        print_banner()
        candidate = backup_file if os.path.isabs(backup_file) or os.path.exists(backup_file) else os.path.join(BACKUP_DIR, backup_file)
        if not os.path.isfile(candidate):
            print(f"{Style.FAIL}[!] Backup não encontrado: {candidate}{Style.RESET}")
            return
        if not force:
            confirm = input(f"Restaurar '{DB_PATH}' a partir de '{os.path.basename(candidate)}'? [s/N]: ").strip().lower()
            if confirm not in ("s", "sim", "y", "yes"):
                print(f"{Style.BLUE}[*] Restauração cancelada.{Style.RESET}")
                return
        restore_database(candidate, db_path=DB_PATH, backup_dir=BACKUP_DIR, verbose=True)

    def show_leagues(self):
        print_banner()
        print(f"\n{Style.BOLD}🌍 LIGAS MONITORADAS ({len(ALL_LEAGUE_CODES)} ligas):{Style.RESET}\n")
        for code in ALL_LEAGUE_CODES:
            info = LEAGUES[code]
            print(f"  - {Style.CYAN}{code}{Style.RESET} : {info['name']:<22} ({info['country_pt']})")
        print()

    def normalize_seasons(self, dry_run: bool = False, skip_backup: bool = False):
        print_banner()
        if not os.path.exists(DB_PATH):
            print(f"{Style.WARNING}[!] Banco '{DB_PATH}' não encontrado.{Style.RESET}")
            return
        report = audit_database_seasons(DB_PATH)
        total_non_canon = sum(v["non_canonical_rows"] for v in report.values())
        print(f"\n{Style.BOLD}🗓️ AUDITORIA DE PADRONIZAÇÃO DE TEMPORADAS (formato canônico: YY/YY ou YYYY):{Style.RESET}\n")
        for table, info in report.items():
            nc = info["non_canonical_rows"]
            color = Style.GREEN if nc == 0 else Style.WARNING
            print(f"  - {table:<30}: {info['total_rows']:>6} linhas | {color}{nc} fora do padrão{Style.RESET}")
            for sample in info["non_canonical_samples"][:5]:
                print(f"      ex.: '{sample['raw']}' -> '{sample['canonical']}' ({sample['count']} linhas)")
            if len(info["non_canonical_samples"]) > 5:
                print(f"      ... (+{len(info['non_canonical_samples']) - 5} variações)")

        if total_non_canon == 0:
            print(f"\n{Style.GREEN}[✓] Todas as temporadas no scout.db já estão no formato canônico!{Style.RESET}\n")
            return

        if dry_run:
            print(f"\n{Style.BLUE}[*] Modo --dry-run: nenhuma alteração gravada ({total_non_canon} linhas seriam padronizadas).{Style.RESET}\n")
            return

        self._auto_backup("pre-normalize-seasons", skip=skip_backup)
        res = normalize_database_seasons(DB_PATH, dry_run=False)
        print(f"\n{Style.GREEN}[✓] Padronização concluída no scout.db:{Style.RESET}")
        for table, counts in res.items():
            if counts["updated"] or counts["deduped"]:
                print(f"  - {table:<30}: {counts['updated']} atualizadas, {counts['deduped']} duplicatas removidas")
        print()

    # -------------------------------------------------------------------------
    # COMANDOS DE HIGIENIZAÇÃO (RESET)
    # -------------------------------------------------------------------------
    def reset(self, force: bool = False, db_only: bool = False, scrapers_only: bool = False, skip_backup: bool = False):
        print_banner()
        if not force:
            print(f"{Style.WARNING}{Style.BOLD}ATENÇÃO:{Style.RESET} Esta ação irá apagar dados locais coletados.")
            confirm = input("Deseja realmente continuar? [s/N]: ").strip().lower()
            if confirm not in ['s', 'sim', 'y', 'yes']:
                print(f"{Style.BLUE}[*] Operação de reset cancelada pelo usuário.{Style.RESET}")
                return

        if not scrapers_only:
            self._auto_backup("pre-reset", skip=skip_backup)

        if db_only:
            reset_database()
        elif scrapers_only:
            reset_sofascore_data()
            reset_fbref_data()
            reset_transfermarkt_data()
            reset_whoscored_data()
            clean_locks_and_temps()
        else:
            reset_all_collected_data(reset_db=True)

    # -------------------------------------------------------------------------
    # SCRAPING POR FONTE
    # -------------------------------------------------------------------------
    def scrape_sofascore(self, options: Optional[ScrapeOptions] = None) -> bool:
        opts = options or ScrapeOptions()
        cli_args = build_cli_args(opts)
        print(f"\n{Style.HEADER}{Style.BOLD}=== INICIANDO COLETA: SOFASCORE (FONTE PRIMÁRIA) ==={Style.RESET}")
        print(f"{Style.CYAN}    {opts.describe()}{Style.RESET}")
        steps = [
            ("scrapers/sofascore/team_spider.py", "SofaScore: Mapeamento de Clubes"),
            ("scrapers/sofascore/player_spider.py", "SofaScore: Extração de Elencos nos Clubes"),
            ("scrapers/sofascore/stats_spider.py", "SofaScore: Extração de Estatísticas e Características"),
        ]
        for script, title in steps:
            if not self.run_step(script, args=cli_args, title=title):
                return False
        return True

    def scrape_fbref(self, options: Optional[ScrapeOptions] = None) -> bool:
        opts = options or ScrapeOptions()
        cli_args = build_cli_args(opts)
        print(f"\n{Style.HEADER}{Style.BOLD}=== INICIANDO COLETA: FBREF (MÉTRICAS EXCLUSIVAS) ==={Style.RESET}")
        print(f"{Style.CYAN}    {opts.describe()}{Style.RESET}")
        steps = [
            ("scrapers/fbref/league_spider.py", "FBref: Mapeamento de Ligas e Clubes"),
            ("scrapers/fbref/player_spider.py", "FBref: Extração de Jogadores e Tabelas Exclusivas"),
        ]
        for script, title in steps:
            if not self.run_step(script, args=cli_args, title=title):
                return False
        return True

    def scrape_transfermarkt(self, options: Optional[ScrapeOptions] = None) -> bool:
        opts = options or ScrapeOptions()
        cli_args = build_cli_args(opts)
        print(f"\n{Style.HEADER}{Style.BOLD}=== INICIANDO COLETA: TRANSFERMARKT (VALOR DE MERCADO & NACIONALIDADE) ==={Style.RESET}")
        print(f"{Style.CYAN}    {opts.describe()}{Style.RESET}")
        steps = [
            ("scrapers/transfermarkt/teams_spider.py", "Transfermarkt: Mapeamento de Clubes"),
            ("scrapers/transfermarkt/players_spider.py", "Transfermarkt: Extração de Elencos & Valuation"),
        ]
        for script, title in steps:
            if not self.run_step(script, args=cli_args, title=title):
                return False
        return True

    def scrape_whoscored(self, options: Optional[ScrapeOptions] = None) -> bool:
        opts = options or ScrapeOptions()
        cli_args = build_cli_args(opts)
        print(f"\n{Style.HEADER}{Style.BOLD}=== INICIANDO COLETA: WHOSCORED (ESTILOS & CARACTERÍSTICAS TÁTICAS) ==={Style.RESET}")
        print(f"{Style.CYAN}    {opts.describe()}{Style.RESET}")
        steps = [
            ("scrapers/whoscored/teams_spider.py", "WhoScored: Mapeamento de Clubes"),
            ("scrapers/whoscored/club_and_players_spider.py", "WhoScored: Características dos Clubes & Elencos"),
            ("scrapers/whoscored/player_details_spider.py", "WhoScored: Perfis Detalhados, Características & Histórico Opção 2"),
        ]
        for script, title in steps:
            if not self.run_step(script, args=cli_args, title=title):
                return False
        return True

    def scrape_all(self, options: Optional[ScrapeOptions] = None) -> bool:
        opts = options or ScrapeOptions()
        print_banner()
        print(f"{Style.BOLD}Iniciando Scraping Global das 4 Fontes de Dados...{Style.RESET}")
        print(f"{Style.CYAN}  {opts.describe()}{Style.RESET}")
        start = time.time()
        ok = (
            self.scrape_sofascore(options=opts) and
            self.scrape_fbref(options=opts) and
            self.scrape_transfermarkt(options=opts) and
            self.scrape_whoscored(options=opts)
        )
        elapsed = time.time() - start
        if ok:
            print(f"\n{Style.GREEN}{Style.BOLD}[✓] Coleta Global Finalizada com Sucesso em {format_duration(elapsed)}!{Style.RESET}")
        else:
            print(f"\n{Style.FAIL}{Style.BOLD}[✗] Coleta Global interrompida devido a falha em etapa.{Style.RESET}")
        return ok

    # -------------------------------------------------------------------------
    # CARGA NO BANCO DE DADOS (LOADERS)
    # -------------------------------------------------------------------------
    def load_source(
        self,
        source: str,
        skip_backup: bool = False,
        leagues: Optional[Sequence[str]] = None,
    ) -> bool:
        loaders = {
            "sofascore": ("load_sofascore.py", "Carga ETL: SofaScore -> scout.db"),
            "fbref": ("load_fbref.py", "Carga ETL: FBref -> scout.db"),
            "transfermarkt": ("load_transfermarkt.py", "Carga ETL: Transfermarkt -> scout.db"),
            "whoscored": ("load_whoscored.py", "Carga ETL: WhoScored -> scout.db"),
        }
        if source not in loaders:
            print(f"{Style.FAIL}[!] Fonte de carga inválida: {source}{Style.RESET}")
            return False

        self._auto_backup(f"pre-load-{source}", skip=skip_backup)
        script, title = loaders[source]
        extra_args = None
        if leagues is not None:
            league_val = "all" if set(leagues) == set(ALL_LEAGUE_CODES) else ",".join(leagues)
            extra_args = ["--league", league_val]
        return self.run_step(script, args=extra_args, title=title)

    def load_all(
        self,
        skip_backup: bool = False,
        leagues: Optional[Sequence[str]] = None,
    ) -> bool:
        print_banner()
        print(f"{Style.BOLD}Iniciando Carga ETL das 4 Fontes no Banco de Dados...{Style.RESET}")
        self._auto_backup("pre-load-all", skip=skip_backup)
        for src in ["sofascore", "fbref", "transfermarkt", "whoscored"]:
            if not self.load_source(src, skip_backup=True, leagues=leagues):
                return False
        print(f"\n{Style.GREEN}{Style.BOLD}[✓] Todas as 4 fontes foram carregadas com sucesso no scout.db!{Style.RESET}")
        return True

    # -------------------------------------------------------------------------
    # RESOLUÇÃO DE IDENTIDADES (MATCHING)
    # -------------------------------------------------------------------------
    def match(self, skip_backup: bool = False) -> bool:
        print_banner()
        print(f"{Style.BOLD}Iniciando Algoritmo de Reconciliação e Resolução de Entidades...{Style.RESET}")
        self._auto_backup("pre-match", skip=skip_backup)
        return self.run_step("match_ids.py", title="Resolução de Identidades (player_mapping)")

    # -------------------------------------------------------------------------
    # PIPELINE END-TO-END (RUN ALL)
    # -------------------------------------------------------------------------
    def run_all(
        self,
        reset_first: bool = False,
        force: bool = False,
        skip_backup: bool = False,
        options: Optional[ScrapeOptions] = None,
    ) -> bool:
        opts = options or ScrapeOptions()
        print_banner()
        print(f"{Style.BOLD}🚀 EXECUTANDO PIPELINE END-TO-END COMPLETO{Style.RESET}")
        print(f"{Style.CYAN}   {opts.describe()}{Style.RESET}\n")

        if reset_first and not opts.all_leagues:
            print(
                f"{Style.WARNING}[!] ATENÇÃO: `--reset` apaga TODAS as ligas e o scout.db inteiro.\n"
                f"    Para atualizar apenas {', '.join(opts.leagues)} sem perder as outras ligas,\n"
                f"    use `--refresh` SEM `--reset`.{Style.RESET}"
            )
            if not force:
                confirm = input("Deseja prosseguir com o reset total mesmo assim? [s/N]: ").strip().lower()
                if confirm not in ("s", "sim", "y", "yes"):
                    print(f"{Style.BLUE}[*] Execução cancelada pelo usuário.{Style.RESET}")
                    return False

        # Backup único de segurança no início da execução do pipeline
        self._auto_backup("pre-run-all", skip=skip_backup)

        if reset_first:
            self.reset(force=force, skip_backup=True)

        # 1. Scraping das 4 fontes
        if not self.scrape_all(options=opts):
            return False

        # 2. Carga no banco (incremental pelas ligas selecionadas)
        if not self.load_all(skip_backup=True, leagues=opts.leagues):
            return False

        # 3. Cruzamento
        if not self.match(skip_backup=True):
            return False

        # 4. Status final
        self.show_status()
        print(f"\n{Style.GREEN}{Style.BOLD}✨ PIPELINE EXECUTADO COM SUCESSO DE PONTA A PONTA! ✨{Style.RESET}\n")
        return True

    # -------------------------------------------------------------------------
    # SERVIDOR FASTAPI & DASHBOARD WEB
    # -------------------------------------------------------------------------
    def start_api(self, host: str = "127.0.0.1", port: int = 8000, reload: bool = True, open_browser: bool = False):
        import threading
        import webbrowser

        print_banner()
        print(f"{Style.BOLD}Iniciando Plataforma de Inteligência e Scouting...{Style.RESET}")
        print(f"  {Style.GREEN}● Dashboard Visual:{Style.RESET} http://{host}:{port}/dashboard")
        print(f"  {Style.CYAN}● Documentação API:{Style.RESET} http://{host}:{port}/docs\n")

        if open_browser:
            def _open():
                time.sleep(1.8)
                webbrowser.open(f"http://{host}:{port}/dashboard")
            threading.Thread(target=_open, daemon=True).start()

        cmd = [self.py_exec, "-m", "uvicorn", "api.main:app", "--host", host, "--port", str(port)]
        if reload:
            cmd.append("--reload")
        try:
            subprocess.run(cmd, cwd=BASE_DIR)
        except KeyboardInterrupt:
            print(f"\n{Style.BLUE}[*] Servidor encerrado pelo usuário.{Style.RESET}")


def main():
    parser = argparse.ArgumentParser(
        description="Scout Data Scraper & Analytics - Pipeline Orchestrator",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", help="Comando a ser executado")

    # status
    subparsers.add_parser("status", help="Exibe o status do banco de dados e arquivos locais de coleta")

    # reset
    parser_reset = subparsers.add_parser("reset", help="Limpa coletas e/ou reinicializa o banco de dados")
    parser_reset.add_argument("--force", action="store_true", help="Não solicita confirmação interativa")
    parser_reset.add_argument("--db-only", action="store_true", help="Limpa apenas o banco de dados scout.db")
    parser_reset.add_argument("--scrapers-only", action="store_true", help="Limpa apenas os arquivos dos scrapers")
    parser_reset.add_argument("--no-backup", action="store_true", help="Ignora o backup automático prévio do scout.db")

    # backup / backups / restore
    parser_backup = subparsers.add_parser("backup", help="Cria um backup consistente do scout.db em backups/")
    parser_backup.add_argument("--tag", default="manual", help="Rótulo descritivo no nome do backup")

    subparsers.add_parser("backups", help="Lista os backups disponíveis em backups/")

    parser_restore = subparsers.add_parser("restore", help="Restaura o scout.db a partir de um backup")
    parser_restore.add_argument("file", help="Nome do arquivo em backups/ ou caminho completo do backup")
    parser_restore.add_argument("--force", action="store_true", help="Restaura sem solicitar confirmação")

    # leagues
    subparsers.add_parser("leagues", help="Lista as 11 ligas monitoradas e seus códigos canônicos")

    # normalize-seasons
    parser_norm = subparsers.add_parser("normalize-seasons", help="Audita e padroniza o formato de temporada no scout.db")
    parser_norm.add_argument("--dry-run", action="store_true", help="Apenas exibe a auditoria sem alterar o banco")
    parser_norm.add_argument("--no-backup", action="store_true", help="Ignora o backup automático prévio")

    # scrape
    parser_scrape = subparsers.add_parser("scrape", help="Executa a coleta de dados de uma ou todas as fontes")
    parser_scrape.add_argument(
        "source",
        choices=["all", "sofascore", "fbref", "transfermarkt", "whoscored"],
        help="Fonte alvo a ser coletada"
    )
    add_scrape_arguments(parser_scrape)

    # load
    parser_load = subparsers.add_parser("load", help="Carrega os dados coletados no banco de dados scout.db")
    parser_load.add_argument(
        "source",
        choices=["all", "sofascore", "fbref", "transfermarkt", "whoscored"],
        help="Fonte de dados para carga no banco"
    )
    parser_load.add_argument(
        "--league",
        default="all",
        help="Liga(s) a carregar separadas por vírgula (ex.: ING,ESP). Padrão: all.",
    )
    parser_load.add_argument("--no-backup", action="store_true", help="Ignora o backup automático prévio")

    # match
    parser_match = subparsers.add_parser("match", help="Executa o algoritmo de resolução e cruzamento de identidades")
    parser_match.add_argument("--no-backup", action="store_true", help="Ignora o backup automático prévio")

    # run-all
    parser_run_all = subparsers.add_parser("run-all", help="Executa todo o pipeline de ponta a ponta")
    parser_run_all.add_argument("--reset", action="store_true", help="Executa a limpeza prévia antes da coleta")
    parser_run_all.add_argument("--force", action="store_true", help="Força a execução sem confirmações interativas")
    parser_run_all.add_argument("--no-backup", action="store_true", help="Ignora o backup automático prévio")
    add_scrape_arguments(parser_run_all)

    # api
    parser_api = subparsers.add_parser("api", help="Inicia o servidor FastAPI local")
    parser_api.add_argument("--host", default="127.0.0.1", help="Host para bind (padrão: 127.0.0.1)")
    parser_api.add_argument("--port", type=int, default=8000, help="Porta HTTP (padrão: 8000)")
    parser_api.add_argument("--no-reload", action="store_true", help="Desativa hot reload automático")

    # dashboard
    parser_dash = subparsers.add_parser("dashboard", help="Inicia o servidor e abre o Dashboard no navegador")
    parser_dash.add_argument("--host", default="127.0.0.1", help="Host para bind (padrão: 127.0.0.1)")
    parser_dash.add_argument("--port", type=int, default=8000, help="Porta HTTP (padrão: 8000)")
    parser_dash.add_argument("--no-reload", action="store_true", help="Desativa hot reload automático")

    args = parser.parse_args()
    orchestrator = PipelineOrchestrator()

    scrape_opts = None
    load_leagues = None
    if args.command in ("scrape", "run-all"):
        try:
            scrape_opts = options_from_namespace(args)
        except ValueError as exc:
            print(f"{Style.FAIL}[!] Erro nos parâmetros de coleta: {exc}{Style.RESET}")
            sys.exit(2)
    elif args.command == "load":
        try:
            load_leagues = resolve_leagues(args.league)
        except ValueError as exc:
            print(f"{Style.FAIL}[!] Erro no parâmetro --league: {exc}{Style.RESET}")
            sys.exit(2)

    if not args.command or args.command == "status":
        orchestrator.show_status()
    elif args.command == "backup":
        orchestrator.create_backup(tag=args.tag)
    elif args.command == "backups":
        orchestrator.show_backups()
    elif args.command == "restore":
        orchestrator.restore_db(args.file, force=args.force)
    elif args.command == "leagues":
        orchestrator.show_leagues()
    elif args.command == "normalize-seasons":
        orchestrator.normalize_seasons(dry_run=args.dry_run, skip_backup=args.no_backup)
    elif args.command == "reset":
        orchestrator.reset(force=args.force, db_only=args.db_only, scrapers_only=args.scrapers_only, skip_backup=args.no_backup)
    elif args.command == "scrape":
        if args.source == "all":
            orchestrator.scrape_all(options=scrape_opts)
        elif args.source == "sofascore":
            orchestrator.scrape_sofascore(options=scrape_opts)
        elif args.source == "fbref":
            orchestrator.scrape_fbref(options=scrape_opts)
        elif args.source == "transfermarkt":
            orchestrator.scrape_transfermarkt(options=scrape_opts)
        elif args.source == "whoscored":
            orchestrator.scrape_whoscored(options=scrape_opts)
    elif args.command == "load":
        if args.source == "all":
            orchestrator.load_all(skip_backup=args.no_backup, leagues=load_leagues)
        else:
            orchestrator.load_source(args.source, skip_backup=args.no_backup, leagues=load_leagues)
    elif args.command == "match":
        orchestrator.match(skip_backup=args.no_backup)
    elif args.command == "run-all":
        orchestrator.run_all(reset_first=args.reset, force=args.force, skip_backup=args.no_backup, options=scrape_opts)
    elif args.command == "api":
        orchestrator.start_api(host=args.host, port=args.port, reload=not args.no_reload)
    elif args.command == "dashboard":
        orchestrator.start_api(host=args.host, port=args.port, reload=not args.no_reload, open_browser=True)


if __name__ == "__main__":
    main()
