import { FormEvent, useState } from 'react';
import { AuthSession } from '../auth';
import { useT } from '../i18n';
import {
  JobPosting,
  UsageInfo,
  UsageLimitError,
  searchJobs,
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
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState('');
  const [limitHit, setLimitHit] = useState(false);

  const isPaid = auth?.user.plan === 'paid';

  const runSearch = async (event: FormEvent) => {
    event.preventDefault();
    if (!auth || searching) return;
    setSearching(true);
    setError('');
    setLimitHit(false);
    try {
      const result = await searchJobs(auth.token, query, location, resume);
      setJobs(result.jobs);
      setUsage(result.usage);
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

  return (
    <section className={styles.section} aria-label={t('jobs.title')}>
      <div className={styles.sectionHead}>
        <div>
          <p className={styles.kicker}>{t('jobs.eyebrow')}</p>
          <h2 className={styles.sectionTitle}>{t('jobs.title')}</h2>
          <p className={styles.sectionHint}>{t('jobs.hint')}</p>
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

          {searching && (
            <div className={styles.emptyResults}>
              <span className={styles.spinner} /> {t('jobs.searching')}
            </div>
          )}

          {jobs && !searching && jobs.length === 0 && (
            <div className={styles.emptyResults}>{t('jobs.noResults')}</div>
          )}

          {jobs && jobs.length > 0 && (
            <div className={styles.results}>
              {jobs.map(job => (
                <article key={job.id} className={styles.card}>
                  <div className={styles.cardTop}>
                    <div>
                      <h3 className={styles.cardTitle}>{job.title}</h3>
                      <p className={styles.cardCompany}>
                        {job.company} · {job.location}
                      </p>
                    </div>
                    <span className={styles.sourceChip}>{job.source}</span>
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
                    <a className={styles.viewBtn} href={job.url} target="_blank" rel="noreferrer">
                      {t('jobs.view')}
                    </a>
                  </div>
                </article>
              ))}
            </div>
          )}
        </>
      )}
    </section>
  );
}
