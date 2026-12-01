from fastapi import FastAPI, HTTPException, Request
import os
from pydantic import BaseModel
import pyotp
from prometheus_client import Counter, make_asgi_app

###  Variables
app = FastAPI()
app.mount("/metrics", make_asgi_app())
totp_secret = os.environ["TOTP_SECRET"] 
totp = pyotp.TOTP(totp_secret)
REQUEST_COUNTER = Counter("requests_total", "Total number of API requests", ["endpoint", "status"])
KNOWN_ENDPOINTS = {"/health", "/verify"}

###  CLASSES
class VerifyRequest(BaseModel):
    user_id: str
    code: str



### API REQUESTS

# Middleware to count requests
@app.middleware("http")
async def count_requests(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if not path.startswith("/metrics"):
        if path in KNOWN_ENDPOINTS:
            REQUEST_COUNTER.labels(endpoint=path, status=str(response.status_code)).inc()
        else:
            REQUEST_COUNTER.labels(endpoint="other", status=str(response.status_code)).inc()
    return response

# Health checker endpoint
@app.get("/health")
def health_check() -> dict:
    return {"status": "ok"}


# Verifier endpoint
@app.post("/verify")
def verify(request: VerifyRequest) -> dict:
    is_valid = totp.verify(request.code)
    if not is_valid:
        raise HTTPException(status_code=401, detail="Invalid TOTP code")
    return {"valid": is_valid}


