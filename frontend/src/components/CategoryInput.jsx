import { useState, useRef, useEffect } from 'react'
import { ChevronDown, X } from 'lucide-react'

const CATEGORIES = ['ML/AI', 'Backend', 'Frontend', 'DevOps', 'Data', 'Mobile', 'Security']

// 한글 / 축약어 → canonical 카테고리 매핑
const CATEGORY_ALIASES = {
  // ML/AI
  '머신러닝': 'ML/AI', '딥러닝': 'ML/AI', 'ai': 'ML/AI', '인공지능': 'ML/AI',
  'ml': 'ML/AI', 'ml/ai': 'ML/AI', '머신러닝ai': 'ML/AI', 'machine learning': 'ML/AI',
  // Backend
  '백엔드': 'Backend', '백 엔드': 'Backend', '서버': 'Backend', 'back': 'Backend',
  'back-end': 'Backend', 'server': 'Backend', '서버개발': 'Backend',
  // Frontend
  '프론트엔드': 'Frontend', '프론트 엔드': 'Frontend', '프론트': 'Frontend',
  'front': 'Frontend', 'front-end': 'Frontend', 'ui': 'Frontend', '웹프론트': 'Frontend',
  // DevOps
  '데브옵스': 'DevOps', 'dev ops': 'DevOps', 'devops': 'DevOps',
  '인프라': 'DevOps', 'infra': 'DevOps', 'sre': 'DevOps', '클라우드': 'DevOps',
  // Data
  '데이터': 'Data', '데이터분석': 'Data', '데이터사이언스': 'Data',
  'data science': 'Data', 'data analyst': 'Data', 'da': 'Data', 'ds': 'Data',
  // Mobile
  '모바일': 'Mobile', 'ios': 'Mobile', 'android': 'Mobile', '안드로이드': 'Mobile',
  '앱': 'Mobile', 'app': 'Mobile', '앱개발': 'Mobile',
  // Security
  '보안': 'Security', '정보보안': 'Security', 'sec': 'Security',
  'cybersecurity': 'Security', '사이버보안': 'Security',
}

function resolveCategory(input) {
  if (!input) return null
  const trimmed = input.trim()
  // 정확히 canonical과 일치
  if (CATEGORIES.includes(trimmed)) return trimmed
  // alias 사전
  const lower = trimmed.toLowerCase()
  if (CATEGORY_ALIASES[lower]) return CATEGORY_ALIASES[lower]
  // prefix fuzzy: canonical 중 포함되는 것
  const found = CATEGORIES.find(
    (c) => c.toLowerCase().includes(lower) || lower.includes(c.toLowerCase())
  )
  return found || null
}

export default function CategoryInput({ value, onChange }) {
  const [mode, setMode] = useState('select') // 'select' | 'input'
  const [draft, setDraft] = useState('')
  const [warn, setWarn] = useState('')
  const inputRef = useRef(null)

  useEffect(() => {
    if (mode === 'input') inputRef.current?.focus()
  }, [mode])

  const handleSelect = (e) => {
    const v = e.target.value
    onChange(v)
    setWarn('')
  }

  const handleDraftChange = (e) => {
    setDraft(e.target.value)
    setWarn('')
  }

  const handleDraftConfirm = () => {
    if (!draft.trim()) { onChange(''); setWarn(''); return }
    const resolved = resolveCategory(draft)
    if (resolved) {
      onChange(resolved)
      setDraft('')
      setWarn(`→ "${resolved}" 으로 인식`)
      setTimeout(() => setWarn(''), 2500)
      setMode('select')
    } else {
      setWarn(`"${draft}" 을 인식할 수 없습니다. (예: 백엔드, Frontend, 데이터…)`)
    }
  }

  const handleDraftKey = (e) => {
    if (e.key === 'Enter') handleDraftConfirm()
    if (e.key === 'Escape') { setMode('select'); setDraft(''); setWarn('') }
  }

  return (
    <div className="flex-1">
      {mode === 'select' ? (
        <div className="flex gap-2">
          <select
            className="flex-1 bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500"
            value={value}
            onChange={handleSelect}
          >
            <option value="">전체 직군</option>
            {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
          </select>
          <button
            type="button"
            onClick={() => setMode('input')}
            className="px-3 py-2 bg-gray-700 border border-gray-600 rounded-lg text-xs text-gray-300 hover:bg-gray-600 hover:text-white transition-colors whitespace-nowrap"
          >
            직접 입력
          </button>
        </div>
      ) : (
        <div className="flex gap-2">
          <div className="flex-1 relative">
            <input
              ref={inputRef}
              className="w-full bg-gray-800 border border-indigo-600 rounded-lg px-3 py-2 text-sm text-white placeholder-gray-500 focus:outline-none"
              placeholder="예: 백엔드, 프론트, 데이터, ML/AI…"
              value={draft}
              onChange={handleDraftChange}
              onKeyDown={handleDraftKey}
              onBlur={handleDraftConfirm}
            />
          </div>
          <button
            type="button"
            onClick={() => { setMode('select'); setDraft(''); setWarn('') }}
            className="px-2 py-2 text-gray-400 hover:text-white"
          >
            <X size={15} />
          </button>
        </div>
      )}

      {/* 현재 선택된 카테고리 표시 */}
      {value && (
        <div className="flex items-center gap-1 mt-1">
          <span className="text-xs text-indigo-300 bg-indigo-900/40 border border-indigo-700 rounded-full px-2 py-0.5">
            {value}
          </span>
          <button
            onClick={() => { onChange(''); setWarn('') }}
            className="text-gray-500 hover:text-red-400"
          >
            <X size={11} />
          </button>
        </div>
      )}

      {warn && (
        <p className={`text-xs mt-1 ${warn.startsWith('→') ? 'text-green-400' : 'text-yellow-400'}`}>
          {warn}
        </p>
      )}
    </div>
  )
}
