import React, { useEffect, useState } from 'react';
import { Crosshair, Grid3x3, Layers, Box, LocateFixed, Info } from 'lucide-react';
import { useStore } from '../store';
import { apiGet } from '../api';
import type { BlockDetail } from '../types';
import { fmtNum } from '../three/colorMaps';

const ANALYTES = ['Mo', 'Cu', 'Re', 'Au', 'Ag'];

export const PropertiesInspector: React.FC = () => {
  const s = useStore();
  const [tab, setTab] = useState<'hole' | 'block' | 'object' | 'scene'>('scene');
  const [holeInput, setHoleInput] = useState('DH-003');
  const [blockInput, setBlockInput] = useState('');
  const [holeQueryResult, setHoleQueryResult] = useState<any>(null);
  const [blockQueryList, setBlockQueryList] = useState<any>(null);
  const [meshMeta, setMeshMeta] = useState<any>(null);

  useEffect(() => {
    if (s.selectedHole) setTab('hole');
  }, [s.selectedHole]);
  useEffect(() => {
    if (s.selectedBlock) setTab('block');
  }, [s.selectedBlock]);

  const obj = s.tree?.objects.find((o) => o.id === s.selectedObjectId) || null;
  useEffect(() => {
    if (obj && s.selectedObjectId && (obj.kind === 'mesh' || obj.kind === 'orebody')) {
      setMeshMeta(null);
      apiGet(`/api/v1/mesh/${obj.id}/meta`).then(setMeshMeta).catch(() => setMeshMeta(null));
    }
  }, [obj?.id]);

  const doHoleSearch = async (hid: string) => {
    const id = (hid || holeInput).trim().toUpperCase();
    if (!id) return;
    s.focusHole(id);
  };

  const runBlockQuery = async () => {
    const isEmas = s.context === 'emas01' || s.blockDataset === 'orebit_vein';
    const ds = isEmas ? 'orebit_vein' : 'local';
    const el = isEmas ? 'Au' : (s.blockColorField.match(/^(Mo|Cu|Re|Au|Ag)$/) ? s.blockColorField : 'Mo');
    const r = await fetch('/api/v1/blocks/query', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dataset: ds, run_id: s.blockRunId, element: el, min_grade: s.blockMinGrade, limit: 100 }),
    }).then((x) => x.json());
    setBlockQueryList(r);
  };

  const h = s.selectedHole;
  const b: BlockDetail | null = s.selectedBlock;

  return (
    <div className="right-panel">
      <div className="panel-header">
        <span>Properties Inspector</span>
        <span className="panel-subtitle">属性与查询</span>
      </div>
      <div style={{ display: 'flex', borderBottom: '1px solid var(--border)', background: 'var(--bg-2)' }}>
        {[
          { id: 'scene', label: '图层/场景', icon: <Layers size={12} /> },
          { id: 'hole', label: '钻孔', icon: <Crosshair size={12} /> },
          { id: 'block', label: '块体', icon: <Grid3x3 size={12} /> },
          { id: 'object', label: '对象', icon: <Box size={12} /> },
        ].map((t) => (
          <button key={t.id} className="btn sm ghost" onClick={() => setTab(t.id as any)} style={{
            flex: 1, borderRadius: 0, height: 28, borderBottom: tab === t.id ? '2px solid var(--accent)' : '2px solid transparent',
            color: tab === t.id ? 'var(--accent)' : 'var(--text-2)', fontWeight: tab === t.id ? 600 : 400,
          }}>{t.icon}{t.label}</button>
        ))}
      </div>

      <div className="panel-body">
        {tab === 'scene' && (
          <>
            <div className="section-title">当前空间上下文</div>
            <div className="kv-grid">
              <span className="k">场景</span><span className="v" style={{ fontFamily: 'var(--font-sans)' }}>{s.contexts.find((c) => c.id === s.context)?.name}</span>
              <span className="k">CRS</span><span className="v">{s.contexts.find((c) => c.id === s.context)?.crs}</span>
              <span className="k">渲染偏移</span><span className="v">{s.contexts.find((c) => c.id === s.context)?.render_origin.join(', ')}</span>
            </div>
            <div style={{ fontSize: 11, color: 'var(--text-2)', marginTop: 6, lineHeight: 1.55, background: 'var(--bg-2)', padding: 7, borderRadius: 4 }}>
              {s.contexts.find((c) => c.id === s.context)?.note}
            </div>

            <div className="section-title">可见图层属性（当前场景）</div>
            {(s.tree?.objects || []).filter((o) => o.context === s.context && (s.objects[o.id]?.visible || o.id === s.selectedObjectId)).map((o) => {
              const ov = s.objects[o.id] || { opacity: 1, color: o.color, label: o.label };
              return (
                <div key={o.id} className="card-flat" style={{ padding: 7 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 5 }}>
                    <span style={{ width: 10, height: 10, borderRadius: 2, background: ov.color }} />
                    <span style={{ flex: 1, fontWeight: 600, fontSize: 11.5 }}>{ov.label}</span>
                    <input type="color" value={ov.color} style={{ width: 22, height: 20, border: 'none', background: 'none', padding: 0, cursor: 'pointer' }} onChange={(e) => s.patchObject(o.id, { color: e.target.value })} />
                  </div>
                  {(o.kind === 'mesh' || o.kind === 'orebody') && (
                    <div className="form-row" style={{ marginBottom: 0 }}>
                      <label>不透明度</label>
                      <input type="range" min="0.05" max="1" step="0.05" value={ov.opacity} onChange={(e) => s.patchObject(o.id, { opacity: Number(e.target.value) })} />
                      <span style={{ width: 28, fontFamily: 'var(--font-mono)', fontSize: 10.5 }}>{ov.opacity.toFixed(2)}</span>
                    </div>
                  )}
                </div>
              );
            })}

            <div className="section-title">快速图层预设</div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 5 }}>
              <button className="btn sm" onClick={() => { s.setContext('emas01'); ['emas-vein', 'dh-emas'].forEach((id) => s.patchObject(id, { visible: true })); }}>石英脉 + 钻孔</button>
              <button className="btn sm" onClick={() => { s.setContext('emas01'); ['alt-adl', 'alt-arg', 'emas-stk'].forEach((id) => s.patchObject(id, { visible: true })); }}>蚀变分带壳体</button>
              <button className="btn sm" onClick={() => { s.setContext('emas01'); s.patchObject('emas-topo', { visible: true, opacity: 0.45 }); }}>显示地表地形</button>
              <button className="btn sm" onClick={() => { s.setContext('local-mo'); s.patchObject('bm-local', { visible: true }); }}>Mo-Cu 块体模型</button>
              <button className="btn sm" onClick={() => { s.setContext('local-mo'); s.patchObject('mo-lith-iface', { visible: true }); }}>GemPy 地层界面</button>
              <button className="btn sm" onClick={() => { s.setContext('local-mo'); ['dom-1', 'dom-2'].forEach((id) => s.patchObject(id, { visible: true })); }}>矿化域 1/2 壳体</button>
            </div>
          </>
        )}

        {tab === 'hole' && (
          <>
            <div style={{ display: 'flex', gap: 5, marginBottom: 8 }}>
              <input className="input" style={{ flex: 1 }} list="hole-options" value={holeInput} onChange={(e) => setHoleInput(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') doHoleSearch(holeInput); }} placeholder="输入孔号，如 DH-003 / CKR-001" />
              <button className="btn primary" onClick={() => doHoleSearch(holeInput)}>查询</button>
            </div>
            <datalist id="hole-options">
              {Array.from({ length: 12 }, (_, i) => <option key={`ckr${i}`} value={`CKR-${String(i + 1).padStart(3, '0')}`} />)}
              {['DH-001', 'DH-002', 'DH-003', 'DH-004'].map((x) => <option key={x} value={x} />)}
            </datalist>

            {h ? (
              <>
                <div className="card-flat" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <div>
                    <div style={{ fontSize: 15, fontWeight: 700, fontFamily: 'var(--font-mono)' }}>{h.hole_id}</div>
                    <div style={{ fontSize: 11, color: 'var(--text-2)' }}>{h.collar.crs} · 孔深 {h.collar.total_depth.toFixed(1)} m</div>
                  </div>
                  <button className="btn sm primary" onClick={() => s.focusHole(h.hole_id, h.context)}><LocateFixed size={12} /> 三维定位</button>
                </div>
                <div className="kv-grid">
                  <span className="k">孔口 X</span><span className="v">{fmtNum(h.collar.x, 2)}</span>
                  <span className="k">孔口 Y</span><span className="v">{fmtNum(h.collar.y, 2)}</span>
                  <span className="k">孔口 Z</span><span className="v">{fmtNum(h.collar.z, 2)}</span>
                  <span className="k">测斜 / 岩性</span><span className="v">{h.n_survey_stations} 点 / {h.n_lith_intervals} 段</span>
                  <span className="k">化验区间</span><span className="v">{h.n_assay_intervals} 段</span>
                </div>

                <div className="section-title">岩性柱 (沿孔深 0–{h.collar.total_depth.toFixed(0)}m)</div>
                <div style={{ display: 'flex', height: 24, borderRadius: 3, overflow: 'hidden', border: '1px solid var(--border)' }} title="岩性沿深度分布条">
                  {h.lithology.map((l, i) => (
                    <div key={i} style={{ width: `${((l.to - l.from) / h.collar.total_depth) * 100}%`, background: l.color, minWidth: l.to - l.from > 1 ? 1 : 0 }} title={`${l.from.toFixed(1)}–${l.to.toFixed(1)}m: ${l.code} ${l.desc}`} />
                  ))}
                </div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5, marginTop: 6, fontSize: 10.5, color: 'var(--text-1)' }}>
                  {Array.from(new Set(h.lithology.map((l) => l.code))).map((c) => (
                    <span key={c} style={{ display: 'inline-flex', alignItems: 'center', gap: 3 }}>
                      <i style={{ width: 8, height: 8, background: h.lith_colors[c], display: 'inline-block', borderRadius: 1 }} /> {c}
                    </span>
                  ))}
                </div>

                <div className="section-title">化验样品（按元素）</div>
                {Object.entries(h.assay).map(([an, arr]) => (
                  <details key={an} open={an === 'Mo' || an === 'Au'} style={{ marginBottom: 6 }}>
                    <summary style={{ cursor: 'pointer', fontWeight: 600, color: 'var(--accent)', fontSize: 11.5 }}>{an}（{arr.length} 段, {arr[0]?.unit}）</summary>
                    <div className="table-wrap" style={{ maxHeight: 170, marginTop: 4 }}>
                      <table className="geo-table">
                        <thead><tr><th>从(m)</th><th>至(m)</th><th>品位</th></tr></thead>
                        <tbody>
                          {arr.slice(0, 80).map((r, i) => (
                            <tr key={i}><td>{r.from.toFixed(1)}</td><td>{r.to.toFixed(1)}</td><td style={{ color: r.value > (an === 'Au' ? 5 : 0.3) ? 'var(--gold)' : undefined }}>{r.value.toFixed(3)}{r.below_detection ? ' *' : ''}</td></tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </details>
                ))}

                <div className="section-title">QA/QC 状态</div>
                <div style={{ fontSize: 11, color: 'var(--text-2)', lineHeight: 1.6 }}>
                  <div>全局 QA/QC 发现 {h.qaqc.n_findings_total} 条记录；该孔关联记录 {h.qaqc.hole_findings.length} 条。</div>
                  {h.qaqc.hole_findings.slice(0, 3).map((f: any, i: number) => <div key={i} style={{ color: 'var(--warn)' }}>{f.rule || f.code || f.type || JSON.stringify(f).slice(0, 100)}</div>)}
                </div>
              </>
            ) : (
              <div style={{ color: 'var(--text-2)', padding: 12, textAlign: 'center' }}>尚未选中钻孔。在三维视图点击钻孔轨迹，或在上方输入 DH-003 查询。</div>
            )}
          </>
        )}

        {tab === 'block' && (
          <>
            <div style={{ display: 'flex', gap: 5, marginBottom: 8 }}>
              <input className="input" style={{ flex: 1 }} placeholder="block_id（如 G2-DEMO-P...）" value={blockInput} onChange={(e) => setBlockInput(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && blockInput) s.focusBlock(blockInput.trim(), s.context === 'emas01' ? 'orebit_vein' : 'local'); }} />
              <button className="btn primary" onClick={() => blockInput && s.focusBlock(blockInput.trim(), s.context === 'emas01' ? 'orebit_vein' : 'local')}>定位</button>
            </div>
            <div style={{ display: 'flex', gap: 5, marginBottom: 8 }}>
              <button className="btn sm" onClick={runBlockQuery}>按当前过滤条件筛选</button>
              {s.selectedBlock && <button className="btn sm ghost" onClick={() => s.sendViewCommand('focus_selection')}>缩放到选中块</button>}
            </div>
            {blockQueryList && (
              <div className="card-flat" style={{ fontSize: 11, color: 'var(--text-1)' }}>
                命中 <b>{blockQueryList.n_matched}</b> / {blockQueryList.total} 块（列表显示前 {blockQueryList.block_ids.length} 个，点击定位）
                <div style={{ maxHeight: 120, overflow: 'auto', marginTop: 4 }}>
                  {blockQueryList.block_ids.slice(0, 40).map((id: string) => (
                    <div key={id} style={{ fontFamily: 'var(--font-mono)', cursor: 'pointer', color: 'var(--accent)', padding: '2px 0' }} onClick={() => s.focusBlock(id, s.context === 'emas01' ? 'orebit_vein' : 'local')}>{id}</div>
                  ))}
                </div>
              </div>
            )}

            {b ? (
              <>
                <div className="card-flat">
                  <div style={{ fontSize: 13, fontWeight: 700, fontFamily: 'var(--font-mono)', color: 'var(--accent)', wordBreak: 'break-all' }}>{b.block_id}</div>
                  <div style={{ fontSize: 11, color: 'var(--text-2)', marginTop: 3 }}>run: {b.run_id} · {b.block_scale}</div>
                </div>
                <div className="kv-grid">
                  <span className="k">尺寸 X×Y×Z</span><span className="v">{b.size?.map((v) => v.toFixed(1)).join(' × ')} m</span>
                  <span className="k">体积</span><span className="v">{fmtNum(b.volume, 1)} m³</span>
                  <span className="k">世界中心</span><span className="v">({b.world_center?.map((v) => fmtNum(v, 1)).join(', ')})</span>
                  <span className="k">CRS</span><span className="v">{b.crs}</span>
                  <span className="k">主域 / 叶块</span><span className="v">Domain {b.domain} / {b.is_leaf ? '是' : '否'}</span>
                  <span className="k">密度</span><span className="v">{b.density ? `${b.density.toFixed(3)} t/m³` : '—（估值壳未赋密度）'}</span>
                  <span className="k">吨位</span><span className="v">{b.tonnage ? `${fmtNum(b.tonnage, 1)} t` : '—'}</span>
                </div>
                <div className="section-title">品位估值与克里金方差</div>
                <table className="geo-table">
                  <thead><tr><th>元素</th><th>品位</th><th>单位</th><th>方差</th><th>金属量(t)</th></tr></thead>
                  <tbody>
                    {ANALYTES.map((an) => (
                      <tr key={an}>
                        <td style={{ fontWeight: 700 }}>{an}</td>
                        <td style={{ color: b.grades?.[an] != null ? 'var(--text-0)' : 'var(--text-2)' }}>{b.grades?.[an] != null ? b.grades[an]!.toFixed(4) : '未估值'}</td>
                        <td>{b.units?.[an] || ''}</td>
                        <td>{b.kriging_variance?.[an] != null ? b.kriging_variance[an]!.toFixed(4) : '—'}</td>
                        <td>{b.metal_tonnes?.[an] != null ? b.metal_tonnes[an]!.toFixed(2) : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div style={{ marginTop: 10, fontSize: 10.5, color: 'var(--text-2)', lineHeight: 1.6, display: 'flex', gap: 5 }}>
                  <Info size={13} style={{ flexShrink: 0, marginTop: 2 }} />
                  <span>块体品位为模型计算结果只读快照。如需修改原始钻孔品位/岩性，须前往「数据管理」上传 CSV 新版本，经 QA/QC 与用户审核后重算模型。</span>
                </div>
              </>
            ) : (
              <div style={{ color: 'var(--text-2)', padding: 12, textAlign: 'center' }}>未选中块体。切到 Mo-Cu 块体区或点击块体即可查看五元素属性。</div>
            )}
          </>
        )}

        {tab === 'object' && (
          obj ? (
            <>
              <div className="card-flat" style={{ fontWeight: 700, fontSize: 13 }}>{s.objects[obj.id]?.label || obj.label}</div>
              <div className="kv-grid">
                <span className="k">对象 ID</span><span className="v">{obj.id}</span>
                <span className="k">类型</span><span className="v">{obj.kind}</span>
                <span className="k">所属分组</span><span className="v">{obj.group}</span>
                <span className="k">空间上下文</span><span className="v">{obj.context}</span>
                <span className="k">版本</span><span className="v">{obj.version || obj.meta?.run_id || obj.meta?.version || '—'}</span>
                {meshMeta && <>
                  <span className="k">顶点/面数</span><span className="v">{meshMeta.vertex_count?.toLocaleString()} / {meshMeta.face_count?.toLocaleString()}</span>
                  <span className="k">体积</span><span className="v">{meshMeta.volume_m3 ? `${fmtNum(meshMeta.volume_m3, 0)} m³` : '—'}</span>
                  <span className="k">局部包围盒</span><span className="v" style={{ fontSize: 10 }}>{meshMeta.local_bounds?.map((v: number) => v.toFixed(0)).join(', ')}</span>
                </>}
              </div>
              {obj.meta && (
                <>
                  <div className="section-title">来源与元数据</div>
                  <pre style={{ fontSize: 10.5, whiteSpace: 'pre-wrap', wordBreak: 'break-all', color: 'var(--text-2)', margin: 0, background: 'var(--bg-2)', padding: 8, borderRadius: 4 }}>{JSON.stringify(obj.meta, null, 2)}</pre>
                </>
              )}
              <div style={{ marginTop: 10, display: 'flex', gap: 6 }}>
                <button className="btn sm primary" onClick={() => { if (obj.context !== s.context) s.setContext(obj.context); s.patchObject(obj.id, { visible: true }); setTimeout(() => s.sendViewCommand('fit_all'), 300); }}>定位到此图层</button>
              </div>
            </>
          ) : (
            <div style={{ color: 'var(--text-2)', padding: 12, textAlign: 'center' }}>在左侧项目树或三维视图选择一个对象查看详情。</div>
          )
        )}
      </div>
    </div>
  );
};
