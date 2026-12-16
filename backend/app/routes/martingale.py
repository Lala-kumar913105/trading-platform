"""Martingale API routes - Paper Trading only."""
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.martingale import MartingaleState, MartingaleStatus, MartingaleTrade, MartingaleTradeStatus, MartingaleConfiguration
from app.models.user import User

from datetime import datetime, timezone
from app.models.paper_wallet import PaperWallet
from app.schemas.martingale import (
    LevelPreview,
    MartingalePreviewResponse,
    MartingaleStateResponse,
    MartingaleTradeResponse,
    MartingaleCycleResponse,
    StartCycleRequest,
    AdvanceLevelRequest,
    CycleControlRequest,
    PreviewRequest,
    MartingaleConfigSnapshot,
    MartingaleConfigurationResponse,
    MartingaleConfigurationUpdate,
    MartingaleStateResponseV2,
    ActiveCycleInfo,
    StartCycleWithConfigRequest,
    DEFAULT_20_LEVELS,
)
from app.services.martingale import MartingaleCalculator, CalculatorConfig, RecoveryManager
from app.services.martingale.exceptions import MartingaleStateError, MartingaleCapitalError
from app.services.market_data.base import _validate_ticker_price
from app.services.market_data.aggregator import aggregate_market_data, AggregatorResult
from app.services.market_data.wazirx import WazirxProvider
from app.services.market_data.coingecko import CoinGeckoProvider


router = APIRouter(prefix="/api/martingale", tags=["Martingale"])


def _get_paper_wallet(db: Session, user: User) -> PaperWallet:
    """Get or create paper wallet for user."""
    wallet = db.query(PaperWallet).filter(PaperWallet.user_id == user.id).first()
    if not wallet:
        wallet = PaperWallet(user_id=user.id, balance=Decimal("10000.00"), currency="INR")
        db.add(wallet)
        db.flush()
    return wallet


def _get_calculator(request: PreviewRequest) -> MartingaleCalculator:
    """Create calculator from preview request."""
    config = CalculatorConfig(
        target_net_profit=request.target_net_profit,
        entry_fee_rate=request.entry_fee_rate,
        exit_fee_rate=request.exit_fee_rate,
        slippage_factor=request.slippage_factor,
        expected_return=request.expected_return,
        stop_loss_pct=request.stop_loss_pct,
        max_levels=request.max_levels,
    )
    return MartingaleCalculator(config)


@router.post("/preview", response_model=MartingalePreviewResponse)
def preview_martingale(
    payload: PreviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MartingalePreviewResponse:
    """Calculate and return 10-level martingale preview without creating a cycle."""
    calculator = _get_calculator(payload)
    levels = calculator.calculate_all_levels(
        entry_price=payload.current_price,
        available_balance=payload.available_balance,
    )

    level_previews = []
    for calc in levels:
        preview = LevelPreview(
            level=calc.level,
            previous_cumulative_loss=calc.previous_cumulative_loss,
            target_net_profit=calc.target_net_profit,
            required_net_profit=calc.required_net_profit,
            entry_notional=calc.entry_notional,
            entry_price=calc.entry_price,
            entry_quantity=calc.entry_quantity,
            entry_fee=calc.entry_fee,
            exit_target_price=calc.exit_target_price,
            exit_quantity=calc.exit_quantity,
            exit_fee=calc.exit_fee,
            expected_gross_pnl=calc.expected_gross_pnl,
            expected_net_pnl=calc.expected_net_pnl,
            total_capital_required=calc.total_capital_required,
            stop_loss_price=calc.stop_loss_price,
            estimated_stop_loss=calc.estimated_stop_loss,
            is_blocked=calc.entry_notional == 0,
            block_reason="Insufficient capital or invalid calculation" if calc.entry_notional == 0 else None,
        )
        level_previews.append(preview)

    net_profit_per_unit = calculator.calculate_net_profit_per_unit()

    config_snapshot = MartingaleConfigSnapshot(
        target_net_profit=payload.target_net_profit,
        entry_fee_rate=payload.entry_fee_rate,
        exit_fee_rate=payload.exit_fee_rate,
        slippage_factor=payload.slippage_factor,
        expected_return=payload.expected_return,
        stop_loss_pct=payload.stop_loss_pct,
        max_levels=payload.max_levels,
        qty_precision=8,
        price_precision=2,
        min_order_notional=Decimal("100.00"),
    )

    return MartingalePreviewResponse(
        symbol=payload.symbol,
        current_price=payload.current_price,
        available_balance=payload.available_balance,
        levels=level_previews,
        net_profit_per_unit=net_profit_per_unit,
        config=config_snapshot,
    )


@router.post("/start", response_model=MartingaleStateResponse, status_code=status.HTTP_201_CREATED)
def start_cycle(
    payload: StartCycleRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MartingaleStateResponse:
    """Start a new martingale recovery cycle (Paper Trading only)."""
    # Use SELECT FOR UPDATE to prevent concurrent cycle creation for same user/symbol
    # Note: In SQLite this acts as a database-level write lock; in PostgreSQL it's row-level
    existing = db.query(MartingaleState).filter(
        MartingaleState.user_id == current_user.id,
        MartingaleState.symbol == payload.symbol,
        MartingaleState.status.in_([MartingaleStatus.ACTIVE, MartingaleStatus.BLOCKED]),
    ).with_for_update().first()

    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Active cycle already exists for {payload.symbol}. Stop it first.",
        )

    # Get paper wallet balance
    wallet = _get_paper_wallet(db, current_user)
    available_balance = wallet.balance

    # Create calculator with provided config
    config = CalculatorConfig(
        target_net_profit=payload.target_net_profit,
        entry_fee_rate=payload.entry_fee_rate,
        exit_fee_rate=payload.exit_fee_rate,
        slippage_factor=payload.slippage_factor,
        expected_return=payload.expected_return,
        stop_loss_pct=payload.stop_loss_pct,
        max_levels=payload.max_levels,
    )
    calculator = MartingaleCalculator(config)
    manager = RecoveryManager(db, calculator)

    # We need a current price - for paper trading, use market data service
    # In real implementation, this would come from market data service
    # Try to get live price; fall back to UNCERTAIN if no data available
    try:
        aggregator_result = aggregate_market_data(
            WazirxProvider(timeout_seconds=5.0),
            CoinGeckoProvider(timeout_seconds=5.0),
        )
        if aggregator_result.status == AggregatorResult.UNCERTAIN:
            raise HTTPException(
                status_code=status.HTTP_503_BAD_REQUEST,
                detail="Market data unavailable - cannot start cycle",
            )
        if aggregator_result.is_stale:
            raise HTTPException(
                status_code=status.HTTP_503_BAD_REQUEST,
                detail="Market data stale - cannot start cycle",
            )
        current_price = aggregator_result.price
    except Exception:
        # If market data service fails entirely, return 503
        raise HTTPException(
            status_code=status.HTTP_503_BAD_REQUEST,
            detail="Market data service unavailable",
        )

    # Create and start cycle (PAPER trading only)
    state = manager.create_cycle(
        user_id=current_user.id,
        symbol=payload.symbol,
        mode="PAPER",
        max_levels=payload.max_levels,
        target_profit=payload.target_net_profit,
        max_capital=payload.max_capital_limit,
        entry_fee_rate=payload.entry_fee_rate,
        exit_fee_rate=payload.exit_fee_rate,
        slippage_factor=payload.slippage_factor,
        expected_return=payload.expected_return,
        stop_loss_pct=payload.stop_loss_pct,
    )

    # Start the cycle (this calculates level 1)
    try:
        state = manager.start_cycle(state, current_price, available_balance)
    except MartingaleCapitalError as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except MartingaleStateError as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error",
        )

    db.commit()
    db.refresh(state)
    return MartingaleStateResponse.model_validate(state)


@router.get("/state", response_model=Optional[MartingaleStateResponse])
def get_state(
    symbol: str = Query(default="BTCINR"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Optional[MartingaleStateResponse]:
    """Get current active martingale state for user/symbol."""
    manager = RecoveryManager(db)
    state = manager.get_active_cycle(current_user.id, symbol)
    if not state:
        return None
    return MartingaleStateResponse.model_validate(state)


@router.get("/cycles", response_model=List[MartingaleStateResponse])
def get_cycle_history(
    symbol: str = Query(default="BTCINR"),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[MartingaleStateResponse]:
    """Get historical martingale cycles for user/symbol."""
    manager = RecoveryManager(db)
    states = manager.get_cycle_history(current_user.id, symbol, limit)
    return [MartingaleStateResponse.model_validate(s) for s in states]


@router.get("/cycle/{cycle_id}", response_model=MartingaleCycleResponse)
def get_cycle_details(
    cycle_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MartingaleCycleResponse:
    """Get full cycle details including all trades."""
    state = db.query(MartingaleState).filter(
        MartingaleState.cycle_id == cycle_id,
        MartingaleState.user_id == current_user.id,
    ).first()

    if not state:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cycle not found")

    trades = db.query(MartingaleTrade).filter(
        MartingaleTrade.state_id == state.id
    ).order_by(MartingaleTrade.level).all()

    return MartingaleCycleResponse(
        state=MartingaleStateResponse.model_validate(state),
        trades=[MartingaleTradeResponse.model_validate(t) for t in trades],
    )


@router.post("/cycle/{cycle_id}/advance", response_model=MartingaleStateResponse)
def advance_level(
    cycle_id: UUID,
    payload: AdvanceLevelRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MartingaleStateResponse:
    """Advance to next level after a confirmed loss (Paper Trading only)."""
    # Use SELECT FOR UPDATE to prevent concurrent advancement of the same cycle
    # Note: In SQLite this acts as a database-level write lock; in PostgreSQL it's row-level
    state = db.query(MartingaleState).filter(
        MartingaleState.cycle_id == cycle_id,
        MartingaleState.user_id == current_user.id,
    ).with_for_update().first()

    if not state:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cycle not found")

    if state.status != MartingaleStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot advance level in {state.status.value} state",
        )

    # Idempotency check: if client_order_id provided, check for duplicate
    if payload.client_order_id:
        existing_trade = db.query(MartingaleTrade).filter(
            MartingaleTrade.state_id == state.id,
            MartingaleTrade.client_order_id == payload.client_order_id,
        ).first()
        if existing_trade:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Duplicate request: client_order_id {payload.client_order_id} already processed",
            )

    wallet = _get_paper_wallet(db, current_user)
    available_balance = wallet.balance

    # Create calculator with cycle's config (use persisted stop_loss_pct from cycle)
    # Derive stop_loss_pct from stop_loss_price and entry_price if available
    if state.stop_loss_price and state.entry_price and state.entry_price > 0:
        derived_stop_loss_pct = (state.entry_price - state.stop_loss_price) / state.entry_price
        stop_loss_pct = derived_stop_loss_pct.quantize(Decimal("0.000001"))
    else:
        # Fallback to a reasonable default (0.5%)
        stop_loss_pct = Decimal("0.005")

    config = CalculatorConfig(
        target_net_profit=state.target_profit_per_level,
        entry_fee_rate=state.entry_fee_rate,
        exit_fee_rate=state.exit_fee_rate,
        slippage_factor=state.slippage_factor,
        expected_return=state.expected_return,
        stop_loss_pct=stop_loss_pct,
        max_levels=state.max_levels,
    )
    calculator = MartingaleCalculator(config)
    manager = RecoveryManager(db, calculator)

    try:
        state, calc = manager.advance_level(
            state,
            payload.realized_loss,
            payload.entry_price,
            available_balance,
        )

        # If client_order_id provided, update the newly created trade record
        if payload.client_order_id:
            new_trade = db.query(MartingaleTrade).filter(
                MartingaleTrade.state_id == state.id,
                MartingaleTrade.level == state.current_level,
            ).first()
            if new_trade:
                new_trade.client_order_id = payload.client_order_id
                db.flush()

    except MartingaleCapitalError as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except MartingaleStateError as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error",
        )

    db.commit()
    db.refresh(state)
    return MartingaleStateResponse.model_validate(state)


@router.post("/cycle/{cycle_id}/stop", response_model=MartingaleStateResponse)
def stop_cycle(
    cycle_id: UUID,
    payload: CycleControlRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MartingaleStateResponse:
    """Stop a martingale cycle manually."""
    state = db.query(MartingaleState).filter(
        MartingaleState.cycle_id == cycle_id,
        MartingaleState.user_id == current_user.id,
    ).first()

    if not state:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cycle not found")

    manager = RecoveryManager(db)
    try:
        state = manager.stop_cycle(state, payload.reason)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    db.commit()
    db.refresh(state)
    return MartingaleStateResponse.model_validate(state)


@router.post("/cycle/{cycle_id}/complete", response_model=MartingaleStateResponse)
def complete_cycle(
    cycle_id: UUID,
    net_profit: Decimal = Query(..., gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MartingaleStateResponse:
    """Mark a cycle as completed successfully (after verified win)."""
    state = db.query(MartingaleState).filter(
        MartingaleState.cycle_id == cycle_id,
        MartingaleState.user_id == current_user.id,
    ).first()

    if not state:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cycle not found")

    manager = RecoveryManager(db)
    try:
        state = manager.complete_cycle(state, net_profit)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    db.commit()
    db.refresh(state)
    return MartingaleStateResponse.model_validate(state)
