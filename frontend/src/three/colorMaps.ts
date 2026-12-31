// Google Turbo 色标（Anton Mikhailov 公开查找表，33 控制点线性插值）
const TURBO_LUT: [number, number, number][] = [
  [0.18995, 0.07176, 0.23217], [0.22500, 0.16354, 0.45096], [0.25107, 0.25237, 0.63374],
  [0.26816, 0.33825, 0.78050], [0.27628, 0.42118, 0.89123], [0.27543, 0.50115, 0.96594],
  [0.25862, 0.57958, 0.99876], [0.21382, 0.65886, 0.97959], [0.15844, 0.73551, 0.92305],
  [0.11167, 0.80569, 0.84525], [0.09267, 0.86554, 0.76230], [0.12014, 0.91193, 0.68660],
  [0.19659, 0.94901, 0.59466], [0.30513, 0.97697, 0.48987], [0.42778, 0.99419, 0.38575],
  [0.54658, 0.99907, 0.29581], [0.64362, 0.98999, 0.23356], [0.72596, 0.96470, 0.20640],
  [0.80473, 0.92452, 0.20459], [0.87530, 0.87267, 0.21555], [0.93301, 0.81236, 0.22667],
  [0.97323, 0.74682, 0.22536], [0.99314, 0.67408, 0.20348], [0.99593, 0.58703, 0.16899],
  [0.98360, 0.49291, 0.12849], [0.95801, 0.39958, 0.08831], [0.92105, 0.31489, 0.05475],
  [0.87422, 0.24526, 0.03297], [0.81608, 0.18462, 0.01809], [0.74617, 0.13098, 0.00851],
  [0.66449, 0.08436, 0.00424], [0.57103, 0.04474, 0.00529], [0.47960, 0.01583, 0.01055],
];

export function turboColor(t: number): [number, number, number] {
  const x = Math.max(0, Math.min(1, t)) * (TURBO_LUT.length - 1);
  const i = Math.min(TURBO_LUT.length - 2, Math.floor(x));
  const f = x - i;
  const a = TURBO_LUT[i], b = TURBO_LUT[i + 1];
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
}

export function colorByValue(t: number, scheme: 'turbo' | 'viridis' | 'mono' = 'turbo'): [number, number, number] {
  const x = Math.max(0, Math.min(1, t));
  if (scheme === 'mono') return [0.3 + 0.7 * x, 0.55 + 0.35 * x, 0.85];
  if (scheme === 'viridis') {
    const r = Math.max(0, Math.min(1, -0.15 + 1.3 * x - 0.6 * x * x * x));
    const g = Math.max(0, Math.min(1, -0.03 + 1.15 * x - 0.55 * x * x * x + 0.3 * x * x * x * x));
    const b = Math.max(0, Math.min(1, 0.25 + 0.9 * x - 1.25 * x * x + 0.45 * x * x * x));
    return [r, g, b];
  }
  return turboColor(x);
}

export function colorSchemeCSS(scheme: 'turbo' | 'viridis' = 'turbo'): string {
  const parts: string[] = [];
  for (let i = 0; i <= 20; i++) {
    const t = i / 20;
    const [r, g, b] = colorByValue(t, scheme);
    parts.push(`rgb(${Math.round(r * 255)},${Math.round(g * 255)},${Math.round(b * 255)}) ${t * 100}%`);
  }
  // to top：数组顺序 0%→100% 严格递增，底端 t=0、顶端 t=1（图例上方标签为 max）
  return `linear-gradient(to top, ${parts.join(', ')})`;
}

export function hexToRgb01(hex: string): [number, number, number] {
  const h = hex.replace('#', '');
  const full = h.length === 3 ? h.split('').map((c) => c + c).join('') : h;
  const v = parseInt(full, 16);
  if (Number.isNaN(v)) return [0.8, 0.8, 0.8];
  return [((v >> 16) & 255) / 255, ((v >> 8) & 255) / 255, (v & 255) / 255];
}

export function niceRange(min: number | null | undefined, max: number | null | undefined, fallback: [number, number]): [number, number] {
  if (min !== null && min !== undefined && Number.isFinite(min) && max !== null && max !== undefined && Number.isFinite(max) && max > min) {
    return [min, max];
  }
  return fallback;
}

export function fmtNum(v: number | null | undefined, digits = 3): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—';
  if (v === 0) return '0';
  const a = Math.abs(v);
  if (a >= 1e6) return v.toExponential(2);
  if (a < 0.01) return v.toFixed(4);
  return Number(v.toFixed(digits)).toString();
}
