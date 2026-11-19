import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Search, AlertCircle, Loader, ExternalLink } from 'lucide-react'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import SkillInput from '../components/SkillInput'
import CategoryInput from '../components/CategoryInput'
import GraphModal from '../components/GraphModal'
import { formatApiError } from '../utils/apiError'
import { categoryLabel } from '../categories'

const FIRST_PAGE = 5
// 우선순위 점수 표시 (100 이상이면 정수, 아니면 소수 둘째 자리)
const fmt = (v) => {
  const n = Number(v)
  if (!Number.isFinite(n)) return '—'
  return Math.abs(n) >= 100 ? Math.round(n).toLocaleString() : n.toFixed(2)
}

export default function Match() {
  const { user } = useAuth()
  // 마이페이지 프로필 값으로 시작
  const [skills, setSkills] = useState(() => (Array.isArray(user?.skills) ? [...user.skills] : []))
  const [category, setCategory] = useState(user?.target_category || '')
  const [jobs, setJobs] = useState([])
  const [mode, setMode] = useState('')
  const [warning, setWarning] = useState('')
  const [note, setNote] = useState('') // 직군 필터 결과가 없거나 겹침이 적을 때 백엔드 안내 (category_note)
  // 서버가 정규화한 내 스킬 (입력 '파이썬' → 'Python'). 공고 스킬과 비교할 때는 이 값을 쓴다
  const [matchedSkills, setMatchedSkills] = useState([])
  const [searched, setSearched] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [showAll, setShowAll] = useState(false)
  const [selectedId, setSelectedId] = useState(null)
  const [tab, setTab] = useState('why') // 'why' | 'gap'
  // 공고별 응답 캐시 — 검색할 때마다 비움 (입력 스킬이 바뀌면 근거도 바뀜)
  const [explain, setExplain] = useState({})
  const [gap, setGap] = useState({})
  const [graphOpen, setGraphOpen] = useState(false)

  const loadDetail = async (jobId, which, querySkills = skills) => {
    const [store, setStore, url] =
      which === 'why' ? [explain, setExplain, '/explain/job'] : [gap, setGap, '/jobs/gap']
    if (store[jobId]) return
    setStore((prev) => ({ ...prev, [jobId]: 'loading' }))
    try {
      const { data } = await api.post(url, { job_id: jobId, skills: querySkills })
      setStore((prev) => ({ ...prev, [jobId]: data }))
    } catch {
      setStore((prev) => ({ ...prev, [jobId]: 'error' }))
    }
  }

  const select = (jobId, nextTab = tab, querySkills = skills) => {
    setSelectedId(jobId)
    setTab(nextTab)
    loadDetail(jobId, nextTab, querySkills)
  }

  const search = async () => {
    if (!skills.length) return
    setLoading(true)
    setError('')
    setJobs([])
    setExplain({})
    setGap({})
    setSelectedId(null)
    setShowAll(false)
    setNote('')
    try {
      const { data } = await api.post('/jobs/match', { skills, category: category || null, top_k: 10 })
      setJobs(data.jobs || [])
      setMatchedSkills(data.matched_skills || [])
      setMode(data.mode)
      setWarning(data.warning || '')
      setNote([data.skill_note, data.category_note].filter(Boolean).join(' '))
      setSearched(true)
      if (data.jobs?.length) {
        setSelectedId(data.jobs[0].job_id)
        setTab('why')
        // 새 스킬 기준으로 첫 공고 근거를 바로 불러옴 (캐시는 위에서 비웠음)
        const first = data.jobs[0].job_id
        setExplain({ [first]: 'loading' })
        api
          .post('/explain/job', { job_id: first, skills })
          .then((r) => setExplain({ [first]: r.data }))
          .catch(() => setExplain({ [first]: 'error' }))
      }
    } catch (err) {
      setError(formatApiError(err))
    } finally {
      setLoading(false)
    }
  }

  const visible = showAll ? jobs : jobs.slice(0, FIRST_PAGE)
  const selected = jobs.find((j) => j.job_id === selectedId)
  const fromProfile = Array.isArray(user?.skills) && user.skills.length > 0

  return (
    <div className="mx-auto max-w-[1160px] space-y-7">
      <header className="space-y-2">
        <p className="eyebrow">공고 매칭</p>
        <h1 className="page-title">내 스킬에 맞는 공고</h1>
        <p className="page-sub">
          보유 스킬을 바탕으로 그래프 학습 모델이 공고를 추천합니다. 공고마다 추천 근거와 부족한 스킬을 확인할 수 있습니다.
        </p>
      </header>

      <section aria-label="검색 조건" className="card space-y-5 p-6">
        <div>
          <label htmlFor="match-skills" className="label">
            보유 스킬{' '}
            {fromProfile && <span className="font-normal text-muted">· 마이페이지 프로필에서 불러옴</span>}
          </label>
          <SkillInput id="match-skills" value={skills} onChange={setSkills} />
          {!fromProfile && (
            <p className="mt-2 text-xs text-muted">
              <Link to="/me" className="font-semibold text-brand hover:text-brand-dark">마이페이지</Link>에 스킬을 저장해 두면 다음부터 자동으로 채워집니다.
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-end gap-4">
          <div className="min-w-[260px] flex-1">
            <label htmlFor="match-category" className="label">
              직군 <span className="font-normal text-muted">(선택)</span>
            </label>
            <CategoryInput id="match-category" value={category} onChange={setCategory} />
          </div>
          <button type="button" onClick={search} disabled={loading || !skills.length} className="btn-primary min-w-[140px]">
            {loading ? <Loader size={16} className="animate-spin" aria-hidden="true" /> : <Search size={16} aria-hidden="true" />}
            {loading ? '찾는 중…' : '공고 찾기'}
          </button>
        </div>
      </section>

      {error && (
        <p role="alert" className="flex items-center gap-2 rounded-lg bg-miss-soft px-3 py-2 text-sm text-miss-text">
          <AlertCircle size={15} aria-hidden="true" /> {error}
        </p>
      )}
      {warning && (
        <p className="flex items-center gap-2 rounded-lg bg-miss-soft px-3 py-2 text-xs text-miss-text">
          <AlertCircle size={14} aria-hidden="true" /> {warning}
        </p>
      )}

      {searched && !loading && jobs.length === 0 && !error && (
        <div className="card p-8 text-center">
          <p className="font-semibold">추천할 공고가 없습니다</p>
          <p className="mt-1.5 text-sm text-muted">
            {note || '입력한 스킬과 겹치는 공고가 없습니다.'} 다른 직군을 고르거나 스킬을 추가해 보세요.
          </p>
        </div>
      )}

      {jobs.length > 0 && (
        <>
          {note && (
            <p role="status" className="flex items-center gap-2 rounded-lg bg-miss-soft px-3 py-2 text-sm text-miss-text">
              <AlertCircle size={15} aria-hidden="true" /> {note}
            </p>
          )}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <h2 className="text-xl font-bold">추천 공고 {jobs.length}개</h2>
              <span className="chip chip-n h-[26px] text-xs">
                {mode === 'gnn' ? 'SBERT + GNN 임베딩' : '스킬 겹침 검색 (Cold Start)'}
              </span>
            </div>
            <p className="text-[13px] text-muted">
              {mode === 'gnn' ? '순위 = 추천 점수 순 · ' : ''}매칭률 = 내 스킬과 공고 요구 스킬이 겹치는 정도 (0–100%)
            </p>
          </div>

          <div className="flex flex-wrap items-start gap-6">
            <section aria-label="추천 공고 목록" className="flex min-w-0 flex-[1_1_520px] flex-col gap-3">
              {visible.map((job) => (
                <JobCard
                  key={job.job_id}
                  job={job}
                  active={job.job_id === selectedId}
                  onSelect={() => select(job.job_id)}
                />
              ))}
              {jobs.length > FIRST_PAGE && (
                <button type="button" onClick={() => setShowAll((v) => !v)} className="btn-secondary w-full">
                  {showAll ? '접기' : `${jobs.length - FIRST_PAGE}개 더 보기`}
                </button>
              )}
            </section>

            {selected && (
              <DetailPanel
                job={selected}
                skills={matchedSkills}
                tab={tab}
                onTab={(t) => select(selected.job_id, t)}
                why={explain[selected.job_id]}
                gap={gap[selected.job_id]}
                onOpenGraph={() => setGraphOpen(true)}
              />
            )}
          </div>
        </>
      )}

      {graphOpen && selected && (
        <GraphModal
          jobId={selected.job_id}
          skills={skills}
          preloaded={typeof explain[selected.job_id] === 'object' ? explain[selected.job_id] : null}
          onClose={() => setGraphOpen(false)}
        />
      )}
    </div>
  )
}

function JobCard({ job, active, onSelect }) {
  const pct = job.jaccard != null ? Math.round(Number(job.jaccard) * 100) : null
  const reqTotal = job.job_skills?.length ?? 0
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={active}
      className={`card w-full p-5 text-left transition-shadow ${
        active ? 'border-2 border-brand shadow-[0_4px_16px_rgba(43,89,217,0.10)]' : 'hover:border-line-strong'
      }`}
    >
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-[13px] text-muted">{job.company}</p>
          <h3 className="mt-1 truncate text-[17px] font-bold">{job.title}</h3>
          <div className="mt-2.5 flex flex-wrap items-center gap-2">
            <span className="chip chip-n h-[26px] text-xs">{categoryLabel(job.category)}</span>
            {reqTotal > 0 && (
              <span className="text-[13px] text-muted">
                요구 스킬 {reqTotal}개 중 {job.match_count ?? 0}개 보유
              </span>
            )}
            {job.score != null && (
              <span className="text-[13px] text-muted">· 추천 점수 {Number(job.score).toFixed(2)}</span>
            )}
          </div>
        </div>
        {pct != null && (
          <div className="flex-none text-right">
            <p className="text-[28px] font-bold leading-none tracking-tight text-brand-dark">{pct}%</p>
            <p className="mt-1 text-xs text-muted">매칭률</p>
          </div>
        )}
      </div>
      {pct != null && (
        <div className="bar-track mt-4">
          <div className="h-full rounded-full bg-brand" style={{ width: `${pct}%` }} />
        </div>
      )}
    </button>
  )
}

function DetailPanel({ job, skills, tab, onTab, why, gap, onOpenGraph }) {
  const tabClass = (on) =>
    `h-10 flex-1 rounded-lg text-sm transition-colors ${
      on ? 'bg-surface font-semibold text-ink shadow-sm' : 'font-medium text-muted hover:text-ink'
    }`

  return (
    <aside aria-label="선택한 공고 상세" className="card flex min-w-0 flex-[1_1_400px] flex-col gap-6 p-6 lg:sticky lg:top-0">
      <div>
        <p className="text-[13px] text-muted">
          {job.company} · {categoryLabel(job.category)}
        </p>
        <h2 className="mt-1 text-xl font-bold">{job.title}</h2>
        {job.url && (
          <a
            href={job.url}
            target="_blank"
            rel="noopener noreferrer"
            title="원본 공고 페이지가 새 탭에서 열립니다 (마감된 공고일 수 있음)"
            className="mt-2 inline-flex items-center gap-1 text-sm font-semibold text-brand hover:underline"
          >
            원본 공고 보기 <ExternalLink size={14} aria-hidden="true" />
          </a>
        )}
      </div>

      <div role="tablist" aria-label="상세 보기" className="flex gap-1 rounded-[10px] bg-soft p-1">
        <button type="button" role="tab" aria-selected={tab === 'why'} onClick={() => onTab('why')} className={tabClass(tab === 'why')}>
          추천 근거
        </button>
        <button type="button" role="tab" aria-selected={tab === 'gap'} onClick={() => onTab('gap')} className={tabClass(tab === 'gap')}>
          부족 스킬 (Gap)
        </button>
      </div>

      {tab === 'why' ? <WhyView data={why} job={job} skills={skills} onOpenGraph={onOpenGraph} /> : <GapView data={gap} />}
    </aside>
  )
}

function Pending({ state }) {
  if (state === 'error') return <p className="text-sm text-miss-text">불러오지 못했습니다. 잠시 후 다시 시도하세요.</p>
  return (
    <p className="flex items-center gap-2 text-sm text-muted">
      <Loader size={15} className="animate-spin" aria-hidden="true" /> 불러오는 중…
    </p>
  )
}

function WhyView({ data, job, skills, onOpenGraph }) {
  if (!data || typeof data !== 'object') return <Pending state={data} />
  const matched = data.matched_skills ?? []
  const missing = data.missing_skills ?? []
  const overlap = data.jaccard_score != null ? Math.round(Number(data.jaccard_score) * 100) : null

  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <p className="text-sm font-semibold">스킬 관계</p>
        <div className="flex items-center gap-2.5 rounded-xl bg-canvas px-4 py-5">
          <div className="flex flex-1 flex-col items-end gap-1.5">
            {matched.length ? matched.slice(0, 6).map((s) => <span key={s} className="chip chip-me">{s}</span>) : <span className="text-xs text-muted">없음</span>}
            {matched.length > 6 && <span className="text-xs text-muted">외 {matched.length - 6}개</span>}
          </div>
          <div aria-hidden="true" className="h-0.5 w-5 bg-[#9db3ee]" />
          <div className="w-[92px] flex-none rounded-xl bg-ink px-2 py-3.5 text-center text-[13px] font-semibold leading-snug text-white">
            이 공고
          </div>
          <div aria-hidden="true" className="w-5 border-t-2 border-dashed border-[#e3a869]" />
          <div className="flex flex-1 flex-col items-start gap-1.5">
            {missing.length ? missing.slice(0, 6).map((s) => <span key={s} className="chip chip-miss">{s}</span>) : <span className="text-xs text-muted">없음</span>}
            {missing.length > 6 && <span className="text-xs text-muted">외 {missing.length - 6}개</span>}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-4 text-xs text-muted">
          <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-brand" />보유 · 요구 스킬 {matched.length}</span>
          <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-miss" />미보유 · 요구 스킬 {missing.length}</span>
          <button type="button" onClick={onOpenGraph} className="ml-auto text-xs font-semibold text-brand hover:text-brand-dark">
            그래프 크게 보기
          </button>
        </div>
      </div>

      <ScoreGrid job={job} overlap={overlap} />

      {job.job_skills?.length > 0 && (
        <div className="space-y-2">
          <p className="text-sm font-semibold">공고 요구 스킬 전체</p>
          <div className="flex flex-wrap gap-1.5">
            {job.job_skills.map((s) => (
              <span key={s} className={`chip h-7 text-xs ${skills.includes(s) ? 'chip-me' : 'chip-n'}`}>{s}</span>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

// 순위를 정한 실제 값 (4.5절): 추천 점수 = 0.5·기술 유사도 + 0.5·직무 적합도 (후보 50개 안에서 0~1로 맞춤)
function ScoreGrid({ job, overlap }) {
  const num = (v, d = 2) => (v != null && Number.isFinite(Number(v)) ? Number(v).toFixed(d) : '—')
  const cells = [
    ['스킬 겹침 비율', overlap != null ? `${overlap}%` : '—', '내 스킬과 공고 요구 스킬이 겹치는 정도'],
  ]
  if (job.score != null) {
    cells.push(
      ['추천 점수', num(job.score), '순위 기준. 기술 유사도와 직무 적합도를 반씩 반영 (후보 50개 안의 상대값)'],
      ['기술 유사도', num(job.sim), '내 스킬 벡터와 공고 스킬 벡터의 코사인 유사도'],
      ['직무 적합도', job.role_fit != null ? `${Math.round(Number(job.role_fit) * 100)}%` : '—', '이 공고 직무의 공고 중 내 스킬을 요구하는 평균 비율'],
    )
  }
  return (
    <div className="space-y-2">
      <dl className="grid grid-cols-2 gap-3">
        {cells.map(([label, value, hint]) => (
          <div key={label} className="rounded-xl bg-canvas p-4" title={hint}>
            <dt className="text-xs text-muted">{label}</dt>
            <dd className="mt-1 text-xl font-bold">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-xs text-muted">
        {job.score != null
          ? '순위는 추천 점수 순입니다. 겹치는 스킬이 적어도 직무가 맞으면 위에 올 수 있습니다.'
          : '겹치는 스킬 수 순으로 찾았습니다 (Cold Start, 스킬 1개 입력 등).'}
      </p>
    </div>
  )
}

function GapView({ data }) {
  if (!data || typeof data !== 'object') return <Pending state={data} />
  const rows = (data.missing_skills ?? []).slice(0, 8)
  if (!rows.length) return <p className="text-sm text-muted">이 공고가 요구하는 스킬을 모두 갖추고 있습니다.</p>
  const max = Math.max(...rows.map((r) => Number(r.priority_score) || 0), 0.001)

  return (
    <div className="space-y-3">
      <div className="flex items-baseline justify-between">
        <p className="text-sm font-semibold">먼저 채울 스킬</p>
        <p className="text-xs text-muted">우선순위 점수 순</p>
      </div>
      {rows.map((r, i) => (
        <div key={r.skill} className="space-y-1.5">
          <div className="flex justify-between gap-3 text-sm">
            <span className="font-semibold">{i + 1}. {r.skill}</span>
            <span className="text-muted">
              {/* 2026-11-20: 해외 포함 그래프 연결 수(중요도 62,277 등) 대신 국내 직군 공고 중 요구 비율 */}
              이 직군 공고의 {Math.round((Number(r.category_freq) || 0) * 100)}%가 요구 · 우선순위 {fmt(r.priority_score)}
            </span>
          </div>
          <div className="bar-track">
            <div className="h-full rounded-full bg-miss" style={{ width: `${Math.round(((Number(r.priority_score) || 0) / max) * 100)}%` }} />
          </div>
        </div>
      ))}
      <Link to="/mentor" className="btn-primary mt-3 w-full">학습 로드맵 보기</Link>
    </div>
  )
}
