import React, { useEffect, useRef, useState } from 'react';
import { Send, Trash2, ShieldCheck, Wrench, ChevronRight, Bot, Settings2, Play } from 'lucide-react';
import { useStore } from '../store';
import { apiGet, apiPost } from '../api';
import type { AIStatus } from '../types';

export const AIAssistantPanel: React.FC = () => {
  const s = useStore();
  const [ai, setAi] = useState<AIStatus | null>(null);
  const [input, setInput] = useState('');
  const [tab, setTab] = useState<'chat' | 'tools' | 'records'>('chat');
  const [toolDefs, setToolDefs] = useState<any[]>([]);
  const [provOpen, setProvOpen] = useState(false);
  const [provForm, setProvForm] = useState({ provider: 'mock', model: '', base_url: '' });
  const msgEnd = useRef<HTMLDivElement>(null);
  const lastLen = useRef(0);
  const directivesTimer = useRef<number | null>(null);

  const statusInFlight = useRef(false);
  const applyAndFetchStatus = async () => {
    if (statusInFlight.current) return;
    statusInFlight.current = true;
    try {
      const st = await apiGet<AIStatus>('/api/v1/ai/status');
      setAi(st);
      setProvForm({ provider: st.config.provider, model: st.config.model || '', base_url: st.config.base_url || '' });
      if (st.scene_directives && st.scene_directives.length) {
        // 消费式返回的场景指令，按顺序同步执行，避免并发轮询与延迟定时器交叉覆盖上下文
        useStore.getState().applyDirectives(st.scene_directives);
      }
    } catch {
      // 后端短暂重连时静默
    } finally {
      statusInFlight.current = false;
    }
  };

  useEffect(() => {
    if (!s.aiOpen) return;
    void applyAndFetchStatus();
    const t = window.setInterval(applyAndFetchStatus, 1200);
    return () => window.clearInterval(t);
  }, [s.aiOpen]);

  useEffect(() => {
    if (ai && ai.history.length !== lastLen.current) {
      lastLen.current = ai.history.length;
      window.setTimeout(() => msgEnd.current?.scrollIntoView({ behavior: 'smooth' }), 60);
    }
  }, [ai?.history.length]);

  useEffect(() => {
    if (tab === 'tools' && !toolDefs.length) {
      apiGet('/api/v1/tools').then((r) => setToolDefs(r.specs || [])).catch(() => {});
    }
  }, [tab]);

  const send = async (text: string) => {
    const t = text.trim();
    if (!t) return;
    setInput('');
    try {
      const r = await apiPost('/api/v1/ai/chat', { text: t });
      if (r.status === 'busy') s.notify('助手正忙或等待确认，请先处理当前任务', 'warn');
      await new Promise((res) => setTimeout(res, 200));
      void applyAndFetchStatus();
    } catch (e: any) {
      s.notify(`AI 请求失败: ${e.message}`, 'error');
    }
  };

  const confirm = async (approved: boolean) => {
    try {
      await apiPost('/api/v1/ai/confirm', { approved });
      window.setTimeout(applyAndFetchStatus, 300);
    } catch (e: any) {
      s.notify(e.message, 'error');
    }
  };

  const saveProvider = async () => {
    try {
      const r = await apiPost<any>('/api/v1/ai/provider', provForm);
      if (r.status === 'error') s.notify(r.error || '配置失败', 'error');
      else {
        s.notify('模型配置已切换（API Key 仍仅由后端环境变量/.env 读取）', 'ok');
        setProvOpen(false);
        void applyAndFetchStatus();
      }
    } catch (e: any) { s.notify(e.message, 'error'); }
  };

  return (
    <div className="right-panel ai-wide" style={{ width: s.workspace === 'ai' ? 430 : s.aiWidth || 370 }}>
      <div className="panel-header" style={{ gap: 4 }}>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}><Bot size={14} color="var(--accent)" /> AI Geological Assistant</span>
        <div style={{ display: 'flex', gap: 3 }}>
          <button className="btn icon sm ghost" title="Provider 配置（密钥不落前端）" onClick={() => setProvOpen(!provOpen)}><Settings2 size={13} /></button>
          <button className="btn icon sm ghost" title="清空当前对话上下文" onClick={async () => { await apiPost('/api/v1/ai/clear', {}); void applyAndFetchStatus(); }}><Trash2 size={13} /></button>
          <button className="btn icon sm ghost" title="收起助手" onClick={() => s.setAiOpen(false)}>×</button>
        </div>
      </div>

      <div style={{ padding: '5px 8px', borderBottom: '1px solid var(--border)', background: 'var(--bg-1)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: 11 }}>
        <span style={{ color: 'var(--text-2)' }}>
          模型: <b style={{ color: 'var(--text-0)' }}>{ai?.provider?.model || ai?.config?.model || 'mock'}</b>
          <span className={`badge ${ai?.config?.provider === 'mock' ? 'warn' : 'ok'}`} style={{ marginLeft: 5 }}>{ai?.config?.provider || '—'}</span>
        </span>
        <span className="badge info">{ai?.provider?.tool_count ?? 16} 工具</span>
      </div>

      {provOpen && (
        <div style={{ padding: 8, borderBottom: '1px solid var(--border)', background: 'var(--bg-2)', fontSize: 11.5 }}>
          <div className="form-row">
            <label>Provider</label>
            <select className="select sm" value={provForm.provider} onChange={(e) => setProvForm({ ...provForm, provider: e.target.value })}>
              <option value="mock">mock（本地演示模式，无需密钥）</option>
              <option value="openai">openai（兼容 OpenAI API：Kimi/DeepSeek/GLM/豆包）</option>
            </select>
          </div>
          <div className="form-row">
            <label>Model Name</label>
            <input className="input sm" value={provForm.model} onChange={(e) => setProvForm({ ...provForm, model: e.target.value })} placeholder="如 moonshot-v1-8k / deepseek-chat" />
          </div>
          <div className="form-row">
            <label>API Base URL</label>
            <input className="input sm" value={provForm.base_url} onChange={(e) => setProvForm({ ...provForm, base_url: e.target.value })} placeholder="https://api.moonshot.cn/v1" />
          </div>
          <div style={{ fontSize: 10.5, color: 'var(--text-2)', lineHeight: 1.5, marginBottom: 6 }}>
            API Key 只保存在本地环境变量或项目根 .env（GEOLAB_AI_API_KEY），永不传入浏览器。修改后立即生效（运行时切换，不写密钥文件）。
          </div>
          <button className="btn primary sm" onClick={saveProvider}>应用非密钥配置</button>
        </div>
      )}

      <div style={{ display: 'flex', borderBottom: '1px solid var(--border)', background: 'var(--bg-2)' }}>
        {[{ id: 'chat', label: '对话' }, { id: 'tools', label: '工具接口 (16)' }, { id: 'records', label: `调用记录 (${ai?.tool_log.length || 0})` }].map((t) => (
          <button key={t.id} className="btn sm ghost" onClick={() => setTab(t.id as any)} style={{
            flex: 1, borderRadius: 0, height: 28, fontSize: 11,
            color: tab === t.id ? 'var(--accent)' : 'var(--text-2)',
            borderBottom: tab === t.id ? '2px solid var(--accent)' : '2px solid transparent',
          }}>{t.label}</button>
        ))}
      </div>

      {tab === 'tools' && (
        <div className="panel-body" style={{ padding: 6 }}>
          {toolDefs.map((t) => (
            <div key={t.name} className="card-flat" style={{ padding: 7 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <code style={{ fontSize: 11.5, fontWeight: 700, color: 'var(--accent)' }}>{t.name}</code>
                <span style={{ display: 'flex', gap: 3 }}>
                  {t.requires_confirmation && <span className="badge warn">需确认</span>}
                  {t.long_running && <span className="badge info">异步</span>}
                </span>
              </div>
              <div style={{ fontSize: 11, color: 'var(--text-1)', marginTop: 3, lineHeight: 1.45 }}>{t.description}</div>
              <div style={{ fontSize: 10, color: 'var(--text-2)', marginTop: 3 }}>参数: {t.parameters.length ? t.parameters.join(', ') : '（无参数）'}</div>
            </div>
          ))}
        </div>
      )}

      {tab === 'records' && (
        <div className="panel-body" style={{ padding: 6 }}>
          {!(ai?.tool_log || []).length && <div style={{ padding: 14, color: 'var(--text-2)' }}>暂无本次会话工具调用记录。点击“对话”页的场景按钮试试。</div>}
          {[...(ai?.tool_log || [])].reverse().map((r: any, i: number) => (
            <div key={i} className="msg-tool">
              <div className="tool-head">
                <span style={{ color: 'var(--accent)', fontWeight: 700 }}><Wrench size={11} style={{ verticalAlign: 'middle', marginRight: 4 }} />{r.tool}</span>
                <span className={`badge ${r.status === 'ok' ? 'ok' : 'err'}`}>{r.status}</span>
              </div>
              <div style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--text-2)' }}>{JSON.stringify(r.arguments)}</div>
              <div style={{ fontSize: 10.5, color: 'var(--text-1)', marginTop: 3, maxHeight: 70, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {JSON.stringify(r.result).slice(0, 260)}
              </div>
            </div>
          ))}
        </div>
      )}

      {tab === 'chat' && (
        <div className="chat-area">
          <div className="scenario-chips">
            {(ai?.scenarios || [
              { id: 'A', label: 'A 地质查询', prompt: '显示 DH-003，查看其轨迹、岩性和 Mo 化验曲线' },
            ]).map((sc) => (
              <button key={sc.id} className="scenario-chip" title={sc.prompt} disabled={ai?.busy} onClick={() => send(sc.prompt)}>
                {sc.label}
              </button>
            ))}
          </div>

          {ai?.pending && (
            <div style={{ margin: 8, padding: 10, background: 'rgba(230,162,60,0.14)', border: '1px solid var(--warn)', borderRadius: 5 }}>
              <div style={{ fontWeight: 700, color: 'var(--warn)', fontSize: 12, display: 'flex', alignItems: 'center', gap: 5 }}><ShieldCheck size={14} /> 写操作需确认后执行</div>
              <div style={{ fontSize: 11.5, margin: '5px 0', fontFamily: 'var(--font-mono)', wordBreak: 'break-all' }}>
                {ai.pending.name}({JSON.stringify(ai.pending.arguments)})
              </div>
              <div style={{ display: 'flex', gap: 8 }}>
                <button className="btn primary sm" onClick={() => confirm(true)}><Play size={11} /> 确认执行</button>
                <button className="btn sm" onClick={() => confirm(false)}>取消</button>
              </div>
            </div>
          )}

          <div className="chat-messages">
            {!(ai?.history || []).length && (
              <div style={{ color: 'var(--text-2)', fontSize: 12, lineHeight: 1.7, padding: 8 }}>
                <b style={{ color: 'var(--text-0)' }}>自然语言调用 GeoLab 建模能力。</b><br />
                AI 只调用注册的 16 个工具（固定 Schema 校验），不执行任意代码。查询类直接执行；导入/轨迹重建/模型重算须确认。<br />
                点击上方 <b>A–H 场景按钮</b> 即可体验完整联动，例如 A 自动定位 DH-003 并绘制化验曲线，B 自动过滤 Mo&gt;0.1% 块体。
              </div>
            )}
            {(ai?.history || []).map((m, idx) => {
              if (m.kind === 'user') return <div key={idx} className="msg-user">{m.plain}</div>;
              if (m.kind === 'assistant') {
                return (
                  <div key={idx} className="msg-assistant">
                    <div style={{ fontSize: 10, color: 'var(--ok)', marginBottom: 2 }}>助手 · {(m.at || '').slice(11, 19)}</div>
                    {m.plain}
                    {m.actions?.length ? (
                      <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap', marginTop: 5 }}>
                        {m.actions.map((a: any, aiIdx: number) => {
                          if (a.kind === 'confirm') return null;
                          return (
                            <button key={aiIdx} className="btn sm" onClick={() => {
                              if (a.kind === 'locate_hole') s.focusHole(a.payload);
                              else if (a.kind === 'locate_block') s.focusBlock(a.payload, 'local');
                              else if (a.kind === 'refresh_task') { s.setBottom('tasks'); }
                            }}><ChevronRight size={11} /> {a.label || a.kind}</button>
                          );
                        })}
                      </div>
                    ) : null}
                  </div>
                );
              }
              return (
                <div key={idx} className="msg-tool">
                  <div className="tool-head">
                    <span style={{ color: 'var(--accent)', fontWeight: 600 }}><Wrench size={11} style={{ verticalAlign: 'middle', marginRight: 4 }} />{m.tool || '工具调用'}</span>
                    <span style={{ fontSize: 10, color: 'var(--text-2)' }}>{m.tool_args?.slice(0, 40)}</span>
                  </div>
                  {m.table && (
                    <div className="table-wrap" style={{ maxHeight: 180 }}>
                      <table className="geo-table">
                        <thead><tr>{m.table.headers.slice(0, 4).map((h, i) => <th key={i}>{h}</th>)}</tr></thead>
                        <tbody>
                          {m.table.rows.slice(0, 12).map((row, ri) => (
                            <tr key={ri} onClick={() => {
                              // 点击结果行中的 block_id 或孔号尝试定位
                              const joined = row.join(' ');
                              const hm = joined.match(/(?:CKR|DH)-\d{3}/i);
                              const bm = joined.match(/G2-DEMO-[^\s|,]+/);
                              if (hm) s.focusHole(hm[0].toUpperCase());
                              else if (bm) s.focusBlock(bm[0], 'local');
                            }}>{row.slice(0, 4).map((c, ci) => <td key={ci} title={c}>{c.slice(0, 90)}</td>)}</tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                  {(m.images || []).map((src, ii) => (
                    <img key={ii} src={src} className="tool-img" alt="工具分析图" onClick={() => window.open(src, '_blank')} />
                  ))}
                </div>
              );
            })}
            {ai?.busy && <div style={{ color: 'var(--accent)', fontSize: 11.5, padding: 6 }}>⏳ 正在调用模型与地质工具…</div>}
            <div ref={msgEnd} />
          </div>

          <div className="chat-input-row">
            <textarea
              className="chat-input" value={input}
              placeholder="输入指令，例如：定位 DH-003 或 Mo > 0.1% 块体…"
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void send(input); } }}
            />
            <button className="btn primary" style={{ height: 34 }} disabled={ai?.busy || !!ai?.pending} onClick={() => void send(input)}><Send size={14} /></button>
          </div>
        </div>
      )}
    </div>
  );
};
