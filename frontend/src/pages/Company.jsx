import { useState } from 'react'
import { Building2, Search, Loader } from 'lucide-react'
import api from '../api'
import SkillInput from '../components/SkillInput'

export default function Company() {
  const [skills, setSkills] = useState([])
  const [query, setQuery] = useState('')
  const [companies, setCompanies] = useState([])
  const [selected, setSelected] = useState(null)
  const [result, setResult] = useState(null)
  const [taskId, setTaskId] = useState(null)
  const [roadmap, setRoadmap] = useState(null)
  const [loading, setLoading] = useState(false)

  const searchCompanies = async () => {
    try {
      const { data } = await api.get('/company/list', { params: { q: query, limit: 20 } })
      setCompanies(data.companies)
    } catch {}
  }

  const analyze = async (company) => {
    setSelected(company)
    setLoading(true)
    setResult(null)
    setRoadmap(null)
    try {
      const { data } = await api.post('/company/analyze', {
        skills,
        company_name: company.name,
      })
      setResult(data)
      setTaskId(data.roadmap_task_id)
      pollRoadmap(data.roadmap_task_id)
    } catch {
      setLoading(false)
    }
  }

  const pollRoadmap = (id) => {
    let attempts = 0
    const maxAttempts = 40
    const timer = setInterval(async () => {
      attempts += 1
      try {
        const { data } = await api.get(`/roadmap/status/${id}`)
        if (data.status === 'done') {
          setRoadmap(data.result)
          setLoading(false)
          clearInterval(timer)
        } else if (data.status === 'error') {
          setLoading(false)
          clearInterval(timer)
        } else if (attempts >= maxAttempts) {
          setLoading(false)
          clearInterval(timer)
        }
      } catch {
        clearInterval(timer)
        setLoading(false)
      }
    }, 1500)
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white mb-1">희망 기업 분석</h1>
        <p className="text-gray-400 text-sm">기업 기준 Gap 분석 + 맞춤 로드맵</p>
      </div>

      <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 space-y-4">
        <SkillInput value={skills} onChange={setSkills} placeholder="보유 스킬 입력" />
        <div className="flex gap-2">
          <input
            className="flex-1 bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white placeholder-gray-500 focus:outline-none focus:border-indigo-500"
            placeholder="기업명 검색"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && searchCompanies()}
          />
          <button
            onClick={searchCompanies}
            className="px-4 py-2 bg-indigo-600 rounded-lg hover:bg-indigo-500 transition-colors"
          >
            <Search size={15} />
          </button>
        </div>
      </div>

      {companies.length > 0 && (
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
          {companies.map((c) => (
            <button
              key={c.name}
              onClick={() => analyze(c)}
              className={`text-left p-3 rounded-xl border transition-colors ${
                selected?.name === c.name
                  ? 'border-indigo-500 bg-indigo-900/30'
                  : 'border-gray-800 bg-gray-900 hover:border-gray-600'
              }`}
            >
              <p className="text-white text-sm font-medium truncate">{c.name}</p>
              <p className="text-gray-500 text-xs mt-0.5">공고 {c.job_count}개</p>
            </button>
          ))}
        </div>
      )}

      {result && (
        <div className="space-y-4">
          {/* 커버리지 */}
          <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
            <div className="flex items-center justify-between mb-3">
              <p className="text-white font-semibold">{result.company}</p>
              <span className="text-2xl font-bold text-indigo-400">{result.coverage}%</span>
            </div>
            <div className="w-full bg-gray-800 rounded-full h-2 mb-1">
              <div
                className="bg-indigo-600 h-2 rounded-full transition-all"
                style={{ width: `${result.coverage}%` }}
              />
            </div>
            <p className="text-xs text-gray-500">스킬 커버리지</p>
          </div>

          {/* 부족 스킬 */}
          <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
            <p className="text-xs text-gray-400 mb-3 font-medium">부족한 스킬 Top 10</p>
            <div className="space-y-1.5">
              {result.missing_skills?.slice(0, 10).map((s) => (
                <div key={s.skill} className="flex items-center justify-between">
                  <span className="text-sm text-red-300">{s.skill}</span>
                  <span className="text-xs text-gray-500">{s.job_count}개 공고 요구</span>
                </div>
              ))}
            </div>
          </div>

          {/* 로드맵 */}
          {loading && (
            <div className="flex items-center gap-2 text-gray-400 text-sm">
              <Loader size={14} className="animate-spin" /> 로드맵 생성 중...
            </div>
          )}
          {roadmap && (
            <div className="bg-indigo-950/50 border border-indigo-800 rounded-xl p-4">
              <p className="text-xs text-indigo-400 mb-2 font-medium">AI 커리어 로드맵</p>
              <p className="text-sm text-gray-200 leading-relaxed mb-3">{roadmap.explanation}</p>
              <div className="flex flex-wrap gap-2">
                {roadmap.steps?.slice(0, 8).map((s) => (
                  <span key={s.step} className="text-xs bg-indigo-900/40 text-indigo-300 border border-indigo-700 rounded-full px-3 py-1">
                    {s.step}. {s.skill}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
