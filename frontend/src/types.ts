export type WorkspaceId = 'dashboard' | 'modeling' | 'drillholes' | 'block_model' | 'resource' | 'data' | 'ai';

export interface ContextInfo {
  id: string;
  name: string;
  crs: string;
  unit: string;
  axis: string;
  render_origin: [number, number, number];
  world_bounds: number[];
  note: string;
}

export interface TreeGroup {
  id: string;
  label: string;
  label_zh: string;
  parent?: string;
}

export interface TreeObject {
  id: string;
  label: string;
  group: string;
  kind: 'drillholes' | 'mesh' | 'orebody' | 'intrusion_highlight' | 'blocks' | 'resource' | 'version' | 'placeholder';
  context: string;
  color: string;
  visible: boolean;
  opacity?: number;
  mesh?: string;
  version?: string;
  version_kind?: string;
  disabled?: boolean;
  count?: number;
  meta: Record<string, any>;
}

export interface BlockRunInfo {
  run_id: string;
  n_blocks: number;
  has_vtu: boolean;
  has_grades?: boolean;
}

export interface TreeResponse {
  project: string;
  groups: TreeGroup[];
  objects: TreeObject[];
  block_runs: BlockRunInfo[];
  block_runs_info: BlockRunInfo[];
  latest_block_run: string;
  resource_runs: string[];
  orebit_run: string | null;
  trajectory_versions: string[];
}

export interface BlockManifest {
  dataset: string;
  run_id: string;
  context: string;
  n_blocks: number;
  render_origin: number[];
  crs: string;
  unit: string;
  stride: number;
  fields: string[];
  bounds_local: number[];
  elements: string[];
  units: Record<string, string>;
  element_stats: Record<string, { n_estimated: number; min: number | null; max: number | null; mean: number | null }>;
  levels: number[];
  domains: number[];
}

export interface BlockDetail {
  found: boolean;
  dataset?: string;
  run_id?: string;
  block_id: string;
  index: number;
  size?: number[];
  world_center?: number[];
  render_center?: number[];
  volume?: number;
  level?: number;
  block_scale?: string;
  domain?: number;
  is_leaf?: boolean;
  is_active?: boolean;
  density?: number | null;
  tonnage?: number | null;
  grades?: Record<string, number | null>;
  units?: Record<string, string>;
  kriging_variance?: Record<string, number | null>;
  metal_tonnes?: Record<string, number | null>;
  crs?: string;
  context?: string;
  error?: string;
}

export interface DrillholeTrajectory {
  hole_id: string;
  collar: number[];
  total_depth: number;
  crs: string;
  points_rel: number[];
  md: number[];
  seg_lith: string[];
  seg_values: (number | null)[];
}

export interface DrillholeTrajectoriesResponse {
  context: string;
  color_by: string;
  render_origin: number[];
  crs: string;
  unit: string;
  n_holes: number;
  holes: DrillholeTrajectory[];
  lith_colors: Record<string, string>;
  lith_names: Record<string, string>;
  data_versions: string[];
}

export interface DrillholeDetail {
  error?: string;
  found: boolean;
  hole_id: string;
  context: string;
  collar: { x: number; y: number; z: number; crs: string; total_depth: number };
  n_lith_intervals: number;
  n_assay_intervals: number;
  n_survey_stations: number;
  lithology: { from: number; to: number; code: string; desc: string; color: string }[];
  lith_colors: Record<string, string>;
  lith_names: Record<string, string>;
  assay: Record<string, { from: number; to: number; value: number; unit: string; below_detection: boolean }[]>;
  assay_units: Record<string, string>;
  survey: any[];
  trajectory: { md: number; x: number; y: number; z: number }[];
  density_intervals: any[];
  qaqc: { summary: string; n_findings_total: number; hole_findings: any[] };
}

export interface AIStatus {
  provider: Record<string, any>;
  config: { provider: string; base_url: string; model: string; configured: boolean; max_tool_rounds: number };
  busy: boolean;
  pending: null | { name: string; arguments: Record<string, any>; label: string; round: number };
  history: AIHistoryItem[];
  tool_log: any[];
  tool_count: number;
  scene_directives: SceneDirective[];
  scenarios: { id: string; label: string; prompt: string }[];
}

export interface AIHistoryItem {
  kind: 'user' | 'assistant' | 'tool';
  at: string;
  plain: string;
  table: null | { headers: string[]; rows: string[][] };
  images?: string[];
  tool?: string;
  tool_args?: string;
  actions?: any[];
}

export interface SceneDirective {
  op: string;
  hole_id?: string;
  block_id?: string;
  context?: string;
  dataset?: string;
  element?: string;
  min_grade?: number | null;
  max_grade?: number | null;
  color_by?: string;
  block_ids?: string[] | null;
  tab?: string;
  axis?: string;
}

export interface ToastMsg {
  id: number;
  text: string;
  level: 'info' | 'warn' | 'error' | 'ok';
}
