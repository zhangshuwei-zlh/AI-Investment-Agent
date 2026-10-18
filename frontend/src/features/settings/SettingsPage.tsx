export default function SettingsPage() {
  return <>
    <section className="page-lead">
      <span>SYSTEM SETTINGS</span><h1>环境配置</h1>
      <p>敏感密钥仅由后端进程从 <code>.env</code> 加载，修改后需重启 API 服务。</p>
    </section>
    <div className="settings-grid">
      <section className="panel"><h3>运行状态</h3><div className="setting-row"><span>后端 API</span><code>http://127.0.0.1:8000</code></div><div className="setting-row"><span>React 前端</span><code>http://127.0.0.1:3000</code></div><div className="setting-row"><span>运行数据</span><code>data/（统一 SQLite 与运行状态）</code></div></section>
      <section className="panel"><h3>本地鉴权提示</h3><p className="settings-copy">写操作通过 <code>API_AUTH_TOKEN</code> 校验。生产环境不要把该密钥放入前端的 <code>VITE_*</code> 变量。</p></section>
      <section className="panel"><h3>数据源与模型</h3><div className="setting-list"><span>DeepSeek / OpenAI 兼容模型</span><span>同花顺问财选股数据</span><span>Tushare、AKShare 与行情服务</span><span>邮件与 Webhook 通知</span></div></section>
    </div>
  </>;
}
