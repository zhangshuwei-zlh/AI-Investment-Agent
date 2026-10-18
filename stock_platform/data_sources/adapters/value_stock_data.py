"""低估值策略所需的行情数据适配器。"""

from __future__ import annotations

from datetime import date

import akshare as ak
import pandas as pd


class ValueStockMarketDataFetcher:
    """隔离低估值策略对 AKShare 日线接口的依赖。"""

    def get_daily_history(self, symbol: str, start_date: date, end_date: date) -> pd.DataFrame:
        return ak.stock_zh_a_hist(
            symbol=symbol,
            period="daily",
            start_date=start_date.strftime("%Y%m%d"),
            end_date=end_date.strftime("%Y%m%d"),
            adjust="qfq",
        )
