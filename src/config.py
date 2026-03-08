# -*- coding: utf-8 -*-
import os
import logging

logger = logging.getLogger(__name__)

class Config:
    TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
    TELEGRAM_CHAT_ID = int(os.getenv("TELEGRAM_CHAT_ID", 0))
    YC_KEY_FILE = os.getenv("YC_SERVICE_ACCOUNT_KEY_FILE", "/app/keys/authorized_key.json")
    YC_CLOUD_ID = os.getenv("YC_CLOUD_ID")
    CONFIRMATION_WORD = os.getenv("CONFIRMATION_WORD", "???????_???????????")
    ADMIN_USER_ID = int(os.getenv("ADMIN_USER_ID", 0))
    BOT_MODE = os.getenv("BOT_MODE", "daemon")
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
    DATABASE_PATH = os.getenv("DATABASE_PATH", "/app/data/metrics.db")
    COLLECTOR_INTERVAL = int(os.getenv("COLLECTOR_INTERVAL", 60))
    ANALYSIS_DAYS = int(os.getenv("ANALYSIS_DAYS", 7))
    METRICS_HOURS = ANALYSIS_DAYS * 24
    OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://ollama:11434")
    OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:1b")
    LOW_LOAD_THRESHOLD = float(os.getenv("LOW_LOAD_THRESHOLD", 5.0))
    HIGH_LOAD_THRESHOLD = float(os.getenv("HIGH_LOAD_THRESHOLD", 90.0))
    
    @classmethod
    def validate(cls):
        required = ["TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID"]
        missing = [var for var in required if not os.getenv(var)]
        
        if missing:
            raise ValueError(f"Missing required variables: {', '.join(missing)}")
        
        if not cls.YC_CLOUD_ID:
            logger.warning("YC_CLOUD_ID not set. Folder listing may fail.")
        
        if cls.ADMIN_USER_ID == 0:
            logger.warning("ADMIN_USER_ID not set. Resource deletion will be unavailable.")
        
        db_dir = os.path.dirname(cls.DATABASE_PATH)
        if not os.path.exists(db_dir):
            os.makedirs(db_dir, exist_ok=True)
        
        logger.info("Configuration loaded successfully")
        logger.info(f"  TELEGRAM_CHAT_ID: {cls.TELEGRAM_CHAT_ID}")
        logger.info(f"  YC_CLOUD_ID: {cls.YC_CLOUD_ID}")
        logger.info(f"  ADMIN_USER_ID: {cls.ADMIN_USER_ID}")
        logger.info(f"  COLLECTOR_INTERVAL: {cls.COLLECTOR_INTERVAL}s")
        logger.info(f"  ANALYSIS_DAYS: {cls.ANALYSIS_DAYS}d")
        logger.info(f"  OLLAMA_MODEL: {cls.OLLAMA_MODEL}")
        return True