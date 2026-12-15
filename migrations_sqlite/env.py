import os

from alembic import context
from sqlalchemy import engine_from_config, pool


config = context.config


def database_url() -> str:
    url = os.environ.get("SQLITE_DATABASE_URL")
    if not url or not url.startswith("sqlite:"):
        raise RuntimeError(
            "Set SQLITE_DATABASE_URL to an explicit disposable or local SQLite database."
        )
    return url


def run_migrations_offline() -> None:
    url = database_url()
    context.configure(
        url=url,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    config.set_main_option("sqlalchemy.url", database_url().replace("%", "%%"))
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
