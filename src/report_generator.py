# -*- coding: utf-8 -*-
import logging
import requests
from datetime import datetime
from database import MetricsDatabase
from config import Config

logger = logging.getLogger(__name__)


def safe_format(value, format_str=".1f", default="N/A"):
    """Безопасное форматирование None значений"""
    if value is None:
        return default
    try:
        return f"{value:{format_str}}"
    except (ValueError, TypeError):
        return default


class AIAdvisor:
    """AI-рекомендации — ПОЛНЫЙ СПИСОК ВСЕХ ВМ"""
    
    def __init__(self, ollama_host: str, model: str = None):
        self.url = f"{ollama_host}/api/generate"
        self.model = model or "qwen2.5:7b"
    
    def get_recommendations(self, resources: list, low_load: list, overloaded: list, 
                        show_all: bool = False, short_mode: bool = False) -> str:
        """
        Рекомендации — СТРОГО ТОП-20 в сообщении
        
        Args:
            show_all: False = топ-20, True = все (для файла)
            short_mode: Короткий режим для weekly отчёта
        """
        
        if not low_load and not overloaded:
            return "✅ Все ресурсы в норме. Удаление и масштабирование не требуются."
        
        rec = ""
        
        # 🔴 НИЗКАЯ НАГРУЗКА — СТРОГО ТОП-20
        if low_load:
            total_savings = len(low_load) * 1500
            rec += f"🔴 К УДАЛЕНИЮ (CPU <5%, всего: {len(low_load)} ВМ):\n"
            
            # СТРОГО ТОП-20 для сообщения
            limit = 20 if not show_all else len(low_load)
            for i, r in enumerate(low_load[:limit]):
                cpu = r.get('cpu_avg', 0) or 0
                name = r.get('resource_name', 'unknown')
                vm_id = r.get('resource_id', 'unknown')[:16]
                
                # БЕЗ backticks чтобы не ломался Markdown
                if cpu < 1:
                    reason = "практически не используется"
                elif cpu < 3:
                    reason = "минимальная нагрузка"
                else:
                    reason = "низкая утилизация"
                
                rec += f"  • {name} (ID: {vm_id}...) — CPU {cpu:.1f}% ({reason})\n"
            
            if len(low_load) > 20:
                rec += f"\n... и ещё {len(low_load) - 20} ВМ (полный список в файле)\n"
            
            rec += f"\n💡 Рекомендация: удалите эти {len(low_load)} ВМ\n"
        
        # 🔥 ПЕРЕГРУЗКА — СТРОГО ТОП-20
        if overloaded:
            rec += "\n🔥 ТРЕБУЮТ ВНИМАНИЯ (CPU >90%):\n"
            
            limit = 20 if not show_all else len(overloaded)
            for i, r in enumerate(overloaded[:limit]):
                cpu = r.get('cpu_avg', 0) or 0
                name = r.get('resource_name', 'unknown')
                vm_id = r.get('resource_id', 'unknown')[:16]
                
                # БЕЗ backticks
                if short_mode:
                    if cpu >= 100:
                        action = "СРОЧНО: требуется масштабирование"
                    else:
                        action = "требуется внимание"
                else:
                    if cpu >= 100:
                        action = "СРОЧНО: увеличить CPU или оптимизировать"
                    elif cpu >= 95:
                        action = "увеличить CPU на 1-2 ядра"
                    else:
                        action = "проверить нагрузку"
                
                rec += f"  • {name} (ID: {vm_id}...) — CPU {cpu:.1f}% → {action}\n"
            
            if len(overloaded) > 20:
                rec += f"\n... и ещё {len(overloaded) - 20} ВМ (полный список в файле)\n"
        
        return rec


def generate_html_report(db: MetricsDatabase, ai_advisor: AIAdvisor = None) -> str:
    """HTML отчёт — короткий режим (без советов по масштабированию)"""
    resources = db.get_resources_for_analysis(days=Config.ANALYSIS_DAYS)
    
    if not resources:
        return "<html><body><h1>Нет данных</h1><p>Запустите сборщик и подождите 5-10 минут</p></body></html>"
    
    low_load = [r for r in resources if r.get('cpu_avg') is not None and r['cpu_avg'] < Config.LOW_LOAD_THRESHOLD]
    overloaded = [r for r in resources if r.get('cpu_avg') is not None and r['cpu_avg'] > Config.HIGH_LOAD_THRESHOLD]
    normal = [r for r in resources if r not in low_load and r not in overloaded]
    
    # AI рекомендации — short_mode=True для HTML отчёта
    ai_recommendations = ""
    if ai_advisor:
        ai_recommendations = ai_advisor.get_recommendations(resources, low_load, overloaded, short_mode=True)
    
    folders_dict = {}
    for r in resources:
        fname = r.get('folder_name', 'Unknown')
        if fname not in folders_dict:
            folders_dict[fname] = []
        folders_dict[fname].append(r)
    
    html = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <title>ОтчётYC - {datetime.now().strftime('%Y-%m-%d')}</title>
    <style>
        body {{ font-family: monospace; margin: 20px; background: #1a1a2e; color: #eee; }}
        .container {{ max-width: 1400px; margin: 0 auto; }}
        h1 {{ color: #fc0; }}
        .summary {{ display: flex; gap: 20px; margin: 20px 0; flex-wrap: wrap; }}
        .card {{ background: #16213e; padding: 15px; border-radius: 8px; flex: 1; min-width: 150px; }}
        .green {{ border-left: 4px solid #4ade80; }}
        .red {{ border-left: 4px solid #f87171; }}
        .orange {{ border-left: 4px solid #fbbf24; }}
        .ai-recommendations {{ background: #1e3a5f; padding: 20px; border-radius: 8px; margin: 20px 0; border: 1px solid #fc0; }}
        .ai-recommendations h2 {{ color: #fc0; margin-top: 0; }}
        .ai-recommendations pre {{ white-space: pre-wrap; color: #fff; font-family: monospace; font-size: 13px; }}
        table {{ width: 100%; border-collapse: collapse; margin: 20px 0; background: #16213e; }}
        th, td {{ padding: 10px; text-align: left; border-bottom: 1px solid #333; }}
        th {{ background: #0f3460; color: #fc0; }}
        code {{ background: #0f3460; padding: 2px 6px; border-radius: 4px; font-size: 11px; word-break: break-all; }}
        .status {{ padding: 3px 8px; border-radius: 4px; font-size: 11px; }}
        .ok {{ background: #4ade80; color: #000; }}
        .low {{ background: #f87171; color: #000; }}
        .high {{ background: #fbbf24; color: #000; }}
    </style>
</head>
<body>
    <div class="container">
        <h1>📊 Отчёт Яндекс Облако</h1>
        <p>Период: {Config.ANALYSIS_DAYS} дней | {datetime.now().strftime('%Y-%m-%d %H:%M')}</p>
        
        <div class="summary">
            <div class="card"><h3>Всего</h3><p style="font-size:24px">{len(resources)}</p></div>
            <div class="card green"><h3>🟢 Норма</h3><p style="font-size:24px">{len(normal)}</p></div>
            <div class="card red"><h3>🔴 Низкая</h3><p style="font-size:24px">{len(low_load)}</p></div>
            <div class="card orange"><h3>🔥 Перегрузка</h3><p style="font-size:24px">{len(overloaded)}</p></div>
        </div>
"""
    
    if ai_recommendations:
        html += f"""
        <div class="ai-recommendations">
            <h2>🤖 Рекомендации по оптимизации</h2>
            <pre>{ai_recommendations}</pre>
        </div>
"""
    
    for folder_name, vms in folders_dict.items():
        html += f"<h2>📁 {folder_name}</h2><table><tr><th>Имя</th><th>ID</th><th>CPU</th><th>Сеть</th><th>Статус</th></tr>"
        
        for vm in vms:
            cpu_avg = vm.get('cpu_avg')
            cpu_max = vm.get('cpu_max')
            net_in = vm.get('network_in_mb')
            net_out = vm.get('network_out_mb')
            
            # Безопасное форматирование с обработкой None
            cpu_str = f"{safe_format(cpu_avg)}% / {safe_format(cpu_max)}%" if cpu_avg is not None else "N/A"
            net_str = f"↓{safe_format(net_in, '.0f')}MB ↑{safe_format(net_out, '.0f')}MB" if net_in is not None else "N/A"
            
            if cpu_avg is not None and cpu_avg < Config.LOW_LOAD_THRESHOLD:
                status = '<span class="status low">Низкая</span>'
            elif cpu_avg is not None and cpu_avg > Config.HIGH_LOAD_THRESHOLD:
                status = '<span class="status high">Перегрузка</span>'
            else:
                status = '<span class="status ok">Норма</span>'
            
            full_id = vm.get('resource_id', 'N/A')
            
            html += f"""<tr>
                <td>{vm.get('resource_name', 'N/A')}</td>
                <td><code>{full_id}</code></td>
                <td>{cpu_str}</td>
                <td>{net_str}</td>
                <td>{status}</td>
            </tr>"""
        
        html += "</table>"
    
    if low_load:
        html += "<h2>⚠️ Кандидаты на удаление</h2><ul>"
        for vm in low_load:
            cpu = vm.get('cpu_avg', 0) or 0
            vm_id = vm.get('resource_id', 'N/A')[:16]
            html += f"<li>{vm.get('resource_name')} (ID: {vm_id}...) - CPU: {safe_format(cpu)}%</li>"
        html += "</ul>"
    
    html += "</div></body></html>"
    return html


def save_resources_file(db: MetricsDatabase, filepath: str = '/app/data/resources.txt') -> str:
    """Сохранить список ресурсов в TXT файл"""
    resources = db.get_all_resources()
    
    lines = []
    lines.append("=" * 80)
    lines.append("📊 СПИСОК РЕСУРСОВ ЯНДЕКС ОБЛАКО")
    lines.append(f"Сгенерирован: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("=" * 80)
    lines.append(f"Всего ресурсов: {len(resources)}")
    lines.append("")
    
    folders_dict = {}
    for r in resources:
        fname = r.get('folder_name', 'Unknown')
        if fname not in folders_dict:
            folders_dict[fname] = []
        folders_dict[fname].append(r)
    
    for folder_name, res_list in folders_dict.items():
        lines.append(f"📁 {folder_name} ({len(res_list)} ресурсов)")
        lines.append("-" * 60)
        for r in res_list:
            vm_id = r.get('resource_id', 'N/A')[:16]
            lines.append(f"  • {r.get('resource_name', 'N/A')} (ID: {vm_id}...)")
        lines.append("")
    
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))
    
    logger.info(f"TXT отчёт сохранён: {filepath}")
    return filepath


def save_html_report(db: MetricsDatabase, filepath: str = '/app/data/report.html'):
    """Сохранить HTML отчёт в файл"""
    ai_advisor = AIAdvisor(Config.OLLAMA_HOST, model="qwen2.5:7b")
    html = generate_html_report(db, ai_advisor)
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(html)
    logger.info(f"HTML отчёт сохранён: {filepath}")
    return filepath


def generate_daily_recommendations(db: MetricsDatabase, ai_advisor: AIAdvisor = None) -> str:
    """Ежедневные рекомендации — ПОЛНЫЙ СПИСОК ВСЕХ ВМ"""
    resources = db.get_resources_for_analysis(days=1)
    
    if not resources:
        return "❌ Нет данных для рекомендаций. Запустите сборщик метрик."
    
    low_load = [r for r in resources if r.get('cpu_avg') is not None and r['cpu_avg'] < Config.LOW_LOAD_THRESHOLD]
    overloaded = [r for r in resources if r.get('cpu_avg') is not None and r['cpu_avg'] > Config.HIGH_LOAD_THRESHOLD]
    
    if ai_advisor is None:
        ai_advisor = AIAdvisor(Config.OLLAMA_HOST, model="qwen2.5:7b")
    
    # show_all=True, short_mode=False для daily рекомендаций
    return ai_advisor.get_recommendations(resources, low_load, overloaded, show_all=True, short_mode=False)

def save_recommendations_file(db: MetricsDatabase, filepath: str = '/app/data/recommendations.txt') -> str:
    """Сохранить ПОЛНЫЕ рекомендации в файл (все ВМ)"""
    resources = db.get_resources_for_analysis(days=1)
    
    if not resources:
        return ""
    
    low_load = [r for r in resources if r.get('cpu_avg') is not None and r['cpu_avg'] < Config.LOW_LOAD_THRESHOLD]
    overloaded = [r for r in resources if r.get('cpu_avg') is not None and r['cpu_avg'] > Config.HIGH_LOAD_THRESHOLD]
    
    lines = []
    lines.append("=" * 80)
    lines.append("🤖 AI РЕКОМЕНДАЦИИ ПО ОПТИМИЗАЦИИ")
    lines.append(f"Сгенерировано: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("=" * 80)
    lines.append("")
    
    if low_load:
        total_savings = len(low_load) * 1500
        lines.append(f"🔴 К УДАЛЕНИЮ (CPU <5%): {len(low_load)} ВМ")
        lines.append("-" * 60)
        for r in low_load:
            cpu = r.get('cpu_avg', 0) or 0
            name = r.get('resource_name', 'unknown')
            vm_id = r.get('resource_id', 'unknown')
            
            if cpu < 1:
                reason = "практически не используется"
            elif cpu < 3:
                reason = "минимальная нагрузка"
            else:
                reason = "низкая утилизация"
            
            lines.append(f"  • {name} (ID: {vm_id}) — CPU {cpu:.1f}% ({reason})")
        lines.append("")
        lines.append(f"💡 Рекомендация: удалите эти {len(low_load)} ВМ")
        lines.append("")
    
    if overloaded:
        lines.append(f"🔥 ТРЕБУЮТ ВНИМАНИЯ (CPU >90%): {len(overloaded)} ВМ")
        lines.append("-" * 60)
        for r in overloaded:
            cpu = r.get('cpu_avg', 0) or 0
            name = r.get('resource_name', 'unknown')
            vm_id = r.get('resource_id', 'unknown')
            
            if cpu >= 100:
                action = "СРОЧНО: увеличить CPU или оптимизировать"
            elif cpu >= 95:
                action = "увеличить CPU на 1-2 ядра"
            else:
                action = "проверить нагрузку"
            
            lines.append(f"  • {name} (ID: {vm_id}) — CPU {cpu:.1f}% → {action}")
        lines.append("")
    
    if not low_load and not overloaded:
        lines.append("✅ Все ресурсы в норме. Удаление и масштабирование не требуются.")
    
    lines.append("=" * 80)
    
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))
    
    logger.info(f"Файл рекомендаций сохранён: {filepath}")
    return filepath


def generate_daily_recommendations(db: MetricsDatabase, ai_advisor: AIAdvisor = None):
    """
    Ежедневные рекомендации — ТОП-20 в сообщении + файл со всеми
    
    Returns:
        tuple: (text_message, filepath) — текст для чата и путь к файлу
    """
    resources = db.get_resources_for_analysis(days=1)
    
    if not resources:
        return ("❌ Нет данных для рекомендаций. Запустите сборщик метрик.", None)
    
    low_load = [r for r in resources if r.get('cpu_avg') is not None and r['cpu_avg'] < Config.LOW_LOAD_THRESHOLD]
    overloaded = [r for r in resources if r.get('cpu_avg') is not None and r['cpu_avg'] > Config.HIGH_LOAD_THRESHOLD]
    
    if ai_advisor is None:
        ai_advisor = AIAdvisor(Config.OLLAMA_HOST, model="qwen2.5:7b")
    
    # ТОП-20 для сообщения
    text_message = ai_advisor.get_recommendations(resources, low_load, overloaded, show_all=False, short_mode=False)
    
    # Полный список в файл
    filepath = save_recommendations_file(db)
    
    # Возвращаем КОРТЕЖ из 2 значений
    return (text_message, filepath)