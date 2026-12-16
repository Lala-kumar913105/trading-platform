"""Pydantic schemas for Martingale API."""
from datetime import datetime
from decimal import Decimal
from typing import Optional, List
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.trade import TradeResponse


class LevelPreview(BaseModel):
    """Single level preview data."""
    model_config = ConfigDict(from_attributes=True)

    level: int
    previous_cumulative_loss: Decimal
    target_net_profit: Decimal
    required_net_profit: Decimal
    entry_notional: Decimal
    entry_price: Decimal
    entry_quantity: Decimal
    entry_fee: Decimal
    exit_target_price: Decimal
    exit_quantity: Decimal
    exit_fee: Decimal
    expected_gross_pnl: Decimal
    expected_net_pnl: Decimal
    total_capital_required: Decimal
    stop_loss_price: Decimal
    estimated_stop_loss: Decimal
    is_blocked: bool = False
    block_reason: Optional[str] = None


class MartingalePreviewResponse(BaseModel):
    """Full 10-level preview response."""
    symbol: str
    current_price: Decimal
    available_balance: Decimal
    levels: List[LevelPreview]
    net_profit_per_unit: Decimal
    config: "MartingaleConfigSnapshot"


class MartingaleConfigSnapshot(BaseModel):
    """Snapshot of calculator config used for preview."""
    target_net_profit: Decimal
    entry_fee_rate: Decimal
    exit_fee_rate: Decimal
    slippage_factor: Decimal
    expected_return: Decimal
    stop_loss_pct: Decimal
    max_levels: int
    qty_precision: int
    price_precision: int
    min_order_notional: Decimal


class MartingaleStateResponse(BaseModel):
    """Current martingale state response."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    symbol: str
    cycle_id: UUID
    current_level: int
    max_levels: int
    status: str
    cumulative_realized_loss: Decimal
    target_profit_per_level: Decimal
    total_capital_allocated: Decimal
    max_capital_limit: Optional[Decimal]
    entry_notional: Optional[Decimal]
    entry_price: Optional[Decimal]
    entry_quantity: Optional[Decimal]
    exit_target_price: Optional[Decimal]
    stop_loss_price: Optional[Decimal]
    market_price_at_start: Optional[Decimal]
    available_balance_snapshot: Optional[Decimal]
    entry_fee_rate: Decimal
    exit_fee_rate: Decimal
    slippage_factor: Decimal
    expected_return: Decimal
    created_at: datetime
    updated_at: datetime
    started_at: Optional[datetime]
    completed_at: Optional[datetime]


class MartingaleTradeResponse(BaseModel):
    """Individual trade within a cycle."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    state_id: int
    level: int
    trade_id: Optional[int]
    side: str
    order_type: str
    planned_entry_price: Decimal
    actual_entry_price: Optional[Decimal]
    planned_quantity: Decimal
    actual_quantity: Optional[Decimal]
    planned_exit_price: Decimal
    actual_exit_price: Optional[Decimal]
    entry_fee: Optional[Decimal]
    exit_fee: Optional[Decimal]
    slippage_bps: Optional[int]
    realized_pnl: Decimal
    gross_pnl: Optional[Decimal]
    net_pnl: Optional[Decimal]
    status: str
    exchange_order_id: Optional[str]
    client_order_id: Optional[str]
    error_message: Optional[str]
    created_at: datetime
    filled_at: Optional[datetime]
    closed_at: Optional[datetime]


class MartingaleCycleResponse(BaseModel):
    """Full cycle with trades."""
    state: MartingaleStateResponse
    trades: List[MartingaleTradeResponse]


class StartCycleRequest(BaseModel):
    """Request to start a new martingale cycle."""
    symbol: str = Field(default="BTCINR", min_length=2, max_length=30)
    max_levels: int = Field(default=10, ge=1, le=20)
    target_net_profit: Decimal = Field(default=Decimal("10.00"), gt=0)
    max_capital_limit: Optional[Decimal] = Field(default=None, ge=0)
    entry_fee_rate: Decimal = Field(default=Decimal("0.001"), ge=0, lt=1)
    exit_fee_rate: Decimal = Field(default=Decimal("0.001"), ge=0, lt=1)
    slippage_factor: Decimal = Field(default=Decimal("0.0005"), ge=0, lt=1)
    expected_return: Decimal = Field(default=Decimal("0.01"), gt=0)
    stop_loss_pct: Decimal = Field(default=Decimal("0.005"), gt=0, lt=1)


class AdvanceLevelRequest(BaseModel):
    """Request to advance to next level (after confirmed loss)."""
    realized_loss: Decimal = Field(ge=0)
    entry_price: Decimal = Field(gt=0)
    client_order_id: Optional[str] = Field(default=None, min_length=1, max_length=100)


class CycleControlRequest(BaseModel):
    """Request to control cycle (pause/resume/stop)."""
    reason: str = Field(min_length=1, max_length=500)


class PreviewRequest(BaseModel):
    """Request for preview calculation."""
    symbol: str = Field(default="BTCINR", min_length=2, max_length=30)
    current_price: Decimal = Field(gt=0)
    available_balance: Decimal = Field(ge=0)
    max_levels: int = Field(default=10, ge=1, le=20)
    target_net_profit: Decimal = Field(default=Decimal("10.00"), gt=0)
    max_capital_limit: Optional[Decimal] = Field(default=None, ge=0)
    entry_fee_rate: Decimal = Field(default=Decimal("0.001"), ge=0, lt=1)
    exit_fee_rate: Decimal = Field(default=Decimal("0.001"), ge=0, lt=1)
    slippage_factor: Decimal = Field(default=Decimal("0.0005"), ge=0, lt=1)
    expected_return: Decimal = Field(default=Decimal("0.01"), gt=0)
    stop_loss_pct: Decimal = Field(default=Decimal("0.005"), gt=0, lt=1)


# =============================================================================
# 20-LEVEL CONFIGURATION SCHEMAS
# =============================================================================

DEFAULT_20_LEVELS = [Decimal(str(i * 100)) for i in range(1, 21)]  # ₹100, ₹200, ..., ₹2000


class MartingaleLevelItem(BaseModel):
    """Single level amount configuration."""
    level: int = Field(ge=1, le=20)
    amount: Decimal = Field(gt=0, description="Amount for this level in INR")


class MartingaleConfigurationResponse(BaseModel):
    """Response schema for martingale configuration."""
    model_config = ConfigDict(from_attributes=True)

    user_id: int
    mode: str
    symbol: str
    amount_type: str  # FIXED or PERCENTAGE

    # 20 level amounts (in INR)
    level_amounts: List[Decimal]
    # Total sum for display purposes
    total_allocation: Decimal

    # Profit target per level (in INR)
    target_profit_per_level: Decimal

    # Fee rates
    entry_fee_rate: Decimal
    exit_fee_rate: Decimal
    slippage_factor: Decimal
    expected_return: Decimal
    stop_loss_pct: Decimal

    created_at: datetime
    updated_at: datetime

    @property
    def current_level_hint(self) -> int:
        """Hint for current level when cycle is not active."""
        return 1


class MartingaleConfigurationUpdate(BaseModel):
    """Request schema for updating martingale configuration."""
    mode: str = Field(default="PAPER", description="Trading mode: PAPER or REAL")
    symbol: str = Field(default="BTCINR", min_length=2, max_length=30)
    amount_type: str = Field(default="FIXED", description="FIXED or PERCENTAGE")

    # 20 editable level amounts (in INR)
    level_amounts: List[Decimal] = Field(..., min_length=20, max_length=20)

    # Profit target per level (in INR)
    target_profit_per_level: Decimal = Field(default=Decimal("100.00"), gt=0)

    # Fee rates
    entry_fee_rate: Decimal = Field(default=Decimal("0.001"), ge=0, lt=1)
    exit_fee_rate: Decimal = Field(default=Decimal("0.001"), ge=0, lt=1)
    slippage_factor: Decimal = Field(default=Decimal("0.0005"), ge=0, lt=1)
    expected_return: Decimal = Field(default=Decimal("0.01"), gt=0)
    stop_loss_pct: Decimal = Field(default=Decimal("0.005"), gt=0, lt=1)

    @property
    def total_allocation(self) -> Decimal:
        """Calculate total allocation from level amounts."""
        return sum(self.level_amounts)


class ActiveCycleInfo(BaseModel):
    """Information about an active or blocked cycle."""
    cycle_id: UUID
    symbol: str
    mode: str
    current_level: int
    max_levels: int
    status: str
    cumulative_realized_loss: Decimal
    level_amounts_snapshot: List[Decimal]
    total_allocation_snapshot: Decimal
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


class MartingaleStateResponseV2(BaseModel):
    """Enhanced current martingale state response with level amounts."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    symbol: str
    cycle_id: UUID
    current_level: int
    max_levels: int
    status: str
    cumulative_realized_loss: Decimal
    target_profit_per_level: Decimal
    total_capital_allocated: Decimal
    max_capital_limit: Optional[Decimal]
    entry_notional: Optional[Decimal]
    entry_price: Optional[Decimal]
    entry_quantity: Optional[Decimal]
    exit_target_price: Optional[Decimal]
    stop_loss_price: Optional[Decimal]
    market_price_at_start: Optional[Decimal]
    available_balance_snapshot: Optional[Decimal]
    entry_fee_rate: Decimal
    exit_fee_rate: Decimal
    slippage_factor: Decimal
    expected_return: Decimal
    level_amounts_snapshot: Optional[List[Decimal]] = None
    total_allocation_snapshot: Optional[Decimal] = None
    created_at: datetime
    updated_at: datetime
    started_at: Optional[datetime]
    completed_at: Optional[datetime]


class StartCycleWithConfigRequest(BaseModel):
    """Request to start a new martingale cycle with 20-level config."""
    symbol: str = Field(default="BTCINR", min_length=2, max_length=30)
    max_levels: int = Field(default=20, ge=1, le=20)
    target_profit_per_level: Decimal = Field(default=Decimal("100.00"), gt=0)
    max_capital_limit: Optional[Decimal] = Field(default=None, ge=0)
    entry_fee_rate: Decimal = Field(default=Decimal("0.001"), ge=0, lt=1)
    exit_fee_rate: Decimal = Field(default=Decimal("0.001"), ge=0, lt=1)
    slippage_factor: Decimal = Field(default=Decimal("0.0005"), ge=0, lt=1)
    expected_return: Decimal = Field(default=Decimal("0.01"), gt=0)
    stop_loss_pct: Decimal = Field(default=Decimal("0.005"), gt=0, lt=1)
    # 20 level amounts for this cycle
    level_amounts: List[Decimal] = Field(..., min_length=20, max_length=20)
