"""Martingale recovery engine models."""
import uuid
from datetime import datetime
from decimal import Decimal
from enum import Enum as PyEnum

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    JSON,
    func,
    Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class MartingaleStatus(str, PyEnum):
    """Status of a martingale recovery cycle."""
    IDLE = "IDLE"
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    BLOCKED = "BLOCKED"
    STOPPED = "STOPPED"
    ERROR = "ERROR"


class MartingaleTradeStatus(str, PyEnum):
    """Status of individual trades within a martingale cycle."""
    PENDING = "PENDING"
    FILLED = "FILLED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class MartingaleConfiguration(Base):
    """User-specific 20-level martingale configuration.

    Stores the entry amounts for each level of the martingale recovery.
    Amounts are in INR (Indian Rupees) by default.
    """

    __tablename__ = "martingale_configurations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    mode: Mapped[str] = mapped_column(String(20), default="PAPER", nullable=False)
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, default="BTCINR")
    amount_type: Mapped[str] = mapped_column(
        String(20), default="FIXED", nullable=False
    )  # FIXED or PERCENTAGE

    # 20 level amounts (in INR)
    level_amounts: Mapped[list[Decimal]] = mapped_column(
        JSON, nullable=False, default=lambda: [Decimal(str(100 * i)) if i > 0 else Decimal("100") for i in range(1, 21)]
    )

    # Profit target per level (in INR)
    target_profit_per_level: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), default=Decimal("100.00"), nullable=False
    )

    # Fee rates
    entry_fee_rate: Mapped[Decimal] = mapped_column(Numeric(10, 6), default=Decimal("0.001"), nullable=False)
    exit_fee_rate: Mapped[Decimal] = mapped_column(Numeric(10, 6), default=Decimal("0.001"), nullable=False)
    slippage_factor: Mapped[Decimal] = mapped_column(Numeric(10, 6), default=Decimal("0.0005"), nullable=False)
    expected_return: Mapped[Decimal] = mapped_column(Numeric(10, 6), default=Decimal("0.01"), nullable=False)
    stop_loss_pct: Mapped[Decimal] = mapped_column(Numeric(10, 6), default=Decimal("0.005"), nullable=False)

    # Timestamp fields
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user = relationship("User", back_populates="martingale_configs")

    __table_args__ = (
        UniqueConstraint("user_id", "mode", "symbol", name="uq_user_mode_symbol_config"),
        Index("idx_martingale_config_user_mode", "user_id", "mode"),
    )


class MartingaleState(Base):
    """Tracks the state of a martingale recovery cycle for a user/symbol."""

    __tablename__ = "martingale_states"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(30), nullable=False, default="BTCINR")
    mode: Mapped[str] = mapped_column(String(20), default="PAPER", nullable=False)
    cycle_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), default=uuid.uuid4, nullable=False, unique=True, index=True
    )
    current_level: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_levels: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    status: Mapped[MartingaleStatus] = mapped_column(
        Enum(MartingaleStatus, native_enum=False),
        default=MartingaleStatus.IDLE,
        nullable=False,
    )

    # Financial tracking
    cumulative_realized_loss: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), default=Decimal("0.00"), nullable=False
    )
    target_profit_per_level: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), default=Decimal("100.00"), nullable=False
    )
    total_capital_allocated: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), default=Decimal("0.00"), nullable=False
    )
    max_capital_limit: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=True
    )

    # Current level details
    entry_notional: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    entry_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    entry_quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    exit_target_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    stop_loss_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)

    # Market data snapshot
    market_price_at_start: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 8), nullable=True
    )
    available_balance_snapshot: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 2), nullable=True
    )

    # Configuration used for this cycle
    entry_fee_rate: Mapped[Decimal] = mapped_column(
        Numeric(10, 6), default=Decimal("0.001"), nullable=False
    )
    exit_fee_rate: Mapped[Decimal] = mapped_column(
        Numeric(10, 6), default=Decimal("0.001"), nullable=False
    )
    slippage_factor: Mapped[Decimal] = mapped_column(
        Numeric(10, 6), default=Decimal("0.0005"), nullable=False
    )
    expected_return: Mapped[Decimal] = mapped_column(
        Numeric(10, 6), default=Decimal("0.01"), nullable=False
    )
    stop_loss_pct: Mapped[Decimal] = mapped_column(
        Numeric(10, 6), default=Decimal("0.005"), nullable=False
    )

    # Level amounts snapshot - captured when cycle starts
    level_amounts: Mapped[list[Decimal]] = mapped_column(JSON, nullable=True)
    total_allocation_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=True
    )

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    trades = relationship(
        "MartingaleTrade", back_populates="state", cascade="all, delete-orphan"
    )
    user = relationship("User")

    __table_args__ = (
        UniqueConstraint("user_id", "symbol", "cycle_id", name="uq_martingale_cycle"),
    )


class MartingaleTrade(Base):
    """Individual trades within a martingale recovery cycle."""

    __tablename__ = "martingale_trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    state_id: Mapped[int] = mapped_column(
        ForeignKey("martingale_states.id", ondelete="CASCADE"), index=True, nullable=False
    )
    level: Mapped[int] = mapped_column(Integer, nullable=False)

    # Link to the actual trade record
    trade_id: Mapped[int | None] = mapped_column(
        ForeignKey("trades.id", ondelete="SET NULL"), nullable=True
    )

    # Order details
    side: Mapped[str] = mapped_column(String(10), nullable=False)  # BUY or SELL
    order_type: Mapped[str] = mapped_column(String(20), default="MARKET", nullable=False)

    # Planned vs actual
    planned_entry_price: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    actual_entry_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    planned_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    actual_quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    planned_exit_price: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    actual_exit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)

    # Fees and costs
    entry_fee: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    exit_fee: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    slippage_bps: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # P&L
    realized_pnl: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), default=Decimal("0.00"), nullable=False
    )
    gross_pnl: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    net_pnl: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)

    # Status
    status: Mapped[MartingaleTradeStatus] = mapped_column(
        Enum(MartingaleTradeStatus, native_enum=False),
        default=MartingaleTradeStatus.PENDING,
        nullable=False,
    )
    exchange_order_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    client_order_id: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)

    # Error tracking
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    filled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationships
    state = relationship("MartingaleState", back_populates="trades")
