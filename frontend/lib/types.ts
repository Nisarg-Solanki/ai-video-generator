export type JobStatus = "pending" | "processing" | "completed" | "failed" | "cancelled";
export type ProjectStatus = "draft" | "scripting" | "ready" | "rendering" | "completed" | "failed";
export type AspectRatio = "9:16" | "16:9" | "1:1";

export interface StageLogEntry {
  ts: string;
  stage: string;
  status: string;
  message: string;
}

export interface Job {
  id: string;
  project_id: string;
  scene_id: string | null;
  job_type: string;
  label: string;
  status: JobStatus;
  stage: string;
  progress: number;
  message: string;
  error: string | null;
  attempts: number;
  max_attempts: number;
  cancel_requested: boolean;
  stage_log: StageLogEntry[];
  result: Record<string, unknown>;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  updated_at: string;
}

export interface MediaAsset {
  id: string;
  provider: string;
  provider_id: string;
  media_type: "image" | "video";
  url: string | null;
  thumbnail_url: string | null;
  width: number;
  height: number;
  duration: number | null;
  file_size: number;
  author: string;
  license: string;
  license_url: string;
  attribution: string;
  source_page_url: string;
  query: string;
  relevance: number;
  created_at: string;
}

export interface AudioAsset {
  id: string;
  url: string | null;
  duration: number;
  voice_id: string;
  speech_rate: number;
  provider: string;
  segments: { text: string; start: number; end: number }[];
}

export interface CaptionCue {
  start: number;
  end: number;
  text: string;
  words: { text: string; start: number; end: number }[];
}

export interface Scene {
  id: string;
  project_id: string;
  index: number;
  number: number;
  role: "hook" | "body" | "conclusion";
  title: string;
  narration: string;
  visual_description: string;
  keywords: string[];
  media_type: "image" | "video";
  text_overlay: string;
  transition: string;
  transition_duration: number;
  motion: string;
  estimated_duration: number;
  duration_override: number | null;
  clip_duration: number | null;
  planner: string;
  status: string;
  error: string | null;
  media_needs_review: boolean;
  media_note: string | null;
  media: MediaAsset | null;
  audio: AudioAsset | null;
  caption_cues: CaptionCue[];
  /** Animated mode: who is on screen doing what, where, mood, effects and camera */
  animation: Direction | null;
  clip_url: string | null;
  updated_at: string;
}

export type VideoMode = "traditional" | "animated";

export interface Direction {
  characters: { id: string; action: string }[];
  place: string;
  time: string;
  mood: string;
  effects: string[];
  camera: string;
  shot: string;
  source?: "llm" | "heuristic" | "manual";
}

export interface AnimationSettings {
  art_style: string;
  intensity: string;
}

export interface ArtAsset {
  id: string;
  kind: "character" | "place";
  key: string;
  name: string;
  look: string;
  status: "pending" | "ready" | "failed";
  source: "generated" | "upload";
  error: string | null;
  seed: number;
  width: number;
  height: number;
  image_url: string | null;
  cutout_url: string | null;
  cutout_method: string | null;
  seconds: number | null;
  prompt: string;
  updated_at: string;
}

export interface AnimationOptions {
  art_styles: { id: string; label: string; description: string }[];
  actions: { id: string; label: string }[];
  effects: { id: string; label: string }[];
  cameras: { id: string; label: string }[];
  shots: { id: string; label: string }[];
  moods: { id: string; label: string }[];
  times: { id: string; label: string }[];
  intensities: { id: string; label: string }[];
  default_art_style: string;
  default_intensity: string;
}

export interface TimelineEntry {
  kind: "intro" | "scene" | "outro";
  scene_id: string | null;
  scene_number: number | null;
  index: number;
  start: number;
  duration: number;
  end: number;
  transition_in: string;
  transition_duration: number;
  narration_offset: number;
  narration_duration: number;
}

export interface Render {
  id: string;
  project_id: string;
  url: string | null;
  download_url: string;
  srt_url: string | null;
  credits_url: string | null;
  thumbnail_url: string | null;
  duration: number;
  width: number;
  height: number;
  fps: number;
  file_size: number;
  has_audio: boolean;
  has_subtitles: boolean;
  timeline: TimelineEntry[];
  render_seconds: number;
  created_at: string;
  exists: boolean;
}

export interface CaptionStyle {
  mode: "phrase" | "word";
  position: "bottom" | "center" | "top";
  font: string;
  size: number;
  color: string;
  highlight: string;
  box: boolean | null;
  uppercase: boolean | null;
}

export interface ProjectSummary {
  id: string;
  title: string;
  topic: string;
  status: ProjectStatus;
  error: string | null;
  aspect_ratio: AspectRatio;
  duration_target: number;
  style: string;
  language: string;
  scene_count: number;
  thumbnail_url: string | null;
  video_mode: VideoMode;
  latest_render: Render | null;
  job: Job | null;
  created_at: string;
  updated_at: string;
}

export interface VideoScript {
  title: string;
  hook: string;
  sections: { heading: string; narration: string }[];
  conclusion: string;
  call_to_action: string;
  words?: number;
  target_words?: number;
  words_per_second?: number;
}

export interface Project extends ProjectSummary {
  description: string;
  reference_text: string;
  input_mode: "topic" | "script";
  user_script: string;
  voice_id: string;
  speech_rate: number;
  auto_fit_duration: boolean;
  auto_render: boolean;
  music_track: string | null;
  music_volume: number;
  captions_enabled: boolean;
  caption_style: Partial<CaptionStyle>;
  render_settings: { resolution?: number; fps?: number; fit_tempo?: number; extra_hold?: number };
  include_intro: boolean;
  include_outro: boolean;
  call_to_action: string;
  script: Partial<VideoScript>;
  warnings: string[];
  /** last user edit (not job progress) */
  edited_at: string | null;
  /** the latest render predates an edit */
  render_stale: boolean;
  animation: AnimationSettings;
  /** Animated mode: characters and places drawn for this video */
  art: ArtAsset[];
  scenes: Scene[];
  renders: Render[];
  jobs: Job[];
}

export interface Voice {
  id: string;
  name: string;
  language: string;
  language_name: string;
  provider: string;
  quality: string;
  gender: string;
  installed: boolean;
}

export interface MusicTrack {
  id: string;
  title: string;
  mood: string;
  license: string;
  author: string;
  duration: number;
  url: string | null;
}

export interface Options {
  styles: { id: string; label: string; description: string; palette: Record<string, string>; transition: string }[];
  aspect_ratios: { id: AspectRatio; label: string }[];
  durations: { id: number; label: string }[];
  transitions: { id: string; label: string }[];
  motions: { id: string; label: string }[];
  languages: { id: string; label: string }[];
  voices: Voice[];
  music: MusicTrack[];
  caption_defaults: CaptionStyle;
  resolutions: number[];
  default_voice: string;
  animation: AnimationOptions;
}

export interface HealthItem {
  ok: boolean;
  message: string;
  details?: Record<string, unknown>;
}

export interface Health {
  llm: HealthItem & { provider: string; model: string };
  tts: HealthItem & { voices: number };
  media: Record<string, { ok: boolean; enabled: boolean; configured: boolean; requires_key: boolean; message: string }>;
  media_ready: boolean;
  renderer: HealthItem;
  subtitles: HealthItem;
  worker: HealthItem & { count: number };
  disk: { free_gb: number; ok: boolean };
  animation: { ok: boolean; message: string; image: HealthItem; depth: HealthItem; cutout: HealthItem };
}

export interface MediaCandidate {
  provider: string;
  provider_id: string;
  media_type: "image" | "video";
  download_url: string;
  preview_url: string;
  page_url: string;
  title: string;
  tags: string[];
  width: number;
  height: number;
  duration: number | null;
  file_size: number;
  author: string;
  license: string;
  license_url: string;
  attribution: string;
  query: string;
  score: number;
  extra: Record<string, unknown>;
}

export interface Timeline {
  total: number;
  target: number;
  items: TimelineEntry[];
}

export type SettingsValues = Record<string, string | number | boolean | Record<string, string>>;
