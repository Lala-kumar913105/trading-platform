"""Database migrations for the trading platform.

This module provides migration utilities for the worker_status table.
The migration pattern follows SQLAlchemy's metadata-based approach.

For production deployments with PostgreSQL, consider using Alembic for:
- Full migration history
- Automated dependency tracking
- Rollbacks
- Multiple database backends

Usage:
    # Command-line:
    python -m app.migrations.cli upgrade     # Create worker_status table
    python -m app.migrations.cli downgrade   # Drop worker_status table
    python -m app.migrations.cli status      # Check if table exists

    # Programmatic:
    from app.migrations.worker import upgrade_worker_table, downgrade_worker_table

    # For production PostgreSQL migration:
    upgrade_worker_table(postgres_engine)

    # For rollback:
    downgrade_worker_table(postgres_engine)
"""
