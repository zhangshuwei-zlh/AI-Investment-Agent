# 报告导出模块迁移记录

## 盘点结论

当前项目有三套股票报告导出实现：

- `stock_platform/infrastructure/reporting/pdf_generator.py`：当前主股票分析页面实际使用，支持内存 PDF 和 Markdown。
- `pdf_generator_fixed.py`：修复版本，额外包含 HTML 导出逻辑，目前未发现主入口调用。
- `pdf_generator_pandoc.py`：Pandoc 版本，依赖外部命令和不同的 Markdown 格式，目前未发现主入口调用。

它们不是可以直接删除的完全重复文件。当前采用统一出口：

```text
React 页面
  → services/api/（下载接口）
  → infrastructure/reporting/pdf_generator.py（内容生成）
```

应用层的新代码使用：

```python
from stock_platform.infrastructure.reporting import StockReportExporter
```

## 后续清理条件

只有在完成以下检查后，才合并或移除 fixed/pandoc 版本：

1. 全仓库调用方扫描；
2. Markdown 内容对比；
3. PDF/HTML 输出对比；
4. Pandoc 可用和不可用两种环境验证；
5. React 下载交互回归测试。
