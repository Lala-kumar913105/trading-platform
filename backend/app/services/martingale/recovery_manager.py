"""Martingale recovery state manager."""
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional
from sqlalchemy.orm import Session

from app.models.martingale import MartingaleState, MartingaleStatus, MartingaleTrade, MartingaleTradeStatus
from app.services.martingale.calculator import MartingaleCalculator, CalculatorConfig, LevelCalculation
from app.services.martingale.exceptions import MartingaleStateError, MartingaleCapitalError


class RecoveryManager:
    """Manages the state machine for martingale recovery cycles."""

    VALID_TRANSITIONS = {
        MartingaleStatus.IDLE: [MartingaleStatus.ACTIVE, MartingaleStatus.STOPPED],
        MartingaleStatus.ACTIVE: [
            MartingaleStatus.ACTIVE,
            MartingaleStatus.COMPLETED,
            MartingaleStatus.BLOCKED,
            MartingaleStatus.STOPPED,
            MartingaleStatus.ERROR,
        ],
        MartingaleStatus.BLOCKED: [MartingaleStatus.STOPPED, MartingaleStatus.ERROR],
        MartingaleStatus.COMPLETED: [MartingaleStatus.IDLE],
        MartingaleStatus.STOPPED: [MartingaleStatus.IDLE, MartingaleStatus.ACTIVE],
        MartingaleStatus.ERROR: [MartingaleStatus.IDLE, MartingaleStatus.STOPPED],
    }

    def __init__(self, db: Session, calculator: Optional[MartingaleCalculator] = None):
        self.db = db
        self.calculator = calculator or MartingaleCalculator()

    def _can_transition(self, current: MartingaleStatus, target: MartingaleStatus) -> bool:
        """Check if state transition is valid."""
        return target in self.VALID_TRANSITIONS.get(current, [])

    def _transition_state(
        self,
        state: MartingaleState,
        new_status: MartingaleStatus,
        reason: str,
    ) -> MartingaleState:
        """Transition state with validation and audit trail."""
        if not self._can_transition(state.status, new_status):
            raise MartingaleStateError(
                f"Invalid state transition: {state.status.value} -> {new_status.value}. Reason: {reason}"
            )

        old_status = state.status
        state.status = new_status
        state.updated_at = datetime.now(timezone.utc)

        if new_status == MartingaleStatus.ACTIVE and old_status == MartingaleStatus.IDLE:
            state.started_at = datetime.now(timezone.utc)
        elif new_status in (MartingaleStatus.COMPLETED, MartingaleStatus.STOPPED, MartingaleStatus.ERROR, MartingaleStatus.BLOCKED):
            state.completed_at = datetime.now(timezone.utc)

        self.db.flush()
        return state

    def _create_martingale_trade(
        self,
        state: MartingaleState,
        calc: LevelCalculation,
        status: MartingaleTradeStatus = MartingaleTradeStatus.PENDING,
    ) -> MartingaleTrade:
        """Create a MartingaleTrade record for the given level calculation."""
        trade = MartingaleTrade(
            state_id=state.id,
            level=calc.level,
            side="BUY",
            order_type="MARKET",
            planned_entry_price=calc.entry_price,
            planned_quantity=calc.entry_quantity,
            planned_exit_price=calc.exit_target_price,
            entry_fee=calc.entry_fee,
            exit_fee=calc.exit_fee,
            realized_pnl=Decimal("0.00"),
            status=status,
        )
        self.db.add(trade)
        self.db.flush()
        return trade

    def create_cycle(
        self,
        user_id: int,
        symbol: str,
        max_levels: int = 10,
        target_profit: Decimal = Decimal("10.00"),
        max_capital: Optional[Decimal] = None,
        entry_fee_rate: Decimal = Decimal("0.001"),
        exit_fee_rate: Decimal = Decimal("0.001"),
        slippage_factor: Decimal = Decimal("0.0005"),
        expected_return: Decimal = Decimal("0.01"),
        stop_loss_pct: Decimal = Decimal("0.005"),
        mode: str = "PAPER",
    ) -> MartingaleState:
        """Create a new martingale recovery cycle in IDLE state."""
        config = CalculatorConfig(
            target_net_profit=target_profit,
            max_levels=max_levels,
            entry_fee_rate=entry_fee_rate,
            exit_fee_rate=exit_fee_rate,
            slippage_factor=slippage_factor,
            expected_return=expected_return,
            stop_loss_pct=stop_loss_pct,
        )
        # Validate config by creating calculator
        MartingaleCalculator(config)

        state = MartingaleState(
            user_id=user_id,
            symbol=symbol,
            mode=mode,
            max_levels=max_levels,
            target_profit_per_level=target_profit,
            max_capital_limit=max_capital,
            entry_fee_rate=entry_fee_rate,
            exit_fee_rate=exit_fee_rate,
            slippage_factor=slippage_factor,
            expected_return=expected_return,
            stop_loss_pct=stop_loss_pct,
            status=MartingaleStatus.IDLE,
        )
        self.db.add(state)
        self.db.flush()
        return state

    def start_cycle(
        self,
        state: MartingaleState,
        entry_price: Decimal,
        available_balance: Decimal,
    ) -> MartingaleState:
        """Start a recovery cycle (IDLE -> ACTIVE)."""
        if state.status != MartingaleStatus.IDLE:
            raise MartingaleStateError(f"Cannot start cycle in {state.status.value} state")

        # Calculate first level
        calc = self.calculator.calculate_level(
            level=1,
            previous_cumulative_loss=Decimal("0"),
            entry_price=entry_price,
            available_balance=available_balance,
        )

        # Check capital limit
        if state.max_capital_limit and calc.total_capital_required > state.max_capital_limit:
            raise MartingaleCapitalError(
                f"Required capital {calc.total_capital_required} exceeds limit {state.max_capital_limit}"
            )

        # Update state with first level details
        state.current_level = 1
        state.entry_notional = calc.entry_notional
        state.entry_price = calc.entry_price
        state.entry_quantity = calc.entry_quantity
        state.exit_target_price = calc.exit_target_price
        state.stop_loss_price = calc.stop_loss_price
        state.market_price_at_start = entry_price
        state.available_balance_snapshot = available_balance

        # Create trade record for level 1
        self._create_martingale_trade(state, calc, MartingaleTradeStatus.PENDING)

        return self._transition_state(state, MartingaleStatus.ACTIVE, "Cycle started")

    def advance_level(
        self,
        state: MartingaleState,
        realized_loss: Decimal,
        entry_price: Decimal,
        available_balance: Decimal,
    ) -> tuple[MartingaleState, LevelCalculation]:
        """Advance to next level after a loss."""
        if state.status != MartingaleStatus.ACTIVE:
            raise MartingaleStateError(f"Cannot advance level in {state.status.value} state")

        if state.current_level >= state.max_levels:
            # Level 10 loss = maximum risk reached -> BLOCKED, not COMPLETED
            # Do not raise exception after transition to avoid rollback
            self._transition_state(state, MartingaleStatus.BLOCKED, "Max levels reached - recovery failed")
            raise MartingaleCapitalError("Maximum recovery levels reached without success")

        # Update cumulative loss with the REALIZED loss from the previous level
        state.cumulative_realized_loss += realized_loss

        # Calculate next level
        next_level = state.current_level + 1
        calc = self.calculator.calculate_level(
            level=next_level,
            previous_cumulative_loss=state.cumulative_realized_loss,
            entry_price=entry_price,
            available_balance=available_balance,
        )

        # Check capital limit
        if state.max_capital_limit and calc.total_capital_required > state.max_capital_limit:
            self._transition_state(state, MartingaleStatus.BLOCKED, "Next level exceeds max capital limit")
            raise MartingaleCapitalError(
                f"Required capital {calc.total_capital_required} exceeds limit {state.max_capital_limit}"
            )

        # Update state
        state.current_level = next_level
        state.entry_notional = calc.entry_notional
        state.entry_price = calc.entry_price
        state.entry_quantity = calc.entry_quantity
        state.exit_target_price = calc.exit_target_price
        state.stop_loss_price = calc.stop_loss_price

        # Create trade record for the new level
        self._create_martingale_trade(state, calc, MartingaleTradeStatus.PENDING)

        return state, calc

    def complete_cycle(self, state: MartingaleState, net_profit: Decimal) -> MartingaleState:
        """Complete a recovery cycle successfully."""
        if state.status != MartingaleStatus.ACTIVE:
            raise MartingaleStateError(f"Cannot complete cycle in {state.status.value} state")

        # Verify the net profit covers losses + target
        required = state.cumulative_realized_loss + state.target_profit_per_level
        if net_profit < required - Decimal("0.01"):  # Allow small rounding
            raise MartingaleStateError(
                f"Net profit {net_profit} insufficient to cover required {required}"
            )

        return self._transition_state(state, MartingaleStatus.COMPLETED, "Recovery successful")

    def block_cycle(self, state: MartingaleState, reason: str) -> MartingaleState:
        """Block a cycle due to capital limit or other constraint."""
        if state.status not in (MartingaleStatus.ACTIVE, MartingaleStatus.IDLE):
            raise MartingaleStateError(f"Cannot block cycle in {state.status.value} state")
        return self._transition_state(state, MartingaleStatus.BLOCKED, reason)

    def stop_cycle(self, state: MartingaleState, reason: str) -> MartingaleState:
        """Stop a cycle manually."""
        if state.status not in (MartingaleStatus.ACTIVE, MartingaleStatus.BLOCKED, MartingaleStatus.IDLE):
            raise MartingaleStateError(f"Cannot stop cycle in {state.status.value} state")
        return self._transition_state(state, MartingaleStatus.STOPPED, reason)

    def error_cycle(self, state: MartingaleState, reason: str) -> MartingaleState:
        """Mark cycle as errored."""
        return self._transition_state(state, MartingaleStatus.ERROR, reason)

    def reset_to_idle(self, state: MartingaleState) -> MartingaleState:
        """Reset a completed/stopped/errored/blocked cycle to IDLE for new cycle."""
        if state.status not in (MartingaleStatus.COMPLETED, MartingaleStatus.STOPPED, MartingaleStatus.ERROR, MartingaleStatus.BLOCKED):
            raise MartingaleStateError(f"Cannot reset cycle in {state.status.value} state")
        # Create a new cycle instead of reusing
        # Use the stored stop_loss_pct from the state
        stop_loss_pct = Decimal(str(state.stop_loss_pct)) if state.stop_loss_pct else Decimal("0.005")
        return self.create_cycle(
            user_id=state.user_id,
            symbol=state.symbol,
            mode=state.mode,
            max_levels=state.max_levels,
            target_profit=state.target_profit_per_level,
            max_capital=state.max_capital_limit,
            entry_fee_rate=state.entry_fee_rate,
            exit_fee_rate=state.exit_fee_rate,
            slippage_factor=state.slippage_factor,
            expected_return=state.expected_return,
            stop_loss_pct=stop_loss_pct,
        )

    def get_active_cycle(self, user_id: int, symbol: str) -> Optional[MartingaleState]:
        """Get the active or blocked cycle for a user/symbol."""
        return (
            self.db.query(MartingaleState)
            .filter(
                MartingaleState.user_id == user_id,
                MartingaleState.symbol == symbol,
                MartingaleState.status.in_([MartingaleStatus.ACTIVE, MartingaleStatus.BLOCKED]),
            )
            .order_by(MartingaleState.created_at.desc())
            .first()
        )

    def get_cycle_history(self, user_id: int, symbol: str, limit: int = 50) -> list[MartingaleState]:
        """Get historical cycles for a user/symbol."""
        return (
            self.db.query(MartingaleState)
            .filter(MartingaleState.user_id == user_id, MartingaleState.symbol == symbol)
            .order_by(MartingaleState.created_at.desc())
            .limit(limit)
            .all()
        )
