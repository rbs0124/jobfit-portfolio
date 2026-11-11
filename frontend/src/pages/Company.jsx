import { useRef, useState } from 'react'
import { Search, Loader, AlertCircle } from 'lucide-react'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import SkillInput from '../components/SkillInput'
import { formatApiError } from '../utils/apiError'

const RING = 2 * Math.PI * 54

export default function Company() {
  const { user } = useAuth()
  const [skills, setSkills] = useState(() => (Array.isArray(user?.skills) ? [...user.skills] : []))
  const [query, setQuery] = useState('')
  const [companies, setCompanies] = useState(null)
  const [selected, setSelected] = useState(null)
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

  const analyze = async (company) => {
    if (!skills.length) {
      setError('비교할 보유 스킬을 먼저 입력하세요.')
      return
    }
    setSelected(company)
    setResult(null)
    setRoadmap(null)
    setError('')
    setRoadmapState('loading')
    try {
      const { data } = await api.post('/company/analyze', { skills, company_name: company.name })
      setResult(data)
      pollRoadmap(data.roadmap_task_id)
    } catch (err) {
      setError(formatApiError(err))
      setRoadmapState('idle')
    }
  }

  const owned = result ? (result.company_skills || []).filter((s) => (result.user_skills || []).includes(s)).length : 0
  const total = result?.company_skills?.length ?? 0
  const missing = (result?.missing_skills || []).slice(0, 10)
  const maxJobs = Math.max(1, ...missing.map((m) => m.job_count || 0))
  const coverage = Number(result?.coverage ?? 0)

  return (
    <div className="mx-auto max-w-[1160px] space-y-7">
      <header className="space-y-2">
        <p className="eyebrow">기업 분석</p>
        <h1 className="page-title">희망 기업 기준으로 준비도 확인</h1>
        <p className="page-sub">기업의 공고 전체가 요구하는 스킬과 내 스킬을 비교하고, 맞춤 로드맵을 만듭니다.</p>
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
                    onClick={() => analyze(c)}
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

      {result && (
        <>
          <div className="flex flex-wrap items-start gap-6">
            <section aria-label="스킬 커버리지" className="card flex flex-[1_1_320px] flex-col gap-5 p-7">
              <div>
                <p className="text-[13px] text-muted">
                  {result.company}
                  {selected?.job_count != null && ` · 공고 ${selected.job_count}개 기준`}
                </p>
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
                  <p><span className="font-bold text-miss-text">{total - owned}개</span> <span className="text-muted">부족 (전체 {total}개 중)</span></p>
                </div>
              </div>
              <p className="text-[13px] leading-relaxed text-muted">커버리지 = 이 기업 공고들이 요구하는 스킬 중 내가 가진 비율</p>
            </section>

            <section aria-label="부족한 스킬" className="card flex min-w-0 flex-[2_1_460px] flex-col gap-4 p-7">
              <div className="flex items-baseline justify-between gap-3">
                <h2 className="text-xl font-bold">부족한 스킬 Top 10</h2>
                <p className="text-[13px] text-muted">요구 공고 수</p>
              </div>
              {missing.length === 0 && <p className="text-sm text-muted">부족한 스킬이 없습니다.</p>}
              {missing.map((m, i) => (
                <div key={m.skill} className="flex items-center gap-3">
                  <span className="w-5 flex-none text-[13px] font-bold text-muted">{i + 1}</span>
                  <span className="w-28 flex-none truncate text-sm font-semibold">{m.skill}</span>
                  <div className="bar-track h-3 flex-1 rounded">
                    <div className="h-full rounded bg-miss" style={{ width: `${Math.round(((m.job_count || 0) / maxJobs) * 100)}%` }} />
                  </div>
                  <span className="w-12 flex-none text-right text-[13px] text-body">{m.job_count}개</span>
                </div>
              ))}
            </section>
          </div>

          <section aria-label="맞춤 로드맵" className="card space-y-5 p-7">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-xl font-bold">{result.company} 맞춤 로드맵</h2>
              {roadmapState === 'loading' && (
                <span className="chip chip-n h-7 text-xs"><Loader size={12} className="animate-spin" aria-hidden="true" />생성 중</span>
              )}
              {roadmapState === 'done' && <span className="chip h-7 bg-ok-soft text-xs text-ok">생성 완료</span>}
              {roadmapState === 'error' && <span className="chip chip-miss h-7 text-xs">생성 실패</span>}
            </div>
            {roadmap?.explanation && (
              <p className="whitespace-pre-wrap rounded-xl bg-brand-tint px-5 py-4 text-sm leading-7 text-[#24324f]">{roadmap.explanation}</p>
            )}
            {roadmap?.steps?.length > 0 && (
              <ol className="flex flex-wrap gap-2.5">
                {roadmap.steps.slice(0, 8).map((s) => (
                  <li key={s.step} className="flex items-center gap-2.5 rounded-full border border-line-strong bg-surface py-2 pl-2 pr-4">
                    <span className="flex h-[26px] w-[26px] items-center justify-center rounded-full bg-ink text-xs font-bold text-white">{s.step}</span>
                    <span className="text-sm font-semibold">{s.skill}</span>
                  </li>
                ))}
              </ol>
            )}
            {roadmapState === 'loading' && !roadmap && <p className="text-sm text-muted">선행 관계를 따져 학습 순서를 만드는 중입니다.</p>}
          </section>
        </>
      )}
    </div>
  )
}
