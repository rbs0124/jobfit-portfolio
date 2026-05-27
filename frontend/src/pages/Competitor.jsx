import { useState } from 'react'
import { RadarChart, Radar, PolarGrid, PolarAngleAxis, ResponsiveContainer, Tooltip } from 'recharts'
import { Users } from 'lucide-react'
import api from '../api'
import SkillInput from '../components/SkillInput'
import CategoryInput from '../components/CategoryInput'

export default function Competitor() {
  const [skills, setSkills] = useState([])
  const [category, setCategory] = useState('Backend')
  const [result, setResult] = useState(null)
  const [loading, setLoading] = useState(false)

  const compare = async () => {
    setLoading(true)
    try {
      const { data } = await api.post('/competitor/compare', { skills, category })
      setResult(data)
    } catch {}
    setLoading(false)
  }

  // Recharts 레이더 데이터 (상위 8개 스킬)
  const radarData = result?.market_top_skills?.slice(0, 8).map((s) => ({
    skill: s.skill.length > 10 ? s.skill.slice(0, 10) + '…' : s.skill,
    시장: parseFloat((s.frequency * 100).toFixed(1)),
    나: s.i_have ? parseFloat((s.frequency * 100).toFixed(1)) : 0,
  })) || []

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white mb-1">경쟁자 비교</h1>
        <p className="text-gray-400 text-sm">동일 직군 사용자 vs 내 스킬 포트폴리오</p>
      </div>

      <div className="bg-gray-900 border border-gray-800 rounded-xl p-5 space-y-4">
        <SkillInput value={skills} onChange={setSkills} />
        <div className="flex gap-3">
          <CategoryInput value={category} onChange={setCategory} />
          <button
            onClick={compare}
            disabled={loading || !skills.length}
            className="flex items-center gap-2 px-5 py-2 bg-indigo-600 rounded-lg text-sm font-medium hover:bg-indigo-500 disabled:opacity-40 transition-colors"
          >
            <Users size={14} />
            {loading ? '분석 중...' : '비교하기'}
          </button>
        </div>
      </div>

      {result && (
        <div className="space-y-4">
          {/* 요약 */}
          <div className="grid grid-cols-3 gap-3">
            {[
              { label: '커버리지', value: `${result.coverage_pct}%`, color: 'text-indigo-400' },
              { label: '강점 스킬', value: `${result.strengths?.length}개`, color: 'text-green-400' },
              { label: '약점 스킬', value: `${result.weaknesses?.length}개`, color: 'text-red-400' },
            ].map(({ label, value, color }) => (
              <div key={label} className="bg-gray-900 border border-gray-800 rounded-xl p-4 text-center">
                <p className={`text-2xl font-bold ${color}`}>{value}</p>
                <p className="text-xs text-gray-400 mt-1">{label}</p>
              </div>
            ))}
          </div>

          {result.note && (
            <p className="text-xs text-yellow-400 bg-yellow-900/20 border border-yellow-800 rounded-lg px-3 py-2">
              ⚠ {result.note} (경쟁자 {result.total_competitors}명)
            </p>
          )}

          {/* 레이더 차트 */}
          {radarData.length > 0 && (
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
              <p className="text-xs text-gray-400 mb-4">시장 상위 스킬 비교 (빈도 %)</p>
              <ResponsiveContainer width="100%" height={280}>
                <RadarChart data={radarData}>
                  <PolarGrid stroke="#374151" />
                  <PolarAngleAxis dataKey="skill" tick={{ fill: '#9ca3af', fontSize: 10 }} />
                  <Radar name="시장" dataKey="시장" stroke="#6366f1" fill="#6366f1" fillOpacity={0.2} />
                  <Radar name="나" dataKey="나" stroke="#10b981" fill="#10b981" fillOpacity={0.3} />
                  <Tooltip
                    contentStyle={{ background: '#111827', border: '1px solid #374151', borderRadius: 8 }}
                    itemStyle={{ color: '#d1d5db' }}
                  />
                </RadarChart>
              </ResponsiveContainer>
            </div>
          )}

          {/* 강점 / 약점 */}
          <div className="grid grid-cols-2 gap-4">
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
              <p className="text-xs text-green-400 mb-2 font-medium">✅ 강점 스킬</p>
              <div className="flex flex-wrap gap-1.5">
                {result.strengths?.map((s) => (
                  <span key={s} className="text-xs bg-green-900/30 text-green-300 border border-green-800 rounded-full px-2 py-0.5">{s}</span>
                ))}
              </div>
            </div>
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
              <p className="text-xs text-red-400 mb-2 font-medium">❌ 보완 필요</p>
              <div className="flex flex-wrap gap-1.5">
                {result.weaknesses?.map((s) => (
                  <span key={s} className="text-xs bg-red-900/30 text-red-300 border border-red-800 rounded-full px-2 py-0.5">{s}</span>
                ))}
              </div>
            </div>
          </div>

          {result.unique_skills?.length > 0 && (
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4">
              <p className="text-xs text-purple-400 mb-2 font-medium">💎 나만 가진 스킬</p>
              <div className="flex flex-wrap gap-1.5">
                {result.unique_skills.map((s) => (
                  <span key={s} className="text-xs bg-purple-900/30 text-purple-300 border border-purple-800 rounded-full px-2 py-0.5">{s}</span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
