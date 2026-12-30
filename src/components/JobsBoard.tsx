import { FormEvent, useCallback, useEffect, useState } from 'react';
import { AuthSession } from '../auth';
import { useT } from '../i18n';
import {
  JobPosting,
  UsageInfo,
  UsageLimitError,
  fetchJobDetail,
  fetchSavedJobs,
  searchJobs,
  setJobSaved,
} from '../jobs';
import styles from './JobsBoard.module.css';

interface JobsBoardProps {
  auth: AuthSession | null;
  resume: string;
  onTailor: (job: JobPosting) => void;
  onSignInRequest: () => void;
  onUpgradeRequest: () => void;
}

function tierClass(tier: JobPosting['tier']): string {
  if (tier === 'strong') return styles.tierStrong;
  if (tier === 'partial') return styles.tierPartial;
  return styles.tierLower;
}

function rateClass(rate: JobPosting['success']['rate']): string {
  if (rate === 'high') return styles.rateHigh;
  if (rate === 'medium') return styles.rateMedium;
  return styles.rateLow;
}

export default function JobsBoard({ auth, resume, onTailor, onSignInRequest, onUpgradeRequest }: JobsBoardProps) {
  const { t } = useT();
  const [query, setQuery] = useState('');
  const [location, setLocation] = useState('');
  const [jobs, setJobs] = useState<JobPosting[] | null>(null);
  const [usage, setUsage] = useState<UsageInfo | null>(null);
  const [catalogUpdatedAt, setCatalogUpdatedAt] = useState<number | null>(null);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState('');
  const [limitHit, setLimitHit] = useState(false);

  // Bookmarks + detail modal
  const [savedIds, setSavedIds] = useState<string[]>([]);
  const [savedJobs, setSavedJobs] = useState<JobPosting[] | null>(null);
  const [tab, setTab] = useState<'results' | 'saved'>('results');
  const [detail, setDetail] = useState<JobPosting | null>(null);
  const [detailSaved, setDetailSaved] = useState(false);
  const [detailError, setDetailError] = useState('');

  const isPaid = auth?.user.plan === 'paid';

  const refreshSaved = useCallback(async () => {
    if (!auth) return;
    try {
      const result = await fetchSavedJobs(auth.token);
      setSavedJobs(result.jobs);
      setSavedIds(result.jobs.map(j => j.id));
    } catch {
      /* saved list is best-effort */
    }
  }, [auth]);

  useEffect(() => {
    if (auth) void refreshSaved();
    else {
      setSavedJobs(null);
      setSavedIds([]);
    }
  }, [auth, refreshSaved]);

  const runSearch = async (event: FormEvent) => {
    event.preventDefault();
    if (!auth || searching) return;
    setSearching(true);
    setError('');
    setLimitHit(false);
    setTab('results');
    try {
      const result = await searchJobs(auth.token, query, location, resume);
      setJobs(result.jobs);
      setUsage(result.usage);
      setCatalogUpdatedAt(result.catalogUpdatedAt);
    } catch (err) {
      if (err instanceof UsageLimitError) {
        setUsage(err.usage);
        setLimitHit(true);
      } else {
        setError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      setSearching(false);
    }
  };

  const openDetail = async (job: JobPosting) => {
    if (!auth) return;
    setDetail(job);
    setDetailError('');
    setDetailSaved(savedIds.includes(job.id));
    try {
      const result = await fetchJobDetail(auth.token, job.id);
      setDetail(result.job);
      setDetailSaved(result.saved);
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : String(err));
    }
  };

  const toggleSave = async (job: JobPosting) => {
    if (!auth) return;
    const next = !savedIds.includes(job.id);
    // Optimistic update
    setSavedIds(current => (next ? [...current, job.id] : current.filter(i => i !== job.id)));
    if (detail?.id === job.id) setDetailSaved(next);
    try {
      const result = await setJobSaved(auth.token, job.id, next);
      setSavedIds(result.saved);
      void refreshSaved();
    } catch {
      setSavedIds(current => (next ? current.filter(i => i !== job.id) : [...current, job.id]));
    }
  };

  const renderCard = (job: JobPosting) => {
    const isSaved = savedIds.includes(job.id);
    return (
      <article key={job.id} className={styles.card}>
        <div className={styles.cardTop}>
          <div>
            <h3 className={styles.cardTitle}>
              <button type="button" className={styles.titleLink} onClick={() => void openDetail(job)}>
                {job.title}
              </button>
            </h3>
            <p className={styles.cardCompany}>
              {job.company} · {job.location}
            </p>
          </div>
          <div className={styles.cardTopRight}>
            <span className={styles.sourceChip}>{job.source}</span>
            <button
              type="button"
              className={`${styles.saveBtn} ${isSaved ? styles.saveBtnActive : ''}`}
              onClick={() => void toggleSave(job)}
              aria-label={isSaved ? t('jobs.unsave') : t('jobs.save')}
              title={isSaved ? t('jobs.unsave') : t('jobs.save')}
            >
              {isSaved ? '★' : '☆'}
            </button>
          </div>
        </div>

        <div className={styles.badges}>
          {job.tier && (
            <span className={`${styles.badge} ${tierClass(job.tier)}`}>
              {t(`jobs.tier.${job.tier}` as never)}
              {job.matchScore !== null && ` · ${job.matchScore}%`}
            </span>
          )}
          {job.success.rate && (
            <span className={`${styles.badge} ${rateClass(job.success.rate)}`}>
              {t(`jobs.rate.${job.success.rate}` as never)}
            </span>
          )}
        </div>

        <div className={styles.cardMeta}>
          {job.salaryRange && <span>{job.salaryRange}</span>}
          <span>{t('jobs.posted')} {job.postedAt}</span>
          {job.applicantsCount !== null && (
            <span>{job.applicantsCount} {t('jobs.applicants')}</span>
          )}
        </div>

        {job.success.factors.length > 0 && (
          <ul className={styles.factors}>
            {job.success.factors.slice(0, 3).map((factor, i) => (
              <li key={i}>{factor}</li>
            ))}
          </ul>
        )}

        <div className={styles.cardActions}>
          <button type="button" className={styles.tailorBtn} onClick={() => onTailor(job)}>
            {t('jobs.tailor')}
          </button>
          <button type="button" className={styles.viewBtn} onClick={() => void openDetail(job)}>
            {t('jobs.details')}
          </button>
        </div>
      </article>
    );
  };

  const visibleJobs = tab === 'saved' ? savedJobs : jobs;

  return (
    <section className={styles.section} aria-label={t('jobs.title')}>
      <div className={styles.sectionHead}>
        <div>
          <p className={styles.kicker}>{t('jobs.eyebrow')}</p>
          <h2 className={styles.sectionTitle}>{t('jobs.title')}</h2>
          <p className={styles.sectionHint}>
            {t('jobs.hint')}
            {catalogUpdatedAt && ` · ${t('jobs.catalogUpdated')} ${new Date(catalogUpdatedAt).toLocaleDateString()}`}
          </p>
        </div>
        {auth && usage && (
          <span className={`${styles.usageBadge} ${isPaid ? styles.usageBadgePaid : ''}`}>
            {isPaid
              ? t('jobs.unlimited')
              : t('jobs.usageLeft').replace('{used}', String(usage.used)).replace('{limit}', String(usage.limit ?? 0))}
          </span>
        )}
      </div>

      {!auth ? (
        <div className={styles.locked}>
          <div className={styles.lockedIcon} aria-hidden>
            <svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" strokeWidth="1.8">
              <rect x="4" y="10" width="16" height="10" rx="2" />
              <path d="M8 10V7a4 4 0 0 1 8 0v3" />
            </svg>
          </div>
          <h3>{t('jobs.lockedTitle')}</h3>
          <p>{t('jobs.lockedHint')}</p>
          <div className={styles.lockedActions}>
            <button type="button" className={styles.searchBtn} onClick={onSignInRequest}>
              {t('auth.signIn')}
            </button>
          </div>
        </div>
      ) : (
        <>
          <form className={styles.searchRow} onSubmit={runSearch}>
            <input
              value={query}
              onChange={e => setQuery(e.target.value)}
              placeholder={t('jobs.queryPlaceholder')}
              disabled={searching}
              aria-label={t('jobs.queryPlaceholder')}
            />
            <input
              value={location}
              onChange={e => setLocation(e.target.value)}
              placeholder={t('jobs.locationPlaceholder')}
              disabled={searching}
              aria-label={t('jobs.locationPlaceholder')}
            />
            <button type="submit" className={styles.searchBtn} disabled={searching || !query.trim()}>
              {searching ? t('jobs.searching') : t('jobs.search')}
            </button>
          </form>

          {error && <div className={styles.error}>{error}</div>}

          {limitHit && (
            <div className={styles.locked}>
              <h3>{t('jobs.limitTitle')}</h3>
              <p>{t('jobs.limitHint')}</p>
              <div className={styles.lockedActions}>
                <button type="button" className={styles.searchBtn} onClick={onUpgradeRequest}>
                  {t('jobs.upgrade')}
                </button>
              </div>
            </div>
          )}

          {(jobs || (savedJobs && savedJobs.length > 0)) && (
            <div className={styles.tabs}>
              <button
                type="button"
                className={tab === 'results' ? styles.tabActive : styles.tab}
                onClick={() => setTab('results')}
              >
                {t('jobs.tabResults')}
              </button>
              <button
                type="button"
                className={tab === 'saved' ? styles.tabActive : styles.tab}
                onClick={() => setTab('saved')}
              >
                {t('jobs.tabSaved')} ({savedIds.length})
              </button>
            </div>
          )}

          {searching && (
            <div className={styles.emptyResults}>
              <span className={styles.spinner} /> {t('jobs.searching')}
            </div>
          )}

          {!searching && visibleJobs && visibleJobs.length === 0 && (
            <div className={styles.emptyResults}>
              {tab === 'saved' ? t('jobs.noSaved') : t('jobs.noResults')}
            </div>
          )}

          {!searching && visibleJobs && visibleJobs.length > 0 && (
            <div className={styles.results}>{visibleJobs.map(renderCard)}</div>
          )}
        </>
      )}

      {detail && (
        <div className={styles.overlay} onClick={() => setDetail(null)}>
          <div className={styles.detailCard} onClick={e => e.stopPropagation()} role="dialog" aria-modal="true">
            <div className={styles.detailHead}>
              <div>
                <p className={styles.detailSource}>{detail.source}</p>
                <h2 className={styles.detailTitle}>{detail.title}</h2>
                <p className={styles.detailCompany}>
                  {detail.company} · {detail.location}
                </p>
              </div>
              <button type="button" className={styles.detailClose} onClick={() => setDetail(null)} aria-label={t('auth.close')}>
                ×
              </button>
            </div>

            <div className={styles.detailBody}>
              <div className={styles.badges}>
                {detail.tier && (
                  <span className={`${styles.badge} ${tierClass(detail.tier)}`}>
                    {t(`jobs.tier.${detail.tier}` as never)}
                    {detail.matchScore !== null && ` · ${detail.matchScore}%`}
                  </span>
                )}
                {detail.success.rate && (
                  <span className={`${styles.badge} ${rateClass(detail.success.rate)}`}>
                    {t(`jobs.rate.${detail.success.rate}` as never)}
                  </span>
                )}
              </div>

              <div className={styles.cardMeta}>
                {detail.salaryRange && <span>{detail.salaryRange}</span>}
                <span>{t('jobs.posted')} {detail.postedAt}</span>
                {detail.applicantsCount !== null && (
                  <span>{detail.applicantsCount} {t('jobs.applicants')}</span>
                )}
              </div>

              {detailError && <div className={styles.error}>{detailError}</div>}

              {detail.description ? (
                <div className={styles.detailDescription}>
                  {detail.description.split('\n').filter(p => p.trim()).map((paragraph, i) => (
                    <p key={i}>{paragraph}</p>
                  ))}
                </div>
              ) : (
                <p className={styles.detailNoDesc}>{t('jobs.noDescription')}</p>
              )}
            </div>

            <div className={styles.detailActions}>
              <button type="button" className={styles.tailorBtn} onClick={() => { onTailor(detail); setDetail(null); }}>
                {t('jobs.tailor')}
              </button>
              <button type="button" className={styles.viewBtn} onClick={() => void toggleSave(detail)}>
                {detailSaved ? `★ ${t('jobs.unsave')}` : `☆ ${t('jobs.save')}`}
              </button>
              {detail.url && (
                <a className={styles.viewBtn} href={detail.url} target="_blank" rel="noreferrer">
                  {t('jobs.view')}
                </a>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
