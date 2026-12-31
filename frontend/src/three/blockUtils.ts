export const BLOCK_STRIDE = 24;

export const B = {
  RX: 0, RY: 1, RZ: 2,
  SX: 3, SY: 4, SZ: 5,
  INDEX: 6, LEVEL: 7, DOMAIN: 8,
  IS_LEAF: 9, IS_ACTIVE: 10, VOLUME: 11,
  GRADE_MO: 12, GRADE_CU: 13, GRADE_RE: 14, GRADE_AU: 15, GRADE_AG: 16,
  VAR_MO: 17, VAR_CU: 18, VAR_RE: 19, VAR_AU: 20, VAR_AG: 21,
  DENSITY: 22, TONNAGE: 23,
} as const;

export type BlockColorField =
  | 'Mo' | 'Cu' | 'Re' | 'Au' | 'Ag'
  | 'var_Mo' | 'var_Cu' | 'var_Au'
  | 'density' | 'tonnage' | 'domain' | 'level';

export const FIELD_OFFSET: Record<string, number> = {
  Mo: B.GRADE_MO, Cu: B.GRADE_CU, Re: B.GRADE_RE, Au: B.GRADE_AU, Ag: B.GRADE_AG,
  var_Mo: B.VAR_MO, var_Cu: B.VAR_CU, var_Re: B.VAR_RE, var_Au: B.VAR_AU, var_Ag: B.VAR_AG,
  density: B.DENSITY, tonnage: B.TONNAGE, domain: B.DOMAIN, level: B.LEVEL,
};

export interface BlockFilter {
  colorField: BlockColorField | string;
  minGrade?: number | null;     // 对应 colorField 过滤（或 filterElement 指定元素）
  maxGrade?: number | null;
  filterElement?: string;       // 过滤用的元素（默认与 colorField 一致）
  domains?: number[] | null;
  level?: 'all' | '0' | '1';    // 父块/子块/混合
  onlyIds?: Set<string> | null; // 外部查询（AI / 对比）给出的 block_id 白名单
  offset?: number;              // 渲染局部坐标偏移
}

export interface BlockArraysView {
  data: Float32Array;
  count: number;
  ids: string[];
  worldCoords: Float32Array; // n*3 原始世界坐标
}

export function parseBlockBinary(buf: ArrayBuffer, ids: string[], origin: number[]): BlockArraysView {
  const data = new Float32Array(buf);
  const count = Math.floor(data.length / BLOCK_STRIDE);
  const worldCoords = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) {
    worldCoords[i * 3] = data[i * BLOCK_STRIDE + B.RX] + origin[0];
    worldCoords[i * 3 + 1] = data[i * BLOCK_STRIDE + B.RY] + origin[1];
    worldCoords[i * 3 + 2] = data[i * BLOCK_STRIDE + B.RZ] + origin[2];
  }
  return { data, count, ids: ids.slice(0, count), worldCoords };
}

export function computeValueRange(view: BlockArraysView, field: string, mask?: Uint8Array): [number, number] {
  const off = FIELD_OFFSET[field] ?? B.GRADE_MO;
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < view.count; i++) {
    if (mask && !mask[i]) continue;
    const v = view.data[i * BLOCK_STRIDE + off];
    if (Number.isFinite(v)) {
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
  }
  if (!Number.isFinite(lo) || !Number.isFinite(hi) || hi <= lo) {
    if (field === 'domain') return [0.5, 2.5];
    if (field === 'level') return [0, 1];
    return [0, 1];
  }
  if (field === 'domain' || field === 'level') return [lo, hi];
  // 对偏态品位分布取 2%–98% 分位作为色标默认范围，避免极值拉灰主体
  const sample: number[] = [];
  const step = Math.max(1, Math.floor(view.count / 8000));
  for (let i = 0; i < view.count; i += step) {
    if (mask && !mask[i]) continue;
    const v = view.data[i * BLOCK_STRIDE + off];
    if (Number.isFinite(v)) sample.push(v);
  }
  if (sample.length > 20) {
    sample.sort((a, b) => a - b);
    const p2 = sample[Math.floor(sample.length * 0.02)];
    const p98 = sample[Math.min(sample.length - 1, Math.floor(sample.length * 0.98))];
    if (p98 > p2) return [p2, p98];
  }
  return [lo, hi];
}

export function filterBlockIndices(view: BlockArraysView, f: BlockFilter): number[] {
  const offColor = FIELD_OFFSET[f.colorField] ?? B.GRADE_MO;
  const filterField = f.filterElement && FIELD_OFFSET[f.filterElement] !== undefined
    ? FIELD_OFFSET[f.filterElement] : offColor;
  const out: number[] = [];
  const domSet = f.domains && f.domains.length ? new Set(f.domains) : null;
  for (let i = 0; i < view.count; i++) {
    const base = i * BLOCK_STRIDE;
    if (!view.data[base + B.IS_ACTIVE]) continue;
    if (f.level && f.level !== 'all' && String(view.data[base + B.LEVEL]) !== f.level) continue;
    if (domSet && !domSet.has(Math.round(view.data[base + B.DOMAIN]))) continue;
    if (f.onlyIds && !f.onlyIds.has(view.ids[i])) continue;
    if (f.minGrade !== null && f.minGrade !== undefined) {
      const g = view.data[base + filterField];
      if (!Number.isFinite(g) || g < f.minGrade) continue;
    }
    if (f.maxGrade !== null && f.maxGrade !== undefined) {
      const g = view.data[base + filterField];
      if (!Number.isFinite(g) || g > f.maxGrade) continue;
    }
    out.push(i);
  }
  return out;
}
