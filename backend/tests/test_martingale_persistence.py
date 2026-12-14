"""Tests for Martingale Trade Persistence."""
import pytest
from decimal import Decimal
from uuid import uuid4

from app.core.database import Base
from tests.conftest import TestSessionLocal as SessionLocal, test_engine as engine
from app.models.user import User
from app.models.martingale import MartingaleState, MartingaleStatus, MartingaleTrade, MartingaleTradeStatus
from app.services.martingale.calculator import MartingaleCalculator
from app.services.martingale.recovery_manager import RecoveryManager


class TestTradePersistence:
    """Tests for MartingaleTrade persistence."""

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

    def test_trade_created_on_start(self):
        """Test that MartingaleTrade is created when starting cycle."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("200000"))

        trades = self.db.query(MartingaleTrade).filter(MartingaleTrade.state_id == state.id).all()
        assert len(trades) == 1
        assert trades[0].level == 1
        assert trades[0].status == MartingaleTradeStatus.PENDING
        assert trades[0].planned_quantity > 0

    def test_trade_created_on_advance(self):
        """Test that MartingaleTrade is created when advancing level."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))

        state, _ = self.manager.advance_level(state, Decimal("10"), Decimal("3000000"), Decimal("10000000"))

        trades = self.db.query(MartingaleTrade).filter(MartingaleTrade.state_id == state.id).all()
        assert len(trades) == 2
        assert trades[0].level == 1
        assert trades[1].level == 2

    def test_trade_data_matches_calculation(self):
        """Test that trade data matches LevelCalculation."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))

        trades = self.db.query(MartingaleTrade).filter(MartingaleTrade.state_id == state.id).all()
        trade = trades[0]

        assert trade.planned_entry_price == state.entry_price
        assert trade.planned_quantity == state.entry_quantity
        assert trade.planned_exit_price == state.exit_target_price
        # entry_fee is stored as the actual fee amount, not calculated from rate
        assert trade.entry_fee == Decimal("1.34")  # Pre-calculated fee for level 1

    def test_trade_history_query(self):
        """Test that cycle history includes all trades."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))

        state, _ = self.manager.advance_level(state, Decimal("10"), Decimal("3000000"), Decimal("10000000"))
        state, _ = self.manager.advance_level(state, Decimal("20"), Decimal("3000000"), Decimal("10000000"))

        trades = self.db.query(MartingaleTrade).filter(
            MartingaleTrade.state_id == state.id
        ).order_by(MartingaleTrade.level).all()

        assert len(trades) == 3
        assert trades[0].level == 1
        assert trades[1].level == 2
        assert trades[2].level == 3

    def test_decimal_precision_preserved(self):
        """Test that Decimal precision is preserved in database."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))

        trades = self.db.query(MartingaleTrade).filter(MartingaleTrade.state_id == state.id).all()
        trade = trades[0]

        qty_str = str(trade.planned_quantity)
        decimal_places = len(qty_str.split('.')[-1]) if '.' in qty_str else 0
        assert decimal_places <= 8

        price_str = str(trade.planned_entry_price)
        decimal_places = len(price_str.split('.')[-1]) if '.' in price_str else 0
        assert decimal_places <= 8

    def test_transaction_rollback_on_error(self):
        """Test that trade is not persisted if advance_level fails."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", max_levels=2, mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))

        state, _ = self.manager.advance_level(state, Decimal("10"), Decimal("3000000"), Decimal("10000000"))

        from app.services.martingale.exceptions import MartingaleCapitalError
        try:
            self.manager.advance_level(state, Decimal("20"), Decimal("3000000"), Decimal("10000000"))
        except MartingaleCapitalError:
            pass

        self.db.refresh(state)
        trades = self.db.query(MartingaleTrade).filter(MartingaleTrade.state_id == state.id).all()
        assert len(trades) == 2


class TestProcessRestartPersistence:
    """Tests for persistence across process restarts."""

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

    def test_state_persists_after_commit(self):
        """Test that state persists after db commit and new session."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))
        cycle_id = state.cycle_id
        current_level = state.current_level
        self.db.commit()

        new_db = SessionLocal()
        try:
            restored = new_db.query(MartingaleState).filter(
                MartingaleState.cycle_id == cycle_id
            ).first()
            assert restored is not None
            assert restored.current_level == current_level
            assert restored.status == MartingaleStatus.ACTIVE
        finally:
            new_db.close()

    def test_trades_persist_after_commit(self):
        """Test that trades persist after db commit and new session."""
        state = self.manager.create_cycle(self.user.id, "BTCINR", mode="PAPER")
        state = self.manager.start_cycle(state, Decimal("3000000"), Decimal("10000000"))
        state, _ = self.manager.advance_level(state, Decimal("10"), Decimal("3000000"), Decimal("10000010"))
        state_id = state.id
        self.db.commit()

        new_db = SessionLocal()
        try:
            trades = new_db.query(MartingaleTrade).filter(
                MartingaleTrade.state_id == state_id
            ).all()
            assert len(trades) == 2
        finally:
            new_db.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
