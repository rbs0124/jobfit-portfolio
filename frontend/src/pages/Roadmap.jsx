import { useState } from 'react'
import { Map, ChevronRight, Loader, RefreshCw } from 'lucide-react'
import api from '../api'
import SkillInput from '../components/SkillInput'

export default function Roadmap() {
  const [skills, setSkills] = useState([])
  const [jobId, setJobId] = useState('')
  const [taskId, setTaskId] = useState(null)
  const [status, setStatus] = useState('')
  const [result, setResult] = useState(null)
  const [loading, setLoading] = useState(false)

  const start = async () => {
    setLoading(true)
    setResult(null)
    setStatus('pending')
    try {
      const { data } = await api.post('/roadmap/start', {
        skills,
        job_id: jobId || null,
      })
      setTaskId(data.task_id)
      poll(data.task_id)
    } catch {
      setStatus('error')
      setLoading(false)
    }
  }

  const poll = (id) => {
    let attempts = 0
    const maxAttempts = 40
    const timer = setInterval(async () => {
      attempts += 1
      try {
        const { data } = await api.get(`/roadmap/status/${id}`)
        if (data.status === 'done') {
          setResult(data.result)
          setStatus('done')
          setLoading(false)
          clearInterval(timer)
        } else if (data.status === 'error') {
          setStatus('error')
          setLoading(false)
          clearInterval(timer)
        } else if (attempts >= maxAttempts) {
          setStatus('error')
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
    <div className="max-w-3xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white mb-1">AI 커리어 로드맵</h1>
        <p className="text-gray-400 text-sm">Gap 스킬 위상 정렬 + Gemini 설명</p>
      </div>

      <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 space-y-4">
        <SkillInput value={skills} onChange={setSkills} placeholder="현재 보유 스킬 입력 후 Enter" />
        <div className="flex gap-3">
          <input
            className="flex-1 bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white placeholder-gray-500 focus:outline-none focus:border-indigo-500"
            placeholder="목표 공고 ID (선택)"
            value={jobId}
            onChange={(e) => setJobId(e.target.value)}
          />
          <button
            onClick={start}
            disabled={loading || !skills.length}
            className="flex items-center gap-2 px-5 py-2 bg-indigo-600 rounded-lg text-sm font-medium hover:bg-indigo-500 disabled:opacity-40 transition-colors"
          >
            {loading ? <Loader size={14} className="animate-spin" /> : <Map size={14} />}
            {loading ? '생성 중...' : '로드맵 생성'}
          </button>
        </div>
      </div>

      {/* 결과 */}
      {result && (
        <div className="space-y-4">
          {/* Gemini 설명 */}
          <div className="bg-indigo-950/50 border border-indigo-800 rounded-xl p-4">
            <p className="text-xs text-indigo-400 mb-2 font-medium">AI 설명</p>
            <p className="text-sm text-gray-200 leading-relaxed">{result.explanation}</p>
          </div>

          {/* 단계별 로드맵 */}
          <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
            <p className="text-xs text-gray-400 mb-4 font-medium">
              학습 로드맵 ({result.steps?.length}단계)
            </p>
            <div className="space-y-3">
              {result.steps?.map((step, i) => (
                <div key={i} className="flex items-start gap-3">
                  <div className="flex-shrink-0 w-7 h-7 rounded-full bg-indigo-600 flex items-center justify-center text-xs font-bold text-white">
                    {step.step}
                  </div>
                  <div className="flex-1 pt-0.5">
                    <span className="text-white text-sm font-medium">{step.skill}</span>
                    {step.prerequisites?.length > 0 && (
                      <p className="text-xs text-gray-500 mt-0.5">
                        선수 스킬: {step.prerequisites.join(', ')}
                      </p>
                    )}
                  </div>
                  {i < result.steps.length - 1 && (
                    <ChevronRight size={14} className="text-gray-600 mt-1 flex-shrink-0" />
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {status === 'error' && (
        <div className="text-red-400 text-sm flex items-center gap-2">
          <RefreshCw size={14} /> 로드맵 생성 실패. 다시 시도하세요.
        </div>
      )}
    </div>
  )
}
