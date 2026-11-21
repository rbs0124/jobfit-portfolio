import { useRef, useState } from 'react'
import { Search, Loader, AlertCircle } from 'lucide-react'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import SkillInput from '../components/SkillInput'
import RoadmapView from '../components/RoadmapView'
import { formatApiError } from '../utils/apiError'

const RING = 2 * Math.PI * 54

export default function Company() {
  const { user } = useAuth()
  const [skills, setSkills] = useState(() => (Array.isArray(user?.skills) ? [...user.skills] : []))
  const [query, setQuery] = useState('')
  const [companies, setCompanies] = useState(null)
  const [selected, setSelected] = useState(null)
  const [jobs, setJobs] = useState(null)       // 고른 기업의 공고 목록
  const [job, setJob] = useState(null)         // 분석할 공고
  const [result, setResult] = useState(null)
  const [roadmap, setRoadmap] = useState(null)
  const [roadmapState, setRoadmapState] = useState('idle') // idle | loading | done | error
  const [error, setError] = useState('')
  const timerRef = useRef(null)

  const searchCompanies = async (e) => {
    e?.preventDefault()
    setError('')
    try {
      const { data } = await api.get('/company/list', { params: { q: query, limit: 20 } })
      setCompanies(data.companies || [])
    } catch (err) {
      setError(formatApiError(err))
    }
  }

  const pollRoadmap = (id) => {
    clearInterval(timerRef.current)
    let attempts = 0
    timerRef.current = setInterval(async () => {
      attempts += 1
      try {
        const { data } = await api.get(`/roadmap/status/${id}`)
        if (data.status === 'done') {
          setRoadmap(data.result)
          setRoadmapState('done')
          clearInterval(timerRef.current)
        } else if (data.status === 'error' || attempts >= 60) { // 최대 90초: LLM 설명(NVIDIA, 제한 45초) 포함
          setRoadmapState('error')
          clearInterval(timerRef.current)
        }
      } catch {
        setRoadmapState('error')
        clearInterval(timerRef.current)
      }
    }, 1500)
  }

  // 기업을 고르면 공고 목록을 띄움 (직군이 섞인 기업이 35% — 공고 하나를 골라 그 공고 기준으로 분석)
  const pickCompany = async (company) => {
    clearInterval(timerRef.current)
    setSelected(company)
    setJobs(null)
    setJob(null)
    setResult(null)
    setRoadmap(null)
    setRoadmapState('idle')
    setError('')
    try {
      const { data } = await api.get(`/company/${encodeURIComponent(company.name)}/jobs`)
      // 희망 직군 공고를 앞으로
      const list = [...(data.jobs || [])].sort((a, b) => (b.category === user?.target_category) - (a.category === user?.target_category))
      setJobs(list)
      if (list.length === 1) analyze(company, list[0])
    } catch (err) {
      setError(formatApiError(err))
    }
  }

  const analyze = async (company, target) => {
    if (!skills.length) {
      setError('비교할 보유 스킬을 먼저 입력하세요.')
      return
    }
    setJob(target)
    setResult(null)
    setRoadmap(null)
    setError('')
    setRoadmapState('loading')
    try {
      const { data } = await api.post('/company/analyze', { skills, company_name: company.name, job_id: target.job_id })
      setResult(data)
      pollRoadmap(data.roadmap_task_id)
    } catch (err) {
      setError(formatApiError(err))
      setRoadmapState('idle')
    }
  }

  const owned = result ? (result.company_skills || []).filter((s) => (result.user_skills || []).includes(s)).length : 0
  const total = result?.company_skills?.length ?? 0
  const missing = result?.missing_skills || []
  const coverage = Number(result?.coverage ?? 0)

  return (
    <div className="mx-auto max-w-[1160px] space-y-7">
      <header className="space-y-2">
        <p className="eyebrow">기업 분석</p>
        <h1 className="page-title">희망 기업 기준으로 준비도 확인</h1>
        <p className="page-sub">기업을 고르고 지원할 공고를 선택하면, 그 공고가 요구하는 스킬과 내 스킬을 비교해 맞춤 로드맵을 만듭니다.</p>
      </header>

      <section aria-label="기업 검색" className="card space-y-5 p-6">
        <form onSubmit={searchCompanies} className="flex flex-wrap items-end gap-3">
          <div className="min-w-[260px] flex-1">
            <label htmlFor="company-q" className="label">기업명</label>
            <div className="field flex h-12 items-center gap-2.5 focus-within:border-brand">
              <Search size={18} className="text-muted" aria-hidden="true" />
              <input
                id="company-q"
                type="search"
                className="h-full min-w-0 flex-1 bg-transparent text-[15px] focus:outline-none"
                placeholder="기업명 일부 입력 (비워 두면 공고가 많은 순)"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>
          </div>
          <button type="submit" className="btn-primary h-12">검색</button>
        </form>
        <div>
          <label htmlFor="company-skills" className="label">
            비교할 내 스킬 <span className="font-normal text-muted">· 마이페이지 프로필에서 불러옴</span>
          </label>
          <SkillInput id="company-skills" value={skills} onChange={setSkills} presetsEnabled={false} />
        </div>
      </section>

      {error && (
        <p role="alert" className="flex items-center gap-2 rounded-lg bg-miss-soft px-3 py-2 text-sm text-miss-text">
          <AlertCircle size={15} aria-hidden="true" /> {error}
        </p>
      )}

      {companies && (
        <section aria-label="검색 결과">
          <p className="mb-3 text-sm text-muted">검색 결과 {companies.length}곳</p>
          {companies.length === 0 ? (
            <p className="card p-6 text-sm text-muted">일치하는 기업이 없습니다.</p>
          ) : (
            <div className="grid grid-cols-[repeat(auto-fill,minmax(200px,1fr))] gap-3">
              {companies.map((c) => {
                const on = selected?.name === c.name
                return (
                  <button
                    key={c.name}
                    type="button"
                    onClick={() => pickCompany(c)}
                    aria-pressed={on}
                    className={`flex flex-col items-start gap-1 rounded-xl border p-4 text-left transition-colors ${
                      on ? 'border-2 border-brand bg-brand-tint' : 'border-line bg-surface hover:border-line-strong'
                    }`}
                  >
                    <span className="w-full truncate text-[15px] font-bold">{c.name}</span>
                    <span className="text-[13px] text-muted">공고 {c.job_count}개</span>
                  </button>
                )
              })}
            </div>
          )}
        </section>
      )}

      {selected && jobs && (
        <section aria-label="공고 선택" className="card space-y-4 p-6">
          <div>
            <h2 className="text-xl font-bold">{selected.name} 공고 {jobs.length}개</h2>
            <p className="mt-1 text-[15px] text-muted">분석할 공고를 고르세요.{user?.target_category ? ` 희망 직군(${user.target_category}) 공고를 앞에 두었습니다.` : ''}</p>
          </div>
          <div className="grid grid-cols-[repeat(auto-fill,minmax(260px,1fr))] gap-3">
            {jobs.map((j) => {
              const on = job?.job_id === j.job_id
              return (
                <button
                  key={j.job_id}
                  type="button"
                  onClick={() => analyze(selected, j)}
                  aria-pressed={on}
                  className={`flex flex-col items-start gap-2 rounded-xl border p-4 text-left transition-colors ${
                    on ? 'border-2 border-brand bg-brand-tint' : 'border-line bg-surface hover:border-line-strong'
                  }`}
                >
                  <span className="line-clamp-2 text-[15px] font-bold leading-snug">{j.title}</span>
                  <span className="flex flex-wrap items-center gap-1.5 text-[13px] text-muted">
                    {j.category && j.category !== 'Unknown' && (
                      <span className={`chip h-6 text-xs ${j.category === user?.target_category ? 'chip-me' : 'chip-n'}`}>{j.category}</span>
                    )}
                    스킬 {j.skills?.length ?? 0}개
                  </span>
                </button>
              )
            })}
          </div>
        </section>
      )}

      {result && (
        <>
          <div className="flex flex-wrap items-start gap-6">
            <section aria-label="스킬 커버리지" className="card flex flex-[1_1_320px] flex-col gap-5 p-7">
              <div>
                <p className="line-clamp-2 text-sm text-muted">{result.company}{job ? ` · ${job.title}` : ''}</p>
                <h2 className="mt-1 text-xl font-bold">스킬 커버리지</h2>
              </div>
              <div className="flex items-center gap-6">
                <svg width="132" height="132" viewBox="0 0 132 132" role="img" aria-label={`커버리지 ${coverage}%`}>
                  <circle cx="66" cy="66" r="54" fill="none" stroke="#eef1f5" strokeWidth="14" />
                  <circle
                    cx="66" cy="66" r="54" fill="none" stroke="var(--color-brand)" strokeWidth="14" strokeLinecap="round"
                    strokeDasharray={`${(RING * Math.min(coverage, 100)) / 100} ${RING}`}
                    transform="rotate(-90 66 66)"
                  />
                  <text x="66" y="74" textAnchor="middle" fontSize="26" fontWeight="700" fill="var(--color-ink)">
                    {Math.round(coverage)}%
                  </text>
                </svg>
                <div className="space-y-2.5 text-sm">
                  <p><span className="font-bold">{owned}개</span> <span className="text-muted">요구 스킬 보유</span></p>
                  <p><span className="font-bold text-miss-text">{total - owned}개</span> <span className="text-muted">더 배울 스킬 (전체 {total}개 중)</span></p>
                </div>
              </div>
              <p className="text-sm leading-relaxed text-muted">커버리지 = 이 공고가 요구하는 스킬(필수·우대) 중 내가 가진 비율</p>
            </section>

            <section aria-label="더 배우면 좋은 스킬" className="card flex min-w-0 flex-[2_1_460px] flex-col gap-4 p-7">
              <div>
                <h2 className="text-xl font-bold">더 배우면 좋은 스킬</h2>
                <p className="mt-1 text-sm text-muted">이 공고가 요구하는 스킬 중 아직 없는 것입니다. 필수 스킬을 먼저 두었습니다.</p>
              </div>
              {missing.length === 0 && <p className="text-sm text-muted">이 공고가 요구하는 스킬을 모두 갖추고 있습니다.</p>}
              <ul className="flex flex-wrap gap-2">
                {missing.map((m) => (
                  <li key={m.skill} className="flex items-center gap-2 rounded-lg border border-line bg-surface px-3 py-2">
                    <span className="text-[15px] font-semibold">{m.skill}</span>
                    <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${m.required ? 'bg-miss-soft text-miss-text' : 'bg-soft text-muted'}`}>
                      {m.required ? '필수' : '우대'}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          </div>

          <section aria-label="맞춤 로드맵" className="card space-y-5 p-7">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-xl font-bold">이 공고 맞춤 로드맵</h2>
              {roadmapState === 'loading' && (
                <span className="chip chip-n h-7 text-xs"><Loader size={12} className="animate-spin" aria-hidden="true" />생성 중</span>
              )}
              {roadmapState === 'done' && <span className="chip h-7 bg-ok-soft text-xs text-ok">생성 완료</span>}
              {roadmapState === 'error' && <span className="chip chip-miss h-7 text-xs">생성 실패</span>}
            </div>
            <RoadmapView roadmap={roadmap} />
            {roadmapState === 'loading' && !roadmap && <p className="text-sm text-muted">선행 관계를 따져 학습 순서를 만드는 중입니다.</p>}
          </section>
        </>
      )}
    </div>
  )
}
