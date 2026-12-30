"""Alembic environment: reads DATABASE_URL, autogenerate support for models."""

from __future__ import annotations

import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# Make the installed ai_lab_control package importable when alembic runs
# from a source checkout (the container image installs it via pip). Resolve
# the fallback against this file, not the cwd — alembic can be invoked from
# any directory.
_DEFAULT_API_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "api")
)
sys.path.insert(0, os.environ.get("AI_LAB_CONTROL_API_DIR", _DEFAULT_API_DIR))

from ai_lab_control.config import DATABASE_URL  # noqa: E402
from ai_lab_control.models import Base  # noqa: E402

config = context.config
config.set_main_option("sqlalchemy.url", DATABASE_URL)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
