"""
Script de migração: garante que results_public está presente e com valor False
para todas as eleições existentes (corrigi padrão: votos ocultos por padrão).

Execute UMA VEZ na pasta raiz do projeto:
    python migrate_fix_results_public.py
"""

import os
import sys

db_url = os.environ.get("DATABASE_URL", "").strip()

if not db_url:
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line.startswith("DATABASE_URL"):
                    db_url = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break

if not db_url:
    db_path = os.path.join(os.path.dirname(__file__), "instance", "votaigreja.db")
    if not os.path.exists(db_path):
        db_path = os.path.join(os.path.dirname(__file__), "votaigreja.db")
    db_url = f"sqlite:///{db_path}"

print(f"[migração] Usando banco: {db_url}")

try:
    import sqlalchemy as sa

    engine = sa.create_engine(db_url)

    with engine.connect() as conn:
        # Verifica se a coluna já existe
        if engine.dialect.name == "sqlite":
            result = conn.execute(sa.text("PRAGMA table_info(elections)"))
            cols = [row[1] for row in result]
        else:
            result = conn.execute(sa.text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name='elections' AND column_name='results_public'"
            ))
            cols = [row[0] for row in result]

        if "results_public" not in cols:
            conn.execute(sa.text(
                "ALTER TABLE elections ADD COLUMN results_public BOOLEAN NOT NULL DEFAULT 0"
            ))
            conn.commit()
            print("[migração] Coluna 'results_public' adicionada (padrão 0=False).")
        else:
            # Coluna existe — garante que registros antigos com NULL viram False
            updated = conn.execute(sa.text(
                "UPDATE elections SET results_public = 0 WHERE results_public IS NULL"
            ))
            conn.commit()
            print(f"[migração] Coluna 'results_public' já existe. "
                  f"{updated.rowcount} linha(s) corrigida(s) de NULL para False.")

except Exception as e:
    print(f"[migração] ERRO: {e}", file=sys.stderr)
    sys.exit(1)
