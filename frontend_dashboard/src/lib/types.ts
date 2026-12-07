export type Language = 'igbo' | 'yoruba'

export type Label = 'Normal' | 'Abuse' | 'Hate'

export type LabelId = 0 | 1 | 2

export type TriageStatus = 'pending' | 'flagged'

export type TriageBucket = 'pending' | 'flagged' | 'relabelled'

export interface TriageBucketCounts {
  total: number
  normal: number
  hate: number
  abuse: number
  normal_flagged: number
  normal_relabelled: number
  normal_other: number
  hate_flagged: number
  hate_relabelled: number
  hate_other: number
  abuse_flagged: number
  abuse_relabelled: number
  abuse_other: number
}

export interface TriageStatsData {
  pending: TriageBucketCounts
  flagged: TriageBucketCounts
  relabelled: TriageBucketCounts
}

export interface TriagePostsPage {
  items: Post[]
  total: number
  limit: number
  offset: number
}

export type XaiMethod = 'lime' | 'shap' | 'attention_rollout' | 'integrated_gradients'

export interface Post {
  id: string
  tweet: string
  label: Label
  label_id: LabelId
  language: Language
  split: string
  length: number
  predicted_label: Label
  predicted_label_id: LabelId
  probabilities: {
    normal: number
    abuse: number
    hate: number
  }
  flagged: boolean
  triage_status: TriageStatus
  /** True when a reviewer changed the saved label away from the model's first prediction. */
  relabelled: boolean
  /** Original model label before the first relabel; null when not relabelled. */
  initial_model_prediction: Label | null
  reviewer_id: number | null
  reviewed_at: string | null
  timestamp: string
}

/**
 * What an explanation request needs: a logged post, or text just typed on Classify Posts
 * (adHoc), which has no saved post id yet.
 */
export type ExplainTarget = Pick<Post, 'id' | 'tweet' | 'language' | 'label' | 'predicted_label'> & {
  adHoc?: boolean
}

export interface TokenScore {
  token: string
  score: number
}

export interface LimeExplanation {
  method: 'lime'
  scores: [string, number][]
  predicted_label: Label
  fidelity_proxy: number
  error?: string
}

export interface TokenExplanation {
  method: XaiMethod
  tokens: string[]
  scores: TokenScore[]
  predicted_label?: Label
  error?: string
}

export type Explanation = LimeExplanation | TokenExplanation

export interface ExplanationPayload {
  id: string
  label: Label
  text: string
  methods: {
    lime?: LimeExplanation | { method: string; error: string }
    shap?: TokenExplanation | { method: string; error: string }
    attention_rollout?: TokenExplanation | { method: string; error: string }
    integrated_gradients?: TokenExplanation | { method: string; error: string }
  }
  metrics: {
    lime_faithfulness_aopc_proxy?: number
    lime_sparsity?: number
    lime_stability_jaccard?: number
    shap_faithfulness_aopc_proxy?: number
    shap_sparsity?: number
    attention_rollout_faithfulness_aopc_proxy?: number
    attention_rollout_sparsity?: number
    integrated_gradients_faithfulness_aopc_proxy?: number
    integrated_gradients_sparsity?: number
    cross_method_agreement_mean?: number
    agreement_lime_vs_shap?: number
    agreement_lime_vs_attention_rollout?: number
    agreement_lime_vs_integrated_gradients?: number
    agreement_shap_vs_attention_rollout?: number
    agreement_shap_vs_integrated_gradients?: number
    agreement_attention_rollout_vs_integrated_gradients?: number
  }
}

export interface PerClassMetrics {
  precision: number
  recall: number
  f1: number
  support: number
}

export interface ModelMetrics {
  accuracy: number
  macro_precision: number
  macro_recall: number
  macro_f1: number
  weighted_precision: number
  weighted_recall: number
  weighted_f1: number
  mcc: number
  support: number
  per_class: Record<Label, PerClassMetrics>
  confusion_matrix: number[][]
  classification_report: Record<string, unknown>
  roc_auc_ovr?: number | null
}

export interface DriftDataPoint {
  date: string
  normal_avg_confidence: number
  abuse_avg_confidence: number
  hate_avg_confidence: number
}

export interface VolumeDataPoint {
  hour: string
  normal_count: number
  abuse_count: number
  hate_count: number
  total: number
}

export interface BatchResult {
  id: string
  tweet: string
  predicted_label: Label
  probabilities: {
    normal: number
    abuse: number
    hate: number
  }
}

export interface User {
  id: number
  email: string
  name: string
  org_name: string
  organization_id: number
  home_organization_id: number
  is_platform_admin: boolean
  must_change_password: boolean
  can_manage_api_keys: boolean
  can_invite_users: boolean
}

export interface OrganizationInfo {
  id: number
  name: string
  created_at: string
}

export type ModelSetName = 'original' | 'merged'

export interface ModelSetOption {
  id: ModelSetName
  configured: boolean
  /** Routing key (igbo, yoruba, joint) → Hub ID or checkpoint path. */
  models: Record<string, string>
}

export interface ModelSetStatus {
  /** null when HF_MODEL_SET is unset and nothing has been chosen in Settings. */
  active: ModelSetName | null
  env_default: ModelSetName | null
  saved: string | null
  loading: ModelSetName | null
  error: string | null
  options: ModelSetOption[]
}

export interface InviteInfo {
  id: number
  email: string
  created_at: string
}

export interface MemberInfo {
  id: number
  email: string
  name: string
  created_at: string
  is_platform_admin: boolean
  is_you: boolean
  /** False for yourself and for platform admins, who are set in the backend .env. */
  removable: boolean
}

export interface InviteCreatedResponse {
  invite: InviteInfo
  temporary_password: string
}

export interface LoginResponse {
  token: string
  user: User
}

export interface OverviewStats {
  language: Language
  total: number
  normal: number
  abuse: number
  hate: number
}

export interface ApiKeyInfo {
  id: number
  name: string
  prefix: string
  created_at: string
  last_used_at: string | null
  revoked_at: string | null
}

export interface ApiKeyCreatedResponse {
  key: ApiKeyInfo
  api_key: string
}

export interface AlertItem {
  id: string
  type: 'hate_threshold' | 'volume_spike' | 'model_drift'
  message: string
  severity: 'low' | 'medium' | 'high'
  timestamp: string
  read: boolean
  post_id?: string
}

export type CulturalCategory =
  | 'ethnic_slur'
  | 'religious_slur'
  | 'group_reference'
  | 'personal_insult'
  | 'context_dependent'
  | 'proverb_or_idiom'
  | 'political_reference'

export type HarmPotential =
  | 'usually_hateful'
  | 'usually_abusive'
  | 'context_dependent'
  | 'usually_neutral'

/**
 * reviewed: checked by a native speaker or taken from a named source.
 * needs_review: shown like a reviewed note, but marked as not yet reviewed by a native speaker.
 * suggested: a user's suggestion, held until a platform administrator accepts it.
 */
export type CulturalReviewStatus = 'reviewed' | 'needs_review' | 'suggested'
/** Statuses of the notes every user sees and that are matched against posts. */
export type CulturalShownStatus = 'reviewed' | 'needs_review'

/** One note in the cultural context lexicon. */
export interface CulturalTerm {
  id: number
  language: Language
  /** Canonical spelling, with tone marks where the source gives them. */
  term: string
  /** Other spellings seen in posts. */
  variants: string[]
  /** Comparison key: lower-case, no tone marks or under-dots. */
  match_key: string
  category: CulturalCategory
  literal_meaning: string
  usage_note: string
  target_group: string | null
  harm_potential: HarmPotential
  source: string
  review_status: CulturalReviewStatus
  reviewed_by: string | null
  /** User id of the person who suggested the note; platform administrators only. */
  suggested_by: number | null
  created_at: string
  updated_at: string
}

/** A lexicon note found in a post. Offsets count Unicode code points; end is exclusive. */
export interface CulturalMatch {
  term_id: number
  term: string
  variants: string[]
  matched_text: string
  start: number
  end: number
  category: CulturalCategory
  literal_meaning: string
  usage_note: string
  target_group: string | null
  harm_potential: HarmPotential
  source: string
  /** needs_review: no native speaker has confirmed the note yet; say so wherever it is shown. */
  review_status: CulturalShownStatus
  reviewed_by: string | null
}

export interface CulturalTermInput {
  language: Language
  term: string
  variants: string[]
  category: CulturalCategory
  literal_meaning: string
  usage_note: string
  /** No longer set from the dashboard: the meaning states who a term refers to. */
  target_group?: string | null
  harm_potential: HarmPotential
  source: string
  /** Platform administrators only. Leave out to keep a suggestion held while editing it. */
  review_status?: CulturalShownStatus
  reviewed_by?: string | null
}
