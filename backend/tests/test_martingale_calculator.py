"""Tests for MartingaleCalculator."""
import pytest
from decimal import Decimal

from app.services.martingale.calculator import MartingaleCalculator, CalculatorConfig, LevelCalculation
from app.services.martingale.exceptions import MartingaleCalculationError


class TestCalculatorConfig:
    """Tests for CalculatorConfig validation (validated via MartingaleCalculator)."""

    def test_valid_config(self):
        """Test that valid config creates successfully."""
        config = CalculatorConfig()
        assert config.target_net_profit == Decimal("10.00")
        assert config.max_levels == 10

    def test_invalid_target_profit_zero(self):
        """Test that zero target profit raises error."""
        with pytest.raises(MartingaleCalculationError, match="Target net profit must be positive"):
            MartingaleCalculator(CalculatorConfig(target_net_profit=Decimal("0")))

    def test_invalid_target_profit_negative(self):
        """Test that negative target profit raises error."""
        with pytest.raises(MartingaleCalculationError, match="Target net profit must be positive"):
            MartingaleCalculator(CalculatorConfig(target_net_profit=Decimal("-10")))

    def test_invalid_entry_fee_rate(self):
        """Test that invalid entry fee rate raises error."""
        with pytest.raises(MartingaleCalculationError, match="Entry fee rate must be between 0 and 1"):
            MartingaleCalculator(CalculatorConfig(entry_fee_rate=Decimal("1.5")))

    def test_invalid_exit_fee_rate(self):
        """Test that invalid exit fee rate raises error."""
        with pytest.raises(MartingaleCalculationError, match="Exit fee rate must be between 0 and 1"):
            MartingaleCalculator(CalculatorConfig(exit_fee_rate=Decimal("-0.1")))

    def test_invalid_slippage(self):
        """Test that invalid slippage raises error."""
        with pytest.raises(MartingaleCalculationError, match="Slippage factor must be between 0 and 1"):
            MartingaleCalculator(CalculatorConfig(slippage_factor=Decimal("2")))

    def test_invalid_expected_return(self):
        """Test that invalid expected return raises error."""
        with pytest.raises(MartingaleCalculationError, match="Expected return must be positive"):
            MartingaleCalculator(CalculatorConfig(expected_return=Decimal("0")))

    def test_invalid_stop_loss_pct(self):
        """Test that invalid stop loss raises error."""
        with pytest.raises(MartingaleCalculationError, match="Stop loss percentage must be between 0 and 1"):
            MartingaleCalculator(CalculatorConfig(stop_loss_pct=Decimal("1.5")))

    def test_invalid_max_levels(self):
        """Test that invalid max levels raises error."""
        with pytest.raises(MartingaleCalculationError, match="Max levels must be between 1 and 20"):
            MartingaleCalculator(CalculatorConfig(max_levels=25))


class TestMartingaleCalculator:
    """Tests for MartingaleCalculator core calculations."""

    def setup_method(self):
        """Set up calculator with default config."""
        self.calc = MartingaleCalculator()

    def test_net_profit_per_unit_positive(self):
        """Test that net profit per unit is positive with default config."""
        profit = self.calc.calculate_net_profit_per_unit()
        assert profit > 0
        assert abs(profit - Decimal("0.007485505")) < Decimal("0.00000001")

    def test_level_1_calculation(self):
        """Test Level 1 calculation with default parameters."""
        level = self.calc.calculate_level(
            level=1,
            previous_cumulative_loss=Decimal("0"),
            entry_price=Decimal("3000000"),
            available_balance=Decimal("200000"),
        )

        assert level.level == 1
        assert level.previous_cumulative_loss == Decimal("0")
        assert level.target_net_profit == Decimal("10.00")
        assert level.required_net_profit == Decimal("10.00")
        assert level.entry_notional > 0
        assert level.entry_quantity > 0
        assert level.entry_price == Decimal("3000000")
        assert level.exit_target_price == Decimal("3030000")
        assert level.stop_loss_price == Decimal("2985000")
        assert level.total_capital_required > level.entry_notional
        assert level.estimated_stop_loss > 0
        assert abs(level.expected_net_pnl - Decimal("10.00")) < Decimal("0.02")

    def test_level_2_progression(self):
        """Test that Level 2 notional is approximately 2x Level 1 (correct martingale)."""
        l1 = self.calc.calculate_level(1, Decimal("0"), Decimal("3000000"), Decimal("10000000"))
        l2 = self.calc.calculate_level(2, l1.estimated_stop_loss, Decimal("3000000"), Decimal("10000000"))

        ratio = l2.entry_notional / l1.entry_notional
        assert Decimal("1.5") < ratio < Decimal("2.5"), f"Ratio {ratio} not in expected range"

    def test_insufficient_capital_raises_error(self):
        """Test that insufficient capital raises MartingaleCapitalError."""
        with pytest.raises(MartingaleCalculationError, match="exceeds available balance"):
            self.calc.calculate_level(
                level=1,
                previous_cumulative_loss=Decimal("0"),
                entry_price=Decimal("3000000"),
                available_balance=Decimal("100"),
            )

    def test_capital_check_includes_fees(self):
        """Test that capital check includes entry fee."""
        with pytest.raises(MartingaleCalculationError):
            self.calc.calculate_level(1, Decimal("0"), Decimal("3000000"), Decimal("1335.93"))

        level = self.calc.calculate_level(1, Decimal("0"), Decimal("3000000"), Decimal("1337.27"))
        assert level.entry_notional > 0

    def test_zero_entry_price_raises(self):
        """Test that zero entry price raises error."""
        with pytest.raises(MartingaleCalculationError, match="Entry price must be positive"):
            self.calc.calculate_level(1, Decimal("0"), Decimal("0"), Decimal("10000"))

    def test_negative_balance_raises(self):
        """Test that negative balance raises error."""
        with pytest.raises(MartingaleCalculationError, match="Available balance cannot be negative"):
            self.calc.calculate_level(1, Decimal("0"), Decimal("3000000"), Decimal("-100"))

    def test_nan_inputs_raise(self):
        """Test that NaN inputs raise error."""
        with pytest.raises(MartingaleCalculationError, match="cannot be NaN"):
            self.calc.calculate_level(1, Decimal("NaN"), Decimal("3000000"), Decimal("10000"))

        with pytest.raises(MartingaleCalculationError, match="cannot be NaN"):
            self.calc.calculate_level(1, Decimal("0"), Decimal("NaN"), Decimal("10000"))

    def test_infinity_inputs_raise(self):
        """Test that Infinity inputs raise error."""
        with pytest.raises(MartingaleCalculationError, match="cannot be infinite"):
            self.calc.calculate_level(1, Decimal("Infinity"), Decimal("3000000"), Decimal("10000"))

    def test_min_order_notional_enforced(self):
        """Test that minimum order notional is enforced."""
        calc = MartingaleCalculator(CalculatorConfig(target_net_profit=Decimal("0.01")))
        level = calc.calculate_level(1, Decimal("0"), Decimal("3000000"), Decimal("10000"))
        assert level.entry_notional >= Decimal("100.00")
        # When min notional is enforced, required_net_profit is recalculated
        assert level.required_net_profit == level.entry_notional * calc.calculate_net_profit_per_unit()


class TestCalculateAllLevels:
    """Tests for calculate_all_levels method."""

    def setup_method(self):
        """Set up calculator with default config."""
        self.calc = MartingaleCalculator()

    def test_10_levels_with_sufficient_balance(self):
        """Test that all 10 levels are calculated with sufficient balance."""
        levels = self.calc.calculate_all_levels(
            entry_price=Decimal("3000000"),
            available_balance=Decimal("10000000"),
        )

        assert len(levels) == 10
        for level in levels:
            assert level.entry_notional > 0
            assert level.estimated_stop_loss > 0
            assert level.previous_cumulative_loss >= 0

    def test_levels_blocked_when_insufficient_balance(self):
        """Test that levels are blocked when balance insufficient."""
        levels = self.calc.calculate_all_levels(
            entry_price=Decimal("3000000"),
            available_balance=Decimal("200000"),
        )

        allowed = [l for l in levels if l.entry_notional > 0]
        blocked = [l for l in levels if l.entry_notional == 0]

        assert len(allowed) == 8
        assert len(blocked) == 2

        for l in blocked:
            assert l.required_net_profit == Decimal("0")
            assert l.estimated_stop_loss == Decimal("0")

    def test_verify_recovery_valid(self):
        """Test that verify_recovery returns True for valid calculations."""
        levels = self.calc.calculate_all_levels(
            entry_price=Decimal("3000000"),
            available_balance=Decimal("10000000"),
        )
        assert self.calc.verify_recovery(levels) is True

    def test_verify_recovery_blocked_levels(self):
        """Test verify_recovery with blocked levels."""
        levels = self.calc.calculate_all_levels(
            entry_price=Decimal("3000000"),
            available_balance=Decimal("200000"),
        )
        assert self.calc.verify_recovery(levels) is True

    def test_cumulative_losses_increase(self):
        """Test that cumulative estimated losses increase each level."""
        levels = self.calc.calculate_all_levels(
            entry_price=Decimal("3000000"),
            available_balance=Decimal("10000000"),
        )

        prev_cum = Decimal("0")
        for level in levels:
            if level.entry_notional > 0:
                assert level.previous_cumulative_loss >= prev_cum
                prev_cum = level.previous_cumulative_loss + level.estimated_stop_loss


class TestStopLossCalculations:
    """Tests for stop-loss loss calculations."""

    def setup_method(self):
        """Set up calculator with default config."""
        self.calc = MartingaleCalculator()

    def test_stop_loss_loss_is_small(self):
        """Test that stop-loss loss is small (0.5% of notional + fees), not 100%."""
        l1 = self.calc.calculate_level(1, Decimal("0"), Decimal("3000000"), Decimal("10000000"))

        assert l1.estimated_stop_loss < Decimal("20")
        assert l1.estimated_stop_loss > Decimal("5")
        assert l1.estimated_stop_loss < l1.entry_notional / Decimal("50")

    def test_stop_loss_loss_formula(self):
        """Test the stop-loss loss formula manually."""
        l1 = self.calc.calculate_level(1, Decimal("0"), Decimal("3000000"), Decimal("10000000"))
        assert abs(l1.estimated_stop_loss - Decimal("10.01")) < Decimal("0.02")


class TestEdgeCases:
    """Tests for edge cases and boundary conditions."""

    def test_zero_target_profit_raises_in_config(self):
        """Test that zero target profit is caught at config level."""
        with pytest.raises(MartingaleCalculationError):
            MartingaleCalculator(CalculatorConfig(target_net_profit=Decimal("0")))

    def test_net_yield_zero_or_negative_raises(self):
        """Test that config with zero/negative net yield raises at calculation time."""
        config = CalculatorConfig(
            entry_fee_rate=Decimal("0.05"),
            exit_fee_rate=Decimal("0.05"),
            slippage_factor=Decimal("0.05"),
            expected_return=Decimal("0.01"),
        )
        calc = MartingaleCalculator(config)
        with pytest.raises(MartingaleCalculationError, match="Net profit per unit must be positive"):
            calc.calculate_level(1, Decimal("0"), Decimal("3000000"), Decimal("10000000"))

    def test_large_balance_all_levels(self):
        """Test that very large balance allows all 10 levels."""
        calc = MartingaleCalculator()
        levels = calc.calculate_all_levels(
            entry_price=Decimal("3000000"),
            available_balance=Decimal("1000000000000"),
        )

        assert len(levels) == 10
        for level in levels:
            assert level.entry_notional > 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
