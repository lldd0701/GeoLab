import React, { useState, useMemo } from 'react';
import {
  ChevronRight, ChevronDown, Eye, EyeOff, Box, Layers, FolderTree,
  Search, Database, Mountain, Grid3x3, FileClock, Crosshair, Gem,
} from 'lucide-react';
import { useStore } from '../store';
import type { TreeObject } from '../types';

const GROUP_ICONS: Record<string, React.ReactNode> = {
  drillholes: <Crosshair size={13} />,
  geological: <Mountain size={13} />,
  lithology: <Layers size={12} />,
  faults: <Mountain size={12} />,
  intrusions: <Gem size={12} />,
  alteration: <Layers size={12} />,
  domains: <Box size={13} />,
  block_model: <Grid3x3 size={13} />,
  resource: <Gem size={13} />,
  versions: <FileClock size={13} />,
};

export const ProjectExplorer: React.FC = () => {
  const s = useStore();
  const [expanded, setExpanded] = useState<Record<string, boolean>>({
    drillholes: true, geological: true, lithology: true, faults: false, intrusions: true,
    alteration: false, domains: true, block_model: true, resource: true, versions: false,
  });
  const [filter, setFilter] = useState('');
  const [renaming, setRenaming] = useState<{ id: string; value: string } | null>(null);

  const groups = s.tree?.groups || [];
  const objects = s.tree?.objects || [];

  const childrenOf = useMemo(() => {
    const map: Record<string, TreeObject[]> = {};
    for (const o of objects) {
      if (filter && !o.label.toLowerCase().includes(filter.toLowerCase()) && !o.id.toLowerCase().includes(filter.toLowerCase())) continue;
      (map[o.group] = map[o.group] || []).push(o);
    }
    return map;
  }, [objects, filter]);

  const topGroups = groups.filter((g) => !g.parent);
  const subGroups = (pid: string) => groups.filter((g) => g.parent === pid);

  const renderObject = (o: TreeObject, indent: number) => {
    const ov = s.objects[o.id] || { visible: o.visible, color: o.color, opacity: 1, label: o.label };
    const disabled = !!o.disabled;
    const isSelected = s.selectedObjectId === o.id;

    const handleClick = () => {
      s.selectObject(o.id);
      if (o.kind === 'version' && o.version_kind === 'block_model' && o.version) {
        s.setBlockParams({ blockRunId: o.version, blockDataset: 'local' });
        s.setContext('local-mo');
        s.patchObject('bm-local', { visible: true });
        s.notify(`已切换到块体模型版本 ${o.version}`, 'info');
      } else if (o.kind === 'intrusion_highlight') {
        if (!s.context || s.context !== 'dh-epsg4547') s.setContext('dh-epsg4547');
      }
    };

    const handleDouble = () => {
      if (o.kind === 'drillholes' || o.kind === 'blocks') {
        if (o.context !== s.context) s.setContext(o.context);
        s.sendViewCommand('fit_all');
      } else if (!disabled && (o.kind === 'mesh' || o.kind === 'orebody')) {
        if (o.context !== s.context) s.setContext(o.context);
        s.patchObject(o.id, { visible: true });
        setTimeout(() => s.sendViewCommand('fit_all'), 300);
      }
    };

    return (
      <div
        key={o.id}
        className={`tree-item ${isSelected ? 'selected' : ''}`}
        style={{ paddingLeft: indent, opacity: disabled ? 0.55 : 1 }}
        onClick={handleClick}
        onDoubleClick={handleDouble}
        onContextMenu={(e) => {
          e.preventDefault();
          s.setContextMenu({ x: e.clientX, y: e.clientY, objectId: o.id });
        }}
        title={o.meta?.note || o.meta?.source || `${o.label} · 右键更多操作`}
      >
        <span
          title={disabled ? '未生成实体' : (ov.visible ? '隐藏图层' : '显示图层')}
          style={{ cursor: disabled ? 'default' : 'pointer', display: 'inline-flex', width: 18, justifyContent: 'center' }}
          onClick={(e) => {
            e.stopPropagation();
            if (disabled) {
              s.notify(o.meta.note || '该图层为占位说明，当前未生成独立三维实体', 'info');
              return;
            }
            if (o.kind === 'blocks' && !ov.visible) {
              // 切到块体所在上下文或仅显示
              if (o.context !== s.context) {
                s.setContext(o.context);
              }
            }
            if (o.context !== s.context && !ov.visible) {
              s.setContext(o.context);
            }
            s.patchObject(o.id, { visible: !ov.visible });
          }}
        >
          {ov.visible && !disabled ? <Eye size={13} color="var(--accent)" /> : <EyeOff size={13} className="eye-off" />}
        </span>
        <span style={{ width: 8, height: 8, borderRadius: '50%', background: disabled ? 'var(--text-2)' : ov.color, flexShrink: 0 }} />
        {renaming?.id === o.id ? (
          <input
            className="input sm" autoFocus value={renaming.value}
            style={{ flex: 1, height: 20 }}
            onClick={(e) => e.stopPropagation()}
            onChange={(e) => setRenaming({ id: o.id, value: e.target.value })}
            onBlur={() => { s.patchObject(o.id, { label: renaming.value || o.label }); setRenaming(null); }}
            onKeyDown={(e) => {
              if (e.key === 'Enter') { s.patchObject(o.id, { label: renaming.value || o.label }); setRenaming(null); }
              if (e.key === 'Escape') setRenaming(null);
            }}
          />
        ) : (
          <span className="tree-label">{ov.label}</span>
        )}
        {o.count ? <span style={{ fontSize: 10, color: 'var(--text-2)', fontFamily: 'var(--font-mono)' }}>{o.count}</span> : null}
      </div>
    );
  };

  const renderGroupRow = (g: { id: string; label: string; label_zh: string }, level: number) => {
    const kids = subGroups(g.id);
    const isOpen = !!expanded[g.id];
    return (
      <div key={g.id}>
        <div className="tree-item" style={{ paddingLeft: 4 + level * 14 }} onClick={() => setExpanded({ ...expanded, [g.id]: !isOpen })}>
          {isOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          <span style={{ color: 'var(--text-2)', display: 'inline-flex' }}>{GROUP_ICONS[g.id] || <FolderTree size={13} />}</span>
          <span className="tree-label tree-group-title">{g.label_zh} <span style={{ fontWeight: 400, fontSize: 10.5, color: 'var(--text-2)' }}>{g.label}</span></span>
        </div>
        {isOpen && (
          <div>
            {(childrenOf[g.id] || []).map((o) => renderObject(o, 28 + level * 14))}
            {kids.map((k) => renderGroupRow(k, level + 1))}
            {!(childrenOf[g.id] || []).length && !kids.length && (
              <div style={{ paddingLeft: 36 + level * 14, color: 'var(--text-2)', fontSize: 11, height: 22 }}>（无匹配项）</div>
            )}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="left-panel">
      <div className="panel-header">
        <span>Project Explorer</span>
        <Database size={13} color="var(--text-2)" />
      </div>
      <div style={{ padding: '7px 8px', borderBottom: '1px solid var(--border)', position: 'relative' }}>
        <Search size={12} style={{ position: 'absolute', left: 14, top: 15, color: 'var(--text-2)' }} />
        <input className="input" style={{ width: '100%', paddingLeft: 26 }} placeholder="过滤对象 / run_id…" value={filter} onChange={(e) => { setFilter(e.target.value); if (e.target.value) setExpanded(Object.fromEntries(groups.map((g) => [g.id, true]))); }} />
      </div>
      <div style={{ padding: '6px 8px', borderBottom: '1px solid var(--border)', fontSize: 11, color: 'var(--text-2)' }}>
        <div style={{ fontWeight: 600, color: 'var(--text-1)', marginBottom: 3 }}>{s.tree?.project || 'GeoLab Project'}</div>
        <div>模型与图层树（单击选择，双击定位，右键菜单）</div>
      </div>
      <div className="panel-body" style={{ padding: '4px 4px' }}>
        {topGroups.map((g) => renderGroupRow(g, 0))}
      </div>
      <div style={{ borderTop: '1px solid var(--border)', padding: 8, fontSize: 11, color: 'var(--text-2)', lineHeight: 1.6 }}>
        <div style={{ fontWeight: 600, color: 'var(--text-1)', marginBottom: 4 }}>空间场景上下文</div>
        {(s.contexts || []).map((c) => (
          <button
            key={c.id}
            className={`btn sm ${s.context === c.id ? 'active' : ''}`}
            style={{ width: '100%', justifyContent: 'flex-start', marginBottom: 3, fontWeight: s.context === c.id ? 600 : 400 }}
            onClick={() => s.setContext(c.id)}
            title={`${c.crs} · 渲染原点 (${c.render_origin.join(', ')})`}
          >
            {s.context === c.id ? '▸ ' : '  '}{c.name}
          </button>
        ))}
      </div>

      {s.contextMenu && (
        <>
          <div style={{ position: 'fixed', inset: 0, zIndex: 999 }} onClick={() => s.setContextMenu(null)} onContextMenu={(e) => { e.preventDefault(); s.setContextMenu(null); }} />
          {(() => {
            const o = objects.find((x) => x.id === s.contextMenu!.objectId);
            if (!o) return null;
            const ov = s.objects[o.id];
            const colorInputId = `color-${o.id}`;
            return (
              <div className="context-menu" style={{ left: s.contextMenu.x, top: s.contextMenu.y }}>
                <div className="item" onClick={() => {
                  if (o.context !== s.context) s.setContext(o.context);
                  s.patchObject(o.id, { visible: true });
                  s.setContextMenu(null);
                  setTimeout(() => s.sendViewCommand('fit_all'), 250);
                }}>缩放到该对象 / 图层</div>
                <div className="item" onClick={() => {
                  s.pushHistory();
                  if (o.context !== s.context) s.setContext(o.context);
                  const cur = useStore.getState().objects;
                  const next: Record<string, any> = {};
                  for (const k of Object.keys(cur)) next[k] = { ...cur[k], visible: false };
                  next[o.id] = { ...next[o.id], visible: true };
                  s.setViewState({ objects: next });
                  s.setContextMenu(null);
                }}>仅显示此图层（Isolate）</div>
                <div className="item" onClick={() => {
                  const ids = objects.filter((x) => x.group === o.group).map((x) => x.id);
                  s.pushHistory();
                  const allVis = ids.every((id) => s.objects[id]?.visible);
                  s.setObjectVisibilityBatch(ids, !allVis);
                  s.setContextMenu(null);
                }}>切换本组图层显隐</div>
                <div style={{ borderTop: '1px solid var(--border)', margin: '4px 0' }} />
                <div className="item" onClick={() => { setRenaming({ id: o.id, value: ov?.label || o.label }); s.setContextMenu(null); }}>重命名显示别名</div>
                <div className="item" onClick={() => document.getElementById(colorInputId)?.click()}>
                  更改图层颜色
                  <input id={colorInputId} type="color" defaultValue={ov?.color || o.color} style={{ position: 'fixed', left: -9999 }} onChange={(e) => { s.patchObject(o.id, { color: e.target.value }); }} />
                </div>
                <div className="item" onClick={() => { s.patchObject(o.id, { color: o.color, opacity: o.opacity ?? 1, label: o.label }); s.setContextMenu(null); }}>恢复默认外观</div>
              </div>
            );
          })()}
        </>
      )}
    </div>
  );
};
