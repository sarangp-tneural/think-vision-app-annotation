from fastapi import APIRouter, Depends

from ..deps import current_user
from ..models import User

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me")
def me(user: User = Depends(current_user)):
    """Who this ThinkVision login is in Verify. There is no login here: people sign in to ThinkVision."""
    return {"id": user.id, "email": user.email}
