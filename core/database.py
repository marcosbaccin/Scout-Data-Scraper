"""Engine, sessão e inicialização do banco único `scout.db`."""
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from core.models import Base
from core.settings import DB_URL
from core.views import VIEWS

engine = create_engine(DB_URL)


@event.listens_for(engine, "connect")
def _enable_sqlite_fk(dbapi_connection, _):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


SessionLocal = sessionmaker(bind=engine)


def init_db(target_engine=None):
    """Cria as tabelas (se não existirem), migra colunas novas e recria as views derivadas."""
    eng = target_engine or engine
    Base.metadata.create_all(eng)
    with eng.begin() as conn:
        for table in Base.metadata.sorted_tables:
            existing = {
                row[1]
                for row in conn.execute(text(f"PRAGMA table_info({table.name})")).fetchall()
            }
            if not existing:
                continue
            for col in table.columns:
                if col.name not in existing:
                    col_type = col.type.compile(dialect=eng.dialect)
                    conn.execute(text(f"ALTER TABLE {table.name} ADD COLUMN {col.name} {col_type}"))
        for name, select_sql in VIEWS.items():
            conn.execute(text(f"DROP VIEW IF EXISTS {name}"))
            conn.execute(text(f"CREATE VIEW {name} AS {select_sql}"))


def get_session():
    init_db()
    return SessionLocal()
