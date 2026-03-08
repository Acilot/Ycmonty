# -*- coding: utf-8 -*-
import json
import logging
import requests
import jwt
from typing import List, Dict, Optional, Tuple
from datetime import datetime, timedelta
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.backends import default_backend

logger = logging.getLogger(__name__)


class YCClient:
    def __init__(self, key_file: str, cloud_id: str = None):
        self.key_file = key_file
        self.cloud_id = cloud_id
        self.key_data = None
        self.iam_token = None
        self.token_expires = None
        self._folder_cache = {}
        self._init_key()
    
    def _init_key(self):
        try:
            with open(self.key_file) as f:
                self.key_data = json.load(f)
            logger.info(f"Key loaded for SA: {self.key_data.get('service_account_id', 'unknown')}")
        except FileNotFoundError:
            logger.error(f"Key file not found: {self.key_file}")
            raise
        except json.JSONDecodeError as e:
            logger.error(f"JSON parse error: {e}")
            raise
    
    def _get_iam_token(self):
        if self.iam_token and self.token_expires and datetime.utcnow() < self.token_expires:
            return self.iam_token
        
        try:
            now = datetime.utcnow()
            expires = now + timedelta(hours=1)
            
            key_id = self.key_data.get('key_id') or self.key_data.get('id')
            sa_id = self.key_data.get('service_account_id')
            private_key = self.key_data.get('private_key')
            
            if not all([key_id, sa_id, private_key]):
                raise ValueError(f"Missing key fields. Available: {list(self.key_data.keys())}")
            
            payload = {
                'aud': 'https://iam.api.cloud.yandex.net/iam/v1/tokens',
                'iss': sa_id,
                'iat': int(now.timestamp()),
                'exp': int(expires.timestamp())
            }
            
            private_key_obj = serialization.load_pem_private_key(
                private_key.encode(),
                password=None,
                backend=default_backend()
            )
            
            token_jwt = jwt.encode(
                payload,
                private_key_obj,
                algorithm='PS256',
                headers={'kid': key_id}
            )
            
            response = requests.post(
                'https://iam.api.cloud.yandex.net/iam/v1/tokens',
                json={'jwt': token_jwt},
                timeout=30,
                headers={'Content-Type': 'application/json'}
            )
            
            if response.status_code != 200:
                logger.error(f"IAM API error: {response.status_code} - {response.text}")
            
            response.raise_for_status()
            
            result = response.json()
            self.iam_token = result['iamToken']
            self.token_expires = expires - timedelta(minutes=5)
            
            logger.info("IAM token refreshed successfully")
            return self.iam_token
            
        except Exception as e:
            logger.error(f"IAM token error: {e}")
            raise
    
    def _get_headers(self):
        headers = {
            'Authorization': f'Bearer {self._get_iam_token()}',
            'Content-Type': 'application/json'
        }
        if self.cloud_id:
            headers['X-Cloud-Id'] = self.cloud_id
        return headers
    
    def get_all_folders(self):
        try:
            params = {}
            if self.cloud_id:
                params['cloud_id'] = self.cloud_id
            
            response = requests.get(
                'https://resource-manager.api.cloud.yandex.net/resource-manager/v1/folders',
                headers=self._get_headers(),
                params=params,
                timeout=30
            )
            
            if response.status_code != 200:
                logger.error(f"Folders API error: {response.status_code} - {response.text}")
                return []
            
            folders = response.json().get('folders', [])
            logger.info(f"Found folders: {len(folders)}")
            
            for folder in folders:
                self._folder_cache[folder['id']] = folder['name']
            
            return folders
        except Exception as e:
            logger.error(f"Error getting folders: {e}")
            return []
    
    def get_folder_name(self, folder_id):
        if folder_id in self._folder_cache:
            return self._folder_cache[folder_id]
        return folder_id
    
    def get_instances_in_folder(self, folder_id):
        try:
            response = requests.get(
                'https://compute.api.cloud.yandex.net/compute/v1/instances',
                headers=self._get_headers(),
                params={'folderId': folder_id},
                timeout=30
            )
            response.raise_for_status()
            instances = response.json().get('instances', [])
            logger.debug(f"Found VMs in folder {folder_id}: {len(instances)}")
            return instances
        except Exception as e:
            logger.error(f"Error getting VMs in folder {folder_id}: {e}")
            return []
    
    def get_db_clusters_in_folder(self, folder_id):
        try:
            response = requests.get(
                'https://mdb.api.cloud.yandex.net/managed-postgresql/v1/clusters',
                headers=self._get_headers(),
                params={'folderId': folder_id},
                timeout=30
            )
            response.raise_for_status()
            clusters = response.json().get('clusters', [])
            return clusters
        except Exception as e:
            logger.error(f"Error getting DB in folder {folder_id}: {e}")
            return []
    
    def _get_metric_data(self, folder_id: str, metric_name: str, resource_id: str, 
                         service: str = 'compute', hours: int = 24) -> List[float]:
        """Получить данные метрики через read endpoint"""
        try:
            url = 'https://monitoring.api.cloud.yandex.net/monitoring/v2/data/read'
            
            # folderId передаётся как QUERY PARAMETER!
            params = {'folderId': folder_id}
            
            to_time = datetime.utcnow()
            from_time = to_time - timedelta(hours=hours)
            
            # В теле запроса НЕТ folderId
            body = {
                'query': f'{metric_name}{{resource_id="{resource_id}",service="{service}"}}',
                'fromTime': from_time.isoformat() + 'Z',
                'toTime': to_time.isoformat() + 'Z',
                'downsampling': {
                    'gridAggregation': 'AVG',
                    'disabled': False,
                    'maxPoints': '200'
                }
            }
            
            response = requests.post(url, headers=self._get_headers(), params=params, json=body, timeout=30)
            
            logger.debug(f"Monitoring response: {response.status_code}")
            
            if response.status_code == 200:
                data = response.json()
                metrics = data.get('metrics', [])
                
                if metrics and len(metrics) > 0:
                    timeseries = metrics[0].get('timeseries', {})
                    values = timeseries.get('doubleValues', [])
                    logger.debug(f"Got {len(values)} data points for {metric_name}")
                    return values
            
            if response.status_code != 200:
                logger.debug(f"Error response: {response.text[:500]}")
            
            return []
            
        except Exception as e:
            logger.debug(f"Error getting metric {metric_name}: {e}")
            return []
    
    def _calculate_metric_stats(self, values: List) -> Tuple[Optional[float], Optional[float]]:
        """Обработка значений с правильным приведением типов"""
        if not values:
            return None, None
        
        # Конвертируем все значения в float (могут быть строки)
        float_values = []
        for v in values:
            try:
                float_values.append(float(v))
            except (ValueError, TypeError):
                logger.debug(f"Не удалось конвертировать значение: {v}")
                continue
        
        if not float_values:
            return None, None
        
        avg_value = sum(float_values) / len(float_values)
        max_value = max(float_values)
        
        return round(avg_value, 2), round(max_value, 2)
    
    def _get_network_traffic(self, folder_id: str, resource_id: str, hours: int = 24) -> Tuple[Optional[float], Optional[float]]:
        """Получение сетевого трафика с правильной обработкой типов"""
        try:
            # Получаем значения (могут быть строки)
            in_values = self._get_metric_data(folder_id, 'network_received_bytes', resource_id, 'compute', hours)
            out_values = self._get_metric_data(folder_id, 'network_sent_bytes', resource_id, 'compute', hours)
            
            network_in_mb = None
            network_out_mb = None
            
            # Конвертируем и суммируем
            if in_values:
                total_bytes_in = sum(float(v) for v in in_values)
                network_in_mb = round(total_bytes_in / (1024 * 1024), 2)
            
            if out_values:
                total_bytes_out = sum(float(v) for v in out_values)
                network_out_mb = round(total_bytes_out / (1024 * 1024), 2)
            
            return network_in_mb, network_out_mb
            
        except Exception as e:
            logger.debug(f"Error getting network traffic for {resource_id}: {e}")
            return None, None
    
    def get_instance_metrics(self, instance_id: str, folder_id: str, hours: int = 24) -> Dict:
        instance_name = instance_id
        folder_name = "unknown"
        
        try:
            response = requests.get(
                f'https://compute.api.cloud.yandex.net/compute/v1/instances/{instance_id}',
                headers=self._get_headers(),
                timeout=30
            )
            if response.status_code == 200:
                instance = response.json()
                instance_name = instance.get('name', instance_id)
                folder_name = self.get_folder_name(folder_id)
        except Exception as e:
            logger.debug(f"Error getting VM info {instance_id}: {e}")
        
        # Получить метрики через правильный API
        cpu_values = self._get_metric_data(folder_id, 'cpu_usage', instance_id, 'compute', hours)
        cpu_avg, cpu_max = self._calculate_metric_stats(cpu_values)
        
        # Сеть - ИСПРАВЛЕНО: передаём folder_id
        network_in_mb, network_out_mb = self._get_network_traffic(folder_id, instance_id, hours)
        
        return {
            'instance_id': instance_id,
            'instance_name': instance_name,
            'folder_id': folder_id,
            'folder_name': folder_name,
            'cpu_avg': cpu_avg,
            'cpu_max': cpu_max,
            'ram_avg': None,
            'ram_max': None,
            'network_in_mb': network_in_mb,
            'network_out_mb': network_out_mb
        }
    
    def get_all_instances_with_metrics(self):
        folders = self.get_all_folders()
        all_instances = []
        
        for folder in folders:
            instances = self.get_instances_in_folder(folder['id'])
            for vm in instances:
                try:
                    # ИСПРАВЛЕНО: передаём folder_id
                    metrics = self.get_instance_metrics(vm['id'], folder['id'], hours=1)
                    metrics['folder_name'] = folder['name']
                    all_instances.append(metrics)
                except Exception as e:
                    logger.error(f"Error getting metrics for VM {vm['id']}: {e}")
        
        return all_instances
    
    def delete_instance(self, instance_id, folder_id):
        try:
            response = requests.delete(
                f'https://compute.api.cloud.yandex.net/compute/v1/instances/{instance_id}',
                headers=self._get_headers(),
                timeout=30
            )
            response.raise_for_status()
            logger.info(f"VM deletion request {instance_id} sent")
            return True
        except Exception as e:
            logger.error(f"Error deleting VM {instance_id}: {e}")
            return False