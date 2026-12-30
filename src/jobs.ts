/**
 * Job search client — paid feature.
 *
 * /job-search is gated server-side: sign-in required, free plan is
 * metered daily, paid plan unlimited. Match tiers and success rates
 * arrive pre-computed from the server.
 */

import type { AuthUser } from './auth';

export type MatchTier = 'strong' | 'partial' | 'lower';
export type SuccessRate = 'high' | 'medium' | 'low';

export interface JobSuccess {
  rate: SuccessRate | null;
  factors: string[];
}

export interface JobPosting {
  id: string;
  source: string;
  title: string;
  company: string;
  location: string;
  salaryRange: string | null;
  url: string;
  postedAt: string;
  applicantsCount: number | null;
  description: string;
  matchScore: number | null;
  tier: MatchTier | null;
  success: JobSuccess;
}

export interface UsageInfo {
  used: number;
  limit: number | null; // null = unlimited (paid)
  resetsAt: number;
}

export interface JobSearchResponse {
  jobs: JobPosting[];
  plan: 'free' | 'paid';
  usage: UsageInfo;
  catalogUpdatedAt: number | null;
}

export class UsageLimitError extends Error {
  usage: UsageInfo;
  constructor(message: string, usage: UsageInfo) {
    super(message);
    this.usage = usage;
  }
}

async function post<T>(path: string, body: Record<string, unknown>): Promise<T> {
  const res = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = (await res.json().catch(() => null)) as
    | (T & { message?: string; usage?: UsageInfo })
    | null;
  if (!res.ok) {
    if (res.status === 429 && data?.usage) {
      throw new UsageLimitError(data.message || 'Daily limit reached', data.usage);
    }
    throw new Error(data?.message || `Request failed (HTTP ${res.status})`);
  }
  if (!data) throw new Error('Empty response from server');
  return data;
}

export function searchJobs(
  token: string,
  query: string,
  location: string,
  resume: string,
): Promise<JobSearchResponse> {
  return post<JobSearchResponse>('/job-search', { token, query, location, resume });
}

export interface PromoRedeemResponse {
  user: AuthUser;
  message: string;
}

export function redeemPromo(token: string, code: string): Promise<PromoRedeemResponse> {
  return post<PromoRedeemResponse>('/promo-redeem', { token, code });
}

export function createBillingCheckout(
  token: string,
  successUrl: string,
  cancelUrl: string,
): Promise<{ url: string }> {
  return post<{ url: string }>('/billing-checkout', { token, successUrl, cancelUrl });
}

// ─── Catalog detail & bookmarks ───

export function fetchJobDetail(token: string, jobId: string): Promise<{ job: JobPosting; saved: boolean }> {
  return post<{ job: JobPosting; saved: boolean }>('/job-detail', { token, jobId });
}

export function setJobSaved(token: string, jobId: string, save: boolean): Promise<{ saved: string[] }> {
  return post<{ saved: string[] }>('/job-save', { token, jobId, save });
}

export function fetchSavedJobs(token: string): Promise<{ jobs: JobPosting[] }> {
  return post<{ jobs: JobPosting[] }>('/jobs-saved', { token });
}
