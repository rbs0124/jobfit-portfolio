import { useState, useRef, useEffect } from 'react'
import { X } from 'lucide-react'
import { CATEGORIES } from '../categories'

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
  if (CATEGORIES.includes(trimmed)) return trimmed
  const lower = trimmed.toLowerCase()
  if (CATEGORY_ALIASES[lower]) return CATEGORY_ALIASES[lower]
  const found = CATEGORIES.find(
    (c) => c.toLowerCase().includes(lower) || lower.includes(c.toLowerCase())
  )
  return found || null
}

export default function CategoryInput({ value, onChange, id, allowEmpty = true }) {
  const [mode, setMode] = useState('select') // 'select' | 'input'
  const [draft, setDraft] = useState('')
  const [warn, setWarn] = useState('')
  const inputRef = useRef(null)

  useEffect(() => {
    if (mode === 'input') inputRef.current?.focus()
  }, [mode])

  const handleDraftConfirm = () => {
    if (!draft.trim()) { setMode('select'); setWarn(''); return }
    const resolved = resolveCategory(draft)
    if (resolved) {
      onChange(resolved)
      setDraft('')
      setWarn(`"${resolved}"(으)로 인식했습니다`)
      setTimeout(() => setWarn(''), 2500)
      setMode('select')
    } else {
      setWarn(`"${draft}"을(를) 인식할 수 없습니다. (예: 백엔드, Frontend, 데이터)`)
    }
  }

  return (
    <div>
      {mode === 'select' ? (
        <div className="flex gap-2">
          <select
            id={id}
            className="field flex-1"
            value={value}
            onChange={(e) => { onChange(e.target.value); setWarn('') }}
          >
            {allowEmpty && <option value="">전체 직군</option>}
            {!allowEmpty && !value && <option value="" disabled>직군 선택</option>}
            {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
          </select>
          <button type="button" onClick={() => setMode('input')} className="btn-secondary px-3 text-[13px]">
            직접 입력
          </button>
        </div>
      ) : (
        <div className="flex gap-2">
          <input
            ref={inputRef}
            id={id}
            className="field flex-1 border-brand"
            placeholder="예: 백엔드, 프론트, 데이터, ML/AI"
            value={draft}
            onChange={(e) => { setDraft(e.target.value); setWarn('') }}
            onKeyDown={(e) => {
              if (e.key === 'Enter') { e.preventDefault(); handleDraftConfirm() }
              if (e.key === 'Escape') { setMode('select'); setDraft(''); setWarn('') }
            }}
            onBlur={handleDraftConfirm}
          />
          <button
            type="button"
            onClick={() => { setMode('select'); setDraft(''); setWarn('') }}
            className="btn-secondary px-3"
            aria-label="직접 입력 취소"
          >
            <X size={15} aria-hidden="true" />
          </button>
        </div>
      )}

      {warn && (
        <p className={`mt-1.5 text-xs ${warn.endsWith('습니다') && !warn.includes('없') ? 'text-ok' : 'text-miss-text'}`}>
          {warn}
        </p>
      )}
    </div>
  )
}
