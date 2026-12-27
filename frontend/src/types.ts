export interface UserInfo {
  id: number
  username: string
  full_name: string
  role: string
}

export interface DashboardMetrics {
  total_claims: number
  pending_claims: number
  processing_claims: number
  ready_for_review: number
  flagged_claims: number
  completed_claims: number
  failed_claims: number
  average_processing_time_ms: number | null
  average_turnaround_seconds: number | null
  total_billed_inr: number
  total_payable_inr: number
  decision_breakdown: Record<string, number>
  claim_type_breakdown: Record<string, number>
  fraud_flag_breakdown: Record<string, number>
  soap_sync_breakdown: Record<string, number>
  policy_version_breakdown: Record<string, number>
  data_residency_region: string
}

export interface ClaimSummary {
  id: number
  claim_id: string
  policy_number: string | null
  source: string
  status: 'queued' | 'processing' | 'ready' | 'failed'
  progress_pct: number
  progress_stage: string | null
  error_message: string | null
  patient_name: string | null
  hospital_name: string | null
  network: boolean | null
  admission_date: string | null
  discharge_date: string | null
  diagnosis: string | null
  total_billed: number | null
  payable_amount: number | null
  auto_payable_amount: number | null
  decision: 'approve' | 'partial' | 'reject' | 'query' | null
  auto_decision: string | null
  claim_type: 'inpatient' | 'daycare' | null
  policy_version: string | null
  policy_plan: string | null
  fraud_flags: string[]
  officer_reviewed: boolean
  officer_overridden: boolean
  soap_sync_status: string
  soap_reference_number: string | null
  processing_duration_ms: number | null
  created_at: string | null
  updated_at: string | null
}

export interface OcrBlock {
  text: string
  bbox: [number, number, number, number]
  confidence: number
}

export interface DocumentPageInfo {
  id: number
  page_number: number
  category: string
  classification_confidence: number
  image_url: string
  image_width: number | null
  image_height: number | null
  ocr_engine: string | null
  ocr_text: string | null
  ocr_blocks: OcrBlock[]
}

export interface DocumentInfo {
  id: number
  filename: string
  content_type: string
  file_size_bytes: number
  sha256_hash: string
  page_count: number
  primary_category: string | null
  file_url: string
  pages: DocumentPageInfo[]
}

export interface ExtractedFieldInfo {
  id: number
  field_name: string
  field_value: string | null
  confidence: number
  source_document_id: number | null
  source_page_number: number | null
  source_text: string | null
  bbox: [number, number, number, number] | null
  edited_by_officer: boolean
}

export interface DeductionInfo {
  id: number
  step_order: number
  rule_id: string
  clause_ref: string
  category: string
  line_item_name: string | null
  original_amount: number
  deduction_amount: number
  remaining_amount: number
  reason: string
  policy_document: string | null
  policy_page: number | null
}

export interface FraudSignalInfo {
  id: number
  flag_type: string
  severity: string
  summary: string
  explanation: string
  evidence: Record<string, any> | null
  resolved: boolean
}

export interface OfficerActionInfo {
  id: number
  actor: string
  actor_role: string
  action_type: string
  previous_value: Record<string, any> | null
  new_value: Record<string, any> | null
  reason: string
  created_at: string | null
}

export interface SoapLogInfo {
  id: number
  operation: string
  request_id: string | null
  status: string
  fault_code: string | null
  reference_number: string | null
  duration_ms: number | null
  attempt: number
  error_message: string | null
  created_at: string | null
}

export interface ClaimDetail extends ClaimSummary {
  patient_age: number | null
  patient_sex: string | null
  bill_number: string | null
  procedure: string | null
  room_type: string | null
  room_rate_per_day: number | null
  stay_days: number | null
  printed_total: number | null
  is_accident: boolean
  is_daycare_phrase: boolean
  number_of_eyes: number
  policy_member_name: string | null
  policy_age: number | null
  policy_dob: string | null
  policy_gender: string | null
  policy_sum_insured: number | null
  first_policy_start_date: string | null
  decision_reason: string | null
  policy_clauses: string[]
  rule_snapshot: Record<string, any> | null
  reviewed_by: string | null
  reviewed_at: string | null
  override_reason: string | null
  soap_request_id: string | null
  soap_sync_error: string | null
  soap_synced_at: string | null
  stage_latencies_ms: Record<string, number> | null
  line_items: Array<{
    name: string
    amount: number
    amount_str?: string
    is_adjustment?: boolean
    source_document_id?: number
    source_page_number?: number
    bbox?: [number, number, number, number]
  }>
  documents: DocumentInfo[]
  extracted_fields: ExtractedFieldInfo[]
  deductions: DeductionInfo[]
  fraud_signals: FraudSignalInfo[]
  officer_actions: OfficerActionInfo[]
  soap_logs: SoapLogInfo[]
}
