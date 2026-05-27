import { useState } from 'react'
import { Search, Zap, ChevronDown, ChevronUp, AlertCircle } from 'lucide-react'
import api from '../api'
import SkillInput from '../components/SkillInput'
import CategoryInput from '../components/CategoryInput'
import GraphModal from '../components/GraphModal'

export default function Match() {
  const [skills, setSkills] = useState([])
  const [category, setCategory] = useState('')
  const [jobs, setJobs] = useState([])
  const [mode, setMode] = useState('')
  const [warning, setWarning] = useState('')         // C11: trained=false (mock) 등 백엔드 경고
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [expanded, setExpanded] = useState(null)
  const [gapJob, setGapJob] = useState(null)
  const [gapResult, setGapResult] = useState(null)
  const [whyJob, setWhyJob] = useState(null)

  const search = async () => {
    if (!skills.length) return
    setLoading(true)
    setError('')
    setJobs([])
    try {
      const { data } = await api.post('/jobs/match', {
        skills,
        category: category || null,
        top_k: 10,
      })
      setJobs(data.jobs)
      setMode(data.mode)
      setWarning(data.warning || '')   // C11: mock 임베딩 경고 등 UI에 노출
    } catch (err) {
      setError(err.response?.data?.detail || '검색 실패')
    } finally {
      setLoading(false)
    }
  }

  const fetchGap = async (job) => {
    if (gapJob?.job_id === job.job_id) {
      setGapJob(null); setGapResult(null); return
    }
    setGapJob(job)
    try {
      const { data } = await api.post('/jobs/gap', { skills, job_id: job.job_id })
      setGapResult(data)
    } catch {
      setGapResult(null)
    }
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white mb-1">공고 매칭</h1>
        <p className="text-gray-400 text-sm">보유 스킬을 입력하면 GraphSAGE 로 학습된 임베딩 기반으로 공고를 매칭합니다</p>
      </div>

      {/* 검색 폼 */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 space-y-4">
        <SkillInput value={skills} onChange={setSkills} />
        <div className="flex gap-3">
          <CategoryInput value={category} onChange={setCategory} />
          <button
            onClick={search}
            disabled={loading || !skills.length}
            className="flex items-center gap-2 px-5 py-2 bg-indigo-600 rounded-lg text-sm font-medium hover:bg-indigo-500 disabled:opacity-40 transition-colors"
          >
            <Search size={15} />
            {loading ? '검색 중...' : '검색'}
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 text-red-400 text-sm">
          <AlertCircle size={15} /> {error}
        </div>
      )}

      {warning && (
        <div className="flex items-center gap-2 text-amber-300 text-xs bg-amber-950/40 border border-amber-800 rounded-md px-3 py-2">
          <AlertCircle size={14} /> {warning}
        </div>
      )}

      {/* 결과 */}
      {jobs.length > 0 && (
        <div className="space-y-3">
          <div className="space-y-1">
            <div className="flex items-center justify-between gap-3">
              <h2 className="text-white font-semibold">추천 공고 {jobs.length}개</h2>
              <span className={`shrink-0 text-xs px-2 py-1 rounded-full ${
                mode === 'gnn'
                  ? 'bg-indigo-900/50 text-indigo-300 border border-indigo-700'
                  : 'bg-yellow-900/50 text-yellow-300 border border-yellow-700'
              }`}>
                {mode === 'gnn' ? <><Zap size={10} className="inline mr-1" />GraphSAGE 임베딩</>
                  : 'Cold Start'}
              </span>
            </div>
            <p className="text-xs text-gray-500">
              매칭률은 입력한 스킬과 해당 공고 요구 스킬이 얼마나 겹치는지(0–100%)를 나타냅니다.
            </p>
          </div>

          {jobs.map((job) => {
            const isExpanded = expanded === job.job_id
            const isGapOpen = gapJob?.job_id === job.job_id
            const reqTotal = job.job_skills?.length ?? 0
            const matched = job.match_count ?? 0
            const matchPct =
              job.jaccard != null ? Math.round(Number(job.jaccard) * 100) : null
            return (
              <div key={job.job_id} className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
                <div className="p-4">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap mb-1">
                        <span className="text-white font-medium text-sm truncate">{job.title}</span>
                        <span className="text-xs text-gray-500">{job.company}</span>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs bg-indigo-900/40 text-indigo-300 border border-indigo-800 rounded-full px-2 py-0.5">
                          {job.category}
                        </span>
                        {matchPct != null && (
                          <span
                            className="text-xs font-semibold tabular-nums rounded-md border border-emerald-800/50 bg-emerald-950/35 px-2 py-0.5 text-emerald-200"
                            title="내 스킬과 이 공고 요구 스킬의 겹침 정도(자카드 유사도, 0–100%)"
                          >
                            매칭률 {matchPct}%
                          </span>
                        )}
                        {reqTotal > 0 && (
                          <span className="text-xs text-gray-400">
                            요구 스킬 {reqTotal}개 중 {matched}개 일치
                          </span>
                        )}
                      </div>
                    </div>
                    <div className="flex gap-2 flex-shrink-0">
                      <button
                        type="button"
                        onClick={() => setWhyJob(job)}
                        className="rounded-md border border-zinc-600/60 bg-zinc-800/40 px-2.5 py-1 text-xs font-medium text-zinc-200 transition-colors hover:border-zinc-500 hover:bg-zinc-800"
                      >
                        추천 근거
                      </button>
                      <button
                        onClick={() => fetchGap(job)}
                        className="text-xs px-2 py-1 bg-gray-800 text-gray-300 rounded hover:bg-gray-700 transition-colors"
                      >
                        Gap 분석
                      </button>
                      <button
                        onClick={() => setExpanded(isExpanded ? null : job.job_id)}
                        className="text-gray-400 hover:text-white"
                      >
                        {isExpanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
                      </button>
                    </div>
                  </div>

                  {/* 필요 스킬 */}
                  {isExpanded && (
                    <div className="mt-3 pt-3 border-t border-gray-800">
                      <p className="text-xs text-gray-400 mb-2">요구 스킬</p>
                      <div className="flex flex-wrap gap-1">
                        {(job.job_skills || []).map((s) => (
                          <span
                            key={s}
                            className={`text-xs px-2 py-0.5 rounded-full border ${
                              skills.includes(s)
                                ? 'bg-green-900/40 text-green-300 border-green-800'
                                : 'bg-gray-800 text-gray-400 border-gray-700'
                            }`}
                          >
                            {s}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>

                {/* Gap 분석 패널 */}
                {isGapOpen && gapResult && (
                  <div className="bg-gray-950 border-t border-gray-800 p-4">
                    <p className="text-xs text-gray-400 mb-2 font-medium">
                      부족한 스킬 (priority 순)
                    </p>
                    <div className="space-y-1.5">
                      {gapResult.missing_skills.slice(0, 8).map((s) => (
                        <div key={s.skill} className="flex items-center justify-between">
                          <span className="text-sm text-red-300">{s.skill}</span>
                          <div className="flex items-center gap-3 text-xs text-gray-500">
                            <span>중요도 {s.importance_score}</span>
                            <span className="text-yellow-400 font-medium">
                              score {s.priority_score}
                            </span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}

      {whyJob && (
        <GraphModal
          jobId={whyJob.job_id}
          skills={skills}
          onClose={() => setWhyJob(null)}
        />
      )}
    </div>
  )
}
