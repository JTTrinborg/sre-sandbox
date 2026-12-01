from fastapi import FastAPI, HTTPException
import os
from pydantic import BaseModel
import pyotp

###  Variables
app = FastAPI()
totp_secret = os.environ["TOTP_SECRET"] 
totp = pyotp.TOTP(totp_secret)


###  CLASSES
class VerifyRequest(BaseModel):
    user_id: str
    code: str



### API REQUESTS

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


