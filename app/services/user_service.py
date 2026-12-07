from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.models.user import User
from app.schemas.user import UserCreate, UserLogin


def create_user(db: Session, user_data: UserCreate) -> User:
    new_user = User(
        full_name=user_data.full_name,
        email=user_data.email,
        hashed_password=hash_password(user_data.password),
    )

    # Save user to database
    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    return new_user


def authenticate_user(db: Session, credentials: UserLogin) -> User | None:
    user = db.query(User).filter(User.email == credentials.email).first()

    if not user:
        return None

    if not verify_password(credentials.password, user.hashed_password):
        return None

    if not user.is_active:
        return None

    return user
