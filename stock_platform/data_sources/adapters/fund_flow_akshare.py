"""
资金流向数据获取模块。

东方财富的个股逐日资金流使用专用 HTTPS 客户端直连，避免全局 requests
补丁或系统代理影响该公开接口；同花顺快照与 Tushare 保留为备用来源。
"""

import http.client
import json
from io import StringIO
from urllib.parse import urlencode

import pandas as pd
import sys
import time
import warnings
from datetime import datetime, timedelta
from stock_platform.data_sources.manager import data_source_manager
from stock_platform.data_sources.adapters.fund_flow_snapshot_cache import (
    FundFlowSnapshotCache,
    get_fund_flow_snapshot_cache,
)

# 应用请求补丁（请求头/超时）
from stock_platform.data_sources.support.akshare_helper import patch_requests
patch_requests()

warnings.filterwarnings('ignore')

# 设置标准输出编码为 UTF-8（仅在 Windows 命令行环境）。
def _setup_stdout_encoding():
    """不依赖展示框架地设置 Windows 标准输出编码。"""
    if sys.platform == 'win32' and hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='ignore')
        except (AttributeError, OSError):
            pass

_setup_stdout_encoding()


class FundFlowAkshareDataFetcher:
    """资金流向数据获取类（使用akshare数据源）"""

    # 只对连续失败做短暂冷却。历史资金流是资金分析的主依据，不能因为一次
    # 短暂断连就在很长时间内持续降级为单时点快照。
    _eastmoney_last_failure_at: datetime | None = None
    _eastmoney_cooldown_seconds = 90
    
    def __init__(self, snapshot_cache: FundFlowSnapshotCache | None = None):
        self.days = 30  # 获取最近30个交易日
        self.available = True
        self.last_attempts = []
        self.snapshot_cache = snapshot_cache or get_fund_flow_snapshot_cache()
        print("[OK] 资金流向数据获取器初始化成功（akshare数据源）")
    
    def get_fund_flow_data(self, symbol):
        """
        获取个股资金流向数据
        
        Args:
            symbol: 股票代码（6位数字）
            
        Returns:
            dict: 包含资金流向数据的字典
        """
        self.last_attempts = []
        data = {
            "symbol": symbol,
            "fund_flow_data": None,
            "data_success": False,
            "data_quality": "failed",
            "source": "akshare_eastmoney",
            "attempts": []
        }
        
        # 只支持中国股票
        if not self._is_chinese_stock(symbol):
            data["error"] = "资金流向数据仅支持中国A股股票"
            return data
        
        try:
            print(f"[资金流向] 正在获取 {symbol} 的资金流向数据...")
            
            # 确定市场
            market = self._get_market(symbol)
            
            # 获取资金流向数据
            fund_flow_data = self._get_individual_fund_flow(symbol, market)
            data["attempts"] = self.last_attempts
            
            if fund_flow_data:
                data["fund_flow_data"] = fund_flow_data
                data["source"] = fund_flow_data.get("source", data["source"])
                is_daily_detail = fund_flow_data.get("data_granularity") == "daily_detail"
                data["data_quality"] = "complete" if is_daily_detail else "degraded"
                if not is_daily_detail:
                    data["warning"] = fund_flow_data.get(
                        "warning",
                        "东方财富逐日资金流不可用；当前仅使用同花顺实时快照，不能判断近30日趋势。",
                    )
                print(f"   [OK] 成功获取 {len(fund_flow_data.get('data', []))} 条资金流数据")
                data["data_success"] = True
                print("[完成] 资金流向数据获取完成")
            else:
                print("[警告] 未能获取到资金流向数据")
                data["error"] = self._build_attempt_error()
                
        except Exception as e:
            print(f"[ERROR] 获取资金流向数据失败: {e}")
            data["error"] = str(e)
        
        return data

    def _record_attempt(self, source, status, detail=""):
        """记录每个来源的结果，供前端和历史报告解释数据质量。"""
        self.last_attempts.append({
            "source": source,
            "status": status,
            "detail": str(detail)[:500] if detail else "",
            "time": datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        })

    def _build_attempt_error(self):
        failed = [
            f"{item['source']}：{item['detail'] or item['status']}"
            for item in self.last_attempts if item["status"] != "success"
        ]
        return "；".join(failed) or "所有资金流数据源均未返回数据"
    
    def _is_chinese_stock(self, symbol):
        """判断是否为中国股票"""
        return symbol.isdigit() and len(symbol) == 6
    
    def _get_market(self, symbol):
        """
        根据股票代码判断市场
        上海证券交易所: sh (60开头, 688开头)
        深圳证券交易所: sz (00开头, 30开头)
        北京证券交易所: bj (8开头, 4开头)
        """
        if symbol.startswith('60') or symbol.startswith('688'):
            return 'sh'
        elif symbol.startswith('00') or symbol.startswith('30'):
            return 'sz'
        elif symbol.startswith('8') or symbol.startswith('4'):
            return 'bj'
        else:
            # 默认深圳
            return 'sz'
    
    def _get_individual_fund_flow(self, symbol, market):
        """获取个股资金流向数据。

        顺序：东方财富直连逐日明细 -> 页面静态表解析 -> Tushare 授权数据 -> 同花顺后台快照缓存。
        最后一项只读取本地缓存，绝不在用户的研究请求中抓取全市场数据。
        """
        try:
            # 不通过 AkShare 的 requests 实现访问东方财富：项目的全局请求补丁
            # 会影响该接口，而 http.client 不读取 requests 的代理/补丁状态。
            # 同一 TLS 错误已在短暂冷却期内出现时，直接跳过，避免拖慢研究。
            recent_failure = self.__class__._eastmoney_last_failure_at
            if recent_failure and (datetime.now() - recent_failure).total_seconds() < self._eastmoney_cooldown_seconds:
                self._record_attempt(
                    "eastmoney_direct", "skipped",
                    f"最近一次连接失败仍在 {self._eastmoney_cooldown_seconds} 秒冷却期内，已跳过重复直连",
                )
            else:
                try:
                    print(f"   [东方财富直连] 正在获取资金流向 (市场: {market})...")

                    eastmoney_df = self._get_eastmoney_daily_fund_flow(symbol, market)
                    if eastmoney_df is not None and not eastmoney_df.empty:
                        print(f"   [东方财富直连] 获取到 {len(eastmoney_df)} 条资金流向数据")
                        self._record_attempt("eastmoney_direct", "success")
                        return self._records_from_dataframe(
                            eastmoney_df, market, "eastmoney_direct", "daily_detail"
                        )
                    self._record_attempt("eastmoney_direct", "empty", "接口返回空数据")
                except Exception as e:
                    print(f"   [东方财富直连] 获取失败: {e}")
                    self._record_attempt("eastmoney_direct", "failed", e)
                    self.__class__._eastmoney_last_failure_at = datetime.now()

            # 部分网络环境会拒绝 push2his 数据接口，但允许访问公开展示页。
            # 仅当 HTML 中已经包含完整历史表时才使用该来源；该页面若只是
            # JavaScript 壳，解析不到表格会明确失败，而不会伪造历史数据。
            try:
                page_df = self._get_eastmoney_page_fund_flow(symbol)
                if page_df is not None and len(page_df) >= 20:
                    self._record_attempt("eastmoney_page_html", "success", f"解析公开页面 {len(page_df)} 条")
                    return self._records_from_dataframe(
                        page_df, market, "eastmoney_page_html", "daily_detail"
                    )
                self._record_attempt("eastmoney_page_html", "empty", "页面未包含至少 20 个交易日资金流表")
            except Exception as error:
                self._record_attempt("eastmoney_page_html", "failed", error)

            # 先尝试 Tushare 授权数据。它是稳定的结构化接口，且会很快明确
            # 返回权限状态；不能把耗时的全市场快照放在它之前。
            if data_source_manager.tushare_available:
                try:
                    print(f"   [Tushare] 正在获取资金流向数据...")
                    ts_code = data_source_manager._convert_to_ts_code(symbol)
                    end_date = datetime.now().strftime('%Y%m%d')
                    start_date = (datetime.now() - timedelta(days=self.days * 2)).strftime('%Y%m%d')
                    df = data_source_manager.tushare_api.moneyflow(
                        ts_code=ts_code, start_date=start_date, end_date=end_date
                    )
                    if df is not None and not df.empty:
                        df = df.rename(columns={
                            'trade_date': '日期', 'buy_sm_amount': '小单买入',
                            'sell_sm_amount': '小单卖出', 'buy_md_amount': '中单买入',
                            'sell_md_amount': '中单卖出', 'buy_lg_amount': '大单买入',
                            'sell_lg_amount': '大单卖出', 'buy_elg_amount': '超大单买入',
                            'sell_elg_amount': '超大单卖出', 'net_mf_amount': '净额'
                        })
                        self._record_attempt("tushare_moneyflow", "success")
                        return self._records_from_dataframe(
                            df.head(self.days), market, "tushare_moneyflow", "daily_detail"
                        )
                    self._record_attempt("tushare_moneyflow", "empty", "接口返回空数据")
                except Exception as error:
                    print(f"   [Tushare] 获取失败: {error}")
                    self._record_attempt("tushare_moneyflow", "failed", error)
            else:
                self._record_attempt("tushare_moneyflow", "unavailable", "未配置 Token")

            ths_snapshot = self.snapshot_cache.lookup(symbol)
            if ths_snapshot:
                freshness = ths_snapshot.get("cache_freshness", "unknown")
                self._record_attempt("akshare_ths_cached_snapshot", "success", f"读取后台缓存（{freshness}）")
                ths_snapshot["market"] = market
                return ths_snapshot
            self._record_attempt(
                "akshare_ths_cached_snapshot",
                "unavailable",
                "后台资金流快照尚未生成；系统将继续使用量价降级数据",
            )

            return None
            
        except Exception as e:
            print(f"   获取资金流向数据异常: {e}")
            self._record_attempt("fund_flow_fetcher", "failed", e)
            return None

    def _get_eastmoney_daily_fund_flow(self, symbol, market):
        """直连东方财富公开接口，返回与 AkShare 一致的逐日资金流表。

        此处故意使用标准库 ``http.client``，不经过 requests/AkShare：项目中
        部分数据源需要 requests 补丁，但该补丁会导致东方财富关闭连接。
        """
        market_map = {"sh": 1, "sz": 0, "bj": 0}
        if market not in market_map:
            raise ValueError(f"不支持的市场代码: {market}")

        params = {
            # 网页本身使用 JSONP 请求该接口；保持 callback 参数并兼容解包，
            # 避免以不符合网页协议的裸 JSON 形态访问。
            "cb": f"jQuery_fund_flow_{int(time.time() * 1000)}",
            "lmt": "0",
            "klt": "101",
            "secid": f"{market_map[market]}.{symbol}",
            "fields1": "f1,f2,f3,f7",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65",
            "ut": "b2884a393a59ad64002292a3e90d46a5",
            "_": str(int(time.time() * 1000)),
        }
        path = "/api/qt/stock/fflow/daykline/get?" + urlencode(params)
        cookie = self._warm_eastmoney_session(symbol)
        payload = self._request_eastmoney_json(path, symbol=symbol, cookie=cookie)
        klines = (payload.get("data") or {}).get("klines") or []
        if not klines:
            return pd.DataFrame()

        raw_columns = [
            "日期", "主力净流入-净额", "小单净流入-净额", "中单净流入-净额",
            "大单净流入-净额", "超大单净流入-净额", "主力净流入-净占比",
            "小单净流入-净占比", "中单净流入-净占比", "大单净流入-净占比",
            "超大单净流入-净占比", "收盘价", "涨跌幅", "-", "-",
        ]
        dataframe = pd.DataFrame([item.split(",") for item in klines], columns=raw_columns)
        dataframe = dataframe.loc[:, ~dataframe.columns.duplicated()]
        columns = [
            "日期", "收盘价", "涨跌幅", "主力净流入-净额", "主力净流入-净占比",
            "超大单净流入-净额", "超大单净流入-净占比", "大单净流入-净额",
            "大单净流入-净占比", "中单净流入-净额", "中单净流入-净占比",
            "小单净流入-净额", "小单净流入-净占比",
        ]
        dataframe = dataframe[columns]
        dataframe["日期"] = pd.to_datetime(dataframe["日期"], errors="coerce").dt.date
        for column in columns[1:]:
            dataframe[column] = pd.to_numeric(dataframe[column], errors="coerce")
        dataframe = dataframe.dropna(subset=["日期"]).reset_index(drop=True)
        if len(dataframe) < 20:
            raise RuntimeError(f"东方财富历史资金流仅返回 {len(dataframe)} 个交易日，少于趋势分析所需的 20 日")
        return dataframe

    @staticmethod
    def _eastmoney_headers(*, cookie: str = "") -> dict[str, str]:
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Origin": "https://data.eastmoney.com",
            "Referer": "https://data.eastmoney.com/",
            "Connection": "keep-alive",
        }
        if cookie:
            headers["Cookie"] = cookie
        return headers

    def _warm_eastmoney_session(self, symbol: str) -> str:
        """请求公开页面以取得会话 Cookie；失败时仍继续尝试公开 JSON 接口。"""
        connection = http.client.HTTPSConnection("data.eastmoney.com", timeout=12)
        try:
            connection.request("GET", f"/zjlx/{symbol}.html", headers=self._eastmoney_headers())
            response = connection.getresponse()
            response.read()
            cookies = []
            for name, value in response.getheaders():
                if name.lower() == "set-cookie" and value:
                    cookies.append(value.split(";", 1)[0])
            return "; ".join(cookies)
        except Exception:
            return ""
        finally:
            connection.close()

    def _request_eastmoney_json(self, path: str, *, symbol: str, cookie: str) -> dict:
        """带会话预热和退避重试地读取公开历史资金流接口。"""
        errors: list[str] = []
        for attempt in range(3):
            connection = http.client.HTTPSConnection("push2his.eastmoney.com", timeout=20)
            try:
                headers = self._eastmoney_headers(cookie=cookie)
                headers["Referer"] = f"https://data.eastmoney.com/zjlx/{symbol}.html"
                connection.request("GET", path, headers=headers)
                response = connection.getresponse()
                body = response.read()
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status}")
                return self._decode_eastmoney_payload(body)
            except Exception as error:
                errors.append(str(error))
                if attempt < 2:
                    time.sleep(0.5 * (attempt + 1))
            finally:
                connection.close()
        raise RuntimeError("东方财富历史资金流接口连续失败：" + " | ".join(errors[-3:]))

    @staticmethod
    def _decode_eastmoney_payload(body: bytes) -> dict:
        """解析东方财富返回的 JSON 或 ``callback(JSON)`` JSONP 载荷。"""
        text = body.decode("utf-8-sig").strip()
        if not text:
            raise RuntimeError("响应正文为空")
        first_brace = text.find("{")
        if first_brace > 0:
            if not text.endswith(")"):
                raise RuntimeError("JSONP 响应格式不完整")
            text = text[first_brace:-1]
        payload = json.loads(text)
        if not isinstance(payload, dict):
            raise RuntimeError("响应不是 JSON 对象")
        return payload

    def _get_eastmoney_page_fund_flow(self, symbol: str) -> pd.DataFrame:
        """从东方财富公开页面的服务端 HTML 提取历史表，作为接口不可达时的备用。

        页面大多由 JavaScript 再请求数据，因此这不是主来源；只有网页响应已经
        带有完整表格时，它才会成功。这样不会依赖用户浏览器的登录态或缓存。
        """
        connection = http.client.HTTPSConnection("data.eastmoney.com", timeout=20)
        try:
            connection.request("GET", f"/zjlx/{symbol}.html", headers=self._eastmoney_headers())
            response = connection.getresponse()
            body = response.read()
            if response.status != 200:
                raise RuntimeError(f"东方财富页面返回 HTTP {response.status}")
        finally:
            connection.close()

        tables = pd.read_html(StringIO(body.decode("utf-8", errors="replace")))
        candidates = [self._normalise_eastmoney_page_table(table) for table in tables]
        candidates = [table for table in candidates if table is not None]
        return max(candidates, key=len) if candidates else pd.DataFrame()

    @staticmethod
    def _normalise_eastmoney_page_table(table: pd.DataFrame) -> pd.DataFrame | None:
        """将公开页的多层表头转换为内部统一的资金流字段。"""
        if table is None or table.empty:
            return None
        frame = table.copy()
        frame.columns = ["".join(str(part) for part in column if str(part) != "nan") if isinstance(column, tuple) else str(column) for column in frame.columns]
        aliases = {
            "日期": "日期", "收盘价": "收盘价", "涨跌幅": "涨跌幅",
            "主力净流入净额": "主力净流入-净额", "主力净流入净占比": "主力净流入-净占比",
            "超大单净流入净额": "超大单净流入-净额", "超大单净流入净占比": "超大单净流入-净占比",
            "大单净流入净额": "大单净流入-净额", "大单净流入净占比": "大单净流入-净占比",
            "中单净流入净额": "中单净流入-净额", "中单净流入净占比": "中单净流入-净占比",
            "小单净流入净额": "小单净流入-净额", "小单净流入净占比": "小单净流入-净占比",
        }
        rename: dict[str, str] = {}
        for column in frame.columns:
            normalized = str(column).replace(" ", "").replace("\n", "")
            for label, target in aliases.items():
                if label in normalized:
                    rename[column] = target
                    break
        frame = frame.rename(columns=rename)
        required = {"日期", "收盘价", "涨跌幅", "主力净流入-净额", "超大单净流入-净额", "大单净流入-净额"}
        if not required.issubset(frame.columns):
            return None
        frame["日期"] = pd.to_datetime(frame["日期"], errors="coerce").dt.date
        for column in frame.columns:
            if column != "日期":
                frame[column] = frame[column].map(FundFlowAkshareDataFetcher._parse_eastmoney_number)
        return frame.dropna(subset=["日期"]).reset_index(drop=True)

    @staticmethod
    def _parse_eastmoney_number(value):
        if isinstance(value, (int, float)):
            return value
        text = str(value).strip().replace(",", "")
        if not text or text in {"-", "--", "nan"}:
            return None
        multiplier = 1.0
        if text.endswith("亿"):
            multiplier, text = 1e8, text[:-1]
        elif text.endswith("万"):
            multiplier, text = 1e4, text[:-1]
        if text.endswith("%"):
            text = text[:-1]
        try:
            return float(text) * multiplier
        except ValueError:
            return None

    def _records_from_dataframe(self, df, market, source, granularity):
        """将 DataFrame 转换成可保存和可审计的数据结构。"""
        df = df.tail(self.days).iloc[::-1].reset_index(drop=True)
        data_list = []
        for _, row in df.iterrows():
            item = {}
            for col in df.columns:
                value = row.get(col)
                if value is None or (isinstance(value, float) and pd.isna(value)):
                    continue
                item[col] = value if isinstance(value, (int, float)) else str(value)
            if item:
                data_list.append(item)
        return {
            "data": data_list,
            "days": len(data_list),
            "columns": df.columns.tolist(),
            "market": market,
            "source": source,
            "data_granularity": granularity,
            "query_time": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            "data_as_of": str(data_list[0].get("日期")) if data_list else None,
        }

    def format_fund_flow_for_ai(self, data):
        """
        将资金流向数据格式化为适合AI阅读的文本
        """
        if not data or not data.get("data_success"):
            return "未能获取资金流向数据"
        
        text_parts = []
        
        fund_flow_data = data.get("fund_flow_data")
        if fund_flow_data:
            if fund_flow_data.get("data_granularity") == "volume_price_proxy":
                rows = fund_flow_data.get("data") or []
                latest = rows[0] if rows else {}
                return f"""
【量价活跃度（资金流降级数据）】
主力资金逐日明细不可用。本材料仅来自本次已获取的 K 线成交量，不能推断主力、超大单或大单净流入。
数据限制：{fund_flow_data.get('limitation', '不可替代资金净流向数据')}
最近交易日：{latest.get('日期', 'N/A')}
- 收盘价：{latest.get('收盘价', 'N/A')}
- 涨跌幅：{latest.get('涨跌幅', 'N/A')}
- 成交量：{latest.get('成交量', 'N/A')}
- 量比（相对前5日）：{latest.get('量比（相对前5日）', 'N/A')}

只能讨论成交活跃度和量价确认；若需判断资金净流入，必须标记为数据不足。
"""
            if fund_flow_data.get("data_granularity") == "market_snapshot":
                item = (fund_flow_data.get("data") or [{}])[0]
                return f"""
【同花顺个股资金流市场快照】
来源：AkShare 转同花顺数据中心（全市场实时排名快照）
股票代码：{data.get('symbol', 'N/A')}
查询时间：{fund_flow_data.get('query_time', 'N/A')}

当前快照：
- 最新价：{item.get('最新价', 'N/A')}
- 涨跌幅：{item.get('涨跌幅', 'N/A')}
- 换手率：{item.get('换手率', 'N/A')}
- 流入资金：{item.get('流入资金', 'N/A')}
- 流出资金：{item.get('流出资金', 'N/A')}
- 资金净额：{item.get('净额', 'N/A')}
- 成交额：{item.get('成交额', 'N/A')}

重要限制：这是一时点市场快照，不是逐日资金流明细；只能说明当前资金状态，不能据此推断近30日持续流入或流出趋势。
"""

            text_parts.append(f"""
【个股资金流向数据 - {fund_flow_data.get('source', data.get('source', 'akshare'))}】
股票代码：{data.get('symbol', 'N/A')}
市场：{fund_flow_data.get('market', 'N/A').upper()}
交易日数：最近{fund_flow_data.get('days', 0)}个交易日
查询时间：{fund_flow_data.get('query_time', 'N/A')}

═══════════════════════════════════════
[资金流向详细数据]
═══════════════════════════════════════
""")
            
            # 显示每个交易日的数据
            for idx, item in enumerate(fund_flow_data.get('data', []), 1):
                date = item.get('日期', 'N/A')
                close_price = item.get('收盘价', 'N/A')
                change_pct = item.get('涨跌幅', 'N/A')
                
                text_parts.append(f"""
第 {idx} 个交易日 ({date}):
  基本信息:
    - 收盘价: {close_price}
    - 涨跌幅: {change_pct}%
  
  主力资金:
    - 主力净流入-净额: {item.get('主力净流入-净额', 'N/A')}
    - 主力净流入-净占比: {item.get('主力净流入-净占比', 'N/A')}%
  
  超大单:
    - 超大单净流入-净额: {item.get('超大单净流入-净额', 'N/A')}
    - 超大单净流入-净占比: {item.get('超大单净流入-净占比', 'N/A')}%
  
  大单:
    - 大单净流入-净额: {item.get('大单净流入-净额', 'N/A')}
    - 大单净流入-净占比: {item.get('大单净流入-净占比', 'N/A')}%
  
  中单:
    - 中单净流入-净额: {item.get('中单净流入-净额', 'N/A')}
    - 中单净流入-净占比: {item.get('中单净流入-净占比', 'N/A')}%
  
  小单:
    - 小单净流入-净额: {item.get('小单净流入-净额', 'N/A')}
    - 小单净流入-净占比: {item.get('小单净流入-净占比', 'N/A')}%
""")
            
            # 添加统计汇总
            text_parts.append("""
═══════════════════════════════════════
[统计汇总 - 最近30个交易日]
═══════════════════════════════════════
""")
            
            # 计算统计数据
            data_list = fund_flow_data.get('data', [])
            if data_list:
                # 主力净流入统计
                main_inflow_list = [item.get('主力净流入-净额', 0) for item in data_list if isinstance(item.get('主力净流入-净额'), (int, float))]
                if main_inflow_list:
                    total_main_inflow = sum(main_inflow_list)
                    avg_main_inflow = total_main_inflow / len(main_inflow_list)
                    positive_days = len([x for x in main_inflow_list if x > 0])
                    negative_days = len([x for x in main_inflow_list if x < 0])
                    
                    text_parts.append(f"""
主力资金统计:
  - 累计净流入: {total_main_inflow:.2f}
  - 平均每日净流入: {avg_main_inflow:.2f}
  - 净流入天数: {positive_days}天
  - 净流出天数: {negative_days}天
  - 净流入占比: {positive_days/len(main_inflow_list)*100:.1f}%
""")
                
                # 涨跌幅统计
                change_pct_list = [item.get('涨跌幅', 0) for item in data_list if isinstance(item.get('涨跌幅'), (int, float))]
                if change_pct_list:
                    avg_change = sum(change_pct_list) / len(change_pct_list)
                    up_days = len([x for x in change_pct_list if x > 0])
                    down_days = len([x for x in change_pct_list if x < 0])
                    
                    text_parts.append(f"""
股价统计:
  - 平均涨跌幅: {avg_change:.2f}%
  - 上涨天数: {up_days}天
  - 下跌天数: {down_days}天
  - 上涨占比: {up_days/len(change_pct_list)*100:.1f}%
""")
        
        return "\n".join(text_parts)


# 测试函数
if __name__ == "__main__":
    print("测试资金流向数据获取（akshare数据源）...")
    print("="*60)
    
    fetcher = FundFlowAkshareDataFetcher()
    
    if not fetcher.available:
        print("[ERROR] 资金流向数据获取器不可用")
        sys.exit(1)
    
    # 测试股票
    test_symbols = [
        ("000001", "平安银行"),
        ("600519", "贵州茅台"),
        ("000858", "五粮液")
    ]
    
    for symbol, name in test_symbols:
        print(f"\n{'='*60}")
        print(f"正在测试股票: {name} ({symbol})")
        print(f"{'='*60}\n")
        
        data = fetcher.get_fund_flow_data(symbol)
        
        if data.get("data_success"):
            print("\n" + "="*60)
            print("资金流向数据获取成功！")
            print("="*60)
            
            formatted_text = fetcher.format_fund_flow_for_ai(data)
            # 只显示前2000个字符
            preview = formatted_text[:2000] if len(formatted_text) > 2000 else formatted_text
            print(preview)
            if len(formatted_text) > 2000:
                print(f"... (共 {len(formatted_text)} 字符)")
        else:
            print(f"\n获取失败: {data.get('error', '未知错误')}")
        
        print("\n")
