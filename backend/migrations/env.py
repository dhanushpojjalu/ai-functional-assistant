from alembic import context

from app.config import Settings
from app.database import Base, create_database_engine


def configure(**kwargs):
    context.configure(
        target_metadata=Base.metadata,
        version_table="alembic_version_afa",
        version_table_schema="extensions",
        **kwargs,
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    configure(dialect_name="postgresql", literal_binds=True)
else:
    engine = create_database_engine(Settings())
    try:
        with engine.connect() as connection:
            configure(connection=connection)
    finally:
        engine.dispose()
