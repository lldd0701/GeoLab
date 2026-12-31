import { create } from 'zustand';
import { apiGet } from './api';
import type {
  BlockDetail, ContextInfo, DrillholeDetail, SceneDirective,
  ToastMsg, TreeObject, TreeResponse, WorkspaceId,
} from './types';

export interface ObjectOverride {
  visible: boolean;
  color: string;
  opacity: number;
  label: string;
}

export interface HistorySnapshot {
  objects: Record<string, ObjectOverride>;
  context: string;
  blockColorField?: string;
  blockMinGrade?: number | null;
  blockMaxGrade?: number | null;
  blockFilterElement?: string;
}

function snapOf(s: any): HistorySnapshot {
  return {
    objects: structuredClone(s.objects),
    context: s.context,
    blockColorField: s.blockColorField,
    blockMinGrade: s.blockMinGrade,
    blockMaxGrade: s.blockMaxGrade,
    blockFilterElement: s.blockFilterElement,
  };
}

export type BottomTab = 'table' | 'assay' | 'grade_stats' | 'variogram' | 'cross_validation' | 'grade_tonnage' | 'data_mgmt' | 'logs' | 'tasks';

interface AppStore {
  theme: 'dark' | 'light';
  workspace: WorkspaceId;
  context: string;
  contexts: ContextInfo[];
  tree: TreeResponse | null;
  objects: Record<string, ObjectOverride>;
  undoStack: HistorySnapshot[];
  redoStack: HistorySnapshot[];

  selectedObjectId: string | null;
  contextMenu: { x: number; y: number; objectId: string } | null;

  blockDataset: 'local' | 'orebit_vein';
  blockRunId: string;
  blockColorField: string;
  blockMinGrade: number | null;
  blockMaxGrade: number | null;
  blockFilterElement: string;
  blockDomains: number[];
  blockLevel: 'all' | '0' | '1';
  blockOnlyIds: string[] | null;
  blockColorRange: [number, number] | null;
  benchmarkScale: number;
  selectedBlock: BlockDetail | null;
  selectedBlockIds: string[];
  blockFocusTarget: { blockId: string; nonce: number } | null;

  dhColorBy: string;
  dhVersion: string;
  selectedHole: DrillholeDetail | null;
  holeFocusTarget: { holeId: string; context: string; nonce: number } | null;

  clipEnabled: boolean;
  clipAxis: 'X' | 'Y' | 'Z';
  clipPos: number;
  clipInvert: boolean;
  sliceSpanEnabled: boolean;
  sliceSpan: number;
  projection: 'perspective' | 'orthographic';
  showLabels: boolean;
  boxSelectMode: boolean;
  viewCommand: { cmd: string; nonce: number } | null;

  bottomOpen: boolean;
  bottomHeight: number;
  bottomTab: BottomTab;
  aiOpen: boolean;
  aiWidth: number;
  perfStats: { fps: number; drawCalls: number; triangles: number; instances: number; ms: number };
  toasts: ToastMsg[];
  versionCompare: { runA: string; runB: string; enabled: boolean };

  setTheme(t: 'dark' | 'light'): void;
  setWorkspace(w: WorkspaceId): void;
  setContext(ctx: string, resetLayers?: boolean): void;
  loadInitial(): Promise<void>;
  pushHistory(): void;
  undo(): void;
  redo(): void;
  patchObject(id: string, p: Partial<ObjectOverride>, recordHistory?: boolean): void;
  setObjectVisibilityBatch(ids: string[], visible: boolean): void;
  selectObject(id: string | null): void;
  setContextMenu(m: { x: number; y: number; objectId: string } | null): void;
  setBlockParams(p: Partial<AppStore>, recordHistory?: boolean): void;
  selectBlock(blockId: string, dataset?: string): Promise<void>;
  selectHole(holeId: string, fly?: boolean): Promise<void>;
  focusHole(holeId: string, context?: string): void;
  focusBlock(blockId: string, dataset?: string): void;
  setViewState(p: Partial<AppStore>): void;
  sendViewCommand(cmd: string): void;
  setBottom(tab?: BottomTab): void;
  setBottomHeight(h: number): void;
  setAiOpen(open: boolean, width?: number): void;
  setPerf(p: Partial<AppStore['perfStats']>): void;
  notify(text: string, level?: ToastMsg['level']): void;
  applyDirectives(ds: SceneDirective[]): void;
}

export const useStore = create<AppStore>((set, get) => ({
  theme: 'dark',
  workspace: 'dashboard',
  context: 'emas01',
  contexts: [],
  tree: null,
  objects: {},
  undoStack: [],
  redoStack: [],
  selectedObjectId: null,
  contextMenu: null,

  blockDataset: 'local',
  blockRunId: '',
  blockColorField: 'Mo',
  blockMinGrade: null,
  blockMaxGrade: null,
  blockFilterElement: '',
  blockDomains: [],
  blockLevel: 'all',
  blockOnlyIds: null,
  blockColorRange: null,
  benchmarkScale: 0,
  selectedBlock: null,
  selectedBlockIds: [],
  blockFocusTarget: null,

  dhColorBy: 'lith',
  dhVersion: '',
  selectedHole: null,
  holeFocusTarget: null,

  clipEnabled: false,
  clipAxis: 'Z',
  clipPos: 0,
  clipInvert: false,
  sliceSpanEnabled: false,
  sliceSpan: 30,
  projection: 'perspective',
  showLabels: false,
  boxSelectMode: false,
  viewCommand: null,

  bottomOpen: false,
  bottomHeight: 250,
  bottomTab: 'table',
  aiOpen: false,
  aiWidth: 360,
  perfStats: { fps: 0, drawCalls: 0, triangles: 0, instances: 0, ms: 0 },
  toasts: [],
  versionCompare: { runA: '', runB: '', enabled: false },

  setTheme(t) {
    document.documentElement.dataset.theme = t;
    set({ theme: t });
  },

  setWorkspace(w) {
    const prev = get();
    prev.pushHistory();
    const applyPreset = (map: Record<string, boolean>) => {
      const next = { ...get().objects };
      for (const [k, v] of Object.entries(map)) {
        if (next[k]) next[k] = { ...next[k], visible: v };
      }
      set({ objects: next });
    };
    set({ workspace: w, contextMenu: null });
    if (w === 'dashboard') {
      applyPreset({ 'dh-emas': true, 'emas-vein': true, 'emas-topo': false, 'bm-local': false, 'emas-stk': false, 'bm-emas': false });
      set({ context: 'emas01', clipEnabled: false });
    } else if (w === 'modeling') {
      applyPreset({ 'emas-vein': true, 'dh-emas': true, 'bm-local': false });
      set({ context: 'emas01', clipEnabled: false });
    } else if (w === 'drillholes') {
      if (get().context !== 'dh-epsg4547') set({ context: 'emas01' });
      applyPreset({ 'dh-emas': true, 'emas-vein': true });
      get().patchObject('emas-vein', { opacity: 0.5 });
    } else if (w === 'block_model') {
      applyPreset({ 'bm-local': true, 'emas-vein': false, 'dh-emas': false, 'emas-stk': false, 'alt-adl': false, 'alt-arg': false, 'dom-1': false, 'dom-2': false, 'mo-lith-iface': false });
      set({ context: 'local-mo', benchmarkScale: 0, clipEnabled: false });
      setBottomSafe(set, 'table', get().bottomOpen);
    } else if (w === 'resource') {
      applyPreset({ 'bm-local': true, 'dom-1': false, 'dom-2': false, 'mo-lith-iface': false });
      set({ context: 'local-mo', benchmarkScale: 0, clipEnabled: false });
      setBottomSafe(set, 'grade_tonnage', true);
    } else if (w === 'data') {
      setBottomSafe(set, 'data_mgmt', true);
      set({ bottomHeight: 340 });
    } else if (w === 'ai') {
      set({ aiOpen: true, aiWidth: 430 });
    }
  },

  setContext(ctx, resetLayers = false) {
    get().pushHistory();
    set({ context: ctx });
    if (resetLayers) {
      if (ctx === 'local-mo') {
        get().patchObject('bm-local', { visible: true });
      } else if (ctx === 'emas01') {
        get().patchObject('dh-emas', { visible: true });
        get().patchObject('emas-vein', { visible: true });
      } else if (ctx === 'dh-epsg4547') {
        get().patchObject('dh-local', { visible: true });
      }
    } else if (ctx === 'local-mo') {
      get().patchObject('bm-local', { visible: true });
    } else if (ctx === 'dh-epsg4547') {
      get().patchObject('dh-local', { visible: true });
    } else if (ctx === 'emas01') {
      get().patchObject('dh-emas', { visible: true });
    }
    set({ clipEnabled: false });
  },

  async loadInitial() {
    const tree = await apiGet<TreeResponse>('/api/v1/tree');
    const objects: Record<string, ObjectOverride> = {};
    for (const o of tree.objects) {
      objects[o.id] = { visible: !!o.visible && !o.disabled, color: o.color, opacity: o.opacity ?? 1, label: o.label };
    }
    let contexts: ContextInfo[] = [];
    try {
      contexts = await apiGet<ContextInfo[]>('/api/v1/contexts');
    } catch {
      // fallback from tree contexts
    }
    set({ tree, objects, contexts, blockRunId: tree.latest_block_run });
    try {
      const saved = await apiGet<any>('/api/v1/view-state');
      if (saved && saved.theme === 'light') get().setTheme('light');
    } catch {
      // ignore
    }
  },

  pushHistory() {
    const { undoStack } = get();
    set({ undoStack: [...undoStack.slice(-39), snapOf(get())], redoStack: [] });
  },

  undo() {
    const { undoStack, redoStack } = get();
    if (!undoStack.length) return;
    const prev = undoStack[undoStack.length - 1];
    set({
      objects: prev.objects,
      context: prev.context,
      ...(prev.blockColorField !== undefined ? {
        blockColorField: prev.blockColorField as any,
        blockMinGrade: prev.blockMinGrade ?? null,
        blockMaxGrade: prev.blockMaxGrade ?? null,
        blockFilterElement: prev.blockFilterElement ?? '',
      } : {}),
      undoStack: undoStack.slice(0, -1),
      redoStack: [...redoStack, snapOf(get())],
    });
  },

  redo() {
    const { undoStack, redoStack } = get();
    if (!redoStack.length) return;
    const nxt = redoStack[redoStack.length - 1];
    set({
      objects: nxt.objects,
      context: nxt.context,
      ...(nxt.blockColorField !== undefined ? {
        blockColorField: nxt.blockColorField as any,
        blockMinGrade: nxt.blockMinGrade ?? null,
        blockMaxGrade: nxt.blockMaxGrade ?? null,
        blockFilterElement: nxt.blockFilterElement ?? '',
      } : {}),
      undoStack: [...undoStack, snapOf(get())],
      redoStack: redoStack.slice(0, -1),
    });
  },

  patchObject(id, p, recordHistory = false) {
    if (recordHistory) get().pushHistory();
    const cur = get().objects[id];
    if (!cur) return;
    set({ objects: { ...get().objects, [id]: { ...cur, ...p } } });
  },

  setObjectVisibilityBatch(ids, visible) {
    const next = { ...get().objects };
    for (const id of ids) {
      if (next[id]) next[id] = { ...next[id], visible };
    }
    set({ objects: next });
  },

  selectObject(id) {
    set({ selectedObjectId: id });
    if (!id) return;
    const o = get().tree?.objects.find((x) => x.id === id);
    if (!o) return;
    if (o.kind === 'blocks') {
      set({ bottomOpen: true, bottomTab: 'table' });
    }
  },

  setContextMenu(m) { set({ contextMenu: m }); },

  setBlockParams(p, recordHistory = true) {
    if (recordHistory) get().pushHistory();
    set(p as Partial<AppStore>);
  },

  async selectBlock(blockId, dataset) {
    const ds = dataset || (get().context === 'emas01' ? 'orebit_vein' : 'local');
    try {
      const d = await apiGet<BlockDetail>(`/api/v1/block/${encodeURIComponent(blockId)}?dataset=${ds}&run_id=${encodeURIComponent(get().blockRunId)}`);
      if (d.found) {
        set({ selectedBlock: d });
      } else {
        get().notify(d.error || `未找到块体 ${blockId}`, 'warn');
      }
    } catch (e: any) {
      get().notify(`块体查询失败: ${e.message}`, 'error');
    }
  },

  async selectHole(holeId, fly = true) {
    try {
      const d = await apiGet<DrillholeDetail>(`/api/v1/drillhole/${encodeURIComponent(holeId)}`);
      if (!d.found) {
        get().notify(d.error || `未找到钻孔 ${holeId}`, 'warn');
        return;
      }
      const upd: Partial<AppStore> = { selectedHole: d, bottomOpen: true, bottomTab: 'assay', bottomHeight: Math.max(get().bottomHeight, 285) };
      if (d.context !== get().context) upd.context = d.context;
      if (fly) upd.holeFocusTarget = { holeId: d.hole_id, context: d.context, nonce: Date.now() };
      // 确保对应钻孔组可见
      const oid = d.context === 'emas01' ? 'dh-emas' : 'dh-local';
      upd.objects = { ...get().objects, [oid]: { ...get().objects[oid], visible: true } };
      set(upd);
    } catch (e: any) {
      get().notify(`钻孔查询失败: ${e.message}`, 'error');
    }
  },

  focusHole(holeId, context) {
    const ctx = context || (holeId.startsWith('CKR') ? 'emas01' : 'dh-epsg4547');
    const oid = ctx === 'emas01' ? 'dh-emas' : 'dh-local';
    set({
      context: ctx,
      objects: { ...get().objects, [oid]: { ...get().objects[oid], visible: true } },
      holeFocusTarget: { holeId, context: ctx, nonce: Date.now() },
    });
    void get().selectHole(holeId, true);
  },

  focusBlock(blockId, dataset) {
    const ds = dataset || 'local';
    set({
      context: ds === 'orebit_vein' ? 'emas01' : 'local-mo',
      objects: { ...get().objects, [ds === 'orebit_vein' ? 'bm-emas' : 'bm-local']: { ...get().objects[ds === 'orebit_vein' ? 'bm-emas' : 'bm-local'], visible: true } },
      blockFocusTarget: { blockId, nonce: Date.now() },
    });
    void get().selectBlock(blockId, ds);
  },

  setViewState(p) { set(p); },
  sendViewCommand(cmd) { set({ viewCommand: { cmd, nonce: Date.now() } }); },

  setBottom(tab) {
    set({ bottomOpen: true, ...(tab ? { bottomTab: tab } : {}) });
  },
  setBottomHeight(h) {
    const maxH = Math.max(200, Math.round(window.innerHeight * 0.65));
    set({ bottomHeight: Math.max(110, Math.min(maxH, h)) });
  },
  setAiOpen(open, width) {
    set({ aiOpen: open, ...(width ? { aiWidth: width } : {}) });
  },
  setPerf(p) {
    set({ perfStats: { ...get().perfStats, ...p } });
  },
  notify(text, level = 'info') {
    const id = Date.now() + Math.random();
    set({ toasts: [...get().toasts, { id, text, level }] });
    window.setTimeout(() => {
      set({ toasts: get().toasts.filter((t) => t.id !== id) });
    }, 4600);
  },

  applyDirectives(ds) {
    if (!ds || !ds.length) return;
    const labels: string[] = [];
    for (const d of ds) {
      if (d.op === 'focus_hole' && d.hole_id) {
        get().focusHole(d.hole_id, d.context);
        labels.push(`定位钻孔 ${d.hole_id}`);
      } else if (d.op === 'filter_blocks') {
        const el = d.element || 'Mo';
        const ctx = d.context || 'local-mo';
        const dsName = (d.dataset || 'local') as 'local' | 'orebit_vein';
        const oid = dsName === 'orebit_vein' ? 'bm-emas' : 'bm-local';
        set({
          context: ctx,
          workspace: 'block_model',
          benchmarkScale: 0,
          selectedHole: null,
          holeFocusTarget: null,
          blockDataset: dsName,
          blockColorField: el,
          blockFilterElement: el,
          blockMinGrade: d.min_grade ?? null,
          blockMaxGrade: d.max_grade ?? null,
          blockOnlyIds: d.block_ids && d.block_ids.length ? d.block_ids : null,
          blockColorRange: null,
          objects: { ...get().objects, [oid]: { ...get().objects[oid], visible: true } },
          bottomOpen: true, bottomTab: 'table',
          bottomHeight: Math.max(get().bottomHeight, 260),
        });
        labels.push(`三维过滤 ${el}${d.min_grade !== null && d.min_grade !== undefined ? ` ≥ ${d.min_grade}` : ''}`);
      } else if (d.op === 'focus_block' && d.block_id) {
        window.setTimeout(() => get().focusBlock(d.block_id!, 'local'), 30);
        labels.push(`定位块体 ${d.block_id}`);
      } else if (d.op === 'show_geology') {
        const s = get();
        s.patchObject('mo-lith-iface', { visible: true });
        s.patchObject('emas-vein', { visible: true });
        labels.push('显示地质模型图层');
      } else if (d.op === 'show_resource') {
        set({ workspace: 'resource', context: 'local-mo', bottomOpen: true, bottomTab: 'grade_tonnage' });
        get().patchObject('bm-local', { visible: true });
        labels.push('打开资源评价面板');
      } else if (d.op === 'open_bottom' && d.tab) {
        set({ bottomOpen: true, bottomTab: d.tab as BottomTab });
      } else if (d.op === 'open_section' && d.axis) {
        const a = d.axis as 'X' | 'Y' | 'Z';
        const pos = a === 'Z' ? -250 : 500;
        set({ context: 'local-mo', clipEnabled: true, clipAxis: a, clipPos: pos, clipInvert: false });
        labels.push(`启用 ${a}=${pos} 剖切`);
      } else if (d.op === 'open_data_management') {
        set({ workspace: 'data', bottomOpen: true, bottomTab: 'data_mgmt', bottomHeight: 340 });
        labels.push('打开数据管理 / QA/QC');
      } else if (d.op === 'refresh_tasks') {
        set({ bottomOpen: true, bottomTab: 'tasks' });
        labels.push('刷新模型更新任务');
      }
    }
    if (labels.length) get().notify(`AI 联动三维：${labels.join('、')}`, 'ok');
  },
}));

function setBottomSafe(set: any, tab: BottomTab, open: boolean) {
  set({ bottomTab: tab, bottomOpen: open });
}

export function visibleTreeObject(o: TreeObject, state: { objects: Record<string, ObjectOverride>; context: string }): boolean {
  const ov = state.objects[o.id];
  return !!(ov ? ov.visible : o.visible);
}
