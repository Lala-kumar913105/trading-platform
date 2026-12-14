from sqlalchemy.orm import Session

from app.core.security import decrypt_secret, encrypt_secret
from app.models.exchange_account import ExchangeAccount
from app.models.user import User
from app.schemas.exchange import ExchangeConnectRequest


def connect_exchange(db: Session, user: User, payload: ExchangeConnectRequest) -> ExchangeAccount:
    """Store exchange API credentials encrypted with Fernet (AES-128)."""
    account = db.query(ExchangeAccount).filter(ExchangeAccount.user_id == user.id).first()
    encrypted_key = encrypt_secret(payload.api_key)
    encrypted_secret = encrypt_secret(payload.api_secret)

    if account:
        account.exchange_name = payload.exchange_name.lower()
        account.api_key_encrypted = encrypted_key
        account.api_secret_encrypted = encrypted_secret
        account.encryption_version = 1  # Fernet
        account.is_active = True
    else:
        account = ExchangeAccount(
            user_id=user.id,
            exchange_name=payload.exchange_name.lower(),
            api_key_encrypted=encrypted_key,
            api_secret_encrypted=encrypted_secret,
            encryption_version=1,  # Fernet
            is_active=True,
        )
        db.add(account)

    db.commit()
    db.refresh(account)
    return account


def get_exchange_credentials(db: Session, user: User) -> tuple[str, str] | None:
    """Retrieve and decrypt exchange API credentials for internal use only."""
    account = db.query(ExchangeAccount).filter(ExchangeAccount.user_id == user.id).first()
    if not account or not account.is_active:
        return None
    try:
        api_key = decrypt_secret(account.api_key_encrypted)
        api_secret = decrypt_secret(account.api_secret_encrypted)
        return api_key, api_secret
    except Exception:
        # Decryption failed - likely wrong encryption version or corrupted data
        return None


def get_exchange_status(db: Session, user: User) -> ExchangeAccount | None:
    return db.query(ExchangeAccount).filter(ExchangeAccount.user_id == user.id).first()
