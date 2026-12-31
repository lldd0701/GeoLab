import React, { useEffect, useRef, useState } from 'react';
import { ChevronDown, ChevronUp, Download } from 'lucide-react';
import { useStore, type BottomTab } from '../store';
import { apiGet } from '../api';
import type { DrillholeDetail } from '../types';
import { XYChart, HistogramChart } from './charts';
import { DataManagementPanel } from './DataManagementPanel';
import { ModelTasksPanel } from './ModelTasksPanel';
import { fmtNum } from '../three/colorMaps';

const TABS: { id: BottomTab; label: string }[] = [
  { id: 'table', label: '数据表' },
  { id: 'assay', label: '化验曲线' },
  { id: 'grade_stats', label: '品位统计' },
  { id: 'variogram', label: '变异函数' },
  { id: 'cross_validation', label: '交叉验证' },
  { id: 'grade_tonnage', label: '品位吨位曲线' },
  { id: 'data_mgmt', label: '数据管理' },
  { id: 'logs', label: '运行日志' },
  { id: 'tasks', label: '任务状态' },
];

function theoCurve(m: any, hMax: number): [number, number][] {
  const a = m.range_ || 30;
  const c0 = m.nugget || 0, cs = m.sill || 1;
  const out: [number, number][] = [];
  for (let i = 0; i <= 80; i++) {
    const h = (i / 80) * hMax;
    let g = c0;
    if (m.model_name === 'spherical') {
      const r = h / a;
      g = r >= 1 ? cs : c0 + (cs - c0) * (1.5 * r - 0.5 * r * r * r);
    } else if (m.model_name === 'exponential') {
      g = c0 + (cs - c0) * (1 - Math.exp((-3 * h) / a));
    } else {
      g = c0 + (cs - c0) * (1 - Math.exp((-3 * h * h) / (a * a)));
    }
    out.push([h, g]);
  }
  return out;
}

export const AnalysisWorkspace: React.FC = () => {
  const s = useStore();
  const [dragging, setDragging] = useState(false);
  const startYRef = useRef(0);
  const startHRef = useRef(0);
  const [tableRows, setTableRows] = useState<any[]>([]);
  const [stats, setStats] = useState<any>(null);
  const [statsEl, setStatsEl] = useState('Mo');
  const [vario, setVario] = useState<any>(null);
  const [cv, setCv] = useState<any>(null);
  const [gt, setGt] = useState<any>(null);
  const [gtEl, setGtEl] = useState('Mo');
  const [cutoff, setCutoff] = useState('0.6');
  const [logs, setLogs] = useState<any>(null);

  useEffect(() => {
    if (!dragging) return;
    const move = (e: MouseEvent) => {
      s.setBottomHeight(startHRef.current + (startYRef.current - e.clientY));
    };
    const up = () => setDragging(false);
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
    return () => { window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up); };
  }, [dragging]);

  useEffect(() => {
    if (!s.bottomOpen) return;
    const ds = s.context === 'emas01' && s.objects['bm-emas']?.visible ? 'orebit_vein' : 'local';
    if (s.bottomTab === 'table') {
      if (s.selectedBlockIds.length) {
        Promise.all(s.selectedBlockIds.slice(0, 150).map((id) => apiGet(`/api/v1/block/${encodeURIComponent(id)}?dataset=${ds}`)))
          .then((rs) => setTableRows(rs.filter((r: any) => r.found))).catch(() => {});
      } else {
        fetch('/api/v1/blocks/query', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ dataset: ds, run_id: s.blockRunId, element: ds === 'orebit_vein' ? 'Au' : (s.blockColorField.match(/^(Mo|Cu|Re|Au|Ag)$/) ? s.blockColorField : 'Mo'), min_grade: s.blockMinGrade, limit: 200 }),
        }).then((r) => r.json()).then(async (q) => {
          const ids = q.block_ids || [];
          const rows = await Promise.all(ids.slice(0, 120).map((id: string) => apiGet(`/api/v1/block/${encodeURIComponent(id)}?dataset=${ds}`)));
          setTableRows(rows.filter((r: any) => r.found));
        }).catch(() => setTableRows([]));
      }
    } else if (s.bottomTab === 'grade_stats') {
      apiGet(`/api/v1/analysis/grade-stats?dataset=${ds}&run_id=${encodeURIComponent(s.blockRunId)}&element=${statsEl}`).then(setStats).catch(() => {});
    } else if (s.bottomTab === 'variogram' && !vario) {
      apiGet('/api/v1/analysis/variogram').then(setVario).catch(() => {});
    } else if (s.bottomTab === 'cross_validation' && !cv) {
      apiGet('/api/v1/analysis/cross-validation').then(setCv).catch(() => {});
    } else if (s.bottomTab === 'grade_tonnage') {
      apiGet(`/api/v1/analysis/grade-tonnage?dataset=${ds}&run_id=${encodeURIComponent(s.blockRunId)}&element=${gtEl}`).then(setGt).catch(() => {});
    } else if (s.bottomTab === 'logs') {
      apiGet('/api/v1/logs').then(setLogs).catch(() => {});
    }
  }, [s.bottomOpen, s.bottomTab, s.blockRunId, s.blockColorField, s.blockMinGrade, s.context, s.selectedBlockIds, statsEl, gtEl]);

  if (!s.bottomOpen) {
    return (
      <div className="bottom-workspace">
        <div className="bottom-tabs">
          {TABS.map((t) => (
            <div key={t.id} className={`bottom-tab ${s.bottomTab === t.id ? 'active' : ''}`} onClick={() => s.setBottom(t.id)}>{t.label}</div>
          ))}
          <div style={{ marginLeft: 'auto' }}>
            <button className="btn icon sm ghost" title="展开底部工作区" onClick={() => s.setBottom(s.bottomTab)}><ChevronUp size={13} /></button>
          </div>
        </div>
      </div>
    );
  }

  const h: DrillholeDetail | null = s.selectedHole;
  const expPts: [number, number][] = (vario?.experimental || []).map((r: any) => [r.lag_center, r.semivariance]);
  const models = vario?.models || [];
  const maxLag = expPts.length ? Math.max(...expPts.map((p) => p[0])) : 100;

  return (
    <div className="bottom-workspace">
      <div className="drag-handle" onMouseDown={(e) => { setDragging(true); startYRef.current = e.clientY; startHRef.current = s.bottomHeight; }} />
      <div className="bottom-tabs">
        {TABS.map((t) => (
          <div key={t.id} className={`bottom-tab ${s.bottomTab === t.id ? 'active' : ''}`} onClick={() => s.setBottom(t.id)}>{t.label}</div>
        ))}
        <div style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 4 }}>
          <button className="btn icon sm ghost" title="收起底部工作区" onClick={() => useStore.setState({ bottomOpen: false })}><ChevronDown size={13} /></button>
        </div>
      </div>

      <div style={{ height: s.bottomHeight - 32, overflow: 'auto', padding: 8 }}>
        {s.bottomTab === 'table' && (
          <div style={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--text-2)', marginBottom: 5 }}>
              <span>块体查询结果（当前条件前 {tableRows.length} 条 · 点击行在三维中定位块体）</span>
              <span>
                <button className="btn sm ghost" onClick={() => {
                  const csv = ['block_id,grade_Mo,grade_Cu,grade_Au,grade_Ag,tonnage,domain,level',
                    ...tableRows.map((r) => `${r.block_id},${r.grades?.Mo ?? ''},${r.grades?.Cu ?? ''},${r.grades?.Au ?? ''},${r.grades?.Ag ?? ''},${r.tonnage ?? ''},${r.domain},${r.level}`)].join('\n');
                  const a = document.createElement('a');
                  a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }));
                  a.download = 'geolab_blocks_export.csv'; a.click();
                }}><Download size={11} /> 导出 CSV</button>
              </span>
            </div>
            <div className="table-wrap" style={{ flex: 1, border: '1px solid var(--border)', borderRadius: 3 }}>
              <table className="geo-table">
                <thead><tr><th>block_id</th><th>Mo(%)</th><th>Cu(%)</th><th>Au(g/t)</th><th>Ag(g/t)</th><th>Domain</th><th>层级</th><th>吨位(t)</th><th>体积(m³)</th></tr></thead>
                <tbody>
                  {tableRows.map((r: any) => (
                    <tr key={r.block_id} className={s.selectedBlock?.block_id === r.block_id ? 'selected' : ''} onClick={() => s.focusBlock(r.block_id, r.dataset)}>
                      <td>{r.block_id}</td>
                      <td>{r.grades?.Mo != null ? r.grades.Mo.toFixed(4) : '—'}</td>
                      <td>{r.grades?.Cu != null ? r.grades.Cu.toFixed(4) : '—'}</td>
                      <td>{r.grades?.Au != null ? r.grades.Au.toFixed(2) : '—'}</td>
                      <td>{r.grades?.Ag != null ? r.grades.Ag.toFixed(1) : '—'}</td>
                      <td>{r.domain}</td><td>L{r.level}</td>
                      <td>{r.tonnage ? r.tonnage.toFixed(0) : '—'}</td>
                      <td>{r.volume ? r.volume.toFixed(0) : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {s.bottomTab === 'assay' && (
          h ? (
            <div style={{ display: 'grid', gridTemplateColumns: '220px 1fr 1fr', gap: 12, height: '100%' }}>
              <div style={{ overflowY: 'auto' }}>
                <div style={{ fontWeight: 700, fontSize: 12, marginBottom: 4 }}>{h.hole_id} · {h.collar.total_depth.toFixed(1)} m</div>
                {h.lithology.slice(0, 40).map((l, i) => (
                  <div key={i} style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 10.5, marginBottom: 2 }}>
                    <span style={{ width: 10, height: 10, background: l.color, borderRadius: 1, flexShrink: 0 }} />
                    <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-2)' }}>{l.from.toFixed(1)}–{l.to.toFixed(1)}</span>
                    <b>{l.code}</b>
                  </div>
                ))}
              </div>
              {Object.entries(h.assay).sort((a, b) => {
                const pri = ['Mo', 'Au', 'Ag', 'Cu', 'Pb', 'Zn'];
                const ia = pri.indexOf(a[0]), ib = pri.indexOf(b[0]);
                return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
              }).slice(0, 2).map(([an, arr]) => (
                <div key={an} style={{ overflow: 'hidden' }}>
                  <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--text-1)' }}>{an} 品位–深度曲线 ({arr[0]?.unit})</div>
                  <XYChart
                    xLabel="孔深 (m)" height={162}
                    series={[{ label: `${an} (${arr[0]?.unit})`, color: '#e8b54a', points: arr.map((r) => [r.from, r.value]) }]}
                  />
                </div>
              ))}
              {!Object.keys(h.assay).length && <div style={{ color: 'var(--text-2)', fontSize: 12, padding: 12 }}>该孔暂无化验品位记录（CKR 孔含 Au/Ag 品位）。</div>}
            </div>
          ) : (
            <div style={{ color: 'var(--text-2)', padding: 20, fontSize: 12 }}>尚未选中钻孔。点击三维钻孔轨迹，或在右侧 Inspector 钻孔页输入 DH-003 / CKR-001。</div>
          )
        )}

        {s.bottomTab === 'grade_stats' && (
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.4fr', gap: 14, alignItems: 'start' }}>
            <div>
              <div className="form-row" style={{ maxWidth: 240 }}>
                <label>分析元素</label>
                <select className="select sm" value={statsEl} onChange={(e) => setStatsEl(e.target.value)}>
                  {['Mo', 'Cu', 'Re', 'Au', 'Ag'].map((x) => <option key={x}>{x}</option>)}
                </select>
              </div>
              {stats && (
                <>
                  <div className="kv-grid">
                    <span className="k">样本块数</span><span className="v">{stats.n} / {stats.n_total} ({stats.unit})</span>
                    <span className="k">均值 ± 标准差</span><span className="v">{fmtNum(stats.mean, 4)} ± {fmtNum(stats.std, 4)}</span>
                    <span className="k">P10 / 中位数</span><span className="v">{fmtNum(stats.p10, 4)} / {fmtNum(stats.median, 4)}</span>
                    <span className="k">P90 / 最大值</span><span className="v">{fmtNum(stats.p90, 4)} / {fmtNum(stats.max, 4)}</span>
                  </div>
                  <div className="section-title">组合样统计（既有 composites）</div>
                  <div className="table-wrap"><table className="geo-table">
                    <thead><tr><th>元素</th><th>N</th><th>均值</th><th>标准差</th><th>最大</th></tr></thead>
                    <tbody>{Object.entries(stats.composite_stats || {}).map(([k, v]: [string, any]) => (
                      <tr key={k}><td>{k}</td><td>{v.n}</td><td>{v.mean.toFixed(3)}</td><td>{v.std.toFixed(3)}</td><td>{v.max.toFixed(3)}</td></tr>
                    ))}</tbody>
                  </table></div>
                </>
              )}
            </div>
            {stats && <div><div style={{ fontSize: 11.5, fontWeight: 600, marginBottom: 4 }}>{stats.element} 品位频率直方图 ({stats.unit})</div><HistogramChart counts={stats.histogram.counts} edges={stats.histogram.edges} height={190} /></div>}
          </div>
        )}

        {s.bottomTab === 'variogram' && (
          <div style={{ display: 'grid', gridTemplateColumns: '1.6fr 1fr', gap: 14 }}>
            <XYChart
              xLabel="距离 lag h (m)" yLabel="Semivariance γ(h)" height={195}
              series={[
                { label: '实验变异函数 (Matheron)', color: '#e8b54a', kind: 'scatter', points: expPts },
                ...models.map((m: any, i: number) => ({
                  label: `${m.model_name} (r²=${(m.r2 ?? 0).toFixed(3)})`,
                  color: ['#4f9cf7', '#22c55e', '#ef4444'][i % 3], kind: 'line' as const,
                  points: theoCurve(m, maxLag * 1.1),
                })),
              ]}
            />
            <div className="table-wrap">
              <div style={{ fontSize: 11, color: 'var(--text-2)', marginBottom: 5 }}>拟合参数（来源: {vario?.run_id || '—'}）</div>
              <table className="geo-table">
                <thead><tr><th>模型</th><th>块金</th><th>基台</th><th>变程</th><th>R²</th></tr></thead>
                <tbody>{models.map((m: any) => (
                  <tr key={m.model_name}><td>{m.model_name}</td><td>{m.nugget.toFixed(4)}</td><td>{m.sill.toFixed(4)}</td><td>{m.range_.toFixed(2)}</td><td>{m.r2?.toFixed(4)}</td></tr>
                ))}</tbody>
              </table>
            </div>
          </div>
        )}

        {s.bottomTab === 'cross_validation' && (
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 12 }}>
            <div>
              <div style={{ fontSize: 11, fontWeight: 600 }}>Mo 组合样 LOOCV 实测 vs 预测 (%)</div>
              <XYChart diagonal height={185} series={[{ label: 'CV 样品', color: '#4f9cf7', kind: 'scatter', points: (cv?.points || []).map((p: any) => [p.actual, p.estimated]) }]} />
            </div>
            <div>
              <div style={{ fontSize: 11, fontWeight: 600 }}>01-Emas Au LOOCV (g/t)</div>
              <XYChart diagonal height={185} series={[{ label: 'Au 样品', color: '#e8b54a', kind: 'scatter', points: (cv?.orebit_au?.points || []).map((p: any) => [p.actual, p.estimated]) }]} />
              {cv?.orebit_au?.mae != null && <div style={{ fontSize: 10.5, color: 'var(--text-2)' }}>记录重算 MAE={cv.orebit_au.mae.toFixed(3)} · RMSE={cv.orebit_au.rmse.toFixed(3)}</div>}
            </div>
            <div>
              <div style={{ fontSize: 11, color: 'var(--text-2)', marginBottom: 4 }}>分域验证指标 (cv_summary.json)</div>
              <table className="geo-table">
                <thead><tr><th>域</th><th>N</th><th>MAE</th><th>RMSE</th><th>R²</th></tr></thead>
                <tbody>
                  {Object.entries(cv?.summary?.loocv_by_domain || {}).map(([k, v]: [string, any]) => (
                    <tr key={k}><td>{k}</td><td>{v.n}</td><td>{v.mae != null ? v.mae.toFixed(4) : '—'}</td><td>{v.rmse != null ? v.rmse.toFixed(4) : '—'}</td><td>{v.r2 != null ? v.r2.toFixed(3) : '—'}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {s.bottomTab === 'grade_tonnage' && (
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.3fr', gap: 14 }}>
            <div>
              <div className="form-row" style={{ maxWidth: 320 }}>
                <label>元素</label>
                <select className="select sm" value={gtEl} onChange={(e) => setGtEl(e.target.value)}>
                  {['Mo', 'Cu', 'Re', 'Au', 'Ag'].map((x) => <option key={x}>{x}</option>)}
                </select>
              </div>
              <div className="form-row" style={{ maxWidth: 460 }}>
                <label>自定义 Cut-off</label>
                <input className="input sm" type="number" step="0.01" value={cutoff} onChange={(e) => setCutoff(e.target.value)} />
                <button className="btn sm primary" onClick={() => {
                  const v = Number(cutoff);
                  if (!Number.isFinite(v)) return;
                  apiGet(`/api/v1/analysis/grade-tonnage?dataset=${s.context === 'emas01' && s.objects['bm-emas']?.visible ? 'orebit_vein' : 'local'}&run_id=${encodeURIComponent(s.blockRunId)}&element=${gtEl}&cutoffs=${encodeURIComponent(cutoff)}`).then((r) => {
                    setGt((prev: any) => prev ? { ...prev, rows: [...r.rows] } : r);
                  });
                }}>加入曲线</button>
                <button className="btn sm" onClick={() => {
                  const v = Number(cutoff);
                  if (!Number.isFinite(v)) return;
                  s.setContext('local-mo');
                  s.patchObject('bm-local', { visible: true });
                  s.setBlockParams({ blockFilterElement: gtEl, blockMinGrade: v, blockColorField: gtEl });
                  s.notify(`已在三维应用 Cut-off 过滤: ${gtEl} ≥ ${v}`, 'ok');
                }}>应用到三维块体</button>
              </div>
              <div className="table-wrap" style={{ maxHeight: 190 }}>
                <table className="geo-table">
                  <thead><tr><th>Cut-off</th><th>矿量 (t)</th><th>平均品位</th><th>金属量 (t)</th><th>块数</th></tr></thead>
                  <tbody>{(gt?.rows || []).map((r: any, i: number) => (
                    <tr key={i}><td>{r.cutoff}</td><td>{(r.ore_tonnage / 1e6).toFixed(2)} Mt</td><td>{r.average_grade?.toFixed(4)}</td><td>{r.metal_tonnes?.toFixed(0)}</td><td>{r.n_blocks}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            </div>
            <XYChart
              xLabel={`Cut-off (${gt?.unit || ''})`} yLabel="矿量 (百万吨 Mt)" height={195}
              series={[
                { label: '矿量 (Mt)', color: '#4f9cf7', kind: 'line', points: (gt?.curve || []).map((p: any) => [p.cutoff, p.ore_tonnage / 1e6]) },
              ]}
            />
          </div>
        )}

        {s.bottomTab === 'data_mgmt' && <DataManagementPanel />}

        {s.bottomTab === 'logs' && (
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
            <pre style={{ margin: 0, fontSize: 10.5, fontFamily: 'var(--font-mono)', color: 'var(--text-1)', background: 'var(--bg-0)', padding: 8, borderRadius: 4, maxHeight: 230, overflow: 'auto' }}>{logs?.['webapp.out.log'] || '（暂无 webapp.out.log）'}</pre>
            <pre style={{ margin: 0, fontSize: 10.5, fontFamily: 'var(--font-mono)', color: 'var(--text-1)', background: 'var(--bg-0)', padding: 8, borderRadius: 4, maxHeight: 230, overflow: 'auto' }}>{logs?.['webapp.err.log'] || '（无错误日志）'}</pre>
          </div>
        )}

        {s.bottomTab === 'tasks' && <ModelTasksPanel />}
      </div>
    </div>
  );
};
