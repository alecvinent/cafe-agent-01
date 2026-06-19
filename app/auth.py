from fastapi import Header, HTTPException

from app.config import settings


async def verify_api_key(x_api_key: str = Header(None)) -> str:
    if not settings.api_key:
        return x_api_key or ""
    if not x_api_key:
        raise HTTPException(status_code=401, detail="Missing API key")
    if x_api_key != settings.api_key:
        raise HTTPException(status_code=403, detail="Invalid API key")
    return x_api_key
