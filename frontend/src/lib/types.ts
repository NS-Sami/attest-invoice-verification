/** Mirrors the backend's response schemas. */

export type Role = "admin" | "reviewer" | "viewer";
export type DocStatus =
  | "uploaded"
  | "processing"
  | "needs_review"
  | "approved"
  | "failed";
export type DocType = "invoice" | "receipt" | "purchase_order" | "unknown";
export type DataType = "string" | "number" | "date" | "currency";
export type FieldGroup = "vendor" | "invoice_details" | "amounts";
export type Severity = "error" | "warning";

/** The four states of the verification margin. */
export type MarginState = "verified" | "queried" | "violated" | "corrected" | "none";

export interface User {
  id: string;
  email: string;
  role: Role;
  is_active: boolean;
  org_id: string;
  created_at: string;
}

export interface Organization {
  id: string;
  name: string;
  created_at: string;
}

export interface TokenPair {
  user: User;
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface BBox {
  page: number;
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface ValidationError {
  field_name: string;
  message: string;
  severity: Severity;
  rule: string;
}

export interface Field {
  id: string;
  field_name: string;
  label: string;
  group: FieldGroup;
  value: string | null;
  display_value: string;
  data_type: DataType;
  confidence: number;
  needs_review: boolean;
  grounded: boolean;
  was_corrected: boolean;
  source_snippet: string | null;
  bbox: BBox | null;
  validation_errors: ValidationError[];
  corrected_value: string | null;
  corrected_at: string | null;
  confidence_reasons: string[];
}

export interface LineItem {
  id: string;
  row_index: number;
  description: string | null;
  quantity: string | null;
  unit_price: string | null;
  amount: string | null;
  display_amount: string;
  confidence: number;
  needs_review: boolean;
  grounded: boolean;
  was_corrected: boolean;
  added_by_reviewer: boolean;
  bbox: BBox | null;
  validation_errors: ValidationError[];
}

export interface Reconciliation {
  line_items_sum: string | null;
  subtotal: string | null;
  tax_amount: string | null;
  discount_amount: string | null;
  shipping_amount: string | null;
  total_amount: string | null;
  expected_total: string | null;
  difference: string | null;
  balances: boolean;
  basis: "line_items" | "subtotal" | "none";
  checkable: boolean;
  currency: string | null;
}

export interface Flag {
  code: string;
  severity: Severity;
  message: string;
  related_document_id: string | null;
  dismissed_at: string | null;
  dismissed_by: string | null;
}

export interface Vendor {
  id: string;
  name: string;
  normalized_name: string;
  address: string | null;
  document_count: number;
  first_seen: string;
  last_seen: string;
}

export interface DocumentSummary {
  id: string;
  filename: string;
  doc_type: DocType;
  status: DocStatus;
  vendor_name: string | null;
  invoice_number: string | null;
  issue_date: string | null;
  total_amount: string | null;
  display_total: string;
  currency: string | null;
  fields_needing_review: number;
  is_duplicate: boolean;
  flag_count: number;
  failure_reason: string | null;
  page_count: number;
  created_at: string;
  approved_at: string | null;
}

export interface DocumentMeta {
  id: string;
  filename: string;
  mime_type: string;
  doc_type: DocType;
  status: DocStatus;
  failure_reason: string | null;
  page_count: number;
  file_size: number;
  is_duplicate_of: string | null;
  processing_ms: number | null;
  stage_timings: Record<string, number> | null;
  created_at: string;
  processed_at: string | null;
  approved_at: string | null;
  approved_by_email: string | null;
  uploaded_by_email: string | null;
}

export interface DocumentDetail {
  document: DocumentMeta;
  fields: Field[];
  line_items: LineItem[];
  vendor: Vendor | null;
  reconciliation: Reconciliation;
  flags: Flag[];
  page_images: string[];
  fields_needing_review: number;
  can_approve: boolean;
  approve_blocked_reason: string | null;
}

export interface UploadJob {
  document_id: string;
  filename: string;
  status: "uploaded" | "duplicate" | "rejected";
  detail: string | null;
}

export interface AuditEntry {
  id: string;
  action: string;
  target: string;
  actor_email: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  created_at: string;
}

export interface DashboardStats {
  processed: number;
  awaiting_review: number;
  passed_without_correction: number;
  passed_without_correction_rate: number;
  hours_saved: number;
  failed: number;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface FieldPatchResponse {
  field: Field;
  reconciliation: Reconciliation;
  fields_needing_review: number;
  can_approve: boolean;
  affected_fields: Field[];
  line_items: LineItem[];
}

export interface LineItemResponse {
  line_item: LineItem | null;
  line_items: LineItem[];
  reconciliation: Reconciliation;
  fields: Field[];
  fields_needing_review: number;
  can_approve: boolean;
}

/** RFC 7807 problem+json — what every API error looks like. */
export interface Problem {
  type: string;
  title: string;
  status: number;
  detail: string;
  errors: Record<string, string[]>;
  instance?: string;
}
