import { useEffect, useState } from 'react'
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer,
  RadarChart, Radar, PolarGrid, PolarAngleAxis,
} from 'recharts'
import { TrendingUp, Zap, Grid } from 'lucide-react'
import api from '../api'
import CategoryInput from '../components/CategoryInput'

export default function Trends() {
  const [tab, setTab] = useState('top')
  const [category, setCategory] = useState('')
  const [topSkills, setTopSkills] = useState([])
  const [rising, setRising] = useState([])
  const [clusters, setClusters] = useState([])
  const [loading, setLoading] = useState(false)

  useEffect(() => { fetchAll() }, [category])

  const fetchAll = async () => {
    setLoading(true)
    try {
      const [t, r, c] = await Promise.all([
        api.get('/trends/skills', { params: { top_n: 20, category: category || undefined } }),
        api.get('/trends/rising', { params: { top_n: 15 } }),
        api.get('/trends/clusters', { params: { top_per_cluster: 4 } }),
      ])
      setTopSkills(t.data.skills)
      setRising(r.data.skills)
      setClusters(c.data.clusters)
    } catch {}
    setLoading(false)
  }

  const chartData = topSkills.slice(0, 15).map((s) => ({
    name: s.skill?.length > 14 ? s.skill.slice(0, 14) + '…' : s.skill,
    score: parseFloat((s.importance_score || 0).toFixed(3)),
  }))

  const risingData = rising.slice(0, 10).map((s) => ({
    name: s.skill?.length > 14 ? s.skill.slice(0, 14) + '…' : s.skill,
    momentum: parseFloat((s.momentum_score || s.importance_score || 0).toFixed(3)),
  }))

  return (
    <div className="max-w-5xl mx-auto space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-white mb-1">시장 트렌드</h1>
          <p className="text-gray-400 text-sm">Weighted Degree + Louvain 클러스터 + Rising Skills</p>
        </div>
        <CategoryInput value={category} onChange={setCategory} />
      </div>

      {/* 탭 */}
      <div className="flex gap-1 bg-gray-900 border border-gray-800 rounded-xl p-1 w-fit">
        {[
          { key: 'top', icon: BarChart, label: '중요도 Top 스킬' },
          { key: 'rising', icon: Zap, label: 'Rising Skills' },
          { key: 'clusters', icon: Grid, label: '클러스터' },
        ].map(({ key, icon: Icon, label }) => (
          <button
            key={key}
            onClick={() => setTab(key)}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm transition-colors ${
              tab === key ? 'bg-indigo-600 text-white' : 'text-gray-400 hover:text-white'
            }`}
          >
            <Icon size={14} /> {label}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="text-gray-400 text-sm text-center py-12">로딩 중...</div>
      ) : (
        <>
          {tab === 'top' && (
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
              <p className="text-xs text-gray-400 mb-4">Weighted Degree 기반 스킬 중요도</p>
              <ResponsiveContainer width="100%" height={300}>
                <BarChart data={chartData} layout="vertical" margin={{ left: 20 }}>
                  <XAxis type="number" tick={{ fill: '#9ca3af', fontSize: 10 }} />
                  <YAxis dataKey="name" type="category" width={110} tick={{ fill: '#d1d5db', fontSize: 11 }} />
                  <Tooltip
                    contentStyle={{ background: '#111827', border: '1px solid #374151', borderRadius: 8 }}
                    labelStyle={{ color: '#fff' }}
                    itemStyle={{ color: '#a5b4fc' }}
                  />
                  <Bar dataKey="score" fill="#4f46e5" radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}

          {tab === 'rising' && (
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
              <p className="text-xs text-gray-400 mb-4">Momentum Score 기반 떠오르는 스킬</p>
              <ResponsiveContainer width="100%" height={300}>
                <BarChart data={risingData} layout="vertical" margin={{ left: 20 }}>
                  <XAxis type="number" tick={{ fill: '#9ca3af', fontSize: 10 }} />
                  <YAxis dataKey="name" type="category" width={110} tick={{ fill: '#d1d5db', fontSize: 11 }} />
                  <Tooltip
                    contentStyle={{ background: '#111827', border: '1px solid #374151', borderRadius: 8 }}
                    labelStyle={{ color: '#fff' }}
                    itemStyle={{ color: '#fcd34d' }}
                  />
                  <Bar dataKey="momentum" fill="#d97706" radius={[0, 4, 4, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}

          {tab === 'clusters' && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {clusters.map((cl) => (
                <div key={cl.cluster_id} className="bg-gray-900 border border-gray-800 rounded-xl p-4">
                  <p className="text-xs text-gray-400 mb-2 font-medium">Cluster #{cl.cluster_id}</p>
                  <div className="flex flex-wrap gap-1.5">
                    {cl.skills?.map(({ skill, score }) => (
                      <span
                        key={skill}
                        title={`importance: ${score}`}
                        className="text-xs bg-gray-800 text-gray-300 border border-gray-700 rounded-full px-2 py-0.5"
                      >
                        {skill}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  )
}
