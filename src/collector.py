# -*- coding: utf-8 -*-
import logging
import time
import signal
from datetime import datetime
from config import Config
from database import MetricsDatabase
from yc_client import YCClient

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=getattr(logging, Config.LOG_LEVEL),
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('/app/logs/collector.log', encoding='utf-8')
    ]
)
logger = logging.getLogger(__name__)

running = True

def signal_handler(sig, frame):
    global running
    logger.info("Получен сигнал завершения")
    running = False

def main():
    global running
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    logger.info("Запуск сборщика метрик...")
    logger.info(f"Интервал: {Config.COLLECTOR_INTERVAL}с")
    
    Config.validate()
    db = MetricsDatabase(Config.DATABASE_PATH)
    yc = YCClient(Config.YC_KEY_FILE, Config.YC_CLOUD_ID)
    
    iteration = 0
    last_cleanup = datetime.utcnow()
    
    while running:
        try:
            iteration += 1
            logger.info(f"=== Итерация {iteration} ===")
            start_time = datetime.utcnow()
            
            # Сбор метрик
            instances = yc.get_all_instances_with_metrics()
            logger.info(f"Найдено ВМ: {len(instances)}")
            
            saved_count = 0
            for vm in instances:
                try:
                    db.save_vm_metrics(
                        instance_id=vm['instance_id'],
                        instance_name=vm['instance_name'],
                        folder_id=vm['folder_id'],
                        folder_name=vm['folder_name'],
                        cpu_avg=vm['cpu_avg'],
                        cpu_max=vm['cpu_max'],
                        ram_avg=vm['ram_avg'],
                        ram_max=vm['ram_max'],
                        network_in_mb=vm['network_in_mb'],
                        network_out_mb=vm['network_out_mb']
                    )
                    saved_count += 1
                except Exception as e:
                    logger.error(f"Ошибка сохранения {vm['instance_id']}: {e}")
            
            logger.info(f"Сохранено метрик: {saved_count}")
            
            # Автоочистка старых метрик (раз в 24 часа)
            if (datetime.utcnow() - last_cleanup).total_seconds() > 86400:
                db.cleanup_old_metrics(days=30)
                last_cleanup = datetime.utcnow()
            
            elapsed = (datetime.utcnow() - start_time).total_seconds()
            sleep_time = max(0, Config.COLLECTOR_INTERVAL - elapsed)
            
            logger.info(f"Сбор за {elapsed:.1f}с. Сон {sleep_time:.1f}с")
            
            if sleep_time > 0 and running:
                time.sleep(sleep_time)
                
        except Exception as e:
            logger.error(f"Критическая ошибка: {e}", exc_info=True)
            if running:
                time.sleep(60)
    
    logger.info("Сборщик остановлен")

if __name__ == '__main__':
    main()