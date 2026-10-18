"""单股新闻与公告数据获取模块。

来源顺序：东方财富个股新闻 -> 新浪财经 -> 财联社 -> 同花顺问财新闻/公告。
模块名称为历史遗留，实际不再依赖 qstock。
"""

import http.client
import json
import re
from urllib.parse import urlencode

import pandas as pd
import sys
import warnings
from datetime import datetime, timedelta
import akshare as ak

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


class QStockNewsDataFetcher:
    """新闻数据获取类（多来源，保留历史类名以兼容调用方）。"""
    
    def __init__(self):
        self.max_items = 30  # 最多获取的新闻数量
        self.available = True
        self.last_attempts = []
        print("✓ 新闻数据获取器初始化成功（多来源）")
    
    def get_stock_news(self, symbol):
        """
        获取股票的新闻数据
        
        Args:
            symbol: 股票代码（6位数字）
            
        Returns:
            dict: 包含新闻数据的字典
        """
        data = {
            "symbol": symbol,
            "news_data": None,
            "data_success": False,
            "source": None,
            "attempts": []
        }
        
        if not self.available:
            data["error"] = "qstock库未安装或不可用"
            return data
        
        # 只支持中国股票
        if not self._is_chinese_stock(symbol):
            data["error"] = "新闻数据仅支持中国A股股票"
            return data
        
        try:
            # 获取新闻数据
            self.last_attempts = []
            print(f"📰 正在获取 {symbol} 的最新新闻和公告...")
            news_data = self._get_news_data(symbol)
            data["attempts"] = self.last_attempts
            
            if news_data:
                data["news_data"] = news_data
                item_sources = sorted({item.get("source", "未知来源") for item in news_data.get("items", [])})
                data["source"] = "、".join(item_sources)
                print(f"   ✓ 成功获取 {len(news_data.get('items', []))} 条新闻")
                data["data_success"] = True
                print("✅ 新闻数据获取完成")
            else:
                print("⚠️ 未能获取到新闻数据")
                data["error"] = self._build_attempt_error()
                
        except Exception as e:
            print(f"❌ 获取新闻数据失败: {e}")
            data["error"] = str(e)
        
        return data

    def _record_attempt(self, source, status, detail=""):
        self.last_attempts.append({
            "source": source,
            "status": status,
            "detail": str(detail)[:500] if detail else "",
            "time": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        })

    def _build_attempt_error(self):
        failures = [
            f"{item['source']}：{item['detail'] or item['status']}"
            for item in self.last_attempts if item["status"] != "success"
        ]
        return "；".join(failures) or "所有新闻来源均未返回相关内容"
    
    def _is_chinese_stock(self, symbol):
        """判断是否为中国股票"""
        return symbol.isdigit() and len(symbol) == 6
    
    def _get_news_data(self, symbol):
        """获取新闻数据（使用akshare）"""
        try:
            print(f"   使用 akshare 获取新闻...")
            
            # 主来源：直接访问东方财富个股新闻搜索接口。AkShare 当前版本在
            # stock_news_em 中会用不兼容的正则清洗 `\\u3000`，导致明明有响应
            # 却抛异常，因此不能把它作为主实现。
            news_items = self._get_eastmoney_stock_news_direct(symbol)
            
            # 方法2: 如果没有获取到，尝试获取新浪财经新闻
            if not news_items:
                try:
                    # stock_zh_a_spot_em() - 获取股票信息，包含代码和名称
                    df_info = ak.stock_zh_a_spot_em()
                    
                    # 查找股票名称
                    stock_name = None
                    if df_info is not None and not df_info.empty:
                        match = df_info[df_info['代码'] == symbol]
                        if not match.empty:
                            stock_name = match.iloc[0]['名称']
                            print(f"   找到股票名称: {stock_name}")
                    
                    # 使用股票名称搜索新闻
                    if stock_name:
                        # stock_news_sina - 新浪财经新闻
                        try:
                            df = ak.stock_news_sina(symbol=stock_name)
                            if df is not None and not df.empty:
                                print(f"   ✓ 从新浪财经获取到 {len(df)} 条新闻")
                                self._record_attempt("新浪财经个股新闻", "success", f"{len(df)} 条")
                                
                                for idx, row in df.head(self.max_items).iterrows():
                                    item = {'source': '新浪财经'}
                                    
                                    for col in df.columns:
                                        value = row.get(col)
                                        if value is None or (isinstance(value, float) and pd.isna(value)):
                                            continue
                                        try:
                                            item[col] = str(value)
                                        except:
                                            item[col] = "无法解析"
                                    
                                    if len(item) > 1:
                                        news_items.append(item)
                        except Exception as error:
                            self._record_attempt("新浪财经个股新闻", "failed", error)
                
                except Exception as e:
                    print(f"   ⚠ 从新浪财经获取失败: {e}")
                    self._record_attempt("新浪财经股票名称查询", "failed", e)
            
            # 方法3: 尝试获取财联社电报
            if not news_items or len(news_items) < 5:
                try:
                    # stock_news_cls() - 财联社电报
                    df = ak.stock_news_cls()
                    
                    if df is not None and not df.empty:
                        # 筛选包含股票代码或名称的新闻
                        df_filtered = df[
                            df['内容'].str.contains(symbol, na=False) |
                            df['标题'].str.contains(symbol, na=False)
                        ]
                        
                        if not df_filtered.empty:
                            print(f"   ✓ 从财联社获取到 {len(df_filtered)} 条相关新闻")
                            self._record_attempt("财联社电报", "success", f"{len(df_filtered)} 条")
                            
                            for idx, row in df_filtered.head(self.max_items - len(news_items)).iterrows():
                                item = {'source': '财联社'}
                                
                                for col in df_filtered.columns:
                                    value = row.get(col)
                                    if value is None or (isinstance(value, float) and pd.isna(value)):
                                        continue
                                    try:
                                        item[col] = str(value)
                                    except:
                                        item[col] = "无法解析"
                                
                                if len(item) > 1:
                                    news_items.append(item)
                
                except Exception as e:
                    print(f"   ⚠ 从财联社获取失败: {e}")
                    self._record_attempt("财联社电报", "failed", e)

            # 最后使用项目已有的问财新闻/公告模块。它是针对单只股票的查询，
            # 比“全网热点”API 更适合新闻分析师，也不会依赖失效文档中的接口。
            if not news_items:
                news_items = self._get_wencai_news_and_announcements(symbol)
            
            if not news_items:
                print(f"   未找到股票 {symbol} 的新闻")
                return None
            
            # 限制数量
            news_items = news_items[:self.max_items]
            
            return {
                "items": news_items,
                "count": len(news_items),
                "query_time": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                "date_range": "最近新闻",
                "sources": sorted({item.get("source", "未知来源") for item in news_items}),
            }
            
        except Exception as e:
            print(f"   获取新闻数据异常: {e}")
            import traceback
            traceback.print_exc()
            return None

    def _get_eastmoney_stock_news_direct(self, symbol):
        """直连东方财富个股新闻搜索接口，避免 AkShare 的 JSONP 清洗缺陷。"""
        callback = "jQuery_stock_news"
        request_body = {
            "uid": "",
            "keyword": symbol,
            "type": ["cmsArticleWebOld"],
            "client": "web",
            "clientType": "web",
            "clientVersion": "curr",
            "param": {
                "cmsArticleWebOld": {
                    "searchScope": "default",
                    "sort": "default",
                    "pageIndex": 1,
                    "pageSize": self.max_items,
                    "preTag": "<em>",
                    "postTag": "</em>",
                }
            },
        }
        params = {
            "cb": callback,
            "param": json.dumps(request_body, ensure_ascii=False, separators=(",", ":")),
            "_": str(int(datetime.now().timestamp() * 1000)),
        }
        connection = http.client.HTTPSConnection("search-api-web.eastmoney.com", timeout=20)
        try:
            connection.request(
                "GET",
                "/search/jsonp?" + urlencode(params),
                headers={
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36",
                    "Accept": "*/*",
                    "Referer": f"https://so.eastmoney.com/news/s?keyword={symbol}",
                },
            )
            response = connection.getresponse()
            body = response.read().decode("utf-8", errors="replace").strip()
            if response.status != 200:
                raise RuntimeError(f"东方财富新闻接口返回 HTTP {response.status}")
            prefix = callback + "("
            if not body.startswith(prefix) or not body.endswith(")"):
                raise RuntimeError("东方财富新闻接口返回格式异常")

            payload = json.loads(body[len(prefix):-1])
            records = (payload.get("result") or {}).get("cmsArticleWebOld") or []
            items = []
            for record in records:
                article_code = str(record.get("code", ""))
                article_url = (
                    f"https://finance.eastmoney.com/a/{article_code}.html"
                    if article_code else record.get("url", "")
                )
                clean = lambda value: re.sub(r"<[^>]+>", "", str(value or "")).replace("\\u3000", " ").strip()
                items.append({
                    "source": "东方财富",
                    "title": clean(record.get("title")),
                    "content": clean(record.get("content")),
                    "publish_time": record.get("date", ""),
                    "media": record.get("mediaName", ""),
                    "url": article_url,
                })

            if items:
                self._record_attempt("东方财富个股新闻直连", "success", f"{len(items)} 条")
            else:
                self._record_attempt("东方财富个股新闻直连", "empty", "接口返回空数据")
            return items
        except Exception as error:
            print(f"   ⚠ 东方财富个股新闻直连失败: {error}")
            self._record_attempt("东方财富个股新闻直连", "failed", error)
            return []
        finally:
            connection.close()

    def _get_wencai_news_and_announcements(self, symbol):
        """使用问财作为单股新闻的最后备用源，保留新闻与公告的类型。"""
        try:
            from stock_platform.data_sources.adapters.news_announcement_data import NewsAnnouncementDataFetcher

            result = NewsAnnouncementDataFetcher().get_news_and_announcements(symbol)
            if not result or not result.get("data_success"):
                self._record_attempt("同花顺问财新闻公告", "empty", result.get("error", "未返回结果") if result else "未返回结果")
                return []

            items = []
            for data_type, payload in (
                ("新闻", result.get("news_data")),
                ("公告", result.get("announcement_data")),
            ):
                for raw_item in (payload or {}).get("items", []):
                    item = {"source": "同花顺问财", "data_type": data_type}
                    item.update(raw_item)
                    items.append(item)

            if items:
                self._record_attempt("同花顺问财新闻公告", "success", f"{len(items)} 条")
            else:
                self._record_attempt("同花顺问财新闻公告", "empty", "查询成功但没有可用条目")
            return items[:self.max_items]
        except Exception as error:
            self._record_attempt("同花顺问财新闻公告", "failed", error)
            return []
    
    def format_news_for_ai(self, data):
        """
        将新闻数据格式化为适合AI阅读的文本
        """
        if not data or not data.get("data_success"):
            return "未能获取新闻数据"
        
        text_parts = []
        
        # 新闻数据
        if data.get("news_data"):
            news_data = data["news_data"]
            text_parts.append(f"""
【最新新闻 - {data.get('source') or '多来源'}】
查询时间：{news_data.get('query_time', 'N/A')}
时间范围：{news_data.get('date_range', 'N/A')}
新闻数量：{news_data.get('count', 0)}条
本次来源：{'、'.join(news_data.get('sources', [])) or '未知'}

""")
            
            for idx, item in enumerate(news_data.get('items', []), 1):
                text_parts.append(f"新闻 {idx}:")
                
                # 优先显示的字段
                priority_fields = ['title', 'date', 'time', 'publish_time', 'source', 'data_type', 'content', 'url']
                
                # 先显示优先字段
                for field in priority_fields:
                    if field in item:
                        value = item[field]
                        # 限制content长度
                        if field == 'content' and len(str(value)) > 500:
                            value = str(value)[:500] + "..."
                        text_parts.append(f"  {field}: {value}")
                
                # 再显示其他字段
                for key, value in item.items():
                    if key not in priority_fields and key != 'source':
                        # 跳过过长的字段
                        if len(str(value)) > 300:
                            value = str(value)[:300] + "..."
                        text_parts.append(f"  {key}: {value}")
                
                text_parts.append("")  # 空行分隔
        
        return "\n".join(text_parts)


# 测试函数
if __name__ == "__main__":
    print("测试新闻数据获取（akshare数据源）...")
    print("="*60)
    
    fetcher = QStockNewsDataFetcher()
    
    if not fetcher.available:
        print("❌ 新闻数据获取器不可用")
        sys.exit(1)
    
    # 测试股票
    test_symbols = ["000001", "600519"]  # 平安银行、贵州茅台
    
    for symbol in test_symbols:
        print(f"\n{'='*60}")
        print(f"正在测试股票: {symbol}")
        print(f"{'='*60}\n")
        
        data = fetcher.get_stock_news(symbol)
        
        if data.get("data_success"):
            print("\n" + "="*60)
            print("新闻数据获取成功！")
            print("="*60)
            
            formatted_text = fetcher.format_news_for_ai(data)
            print(formatted_text)
        else:
            print(f"\n获取失败: {data.get('error', '未知错误')}")
        
        print("\n")
