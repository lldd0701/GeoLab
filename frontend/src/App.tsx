import React, { useEffect } from 'react';
import {
  LayoutDashboard, Mountain, Crosshair, Grid3x3, Gem, Database, Sparkles,
} from 'lucide-react';
import { useStore } from './store';
import type { WorkspaceId } from './types';
import { TopToolbar } from './components/TopToolbar';
import { ProjectExplorer } from './components/ProjectExplorer';
import { Viewport } from './components/Viewport';
import { PropertiesInspector } from './components/PropertiesInspector';
import { AnalysisWorkspace } from './components/AnalysisWorkspace';
import { AIAssistantPanel } from './components/AIAssistantPanel';

const WS_TABS: { id: WorkspaceId; label: string; en: string; icon: React.ReactNode }[] = [
  { id: 'dashboard', label: '项目总览', en: 'Dashboard', icon: <LayoutDashboard size={13} /> },
  { id: 'modeling', label: '地质建模', en: 'Geological Modeling', icon: <Mountain size={13} /> },
  { id: 'drillholes', label: '钻孔浏览', en: 'Drillhole Explorer', icon: <Crosshair size={13} /> },
  { id: 'block_model', label: '块体模型', en: 'Block Model', icon: <Grid3x3 size={13} /> },
  { id: 'resource', label: '资源评价', en: 'Resource Evaluation', icon: <Gem size={13} /> },
  { id: 'data', label: '数据管理', en: 'Data Management', icon: <Database size={13} /> },
  { id: 'ai', label: 'AI 助手', en: 'AI Assistant', icon: <Sparkles size={13} /> },
];

export const App: React.FC = () => {
  const s = useStore();

  useEffect(() => {
    void s.loadInitial().catch((e) => s.notify(`初始化失败: ${e.message}`, 'error'));
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') s.setViewState({ boxSelectMode: false, contextMenu: null });
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  return (
    <div className="app-shell">
      <TopToolbar />
      <div className="workspace-strip">
        {WS_TABS.map((w) => (
          <div
            key={w.id}
            className={`ws-tab ${s.workspace === w.id ? 'active' : ''}`}
            title={w.en}
            onClick={() => s.setWorkspace(w.id)}
          >
            {w.icon} {w.label} <span style={{ fontSize: 10, opacity: 0.65 }}>{w.en}</span>
          </div>
        ))}
      </div>

      <div className="main-area">
        <ProjectExplorer />
        <div className="center-column">
          <Viewport />
          <AnalysisWorkspace />
        </div>
        {s.aiOpen || s.workspace === 'ai' ? <AIAssistantPanel /> : <PropertiesInspector />}
      </div>

      <div className="toast-stack">
        {s.toasts.map((t) => (
          <div key={t.id} className={`toast ${t.level}`}>{t.text}</div>
        ))}
      </div>

      {!s.tree && (
        <div className="modal-backdrop" style={{ background: 'rgba(17,20,24,0.92)' }}>
          <div style={{ textAlign: 'center', color: '#e6ebf2' }}>
            <div style={{ fontSize: 18, fontWeight: 700, marginBottom: 8 }}>GeoLab 2.0 正在连接地质数据引擎…</div>
            <div style={{ color: '#8b96a5' }}>加载项目树、模型版本、钻孔与空间上下文</div>
          </div>
        </div>
      )}
    </div>
  );
};
