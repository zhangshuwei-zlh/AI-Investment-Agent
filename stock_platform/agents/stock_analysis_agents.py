from concurrent.futures import ThreadPoolExecutor, as_completed
from stock_platform.infrastructure.llm.deepseek_client import API_FAILURE_PREFIX, API_MAX_CONCURRENT, DeepSeekClient, LLMCallError
from typing import Callable, Dict, Any, Optional, Tuple
import time
import prompts
from stock_platform.infrastructure.configuration import runtime as config

class StockAnalysisAgents:
    """股票分析AI智能体集合"""

    # (结果键, 分析师方法名, 前端开关键, 展示名称)
    # 结果按此顺序输出，避免并行完成先后不同而导致前端、PDF 和讨论顺序跳变。
    ANALYST_ORDER = (
        ("technical", "technical_analyst_agent", "technical", "技术分析师"),
        ("fundamental", "fundamental_analyst_agent", "fundamental", "基本面分析师"),
        ("fund_flow", "fund_flow_analyst_agent", "fund_flow", "资金面分析师"),
        ("risk_management", "risk_management_agent", "risk", "风险管理师"),
        ("market_sentiment", "market_sentiment_agent", "sentiment", "市场情绪分析师"),
        ("news", "news_analyst_agent", "news", "新闻分析师"),
    )
    
    def __init__(self, model=None):
        self.model = model or config.DEFAULT_MODEL_NAME
        self.deepseek_client = DeepSeekClient(model=self.model)
        
    def technical_analyst_agent(self, stock_info: Dict, stock_data: Any, indicators: Dict) -> Dict[str, Any]:
        """技术面分析智能体"""
        print("🔍 技术分析师正在分析中...")
        time.sleep(1)  # 模拟分析时间
        
        analysis = self.deepseek_client.technical_analysis(stock_info, stock_data, indicators)
        
        return {
            "agent_name": "技术分析师",
            "agent_role": "负责技术指标分析、图表形态识别、趋势判断",
            "analysis": analysis,
            "focus_areas": ["技术指标", "趋势分析", "支撑阻力", "交易信号"],
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
        }
    
    def fundamental_analyst_agent(self, stock_info: Dict, financial_data: Dict = None, quarterly_data: Dict = None) -> Dict[str, Any]:
        """基本面分析智能体"""
        print("📊 基本面分析师正在分析中...")
        
        # 如果有季报数据，显示数据来源
        if quarterly_data and quarterly_data.get('data_success'):
            income_count = quarterly_data.get('income_statement', {}).get('periods', 0) if quarterly_data.get('income_statement') else 0
            balance_count = quarterly_data.get('balance_sheet', {}).get('periods', 0) if quarterly_data.get('balance_sheet') else 0
            cash_flow_count = quarterly_data.get('cash_flow', {}).get('periods', 0) if quarterly_data.get('cash_flow') else 0
            print(f"   ✓ 已获取季报数据：利润表{income_count}期，资产负债表{balance_count}期，现金流量表{cash_flow_count}期")
        else:
            print("   ⚠ 未获取到季报数据，将基于基本财务数据分析")
        
        time.sleep(1)
        
        analysis = self.deepseek_client.fundamental_analysis(stock_info, financial_data, quarterly_data)
        
        return {
            "agent_name": "基本面分析师", 
            "agent_role": "负责公司财务分析、行业研究、估值分析",
            "analysis": analysis,
            "focus_areas": ["财务指标", "行业分析", "公司价值", "成长性", "季报趋势"],
            "quarterly_data": quarterly_data,  # 保存季报数据以供后续使用
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
        }
    
    def fund_flow_analyst_agent(self, stock_info: Dict, indicators: Dict, fund_flow_data: Dict = None) -> Dict[str, Any]:
        """资金面分析智能体"""
        print("💰 资金面分析师正在分析中...")
        
        # 如果有资金流向数据，显示数据来源
        if fund_flow_data and fund_flow_data.get('data_success'):
            print("   ✓ 已获取资金流向数据（akshare数据源）")
        else:
            print("   ⚠ 未获取到资金流向数据，将基于技术指标分析")
        
        time.sleep(1)
        
        analysis = self.deepseek_client.fund_flow_analysis(stock_info, indicators, fund_flow_data)
        
        return {
            "agent_name": "资金面分析师",
            "agent_role": "负责资金流向分析、主力行为研究、市场情绪判断", 
            "analysis": analysis,
            "focus_areas": ["资金流向", "主力动向", "市场情绪", "流动性"],
            "fund_flow_data": fund_flow_data,  # 保存资金流向数据以供后续使用
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
        }
    
    def risk_management_agent(self, stock_info: Dict, indicators: Dict, risk_data: Dict = None) -> Dict[str, Any]:
        """风险管理智能体（增强版）"""
        print("⚠️ 风险管理师正在评估中...")
        
        # 如果有风险数据，显示数据来源
        if risk_data and risk_data.get('data_success'):
            print("   ✓ 已获取问财风险数据（限售解禁、大股东减持、重要事件）")
        else:
            print("   ⚠ 未获取到风险数据，将基于基本信息分析")
        
        time.sleep(1)
        
        # 代码只负责准备获准使用的数据；角色边界与提问方式由 stock.risk 模板维护。
        risk_text = None
        if risk_data and risk_data.get('data_success'):
            from stock_platform.data_sources.adapters.risk_data_fetcher import RiskDataFetcher
            risk_text = RiskDataFetcher().format_risk_data_for_ai(risk_data)
        messages, params = prompts.render("stock.risk", stock=stock_info, ind=indicators, risk=risk_text)
        analysis = self.deepseek_client.call_api(messages, **params)
        
        return {
            "agent_name": "风险管理师",
            "agent_role": "负责风险识别、风险评估、风险控制策略制定",
            "analysis": analysis,
            "focus_areas": ["限售解禁风险", "股东减持风险", "重要事件风险", "风险识别", "风险量化", "风险控制", "资产配置"],
            "risk_data": risk_data,  # 保存风险数据以供后续使用
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
        }
    
    def market_sentiment_agent(self, stock_info: Dict, sentiment_data: Dict = None) -> Dict[str, Any]:
        """市场情绪分析智能体"""
        print("📈 市场情绪分析师正在分析中...")
        
        # 如果有市场情绪数据，显示数据来源
        if sentiment_data and sentiment_data.get('data_success'):
            print("   ✓ 已获取市场情绪数据（ARBR、换手率、涨跌停等）")
        else:
            print("   ⚠ 未获取到详细情绪数据，将基于基本信息分析")
        
        time.sleep(1)
        
        # 仅准备数据；提示词文本与调用参数由 stock.sentiment 模板统一定义。
        sentiment_text = None
        if sentiment_data and sentiment_data.get('data_success'):
            from stock_platform.data_sources.adapters.market_sentiment_data import MarketSentimentDataFetcher
            sentiment_text = MarketSentimentDataFetcher().format_sentiment_data_for_ai(sentiment_data)
        messages, params = prompts.render("stock.sentiment", stock=stock_info, sentiment=sentiment_text)
        analysis = self.deepseek_client.call_api(messages, **params)
        
        return {
            "agent_name": "市场情绪分析师",
            "agent_role": "负责市场情绪研究、投资者心理分析、热点追踪",
            "analysis": analysis,
            "focus_areas": ["ARBR指标", "市场情绪", "投资者心理", "资金活跃度", "恐慌贪婪指数"],
            "sentiment_data": sentiment_data,  # 保存市场情绪数据以供后续使用
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
        }
    
    def news_analyst_agent(self, stock_info: Dict, news_data: Dict = None) -> Dict[str, Any]:
        """新闻分析智能体"""
        print("📰 新闻分析师正在分析中...")
        
        # 如果有新闻数据，显示数据来源
        if news_data and news_data.get('data_success'):
            news_count = news_data.get('news_data', {}).get('count', 0) if news_data.get('news_data') else 0
            source = news_data.get('source', 'unknown')
            print(f"   ✓ 已从 {source} 获取 {news_count} 条新闻")
        else:
            print("   ⚠ 未获取到新闻数据，将基于基本信息分析")
        
        time.sleep(1)
        
        # 仅准备数据；提示词文本与调用参数由 stock.news 模板统一定义。
        news_text = None
        if news_data and news_data.get('data_success'):
            from stock_platform.data_sources.adapters.qstock_news_data import QStockNewsDataFetcher
            news_text = QStockNewsDataFetcher().format_news_for_ai(news_data)
        messages, params = prompts.render("stock.news", stock=stock_info, news=news_text)
        analysis = self.deepseek_client.call_api(messages, **params)
        
        return {
            "agent_name": "新闻分析师",
            "agent_role": "负责新闻事件分析、舆情研究、重大事件影响评估",
            "analysis": analysis,
            "focus_areas": ["新闻解读", "舆情分析", "事件影响", "市场反应", "投资机会"],
            "news_data": news_data,  # 保存新闻数据以供后续使用
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
        }
    
    def run_multi_agent_analysis(self, stock_info: Dict, stock_data: Any, indicators: Dict, 
                                 financial_data: Dict = None, fund_flow_data: Dict = None, 
                                 sentiment_data: Dict = None, news_data: Dict = None,
                                 quarterly_data: Dict = None, risk_data: Dict = None,
                                 evidence: list[Dict[str, Any]] = None,
                                 enabled_analysts: Dict = None,
                                 progress_callback: Optional[Callable[[str, int], None]] = None) -> Dict[str, Any]:
        """运行多智能体分析
        
        Args:
            enabled_analysts: 字典，指定哪些分析师参与分析
                例如: {'technical': True, 'fundamental': True, ...}
                如果为None，则运行所有分析师
        """
        # 如果未指定，默认所有分析师都参与
        if enabled_analysts is None:
            enabled_analysts = {
                'technical': True,
                'fundamental': True,
                'fund_flow': True,
                'risk': True,
                'sentiment': True,
                'news': True
            }
        
        print("🚀 启动多智能体股票分析系统...")
        print("=" * 50)
        
        # 以统一配置表确定任务与顺序；前四位默认开启，情绪和新闻默认关闭，
        # 与此前的单股分析行为保持一致。
        default_enabled = {"sentiment": False, "news": False}
        active_specs = [
            spec for spec in self.ANALYST_ORDER
            if enabled_analysts.get(spec[2], default_enabled.get(spec[2], True))
        ]
        active_analysts = [spec[3] for spec in active_specs]
        print(f"📋 参与分析的分析师: {', '.join(active_analysts)}")
        print("=" * 50)

        if not active_specs:
            raise ValueError("请至少选择一位分析师参与分析")

        arguments_by_key = {
            "technical": (stock_info, stock_data, indicators),
            "fundamental": (stock_info, financial_data, quarterly_data),
            "fund_flow": (stock_info, indicators, fund_flow_data),
            "risk_management": (stock_info, indicators, risk_data),
            "market_sentiment": (stock_info, sentiment_data),
            "news": (stock_info, news_data),
        }

        def failed_result(result_key: str, display_name: str, error: Any) -> Dict[str, Any]:
            error_text = str(error)
            return {
                "agent_name": display_name,
                "agent_role": "本次分析未完成",
                "analysis": f"{display_name}未能完成分析，本次报告不纳入团队讨论。",
                "error": error_text,
                "failed": True,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            }

        def run_one(spec: Tuple[str, str, str, str]):
            result_key, method_name, _enabled_key, display_name = spec
            try:
                result = getattr(self, method_name)(*arguments_by_key[result_key])
                if not isinstance(result, dict):
                    return result_key, failed_result(result_key, display_name, "分析师返回格式无效")
                analysis = result.get("analysis", "")
                if isinstance(analysis, str) and analysis.startswith(API_FAILURE_PREFIX):
                    return result_key, failed_result(result_key, display_name, analysis)
                return result_key, result
            except Exception as error:
                return result_key, failed_result(result_key, display_name, error)

        # 分析师只依赖同一份已获取的数据，彼此没有前置依赖，故在这里真正并行。
        # 全局 API 闸门仍会限制所有功能合计最多 API_MAX_CONCURRENT 路网络请求。
        completed_results = {}
        max_workers = min(len(active_specs), API_MAX_CONCURRENT)
        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="stock-analyst") as executor:
            future_to_spec = {executor.submit(run_one, spec): spec for spec in active_specs}
            completed_count = 0
            for future in as_completed(future_to_spec):
                spec = future_to_spec[future]
                result_key, _method_name, _enabled_key, display_name = spec
                try:
                    key, result = future.result()
                except Exception as error:
                    key, result = result_key, failed_result(result_key, display_name, error)
                completed_results[key] = result
                completed_count += 1
                if progress_callback:
                    progress_callback(
                        f"{display_name}已完成（{completed_count}/{len(active_specs)}）",
                        58 + int(completed_count * 22 / len(active_specs))
                    )

        # 虽然完成顺序不固定，向后续讨论和前端输出时保持角色顺序稳定。
        agents_results = {
            result_key: completed_results[result_key]
            for result_key, _method_name, _enabled_key, _display_name in active_specs
            if result_key in completed_results
        }
        
        print("✅ 所有已选择的分析师完成分析")
        print("=" * 50)
        
        return agents_results
    
    def conduct_team_discussion(self, agents_results: Dict[str, Any], stock_info: Dict) -> str:
        """进行团队讨论"""
        print("🤝 分析团队正在进行综合讨论...")
        time.sleep(2)
        
        # 只让成功的报告进入讨论；失败信息保留在结果里供前端和导出展示，
        # 但不能让模型把错误消息误当成投资依据。
        participants = []
        reports = []
        missing_analysts = []
        for result_key, _method_name, _enabled_key, display_name in self.ANALYST_ORDER:
            result = agents_results.get(result_key)
            if not result:
                continue
            if result.get("failed"):
                missing_analysts.append(display_name)
                continue
            participants.append(display_name)
            reports.append(f"【{display_name}报告】\n{result.get('analysis', '')}")

        if not reports:
            raise LLMCallError("所有已选择的分析师都未能完成，已停止团队讨论以避免无效调用。")
        
        # 这是旧接口的兼容分支；实时单股研究使用 StockDebate 的“质询—回应—确定性共识”。
        # 兼容提示词放在 legacy_stock 域，不能与当前六方研究模板混在一起。
        all_reports = "\n\n".join(reports)
        messages, params = prompts.render(
            "legacy_stock.discussion",
            stock=stock_info,
            participants=participants,
            reports=all_reports,
            absent=missing_analysts,
        )
        discussion_result = self.deepseek_client.call_api(messages, **params)
        
        print("✅ 团队讨论完成")
        return discussion_result
    
    def make_final_decision(self, discussion_result: str, stock_info: Dict, indicators: Dict) -> Dict[str, Any]:
        """制定最终投资决策"""
        print("📋 正在制定最终投资决策...")
        time.sleep(1)
        
        decision = self.deepseek_client.final_decision(discussion_result, stock_info, indicators)
        
        print("✅ 最终投资决策完成")
        return decision
