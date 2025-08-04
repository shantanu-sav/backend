from fastapi import APIRouter, HTTPException, status, Depends
from datetime import timedelta
from ..schemas.auth import LoginRequest, LoginResponse, UserInfo, RefreshTokenRequest
from app.core.security import (
    verify_credentials, 
    create_access_token, 
    verify_token,
    verify_refresh_token
)
from app.core.config import settings

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/login", response_model=LoginResponse)
async def login(credentials: LoginRequest):
    """
    Login endpoint - returns only access token.
    Use this for authentication.
    """
    if not verify_credentials(credentials.username, credentials.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password"
        )
    
    access_token_expires = timedelta(minutes=settings.access_token_expire_minutes)
    access_token = create_access_token(
        data={"sub": credentials.username}, 
        expires_delta=access_token_expires
    )
    
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_expire_minutes * 60
    }


@router.post("/refresh")
async def refresh_access_token(refresh_request: RefreshTokenRequest):
    """
    Refresh endpoint - only returns new access token.
    Use existing refresh token to get new access token without re-login.
    """
    user_data = verify_refresh_token(refresh_request.refresh_token)
    
    access_token_expires = timedelta(minutes=settings.access_token_expire_minutes)
    new_access_token = create_access_token(
        data={"sub": user_data["username"]}, 
        expires_delta=access_token_expires
    )
    
    return {
        "access_token": new_access_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_expire_minutes * 60
    }


@router.get("/me", response_model=UserInfo)
async def get_current_user(current_user: dict = Depends(verify_token)):
    """
    Get current user information from JWT token.
    Requires Bearer token in Authorization header.
    """
    return {
        "username": current_user["username"],
        "message": f"Hello, {current_user['username']}! You are authenticated."
    }


@router.post("/verify")
async def verify_token_endpoint(current_user: dict = Depends(verify_token)):
    """
    Verify if the provided token is valid.
    """
    return {
        "valid": True,
        "username": current_user["username"],
        "message": "Token is valid"
    }
