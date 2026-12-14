"""Migration for worker_status table.

This migration adds the worker_status table for 24/7 background worker lifecycle management.
"""

import logging
from sqlalchemy import text, inspect
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


def _get_table_names(engine: Engine) -> set[str]:
    """Get all table names in the database."""
    inspector = inspect(engine)
    return set(inspector.get_table_names())


def _get_column_names(engine: Engine, table_name: str) -> set[str]:
    """Get column names for a table."""
    inspector = inspect(engine)
    columns = inspector.get_columns(table_name)
    return {col['name'] for col in columns}


def upgrade_worker_table(engine: Engine) -> bool:
    """Apply the worker_status table migration.

    This creates the worker_status table if it doesn't exist.
    It is idempotent - safe to run multiple times.

    Args:
        engine: SQLAlchemy engine connected to target database

    Returns:
        True if table was created, False if it already existed
    """
    table_names = _get_table_names(engine)
    if "worker_status" in table_names:
        logger.info("worker_status table already exists, checking for new columns")
        existing_columns = _get_column_names(engine, "worker_status")
        missing_columns = []

        if "desired_status" not in existing_columns:
            missing_columns.append("desired_status")
        if "fencing_token" not in existing_columns:
            missing_columns.append("fencing_token")
        if "lease_expiry" not in existing_columns:
            missing_columns.append("lease_expiry")

        if missing_columns:
            logger.info(f"Adding missing columns: {missing_columns}")
            with engine.begin() as conn:
                dialect = engine.dialect.name
                if dialect == "postgresql":
                    for col in missing_columns:
                        if col == "desired_status":
                            conn.execute(text("ALTER TABLE worker_status ADD COLUMN desired_status VARCHAR(20) DEFAULT 'STOPPED' NOT NULL"))
                        elif col == "fencing_token":
                            conn.execute(text("ALTER TABLE worker_status ADD COLUMN fencing_token BIGINT DEFAULT 0 NOT NULL"))
                        elif col == "lease_expiry":
                            conn.execute(text("ALTER TABLE worker_status ADD COLUMN lease_expiry TIMESTAMP WITH TIMEZONE"))
                elif dialect == "sqlite":
                    for col in missing_columns:
                        if col == "desired_status":
                            conn.execute(text("ALTER TABLE worker_status ADD COLUMN desired_status TEXT DEFAULT 'STOPPED' NOT NULL"))
                        elif col == "fencing_token":
                            conn.execute(text("ALTER TABLE worker_status ADD COLUMN fencing_token INTEGER DEFAULT 0 NOT NULL"))
                        elif col == "lease_expiry":
                            conn.execute(text("ALTER TABLE worker_status ADD COLUMN lease_expiry TIMESTAMP"))
            logger.info(f"Added missing columns: {missing_columns}")
        else:
            logger.info("worker_status table already has all required columns")
        return False

    with engine.begin() as conn:
        dialect = engine.dialect.name

        if dialect == "postgresql":
            conn.execute(text("""
                CREATE TABLE worker_status (
                    id SERIAL PRIMARY KEY,
                    instance_id VARCHAR(36) UNIQUE NOT NULL,
                    status VARCHAR(20) DEFAULT 'STOPPED' NOT NULL,
                    desired_status VARCHAR(20) DEFAULT 'STOPPED' NOT NULL,
                    fencing_token BIGINT DEFAULT 0 NOT NULL,
                    heartbeat_at TIMESTAMP WITH TIMEZONE NOT NULL,
                    lease_expiry TIMESTAMP WITH TIMEZONE,
                    last_processing_at TIMESTAMP WITH TIMEZONE,
                    started_at TIMESTAMP WITH TIMEZONE,
                    stopped_at TIMESTAMP WITH TIMEZONE,
                    error_message VARCHAR(500),
                    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    created_at TIMESTAMP WITH TIMEZONE DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIMEZONE DEFAULT NOW()
                )
            """))
            conn.execute(text("CREATE INDEX idx_worker_status_instance_id ON worker_status(instance_id)"))
            conn.execute(text("CREATE INDEX idx_worker_status_heartbeat ON worker_status(heartbeat_at)"))
            conn.execute(text("CREATE INDEX idx_worker_status_user ON worker_status(user_id)"))

        elif dialect == "sqlite":
            conn.execute(text("""
                CREATE TABLE worker_status (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    instance_id TEXT UNIQUE NOT NULL,
                    status TEXT DEFAULT 'STOPPED' NOT NULL,
                    desired_status TEXT DEFAULT 'STOPPED' NOT NULL,
                    fencing_token INTEGER DEFAULT 0 NOT NULL,
                    heartbeat_at TIMESTAMP NOT NULL,
                    lease_expiry TIMESTAMP,
                    last_processing_at TIMESTAMP,
                    started_at TIMESTAMP,
                    stopped_at TIMESTAMP,
                    error_message TEXT,
                    user_id INTEGER,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """))
            conn.execute(text("CREATE INDEX idx_worker_status_instance_id ON worker_status(instance_id)"))
            conn.execute(text("CREATE INDEX idx_worker_status_heartbeat ON worker_status(heartbeat_at)"))
        else:
            logger.warning(f"Unknown dialect: {dialect}, using SQLAlchemy metadata")
            return False

    logger.info("worker_status table created successfully")
    return True


def downgrade_worker_table(engine: Engine) -> bool:
    """Remove the worker_status table."""
    table_names = _get_table_names(engine)
    if "worker_status" not in table_names:
        logger.info("worker_status table does not exist, skipping downgrade")
        return False

    with engine.begin() as conn:
        dialect = engine.dialect.name

        if dialect == "postgresql":
            conn.execute(text("DROP INDEX IF EXISTS idx_worker_status_instance_id"))
            conn.execute(text("DROP INDEX IF EXISTS idx_worker_status_heartbeat"))
            conn.execute(text("DROP INDEX IF EXISTS idx_worker_status_user"))
            conn.execute(text("DROP TABLE IF EXISTS worker_status"))
        elif dialect == "sqlite":
            conn.execute(text("DROP INDEX IF EXISTS idx_worker_status_instance_id"))
            conn.execute(text("DROP INDEX IF EXISTS idx_worker_status_heartbeat"))
            conn.execute(text("DROP TABLE IF EXISTS worker_status"))
        else:
            logger.warning(f"Unknown dialect: {dialect}")
            return False

    logger.info("worker_status table dropped successfully")
    return True


def is_worker_table_exists(engine: Engine) -> bool:
    """Check if the worker_status table exists."""
    return "worker_status" in _get_table_names(engine)
