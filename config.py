import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key")
    BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:5000")
    ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
    ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")

    DARAJA_ENV = os.getenv("DARAJA_ENV", "sandbox").lower()
    MPESA_CONSUMER_KEY = os.getenv("MPESA_CONSUMER_KEY", "")
    MPESA_CONSUMER_SECRET = os.getenv("MPESA_CONSUMER_SECRET", "")
    MPESA_SHORTCODE = os.getenv("MPESA_SHORTCODE", "174379")
    MPESA_PASSKEY = os.getenv("MPESA_PASSKEY", "")
    MPESA_CALLBACK_PATH = os.getenv("MPESA_CALLBACK_PATH", "/api/mpesa/callback")

    BUSINESS_NAME = os.getenv("BUSINESS_NAME", "Kentech Data Solutions")
    RECEIVING_TILL = os.getenv("RECEIVING_TILL", "5389058")

    INSTANCE_DIR = "instance"
    DB_PATH = os.path.join(INSTANCE_DIR, "kentech.db")

    @property
    def mpesa_callback_url(self):
        return f"{self.BASE_URL.rstrip('/')}{self.MPESA_CALLBACK_PATH}"

    @property
    def stk_push_url(self):
        if self.DARAJA_ENV == "production":
            return "https://api.safaricom.co.ke/mpesa/stkpush/v1/processrequest"
        return "https://sandbox.safaricom.co.ke/mpesa/stkpush/v1/processrequest"

    @property
    def token_url(self):
        if self.DARAJA_ENV == "production":
            return "https://api.safaricom.co.ke/oauth/v1/generate?grant_type=client_credentials"
        return "https://sandbox.safaricom.co.ke/oauth/v1/generate?grant_type=client_credentials"
