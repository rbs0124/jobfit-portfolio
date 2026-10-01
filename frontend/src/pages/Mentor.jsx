/**
 * AI 커리어 멘토
 * 순차 분석 → 동일 직군(또는 시장) 대비 비교 + 트렌드 + 로드맵
 */
import { useState, useRef, useEffect } from 'react'
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  Cell,
  Legend,
  AreaChart,
  Area,
  CartesianGrid,
  RadarChart,
  Radar,
  PolarGrid,
  PolarAngleAxis,
  PolarRadiusAxis,
} from 'recharts'
import {
  Brain,
  Loader,
  TrendingUp,
  Users,
  Map as MapIcon,
  Sparkles,
  AlertCircle,
  BarChart2,
  Check,
  GitCompare,
  Zap,
  Target,
} from 'lucide-react'
import api from '../api'
import SkillInput from '../components/SkillInput'
import CategoryInput from '../components/CategoryInput'

const C = {
  indigo: '#818cf8',
  violet: '#a78bfa',
  green: '#34d399',
  amber: '#fbbf24',
  red: '#f87171',
  cyan: '#22d3ee',
  peerBar: 'rgba(129, 140, 248, 0.85)',
  youBar: 'rgba(52, 211, 153, 0.9)',
}

/** API 행 누락 시 .skill.length 접근으로 크래시 나는 것 방지 */
function asNonEmptyString(v) {
  if (v == null) return ''
  if (typeof v === 'string') return v.trim()
  return String(v).trim()
}

function mentorRevealStyle(delayMs) {
  return {
    animation: 'mentor-reveal 0.55s cubic-bezier(0.22, 1, 0.36, 1) both',
    animationDelay: `${delayMs}ms`,
  }
}

function SurfaceCard({ children, className = '' }) {
  return (
    <div
      className={`rounded-2xl border border-zinc-800/90 bg-zinc-900/40 shadow-sm shadow-black/20 ring-1 ring-white/[0.04] backdrop-blur-[2px] ${className}`}
    >
      {children}
    </div>
  )
}

function ChartTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null
  return (
    <div className="rounded-xl border border-zinc-700 bg-zinc-950/98 px-3 py-2.5 text-xs text-zinc-100 shadow-lg">
      <p className="mb-1 font-medium text-zinc-300">{label}</p>
      {payload.map((p) => (
        <p key={p.name} className="font-mono text-[11px] tabular-nums" style={{ color: p.color }}>
          {p.name}: {typeof p.value === 'number' ? `${p.value.toFixed(0)}%` : p.value}
        </p>
      ))}
    </div>
  )
}

function SectionHeader({
  icon: Icon,
  title,
  sub,
  step,
  eyebrow,
  accent = 'from-indigo-500/90 to-violet-600/90',
}) {
  const eyebrowText =
    eyebrow ??
    (step != null
      ? `STEP ${String(step).padStart(2, '0')} · 인사이트`
      : null)
  return (
    <div className="mb-6 flex items-start gap-4">
      {step != null && (
        <span className="mt-1 flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-full border border-zinc-700 bg-zinc-900/80 text-xs font-semibold tabular-nums text-zinc-200">
          {step}
        </span>
      )}
      <div className="flex min-w-0 flex-1 items-start gap-3">
        <div
          className={`mt-0.5 flex-shrink-0 rounded-xl bg-gradient-to-br ${accent} p-2 shadow-md shadow-black/20`}
        >
          <Icon size={17} className="text-white" strokeWidth={2} />
        </div>
        <div className="min-w-0 flex-1 space-y-1">
          {eyebrowText && (
            <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
              {eyebrowText}
            </p>
          )}
          <h2 className="text-[17px] font-semibold tracking-tight text-white">{title}</h2>
          {sub && (
            <p className="max-w-prose text-sm leading-relaxed text-zinc-400">{sub}</p>
          )}
        </div>
      </div>
    </div>
  )
}

function MetricCard({ label, value, sub, tone = 'zinc' }) {
  const tones = {
    zinc: 'border-zinc-800 bg-zinc-950/50 text-zinc-100',
    emerald: 'border-emerald-900/50 bg-emerald-950/25 text-emerald-50',
    amber: 'border-amber-900/40 bg-amber-950/20 text-amber-50',
    indigo: 'border-indigo-900/50 bg-indigo-950/30 text-indigo-50',
  }
  return (
    <div
      className={`flex flex-col rounded-2xl border p-4 text-left ${tones[tone] ?? tones.zinc}`}
    >
      <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-zinc-500">{label}</p>
      <p className="mt-2 text-2xl font-semibold tabular-nums tracking-tight">{value}</p>
      {sub && <p className="mt-1.5 text-xs leading-snug text-zinc-500">{sub}</p>}
    </div>
  )
}

/** PREREQUISITE 1:N을 표처럼: 기반(선행) → 파생. 복합 선행은 한 셀에 칩 여러 개. */
function buildRoadmapDerivationRows(steps) {
  const list = Array.isArray(steps)
    ? steps.filter((st) => st && asNonEmptyString(st.skill))
    : []
  if (!list.length) return { roots: [], rows: [] }
  const gap = new Set(list.map((s) => asNonEmptyString(s.skill)))
  const rank = Object.fromEntries(list.map((s, i) => [asNonEmptyString(s.skill), i]))

  const single = new Map()
  const multi = new Map()

  for (const st of list) {
    const skillName = asNonEmptyString(st.skill)
    const preds = (Array.isArray(st.prerequisites) ? st.prerequisites : [])
      .map((p) => asNonEmptyString(p))
      .filter((p) => p && gap.has(p))
    if (preds.length === 0) continue
    if (preds.length === 1) {
      const p = preds[0]
      if (!single.has(p)) single.set(p, new Set())
      single.get(p).add(skillName)
    } else {
      const sorted = [...preds].sort()
      const key = sorted.join(' · ')
      if (!multi.has(key)) multi.set(key, { parts: sorted, children: new Set() })
      multi.get(key).children.add(skillName)
    }
  }

  const roots = list
    .filter((s) => {
      const preds = Array.isArray(s.prerequisites) ? s.prerequisites : []
      return !preds.some((p) => gap.has(asNonEmptyString(p)))
    })
    .map((s) => asNonEmptyString(s.skill))

  const rows = []
  for (const [base, kids] of single) {
    rows.push({
      id: `s:${base}`,
      kind: 'single',
      bases: [base],
      derived: [...kids].sort((a, b) => (rank[a] ?? 0) - (rank[b] ?? 0)),
    })
  }
  for (const [key, data] of multi) {
    rows.push({
      id: `m:${key}`,
      kind: 'multi',
      bases: data.parts,
      derived: [...data.children].sort((a, b) => (rank[a] ?? 0) - (rank[b] ?? 0)),
    })
  }

  rows.sort((a, b) => {
    const ia = Math.min(...a.bases.map((x) => rank[x] ?? 999))
    const ib = Math.min(...b.bases.map((x) => rank[x] ?? 999))
    return ia - ib
  })

  return { roots: [...new Set(roots)], rows }
}

function RoadmapRelationDiagram({ steps }) {
  const { roots, rows } = buildRoadmapDerivationRows(steps)
  if (!Array.isArray(steps) || steps.length === 0) return null

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <p className="text-center text-xs leading-relaxed text-zinc-500">
        관계형 DB의 FK–참조처럼,{' '}
        <span className="text-zinc-400">기반(선행)</span>을 하나의 묶음으로 보면 그 위에 쌓이는{' '}
        <span className="text-zinc-400">파생</span> 스킬이 오른쪽 열에 모입니다. 선행이 여럿이면 한 행에 칩으로 묶었습니다.
      </p>

      {roots.length > 0 && (
        <div className="rounded-2xl border border-zinc-800 bg-zinc-950/40 p-4">
          <p className="mb-2 text-[10px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
            시작점 (갭 서브그래프에서 들어오는 선행 없음)
          </p>
          <div className="flex flex-wrap gap-2">
            {roots.map((r) => (
              <span
                key={r}
                className="rounded-lg border border-emerald-900/45 bg-emerald-950/25 px-2.5 py-1 text-xs text-emerald-100"
              >
                {r}
              </span>
            ))}
          </div>
        </div>
      )}

      {rows.length > 0 && (
        <div className="overflow-x-auto rounded-2xl border border-zinc-800/90">
          <table className="w-full min-w-[20rem] border-collapse text-left text-sm md:min-w-[36rem]">
            <thead>
              <tr className="border-b border-zinc-800 bg-zinc-900/60">
                <th className="w-[38%] px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.12em] text-zinc-500">
                  기반 (선행)
                </th>
                <th className="px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.12em] text-zinc-500">
                  파생 (이어서)
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-b border-zinc-800/50 last:border-b-0">
                  <td className="align-top px-4 py-3">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {row.kind === 'multi' && (
                        <span className="rounded border border-amber-800/50 bg-amber-950/40 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-200/95">
                          복합
                        </span>
                      )}
                      {row.bases.map((b) => (
                        <span
                          key={b}
                          className="rounded-md border border-violet-800/55 bg-violet-950/35 px-2 py-0.5 text-xs font-medium text-violet-100"
                        >
                          {b}
                        </span>
                      ))}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex flex-wrap gap-2">
                      {row.derived.map((d) => (
                        <span
                          key={d}
                          className="rounded-md border border-zinc-600/70 bg-zinc-900/70 px-2 py-1 text-xs text-zinc-200"
                        >
                          {d}
                        </span>
                      ))}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {rows.length === 0 && roots.length > 0 && (
        <p className="text-xs leading-relaxed text-zinc-500">
          이 갭 집합 안에는 서로를 가리키는 PREREQUISITE가 없어 1:N 표로 묶을 관계가 없습니다. 위 시작점만 해당합니다.
        </p>
      )}
    </div>
  )
}

function gdsTrendScore(s) {
  const imp = s.importance_score ?? 0
  const cf = s.category_freq
  if (cf != null && Number(cf) > 0) return imp * Number(cf)
  return imp
}

const ANALYSIS_STEPS = [
  { id: 1, label: '동일 직군 풀 · 시장 벤치마크', desc: '다른 지원자(또는 공고) 대비 스킬 분포' },
  { id: 2, label: '그래프 기반 트렌드', desc: 'GDS 상위 스킬' },
  { id: 3, label: 'AI 학습 로드맵', desc: '선행 관계 · 순서' },
]

export default function Mentor() {
  const [skills, setSkills] = useState([])
  const [category, setCategory] = useState('')
  const [analyzing, setAnalyzing] = useState(false)
  const [analysisStep, setAnalysisStep] = useState(0)
  const [live, setLive] = useState(null)
  const [error, setError] = useState('')
  const resultRef = useRef(null)
  const presRefSummary = useRef(null)
  const presRefPeer = useRef(null)
  const presRefMarket = useRef(null)
  const presRefDual = useRef(null)
  const presRefTrends = useRef(null)
  const presRefRoadmap = useRef(null)
  const [presentationAct, setPresentationAct] = useState(-1)

  useEffect(() => {
    if (!localStorage.getItem('token')) return
    api
      .get('/auth/me')
      .then(({ data }) => {
        if (Array.isArray(data.skills) && data.skills.length) setSkills(data.skills)
        if (data.target_category) setCategory(data.target_category)
      })
      .catch(() => {})
  }, [])

  const analyze = async () => {
    if (!skills.length || !category) {
      setError('보유 스킬과 목표 직무를 모두 입력하세요')
      return
    }
    setError('')
    setAnalyzing(true)
    setLive(null)
    setAnalysisStep(0)
    setPresentationAct(-1)

    try {
      const token = localStorage.getItem('token')
      if (token) {
        try {
          await api.patch('/auth/me', { target_category: category, skills })
        } catch {
          /* 만료·오프라인 등: 비교 API는 그대로 진행 */
        }
      }
      setAnalysisStep(1)
      const competitorRes = await api.post('/competitor/compare', { skills, category })
      setLive({ competitor: competitorRes.data, step: 1 })
      setTimeout(() => resultRef.current?.scrollIntoView({ behavior: 'smooth' }), 150)

      setAnalysisStep(2)
      const trendRes = await api.get('/trends/skills', { params: { top_n: 10, category } })
      setLive((prev) => ({ ...prev, trends: trendRes.data, step: 2 }))

      setAnalysisStep(3)
      const roadmapRes = await api.post('/roadmap/start', { skills })
      const tid = roadmapRes.data.task_id
      let roadmap = null
      let roadmapError = null
      for (let i = 0; i < 10; i++) {
        await new Promise((r) => setTimeout(r, 2000))
        const { data: poll } = await api.get(`/roadmap/status/${tid}`)
        if (poll.status === 'done') {
          roadmap = poll.result
          break
        }
        if (poll.status === 'error') {
          roadmapError = poll.error || '로드맵 생성 중 서버 오류가 발생했습니다.'
          break
        }
      }
      setLive((prev) => ({ ...prev, roadmap, roadmapError, step: 3 }))
      setTimeout(() => resultRef.current?.scrollIntoView({ behavior: 'smooth' }), 200)
    } catch (err) {
      let msg = '분석 중 오류가 발생했습니다. 다시 시도하세요.'
      if (err?.code === 'ERR_NETWORK' || err?.message === 'Network Error') {
        msg =
          'API 서버(포트 8001)에 연결할 수 없습니다. 다른 터미널에서 uvicorn이 실행 중인지 확인하세요.'
      } else if (err?.response?.status === 0) {
        msg = '요청이 차단되었거나 서버에 닿지 않습니다. 백엔드와 Neo4j 실행 여부를 확인하세요.'
      } else {
        const d = err?.response?.data
        if (typeof d?.detail === 'string') {
          msg = d.detail
        } else if (Array.isArray(d?.detail)) {
          msg = d.detail.map((x) => x.msg || JSON.stringify(x)).join('; ')
        } else if (d?.detail != null) {
          msg = String(d.detail)
        } else if (err?.response?.status) {
          msg = `서버 오류 (HTTP ${err.response.status}). Neo4j·DB가 꺼져 있으면 터미널 로그를 확인하세요.`
        }
      }
      setError(msg)
      setLive(null)
    } finally {
      setAnalyzing(false)
      setAnalysisStep(3)
    }
  }

  const comp = live?.competitor
  const trends = live?.trends
  const roadmap = live?.roadmap
  const roadmapError = live?.roadmapError

  const marketTopSkillsSafe = Array.isArray(comp?.market_top_skills)
    ? comp.market_top_skills.filter((s) => s && asNonEmptyString(s.skill))
    : []
  const marketBenchmarkSafe = Array.isArray(comp?.market_benchmark_skills)
    ? comp.market_benchmark_skills.filter((s) => s && asNonEmptyString(s.skill))
    : []

  const trendSkills = Array.isArray(trends?.skills)
    ? trends.skills.filter((s) => s && asNonEmptyString(s.skill))
    : []
  const trendMax = Math.max(0.001, ...trendSkills.map(gdsTrendScore))
  const trendBars = trendSkills.slice(0, 8).map((s) => {
    const raw = gdsTrendScore(s)
    const norm = trendMax > 0 ? Math.min(1, raw / trendMax) : 0
    const sk = asNonEmptyString(s.skill)
    const have = Array.isArray(comp?.my_skills) && comp.my_skills.some((m) => asNonEmptyString(m) === sk)
    return {
      name: sk.length > 12 ? `${sk.slice(0, 10)}…` : sk,
      fullSkill: sk,
      가중치: norm,
      pct: Math.round(norm * 100),
      have,
      fill: have ? C.green : C.violet,
    }
  })

  const competitorSkills =
    marketTopSkillsSafe.slice(0, 8).map((s) => {
      const name = asNonEmptyString(s.skill)
      return {
        name: name.length > 12 ? `${name.slice(0, 10)}…` : name,
        fullSkill: name,
        빈도: s.frequency,
        pct: Math.round((s.frequency ?? 0) * 100),
        iHave: s.i_have,
        fill: s.i_have ? C.green : C.red,
      }
    })

  const peerCompareData =
    marketTopSkillsSafe.slice(0, 6).map((s) => {
      const name = asNonEmptyString(s.skill)
      const poolPct = Math.round((s.frequency ?? 0) * 100)
      return {
        name: name.length > 14 ? `${name.slice(0, 12)}…` : name,
        fullName: name,
        peer: poolPct,
        // 보유여도 "시장/풀 비중"과 같은 눈금 — 숙련·완전 충족을 100%로 두지 않음
        you: s.i_have ? poolPct : 0,
      }
    })

  const radarCompareData = peerCompareData.map((d) => ({
    subject: d.name,
    fullName: d.fullName,
    peer: d.peer,
    you: d.you,
  }))

  const mbFreqMap = Object.fromEntries(
    marketBenchmarkSafe.map((s) => [asNonEmptyString(s.skill), Number(s.frequency ?? 0)]),
  )

  const dualCompareData =
    marketTopSkillsSafe.slice(0, 6).map((s) => {
      const fullName = asNonEmptyString(s.skill)
      const mf = mbFreqMap[fullName]
      const poolPct = Math.round((s.frequency ?? 0) * 100)
      const marketPct = mf != null ? Math.round(mf * 100) : poolPct
      return {
        name: fullName.length > 14 ? `${fullName.slice(0, 12)}…` : fullName,
        fullName,
        pool: poolPct,
        market: marketPct,
        you: s.i_have ? marketPct : 0,
      }
    })

  const marketFromJobsSkills =
    marketBenchmarkSafe.length > 0
      ? marketBenchmarkSafe.slice(0, 8).map((s) => {
          const full = asNonEmptyString(s.skill)
          return {
            name: full.length > 12 ? `${full.slice(0, 10)}…` : full,
            fullSkill: full,
            빈도: s.frequency,
            pct: Math.round((s.frequency ?? 0) * 100),
            iHave: s.i_have,
            fill: s.i_have ? C.green : C.red,
          }
        })
      : competitorSkills

  const fromUsers = comp?.source === 'user_db'
  const poolRadarLegend = fromUsers ? '동일 직군 풀 %' : '벤치마크 %'

  const coverage = comp?.coverage_pct ?? 0
  const missingCount = marketTopSkillsSafe.filter((s) => !s.i_have).length ?? 0
  const totalPeers = comp?.total_competitors ?? 0
  const strengths = comp?.strengths ?? []
  const weaknesses = comp?.weaknesses ?? []
  const uniqueSkills = comp?.unique_skills ?? []

  const showBlock = (minStep) => live && live.step >= minStep

  const presFocus = (actIndex) => {
    if (presentationAct < 0) return ''
    return presentationAct === actIndex
      ? 'ring-2 ring-indigo-400/40 shadow-[0_0_36px_-8px_rgba(99,102,241,0.45)]'
      : 'opacity-[0.7]'
  }

  return (
    <div className="relative min-h-full">
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_70%_45%_at_50%_-12%,rgba(99,102,241,0.1),transparent_65%)]" />

      {live?.competitor && (
        <nav
          className="pointer-events-auto fixed right-3 top-28 z-30 hidden flex-col gap-1 rounded-2xl border border-zinc-800/90 bg-zinc-950/92 p-2 shadow-xl backdrop-blur-sm md:flex"
          aria-label="리포트 구간 이동"
        >
          {[
            ['요약', presRefSummary, 0],
            ['① 풀', presRefPeer, 1],
            ['② 시장', presRefMarket, 2],
            ['③ 통합', presRefDual, 3],
            ...(live?.trends ? [['트렌드', presRefTrends, 4]] : []),
            ...((roadmap || roadmapError) && live && live.step >= 3
              ? [['로드맵', presRefRoadmap, 5]]
              : []),
          ].map(([label, r, act]) => (
            <button
              key={label}
              type="button"
              className={`max-w-[6rem] rounded-lg px-2 py-1.5 text-left text-[10px] font-semibold leading-snug transition-colors ${
                presentationAct === act
                  ? 'bg-indigo-600 text-white'
                  : 'text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100'
              }`}
              onClick={() => {
                setPresentationAct(act)
                r.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
              }}
            >
              {label}
            </button>
          ))}
        </nav>
      )}

      <div className="relative mx-auto max-w-6xl space-y-8 px-0 sm:px-1">
        <header style={mentorRevealStyle(0)} className="space-y-2">
          <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-zinc-500">
            커리어 리포트
          </p>
          <h1 className="flex flex-wrap items-center gap-3 text-3xl font-semibold tracking-tight text-white">
            <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-gradient-to-br from-indigo-500 to-violet-600 shadow-md shadow-indigo-900/30">
              <Brain size={22} className="text-white" strokeWidth={2} />
            </span>
            AI 커리어 멘토
          </h1>
          <p className="max-w-prose text-sm leading-relaxed text-zinc-400">
            결과는 아래에서 <span className="text-zinc-300">요약 → ①동료 풀 → ②공고 시장 → ③통합 → 트렌드 → 로드맵</span> 순으로 이어집니다.
            오른쪽 탭을 누르면 해당 구간으로 스크롤됩니다.
          </p>
        </header>

        <SurfaceCard className="p-5 md:p-6">
          <SkillInput
            value={skills}
            onChange={setSkills}
            placeholder="보유 스킬 입력 후 Enter (예: Python, React)"
          />
          <p className="mt-2 text-xs leading-relaxed text-zinc-500">
            로그인 상태에서 분석하면 <span className="text-zinc-400">희망 직군</span>과{' '}
            <span className="text-zinc-400">스택</span>이 프로필에 저장되어, 같은 직군 동료 풀(최소 30명
            이상) 비교에 포함됩니다.
          </p>
          <div className="mt-4 flex gap-3">
            <div className="flex-1">
              <p className="mb-1.5 text-xs font-medium text-zinc-400">희망 직군 · 동료 스택 비교 기준</p>
              <CategoryInput value={category} onChange={setCategory} />
            </div>
            <button
              type="button"
              onClick={analyze}
              disabled={analyzing || !skills.length || !category}
              className="flex items-center gap-2 whitespace-nowrap rounded-xl bg-indigo-600 px-6 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-500 disabled:opacity-40"
            >
              {analyzing ? (
                <>
                  <Loader size={14} className="animate-spin" /> 분석 중…
                </>
              ) : (
                <>
                  <Sparkles size={14} /> 분석 시작
                </>
              )}
            </button>
          </div>
          {error && (
            <p className="mt-3 flex items-center gap-1.5 text-sm text-red-400">
              <AlertCircle size={14} className="flex-shrink-0" /> {error}
            </p>
          )}
        </SurfaceCard>

        {(analyzing || live) && (
          <div ref={resultRef} className="space-y-6">
            {analyzing && (
              <SurfaceCard className="p-6" style={mentorRevealStyle(0)}>
                <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-zinc-500">
                  진행 상태
                </p>
                <p className="mb-5 text-base font-medium text-white">단계별로 분석 중입니다</p>
                <div className="space-y-2.5">
                  {ANALYSIS_STEPS.map((s) => {
                    const done =
                      analysisStep > s.id || (!analyzing && (live?.step ?? 0) >= s.id)
                    const active = analyzing && analysisStep === s.id
                    return (
                      <div
                        key={s.id}
                        className={`flex items-center gap-4 rounded-xl border px-4 py-3 transition-colors ${
                          done
                            ? 'border-emerald-900/50 bg-emerald-950/20'
                            : active
                              ? 'border-indigo-600/50 bg-indigo-950/25'
                              : 'border-zinc-800/90 bg-zinc-950/40'
                        }`}
                      >
                        <div
                          className={`flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-full text-xs font-semibold tabular-nums ${
                            done
                              ? 'border border-emerald-500/30 bg-emerald-950/50 text-emerald-300'
                              : active
                                ? 'border border-indigo-500/40 bg-indigo-950/50 text-indigo-200'
                                : 'border border-zinc-800 bg-zinc-900 text-zinc-600'
                          }`}
                        >
                          {done ? <Check size={18} /> : active ? <Loader size={16} className="animate-spin" /> : s.id}
                        </div>
                        <div className="min-w-0 flex-1 text-left">
                          <p className="text-sm font-medium text-zinc-100">{s.label}</p>
                          <p className="text-xs leading-relaxed text-zinc-500">{s.desc}</p>
                        </div>
                      </div>
                    )
                  })}
                </div>
              </SurfaceCard>
            )}

            {live?.competitor && (
              <div ref={presRefSummary} className="scroll-mt-28">
              <SurfaceCard
                className={`p-5 md:p-6 transition-all duration-700 ${presFocus(0)}`}
                style={mentorRevealStyle(0)}
              >
                <SectionHeader
                  step={1}
                  eyebrow="스냅샷 · 벤치마크"
                  icon={GitCompare}
                  title="요약 지표"
                  sub="상위 스킬 풀 대비 나의 커버리지를 한눈에 봅니다."
                  accent="from-emerald-600/90 to-teal-700/90"
                />
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <MetricCard
                    label="스킬 커버리지"
                    value={`${coverage}%`}
                    sub={`상위 ${competitorSkills.length}개 중 보유 ${competitorSkills.filter((s) => s.fill === C.green).length}`}
                    tone="emerald"
                  />
                  <MetricCard
                    label="보완 스킬"
                    value={`${missingCount}개`}
                    sub="시장 상위 대비 미보유"
                    tone="amber"
                  />
                  <MetricCard
                    label="비교 모드"
                    value={fromUsers ? `${totalPeers}명` : '시장'}
                    sub={fromUsers ? 'DB 동일 직군 지원자' : '공고 분포(지원자 30명 미만)'}
                    tone="indigo"
                  />
                </div>
              </SurfaceCard>
              </div>
            )}

            {live?.competitor && (
              <div ref={presRefPeer} className="scroll-mt-28">
              <SurfaceCard
                className={`p-5 md:p-6 transition-all duration-700 ${presFocus(1)}`}
                style={mentorRevealStyle(80)}
              >
                <SectionHeader
                  eyebrow="프레젠테이션 ①"
                  icon={Users}
                  title={fromUsers ? '같은 직군 지원자 풀과 나' : '시장 벤치마크와 나'}
                  sub={
                    fromUsers
                      ? `등록된 동일 직군 프로필 ${totalPeers}명 기준 상위 스킬 분포와 나를 겹쳐 봅니다.`
                      : '지원자 표본이 작아 공고·그래프 가중치로 직군 벤치마크를 구성했습니다.'
                  }
                  accent="from-sky-600/90 to-indigo-700/90"
                />
                {comp.note && (
                  <div className="mb-5 rounded-xl border border-amber-900/40 bg-amber-950/25 px-3 py-2.5 text-sm leading-relaxed text-amber-100/95">
                    {comp.note}
                  </div>
                )}

                <div className="mb-6 grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div className="rounded-2xl border border-emerald-900/45 bg-emerald-950/20 p-4">
                    <div className="mb-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-emerald-300">
                      <Zap size={14} strokeWidth={2} />
                      <span className="text-[11px] font-semibold uppercase tracking-[0.1em]">강점</span>
                      <span className="text-xs text-zinc-500">많이 요구되며 내가 보유</span>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {strengths.slice(0, 8).map((sk) => (
                        <span
                          key={sk}
                          className="rounded-lg border border-emerald-800/40 bg-emerald-950/40 px-2 py-0.5 text-xs text-emerald-100"
                        >
                          {sk}
                        </span>
                      ))}
                      {strengths.length === 0 && (
                        <span className="text-sm text-zinc-500">해당 없음</span>
                      )}
                    </div>
                  </div>
                  <div className="rounded-2xl border border-red-900/40 bg-red-950/20 p-4">
                    <div className="mb-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-red-300">
                      <Target size={14} strokeWidth={2} />
                      <span className="text-[11px] font-semibold uppercase tracking-[0.1em]">보완</span>
                      <span className="text-xs text-zinc-500">풀에서 자주 쌓는 스킬</span>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {weaknesses.slice(0, 8).map((sk) => (
                        <span
                          key={sk}
                          className="rounded-lg border border-red-900/35 bg-red-950/35 px-2 py-0.5 text-xs text-red-100"
                        >
                          {sk}
                        </span>
                      ))}
                      {weaknesses.length === 0 && (
                        <span className="text-sm text-zinc-500">해당 없음</span>
                      )}
                    </div>
                  </div>
                  <div className="rounded-2xl border border-violet-900/45 bg-violet-950/25 p-4">
                    <div className="mb-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-violet-200">
                      <Sparkles size={14} strokeWidth={2} />
                      <span className="text-[11px] font-semibold uppercase tracking-[0.1em]">차별화</span>
                      <span className="text-xs text-zinc-500">상위 풀 밖의 내 스킬</span>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {uniqueSkills.slice(0, 8).map((sk) => (
                        <span
                          key={sk}
                          className="rounded-lg border border-violet-800/40 bg-violet-950/40 px-2 py-0.5 text-xs text-violet-100"
                        >
                          {sk}
                        </span>
                      ))}
                      {uniqueSkills.length === 0 && (
                        <span className="text-sm text-zinc-500">없음</span>
                      )}
                    </div>
                  </div>
                </div>

                {peerCompareData.length > 0 && (
                  <div className="space-y-6">
                    <div className="rounded-2xl border border-zinc-800/80 bg-zinc-950/30 p-4">
                      <p className="mb-1 text-sm font-medium text-zinc-200">
                        스킬별 수치 비교
                      </p>
                      <p className="mb-4 text-xs leading-relaxed text-zinc-500">
                        풀(또는 시장)의 스킬 비중과 같은 0–100 눈금으로, 보유 스킬은 그 비중만큼만 표시합니다. (보유=항상 100% 아님)
                      </p>
                      <ResponsiveContainer width="100%" height={252}>
                        <BarChart
                          data={peerCompareData}
                          layout="vertical"
                          margin={{ left: 6, right: 14 }}
                          barGap={4}
                        >
                          <XAxis
                            type="number"
                            domain={[0, 100]}
                            tick={{ fill: '#a1a1aa', fontSize: 11 }}
                            tickFormatter={(v) => `${v}%`}
                            axisLine={false}
                            tickLine={false}
                          />
                          <YAxis
                            type="category"
                            dataKey="name"
                            width={100}
                            tick={{ fill: '#e4e4e7', fontSize: 12 }}
                            axisLine={false}
                            tickLine={false}
                          />
                          <Tooltip
                            content={({ active, payload, label }) => {
                              if (!active || !payload?.length) return null
                              const row = payload[0]?.payload
                              return (
                                <div className="rounded-xl border border-zinc-700 bg-zinc-950/98 px-3 py-2 text-xs shadow-lg">
                                  <p className="mb-1 font-medium text-zinc-300">
                                    {row?.fullName || label}
                                  </p>
                                  {payload.map((p) => (
                                    <p
                                      key={p.name}
                                      className="font-mono tabular-nums"
                                      style={{ color: p.color }}
                                    >
                                      {p.name}: {p.value}%
                                    </p>
                                  ))}
                                </div>
                              )
                            }}
                          />
                          <Legend
                            wrapperStyle={{ fontSize: 11, paddingTop: 10 }}
                            formatter={(v) => (
                              <span className="text-zinc-400">{v}</span>
                            )}
                          />
                          <Bar
                            dataKey="peer"
                            name={poolRadarLegend}
                            fill={C.peerBar}
                            radius={[0, 6, 6, 0]}
                            maxBarSize={16}
                          />
                          <Bar
                            dataKey="you"
                            name="나 · 보유(풀비중)"
                            fill={C.youBar}
                            radius={[0, 6, 6, 0]}
                            maxBarSize={16}
                          />
                        </BarChart>
                      </ResponsiveContainer>
                    </div>

                    <details className="rounded-2xl border border-zinc-800/70 bg-zinc-950/20 [&_summary::-webkit-details-marker]:hidden">
                      <summary className="flex cursor-pointer list-none items-center justify-between gap-2 px-4 py-3 text-sm font-medium text-zinc-300 hover:bg-zinc-900/40">
                        <span>레이더 · 추이 곡선 (부가 · 클릭하여 펼치기)</span>
                      </summary>
                      <div className="border-t border-zinc-800/80 px-3 pb-4 pt-2 sm:px-4">
                        <p className="mb-4 text-xs text-zinc-500">
                          같은 수치를 다른 형태로 보고 싶을 때만 사용하세요.
                        </p>
                        <div className="grid items-stretch gap-8 lg:grid-cols-2">
                      <div className="flex min-h-[260px] flex-col rounded-2xl border border-zinc-800/80 bg-zinc-950/30 p-4">
                        <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-zinc-500">
                          레이더 · 스킬 축마다 나 vs 풀
                        </p>
                        <p className="mb-3 text-xs leading-relaxed text-zinc-400">
                          바깥 축은 풀 비중, 안쪽 음영은 보유 시 같은 눈금으로 맞춘 값입니다. (단순 보유 ≠ 100%)
                        </p>
                        <div className="min-h-[240px] w-full flex-1">
                          <ResponsiveContainer width="100%" height={260}>
                            <RadarChart
                              cx="50%"
                              cy="52%"
                              outerRadius="72%"
                              data={radarCompareData}
                            >
                              <PolarGrid stroke="#3f3f46" />
                              <PolarAngleAxis
                                dataKey="subject"
                                tick={{ fill: '#a1a1aa', fontSize: 10 }}
                              />
                              <PolarRadiusAxis
                                angle={45}
                                domain={[0, 100]}
                                tick={{ fill: '#71717a', fontSize: 9 }}
                                tickCount={5}
                              />
                              <Radar
                                name={poolRadarLegend}
                                dataKey="peer"
                                stroke="#818cf8"
                                fill="#818cf8"
                                fillOpacity={0.28}
                                strokeWidth={2}
                              />
                              <Radar
                                name="나 · 보유(풀비중)"
                                dataKey="you"
                                stroke="#34d399"
                                fill="#34d399"
                                fillOpacity={0.2}
                                strokeWidth={2}
                              />
                              <Legend
                                wrapperStyle={{ fontSize: 11, paddingTop: 8 }}
                                formatter={(v) => (
                                  <span className="text-zinc-400">{v}</span>
                                )}
                              />
                              <Tooltip
                                content={({ active, payload }) => {
                                  if (!active || !payload?.length) return null
                                  const row = payload[0]?.payload
                                  return (
                                    <div className="rounded-xl border border-zinc-700 bg-zinc-950/98 px-3 py-2 text-xs shadow-lg">
                                      <p className="mb-1 font-medium text-zinc-300">
                                        {row?.fullName ?? row?.subject}
                                      </p>
                                      <p className="font-mono tabular-nums text-indigo-300">
                                        {poolRadarLegend.replace(' %', '')}: {row?.peer}%
                                      </p>
                                      <p className="font-mono tabular-nums text-emerald-300">
                                        보유(풀눈금): {row?.you}%
                                      </p>
                                    </div>
                                  )
                                }}
                              />
                            </RadarChart>
                          </ResponsiveContainer>
                        </div>
                      </div>

                      <div className="flex min-h-[260px] flex-col rounded-2xl border border-zinc-800/80 bg-zinc-950/30 p-4">
                        <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-zinc-500">
                          스무스 영역 · 같은 데이터의 흐름
                        </p>
                        <p className="mb-3 text-xs leading-relaxed text-zinc-400">
                          스킬을 나열한 순서로 곡선을 연결해, 어디서 격차가 벌어지는지 한 번에 읽습니다.
                        </p>
                        <div className="min-h-[240px] w-full flex-1">
                          <ResponsiveContainer width="100%" height={260}>
                            <AreaChart
                              data={peerCompareData}
                              margin={{ top: 4, right: 8, left: 0, bottom: 4 }}
                            >
                              <defs>
                                <linearGradient
                                  id="mentorGradPeer"
                                  x1="0"
                                  y1="0"
                                  x2="0"
                                  y2="1"
                                >
                                  <stop offset="0%" stopColor="#818cf8" stopOpacity={0.4} />
                                  <stop offset="100%" stopColor="#818cf8" stopOpacity={0} />
                                </linearGradient>
                                <linearGradient
                                  id="mentorGradYou"
                                  x1="0"
                                  y1="0"
                                  x2="0"
                                  y2="1"
                                >
                                  <stop offset="0%" stopColor="#34d399" stopOpacity={0.38} />
                                  <stop offset="100%" stopColor="#34d399" stopOpacity={0} />
                                </linearGradient>
                              </defs>
                              <CartesianGrid
                                strokeDasharray="3 3"
                                stroke="#27272a"
                                vertical={false}
                              />
                              <XAxis
                                dataKey="name"
                                tick={{ fill: '#a1a1aa', fontSize: 10 }}
                                interval={0}
                                angle={-22}
                                textAnchor="end"
                                height={56}
                              />
                              <YAxis
                                domain={[0, 100]}
                                tickFormatter={(v) => `${v}%`}
                                tick={{ fill: '#71717a', fontSize: 11 }}
                                width={44}
                              />
                              <Tooltip
                                content={({ active, payload, label }) => {
                                  if (!active || !payload?.length) return null
                                  const row = payload[0]?.payload
                                  return (
                                    <div className="rounded-xl border border-zinc-700 bg-zinc-950/98 px-3 py-2 text-xs shadow-lg">
                                      <p className="mb-1 font-medium text-zinc-300">
                                        {row?.fullName || label}
                                      </p>
                                      {payload.map((p) => (
                                        <p
                                          key={p.name}
                                          className="font-mono tabular-nums"
                                          style={{ color: p.color }}
                                        >
                                          {p.name}: {p.value}%
                                        </p>
                                      ))}
                                    </div>
                                  )
                                }}
                              />
                              <Legend
                                wrapperStyle={{ fontSize: 11, paddingTop: 4 }}
                                formatter={(v) => (
                                  <span className="text-zinc-400">{v}</span>
                                )}
                              />
                              <Area
                                type="monotone"
                                dataKey="peer"
                                name={poolRadarLegend}
                                stroke="#818cf8"
                                strokeWidth={2.5}
                                fill="url(#mentorGradPeer)"
                                dot={{ r: 3, strokeWidth: 0, fill: '#a5b4fc' }}
                                activeDot={{ r: 5 }}
                              />
                              <Area
                                type="monotone"
                                dataKey="you"
                                name="나"
                                stroke="#34d399"
                                strokeWidth={2.5}
                                fill="url(#mentorGradYou)"
                                dot={{ r: 3, strokeWidth: 0, fill: '#6ee7b7' }}
                                activeDot={{ r: 5 }}
                              />
                            </AreaChart>
                          </ResponsiveContainer>
                        </div>
                      </div>
                    </div>
                      </div>
                    </details>
                  </div>
                )}
              </SurfaceCard>
              </div>
            )}

            {live?.competitor && marketFromJobsSkills.length > 0 && (
              <div ref={presRefMarket} className="scroll-mt-28">
              <SurfaceCard
                className={`p-5 md:p-6 transition-all duration-700 ${presFocus(2)}`}
                style={mentorRevealStyle(160)}
              >
                <SectionHeader
                  eyebrow="프레젠테이션 ②"
                  icon={TrendingUp}
                  title="공고·그래프가 말하는 시장 스킬"
                  sub={`${category} — 동일 직군 공고 데이터에서 뽑은 상대 가중치입니다. (①과 다른 축일 수 있습니다)`}
                  accent="from-green-600/90 to-emerald-800/90"
                />
                <div className="mb-2 rounded-2xl border border-zinc-800/80 bg-zinc-950/30 p-4">
                  <p className="mb-1 text-sm font-medium text-zinc-200">시장 스킬 비중</p>
                  <p className="mb-4 text-xs leading-relaxed text-zinc-500">
                    공고·그래프 기준 상대 강도를 막대로 봅니다.
                  </p>
                  <ResponsiveContainer width="100%" height={248}>
                  <BarChart data={marketFromJobsSkills} layout="vertical" margin={{ left: 10, right: 16 }}>
                    <XAxis
                      type="number"
                      domain={[0, 100]}
                      tickFormatter={(v) => `${v}%`}
                      tick={{ fill: '#a1a1aa', fontSize: 11 }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <YAxis
                      type="category"
                      dataKey="name"
                      width={96}
                      tick={{ fill: '#e4e4e7', fontSize: 12 }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <Tooltip
                      content={({ active, payload, label }) => {
                        if (!active || !payload?.length) return null
                        const row = payload[0]?.payload
                        return (
                          <div className="rounded-xl border border-zinc-700 bg-zinc-950/98 px-3 py-2.5 text-xs text-zinc-100 shadow-lg">
                            <p className="mb-1 font-medium text-zinc-300">
                              {row?.fullSkill ?? label}
                            </p>
                            <p className="font-mono text-[11px] tabular-nums text-zinc-200">
                              빈도: {row?.pct}%
                            </p>
                          </div>
                        )
                      }}
                    />
                    <Bar dataKey="pct" radius={[0, 8, 8, 0]} maxBarSize={20}>
                      {marketFromJobsSkills.map((entry, i) => (
                        <Cell key={i} fill={entry.fill} opacity={0.92} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
                </div>

                <details className="mt-4 rounded-2xl border border-zinc-800/70 bg-zinc-950/20 [&_summary::-webkit-details-marker]:hidden">
                  <summary className="cursor-pointer list-none px-4 py-3 text-sm font-medium text-zinc-300 hover:bg-zinc-900/40">
                    추이 곡선 보기 (선택)
                  </summary>
                  <div className="border-t border-zinc-800/80 p-4">
                  <p className="mb-4 text-xs text-zinc-500">
                    점 색: 보유(녹색)·미보유(적색)
                  </p>
                  <ResponsiveContainer width="100%" height={280}>
                    <AreaChart
                      data={marketFromJobsSkills}
                      margin={{ top: 8, right: 12, left: 0, bottom: 48 }}
                    >
                      <defs>
                        <linearGradient id="mentorMarketArea" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="0%" stopColor="#10b981" stopOpacity={0.35} />
                          <stop offset="100%" stopColor="#10b981" stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid
                        strokeDasharray="3 3"
                        stroke="#27272a"
                        vertical={false}
                      />
                      <XAxis
                        dataKey="name"
                        tick={{ fill: '#a1a1aa', fontSize: 10 }}
                        interval={0}
                        angle={-24}
                        textAnchor="end"
                        height={54}
                      />
                      <YAxis
                        domain={[0, 100]}
                        tickFormatter={(v) => `${v}%`}
                        tick={{ fill: '#71717a', fontSize: 11 }}
                        width={44}
                      />
                      <Tooltip
                        content={({ active, payload }) => {
                          if (!active || !payload?.length) return null
                          const row = payload[0]?.payload
                          return (
                            <div className="rounded-xl border border-zinc-700 bg-zinc-950/98 px-3 py-2 text-xs shadow-lg">
                              <p className="mb-1 font-medium text-zinc-300">
                                {row?.fullSkill ?? row?.name}
                              </p>
                              <p className="font-mono tabular-nums text-zinc-200">
                                빈도: {row?.pct}%
                              </p>
                              <p className="mt-0.5 text-[11px] text-zinc-500">
                                {row?.iHave ? '보유' : '미보유'}
                              </p>
                            </div>
                          )
                        }}
                      />
                      <Area
                        type="monotone"
                        dataKey="pct"
                        name="시장 빈도"
                        stroke="#34d399"
                        strokeWidth={2.5}
                        fill="url(#mentorMarketArea)"
                        dot={(props) => {
                          const { cx, cy, payload } = props
                          return (
                            <circle
                              cx={cx}
                              cy={cy}
                              r={4.5}
                              fill={payload.iHave ? C.green : C.red}
                              stroke="#18181b"
                              strokeWidth={1.2}
                            />
                          )
                        }}
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                  </div>
                </details>
              </SurfaceCard>
              </div>
            )}

            {live?.competitor && dualCompareData.length > 0 && (
              <div ref={presRefDual} className="scroll-mt-28">
                <SurfaceCard
                  className={`p-5 md:p-6 transition-all duration-700 ${presFocus(3)}`}
                  style={mentorRevealStyle(120)}
                >
                  <SectionHeader
                    eyebrow="프레젠테이션 ③"
                    icon={GitCompare}
                    title={fromUsers ? '풀 · 시장 · 나 — 한 축에 겹쳐 보기' : '시장 요구 · 나 — 한 축에 모으기'}
                    sub={
                      fromUsers
                        ? '풀·시장 막대는 집단 비중입니다. 보유 스킬의 초록 막대는 시장(공고) 비중 눈금에 맞춘 값이며, 숙련 100%를 뜻하지 않습니다.'
                        : '시장 비중과, 보유 시 같은 눈금으로 표시한 나(시장) 막대입니다. 보유 ≠ 자동 100%.'
                    }
                    accent="from-violet-600/90 to-indigo-700/90"
                  />
                  <div className="mb-2 rounded-2xl border border-zinc-800/80 bg-zinc-950/30 p-4">
                    <p className="mb-1 text-sm font-medium text-zinc-200">
                      스킬 비교
                    </p>
                    <p className="mb-4 text-xs leading-relaxed text-zinc-500">
                      {fromUsers
                        ? '보라=풀, 청록=시장, 녹색=나. 보유한 경우 나=시장 비중과 동일 스케일(과장된 100% 아님).'
                        : '시장 비중과 보유 시 시장 눈금의 나만 표시합니다.'}
                    </p>
                  <ResponsiveContainer width="100%" height={fromUsers ? 268 : 228}>
                    <BarChart
                      data={dualCompareData}
                      layout="vertical"
                      margin={{ left: 4, right: 8 }}
                      barGap={0}
                      barCategoryGap={10}
                    >
                      <XAxis
                        type="number"
                        domain={[0, 100]}
                        tickFormatter={(v) => `${v}%`}
                        tick={{ fill: '#a1a1aa', fontSize: 11 }}
                        axisLine={false}
                        tickLine={false}
                      />
                      <YAxis
                        type="category"
                        dataKey="name"
                        width={90}
                        tick={{ fill: '#e4e4e7', fontSize: 11 }}
                        axisLine={false}
                        tickLine={false}
                      />
                      <Tooltip
                        content={({ active, payload, label }) => {
                          if (!active || !payload?.length) return null
                          const row = payload[0]?.payload
                          return (
                            <div className="rounded-xl border border-zinc-700 bg-zinc-950/98 px-3 py-2 text-xs shadow-lg">
                              <p className="mb-1 font-medium text-zinc-300">{row?.fullName || label}</p>
                              {payload.map((p) => (
                                <p key={p.name} className="font-mono tabular-nums" style={{ color: p.color }}>
                                  {p.name}: {p.value}%
                                </p>
                              ))}
                            </div>
                          )
                        }}
                      />
                      <Legend
                        wrapperStyle={{ fontSize: 11, paddingTop: 8 }}
                        formatter={(v) => <span className="text-zinc-400">{v}</span>}
                      />
                      {fromUsers && (
                        <Bar dataKey="pool" name="풀 %" fill={C.peerBar} radius={[0, 5, 5, 0]} maxBarSize={11} />
                      )}
                      <Bar
                        dataKey="market"
                        name="시장 %"
                        fill="#0891b2"
                        radius={[0, 5, 5, 0]}
                        maxBarSize={11}
                      />
                      <Bar dataKey="you" name="나 · 보유(시장눈금)" fill={C.youBar} radius={[0, 5, 5, 0]} maxBarSize={11} />
                    </BarChart>
                  </ResponsiveContainer>
                  </div>
                  {fromUsers && (
                    <details className="mt-4 rounded-2xl border border-zinc-800/70 bg-zinc-950/20 [&_summary::-webkit-details-marker]:hidden">
                      <summary className="cursor-pointer list-none px-4 py-3 text-sm font-medium text-zinc-300 hover:bg-zinc-900/40">
                        풀·시장 듀얼 곡선 보기 (선택)
                      </summary>
                      <div className="border-t border-zinc-800/80 p-4">
                        <p className="mb-4 text-xs text-zinc-500">
                          풀에서 흔한 스킬과 공고에서 강조되는 스킬이 얼마나 다른지 곡선 간격으로 읽습니다.
                        </p>
                        <ResponsiveContainer width="100%" height={280}>
                          <AreaChart
                            data={dualCompareData}
                            margin={{ top: 8, right: 12, left: 0, bottom: 48 }}
                          >
                            <defs>
                              <linearGradient id="mentorDualPool" x1="0" y1="0" x2="0" y2="1">
                                <stop offset="0%" stopColor="#818cf8" stopOpacity={0.38} />
                                <stop offset="100%" stopColor="#818cf8" stopOpacity={0} />
                              </linearGradient>
                              <linearGradient id="mentorDualMkt" x1="0" y1="0" x2="0" y2="1">
                                <stop offset="0%" stopColor="#22d3ee" stopOpacity={0.32} />
                                <stop offset="100%" stopColor="#22d3ee" stopOpacity={0} />
                              </linearGradient>
                            </defs>
                            <CartesianGrid strokeDasharray="3 3" stroke="#27272a" vertical={false} />
                            <XAxis
                              dataKey="name"
                              tick={{ fill: '#a1a1aa', fontSize: 10 }}
                              interval={0}
                              angle={-22}
                              textAnchor="end"
                              height={52}
                            />
                            <YAxis
                              domain={[0, 100]}
                              tickFormatter={(v) => `${v}%`}
                              tick={{ fill: '#71717a', fontSize: 11 }}
                              width={42}
                            />
                            <Tooltip
                              content={({ active, payload }) => {
                                if (!active || !payload?.length) return null
                                const row = payload[0]?.payload
                                return (
                                  <div className="rounded-xl border border-zinc-700 bg-zinc-950/98 px-3 py-2 text-xs shadow-lg">
                                    <p className="mb-1 font-medium text-zinc-300">{row?.fullName}</p>
                                    <p className="font-mono tabular-nums text-indigo-300">풀 %: {row?.pool}%</p>
                                    <p className="font-mono tabular-nums text-cyan-300">시장 %: {row?.market}%</p>
                                    <p className="font-mono tabular-nums text-emerald-300">
                                      나 · 보유(시장눈금): {row?.you}%
                                    </p>
                                  </div>
                                )
                              }}
                            />
                            <Legend
                              wrapperStyle={{ fontSize: 11, paddingTop: 6 }}
                              formatter={(v) => <span className="text-zinc-400">{v}</span>}
                            />
                            <Area
                              type="monotone"
                              dataKey="pool"
                              name="동일 직군 풀"
                              stroke="#818cf8"
                              strokeWidth={2.2}
                              fill="url(#mentorDualPool)"
                              dot={false}
                            />
                            <Area
                              type="monotone"
                              dataKey="market"
                              name="공고 시장"
                              stroke="#22d3ee"
                              strokeWidth={2.2}
                              fill="url(#mentorDualMkt)"
                              dot={false}
                            />
                          </AreaChart>
                        </ResponsiveContainer>
                      </div>
                    </details>
                  )}
                </SurfaceCard>
              </div>
            )}

            {showBlock(2) && trendBars.length > 0 && (
              <div ref={presRefTrends} className="scroll-mt-28">
              <SurfaceCard
                className={`p-5 md:p-6 transition-all duration-700 ${presFocus(4)}`}
                style={mentorRevealStyle(240)}
              >
                <SectionHeader
                  step={2}
                  eyebrow="그래프 트렌드"
                  icon={BarChart2}
                  title="직군 트렌드 (그래프 기반)"
                  sub="중요도 × 직군 가중을 한 축에 올렸습니다. 보유 스킬은 진한 점으로 표시됩니다."
                  accent="from-amber-600/90 to-orange-700/90"
                />
                <div className="mb-2 rounded-2xl border border-zinc-800/80 bg-zinc-950/30 p-4">
                  <p className="mb-1 text-sm font-medium text-zinc-200">트렌드 강도 (막대)</p>
                  <p className="mb-4 text-xs leading-relaxed text-zinc-500">
                    상대 가중치를 %로 맞춰 한눈에 비교합니다.
                  </p>
                <ResponsiveContainer width="100%" height={240}>
                  <BarChart data={trendBars} layout="vertical" margin={{ left: 10, right: 16 }}>
                    <XAxis
                      type="number"
                      domain={[0, 100]}
                      tickFormatter={(v) => `${v}%`}
                      tick={{ fill: '#a1a1aa', fontSize: 11 }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <YAxis
                      type="category"
                      dataKey="name"
                      width={92}
                      tick={{ fill: '#e4e4e7', fontSize: 11 }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <Tooltip
                      content={({ active, payload, label }) => {
                        if (!active || !payload?.length) return null
                        return (
                          <div className="rounded-xl border border-zinc-700 bg-zinc-950/98 px-3 py-2.5 text-xs text-zinc-100 shadow-lg">
                            <p className="mb-1 font-medium text-zinc-300">{label}</p>
                            {payload.map((p) => (
                              <p
                                key={p.name}
                                className="font-mono text-[11px] tabular-nums"
                                style={{ color: p.color }}
                              >
                                {p.name}: {p.value}%
                              </p>
                            ))}
                          </div>
                        )
                      }}
                    />
                    <Bar dataKey="pct" radius={[0, 8, 8, 0]} maxBarSize={20}>
                      {trendBars.map((entry, i) => (
                        <Cell key={i} fill={entry.fill} opacity={0.9} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
                </div>

                <details className="mt-4 rounded-2xl border border-zinc-800/70 bg-zinc-950/20 [&_summary::-webkit-details-marker]:hidden">
                  <summary className="cursor-pointer list-none px-4 py-3 text-sm font-medium text-zinc-300 hover:bg-zinc-900/40">
                    스플라인·곡선으로 보기 (선택)
                  </summary>
                  <div className="border-t border-zinc-800/80 p-4">
                  <p className="mb-4 text-xs text-zinc-500">
                    점 색: 보유(녹색)·미보유(보라)
                  </p>
                  <ResponsiveContainer width="100%" height={300}>
                    <AreaChart
                      data={trendBars}
                      margin={{ top: 8, right: 12, left: 0, bottom: 48 }}
                    >
                      <defs>
                        <linearGradient id="mentorTrendArea" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="0%" stopColor="#f59e0b" stopOpacity={0.45} />
                          <stop offset="100%" stopColor="#f59e0b" stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid
                        strokeDasharray="3 3"
                        stroke="#27272a"
                        vertical={false}
                      />
                      <XAxis
                        dataKey="name"
                        tick={{ fill: '#a1a1aa', fontSize: 10 }}
                        interval={0}
                        angle={-24}
                        textAnchor="end"
                        height={54}
                      />
                      <YAxis
                        domain={[0, 100]}
                        tickFormatter={(v) => `${v}%`}
                        tick={{ fill: '#71717a', fontSize: 11 }}
                        width={44}
                      />
                      <Tooltip
                        content={({ active, payload }) => {
                          if (!active || !payload?.length) return null
                          const row = payload[0]?.payload
                          return (
                            <div className="rounded-xl border border-zinc-700 bg-zinc-950/98 px-3 py-2 text-xs shadow-lg">
                              <p className="mb-1 font-medium text-zinc-300">
                                {row?.fullSkill ?? row?.name}
                              </p>
                              <p className="font-mono tabular-nums text-amber-200">
                                상대 강도: {row?.pct}%
                              </p>
                              <p className="mt-0.5 text-[11px] text-zinc-500">
                                {row?.have ? '보유' : '미보유'}
                              </p>
                            </div>
                          )
                        }}
                      />
                      <Area
                        type="monotone"
                        dataKey="pct"
                        name="가중치"
                        stroke="#fbbf24"
                        strokeWidth={2.5}
                        fill="url(#mentorTrendArea)"
                        dot={(props) => {
                          const { cx, cy, payload } = props
                          return (
                            <circle
                              cx={cx}
                              cy={cy}
                              r={4.5}
                              fill={payload.have ? C.green : C.violet}
                              stroke="#18181b"
                              strokeWidth={1.2}
                            />
                          )
                        }}
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                  </div>
                </details>
              </SurfaceCard>
              </div>
            )}

            {showBlock(2) && marketTopSkillsSafe.length > 0 && (
              <SurfaceCard className="p-5 md:p-6" style={mentorRevealStyle(320)}>
                <SectionHeader
                  eyebrow="상세 표"
                  icon={Users}
                  title="나 vs 시장 (상세)"
                  sub="빈도 막대와 보유 여부를 스캔하기 쉽게 나열했습니다."
                  accent="from-indigo-600/90 to-blue-700/90"
                />
                <div className="space-y-3">
                  {marketTopSkillsSafe.slice(0, 10).map((s, i) => {
                    const name = asNonEmptyString(s.skill)
                    const freq = Number(s.frequency)
                    const pctNum = Number.isFinite(freq) ? Math.min(100, freq * 100) : 0
                    return (
                    <div key={name || `row-${i}`} className="flex items-center gap-3">
                      <span className="w-28 flex-shrink-0 truncate text-sm text-zinc-300">{name}</span>
                      <div className="relative h-2.5 flex-1 overflow-hidden rounded-full bg-zinc-800/90">
                        <div
                          className="h-full rounded-full transition-all duration-500"
                          style={{
                            width: `${pctNum}%`,
                            background: s.i_have
                              ? 'linear-gradient(90deg,#34d399,#10b981)'
                              : 'linear-gradient(90deg,#4b5563,#374151)',
                          }}
                        />
                      </div>
                      <span
                        className="w-12 flex-shrink-0 text-right text-xs tabular-nums"
                        style={{ color: s.i_have ? C.green : C.red }}
                      >
                        {s.i_have ? '보유' : '없음'}
                      </span>
                    </div>
                  )})}
                </div>
              </SurfaceCard>
            )}

            {(roadmap || roadmapError) && showBlock(3) && (
              <div
                ref={presRefRoadmap}
                className={`scroll-mt-28 space-y-4 transition-all duration-700 ${presFocus(5)}`}
              >
            {roadmapError && (
              <SurfaceCard
                className="border-red-900/50 bg-red-950/25 p-5"
                style={mentorRevealStyle(400)}
              >
                <div className="flex gap-3">
                  <AlertCircle size={18} className="mt-0.5 flex-shrink-0 text-red-400" />
                  <div>
                    <p className="text-xs font-medium text-red-300">로드맵 생성 실패</p>
                    <p className="mt-1 text-sm text-red-100/90">{roadmapError}</p>
                  </div>
                </div>
              </SurfaceCard>
            )}

            {roadmap && (
              <SurfaceCard className="p-5 md:p-6" style={mentorRevealStyle(roadmapError ? 480 : 400)}>
                <SectionHeader
                  step={3}
                  eyebrow="학습 경로"
                  icon={MapIcon}
                  title="AI 학습 로드맵"
                  sub={`Neo4j PREREQUISITE · 기반→파생 표 · ${Array.isArray(roadmap.steps) ? roadmap.steps.length : 0}스킬`}
                  accent="from-violet-600/90 to-fuchsia-700/90"
                />
                {typeof roadmap.explanation === 'string' && roadmap.explanation.trim() && (
                  <div className="mb-8 rounded-2xl border border-indigo-900/45 bg-indigo-950/25 p-4">
                    <div className="mb-3 flex items-center gap-2">
                      <Sparkles size={14} className="text-indigo-300" strokeWidth={2} />
                      <span className="text-[11px] font-semibold uppercase tracking-[0.12em] text-indigo-300">
                        AI 코멘트
                      </span>
                    </div>
                    <div className="space-y-3 text-sm leading-relaxed text-zinc-200">
                      {roadmap.explanation
                        .split(/\n+/)
                        .map((line) => line.trim())
                        .filter(Boolean)
                        .map((line, i) => (
                          <p key={i} className="whitespace-pre-wrap">
                            {line}
                          </p>
                        ))}
                    </div>
                  </div>
                )}
                {Array.isArray(roadmap.steps) && roadmap.steps.length > 0 ? (
                  <RoadmapRelationDiagram steps={roadmap.steps} />
                ) : (
                  <p className="text-sm leading-relaxed text-zinc-400">
                    이미 목표에 필요한 스킬을 잘 갖추었습니다.
                  </p>
                )}
              </SurfaceCard>
            )}
              </div>
            )}

            {showBlock(3) && marketTopSkillsSafe.some((s) => !s.i_have) && (
              <SurfaceCard className="p-5 md:p-6" style={mentorRevealStyle(520)}>
                <SectionHeader
                  eyebrow="다음 행동"
                  icon={Brain}
                  title="추천 액션"
                  sub="미보유 스킬을 시장 빈도 순으로 제안합니다."
                  accent="from-fuchsia-600/90 to-pink-700/90"
                />
                <div className="flex flex-wrap gap-2">
                  {marketTopSkillsSafe
                    .filter((s) => !s.i_have)
                    .map((s, i) => {
                      const key = asNonEmptyString(s.skill) || `idx-${i}`
                      const freq = Number(s.frequency)
                      const pct = Number.isFinite(freq) ? (freq * 100).toFixed(0) : '—'
                      return (
                      <div
                        key={key}
                        className="flex items-center gap-2 rounded-xl border border-zinc-800 bg-zinc-950/50 px-3 py-2"
                      >
                        <span className="text-xs font-semibold tabular-nums text-amber-400">{i + 1}</span>
                        <span className="text-sm text-zinc-100">{key}</span>
                        <span className="text-xs tabular-nums text-zinc-500">
                          {pct}%
                        </span>
                      </div>
                    )})}
                </div>
              </SurfaceCard>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
