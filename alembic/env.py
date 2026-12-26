import os
import time
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool
from sqlalchemy.exc import OperationalError
from alembic import context
from dotenv import load_dotenv

load_dotenv()

# Importar Base y todos los modelos para que Alembic los detecte
from database import Base
import models  # noqa: F401

config = context.config

# Usar DATABASE_URL del .env
config.set_main_option("sqlalchemy.url", os.getenv("DATABASE_URL", ""))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def conectar(engine, intentos=10, espera=3):
    """La base de Railway se duerme sin uso y rechaza la conexion mientras
    despierta: sin reintentar, el despliegue fallaba (dic-2026)."""
    for i in range(1, intentos + 1):
        try:
            return engine.connect()
        except OperationalError:
            if i == intentos:
                raise
            print(f"Base no disponible, reintento {i} de {intentos - 1} en {espera} s", flush=True)
            time.sleep(espera)


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with conectar(connectable) as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
