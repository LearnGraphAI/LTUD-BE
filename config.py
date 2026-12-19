import os
from datetime import timedelta
from dotenv import load_dotenv

load_dotenv()

class Config:
    LOG_LEVEL = os.getenv("LOG_LEVEL")
    HOST = os.getenv("HOST", "127.0.0.1")
    PORT = int(os.getenv("PORT", "5000"))
    SECRET_KEY = os.getenv("SECRET_KEY")

    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")
    OTP_HMAC_KEY = os.getenv("OTP_HMAC_KEY", "")
    OTP_TTL_SECONDS = int(os.getenv("OTP_TTL_SECONDS", "300"))
    OTP_RESEND_COOLDOWN_SECONDS = int(os.getenv("OTP_RESEND_COOLDOWN_SECONDS", "60"))
    OTP_MAX_ATTEMPTS = int(os.getenv("OTP_MAX_ATTEMPTS", "5"))
    OTP_MAX_REQUESTS_PER_EMAIL_HOUR = int(os.getenv("OTP_MAX_REQUESTS_PER_EMAIL_HOUR", "5"))
    OTP_MAX_REQUESTS_PER_IP_HOUR = int(os.getenv("OTP_MAX_REQUESTS_PER_IP_HOUR", "30"))
    OTP_MAX_VERIFY_PER_EMAIL_HOUR = int(os.getenv("OTP_MAX_VERIFY_PER_EMAIL_HOUR", "20"))
    OTP_MAX_VERIFY_PER_IP_HOUR = int(os.getenv("OTP_MAX_VERIFY_PER_IP_HOUR", "100"))
    LOGIN_MAX_PER_EMAIL_15_MIN = int(os.getenv("LOGIN_MAX_PER_EMAIL_15_MIN", "10"))
    LOGIN_MAX_PER_IP_15_MIN = int(os.getenv("LOGIN_MAX_PER_IP_15_MIN", "50"))
    PASSWORD_RESET_TOKEN_TTL_SECONDS = int(os.getenv("PASSWORD_RESET_TOKEN_TTL_SECONDS", "600"))
    JWT_ACCESS_TOKEN_EXPIRES_SECONDS = int(os.getenv("JWT_ACCESS_TOKEN_EXPIRES_SECONDS", "900"))
    JWT_REFRESH_TOKEN_EXPIRES_SECONDS = int(os.getenv("JWT_REFRESH_TOKEN_EXPIRES_SECONDS", "604800"))
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(seconds=JWT_ACCESS_TOKEN_EXPIRES_SECONDS)
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(seconds=JWT_REFRESH_TOKEN_EXPIRES_SECONDS)
    SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
    SMTP_APP_PASSWORD = os.getenv("SMTP_APP_PASSWORD", "")
    SMTP_FROM_EMAIL = os.getenv("SMTP_FROM_EMAIL", "")
    SMTP_FROM_NAME = os.getenv("SMTP_FROM_NAME", "LearnGraph")
    SMTP_TIMEOUT_SECONDS = int(os.getenv("SMTP_TIMEOUT_SECONDS", "10"))

    AI_SERVICE_URL = os.getenv("AI_SERVICE_URL", "http://127.0.0.1:5001").rstrip("/")
    AI_INTERNAL_API_KEY = os.getenv("AI_INTERNAL_API_KEY", "")
    AI_SERVICE_TIMEOUT_SECONDS = int(os.getenv("AI_SERVICE_TIMEOUT_SECONDS", "90"))
    AI_PDF_TIMEOUT_SECONDS = int(os.getenv("AI_PDF_TIMEOUT_SECONDS", "180"))
    DIAGNOSTIC_FRAGILE_MIN = int(os.getenv("DIAGNOSTIC_FRAGILE_MIN", "50"))
    DIAGNOSTIC_MASTERED_MIN = int(os.getenv("DIAGNOSTIC_MASTERED_MIN", "80"))
    TUTOR_MESSAGES_PER_HOUR = int(os.getenv("TUTOR_MESSAGES_PER_HOUR", "60"))
    DIAGNOSTIC_QUIZZES_PER_HOUR = int(os.getenv("DIAGNOSTIC_QUIZZES_PER_HOUR", "60"))
    DIAGNOSTIC_ANSWERS_PER_HOUR = int(os.getenv("DIAGNOSTIC_ANSWERS_PER_HOUR", "360"))

    R2_ACCOUNT_ID = os.getenv("R2_ACCOUNT_ID", "").strip()
    R2_ACCESS_KEY_ID = os.getenv("R2_ACCESS_KEY_ID", "").strip()
    R2_SECRET_ACCESS_KEY = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
    R2_BUCKET_NAME = os.getenv("R2_BUCKET_NAME", "").strip()
    R2_ENDPOINT_URL = os.getenv("R2_ENDPOINT_URL", "").strip().rstrip("/")
    R2_REGION = os.getenv("R2_REGION", "auto").strip() or "auto"
    R2_PRESIGN_UPLOAD_EXPIRES_SECONDS = int(os.getenv("R2_PRESIGN_UPLOAD_EXPIRES_SECONDS", "300"))
    R2_PRESIGN_DOWNLOAD_EXPIRES_SECONDS = int(os.getenv("R2_PRESIGN_DOWNLOAD_EXPIRES_SECONDS", "900"))
    MAX_SCAN_IMAGE_SIZE_BYTES = int(os.getenv("MAX_SCAN_IMAGE_SIZE_BYTES", str(5 * 1024 * 1024)))
    MAX_SCAN_PDF_SIZE_BYTES = int(os.getenv("MAX_SCAN_PDF_SIZE_BYTES", str(20 * 1024 * 1024)))

    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "sqlite:///app.db"
    )

    SQLALCHEMY_TRACK_MODIFICATIONS = False

    REDIS_URL = os.getenv("REDIS_URL", "").strip()
    REDIS_HOST = os.getenv("REDIS_HOST", "127.0.0.1").strip() or "127.0.0.1"
    REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
    REDIS_DB = int(os.getenv("REDIS_DB", "0"))
    REDIS_PASSWORD = os.getenv("REDIS_PASSWORD") or None
    REDIS_KEY_PREFIX = os.getenv("REDIS_KEY_PREFIX", "learngraph").strip() or "learngraph"
    REDIS_DEFAULT_TTL_SECONDS = int(os.getenv("REDIS_DEFAULT_TTL_SECONDS", "300"))
    REDIS_SESSION_TTL_SECONDS = int(os.getenv("REDIS_SESSION_TTL_SECONDS", "604800"))
    REDIS_SOCKET_TIMEOUT_SECONDS = float(os.getenv("REDIS_SOCKET_TIMEOUT_SECONDS", "5"))
    REDIS_SOCKET_CONNECT_TIMEOUT_SECONDS = float(os.getenv("REDIS_SOCKET_CONNECT_TIMEOUT_SECONDS", "5"))

    SWAGGER = {
        "title": "Mobile Application API",
        "description": "Backend API using Python and Flask",
        "version": "1.0.0",
        "uiversion": 3
    }
