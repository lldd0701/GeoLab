import * as THREE from 'three';
import type { BlockArraysView, BlockFilter } from '../blockUtils';
import { B, FIELD_OFFSET, BLOCK_STRIDE, computeValueRange, filterBlockIndices } from '../blockUtils';
import { colorByValue } from '../colorMaps';

const DOMAIN_COLORS = ['#4f9cf7', '#f59e0b', '#22c55e', '#a855f7', '#ef4444', '#14b8a6'];

export class BlockModelLayer {
  group = new THREE.Group();
  private mesh: THREE.InstancedMesh;
  private geo: THREE.BoxGeometry;
  private mat: THREE.MeshStandardMaterial;
  view: BlockArraysView | null = null;
  private instanceToIndex = new Int32Array(0);
  private lastMatrixKey = '';
  private lastFilterIndices: number[] = [];
  private selectedHighlight: THREE.LineSegments;
  dataset = 'local';
  visibleCount = 0;
  totalCount = 0;
  currentRange: [number, number] = [0, 1];

  constructor() {
    this.geo = new THREE.BoxGeometry(1, 1, 1);
    this.mat = new THREE.MeshStandardMaterial({
      color: 0xffffff, roughness: 0.72, metalness: 0.06,
      transparent: false, opacity: 1,
    });
    this.mesh = new THREE.InstancedMesh(this.geo, this.mat, 1);
    this.mesh.count = 0;
    this.mesh.frustumCulled = false;
    this.group.add(this.mesh);

    const edgeGeo = new THREE.EdgesGeometry(new THREE.BoxGeometry(1, 1, 1));
    this.selectedHighlight = new THREE.LineSegments(edgeGeo, new THREE.LineBasicMaterial({
      color: '#00f0ff', depthTest: false, transparent: true, opacity: 0.98,
    }));
    this.selectedHighlight.renderOrder = 999;
    this.selectedHighlight.visible = false;
    this.group.add(this.selectedHighlight);
  }

  setData(view: BlockArraysView | null, dataset: string) {
    this.view = view;
    this.dataset = dataset;
    this.lastMatrixKey = '';
    this.visibleCount = 0;
    this.totalCount = view?.count || 0;
    this.ensureCapacity(view?.count || 0);
  }

  private ensureCapacity(n: number) {
    if (this.mesh.instanceMatrix.count >= n && this.instanceToIndex.length >= n) return;
    this.group.remove(this.mesh);
    this.mesh.dispose();
    this.mesh = new THREE.InstancedMesh(this.geo, this.mat, Math.max(n, 100));
    this.mesh.count = 0;
    this.mesh.frustumCulled = false;
    this.group.add(this.mesh);
  }

  update(filter: BlockFilter, colorRange: [number, number] | null, opacity: number, selectedBlockId?: string | null) {
    const view = this.view;
    if (!view) return;
    this.mat.opacity = opacity;
    this.mat.transparent = opacity < 0.999;
    this.mat.depthWrite = opacity >= 0.98;
    const indices = filterBlockIndices(view, filter);
    this.lastFilterIndices = indices;
    this.visibleCount = indices.length;

    const matrixKey = JSON.stringify([filter.level, filter.domains, filter.minGrade, filter.maxGrade, filter.filterElement, filter.onlyIds ? `${filter.onlyIds.size}:${Array.from(filter.onlyIds).slice(0, 4).join(',')}` : null]);
    if (matrixKey !== this.lastMatrixKey) {
      this.ensureCapacity(indices.length);
      const m = new THREE.Matrix4();
      for (let k = 0; k < indices.length; k++) {
        const i = indices[k];
        const base = i * BLOCK_STRIDE;
        m.makeScale(view.data[base + B.SX], view.data[base + B.SY], view.data[base + B.SZ]);
        m.setPosition(view.data[base + B.RX], view.data[base + B.RY], view.data[base + B.RZ]);
        this.mesh.setMatrixAt(k, m);
      }
      this.mesh.count = indices.length;
      this.mesh.instanceMatrix.needsUpdate = true;
      this.instanceToIndex = Int32Array.from(indices);
      this.lastMatrixKey = matrixKey;
      this.mesh.computeBoundingSphere();
    }

    // 颜色更新（每次切换色标/范围只写 instanceColor）
    const field = filter.colorField;
    const fOff = FIELD_OFFSET[field] ?? B.GRADE_MO;
    const range = colorRange || computeValueRange(view, field);
    this.currentRange = range;
    const span = Math.max(range[1] - range[0], 1e-9);
    const c = new THREE.Color();
    for (let k = 0; k < indices.length; k++) {
      const base = indices[k] * BLOCK_STRIDE;
      if (field === 'domain') {
        const d = Math.max(0, Math.round(view.data[base + B.DOMAIN]) - 1);
        c.set(DOMAIN_COLORS[d % DOMAIN_COLORS.length]);
      } else if (field === 'level') {
        c.set(view.data[base + B.LEVEL] === 0 ? '#60a5fa' : '#f59e0b');
      } else {
        const v = view.data[base + fOff];
        if (!Number.isFinite(v)) c.setRGB(0.36, 0.39, 0.43);
        else {
          const rgb = colorByValue((v - range[0]) / span);
          c.setRGB(rgb[0], rgb[1], rgb[2]);
        }
      }
      this.mesh.setColorAt(k, c);
    }
    if (this.mesh.instanceColor) this.mesh.instanceColor.needsUpdate = true;

    // 选中块体高亮框
    let selIdx = -1;
    if (selectedBlockId) selIdx = view.ids.indexOf(selectedBlockId);
    if (selIdx >= 0) {
      const b = selIdx * BLOCK_STRIDE;
      this.selectedHighlight.position.set(view.data[b + B.RX], view.data[b + B.RY], view.data[b + B.RZ]);
      this.selectedHighlight.scale.set(view.data[b + B.SX] * 1.06, view.data[b + B.SY] * 1.06, view.data[b + B.SZ] * 1.06);
      this.selectedHighlight.visible = true;
    } else {
      this.selectedHighlight.visible = false;
    }
  }

  blockIdFromInstanceId(instanceId: number): string | null {
    const idx = this.instanceToIndex[instanceId];
    if (idx === undefined || !this.view) return null;
    return this.view.ids[idx] || null;
  }

  getMesh(): THREE.InstancedMesh {
    return this.mesh;
  }

  /** 框选：返回屏幕矩形内可见块的 block_id 列表（NDC 坐标 -1..1） */
  selectInRect(minX: number, minY: number, maxX: number, maxY: number, camera: THREE.Camera): string[] {
    const out: string[] = [];
    if (!this.view) return out;
    const v = new THREE.Vector3();
    const m = new THREE.Matrix4();
    for (let k = 0; k < this.visibleCount; k++) {
      this.mesh.getMatrixAt(k, m);
      v.setFromMatrixPosition(m).project(camera);
      if (v.z >= -1 && v.z <= 1 && v.x >= minX && v.x <= maxX && v.y >= minY && v.y <= maxY) {
        const id = this.blockIdFromInstanceId(k);
        if (id) out.push(id);
      }
    }
    return out;
  }

  dispose() {
    this.group.clear();
    this.mesh.dispose();
    this.geo.dispose();
    this.mat.dispose();
    this.selectedHighlight.geometry.dispose();
    (this.selectedHighlight.material as THREE.Material).dispose();
  }
}
