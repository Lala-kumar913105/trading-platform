"""Tests for Martingale State Machine."""
import pytest
from decimal import Decimal
from uuid import uuid4

from app.core.database import Base
from tests.conftest import TestSessionLocal as SessionLocal, test_engine as engine
from app.models.user import User
from app.models.martingale import MartingaleState, MartingaleStatus, MartingaleTrade
from app.services.martingale.calculator import MartingaleCalculator
from app.services.martingale.recovery_manager import RecoveryManager
from app.services.martingale.exceptions import MartingaleStateError, MartingaleCapitalError


class TestStateMachine:
    """Tests for state machine transitions."""

    @classmethod
    def setup_class(cls):
        """Set up database for testing."""
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)

    def setup_method(self):
        """Set up fresh database session for each test."""
        self.db = SessionLocal()
        self.user = self.db.query(User).first()
        if not self.user:
            self.user = User(name="Test User", email=f"test_{uuid4()}@example.com", password_hash="foo")
            self.db.add(self.user)
            self.db.commit()

        self.calc = MartingaleCalculator()
        self.manager = RecoveryManager(self.db, self.calc)

    def teardown_method(self):
        """Clean up after each test."""
        self.db.rollback()
        self.db.close()

    def test_idle_to_active(self):
        """Test IDLE -> ACTIVE transition."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        assert state.status == MartingaleStatus.IDLE

        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("200000"))
        assert state.status == MartingaleStatus.ACTIVE
        assert state.current_level == 1
        assert state.started_at is not None

    def test_active_to_completed(self):
        """Test ACTIVE -> COMPLETED on successful recovery."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))

        state, _ = self.manager.advance_level(state, Decimal("10"), Decimal("3000000"), Decimal("10000000"))
        state = self.manager.complete_cycle(state, Decimal("50"))

        assert state.status == MartingaleStatus.COMPLETED
        assert state.completed_at is not None

    def test_active_to_blocked_max_levels(self):
        """Test ACTIVE -> BLOCKED when max levels reached (Level 10 failure)."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", max_levels=3, mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))

        state, _ = self.manager.advance_level(state, Decimal("10"), Decimal("3000000"), Decimal("10000000"))
        state, _ = self.manager.advance_level(state, Decimal("20"), Decimal("3000000"), Decimal("10000000"))

        with pytest.raises(MartingaleCapitalError, match="Maximum recovery levels reached"):
            self.manager.advance_level(state, Decimal("40"), Decimal("3000000"), Decimal("10000000"))

        self.db.refresh(state)
        assert state.status == MartingaleStatus.BLOCKED
        assert state.completed_at is not None

    def test_active_to_blocked_capital_limit(self):
        """Test that capital limit is enforced during start_cycle (raises error, state remains IDLE)."""
        # Create a new user for this test
        user2 = User(name="Test User 2", email=f"test2_{uuid4()}@example.com", password_hash="foo")
        self.db.add(user2)
        self.db.commit()

        state = self.manager.create_cycle(
            user2.id, "BTCINR", mode="PAPER", max_capital=Decimal("1000")  # Less than level 1 requirement
        )

        with pytest.raises(MartingaleCapitalError):
            self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))

        # State should remain IDLE since transition to BLOCKED is invalid from IDLE before ACTIVE
        self.db.refresh(state)
        assert state.status == MartingaleStatus.IDLE
        # The API layer is responsible for blocking such cycles externally

    def test_active_to_stopped(self):
        """Test ACTIVE -> STOPPED on manual stop."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))

        state = self.manager.stop_cycle(state, "User requested stop")

        assert state.status == MartingaleStatus.STOPPED
        assert state.completed_at is not None

    def test_blocked_to_stopped(self):
        """Test BLOCKED -> STOPPED."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", max_levels=3, mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))
        state, _ = self.manager.advance_level(state, Decimal("10"), Decimal("3000000"), Decimal("10000000"))
        state, _ = self.manager.advance_level(state, Decimal("20"), Decimal("3000000"), Decimal("10000000"))

        with pytest.raises(MartingaleCapitalError):
            self.manager.advance_level(state, Decimal("40"), Decimal("3000000"), Decimal("10000000"))

        self.db.refresh(state)
        assert state.status == MartingaleStatus.BLOCKED

        state = self.manager.stop_cycle(state, "Stop after blocked")
        assert state.status == MartingaleStatus.STOPPED

    def test_completed_to_idle_reset(self):
        """Test COMPLETED -> IDLE via reset_to_idle."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))
        state, _ = self.manager.advance_level(state, Decimal("10"), Decimal("3000000"), Decimal("10000010"))
        state = self.manager.complete_cycle(state, Decimal("50"))
        assert state.status == MartingaleStatus.COMPLETED

        new_state = self.manager.reset_to_idle(state)
        assert new_state.status == MartingaleStatus.IDLE
        assert new_state.current_level == 0
        assert new_state.cycle_id != state.cycle_id

    def test_stopped_to_idle_reset(self):
        """Test STOPPED -> IDLE via reset_to_idle."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))
        state = self.manager.stop_cycle(state, "Test stop")
        assert state.status == MartingaleStatus.STOPPED

        new_state = self.manager.reset_to_idle(state)
        assert new_state.status == MartingaleStatus.IDLE

    def test_blocked_to_idle_reset(self):
        """Test BLOCKED -> IDLE via reset_to_idle."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", max_levels=3, mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))
        state, _ = self.manager.advance_level(state, Decimal("10"), Decimal("3000000"), Decimal("10000000"))
        state, _ = self.manager.advance_level(state, Decimal("20"), Decimal("3000000"), Decimal("10000000"))

        with pytest.raises(MartingaleCapitalError):
            self.manager.advance_level(state, Decimal("40"), Decimal("3000000"), Decimal("10000000"))

        self.db.refresh(state)
        assert state.status == MartingaleStatus.BLOCKED

        new_state = self.manager.reset_to_idle(state)
        assert new_state.status == MartingaleStatus.IDLE

    def test_invalid_transition_idle_to_completed(self):
        """Test that IDLE -> COMPLETED is invalid."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        with pytest.raises(MartingaleStateError, match="Cannot complete cycle"):
            self.manager.complete_cycle(state, Decimal("10"))

    def test_invalid_transition_blocked_to_active(self):
        """Test that BLOCKED -> ACTIVE directly is invalid."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", max_levels=3, mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))
        state, _ = self.manager.advance_level(state, Decimal("10"), Decimal("3000000"), Decimal("10000000"))
        state, _ = self.manager.advance_level(state, Decimal("20"), Decimal("3000000"), Decimal("10000000"))

        with pytest.raises(MartingaleCapitalError):
            self.manager.advance_level(state, Decimal("40"), Decimal("3000000"), Decimal("10000000"))

        self.db.refresh(state)
        assert state.status == MartingaleStatus.BLOCKED

        with pytest.raises(MartingaleStateError, match="Cannot start cycle"):
            self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))


class TestCompleteCycleValidation:
    """Tests for complete_cycle profit validation."""

    @classmethod
    def setup_class(cls):
        """Set up database for testing."""
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)

    def setup_method(self):
        """Set up fresh database session for each test."""
        self.db = SessionLocal()
        self.user = self.db.query(User).first()
        if not self.user:
            self.user = User(name="Test User", email=f"test_{uuid4()}@example.com", password_hash="foo")
            self.db.add(self.user)
            self.db.commit()

        self.calc = MartingaleCalculator()
        self.manager = RecoveryManager(self.db, self.calc)

    def teardown_method(self):
        """Clean up after each test."""
        self.db.rollback()
        self.db.close()

    def test_complete_cycle_sufficient_profit(self):
        """Test complete_cycle with sufficient profit."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))
        state, _ = self.manager.advance_level(state, Decimal("10"), Decimal("3000000"), Decimal("10000000"))
        state = self.manager.complete_cycle(state, Decimal("25"))
        assert state.status == MartingaleStatus.COMPLETED

    def test_complete_cycle_insufficient_profit(self):
        """Test complete_cycle with insufficient profit raises error."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))
        state, _ = self.manager.advance_level(state, Decimal("10"), Decimal("3000000"), Decimal("10000000"))
        with pytest.raises(MartingaleStateError, match="insufficient to cover required"):
            self.manager.complete_cycle(state, Decimal("15"))


class TestConfigurationPreservation:
    """Tests that cycle configuration is preserved."""

    @classmethod
    def setup_class(cls):
        """Set up database for testing."""
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)

    def setup_method(self):
        """Set up fresh database session for each test."""
        self.db = SessionLocal()
        self.user = self.db.query(User).first()
        if not self.user:
            self.user = User(name="Test User", email=f"test_{uuid4()}@example.com", password_hash="foo")
            self.db.add(self.user)
            self.db.commit()

        self.calc = MartingaleCalculator()
        self.manager = RecoveryManager(self.db, self.calc)

    def teardown_method(self):
        """Clean up after each test."""
        self.db.rollback()
        self.db.close()

    def test_config_preserved_on_start(self):
        """Test that config is preserved when starting cycle."""
        custom_profit = Decimal("25.00")
        custom_fee = Decimal("0.002")

        state = self.manager.create_cycle(
            self.user.id, "BTCINR", mode="PAPER",
            target_profit=custom_profit,
            entry_fee_rate=custom_fee
        )
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))

        assert state.target_profit_per_level == custom_profit
        assert state.entry_fee_rate == custom_fee

    def test_config_preserved_on_advance(self):
        """Test that config is preserved when advancing level."""
        custom_profit = Decimal("25.00")

        state = self.manager.create_cycle(
            self.user.id, "BTCINR", mode="PAPER",
            target_profit=custom_profit
        )
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))
        state, _ = self.manager.advance_level(state, Decimal("10"), Decimal("3000000"), Decimal("10000000"))

        assert state.target_profit_per_level == custom_profit

    def test_config_preserved_on_reset(self):
        """Test that config is preserved when resetting to IDLE."""
        custom_profit = Decimal("25.00")
        custom_fee = Decimal("0.002")
        custom_slippage = Decimal("0.001")

        state = self.manager.create_cycle(
            self.user.id, "BTCINR", mode="PAPER",
            target_profit=custom_profit,
            entry_fee_rate=custom_fee,
            slippage_factor=custom_slippage
        )
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))
        state = self.manager.stop_cycle(state, "Test")

        new_state = self.manager.reset_to_idle(state)

        assert new_state.target_profit_per_level == custom_profit
        assert new_state.entry_fee_rate == custom_fee
        assert new_state.slippage_factor == custom_slippage
        assert new_state.mode == "PAPER"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
