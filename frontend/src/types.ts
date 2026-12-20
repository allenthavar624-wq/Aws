export interface ApplianceCatalogItem {
  appliance_id: string;
  name: string;
  icon: string;
  default_wattage: number;
  default_quantity: number;
  default_daily_hours: number;
  default_days_per_month: number;
  category: string;
  variable_duty_cycle: boolean;
  description: string;
}

export interface HouseholdApplianceConfig {
  appliance_id: string;
  name: string;
  wattage: number;
  quantity: number;
  daily_hours: number;
  days_per_month: number;
  updated_at?: string | null;
}

export interface ComputedApplianceRow extends HouseholdApplianceConfig {
  icon: string;
  category: string;
  variable_duty_cycle: boolean;
  effective_days: number;
  daily_kwh: number;
  estimated_kwh: number;
  share_pct: number;
}

export interface ApplianceMeterComparison {
  meter_projected_kwh: number;
  appliance_estimated_kwh: number;
  difference_kwh: number;
  status: 'estimates_exceed_meter' | 'potentially_unexplained' | 'aligned';
  explanation: string;
}

export interface ApplianceProfileSummary {
  configured_count: number;
  billing_cycle_days: number;
  total_daily_kwh: number;
  total_estimated_kwh: number;
  highest_consumer: {
    appliance_id: string;
    name: string;
    estimated_kwh: number;
    share_pct: number;
  } | null;
  appliances: ComputedApplianceRow[];
  meter_comparison: ApplianceMeterComparison | null;
}

export interface HouseholdAppliancesResponse {
  household_id: string;
  billing_cycle_days: number;
  appliances: HouseholdApplianceConfig[];
  appliance_profile: ApplianceProfileSummary;
}

export interface TariffConfig {
  id: string;
  name: string;
  city: string;
  fixed_charge_per_kw: number;
  duty_pct: number;
  surcharge_pct: number;
  subsidy_rule: {
    type: string;
    limit_units: number;
    label: string;
  };
  slabs: Array<{ up_to: number | null; rate: number }>;
}

export interface SampleBill {
  id: string;
  title: string;
  subtitle: string;
  discom: string;
  tariff_id: string;
  household_mode: string;
  sanctioned_kw: number;
  last_bill_closing_reading: number;
  last_month_units: number;
  billing_cycle_days: number;
  suggested_days_elapsed: number;
  suggested_current_reading: number;
  away_days: number;
  flat_rate_override?: number;
  budget_cap_units?: number;
  default_answers: {
    heater_hours_per_night: number;
    heater_watts: number;
    geyser_extra_mins: number;
    kettle_or_iron_uses_per_day: number;
    ac_switched_off: boolean;
  };
  roommates?: Array<{ name: string; heater_hours: number; heater_watts?: number }>;
}

export interface BillCalculation {
  tariff_id: string;
  tariff_name: string;
  units: number;
  energy_charge_inr: number;
  fixed_charge_inr: number;
  wheeling_charge_inr?: number;
  fac_charge_inr?: number;
  electricity_duty_inr?: number;
  tose_inr?: number;
  surcharge_inr?: number;
  duty_and_surcharge_inr: number;
  gross_before_duty_inr?: number;
  subsidy_saved_inr: number;
  total_inr: number;
  effective_rate: number;
  cliff_limit_units: number;
  cliff_label: string;
  cliff_jump_penalty_inr: number;
  billing_cycle_days?: number;
  connection_phase?: number | null;
  fac_per_unit?: number | null;
  fac_status?: 'not_applicable' | 'unavailable' | 'applied';
  variable_charges_unavailable?: string[];
  is_estimate?: boolean;
  tariff_order_ref?: string | null;
  consumer_category?: string | null;
  tariff_notes?: string[];
  slab_lines: Array<{ range: string; units: number; rate: number; charge_inr: number }>;
}

export interface AnalyzeResponse {
  household_id: string;
  units_used_so_far: number;
  persistence_status?: 'saved' | 'deduplicated' | 'error';
  persistence_warning?: string | null;
  history_record_key?: string | null;
  appliance_profile?: ApplianceProfileSummary | null;
  weather: {
    source: string;
    city: string;
    observed_avg_min_c?: number | null;
    avg_night_min_c: number | null;
    cold_wave_alert: boolean;
    days: Array<{
      date: string;
      min_temp_c: number;
      max_temp_c: number;
      multiplier: number;
      severity: string;
    }>;
  };
  projection: {
    days_elapsed: number;
    cycle_days: number;
    actual_daily_kwh: number;
    baseline_daily_kwh: number;
    extra_winter_daily_kwh: number;
    pace_increase_pct: number;
    cliff_limit_units: number;
    cliff_day_projected: number | null;
    cliff_day_optimized: number | null;
    baseline_bill: BillCalculation;
    projected_bill: BillCalculation;
    optimized_bill: BillCalculation;
    potential_savings_inr: number;
    whatif?: {
      heater_watts: number;
      heater_kw: number;
      heater_reduction_hours_day: number;
      heater_reduction_kwh_day: number;
      geyser_reduction_kwh_day: number;
      base_load_daily_kwh: number;
    };
    series: Array<{
      day: number;
      label: string;
      baseline_kwh: number;
      actual_kwh: number | null;
      predicted_kwh: number | null;
      optimized_predicted_kwh: number | null;
      projected_kwh: number;
      optimized_kwh: number;
      cliff_kwh: number;
      point_type: 'actual_start' | 'elapsed_unmeasured' | 'transition' | 'predicted';
      is_measured: boolean;
    }>;
  };
}

export interface DetectiveResponse {
  answer?: string;
  mode?: 'bedrock_agent' | 'deterministic_fallback';
  tools_used?: string[];
  model_id?: string | null;
  fallback_used?: boolean;
  fallback_reason?: string | null;
  strands_mode: string;
  reconciliation: {
    extra_daily_kwh: number;
    explained_daily_kwh: number;
    unexplained_daily_kwh: number;
    phantom_load_warning: string | null;
    culprit_breakdown: Array<{ appliance: string; kwh_day: number; share_pct: number }>;
  } | null;
  saving_plan: {
    excess_units_over_cliff: number;
    daily_kwh_to_cut: number;
    heater_minutes_to_cut_per_day: number;
    projected_bill_inr: number;
    safe_target_bill_inr: number;
    potential_rupee_saving: number;
  } | null;
  coach_summary: string;
  appliance_profile?: ApplianceProfileSummary | null;
  flatmate_split: {
    total_projected_bill_inr: number;
    shared_units_kwh?: number;
    individual_units_kwh?: number;
    baseline_shared_inr: number;
    heater_spike_pool_inr: number;
    cycle_days?: number;
    allocation_method?: string;
    members: Array<{
      name: string;
      heater_hours: number;
      heater_watts?: number;
      individual_kwh?: number;
      base_share_inr: number;
      heater_spike_share_inr: number;
      fair_total_inr: number;
      naive_equal_inr: number;
      difference_inr: number;
    }>;
  } | null;
}

export interface AwsLogEntry {
  timestamp: string;
  service: string;
  operation: string;
  detail: string;
  mode: string;
}

export interface MeterHistoryItem {
  record_key: string;
  timestamp: string;
  household_id: string;
  meter_reading: number;
  previous_meter_reading?: number | null;
  last_bill_closing_reading?: number | null;
  units_consumed: number;
  units_since_closing?: number | null;
  billing_cycle_days?: number | null;
  days_elapsed?: number | null;
  tariff_id?: string | null;
  projected_units?: number | null;
  projected_bill_inr?: number | null;
  analysis_record_key?: string | null;
}

export interface MeterHistoryResponse {
  household_id: string;
  order: 'chronological' | 'newest_first';
  count: number;
  items: MeterHistoryItem[];
  next_token: string | null;
  has_more: boolean;
}

export interface AuthUserInfo {
  sub: string;
  email: string | null;
  username: string | null;
  roles: string[];
}

export interface AuthConfigResponse {
  provider: 'cognito' | 'local_dev' | 'unconfigured';
  live_mode: boolean;
  local_auth_enabled: boolean;
  cognito_configured: boolean;
  cognito: {
    region: string;
    user_pool_id: string | null;
    client_id: string | null;
    domain: string | null;
  } | null;
  warning: string | null;
}

export interface AuthSession {
  accessToken: string;
  refreshToken: string | null;
  expiresAt: number; // Unix epoch seconds
  provider: 'cognito' | 'local_dev';
  user: AuthUserInfo;
}

export interface HouseholdSummary {
  household_id: string;
  role: string;
  created_at?: string | null;
  tariff_id?: string | null;
  household_mode?: string | null;
  sanctioned_kw?: number | null;
  last_bill_closing_reading?: number | null;
  last_month_units?: number | null;
  billing_cycle_days?: number | null;
  latest_reading?: number | null;
  projected_bill_inr?: number | null;
}

export interface BillDocumentMeta {
  doc_id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  uploaded_at?: string | null;
}
