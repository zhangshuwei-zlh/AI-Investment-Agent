"""
智策AI智能体分析集群
包含四个专业分析师智能体
"""

from stock_platform.infrastructure.llm.deepseek_client import DeepSeekClient
from typing import Dict, Any
import time
from stock_platform.infrastructure.configuration import runtime as config
import prompts


class SectorStrategyAgents:
    """板块策略AI智能体集合"""
    
    def __init__(self, model=None):
        self.model = model or config.DEFAULT_MODEL_NAME
        self.deepseek_client = DeepSeekClient(model=self.model)
        print(f"[智策] AI智能体系统初始化 (模型: {self.model})")
    
    def macro_strategist_agent(self, market_data: Dict, news_data: list) -> Dict[str, Any]:
        """
        宏观策略师 - 分析宏观经济和新闻对板块的影响
        
        职责：
        - 分析国际国内新闻和宏观经济数据
        - 判断对整体市场和不同板块的潜在影响
        - 识别政策导向和宏观趋势
        """
        print("🌐 宏观策略师正在分析...")
        time.sleep(1)
        
        messages, params = prompts.render(
            "sector_strategy.macro_strategist", market=market_data, news=news_data)
        analysis = self.deepseek_client.call_api(messages, **params)
        
        print("  ✓ 宏观策略师分析完成")
        
        return {
            "agent_name": "宏观策略师",
            "agent_role": "分析宏观经济、政策导向、新闻事件对市场和板块的影响",
            "analysis": analysis,
            "focus_areas": ["宏观经济", "政策解读", "新闻事件", "市场情绪", "行业轮动"],
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
        }
    
    def sector_diagnostician_agent(self, sectors_data: Dict, concepts_data: Dict, market_data: Dict) -> Dict[str, Any]:
        """
        板块诊断师 - 分析板块的走势、估值和基本面
        
        职责：
        - 深入分析特定板块的历史走势
        - 评估板块的估值水平
        - 分析板块的成长性和基本面因素
        """
        print("📊 板块诊断师正在分析...")
        time.sleep(1)
        
        # 排序是数据处理，留在代码里；表格的措辞在模板
        sectors_sorted = sorted(sectors_data.items(),
                                key=lambda x: x[1]["change_pct"], reverse=True)
        concepts_sorted = sorted(concepts_data.items(),
                                 key=lambda x: x[1]["change_pct"], reverse=True)
        messages, params = prompts.render(
            "sector_strategy.sector_diagnostician",
            market_overview=self._format_market_overview(market_data),
            sectors_sorted=sectors_sorted, sector_count=len(sectors_data),
            concepts_sorted=concepts_sorted, concept_count=len(concepts_data))
        analysis = self.deepseek_client.call_api(messages, **params)
        
        print("  ✓ 板块诊断师分析完成")
        
        return {
            "agent_name": "板块诊断师",
            "agent_role": "深入分析板块走势、估值水平、基本面因素和成长性",
            "analysis": analysis,
            "focus_areas": ["板块走势", "估值分析", "基本面", "技术形态", "板块轮动"],
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
        }
    
    def fund_flow_analyst_agent(self, fund_flow_data: Dict, north_flow_data: Dict, sectors_data: Dict) -> Dict[str, Any]:
        """
        资金流向分析师 - 分析板块资金流向和主力行为
        
        职责：
        - 实时跟踪主力资金在板块间的流动
        - 分析北向资金的板块偏好
        - 判断资金进攻或撤离的方向
        """
        print("💰 资金流向分析师正在分析...")
        time.sleep(1)
        
        flow_list = fund_flow_data.get("today") or []
        messages, params = prompts.render(
            "sector_strategy.fund_flow",
            update_time=fund_flow_data.get('update_time', 'N/A'),
            inflow_top=sorted(flow_list, key=lambda x: x["main_net_inflow"], reverse=True),
            outflow_top=sorted(flow_list, key=lambda x: x["main_net_inflow"]),
            north=north_flow_data)
        analysis = self.deepseek_client.call_api(messages, **params)
        
        print("  ✓ 资金流向分析师分析完成")
        
        return {
            "agent_name": "资金流向分析师",
            "agent_role": "跟踪板块资金流向，分析主力行为和资金轮动",
            "analysis": analysis,
            "focus_areas": ["资金流向", "主力行为", "北向资金", "板块轮动", "量价配合"],
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
        }
    
    def market_sentiment_decoder_agent(self, market_data: Dict, sectors_data: Dict, concepts_data: Dict) -> Dict[str, Any]:
        """
        市场情绪解码员 - 从多维度解读市场情绪
        
        职责：
        - 量化市场情绪指标
        - 识别过度乐观或恐慌信号
        - 评估板块热度和市场关注度
        """
        print("📈 市场情绪解码员正在分析...")
        time.sleep(1)
        
        by_heat = lambda d: sorted(d.items(), key=lambda x: abs(x[1]["change_pct"]),
                                   reverse=True)
        messages, params = prompts.render(
            "sector_strategy.market_sentiment", market=market_data,
            sectors_by_heat=by_heat(sectors_data),
            concepts_by_heat=by_heat(concepts_data))
        analysis = self.deepseek_client.call_api(messages, **params)
        
        print("  ✓ 市场情绪解码员分析完成")
        
        return {
            "agent_name": "市场情绪解码员",
            "agent_role": "量化市场情绪，识别恐慌贪婪信号，评估板块热度",
            "analysis": analysis,
            "focus_areas": ["市场情绪", "赚钱效应", "热点识别", "恐慌贪婪", "活跃度"],
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
        }
    
    def _format_market_overview(self, market_data):
        """格式化市场概况"""
        if not market_data:
            return "暂无市场数据"
        
        text = ""
        if market_data.get("sh_index"):
            sh = market_data["sh_index"]
            text += f"上证指数: {sh['close']} ({sh['change_pct']:+.2f}%)\n"
        if market_data.get("sz_index"):
            sz = market_data["sz_index"]
            text += f"深证成指: {sz['close']} ({sz['change_pct']:+.2f}%)\n"
        if market_data.get("total_stocks"):
            text += f"涨跌统计: 上涨{market_data['up_count']}只({market_data['up_ratio']:.1f}%)，下跌{market_data['down_count']}只\n"
        
        return text


# 测试函数
if __name__ == "__main__":
    print("=" * 60)
    print("测试智策AI智能体系统")
    print("=" * 60)
    
    # 创建模拟数据
    test_market_data = {
        "sh_index": {"close": 3200, "change_pct": 0.5},
        "sz_index": {"close": 10500, "change_pct": 0.8},
        "total_stocks": 5000,
        "up_count": 3000,
        "up_ratio": 60.0,
        "down_count": 2000
    }
    
    test_news = [
        {"title": "央行宣布降准0.5个百分点", "content": "为支持实体经济发展...", "publish_time": "2024-01-15 10:00"}
    ]
    
    agents = SectorStrategyAgents()
    
    # 测试宏观策略师
    print("\n测试宏观策略师...")
    result = agents.macro_strategist_agent(test_market_data, test_news)
    print(f"分析师: {result['agent_name']}")
    print(f"分析内容长度: {len(result['analysis'])} 字符")
