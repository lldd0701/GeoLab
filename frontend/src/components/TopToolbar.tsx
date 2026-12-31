import React, { useState, useRef, useEffect } from 'react';
import {
  Upload, RefreshCw, Sparkles, Sun, Moon, Undo2, Redo2, Save,
  Settings, ExternalLink, Check, ChevronDown, Layers,
} from 'lucide-react';
import { useStore } from '../store';
import { apiPost } from '../api';

export const TopToolbar: React.FC = () => {
  const s = useStore();
  const [menu, setMenu] = useState<'recalc' | 'settings' | null>(null);
  const [confirmRun, setConfirmRun] = useState<{ task: string; chain?: boolean; label: string } | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setMenu(null);
    };
    document.addEventListener('mousedown', onDoc);
    return () => document.removeEventListener('mousedown', onDoc);
  }, []);

  const save = async () => {
    try {
      const r = await apiPost<any>('/api/v1/view-state', {
        theme: s.theme, context: s.context, objects: s.objects, blockRunId: s.blockRunId,
      });
      s.notify(`视图状态已保存 (${r.saved_at || ''})`, 'ok');
    } catch (e: any) {
      s.notify(`保存失败: ${e.message}`, 'error');
    }
  };

  const execRecalc = async () => {
    if (!confirmRun) return;
    const c = confirmRun;
    setConfirmRun(null);
    try {
      const r = c.chain
        ? await apiPost<any>('/api/v1/model-updates/chain', { confirm: true })
        : await apiPost<any>('/api/v1/model-updates/run', { task: c.task, confirm: true });
      if (r.status === 'ok' || r.status === 'submitted' || r.task_run_ids || r.task_run_id) {
        s.notify(`模型更新任务已提交：${c.label}`, 'ok');
      } else if (r.status === 'error') {
        s.notify(r.error || '模型更新提交失败', 'error');
      } else {
        s.notify(`任务响应: ${JSON.stringify(r).slice(0, 120)}`, 'info');
      }
      s.setBottom('tasks');
    } catch (e: any) {
      s.notify(`模型重算失败: ${e.message}`, 'error');
    }
  };

  const tasks = [
    { name: 'trajectory', label: '更新钻孔轨迹' },
    { name: 'geological_model', label: '更新地质结构模型 (GemPy)' },
    { name: 'domains', label: '更新矿化域' },
    { name: 'grade_estimation', label: '更新品位估值 (Kriging)' },
    { name: 'block_model', label: '更新块体模型' },
  ];

  return (
    <div className="topbar" ref={ref}>
      <div className="topbar-group">
        <div className="brand">
          <span className="brand-badge">GL</span>
          <span>GeoLab <span style={{ fontWeight: 400, color: 'var(--text-2)', fontSize: 12 }}>2.0</span></span>
        </div>
        <span style={{ color: 'var(--text-2)', fontSize: 12 }}>项目</span>
        <select className="select sm" style={{ width: 190 }} defaultValue="orebit" title="当前打开的项目">
          <option value="orebit">GeoLab 综合示范库 (Orebit + 斑岩)</option>
        </select>
        <span style={{ color: 'var(--text-2)', fontSize: 12, marginLeft: 4 }}>模型版本</span>
        <select
          className="select sm" style={{ width: 208 }} value={s.blockRunId}
          onChange={(e) => {
            const v = e.target.value;
            s.setBlockParams({ blockRunId: v });
            if (s.tree && !s.objects['bm-local']?.visible) {
              s.patchObject('bm-local', { visible: true });
              s.setContext('local-mo');
            }
          }}
          title="块体模型运行版本（切换后显示对应历史版本，不覆盖旧模型）"
        >
          {(s.tree?.block_runs || []).map((r) => (
            <option key={r.run_id} value={r.run_id}>{r.run_id} ({r.n_blocks || 0})</option>
          ))}
          {!s.tree?.block_runs?.length && <option value="">加载中…</option>}
        </select>
      </div>

      <div className="topbar-group">
        <button className="btn icon" title="撤销视图操作" disabled={!s.undoStack.length} onClick={s.undo}><Undo2 size={14} /></button>
        <button className="btn icon" title="重做视图操作" disabled={!s.redoStack.length} onClick={s.redo}><Redo2 size={14} /></button>
        <button className="btn" onClick={save} title="保存当前图层、主题与模型版本视图配置"><Save size={13} /> 保存</button>
        <button className="btn" onClick={() => { s.setWorkspace('data'); s.setBottom('data_mgmt'); }} title="打开钻孔数据导入与 QA/QC 审核"><Upload size={13} /> 数据导入</button>

        <div style={{ position: 'relative' }}>
          <button className={`btn ${menu === 'recalc' ? 'active' : ''}`} onClick={() => setMenu(menu === 'recalc' ? null : 'recalc')}>
            <RefreshCw size={13} /> 模型重算 <ChevronDown size={11} />
          </button>
          {menu === 'recalc' && (
            <div className="context-menu" style={{ top: 32, left: 0, width: 260 }}>
              <div style={{ padding: '4px 10px', fontSize: 11, color: 'var(--text-2)' }}>单独触发计算任务（保留历史版本）</div>
              {tasks.map((t) => (
                <div key={t.name} className="item" onClick={() => { setMenu(null); setConfirmRun({ task: t.name, label: t.label }); }}>{t.label}</div>
              ))}
              <div style={{ borderTop: '1px solid var(--border)', margin: '4px 0' }} />
              <div className="item" style={{ color: 'var(--accent)', fontWeight: 600 }} onClick={() => { setMenu(null); setConfirmRun({ task: 'chain', chain: true, label: '一键全流程模型更新（按依赖顺序）' }); }}>
                一键全流程更新（5 项按依赖执行）
              </div>
            </div>
          )}
        </div>

        <button className={`btn ${s.aiOpen ? 'active' : ''}`} onClick={() => s.setAiOpen(!s.aiOpen, s.aiOpen ? undefined : 380)} title="打开/收起 AI 地质建模助手">
          <Sparkles size={14} /> AI Assistant
        </button>
      </div>

      <div className="topbar-group" style={{ position: 'relative' }}>
        <span className="badge muted" title="块体实例数 / 帧率">
          {s.perfStats.fps} FPS · {s.perfStats.instances.toLocaleString()} 实例
        </span>
        <button className="btn icon" title={s.theme === 'dark' ? '切换浅色主题' : '切换深色主题'} onClick={() => s.setTheme(s.theme === 'dark' ? 'light' : 'dark')}>
          {s.theme === 'dark' ? <Sun size={15} /> : <Moon size={15} />}
        </button>
        <button className={`btn icon ${menu === 'settings' ? 'active' : ''}`} onClick={() => setMenu(menu === 'settings' ? null : 'settings')} title="设置与兼容模式">
          <Settings size={15} />
        </button>
        {menu === 'settings' && (
          <div className="context-menu" style={{ top: 32, right: 0, width: 285 }}>
            <div className="item" onClick={() => s.setViewState({ showLabels: !s.showLabels })}>
              <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer' }}>
                <input type="checkbox" checked={s.showLabels} onChange={() => {}} /> 显示钻孔孔号标签
              </label>
            </div>
            <div className="item" onClick={() => { setMenu(null); window.open('http://127.0.0.1:8766', '_blank', 'noopener'); }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}><ExternalLink size={12} /> 旧版 Trame 工作台 (兼容服务 :8766)</div>
              <div style={{ fontSize: 10.5, color: 'var(--text-2)', marginTop: 3 }}>需先运行 start_geolab_trame.bat 启动兼容服务</div>
            </div>
            <div style={{ borderTop: '1px solid var(--border)', margin: '4px 0', paddingTop: 6, fontSize: 11, color: 'var(--text-2)', lineHeight: 1.6 }}>
              轴向约定：Z-up 右手系（X 东 / Y 北 / Z 高程）。渲染仅平移本地原点以保 Float32 精度，查询与属性均返回原始世界坐标。
            </div>
          </div>
        )}
      </div>

      {confirmRun && (
        <div className="modal-backdrop" onClick={() => setConfirmRun(null)}>
          <div className="modal" style={{ width: 450 }} onClick={(e) => e.stopPropagation()}>
            <div className="panel-header">确认执行模型重算</div>
            <div style={{ padding: 16, fontSize: 13, lineHeight: 1.7, color: 'var(--text-1)' }}>
              即将执行：<b style={{ color: 'var(--text-0)' }}>{confirmRun.label}</b>
              <ul style={{ margin: '8px 0 0 18px', padding: 0, color: 'var(--text-2)', fontSize: 12 }}>
                <li>所有计算调用现有 Python 地质建模引擎，不重写算法。</li>
                <li>计算完成后自动生成新 run_id 版本与差异报告，历史模型与历史资源评价结果不被覆盖。</li>
                <li>重算期间可继续在下方“任务状态”面板查看进度和日志。</li>
              </ul>
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, padding: '10px 14px', borderTop: '1px solid var(--border)' }}>
              <button className="btn" onClick={() => setConfirmRun(null)}>取消</button>
              <button className="btn primary" onClick={execRecalc}><Check size={13} /> 确认执行</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
