import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';

const loader = new GLTFLoader();
const gltfCache = new Map<string, Promise<THREE.Group>>();

export class MeshLayer {
  group = new THREE.Group();
  objectId: string;
  meta: Record<string, any> = {};
  private loadedKey = '';
  private disposables: { geo: THREE.BufferGeometry; mat: THREE.Material }[] = [];
  private readyFlag = false;

  constructor(objectId: string) {
    this.objectId = objectId;
    this.group.name = `mesh:${objectId}`;
  }

  get ready() { return this.readyFlag; }

  async load(objectId: string, color: string, opacity: number) {
    const key = `${objectId}|${color}|${opacity.toFixed(2)}`;
    if (this.loadedKey === key && this.readyFlag) return;
    this.loadedKey = key;
    this.clearContent();
    try {
      const url = `/api/v1/mesh/${encodeURIComponent(objectId)}.glb?color=${encodeURIComponent(color)}&opacity=${encodeURIComponent(String(opacity))}`;
      let p = gltfCache.get(objectId);
      if (!p) {
        p = loader.loadAsync(url).then((g) => g.scene);
        gltfCache.set(objectId, p);
      }
      const base = await p;
      // 同 key 已被替换则丢弃
      if (this.loadedKey !== key) return;
      const clone = base.clone(true);
      clone.traverse((node: any) => {
        if (node.isMesh) {
          const m = node.material.clone();
          m.color = new THREE.Color(color);
          m.transparent = opacity < 0.999;
          m.opacity = opacity;
          m.depthWrite = opacity >= 0.98;
          m.side = THREE.DoubleSide;
          m.roughness = 0.78;
          m.metalness = 0.04;
          node.material = m;
          node.castShadow = false;
          node.receiveShadow = false;
          node.userData.objectId = objectId;
          this.disposables.push({ geo: node.geometry, mat: m });
        }
      });
      this.group.add(clone);
      this.readyFlag = true;
    } catch (e) {
      console.error(`GLB 加载失败 ${objectId}:`, e);
      this.readyFlag = false;
    }
  }

  setVisual(color: string, opacity: number) {
    this.group.traverse((node: any) => {
      if (node.isMesh && node.material) {
        const m = node.material as THREE.MeshStandardMaterial;
        m.color.set(color);
        m.opacity = opacity;
        m.transparent = opacity < 0.999;
        m.depthWrite = opacity >= 0.98;
        m.needsUpdate = true;
      }
    });
  }

  private clearContent() {
    this.group.clear();
    for (const d of this.disposables) d.mat.dispose();
    this.disposables = [];
    this.readyFlag = false;
  }

  dispose() {
    this.clearContent();
  }
}
