"""单股研究生产线。

本包承载状态化研究流程：研究契约、岗位配置、专业分析师运行时、
跨维度综合、最终报告生成和风险闸门。它不保存页面状态，也不直接依赖 HTTP。
"""

from stock_platform.research.graph import StockResearchGraph

__all__ = ["StockResearchGraph"]
