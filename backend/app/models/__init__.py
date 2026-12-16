"""SQLAlchemy models package for the trading platform backend.

NOTE: WorkerStatus is intentionally NOT imported here to prevent Base.metadata.create_all()
from automatically creating the worker_status table. Use app.migrations.worker.upgrade_worker_table()
for explicit migration in production environments.
"""

from app.models.exchange_account import ExchangeAccount
from app.models.martingale import MartingaleState, MartingaleTrade, MartingaleStatus, MartingaleTradeStatus, MartingaleConfiguration
from app.models.paper_wallet import PaperWallet
from app.models.trade import Trade
from app.models.user import User

__all__ = [
    "User",
    "PaperWallet",
    "Trade",
    "ExchangeAccount",
    "MartingaleState",
    "MartingaleTrade",
    "MartingaleStatus",
    "MartingaleTradeStatus",
    "MartingaleConfiguration",
    # WorkerStatus and WorkerStatusType are NOT auto-imported to prevent
    # automatic table creation. Import directly from app.models.worker when needed.
]
