"""股票输入的应用层规范化。"""
from __future__ import annotations


def parse_stock_list(stock_input: str) -> list[str]:
    """支持换行、逗号和空格分隔，并保持首次出现的顺序去重。"""
    if not stock_input or not stock_input.strip():
        return []
    stocks: list[str] = []
    for line in stock_input.strip().splitlines():
        normalized = line.replace(",", " ")
        stocks.extend(code.strip() for code in normalized.split() if code.strip())
    return list(dict.fromkeys(stocks))
