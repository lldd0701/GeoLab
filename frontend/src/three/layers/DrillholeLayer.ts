import * as THREE from 'three';
import type { DrillholeTrajectoriesResponse } from '../../types';
import { colorByValue, hexToRgb01 } from '../colorMaps';

export class DrillholeLayer {
  group = new THREE.Group();
  objectId: string;
  private line: THREE.LineSegments | null = null;
  private points: THREE.Points | null = null;
  private highlight: THREE.Mesh | null = null;
  private segHoleIds: string[] = [];
  private holePointsMap = new Map<string, THREE.Vector3[]>();
  private collarMap = new Map<string, { pos: THREE.Vector3; color: string }>();
  private data: DrillholeTrajectoriesResponse | null = null;

  constructor(objectId: string) {
    this.objectId = objectId;
    this.group.name = `drillholes:${objectId}`;
  }

  setData(data: DrillholeTrajectoriesResponse, selectedHoleId?: string | null, focusHoleId?: string | null) {
    this.clear();
    this.data = data;
    const positions: number[] = [];
    const colors: number[] = [];
    const collarPts: number[] = [];
    const collarColors: number[] = [];
    this.segHoleIds = [];
    this.holePointsMap.clear();
    this.collarMap.clear();

    const vals: number[] = [];
    if (data.color_by !== 'lith') {
      for (const h of data.holes) {
        for (const v of h.seg_values) if (v !== null && Number.isFinite(v)) vals.push(v);
      }
    }
    vals.sort((a, b) => a - b);
    const vmin = vals.length ? vals[0] : 0;
    const vmax = vals.length ? vals[Math.min(vals.length - 1, Math.floor(vals.length * 0.95))] || vals[vals.length - 1] : 1;
    const span = Math.max(vmax - vmin, 1e-6);

    for (const h of data.holes) {
      const p: THREE.Vector3[] = [];
      const flat = h.points_rel;
      for (let i = 0; i < flat.length; i += 3) {
        p.push(new THREE.Vector3(flat[i], flat[i + 1], flat[i + 2]));
      }
      this.holePointsMap.set(h.hole_id, p);
      if (p.length) {
        collarPts.push(p[0].x, p[0].y, p[0].z);
        const cc = hexToRgb01('#f5d76e');
        collarColors.push(cc[0], cc[1], cc[2]);
        this.collarMap.set(h.hole_id, { pos: p[0].clone(), color: '#f5d76e' });
      }
      for (let s = 0; s < p.length - 1; s++) {
        const a = p[s], b = p[s + 1];
        positions.push(a.x, a.y, a.z, b.x, b.y, b.z);
        let col: [number, number, number];
        if (data.color_by === 'lith') {
          const code = h.seg_lith[s] || 'NA';
          col = hexToRgb01(data.lith_colors[code] || '#94a3b8');
        } else {
          const v = h.seg_values[s];
          col = v === null || v === undefined || !Number.isFinite(v)
            ? [0.35, 0.38, 0.42]
            : colorByValue((v - vmin) / span);
        }
        colors.push(col[0], col[1], col[2], col[0], col[1], col[2]);
        this.segHoleIds.push(h.hole_id);
      }
    }

    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
    geo.computeBoundingSphere();
    const mat = new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.95 });
    this.line = new THREE.LineSegments(geo, mat);
    this.line.name = `${this.objectId}:lines`;
    this.group.add(this.line);

    const cgeo = new THREE.BufferGeometry();
    cgeo.setAttribute('position', new THREE.Float32BufferAttribute(collarPts, 3));
    cgeo.setAttribute('color', new THREE.Float32BufferAttribute(collarColors, 3));
    const cmat = new THREE.PointsMaterial({ size: 5, sizeAttenuation: false, vertexColors: true });
    this.points = new THREE.Points(cgeo, cmat);
    this.group.add(this.points);

    const activeId = focusHoleId || selectedHoleId;
    if (activeId && this.holePointsMap.has(activeId)) {
      this.setHighlightHole(activeId);
    }
  }

  setHighlightHole(holeId: string | null | undefined) {
    if (this.highlight) {
      this.group.remove(this.highlight);
      (this.highlight.geometry as THREE.BufferGeometry).dispose();
      ((this.highlight.material as THREE.Material)).dispose();
      this.highlight = null;
    }
    if (!holeId) return;
    const pts = this.holePointsMap.get(holeId);
    if (!pts || pts.length < 2) return;
    const curve = new THREE.CatmullRomCurve3(pts);
    const tubeGeo = new THREE.TubeGeometry(curve, Math.min(240, Math.max(24, pts.length)), 1.5, 8, false);
    const tubeMat = new THREE.MeshBasicMaterial({ color: '#38bdf8', transparent: true, opacity: 0.42, depthWrite: false, depthTest: true });
    this.highlight = new THREE.Mesh(tubeGeo, tubeMat);
    this.highlight.renderOrder = 20;
    this.highlight.name = 'selected-hole-highlight';
    this.group.add(this.highlight);
  }

  holeIdFromVertexIndex(vertexIndex: number): string | null {
    const seg = Math.floor(vertexIndex / 2);
    return this.segHoleIds[seg] || null;
  }

  collarPositions(): { hole_id: string; pos: THREE.Vector3 }[] {
    const out: { hole_id: string; pos: THREE.Vector3 }[] = [];
    for (const h of this.data?.holes || []) {
      const p = this.holePointsMap.get(h.hole_id)?.[0];
      if (p) out.push({ hole_id: h.hole_id, pos: p.clone() });
    }
    return out;
  }

  get pickableLine(): THREE.Object3D | null {
    return this.line;
  }

  getBounds(): THREE.Box3 | null {
    if (this.line) {
      this.line.geometry.computeBoundingBox();
      return this.line.geometry.boundingBox?.clone() || null;
    }
    return null;
  }

  clear() {
    this.group.traverse((o: any) => {
      if (o.geometry) o.geometry.dispose();
      if (o.material) {
        if (Array.isArray(o.material)) o.material.forEach((m: THREE.Material) => m.dispose());
        else o.material.dispose();
      }
    });
    this.group.clear();
    this.line = null;
    this.points = null;
    this.highlight = null;
  }
}
