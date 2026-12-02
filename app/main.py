import random
from fastapi import FastAPI, HTTPException, Request
import os
import time
from pydantic import BaseModel
import pyotp
from prometheus_client import Counter, make_asgi_app, Histogram

###  Variables
app = FastAPI()
app.mount("/metrics", make_asgi_app())
totp_secret = os.environ["TOTP_SECRET"] 
totp = pyotp.TOTP(totp_secret)
REQUEST_COUNTER = Counter("requests_total", "Total number of API requests", ["endpoint", "status"])
KNOWN_ENDPOINTS = {"/health", "/verify"}
REQUEST_LATENCY = Histogram("request_latency_seconds", "Request latency in seconds", ["endpoint"])
FAIL_RATE = float(os.getenv("FAIL_RATE", 0.0))


###  CLASSES
class VerifyRequest(BaseModel):
    user_id: str
    code: str



### API REQUESTS

# Middleware to count requests
@app.middleware("http")
async def count_requests(request: Request, call_next):
    start = time.perf_counter()
    status = "500"
    try:
        response = await call_next(request)
        status = str(response.status_code)
        return response
    finally:
        latency = time.perf_counter() - start
        path = request.url.path
        if not path.startswith("/metrics"):
            endpoint = path if path in KNOWN_ENDPOINTS else "other"
            REQUEST_COUNTER.labels(endpoint=endpoint, status=status).inc()
            REQUEST_LATENCY.labels(endpoint=endpoint).observe(latency)

# Health checker endpoint
@app.get("/health")
def health_check() -> dict:
    return {"status": "ok"}


# Verifier endpoint
@app.post("/verify")
def verify(request: VerifyRequest) -> dict:
# Simulate failure based on FAIL_RATE
    if FAIL_RATE > 0.0 and random.random() < FAIL_RATE:
        raise HTTPException(status_code=500, detail="Simulated failure")
    is_valid = totp.verify(request.code)
    if not is_valid:
        raise HTTPException(status_code=401, detail="Invalid TOTP code")
    return {"valid": is_valid}


