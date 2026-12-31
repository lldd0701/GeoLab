import React, { useEffect, useState } from 'react';
import { Play, Layers, RefreshCw, Ban, FileText } from 'lucide-react';
import { apiGet, apiPost } from '../api';
import { useStore } from '../store';

export const ModelTasksPanel: React.FC = () => {
  const notify = useStore((s) => s.notify);
  const [snap, setSnap] = useState<any>(null);
  const [confirmTask, setConfirmTask] = useState<{ task?: string; chain?: boolean; label: string } | null>(null);
  const [logView, setLogView] = useState<{ id: string; log: string; diff: string } | null>(null);

  const load = async () => {
    try { setSnap(await apiGet('/api/v1/model-updates')); } catch { /* ignore */ }
  };

  useEffect(() => {
    void load();
    const t = window.setInterval(load, 4000);
    return () => window.clearInterval(t);
  }, []);

  const run = async (c: { task?: string; chain?: boolean; label?: string }) => {
    try {
      const r = c.chain
        ? await apiPost('/api/v1/model-updates/chain', { confirm: true })
        : await apiPost('/api/v1/model-updates/run', { task: c.task, confirm: true });
      notify(`模型更新任务已提交: ${c.label || ''}`, 'ok');
      setTimeout(load, 500);
      if (r.status === 'error') notify(r.error, 'error');
    } catch (e: any) { notify(`提交失败: ${e.message}`, 'error'); }
  };

  const badge = (st: string) => st === 'SUCCESS' || st === 'COMPLETED' ? 'ok' : st === 'FAILED' ? 'err' : st === 'RUNNING' || st === 'QUEUED' ? 'warn' : 'muted';
  const runs = snap?.runs || [];
  const recent = [...runs].reverse().slice(0, 30);

  return (
    <div style={{ display: 'grid', gridTemplateColumns: '340px 1fr', gap: 10, height: '100%', overflow: 'hidden' }}>
      <div style={{ overflowY: 'auto', borderRight: '1px solid var(--border)', paddingRight: 8 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
          <b style={{ fontSize: 12 }}>模型更新任务（按依赖推进）</b>
          <button className="btn sm" onClick={load}><RefreshCw size={11} /></button>
        </div>
        {(snap?.tasks || []).map((t: any) => (
          <div key={t.name} className="card-flat" style={{ padding: 6, marginBottom: 5 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <b style={{ fontSize: 11.5 }}>{t.label}</b>
              <span className={`badge ${badge(t.last_status)}`}>{t.last_status || '—'}</span>
            </div>
            <div style={{ fontSize: 10.5, color: 'var(--text-2)', margin: '3px 0' }}>{t.description}</div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span style={{ fontSize: 10, color: 'var(--text-2)' }}>依赖: {t.deps?.length ? t.deps.join(', ') : '无'}</span>
              <button className="btn sm" onClick={() => setConfirmTask({ task: t.name, label: t.label })}><Play size={10} /> 触发</button>
            </div>
          </div>
        ))}
        <button className="btn primary sm" style={{ width: '100%', marginTop: 4 }} onClick={() => setConfirmTask({ chain: true, label: '一键全流程更新（5 项按依赖顺序执行）' })}>
          <Layers size={12} /> 一键按依赖全流程更新
        </button>
      </div>

      <div style={{ overflow: 'auto' }}>
        <table className="geo-table">
          <thead><tr><th>任务实例 ID</th><th>任务</th><th>状态</th><th>创建时间</th><th>生成 run_id</th><th>操作</th></tr></thead>
          <tbody>
            {recent.map((r: any) => (
              <tr key={r.task_run_id}>
                <td>{r.task_run_id}</td><td>{r.label || r.task}</td>
                <td><span className={`badge ${badge(r.status)}`}>{r.status}</span></td>
                <td>{(r.created_at || '').slice(0, 19).replace('T', ' ')}</td>
                <td>{r.run_id || '—'}</td>
                <td>
                  <span style={{ display: 'inline-flex', gap: 4 }}>
                    <button className="btn sm ghost" onClick={async () => {
                      const d = await apiGet(`/api/v1/model-updates/log/${r.task_run_id}`);
                      setLogView({ id: r.task_run_id, log: d.log || '', diff: d.diff || '' });
                    }}><FileText size={11} /> 日志/差异</button>
                    {r.status === 'QUEUED' && <button className="btn sm ghost" onClick={async () => { await apiPost(`/api/v1/model-updates/cancel/${r.task_run_id}`, {}); load(); }}><Ban size={11} /> 取消</button>}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>

        {logView && (
          <div className="modal-backdrop" onClick={() => setLogView(null)}>
            <div className="modal" style={{ width: 780, maxHeight: '80vh' }} onClick={(e) => e.stopPropagation()}>
              <div className="panel-header">运行日志与差异报告 — {logView.id} <button className="btn sm" onClick={() => setLogView(null)}>关闭</button></div>
              <div style={{ padding: 12, overflow: 'auto' }}>
                <div className="section-title" style={{ marginTop: 0 }}>差异报告 (Diff)</div>
                <pre style={{ fontSize: 11, whiteSpace: 'pre-wrap', background: 'var(--bg-2)', padding: 8, borderRadius: 4 }}>{logView.diff || '（暂无差异报告）'}</pre>
                <div className="section-title">任务日志尾部</div>
                <pre style={{ fontSize: 10.5, whiteSpace: 'pre-wrap', background: 'var(--bg-0)', color: 'var(--text-1)', padding: 8, borderRadius: 4, maxHeight: 260, overflow: 'auto' }}>{logView.log || '（无日志）'}</pre>
              </div>
            </div>
          </div>
        )}
      </div>

      {confirmTask && (
        <div className="modal-backdrop" onClick={() => setConfirmTask(null)}>
          <div className="modal" style={{ width: 430 }} onClick={(e) => e.stopPropagation()}>
            <div className="panel-header">确认模型重算</div>
            <div style={{ padding: 16, lineHeight: 1.7, color: 'var(--text-1)' }}>
              确认启动「{confirmTask.label}」？重算生成新版本与差异报告，不覆盖历史模型与历史资源评价结果。
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, padding: 12, borderTop: '1px solid var(--border)' }}>
              <button className="btn" onClick={() => setConfirmTask(null)}>取消</button>
              <button className="btn primary" onClick={() => { run(confirmTask); setConfirmTask(null); }}>确认执行</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
