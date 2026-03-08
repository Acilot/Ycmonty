# -*- coding: utf-8 -*-
import asyncio
import logging
import sqlite3
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Tuple
from contextlib import contextmanager
from config import Config

logger = logging.getLogger(__name__)


class MetricsDatabase:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._init_database()
    
    @contextmanager
    def get_connection(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception as e:
            conn.rollback()
            logger.error(f"Ошибка транзакции БД: {e}")
            raise
        finally:
            conn.close()
    
    def _init_database(self):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS vm_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    instance_id TEXT NOT NULL,
                    instance_name TEXT,
                    folder_id TEXT NOT NULL,
                    folder_name TEXT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                    cpu_avg REAL,
                    cpu_max REAL,
                    ram_avg REAL,
                    ram_max REAL,
                    network_in_mb REAL,
                    network_out_mb REAL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS resources (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    resource_id TEXT UNIQUE NOT NULL,
                    resource_name TEXT,
                    resource_type TEXT NOT NULL,
                    folder_id TEXT NOT NULL,
                    folder_name TEXT,
                    status TEXT DEFAULT 'active',
                    last_seen DATETIME DEFAULT CURRENT_TIMESTAMP,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS recommendations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    resource_id TEXT NOT NULL,
                    recommendation_text TEXT,
                    confidence_score REAL,
                    action_type TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_vm_metrics_instance 
                ON vm_metrics(instance_id, timestamp)
            ''')
            
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_vm_metrics_timestamp 
                ON vm_metrics(timestamp)
            ''')
            
            logger.info("База данных инициализирована")
    
    def save_vm_metrics(self, instance_id: str, instance_name: str,
                       folder_id: str, folder_name: str,
                       cpu_avg: Optional[float], cpu_max: Optional[float],
                       ram_avg: Optional[float], ram_max: Optional[float],
                       network_in_mb: Optional[float], network_out_mb: Optional[float]):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO vm_metrics 
                (instance_id, instance_name, folder_id, folder_name,
                 cpu_avg, cpu_max, ram_avg, ram_max, network_in_mb, network_out_mb)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (instance_id, instance_name, folder_id, folder_name,
                  cpu_avg, cpu_max, ram_avg, ram_max, network_in_mb, network_out_mb))
            
            cursor.execute('''
                INSERT OR REPLACE INTO resources 
                (resource_id, resource_name, resource_type, folder_id, folder_name, 
                 last_seen, updated_at)
                VALUES (?, ?, 'compute', ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            ''', (instance_id, instance_name, folder_id, folder_name))
        
        logger.debug(f"Сохранены метрики для ВМ {instance_id}: CPU={cpu_avg}")
    
    def get_historical_metrics(self, instance_id: str, days: int = 7) -> List[Dict]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cutoff_date = datetime.utcnow() - timedelta(days=days)
            
            cursor.execute('''
                SELECT timestamp, cpu_avg, cpu_max, ram_avg, ram_max,
                       network_in_mb, network_out_mb
                FROM vm_metrics
                WHERE instance_id = ? AND timestamp >= ?
                ORDER BY timestamp ASC
            ''', (instance_id, cutoff_date.isoformat()))
            
            rows = cursor.fetchall()
            return [dict(row) for row in rows]
    
    def get_resources_for_analysis(self, days: int = 7) -> List[Dict]:
        """ИСПРАВЛЕНО: Правильный запрос агрегированных метрик"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cutoff_date = datetime.utcnow() - timedelta(days=days)
            
            # Исправленный запрос — берём ПОСЛЕДНИЕ метрики для каждого ресурса
            cursor.execute('''
                SELECT 
                    r.resource_id,
                    r.resource_name,
                    r.resource_type,
                    r.folder_id,
                    r.folder_name,
                    m.cpu_avg,
                    m.cpu_max,
                    m.ram_avg,
                    m.ram_max,
                    m.network_in_mb,
                    m.network_out_mb
                FROM resources r
                INNER JOIN (
                    SELECT instance_id, MAX(timestamp) as max_ts
                    FROM vm_metrics
                    WHERE timestamp >= ?
                    GROUP BY instance_id
                ) latest ON r.resource_id = latest.instance_id
                INNER JOIN vm_metrics m ON m.instance_id = m.instance_id AND m.timestamp = latest.max_ts
                WHERE r.resource_type = 'compute' AND r.status = 'active'
                ORDER BY r.folder_name, r.resource_name
            ''', (cutoff_date.isoformat(),))
            
            # Исправление: правильный JOIN
            cursor.execute('''
                SELECT 
                    r.resource_id,
                    r.resource_name,
                    r.resource_type,
                    r.folder_id,
                    r.folder_name,
                    (SELECT cpu_avg FROM vm_metrics WHERE instance_id = r.resource_id AND timestamp >= ? ORDER BY timestamp DESC LIMIT 1) as cpu_avg,
                    (SELECT cpu_max FROM vm_metrics WHERE instance_id = r.resource_id AND timestamp >= ? ORDER BY timestamp DESC LIMIT 1) as cpu_max,
                    (SELECT ram_avg FROM vm_metrics WHERE instance_id = r.resource_id AND timestamp >= ? ORDER BY timestamp DESC LIMIT 1) as ram_avg,
                    (SELECT ram_max FROM vm_metrics WHERE instance_id = r.resource_id AND timestamp >= ? ORDER BY timestamp DESC LIMIT 1) as ram_max,
                    (SELECT network_in_mb FROM vm_metrics WHERE instance_id = r.resource_id AND timestamp >= ? ORDER BY timestamp DESC LIMIT 1) as network_in_mb,
                    (SELECT network_out_mb FROM vm_metrics WHERE instance_id = r.resource_id AND timestamp >= ? ORDER BY timestamp DESC LIMIT 1) as network_out_mb
                FROM resources r
                WHERE r.resource_type = 'compute' AND r.status = 'active'
                ORDER BY r.folder_name, r.resource_name
            ''', (
                cutoff_date.isoformat(), cutoff_date.isoformat(),
                cutoff_date.isoformat(), cutoff_date.isoformat(),
                cutoff_date.isoformat(), cutoff_date.isoformat()
            ))
            
            results = []
            for row in cursor.fetchall():
                row_dict = dict(row)
                # Преобразуем None в 0 для отображения
                row_dict['cpu_avg'] = row_dict['cpu_avg'] if row_dict['cpu_avg'] is not None else 0.0
                row_dict['cpu_max'] = row_dict['cpu_max'] if row_dict['cpu_max'] is not None else 0.0
                row_dict['ram_avg'] = row_dict['ram_avg'] if row_dict['ram_avg'] is not None else 0.0
                row_dict['ram_max'] = row_dict['ram_max'] if row_dict['ram_max'] is not None else 0.0
                results.append(row_dict)
            
            logger.info(f"Получено {len(results)} ресурсов для анализа")
            return results
    
    def get_all_resources(self) -> List[Dict]:
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                SELECT resource_id, resource_name, resource_type, 
                       folder_id, folder_name, status, last_seen
                FROM resources
                WHERE status = 'active'
                ORDER BY folder_name, resource_name
            ''')
            return [dict(row) for row in cursor.fetchall()]
    
    def save_recommendation(self, resource_id: str, recommendation_text: str,
                           confidence_score: float, action_type: str):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO recommendations 
                (resource_id, recommendation_text, confidence_score, action_type)
                VALUES (?, ?, ?, ?)
            ''', (resource_id, recommendation_text, confidence_score, action_type))
    
    def cleanup_old_metrics(self, days: int = 30):
        """Удаление старых метрик"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            cutoff_date = datetime.utcnow() - timedelta(days=days)
            
            cursor.execute('''
                DELETE FROM vm_metrics WHERE timestamp < ?
            ''', (cutoff_date.isoformat(),))
            
            deleted = cursor.rowcount
            logger.info(f"Удалено {deleted} старых записей метрик (старше {days} дней)")
            return deleted
    
    def get_metrics_stats(self) -> Dict:
        """Статистика по метрикам"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            
            cursor.execute("SELECT COUNT(*) FROM vm_metrics")
            total = cursor.fetchone()[0]
            
            cursor.execute("SELECT MIN(timestamp), MAX(timestamp) FROM vm_metrics")
            time_range = cursor.fetchone()
            
            cursor.execute("SELECT COUNT(DISTINCT instance_id) FROM vm_metrics")
            unique_instances = cursor.fetchone()[0]
            
            return {
                'total_metrics': total,
                'unique_instances': unique_instances,
                'from': time_range[0],
                'to': time_range[1]
            }