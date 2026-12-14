"""Martingale calculator - Decimal-based financial calculations."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from typing import Optional

from app.services.martingale.exceptions import MartingaleCalculationError


@dataclass(frozen=True)
class LevelCalculation:
    """Result of a single level calculation."""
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


@dataclass(frozen=True)
class CalculatorConfig:
    """Configuration for the martingale calculator."""
    target_net_profit: Decimal = Decimal("10.00")
    entry_fee_rate: Decimal = Decimal("0.001")
    exit_fee_rate: Decimal = Decimal("0.001")
    slippage_factor: Decimal = Decimal("0.0005")
    expected_return: Decimal = Decimal("0.01")
    stop_loss_pct: Decimal = Decimal("0.005")
    max_levels: int = 10
    qty_precision: int = 8
    price_precision: int = 2
    min_order_notional: Decimal = Decimal("100.00")


class MartingaleCalculator:
    """
    Calculates martingale recovery levels using exact Decimal arithmetic.

    Formula:
    - Required Net Profit = Previous Cumulative Losses + Target Net Profit
    - Net Profit Per Unit Notional = (1 + expected_return) * (1 - slippage) * (1 - exit_fee) - 1 - entry_fee
    - Required Entry Notional = Required Net Profit / Net Profit Per Unit Notional
    - Stop-loss estimated loss accounts for entry fee, price move, slippage, and exit fee
    """

    def __init__(self, config: Optional[CalculatorConfig] = None):
        self.config = config or CalculatorConfig()
        self._validate_config()

    def _validate_config(self) -> None:
        """Validate calculator configuration."""
        if self.config.target_net_profit <= 0:
            raise MartingaleCalculationError("Target net profit must be positive")
        if self.config.entry_fee_rate < 0 or self.config.entry_fee_rate >= 1:
            raise MartingaleCalculationError("Entry fee rate must be between 0 and 1")
        if self.config.exit_fee_rate < 0 or self.config.exit_fee_rate >= 1:
            raise MartingaleCalculationError("Exit fee rate must be between 0 and 1")
        if self.config.slippage_factor < 0 or self.config.slippage_factor >= 1:
            raise MartingaleCalculationError("Slippage factor must be between 0 and 1")
        if self.config.expected_return <= 0:
            raise MartingaleCalculationError("Expected return must be positive")
        if self.config.stop_loss_pct <= 0 or self.config.stop_loss_pct >= 1:
            raise MartingaleCalculationError("Stop loss percentage must be between 0 and 1")
        if self.config.max_levels < 1 or self.config.max_levels > 20:
            raise MartingaleCalculationError("Max levels must be between 1 and 20")

    def _quantize_quantity(self, qty: Decimal) -> Decimal:
        """Quantize quantity to exchange precision."""
        quantize_str = "0." + "0" * self.config.qty_precision
        return qty.quantize(Decimal(quantize_str), rounding=ROUND_HALF_UP)

    def _quantize_price(self, price: Decimal) -> Decimal:
        """Quantize price to exchange precision."""
        quantize_str = "0." + "0" * self.config.price_precision
        return price.quantize(Decimal(quantize_str), rounding=ROUND_HALF_UP)

    def _quantize_notional(self, notional: Decimal) -> Decimal:
        """Quantize notional to 2 decimal places (INR)."""
        return notional.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def _validate_decimal(self, value: Decimal, name: str) -> None:
        """Validate that a Decimal is finite and not NaN."""
        if value.is_nan():
            raise MartingaleCalculationError(f"{name} cannot be NaN")
        if value.is_infinite():
            raise MartingaleCalculationError(f"{name} cannot be infinite")

    def calculate_net_profit_per_unit(self) -> Decimal:
        """
        Calculate net profit per unit notional.

        Entry cost per 1 unit = 1 * (1 + entry_fee)
        Exit proceeds per 1 unit = 1 * (1 + expected_return) * (1 - slippage) * (1 - exit_fee)
        Net profit per unit = Exit proceeds - Entry cost
        """
        entry_cost = Decimal("1") + self.config.entry_fee_rate
        exit_proceeds = (
            (Decimal("1") + self.config.expected_return)
            * (Decimal("1") - self.config.slippage_factor)
            * (Decimal("1") - self.config.exit_fee_rate)
        )
        return exit_proceeds - entry_cost

    def _calculate_stop_loss_loss(self, entry_notional: Decimal, entry_price: Decimal) -> Decimal:
        """
        Calculate the estimated loss if stop-loss is hit for a given notional.

        This accounts for:
        - Entry fee (paid on entry)
        - Price move to stop-loss level (with slippage)
        - Exit fee (paid on stop-loss exit)
        """
        self._validate_decimal(entry_notional, "entry_notional")
        self._validate_decimal(entry_price, "entry_price")

        entry_fee = entry_notional * self.config.entry_fee_rate
        entry_fee = self._quantize_notional(entry_fee)

        entry_quantity = entry_notional / entry_price
        entry_quantity = self._quantize_quantity(entry_quantity)

        # Recalculate notional with quantized quantity
        actual_entry_notional = entry_quantity * entry_price
        actual_entry_notional = self._quantize_notional(actual_entry_notional)

        # Stop-loss exit price with slippage
        stop_loss_price = entry_price * (Decimal("1") - self.config.stop_loss_pct)
        stop_loss_price = self._quantize_price(stop_loss_price)

        # Exit at stop-loss with slippage
        exit_price_with_slippage = stop_loss_price * (Decimal("1") - self.config.slippage_factor)
        exit_notional = entry_quantity * exit_price_with_slippage

        # Exit fee
        exit_fee = exit_notional * self.config.exit_fee_rate
        exit_fee = self._quantize_notional(exit_fee)

        # Actual loss = (entry notional - exit notional) + entry fee + exit fee
        loss = (actual_entry_notional - exit_notional) + entry_fee + exit_fee
        return self._quantize_notional(loss)

    def calculate_level(
        self,
        level: int,
        previous_cumulative_loss: Decimal,
        entry_price: Decimal,
        available_balance: Decimal,
    ) -> LevelCalculation:
        """
        Calculate a single martingale level.

        Args:
            level: The level number (1-based)
            previous_cumulative_loss: Sum of realized losses from previous levels
            entry_price: Current market price for entry
            available_balance: Available capital for this trade

        Returns:
            LevelCalculation with all computed values

        Raises:
            MartingaleCalculationError: If calculation is invalid or exceeds limits
        """
        self._validate_decimal(previous_cumulative_loss, "previous_cumulative_loss")
        self._validate_decimal(entry_price, "entry_price")
        self._validate_decimal(available_balance, "available_balance")

        if level < 1 or level > self.config.max_levels:
            raise MartingaleCalculationError(
                f"Level {level} out of range (1-{self.config.max_levels})"
            )

        if entry_price <= 0:
            raise MartingaleCalculationError("Entry price must be positive")

        if available_balance < 0:
            raise MartingaleCalculationError("Available balance cannot be negative")

        net_profit_per_unit = self.calculate_net_profit_per_unit()

        if net_profit_per_unit <= 0:
            raise MartingaleCalculationError(
                f"Net profit per unit must be positive, got {net_profit_per_unit}. "
                "Check fee rates, slippage, and expected return assumptions."
            )

        # Required net profit = previous losses + target profit
        required_net_profit = previous_cumulative_loss + self.config.target_net_profit

        # Required entry notional
        entry_notional = required_net_profit / net_profit_per_unit
        entry_notional = self._quantize_notional(entry_notional)

        # Check minimum order notional
        if entry_notional < self.config.min_order_notional:
            entry_notional = self.config.min_order_notional
            required_net_profit = entry_notional * net_profit_per_unit

        # Calculate BTC quantity
        entry_quantity = entry_notional / entry_price
        entry_quantity = self._quantize_quantity(entry_quantity)

        # Recalculate notional with quantized quantity
        entry_notional = entry_quantity * entry_price
        entry_notional = self._quantize_notional(entry_notional)

        # Ensure notional is still at least minimum after quantity quantization
        if entry_notional < self.config.min_order_notional:
            # Force slightly higher quantity to exceed min notional
            min_qty = self.config.min_order_notional / entry_price
            entry_quantity = self._quantize_quantity(min_qty + Decimal("0.00000001"))
            entry_notional = entry_quantity * entry_price
            entry_notional = self._quantize_notional(entry_notional)
            required_net_profit = entry_notional * net_profit_per_unit

        # Calculate fees
        entry_fee = entry_notional * self.config.entry_fee_rate
        entry_fee = self._quantize_notional(entry_fee)

        # Total capital required (entry notional + entry fee)
        total_capital_required = entry_notional + entry_fee
        total_capital_required = self._quantize_notional(total_capital_required)

        # Check available balance against TOTAL capital required (notional + fees)
        if total_capital_required > available_balance:
            raise MartingaleCalculationError(
                f"Required capital {total_capital_required} exceeds available balance {available_balance}"
            )

        # Calculate exit target price (expected_return above entry)
        exit_target_price = entry_price * (Decimal("1") + self.config.expected_return)
        exit_target_price = self._quantize_price(exit_target_price)

        # Calculate stop loss price
        stop_loss_price = entry_price * (Decimal("1") - self.config.stop_loss_pct)
        stop_loss_price = self._quantize_price(stop_loss_price)

        # Exit quantity = entry quantity (full position)
        exit_quantity = entry_quantity

        # Calculate exit fee at target price
        exit_notional = exit_quantity * exit_target_price
        exit_fee = exit_notional * self.config.exit_fee_rate
        exit_fee = self._quantize_notional(exit_fee)

        # Expected gross P&L (before fees)
        expected_gross_pnl = (exit_quantity * exit_target_price) - entry_notional

        # Expected net P&L (after fees and slippage)
        expected_exit_proceeds = exit_quantity * exit_target_price * (
            Decimal("1") - self.config.slippage_factor
        )
        expected_net_pnl = expected_exit_proceeds - entry_notional - entry_fee - exit_fee
        expected_net_pnl = self._quantize_notional(expected_net_pnl)

        # Calculate stop-loss estimated loss for this level
        estimated_stop_loss = self._calculate_stop_loss_loss(entry_notional, entry_price)

        return LevelCalculation(
            level=level,
            previous_cumulative_loss=previous_cumulative_loss,
            target_net_profit=self.config.target_net_profit,
            required_net_profit=required_net_profit,
            entry_notional=entry_notional,
            entry_price=entry_price,
            entry_quantity=entry_quantity,
            entry_fee=entry_fee,
            exit_target_price=exit_target_price,
            exit_quantity=exit_quantity,
            exit_fee=exit_fee,
            expected_gross_pnl=self._quantize_notional(expected_gross_pnl),
            expected_net_pnl=expected_net_pnl,
            total_capital_required=total_capital_required,
            stop_loss_price=stop_loss_price,
            estimated_stop_loss=estimated_stop_loss,
        )

    def calculate_all_levels(
        self,
        entry_price: Decimal,
        available_balance: Decimal,
        starting_loss: Decimal = Decimal("0"),
    ) -> list[LevelCalculation]:
        """
        Calculate all 10 levels sequentially.

        Each level's entry notional is calculated based on cumulative ESTIMATED
        stop-loss losses from all previous levels.

        Returns:
            List of LevelCalculation for all 10 levels
        """
        self._validate_decimal(entry_price, "entry_price")
        self._validate_decimal(available_balance, "available_balance")
        self._validate_decimal(starting_loss, "starting_loss")

        levels = []
        cumulative_estimated_loss = starting_loss

        for level in range(1, self.config.max_levels + 1):
            try:
                calc = self.calculate_level(
                    level=level,
                    previous_cumulative_loss=cumulative_estimated_loss,
                    entry_price=entry_price,
                    available_balance=available_balance,
                )
                levels.append(calc)
                # For next level, cumulative loss includes this level's estimated stop-loss loss
                estimated_loss = self._calculate_stop_loss_loss(calc.entry_notional, entry_price)
                cumulative_estimated_loss += estimated_loss
            except MartingaleCalculationError:
                # Mark remaining levels as blocked
                for remaining_level in range(level, self.config.max_levels + 1):
                    levels.append(
                        LevelCalculation(
                            level=remaining_level,
                            previous_cumulative_loss=cumulative_estimated_loss,
                            target_net_profit=self.config.target_net_profit,
                            required_net_profit=Decimal("0"),
                            entry_notional=Decimal("0"),
                            entry_price=entry_price,
                            entry_quantity=Decimal("0"),
                            entry_fee=Decimal("0"),
                            exit_target_price=Decimal("0"),
                            exit_quantity=Decimal("0"),
                            exit_fee=Decimal("0"),
                            expected_gross_pnl=Decimal("0"),
                            expected_net_pnl=Decimal("0"),
                            total_capital_required=Decimal("0"),
                            stop_loss_price=Decimal("0"),
                            estimated_stop_loss=Decimal("0"),
                        )
                    )
                break

        return levels

    def verify_recovery(self, levels: list[LevelCalculation]) -> bool:
        """
        Verify that the calculation is mathematically consistent.

        For each level, required_net_profit should equal previous_cumulative_loss + target_net_profit.
        For blocked levels, required_net_profit should be 0.
        """
        if not levels:
            return False

        for calc in levels:
            if calc.entry_notional > 0:
                expected = calc.previous_cumulative_loss + calc.target_net_profit
                if abs(expected - calc.required_net_profit) > Decimal("0.01"):
                    return False
            else:
                # Blocked level - required should be 0
                if calc.required_net_profit != Decimal("0"):
                    return False

        return True
