# -*- coding: utf-8 -*-
import logging
import asyncio
import requests
from typing import List, Dict, Callable
from telegram import Bot
from config import Config
from database import MetricsDatabase

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=getattr(logging, Config.LOG_LEVEL),
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('/app/logs/analyzer.log', encoding='utf-8')
    ]
)
logger = logging.getLogger(__name__)


class OllamaAnalyzer:
    def __init__(self, ollama_host: str, model: str):
        self.ollama_host = ollama_host
        self.model = model
        self.base_url = f"{ollama_host}/api/generate"
    
    def analyze_resource(self, resource: Dict) -> Dict:
        prompt = self._build_prompt(resource)
        
        try:
            response = requests.post(
                self.base_url,
                json={
                    "model": self.model,
                    "prompt": prompt,
                    "stream": False,
                    "options": {"temperature": 0.3, "num_predict": 500}
                },
                timeout=160
            )
            
            if response.status_code == 200:
                result = response.json()
                analysis = result.get('response', 'Нет ответа от модели')
                return {'success': True, 'analysis': analysis, 'model': self.model}
            else:
                return {'success': False, 'analysis': f"Ошибка API: {response.status_code}"}
                
        except Exception as e:
            return {'success': False, 'analysis': f"Ошибка: {str(e)}"}
    
    def _build_prompt(self, resource: Dict) -> str:
        cpu_avg = resource.get('cpu_avg', 0) or 0
        cpu_max = resource.get('cpu_max', 0) or 0
        ram_avg = resource.get('ram_avg', 0) or 0
        ram_max = resource.get('ram_max', 0) or 0
        network_in = resource.get('network_in_mb', 0) or 0
        network_out = resource.get('network_out_mb', 0) or 0
        data_points = resource.get('data_points', 0)
        
        return f"""
Ты эксперт по оптимизации облачной инфраструктуры Яндекс Облака.
Проанализируй метрики виртуальной машины и дай рекомендацию на русском языке.

Данные за {Config.ANALYSIS_DAYS} дней ({data_points} точек данных):
- Имя: {resource.get('resource_name', 'N/A')}
- CPU: среднее {cpu_avg:.1f}%, максимум {cpu_max:.1f}%
- RAM: среднее {ram_avg:.1f}%, максимум {ram_max:.1f}%
- Сеть: входящий {network_in:.0f}MB, исходящий {network_out:.0f}MB

Пороги:
- Низкая нагрузка: < {Config.LOW_LOAD_THRESHOLD}%
- Перегрузка: > {Config.HIGH_LOAD_THRESHOLD}%

Дай краткую рекомендацию (2-3 предложения):
1. Статус (норма/низкая/перегрузка)
2. Действие (удалить/уменьшить/увеличить/оставить)
3. Обоснование

Формат:
СТАТУС: [...]
ДЕЙСТВИЕ: [...]
ОБОСНОВАНИЕ: [...]
"""


async def generate_report(
    db: MetricsDatabase,
    bot: Bot,
    chat_id: int,
    send_func: Callable = None
):
    """Генерация отчета с AI-анализом"""
    logger.info("Генерация отчета с AI-анализом...")
    
    if send_func is None:
        send_func = lambda b, c, t, **k: b.send_message(chat_id=c, text=t, **k)
    
    resources = db.get_resources_for_analysis(days=Config.ANALYSIS_DAYS)
    analyzer = OllamaAnalyzer(Config.OLLAMA_HOST, Config.OLLAMA_MODEL)
    
    if not resources:
        await bot.send_message(
            chat_id=chat_id,
            text="❌ Нет данных для анализа. Убедитесь, что сборщик метрик работает."
        )
        return
    
    low_load = [r for r in resources if r['cpu_avg'] and r['cpu_avg'] < Config.LOW_LOAD_THRESHOLD]
    overloaded = [r for r in resources if r['cpu_avg'] and r['cpu_avg'] > Config.HIGH_LOAD_THRESHOLD]
    normal = [r for r in resources if r not in low_load and r not in overloaded]
    
    # Отправляем сводку первым сообщением
    summary = (
        f"📊 **Отчет по инфраструктуре ({Config.ANALYSIS_DAYS} дней)**\n\n"
        f"📈 **Сводка:**\n"
        f"• Всего ВМ: `{len(resources)}`\n"
        f"• 🟢 Норма: `{len(normal)}`\n"
        f"• 🔴 Низкая нагрузка: `{len(low_load)}`\n"
        f"• 🔥 Перегружены: `{len(overloaded)}`\n"
    )
    await bot.send_message(chat_id=chat_id, text=summary, parse_mode='Markdown')
    
    # Группировка по фолдерам
    folders_dict = {}
    for r in resources:
        fname = r.get('folder_name', 'Unknown')
        if fname not in folders_dict:
            folders_dict[fname] = []
        folders_dict[fname].append(r)
    
    # Отправляем каждый фолдер отдельным сообщением
    for folder_name, vms in folders_dict.items():
        report_text = f"📁 **Фолдер: {folder_name}**\n\n"
        
        for vm in vms:
            cpu_str = f"{vm['cpu_avg']:.1f}%" if vm['cpu_avg'] else "N/A"
            ram_str = f"{vm['ram_avg']:.1f}%" if vm['ram_avg'] else "N/A"
            
            if vm['cpu_avg'] and vm['cpu_avg'] < Config.LOW_LOAD_THRESHOLD:
                icon = "🔴"
            elif vm['cpu_avg'] and vm['cpu_avg'] > Config.HIGH_LOAD_THRESHOLD:
                icon = "🔥"
            else:
                icon = "🟢"
            
            report_text += f"{icon} `{vm['resource_name']}`\n"
            report_text += f"   CPU: {cpu_str} | RAM: {ram_str}\n"
            
            # AI анализ только для проблемных
            if vm in low_load or vm in overloaded:
                logger.info(f"AI-анализ для {vm['resource_name']}...")
                analysis = analyzer.analyze_resource(vm)
                
                if analysis['success']:
                    for line in analysis['analysis'].split('\n'):
                        if 'ДЕЙСТВИЕ' in line or 'ОБОСНОВАНИЕ' in line:
                            report_text += f"   🤖 {line}\n"
                    
                    db.save_recommendation(
                        resource_id=vm['resource_id'],
                        recommendation_text=analysis['analysis'],
                        confidence_score=0.8,
                        action_type='delete' if vm in low_load else 'scale'
                    )
            
            report_text += "\n"
        
        await send_func(bot, chat_id, report_text, parse_mode='Markdown')
    
    # Рекомендации к удалению
    if low_load:
        delete_text = "⚠️ **Рекомендация к удалению:**\n\n"
        for vm in low_load:
            cpu_str = f"{vm['cpu_avg']:.1f}%" if vm['cpu_avg'] else "N/A"
            delete_text += f"- `{vm['resource_id']}` ({vm['resource_name']}) - CPU: {cpu_str}\n"
        delete_text += f"\nДля удаления:\n`/confirm_delete <VM_ID> <FOLDER_ID> {Config.CONFIRMATION_WORD}`"
        await send_func(bot, chat_id, delete_text, parse_mode='Markdown')
    
    logger.info("Отчет отправлен успешно")


async def main():
    logger.info("Запуск анализатора...")
    
    Config.validate()
    db = MetricsDatabase(Config.DATABASE_PATH)
    bot = Bot(token=Config.TELEGRAM_TOKEN)
    
    try:
        await generate_report(db, bot, Config.TELEGRAM_CHAT_ID)
    except Exception as e:
        logger.error(f"Ошибка генерации отчета: {e}", exc_info=True)
        await bot.send_message(
            chat_id=Config.TELEGRAM_CHAT_ID,
            text=f"❌ Ошибка отчета: {str(e)}"
        )
    finally:
        await bot.session.close()
    
    logger.info("Анализатор завершил работу")


if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == '--report-only':
        asyncio.run(main())
    else:
        asyncio.run(main())