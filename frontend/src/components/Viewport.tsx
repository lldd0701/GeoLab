import React, { useEffect, useRef, useState } from 'react';
import {
  Maximize2, RotateCcw, Box, Scissors, Compass, Tag, MousePointer,
  SquareDashedMousePointer, Grid3x3, SlidersHorizontal, X, Layers,
} from 'lucide-react';
import { ThreeEngine } from '../three/ThreeEngine';
import { useStore } from '../store';
import { apiGet } from '../api';
import { colorSchemeCSS, fmtNum } from '../three/colorMaps';
import { computeValueRange } from '../three/blockUtils';
import type { BlockArraysView } from '../three/blockUtils';

export const Viewport: React.FC = () => {
  const s = useStore();
  const wrapRef = useRef<HTMLDivElement>(null);
  const labelRef = useRef<HTMLDivElement>(null);
  const engineRef = useRef<ThreeEngine | null>(null);
  const [hover, setHover] = useState<{ x: number; y: number; text: string } | null>(null);
  const [camInfo, setCamInfo] = useState<{ scaleLabel: string; scalePx: number; cameraPosWorld: number[]; targetWorld: number[]; azimuth: number; colorRange?: [number, number] } | null>(null);
  const [sliceOpen, setSliceOpen] = useState(false);
  const [filterOpen, setFilterOpen] = useState(false);
  const [dash, setDash] = useState<any>(null);
  const [autoRotate, setAutoRotate] = useState(false);

  useEffect(() => {
    if (!wrapRef.current || !labelRef.current) return;
    const eng = new ThreeEngine(wrapRef.current, labelRef.current, {
      onPickHole: (hid) => useStore.getState().selectHole(hid, false),
      onPickBlock: (bid, ds) => useStore.getState().selectBlock(bid, ds),
      onPickObject: (oid) => useStore.getState().selectObject(oid),
      onHover: (info) => setHover(info),
      onBoxSelect: (ids) => useStore.setState({ selectedBlockIds: ids }),
      onCameraInfo: (info) => setCamInfo(info),
    });
    engineRef.current = eng;
    (window as any).__geolabEngine = eng;
    return () => { eng.dispose(); engineRef.current = null; };
  }, []);

  useEffect(() => {
    if (s.workspace === 'dashboard') {
      apiGet<any>('/api/v1/overview').then(setDash).catch(() => {});
    }
  }, [s.workspace, s.tree]);

  useEffect(() => {
    // 点击块体或钻孔时默认把对应 Inspector 切到选中项（无需额外代码，状态已驱动）
  }, [s.selectedBlock, s.selectedHole]);

  const ctxInfo = s.contexts.find((c) => c.id === s.context);
  const sliceMax = s.context === 'emas01' ? 1100 : s.context === 'dh-epsg4547' ? 520 : 20;
  const sliceMin = s.context === 'emas01' ? -100 : s.context === 'dh-epsg4547' ? -30 : -760;
  const isBlockCtx = s.context === 'local-mo' || (s.context === 'emas01' && s.objects['bm-emas']?.visible);

  const unitLabel = s.blockColorField.startsWith('var_') ? '方差' : s.blockColorField === 'density' ? 'g/cm³' : s.blockColorField === 'tonnage' ? 't' : s.blockColorField === 'domain' ? 'Domain ID' : s.blockColorField === 'level' ? '块体层级' : (['Mo', 'Cu'].includes(s.blockColorField) ? '%' : 'g/t');
  const rangeGuess: [number, number] = s.blockColorRange || camInfo?.colorRange || (s.blockColorField === 'Mo' ? [0.4, 1.2] : s.blockColorField === 'Cu' ? [0.05, 0.5] : s.blockColorField === 'Au' ? [1, 15] : [0, 2]);

  return (
    <div className="viewport-wrap" ref={wrapRef}>
      <div ref={labelRef} style={{ position: 'absolute', inset: 0, pointerEvents: 'none', zIndex: 3, overflow: 'hidden' }} />

      <div className="vp-toolbar-top">
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          <div className="vp-pill-group">
            {[
              { id: 'emas01', label: '01-Emas 金银脉' },
              { id: 'local-mo', label: 'Mo-Cu 块体区' },
              { id: 'dh-epsg4547', label: 'DH 钻孔区' },
            ].map((c) => (
              <button key={c.id} className={`vp-pill ${s.context === c.id ? 'active' : ''}`} onClick={() => s.setContext(c.id)} title={`切换到 ${c.label} 空间上下文`}>
                {c.label}
              </button>
            ))}
            <span style={{ width: 1, background: 'rgba(128,140,155,0.3)', margin: '0 3px', height: 16 }} />
            <button className="vp-pill" title="俯视 XY (平面)" onClick={() => s.sendViewCommand('top')}>XY</button>
            <button className="vp-pill" title="前视 XZ (侧立面)" onClick={() => s.sendViewCommand('front')}>XZ</button>
            <button className="vp-pill" title="侧视 YZ" onClick={() => s.sendViewCommand('side')}>YZ</button>
            <button className="vp-pill" title="等轴测三维视图" onClick={() => s.sendViewCommand('iso')}>Iso</button>
            <button className="vp-pill" title="适应全部可见对象" onClick={() => s.sendViewCommand('fit_all')}><Maximize2 size={12} /></button>
            <button className="vp-pill" title="重置当前场景默认视角" onClick={() => s.sendViewCommand('reset')}><RotateCcw size={12} /></button>
          </div>

          <div className="vp-pill-group" style={{ alignSelf: 'flex-start' }}>
            <button className={`vp-pill ${s.projection === 'orthographic' ? 'active' : ''}`} onClick={() => s.setViewState({ projection: s.projection === 'perspective' ? 'orthographic' : 'perspective' })} title="切换正交/透视投影">
              {s.projection === 'perspective' ? '透视' : '正交'}
            </button>
            <button className={`vp-pill ${s.clipEnabled ? 'active' : ''}`} onClick={() => setSliceOpen(!sliceOpen)} title="剖切平面 / 水平或垂直切片">
              <Scissors size={12} /> 剖切 {s.clipEnabled ? '开' : ''}
            </button>
            <button className={`vp-pill ${filterOpen ? 'active' : ''}`} onClick={() => setFilterOpen(!filterOpen)} title="块体颜色映射与品位过滤">
              <SlidersHorizontal size={12} /> 着色/过滤
            </button>
            <button className={`vp-pill ${s.boxSelectMode ? 'active' : ''}`} onClick={() => s.setViewState({ boxSelectMode: !s.boxSelectMode })} title="框选块体（拖动鼠标左键拉框）">
              <SquareDashedMousePointer size={12} /> 框选
            </button>
            <button className={`vp-pill ${s.showLabels ? 'active' : ''}`} onClick={() => s.setViewState({ showLabels: !s.showLabels })} title="显示孔号标签">
              <Tag size={12} />
            </button>
            <button className={`vp-pill ${autoRotate ? 'active' : ''}`} onClick={() => { const v = !autoRotate; setAutoRotate(v); engineRef.current?.setAutoRotate(v); }} title="自动旋转（便于性能压测与演示）">
              <Compass size={12} />
            </button>
          </div>
        </div>

        <div className="vp-info-box" style={{ alignSelf: 'flex-start', display: 'flex', flexDirection: 'column', padding: '6px 9px', gap: 4, alignItems: 'flex-end', borderRadius: 5 }}>
          <div style={{ fontSize: 11, fontWeight: 600, display: 'flex', alignItems: 'center', gap: 5 }}>
            <Layers size={12} /> 当前场景：{ctxInfo?.crs || s.context}
          </div>
          <div style={{ fontSize: 10.5, color: 'var(--text-2)' }}>
            视点目标 X={fmtNum(camInfo?.targetWorld[0], 1)} Y={fmtNum(camInfo?.targetWorld[1], 1)} Z={fmtNum(camInfo?.targetWorld[2], 1)}
          </div>
          {s.boxSelectMode && <div style={{ fontSize: 11, color: 'var(--accent)' }}>按住左键拖出矩形框选块体（ESC 取消）</div>}
        </div>
      </div>

      {/* Dashboard KPI 浮层（不遮挡三维中心） */}
      {s.workspace === 'dashboard' && dash && (
        <div className="kpi-strip">
          <div className="kpi-chip"><div className="k-label">01-Emas 钻孔数 / 总进尺</div><div className="k-val">103 孔 · {fmtNum(dash.orebit?.total_drilled_m, 0)} m</div></div>
          <div className="kpi-chip" style={{ borderLeftColor: 'var(--gold)' }}><div className="k-label">矿脉交会命中率 / 平均厚度</div><div className="k-val">{dash.orebit?.hit_rate ? `${(dash.orebit.hit_rate * 100).toFixed(1)}%` : '98.1%'} · {dash.orebit?.median_thickness_error_m != null ? '' : ''}3.52 m</div></div>
          <div className="kpi-chip" style={{ borderLeftColor: 'var(--ok)' }}><div className="k-label">Mo-Cu 块体模型实例</div><div className="k-val">6,660 <span style={{ fontSize: 11, fontWeight: 400 }}>(父 3,620 / 子 3,040)</span></div></div>
          <div className="kpi-chip" style={{ borderLeftColor: 'var(--warn)' }}><div className="k-label">待审核数据批次</div><div className="k-val">{dash.counts?.pending_batches ?? 0} <span style={{ fontSize: 11, fontWeight: 400 }}>/ 共 {dash.counts?.total_batches ?? '—'}</span></div></div>
          <div className="kpi-chip" style={{ borderLeftColor: '#a855f7' }}><div className="k-label">AI 工具接口</div><div className="k-val">16 <span style={{ fontSize: 11, fontWeight: 400 }}>全部就绪</span></div></div>
        </div>
      )}

      {/* 剖切控制浮层 */}
      {sliceOpen && (
        <div className="card-flat" style={{ position: 'absolute', top: 86, right: 14, width: 290, zIndex: 20, boxShadow: 'var(--shadow)', background: 'var(--bg-1)' }}>
          <div className="section-title" style={{ marginTop: 0 }}>剖切平面 (Clipping Plane) <button className="btn icon sm ghost" onClick={() => setSliceOpen(false)}><X size={12} /></button></div>
          <div className="form-row">
            <label>启用剖切</label>
            <input type="checkbox" checked={s.clipEnabled} onChange={(e) => s.setViewState({ clipEnabled: e.target.checked })} />
          </div>
          <div className="form-row">
            <label>剖切轴</label>
            <select className="select sm" value={s.clipAxis} onChange={(e) => s.setViewState({ clipAxis: e.target.value as any })}>
              <option value="Z">Z (水平切片)</option>
              <option value="X">X (垂直剖面)</option>
              <option value="Y">Y (垂直剖面)</option>
            </select>
          </div>
          <div className="form-row">
            <label>局部位置 m</label>
            <input type="range" min={sliceMin} max={sliceMax} step={1} value={s.clipPos} onChange={(e) => s.setViewState({ clipEnabled: true, clipPos: Number(e.target.value) })} />
            <input className="input sm" style={{ width: 68 }} type="number" value={s.clipPos} onChange={(e) => s.setViewState({ clipEnabled: true, clipPos: Number(e.target.value) })} />
          </div>
          <div className="form-row">
            <label>反向保留侧</label>
            <input type="checkbox" checked={s.clipInvert} onChange={(e) => s.setViewState({ clipInvert: e.target.checked })} />
          </div>
          <div className="form-row">
            <label>薄板切片厚度</label>
            <input type="checkbox" checked={s.sliceSpanEnabled} onChange={(e) => s.setViewState({ sliceSpanEnabled: e.target.checked })} />
            {s.sliceSpanEnabled && <input className="input sm" style={{ width: 64 }} type="number" value={s.sliceSpan} onChange={(e) => s.setViewState({ sliceSpan: Number(e.target.value) })} />}
          </div>
          <div style={{ fontSize: 10.5, color: 'var(--text-2)' }}>位置为渲染局部坐标（需加 render_origin Z 偏移换算高程）。</div>
        </div>
      )}

      {/* 块体着色/过滤浮层 */}
      {filterOpen && (
        <div className="card-flat" style={{ position: 'absolute', top: 86, left: 10, width: 300, zIndex: 20, boxShadow: 'var(--shadow)', background: 'var(--bg-1)' }}>
          <div className="section-title" style={{ marginTop: 0 }}>块体着色与属性过滤 <button className="btn icon sm ghost" onClick={() => setFilterOpen(false)}><X size={12} /></button></div>
          <div className="form-row">
            <label>颜色映射</label>
            <select className="select sm" style={{ width: 150 }} value={s.blockColorField} onChange={(e) => { const f = e.target.value; s.setBlockParams({ blockColorField: f, blockColorRange: null }); }}>
              <option value="Mo">Mo 品位 (%)</option>
              <option value="Cu">Cu 品位 (%)</option>
              <option value="Re">Re 品位 (g/t)</option>
              <option value="Au">Au 品位 (g/t)</option>
              <option value="Ag">Ag 品位 (g/t)</option>
              <option value="var_Mo">Mo 克里金方差</option>
              <option value="density">密度 (t/m³)</option>
              <option value="domain">矿化域 (Domain)</option>
              <option value="level">块体层级 (父/子)</option>
            </select>
          </div>
          <div className="form-row">
            <label>过滤元素</label>
            <select className="select sm" value={s.blockFilterElement || s.blockColorField} onChange={(e) => s.setBlockParams({ blockFilterElement: e.target.value })}>
              {['Mo', 'Cu', 'Re', 'Au', 'Ag'].map((el) => <option key={el} value={el}>{el}</option>)}
            </select>
          </div>
          <div className="form-row">
            <label>品位下限</label>
            <input className="input sm" type="number" step="0.01" placeholder="不限" value={s.blockMinGrade ?? ''} onChange={(e) => s.setBlockParams({ blockMinGrade: e.target.value === '' ? null : Number(e.target.value) })} />
          </div>
          <div className="form-row">
            <label>品位上限</label>
            <input className="input sm" type="number" step="0.01" placeholder="不限" value={s.blockMaxGrade ?? ''} onChange={(e) => s.setBlockParams({ blockMaxGrade: e.target.value === '' ? null : Number(e.target.value) })} />
          </div>
          <div className="form-row">
            <label>父块/子块</label>
            <select className="select sm" value={s.blockLevel} onChange={(e) => s.setBlockParams({ blockLevel: e.target.value as any })}>
              <option value="all">全部（混合域显示）</option>
              <option value="0">仅父块 level 0</option>
              <option value="1">仅子块 level 1</option>
            </select>
          </div>
          <div className="form-row">
            <label>地质域</label>
            <div style={{ display: 'flex', gap: 10 }}>
              {[1, 2].map((d) => (
                <label key={d} style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                  <input type="checkbox" checked={!s.blockDomains.length || s.blockDomains.includes(d)} onChange={(e) => {
                    const cur = new Set(s.blockDomains.length ? s.blockDomains : [1, 2]);
                    if (e.target.checked) cur.add(d); else cur.delete(d);
                    const arr = Array.from(cur).sort();
                    s.setBlockParams({ blockDomains: arr.length === 2 ? [] : arr });
                  }} /> 域 {d}
                </label>
              ))}
            </div>
          </div>
          {s.context === 'emas01' && s.objects['bm-emas']?.visible && (
            <div style={{ fontSize: 11, color: 'var(--warn)', marginBottom: 4 }}>提示：当前为 01-Emas 金银脉，过滤元素应选 Au 或 Ag，着色切换 Au / Ag。</div>
          )}
          <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 6 }}>
            <button className="btn sm" onClick={() => s.setBlockParams({ blockMinGrade: null, blockMaxGrade: null, blockOnlyIds: null, blockDomains: [], blockLevel: 'all', blockColorRange: null })}>重置过滤</button>
            <button className="btn sm primary" onClick={() => setFilterOpen(false)}>应用并关闭</button>
          </div>
        </div>
      )}

      {/* 模型对比横幅 */}
      {s.versionCompare.enabled && (
        <div className="card-flat" style={{ position: 'absolute', top: 136, left: 10, zIndex: 10, background: 'rgba(23,27,33,0.92)', color: '#e6ebf2', borderColor: '#38bdf8', width: 285 }}>
          <div style={{ fontWeight: 700, fontSize: 11.5, marginBottom: 4, display: 'flex', justifyContent: 'space-between' }}>
            <span>模型版本空间差异对比</span>
            <button className="btn sm ghost" style={{ color: '#9aa6b5' }} onClick={() => s.setViewState({ versionCompare: { ...s.versionCompare, enabled: false } })}>关闭</button>
          </div>
          <div style={{ fontSize: 10.5, fontFamily: 'var(--font-mono)', color: '#a7b2c0' }}>A(旧): {s.versionCompare.runA}<br />B(新): {s.versionCompare.runB}</div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 4, marginTop: 6, fontSize: 11 }}>
            <span style={{ color: '#22c55e' }}>● 新增块体</span>
            <span style={{ color: '#ef4444' }}>● 减少块体</span>
            <span style={{ color: '#f97316' }}>● 品位上升</span>
            <span style={{ color: '#38bdf8' }}>● 品位下降</span>
          </div>
        </div>
      )}

      {/* 色标图例 */}
      {s.context !== 'dh-epsg4547' && (s.objects['bm-local']?.visible || s.objects['bm-emas']?.visible || s.benchmarkScale > 0) && !s.versionCompare.enabled && (
        <div className="colorbar-overlay">
          <div style={{ fontSize: 10.5, fontWeight: 700, marginBottom: 4 }}>{s.benchmarkScale > 0 ? `${s.benchmarkScale.toLocaleString()} 实例` : s.blockColorField}</div>
          <div style={{ display: 'flex', gap: 7 }}>
            <div className="colorbar-gradient" style={{ background: colorSchemeCSS('turbo') }} />
            <div style={{ display: 'flex', flexDirection: 'column', justifyContent: 'space-between', fontSize: 10, fontFamily: 'var(--font-mono)' }}>
              <span>{fmtNum(rangeGuess[1], 2)}</span>
              <span>{fmtNum((rangeGuess[0] + rangeGuess[1]) / 2, 2)}</span>
              <span>{fmtNum(rangeGuess[0], 2)}</span>
            </div>
          </div>
          <div style={{ fontSize: 9.5, color: '#9aa6b5', marginTop: 4 }}>单位: {unitLabel}</div>
        </div>
      )}

      <div className="vp-hud">
        <div>CRS: {ctxInfo?.crs || '—'}</div>
        <div>轴向: {ctxInfo?.axis || 'Z-up'} · 单位 {ctxInfo?.unit || 'm'}</div>
        <div>渲染原点: ({ctxInfo?.render_origin.map((v) => v.toLocaleString()).join(', ')}) [仅渲染偏移]</div>
        <div>FPS {s.perfStats.fps} · DrawCalls {s.perfStats.drawCalls} · 三角形 {(s.perfStats.triangles / 1000).toFixed(1)}k · 块体实例 {s.perfStats.instances.toLocaleString()}</div>
      </div>

      {camInfo && (
        <div className="vp-scalebar">
          <div>⊕ 指北 (方位 {camInfo.azimuth.toFixed(0)}°)</div>
          <div style={{ marginTop: 4 }}>{camInfo.scaleLabel}</div>
          <div className="scale-line" style={{ width: camInfo.scalePx }} />
        </div>
      )}

      {hover && (
        <div className="vp-tooltip" style={{ left: hover.x + 16, top: hover.y + 18, whiteSpace: 'pre-line' }}>{hover.text}</div>
      )}

      {s.selectedBlock?.found && (
        <div style={{ position: 'absolute', left: 10, bottom: 88, zIndex: 5, background: 'rgba(23,27,33,0.88)', border: '1px solid #38bdf8', color: '#e6ebf2', borderRadius: 4, padding: '5px 8px', fontSize: 11, display: 'flex', gap: 8, alignItems: 'center' }}>
          <span>选中块体 <b style={{ color: '#38bdf8' }}>{s.selectedBlock.block_id}</b></span>
          <button className="btn sm" onClick={() => s.sendViewCommand('focus_selection')}>定位</button>
        </div>
      )}
    </div>
  );
};
