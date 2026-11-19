/**
 * 커리어 멘토
 * 순차 분석(동료·시장 비교 → 그래프 트렌드 → 로드맵) 후 한 페이지 리포트로 보여줌
 */
import { useState } from 'react'
import { Loader, AlertCircle, Check, ArrowRight } from 'lucide-react'
import api from '../api'
import { useAuth } from '../context/AuthContext'
import SkillInput from '../components/SkillInput'
import CategoryInput from '../components/CategoryInput'

/** API 행 누락 시 .skill 접근으로 크래시 나는 것 방지 */
function asNonEmptyString(v) {
  if (v == null) return ''
  return String(v).trim()
}
const validRows = (arr) => (Array.isArray(arr) ? arr.filter((s) => s && asNonEmptyString(s.skill)) : [])
const pct = (v) => (Number.isFinite(Number(v)) ? Math.round(Number(v) * 100) : 0)

/** 그래프 트렌드 점수 = 중요도 × 직군 내 빈도 (빈도 없으면 중요도만) */
function gdsTrendScore(s) {
  const imp = s.importance_score ?? 0
  const cf = Number(s.category_freq)
  return cf > 0 ? imp * cf : imp
}

const ANALYSIS_STEPS = [
  { id: 1, label: '동료 · 시장 비교', desc: '같은 직군 지원자(또는 공고) 스킬 분포' },
  { id: 2, label: '그래프 트렌드', desc: '직군 그래프의 중심 스킬' },
  { id: 3, label: '학습 로드맵', desc: '선행 관계를 지킨 학습 순서' },
]

const SECTIONS = [
  ['sum', '요약'],
  ['peer', '① 동료 지원자'],
  ['market', '② 공고 시장'],
  ['cmp', '③ 한눈에 비교'],
  ['trend', '직군 트렌드'],
  ['road', '학습 로드맵'],
  ['act', '추천 액션'],
]

function errorMessage(err) {
  if (err?.code === 'ERR_NETWORK' || err?.message === 'Network Error') {
    return 'API 서버(포트 8001)에 연결할 수 없습니다. 백엔드가 실행 중인지 확인하세요.'
  }
  const d = err?.response?.data
  if (typeof d?.detail === 'string') return d.detail
  if (Array.isArray(d?.detail)) return d.detail.map((x) => x.msg || JSON.stringify(x)).join('; ')
  if (err?.response?.status) return `서버 오류 (HTTP ${err.response.status}). Neo4j·DB 상태와 백엔드 로그를 확인하세요.`
  return '분석 중 오류가 발생했습니다. 다시 시도하세요.'
}

export default function Mentor() {
  const { user, refresh } = useAuth()
  const [skills, setSkills] = useState(() => (Array.isArray(user?.skills) ? [...user.skills] : []))
  const [category, setCategory] = useState(user?.target_category || '')
  const [analyzing, setAnalyzing] = useState(false)
  const [analysisStep, setAnalysisStep] = useState(0)
  const [live, setLive] = useState(null)
  const [error, setError] = useState('')
  const [activeSection, setActiveSection] = useState('sum')

  const analyze = async () => {
    if (!skills.length || !category) {
      setError('보유 스킬과 희망 직군을 모두 입력하세요.')
      return
    }
    setError('')
    setAnalyzing(true)
    setLive(null)
    setAnalysisStep(1)
    try {
      // 분석에 쓴 직군·스킬을 프로필에 저장 → 같은 직군 동료 풀 비교에 포함
      try {
        await api.patch('/auth/me', { target_category: category, skills })
        refresh()
      } catch {
        /* 만료 등: 비교는 그대로 진행 */
      }
      const { data: competitor } = await api.post('/competitor/compare', { skills, category })
      setLive({ competitor, step: 1 })

      setAnalysisStep(2)
      const { data: trends } = await api.get('/trends/skills', { params: { top_n: 10, category } })
      setLive((prev) => ({ ...prev, trends, step: 2 }))

      setAnalysisStep(3)
      const { data: start } = await api.post('/roadmap/start', { skills, category })
      let roadmap = null
      let roadmapError = null
      for (let i = 0; i < 45; i++) { // 최대 90초: LLM 설명(NVIDIA, 제한 45초) 포함
        await new Promise((r) => setTimeout(r, 2000))
        const { data: poll } = await api.get(`/roadmap/status/${start.task_id}`)
        if (poll.status === 'done') {
          roadmap = poll.result
          break
        }
        if (poll.status === 'error') {
          roadmapError = poll.error || '로드맵 생성 중 서버 오류가 발생했습니다.'
          break
        }
      }
      if (!roadmap && !roadmapError) roadmapError = '로드맵 생성이 90초 안에 끝나지 않았습니다. 잠시 후 다시 시도하세요.'
      setLive((prev) => ({ ...prev, roadmap, roadmapError, step: 3 }))
    } catch (err) {
      setError(errorMessage(err))
      setLive(null)
    } finally {
      setAnalyzing(false)
      setAnalysisStep(4)
    }
  }

  const jump = (id) => {
    setActiveSection(id)
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  const comp = live?.competitor
  const top = validRows(comp?.market_top_skills)
  const bench = validRows(comp?.market_benchmark_skills)
  const marketRows = bench.length ? bench : top
  const benchMap = Object.fromEntries(bench.map((s) => [asNonEmptyString(s.skill), s.frequency]))
  const fromUsers = comp?.source === 'user_db'
  const missingTop = top.filter((s) => !s.i_have)
  // 순위와 점수가 어긋나지 않게 표시 점수 순으로 정렬
  const trendRows = validRows(live?.trends?.skills).sort((a, b) => gdsTrendScore(b) - gdsTrendScore(a))
  const trendMax = Math.max(0.001, ...trendRows.map(gdsTrendScore))
  const mySkills = new Set((comp?.my_skills ?? []).map(asNonEmptyString))
  const roadmap = live?.roadmap
  const steps = Array.isArray(roadmap?.steps) ? roadmap.steps.filter((s) => s && asNonEmptyString(s.skill)) : []
  const gapSet = new Set(steps.map((s) => asNonEmptyString(s.skill)))

  return (
    <div className="mx-auto max-w-[1160px] space-y-7">
      <header className="space-y-2">
        <p className="eyebrow">커리어 멘토</p>
        <h1 className="page-title">나의 커리어 리포트</h1>
        <p className="page-sub">같은 직군 지원자, 실제 공고 시장과 나를 비교하고 다음에 배울 스킬을 순서대로 제안합니다.</p>
      </header>

      <section aria-label="분석 조건" className="card flex flex-wrap items-end gap-4 p-6">
        <div className="min-w-0 flex-[999_1_420px]">
          <label htmlFor="mentor-skills" className="label">
            보유 스킬 <span className="font-normal text-muted">· 마이페이지 프로필에서 불러옴</span>
          </label>
          <SkillInput id="mentor-skills" value={skills} onChange={setSkills} presetsEnabled={false} />
        </div>
        <div className="flex-[1_1_220px]">
          <label htmlFor="mentor-category" className="label">희망 직군</label>
          <CategoryInput id="mentor-category" value={category} onChange={setCategory} allowEmpty={false} />
        </div>
        <button type="button" onClick={analyze} disabled={analyzing || !skills.length || !category} className="btn-primary h-[52px] flex-none">
          {analyzing && <Loader size={15} className="animate-spin" aria-hidden="true" />}
          {analyzing ? '분석 중…' : live ? '다시 분석' : '분석 시작'}
        </button>
        <p className="basis-full text-xs text-muted">분석에 쓴 직군과 스킬은 프로필에 저장되어 같은 직군 동료 비교(5명 이상일 때)에 포함됩니다.</p>
      </section>

      {error && (
        <p role="alert" className="flex items-center gap-2 rounded-lg bg-miss-soft px-3 py-2 text-sm text-miss-text">
          <AlertCircle size={15} aria-hidden="true" /> {error}
        </p>
      )}

      {(analyzing || live) && (
        <section aria-label="분석 진행" className="flex flex-wrap gap-3">
          {ANALYSIS_STEPS.map((s) => {
            const done = analysisStep > s.id
            const active = analyzing && analysisStep === s.id
            return (
              <div key={s.id} className="flex flex-[1_1_240px] items-center gap-3 rounded-xl border border-line bg-surface px-4 py-3.5">
                <span
                  className={`flex h-7 w-7 flex-none items-center justify-center rounded-full text-xs font-bold ${
                    done ? 'bg-brand-soft text-brand-dark' : active ? 'bg-ink text-white' : 'bg-soft text-muted'
                  }`}
                >
                  {done ? <Check size={15} strokeWidth={2.6} aria-hidden="true" /> : active ? <Loader size={14} className="animate-spin" aria-hidden="true" /> : s.id}
                </span>
                <div>
                  <p className="text-sm font-semibold">{s.label}</p>
                  <p className="mt-0.5 text-xs text-muted">{s.desc}</p>
                </div>
              </div>
            )
          })}
        </section>
      )}

      {comp && (
        <>
          <nav aria-label="리포트 구간" className="sticky top-0 z-10 -mx-1 flex flex-wrap gap-2 border-y border-line bg-canvas/95 px-1 py-3 backdrop-blur">
            {SECTIONS.map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => jump(id)}
                aria-current={activeSection === id ? 'true' : undefined}
                className={`h-9 rounded-full border px-3.5 text-[13px] font-semibold transition-colors ${
                  activeSection === id ? 'border-ink bg-ink text-white' : 'border-line bg-surface text-body hover:border-[#b8c0cc] hover:text-ink'
                }`}
              >
                {label}
              </button>
            ))}
          </nav>

          <section id="sum" aria-label="요약" className="grid scroll-mt-20 grid-cols-[repeat(auto-fit,minmax(240px,1fr))] gap-4">
            <Metric label="스킬 커버리지" value={`${Math.round(comp.coverage_pct ?? 0)}%`} tone="text-brand-dark"
              sub={`${fromUsers ? '동료' : '시장'} 상위 스킬 ${top.length}개 중 ${top.length - missingTop.length}개 보유`} />
            <Metric label="보완할 스킬" value={`${missingTop.length}개`} tone="text-miss-text" sub="상위 스킬 중 아직 없는 것" />
            <Metric label="비교 기준" value={fromUsers ? `${comp.total_competitors ?? 0}명` : '공고 시장'}
              sub={fromUsers
                ? `같은 직군(${category}) 지원자, 나는 제외${comp.sample_users ? ` · 시연용 예시 지원자 ${comp.sample_users}명 포함` : ''}`
                : '같은 직군 지원자가 5명 미만이라 국내 공고 분포로 비교'} />
          </section>

          <Section id="peer"
            title={fromUsers ? '① 같은 직군 지원자와 나' : '① 시장 벤치마크와 나'}
            sub={fromUsers
              ? `${category} 지원자 ${comp.total_competitors ?? 0}명이 많이 가진 스킬 순서입니다. 막대는 해당 스킬을 가진 비율입니다.`
              : '지원자 표본이 작아 국내 공고로 직군 기준을 만들었습니다. 막대는 해당 직군 공고 중 그 스킬을 요구한 비율입니다.'}>
            {comp.note && <p className="rounded-lg bg-miss-tint px-3 py-2 text-sm text-miss-text">{comp.note}</p>}
            <div className="flex flex-wrap gap-3">
              <ChipBox title="강점 · 많이 요구되고 내가 가진 스킬" items={comp.strengths} kind="me" />
              <ChipBox title={`보완 · ${fromUsers ? '동료는' : '시장은'} 갖췄지만 나는 없는 스킬`} items={comp.weaknesses} kind="miss" />
              <ChipBox title="차별화 · 상위권 밖의 내 스킬" items={comp.unique_skills} kind="n" />
            </div>
            <Bars rows={top.slice(0, 10)} />
          </Section>

          <Section id="market" title="② 공고 시장이 요구하는 스킬"
            sub={`${category} 공고에서 각 스킬이 요구되는 상대 비중입니다.`}>
            <Bars rows={marketRows.slice(0, 10)} />
          </Section>

          <Section id="cmp" title="③ 동료 · 시장 · 나 한눈에 비교"
            sub="두 기준 모두에서 높은 스킬일수록 먼저 채울 가치가 큽니다.">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[520px] border-collapse text-left text-sm">
                <thead>
                  <tr className="border-b border-line text-xs text-muted">
                    <th scope="col" className="px-3 py-2.5 font-semibold">스킬</th>
                    <th scope="col" className="px-3 py-2.5 font-semibold">{fromUsers ? '동료 보유율' : '벤치마크 비중'}</th>
                    <th scope="col" className="px-3 py-2.5 font-semibold">공고 요구 비중</th>
                    <th scope="col" className="px-3 py-2.5 font-semibold">나</th>
                  </tr>
                </thead>
                <tbody>
                  {top.slice(0, 10).map((s) => {
                    const name = asNonEmptyString(s.skill)
                    const mk = benchMap[name]
                    return (
                      <tr key={name} className="border-b border-[#eef1f5]">
                        <td className="px-3 py-3 font-semibold">{name}</td>
                        <td className="px-3 py-3">{pct(s.frequency)}%</td>
                        <td className="px-3 py-3">{mk != null ? `${pct(mk)}%` : '—'}</td>
                        <td className="px-3 py-3"><HaveTag have={s.i_have} /></td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </Section>

          {live.step >= 2 && (
            <Section id="trend" title="직군 트렌드"
              sub={`${category} 직군에서 중심이 되는 스킬입니다.`}
              help={`국내 ${category} 공고의 요구 비율에, 국내·해외(인도·미국 등) 공고 6.2만 건에서 그 스킬이 다른 스킬과 함께 쓰이는 정도(중심도)를 곱한 점수입니다. 최고값을 100으로 맞췄습니다. 요구 비율 순위는 '② 공고 시장'에 있습니다.`}>
              {trendRows.length === 0 ? (
                <p className="text-sm text-muted">트렌드 데이터가 없습니다.</p>
              ) : (
                <div className="grid grid-cols-[repeat(auto-fit,minmax(190px,1fr))] gap-3">
                  {trendRows.slice(0, 8).map((s, i) => {
                    const name = asNonEmptyString(s.skill)
                    const score = Math.round((gdsTrendScore(s) / trendMax) * 100)
                    return (
                      <div key={name} className="rounded-xl bg-canvas p-4">
                        <div className="flex items-center justify-between">
                          <p className="text-xs font-bold text-muted">{i + 1}위</p>
                          {mySkills.has(name) && <span className="text-xs font-semibold text-brand-dark">보유</span>}
                        </div>
                        <p className="mt-1 truncate text-[17px] font-bold">{name}</p>
                        <div className="bar-track mt-3 h-1.5">
                          <div className="h-full rounded-full bg-brand" style={{ width: `${score}%` }} />
                        </div>
                        <p className="mt-1.5 text-xs text-muted">상대 점수 {score}</p>
                      </div>
                    )
                  })}
                </div>
              )}
            </Section>
          )}

          {live.step >= 3 && (
            <Section id="road" title="학습 로드맵"
              sub="선행 관계를 지켜 배우는 순서입니다. 이미 가진 스킬은 건너뜁니다.">
              {live.roadmapError && (
                <p role="alert" className="flex items-start gap-2 rounded-lg bg-miss-soft px-3 py-2 text-sm text-miss-text">
                  <AlertCircle size={16} className="mt-0.5 flex-none" aria-hidden="true" /> {live.roadmapError}
                </p>
              )}
              {typeof roadmap?.explanation === 'string' && roadmap.explanation.trim() && (
                <div className="rounded-xl bg-brand-tint px-5 py-4 text-sm leading-7 text-[#24324f]">
                  <p className="mb-1 text-[13px] font-bold text-brand-dark">로드맵 설명</p>
                  <p className="whitespace-pre-wrap">{roadmap.explanation.trim()}</p>
                </div>
              )}
              {roadmap && steps.length === 0 && <p className="text-sm text-muted">이미 목표에 필요한 스킬을 잘 갖추고 있습니다.</p>}
              {steps.length > 0 && (
                <ol className="flex flex-wrap items-stretch gap-2">
                  {steps.map((st, i) => {
                    const pre = (Array.isArray(st.prerequisites) ? st.prerequisites : []).map(asNonEmptyString).filter(Boolean)
                    const preText = pre.length
                      ? `선행: ${pre.map((p) => (gapSet.has(p) ? p : `${p}(보유)`)).join(' · ')}`
                      : '선행 없음'
                    return (
                      <li key={`${st.step}-${st.skill}`} className="flex items-center gap-2">
                        <div className={`w-[170px] rounded-xl border-[1.5px] bg-surface px-4 py-3.5 ${i === 0 ? 'border-brand' : 'border-line-strong'}`}>
                          <p className="text-xs font-bold text-muted">STEP {i + 1}</p>
                          <p className="mt-1 truncate text-base font-bold">{asNonEmptyString(st.skill)}</p>
                          <p className="mt-1 text-xs text-muted">{preText}</p>
                        </div>
                        {i < steps.length - 1 && <ArrowRight size={18} className="text-[#8c95a3]" aria-hidden="true" />}
                      </li>
                    )
                  })}
                </ol>
              )}
            </Section>
          )}

          {missingTop.length > 0 && (
            <Section id="act" title="추천 액션" sub="아직 없는 스킬 중 비중이 높은 10개입니다.">
              <ol className="flex flex-wrap gap-2.5">
                {missingTop.slice(0, 10).map((s, i) => (
                  <li key={asNonEmptyString(s.skill)} className="flex items-center gap-2.5 rounded-xl border border-line px-3.5 py-2.5">
                    <span className="flex h-6 w-6 items-center justify-center rounded-full bg-miss-soft text-xs font-bold text-miss-text">{i + 1}</span>
                    <span className="text-sm font-semibold">{asNonEmptyString(s.skill)}</span>
                    <span className="text-[13px] text-muted">{pct(s.frequency)}%</span>
                  </li>
                ))}
              </ol>
            </Section>
          )}
        </>
      )}
    </div>
  )
}

function Metric({ label, value, sub, tone = 'text-ink' }) {
  return (
    <div className="card p-5">
      <p className="text-[13px] font-semibold text-muted">{label}</p>
      <p className={`mt-2 text-[34px] font-bold leading-none tracking-tight ${tone}`}>{value}</p>
      <p className="mt-2 text-[13px] text-muted">{sub}</p>
    </div>
  )
}

function Section({ id, title, sub, help, children }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="card scroll-mt-20 space-y-5 p-7">
      <div>
        <div className="flex items-center gap-2">
          <h2 id={`${id}-title`} className="text-xl font-bold">{title}</h2>
          {help && (
            <span className="group relative">
              <button type="button" aria-label="점수 설명" aria-describedby={`${id}-help`}
                className="flex h-5 w-5 items-center justify-center rounded-full border border-muted text-xs font-bold text-muted hover:text-body focus:text-body">?</button>
              <span id={`${id}-help`} role="tooltip"
                className="pointer-events-none invisible absolute left-0 top-7 z-10 w-72 rounded-lg bg-body p-3 text-xs leading-relaxed text-white opacity-0 shadow-lg transition group-hover:visible group-hover:opacity-100 group-focus-within:visible group-focus-within:opacity-100">
                {help}
              </span>
            </span>
          )}
        </div>
        {sub && <p className="mt-1.5 text-sm leading-relaxed text-muted">{sub}</p>}
      </div>
      {children}
    </section>
  )
}

function ChipBox({ title, items, kind }) {
  const list = Array.isArray(items) ? items.map(asNonEmptyString).filter(Boolean).slice(0, 8) : []
  const box = { me: 'bg-brand-tint', miss: 'bg-miss-tint', n: 'bg-canvas' }[kind]
  const head = { me: 'text-brand-dark', miss: 'text-miss-text', n: 'text-body' }[kind]
  const chip = { me: 'chip-me', miss: 'chip-miss', n: 'chip-n' }[kind]
  return (
    <div className={`flex-[1_1_260px] rounded-xl p-4 ${box}`}>
      <p className={`mb-2.5 text-[13px] font-bold ${head}`}>{title}</p>
      <div className="flex flex-wrap gap-1.5">
        {list.length ? list.map((s) => <span key={s} className={`chip ${chip} bg-surface`}>{s}</span>) : <span className="text-sm text-muted">해당 없음</span>}
      </div>
    </div>
  )
}

function HaveTag({ have }) {
  return (
    <span className={`inline-block w-[52px] rounded-full py-0.5 text-center text-xs font-semibold ${have ? 'bg-brand-soft text-brand-dark' : 'bg-miss-soft text-miss-text'}`}>
      {have ? '보유' : '미보유'}
    </span>
  )
}

function Bars({ rows }) {
  if (!rows.length) return <p className="text-sm text-muted">데이터가 없습니다.</p>
  return (
    <div className="space-y-2.5">
      {rows.map((s) => {
        const name = asNonEmptyString(s.skill)
        const v = Math.min(100, pct(s.frequency))
        return (
          <div key={name} className="flex items-center gap-3">
            <span className="w-28 flex-none truncate text-sm font-medium">{name}</span>
            <div className="bar-track h-3.5 flex-1 rounded">
              <div className={`h-full rounded ${s.i_have ? 'bg-brand' : 'bg-[#c2c9d3]'}`} style={{ width: `${v}%` }} />
            </div>
            <span className="w-11 flex-none text-right text-[13px] font-semibold">{v}%</span>
            <HaveTag have={s.i_have} />
          </div>
        )
      })}
      <div className="flex gap-4 pt-1 text-xs text-muted">
        <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-sm bg-brand" />내가 보유</span>
        <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-sm bg-[#c2c9d3]" />미보유</span>
      </div>
    </div>
  )
}
