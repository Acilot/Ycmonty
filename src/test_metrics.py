# -*- coding: utf-8 -*-
import json
import requests
from datetime import datetime, timedelta
from config import Config
from yc_client import YCClient

print("=== Тест метрик Яндекс Облака (listMetrics + read) ===\n")

yc = YCClient(Config.YC_KEY_FILE, Config.YC_CLOUD_ID)

# Получить IAM токен
print("1. Получение IAM токена...")
token = yc._get_iam_token()
print(f"   ✅ Token: {token[:50]}...\n")

# Получить список фолдеров
print("2. Получение списка фолдеров...")
folders = yc.get_all_folders()
print(f"   ✅ Найдено фолдеров: {len(folders)}\n")

if folders:
    # Получить ВМ в первом фолдере
    print("3. Получение ВМ в фолдере...")
    instances = yc.get_instances_in_folder(folders[0]['id'])
    print(f"   ✅ Найдено ВМ: {len(instances)}\n")
    
    if instances:
        vm_id = instances[0]['id']
        vm_name = instances[0].get('name', 'unknown')
        folder_id = folders[0]['id']
        
        print(f"4. Тест метрик для ВМ: {vm_name} ({vm_id})")
        print(f"   Folder ID: {folder_id}\n")
        
        headers = {
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json'
        }
        
        # Шаг 1: Получить список доступных метрик через listMetrics
        print("5. Получение списка доступных метрик (listMetrics)...")
        
        list_metrics_url = 'https://monitoring.api.cloud.yandex.net/monitoring/v2/metrics/'
        list_params = {
            'folderId': folder_id,
            'pageSize': 200,
            'selectors': f'{{resource_id="{vm_id}",service="compute"}}'
        }
        
        response = requests.get(list_metrics_url, headers=headers, params=list_params, timeout=30)
        
        print(f"   Статус: {response.status_code}")
        
        if response.status_code == 200:
            metrics_data = response.json()
            metrics_list = metrics_data.get('metrics', [])
            print(f"   ✅ Найдено метрик: {len(metrics_list)}\n")
            
            for m in metrics_list[:10]:
                print(f"   • {m.get('name')} ({m.get('type')})")
            if len(metrics_list) > 10:
                print(f"   ... и ещё {len(metrics_list) - 10}")
            print()
            
            # Шаг 2: Получить данные через read endpoint
            print("6. Получение данных метрик (read)...\n")
            
            # folderId передаётся как QUERY PARAMETER, не в body!
            read_url = 'https://monitoring.api.cloud.yandex.net/monitoring/v2/data/read'
            read_params = {'folderId': folder_id}  # ← QUERY PARAM!
            
            to_time = datetime.utcnow()
            from_time = to_time - timedelta(hours=24)
            
            # Тело запроса БЕЗ folderId
            read_body = {
                'query': f'cpu_usage{{resource_id="{vm_id}",service="compute"}}',
                'fromTime': from_time.isoformat() + 'Z',
                'toTime': to_time.isoformat() + 'Z',
                'downsampling': {
                    'gridAggregation': 'AVG',
                    'disabled': False,
                    'maxPoints': '100'
                }
            }
            
            print(f"   Query: {read_body['query']}")
            print(f"   folderId (query param): {folder_id}")
            print(f"   Период: {from_time.strftime('%Y-%m-%d %H:%M')} — {to_time.strftime('%Y-%m-%d %H:%M')}\n")
            
            response = requests.post(read_url, headers=headers, params=read_params, json=read_body, timeout=30)
            
            print(f"   Статус: {response.status_code}")
            
            if response.status_code == 200:
                data = response.json()
                metrics = data.get('metrics', [])
                
                if metrics:
                    for metric in metrics:
                        name = metric.get('name', 'unknown')
                        timeseries = metric.get('timeseries', {})
                        timestamps = timeseries.get('timestamps', [])
                        values = timeseries.get('doubleValues', [])
                        
                        print(f"   ✅ Метрика: {name}")
                        print(f"   ✅ Точек данных: {len(values)}")
                        if values:
                            print(f"   ✅ Последнее значение: {values[-1]}")
                            print(f"   ✅ Среднее: {sum(values)/len(values):.2f}")
                            print(f"   ✅ Максимум: {max(values):.2f}")
                else:
                    print(f"   ⚠️ Нет данных в ответе")
                    print(f"   Ответ: {data}")
            else:
                print(f"   ❌ Ошибка: {response.text[:500]}")
        else:
            print(f"   ❌ Ошибка listMetrics: {response.text[:500]}")
else:
    print("❌ Нет фолдеров для теста")