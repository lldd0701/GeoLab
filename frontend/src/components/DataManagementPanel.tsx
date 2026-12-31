import React, { useEffect, useRef, useState } from 'react';
import { Upload, RefreshCw, CheckCircle, XCircle, FileText } from 'lucide-react';
import { apiGet, apiPost } from '../api';
import { useStore } from '../store';

export const DataManagementPanel: React.FC = () => {
  const notify = useStore((s) => s.notify);
  const [snap, setSnap] = useState<any>(null);
  const [detail, setDetail] = useState<any>(null);
  const [selectedBatch, setSelectedBatch] = useState<string>('');
  const [busy, setBusy] = useState(false);
  const [drag, setDrag] = useState(false);
  const [reportMd, setReportMd] = useState<string>('');
  const fileRef = useRef<HTMLInputElement>(null);

  const load = async () => {
    try {
      const s = await apiGet<any>('/api/v1/ingestion');
      setSnap(s);
    } catch (e: any) { notify(`数据接入状态加载失败: ${e.message}`, 'error'); }
  };

  useEffect(() => { void load(); }, []);

  const loadBatch = async (bid: string) => {
    setSelectedBatch(bid);
    try {
      const d = await apiGet<any>(`/api/v1/ingestion/batch/${encodeURIComponent(bid)}`);
      setDetail(d);
    } catch (e: any) { notify(e.message, 'error'); }
  };

  const uploadFiles = async (files: FileList | File[]) => {
    const arr = Array.from(files).filter((f) => f.name.toLowerCase().endsWith('.csv'));
    if (!arr.length) { notify('请选择 CSV 文件（collar / survey / lithology / assay / structure / density）', 'warn'); return; }
    setBusy(true);
    try {
      const fd = new FormData();
      for (const f of arr) fd.append('files', f, f.name);
      const res = await fetch('/api/v1/ingestion/upload', { method: 'POST', body: fd }).then((r) => r.json());
      if (res.error) throw new Error(res.error);
      const bid = res.batch?.batch_id;
      notify(`已导入 ${arr.length} 个文件${bid ? `，批次 ${bid} 进入审核流程` : ''}`, 'ok');
      await load();
      if (bid) await loadBatch(bid);
    } catch (e: any) {
      notify(`上传失败: ${e.message}`, 'error');
    } finally { setBusy(false); }
  };

  const approve = async () => {
    if (!selectedBatch) return;
    setBusy(true);
    try {
      const r = await apiPost<any>(`/api/v1/ingestion/approve/${encodeURIComponent(selectedBatch)}`, { reviewer: 'frontend-2.0', note: 'Frontend 2.0 审核通过' });
      notify(`批次审核结果: ${r.status || JSON.stringify(r).slice(0, 80)}（通过后将自动重建钻孔轨迹）`, r.status === 'ok' ? 'ok' : 'warn');
      await load();
      await loadBatch(selectedBatch);
    } catch (e: any) { notify(e.message, 'error'); } finally { setBusy(false); }
  };

  const reject = async () => {
    if (!selectedBatch) return;
    setBusy(true);
    try {
      const r = await apiPost<any>(`/api/v1/ingestion/reject/${encodeURIComponent(selectedBatch)}`, { reason: 'Frontend 2.0 用户审核驳回' });
      notify(`批次已驳回: ${r.status || 'ok'}`, 'info');
      await load();
      await loadBatch(selectedBatch);
    } catch (e: any) { notify(e.message, 'error'); } finally { setBusy(false); }
  };

  const badgeClass = (st: string) => st === 'COMPLETED' || st === 'APPROVED' ? 'ok' : st === 'REJECTED' || st === 'FAILED' ? 'err' : st === 'REVIEW_REQUIRED' ? 'warn' : 'info';
  const batches: any[] = snap?.snapshot?.batches || [];
  const sorted = [...batches].reverse();

  return (
    <div style={{ display: 'grid', gridTemplateColumns: '1.35fr 1fr', gap: 10, height: '100%', overflow: 'hidden' }}>
      <div style={{ display: 'flex', flexDirection: 'column', minHeight: 0, overflow: 'auto' }}>
        <div
          className={`dropzone ${drag ? 'drag' : ''}`}
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); void uploadFiles(e.dataTransfer.files); }}
          onClick={() => fileRef.current?.click()}
          style={{ padding: '8px 10px', marginBottom: 8, fontSize: 11.5 }}
        >
          <Upload size={14} style={{ verticalAlign: 'middle', marginRight: 5 }} />
          点击或拖拽 CSV 到此处上传（自动识别 Collar/Survey/Lithology/Assay/Structure/Density → QA/QC → 等待审核，支持多钻孔）
          <input ref={fileRef} type="file" accept=".csv" multiple style={{ display: 'none' }} onChange={(e) => { if (e.target.files) void uploadFiles(e.target.files); e.target.value = ''; }} />
        </div>
        <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--text-2)', marginBottom: 5 }}>
          <span>incoming: {snap?.snapshot?.incoming_dir} · 监控 {snap?.monitor_available ? '可用' : '不可用'} · 当前数据版本 {snap?.snapshot?.current_version || '—'}</span>
          <button className="btn sm" onClick={load}><RefreshCw size={11} /> 刷新</button>
        </div>
        <div className="table-wrap" style={{ border: '1px solid var(--border)', borderRadius: 4 }}>
          <table className="geo-table">
            <thead><tr><th>批次 ID</th><th>状态</th><th>文件</th><th>孔数</th><th>钻孔</th><th>QA错误</th></tr></thead>
            <tbody>
              {sorted.slice(0, 40).map((b) => (
                <tr key={b.batch_id} className={selectedBatch === b.batch_id ? 'selected' : ''} onClick={() => void loadBatch(b.batch_id)}>
                  <td>{b.batch_id}</td>
                  <td><span className={`badge ${badgeClass(b.status)}`}>{b.status}</span></td>
                  <td>{b.n_files}</td><td>{b.n_holes}</td><td style={{ maxWidth: 140, overflow: 'hidden', textOverflow: 'ellipsis' }}>{b.holes}</td>
                  <td>{b.qaqc_error ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div style={{ overflow: 'auto', borderLeft: '1px solid var(--border)', paddingLeft: 10 }}>
        {detail ? (
          <>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
              <b style={{ fontFamily: 'var(--font-mono)' }}>{detail.batch_id || selectedBatch}</b>
              <span className={`badge ${badgeClass(detail.status)}`}>{detail.status}</span>
              {detail.status === 'REVIEW_REQUIRED' && (
                <span style={{ display: 'inline-flex', gap: 4, marginLeft: 'auto' }}>
                  <button className="btn sm primary" disabled={busy} onClick={approve}><CheckCircle size={12} /> 审核通过入库</button>
                  <button className="btn sm" disabled={busy} onClick={reject}><XCircle size={12} /> 驳回</button>
                </span>
              )}
            </div>
            <div style={{ fontSize: 11.5, color: 'var(--text-1)', marginBottom: 6 }}>
              QA/QC 计数: {JSON.stringify(detail.qaqc?.counts || detail.qaqc || {}).slice(0, 220)}
            </div>
            <div className="table-wrap" style={{ maxHeight: 160, border: '1px solid var(--border)', borderRadius: 4 }}>
              <table className="geo-table">
                <thead><tr><th>级别</th><th>规则/孔号</th><th>说明</th></tr></thead>
                <tbody>
                  {(detail.qaqc?.findings || detail.findings || []).slice(0, 50).map((f: any, i: number) => (
                    <tr key={i}><td>{f.severity || f.level || f.rule || '—'}</td><td>{f.hole_id || f.code || ''}</td><td>{(f.message || f.detail || JSON.stringify(f)).slice(0, 120)}</td></tr>
                  ))}
                  {!(detail.qaqc?.findings || detail.findings || []).length && <tr><td colSpan={3} style={{ color: 'var(--text-2)' }}>无 QA/QC 异常发现项</td></tr>}
                </tbody>
              </table>
            </div>
            <button className="btn sm" style={{ marginTop: 8 }} onClick={async () => {
              const r = await apiGet<any>(`/api/v1/ingestion/report/${selectedBatch}`);
              setReportMd(r.markdown || '');
            }}><FileText size={11} /> 查看导入报告</button>
            {reportMd && <pre style={{ fontSize: 10.5, whiteSpace: 'pre-wrap', color: 'var(--text-1)', background: 'var(--bg-2)', padding: 8, borderRadius: 4, maxHeight: 180, overflow: 'auto' }}>{reportMd}</pre>}
          </>
        ) : (
          <div style={{ color: 'var(--text-2)', fontSize: 12, padding: 16 }}>点击左侧批次查看 QA/QC 详情、导入报告并执行审核。只有通过审核的数据才正式进入项目数据版本。</div>
        )}
      </div>
    </div>
  );
};
