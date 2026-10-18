"""应用层兼容导出。共识计算属于领域规则，实现在 domain 层。"""

from stock_platform.domain.research_consensus import ConsensusEngine

__all__ = ["ConsensusEngine"]
