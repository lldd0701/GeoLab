import { describe, it, expect, beforeAll } from 'vitest';
import { BLOCK_STRIDE, B, parseBlockBinary, computeValueRange, filterBlockIndices } from '../three/blockUtils';
import { turboColor, hexToRgb01, colorByValue, niceRange, fmtNum } from '../three/colorMaps';
import { useStore } from '../store';

function makeBuffer(n: number) {
  const arr = new Float32Array(n * BLOCK_STRIDE);
  for (let i = 0; i < n; i++) {
    const o = i * BLOCK_STRIDE;
    arr[o + B.RX] = i * 10;
    arr[o + B.RY] = 0;
    arr[o + B.RZ] = -i * 5;
    arr[o + B.SX] = 20;
    arr[o + B.SY] = 20;
    arr[o + B.SZ] = 20;
    arr[o + B.INDEX] = i;
    arr[o + B.LEVEL] = i % 2;
    arr[o + B.DOMAIN] = (i % 3) + 1;
    arr[o + B.IS_LEAF] = i % 2;
    arr[o + B.IS_ACTIVE] = 1;
    arr[o + B.VOLUME] = 8000;
    arr[o + B.GRADE_MO] = i * 0.05;
    arr[o + B.GRADE_AU] = i * 2;
  }
  return arr;
}

describe('blockUtils binary protocol', () => {
  it('parses Float32Array with stride 24 and restores world coords via render origin', () => {
    expect(BLOCK_STRIDE).toBe(24);
    const buf = makeBuffer(10);
    const ids = Array.from({ length: 10 }, (_, i) => `B-${i}`);
    const view = parseBlockBinary(buf.buffer, ids, [100, 200, 300]);
    expect(view.count).toBe(10);
    expect(view.data[B.GRADE_MO + BLOCK_STRIDE * 3]).toBeCloseTo(0.15, 6);
    expect(view.worldCoords[0]).toBe(100);
    expect(view.worldCoords[2]).toBe(300);
    expect(view.worldCoords[3 * 3]).toBe(130);
  });

  it('filters by element threshold, level and domain simultaneously', () => {
    const buf = makeBuffer(10);
    const ids = Array.from({ length: 10 }, (_, i) => `B-${i}`);
    const view = parseBlockBinary(buf.buffer, ids, [0, 0, 0]);
    const hit = filterBlockIndices(view, {
      colorField: 'Mo', filterElement: 'Mo', minGrade: 0.2, maxGrade: null,
      domains: [2], level: '1', onlyIds: null,
    });
    expect(hit).toEqual([7]);
  });

  it('computes robust percentile range avoiding single extreme outlier', () => {
    const buf = makeBuffer(100);
    buf[B.GRADE_MO + 99 * BLOCK_STRIDE] = 9999;
    const view = parseBlockBinary(buf.buffer, Array.from({ length: 100 }, (_, i) => String(i)), [0, 0, 0]);
    const [lo, hi] = computeValueRange(view, 'Mo');
    expect(lo).toBeCloseTo(0.1, 3);
    expect(hi).toBeLessThan(100);
    expect(hi).toBeGreaterThan(4);
  });
});

describe('colorMaps', () => {
  it('turbo and colorByValue stay in unit cube and helpers handle edge cases', () => {
    for (const t of [0, 0.3, 1, -5, 9]) {
      const c = turboColor(t);
      expect(c.every((v) => v >= 0 && v <= 1)).toBe(true);
      expect(colorByValue(t).every((v) => v >= 0 && v <= 1)).toBe(true);
    }
    expect(hexToRgb01('#ffffff')).toEqual([1, 1, 1]);
    expect(hexToRgb01('#000000')).toEqual([0, 0, 0]);
    expect(niceRange(1, 1, [0, 2])).toEqual([0, 2]);
    expect(niceRange(0.2, 0.8, [0, 2])).toEqual([0.2, 0.8]);
    expect(fmtNum(1234.567, 1)).toBe('1234.6');
    expect(fmtNum(null)).toBe('—');
  });
});

describe('store state management and AI directives', () => {
  beforeAll(() => {
    (globalThis as any).window = globalThis;
    // seed minimal objects map for preset tests without network
    const seeded: Record<string, any> = {};
    for (const id of ['bm-local', 'bm-emas', 'emas-vein', 'dh-emas', 'dh-local']) {
      seeded[id] = { visible: false, color: '#cccccc', opacity: 1, label: id };
    }
    useStore.setState({ objects: seeded });
  });

  it('setWorkspace presets switch contexts and layers consistently', () => {
    useStore.getState().setWorkspace('block_model');
    expect(useStore.getState().context).toBe('local-mo');
    expect(useStore.getState().objects['bm-local'].visible).toBe(true);
    useStore.getState().setWorkspace('modeling');
    expect(useStore.getState().context).toBe('emas01');
    expect(useStore.getState().objects['emas-vein'].visible).toBe(true);
    useStore.getState().setWorkspace('resource');
    expect(useStore.getState().bottomTab).toBe('grade_tonnage');
    expect(useStore.getState().bottomOpen).toBe(true);
  });

  it('pushHistory / undo / redo restores block filter state', () => {
    useStore.getState().setBlockParams({ blockMinGrade: null, blockColorField: 'Mo' }, false);
    useStore.getState().setBlockParams({ blockMinGrade: 0.1, blockColorField: 'Mo' }, true);
    expect(useStore.getState().blockMinGrade).toBe(0.1);
    useStore.getState().undo();
    expect(useStore.getState().blockMinGrade).toBeNull();
    useStore.getState().redo();
    expect(useStore.getState().blockMinGrade).toBe(0.1);
  });

  it('applyDirectives filter_blocks maps Mo>0.1% to block filter & context', () => {
    useStore.getState().applyDirectives([
      { op: 'filter_blocks', element: 'Mo', min_grade: 0.1, context: 'local-mo', dataset: 'local' } as any,
    ]);
    const s = useStore.getState();
    expect(s.context).toBe('local-mo');
    expect(s.blockFilterElement).toBe('Mo');
    expect(s.blockMinGrade).toBe(0.1);
    expect(s.objects['bm-local'].visible).toBe(true);
  });

  it('batched focus_hole then filter_blocks keeps later block context (no timer race)', () => {
    useStore.getState().applyDirectives([
      { op: 'focus_hole', hole_id: 'DH-003', context: 'dh-epsg4547' } as any,
      { op: 'filter_blocks', element: 'Mo', min_grade: 0.1, context: 'local-mo', dataset: 'local' } as any,
    ]);
    expect(useStore.getState().context).toBe('local-mo');
    expect(useStore.getState().blockMinGrade).toBe(0.1);
  });

  it('turbo polynomial spans blue-to-red and colorSchemeCSS has monotonic stops', async () => {
    const { colorSchemeCSS } = await import('../three/colorMaps');
    const c0 = turboColor(0), c1 = turboColor(1), cm = turboColor(0.5);
    expect(c0[2]).toBeGreaterThan(c0[0]); // 低端蓝紫 (blue=0.232 > red=0.190)
    expect(c1[0]).toBeGreaterThan(c1[1]); // 高端红棕
    expect(cm[1]).toBeGreaterThan(0.5); // 中段高亮绿黄
    const css = colorSchemeCSS('turbo');
    const pcts = [...css.matchAll(/(\d+(?:\.\d+)?)%/g)].map((m) => Number(m[1]));
    for (let i = 1; i < pcts.length; i++) expect(pcts[i]).toBeGreaterThan(pcts[i - 1]);
    expect(css.startsWith('linear-gradient(to top,')).toBe(true);
  });
});
