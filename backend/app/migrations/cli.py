"""Database migration CLI for the trading platform.

This module provides a command-line interface for running database migrations.

Usage:
    python -m app.migrations.cli upgrade   # Create worker_status table
    python -m app.migrations.cli downgrade   # Drop worker_status table
    python -m app.migrations.cli status      # Check if worker_status exists
"""

import argparse
import logging
import sys
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.migrations.worker import upgrade_worker_table, downgrade_worker_table, is_worker_table_exists

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def get_engine():
    """Get database engine from settings."""
    database_url = settings.database_url
    if database_url.startswith("postgres://"):
        database_url = database_url.replace("postgres://", "postgresql://", 1)
    return create_engine(database_url)


def cmd_upgrade():
    """Run upgrade migration."""
    logger.info("Running worker_status table upgrade...")
    try:
        engine = get_engine()
        result = upgrade_worker_table(engine)
        if result:
            logger.info("SUCCESS: worker_status table created")
            return 0
        else:
            logger.info("SUCCESS: worker_status table already exists (no changes)")
            return 0
    except SQLAlchemyError as e:
        logger.error(f"FAILED: Database error during upgrade: {e}")
        return 1
    except Exception as e:
        logger.error(f"FAILED: Unexpected error during upgrade: {e}")
        return 1
    finally:
        try:
            engine.dispose()
        except:
            pass


def cmd_downgrade():
    """Run downgrade migration."""
    logger.info("Running worker_status table downgrade...")
    try:
        engine = get_engine()
        result = downgrade_worker_table(engine)
        if result:
            logger.info("SUCCESS: worker_status table dropped")
            return 0
        else:
            logger.info("SUCCESS: worker_status table does not exist (no changes)")
            return 0
    except SQLAlchemyError as e:
        logger.error(f"FAILED: Database error during downgrade: {e}")
        return 1
    except Exception as e:
        logger.error(f"FAILED: Unexpected error during downgrade: {e}")
        return 1
    finally:
        try:
            engine.dispose()
        except:
            pass


def cmd_status():
    """Check migration status."""
    try:
        engine = get_engine()
        exists = is_worker_table_exists(engine)
        if exists:
            logger.info("Status: worker_status table EXISTS")
            return 0
        else:
            logger.info("Status: worker_status table DOES NOT EXIST")
            logger.info("Run 'python -m app.migrations.cli upgrade' to create it")
            return 0
    except SQLAlchemyError as e:
        logger.error(f"FAILED: Database error: {e}")
        return 1
    except Exception as e:
        logger.error(f"FAILED: Unexpected error: {e}")
        return 1
    finally:
        try:
            engine.dispose()
        except:
            pass


def main():
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Database migration CLI for trading platform",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    python -m app.migrations.cli upgrade    # Create worker_status table
    python -m app.migrations.cli downgrade  # Drop worker_status table
    python -m app.migrations.cli status     # Check if table exists
        """,
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    subparsers.add_parser("upgrade", help="Create worker_status table (or skip if exists)")
    subparsers.add_parser("downgrade", help="Drop worker_status table")
    subparsers.add_parser("status", help="Check if worker_status table exists")

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        return 1

    if args.command == "upgrade":
        return cmd_upgrade()
    elif args.command == "downgrade":
        return cmd_downgrade()
    elif args.command == "status":
        return cmd_status()

    return 0


if __name__ == "__main__":
    sys.exit(main())
