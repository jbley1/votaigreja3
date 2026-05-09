"""
Script de migração: adiciona a coluna num_winners na tabela elections.
Execute UMA VEZ na pasta raiz do projeto:

    python migrate_add_num_winners.py

Funciona com SQLite (padrão) e PostgreSQL/MySQL via DATABASE_URL.
"""

import os
import sys

# ── Detecta URL do banco ───────────────────────────────────────────────────────
db_url = os.environ.get("DATABASE_URL", "").strip()

if not db_url:
    # Tenta ler do .env
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line.startswith("DATABASE_URL"):
                    db_url = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break

# Fallback: SQLite local (mesmo caminho que o app.py usa por padrão)
if not db_url:
    db_path = os.path.join(os.path.dirname(__file__), "instance", "votaigreja.db")
    if not os.path.exists(db_path):
        # tenta na raiz
        db_path = os.path.join(os.path.dirname(__file__), "votaigreja.db")
    db_url = f"sqlite:///{db_path}"

print(f"[migração] Usando banco: {db_url}")

# ── Executa ALTER TABLE ────────────────────────────────────────────────────────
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
                "WHERE table_name='elections' AND column_name='num_winners'"
            ))
            cols = [row[0] for row in result]

        if "num_winners" in cols:
            print("[migração] Coluna 'num_winners' já existe. Nada a fazer.")
        else:
            conn.execute(sa.text(
                "ALTER TABLE elections ADD COLUMN num_winners INTEGER NOT NULL DEFAULT 1"
            ))
            conn.commit()
            print("[migração] Coluna 'num_winners' adicionada com sucesso!")

except Exception as e:
    print(f"[migração] ERRO: {e}", file=sys.stderr)
    sys.exit(1)
