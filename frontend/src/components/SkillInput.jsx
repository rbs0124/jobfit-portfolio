import { useState, useEffect, useRef, useCallback } from 'react'
import { X, Plus, BookmarkPlus, Trash2 } from 'lucide-react'
import api from '../api'

export default function SkillInput({
  value,
  onChange,
  placeholder = '스킬 입력 후 Enter (한글 가능)',
  /** 로그인 사용자에게 프리셋 불러오기·저장 표시 */
  presetsEnabled = true,
  /** <label htmlFor>와 연결할 입력창 id */
  id,
}) {
  const [input, setInput] = useState('')
  const [suggestions, setSuggestions] = useState([])
  const [showDrop, setShowDrop] = useState(false)
  const [presets, setPresets] = useState([])
  const [saveOpen, setSaveOpen] = useState(false)
  const [saveName, setSaveName] = useState('')
  const [presetMsg, setPresetMsg] = useState('')
  const [presetMsgOk, setPresetMsgOk] = useState(true)
  const [presetBusy, setPresetBusy] = useState(false)
  const debounceRef = useRef(null)
  const wrapRef = useRef(null)
  const toastTimerRef = useRef(null)
  const preset404WarnedRef = useRef(false)
  const presetOtherErrorWarnedRef = useRef(false)

  const hasToken = typeof localStorage !== 'undefined' && !!localStorage.getItem('token')

  const showToast = useCallback((text, ok = true) => {
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current)
    setPresetMsg(text)
    setPresetMsgOk(ok)
    toastTimerRef.current = setTimeout(() => setPresetMsg(''), ok ? 2000 : 5500)
  }, [])

  const loadPresets = useCallback(async () => {
    if (!presetsEnabled) {
      setPresets([])
      return
    }
    if (typeof localStorage === 'undefined' || !localStorage.getItem('token')) {
      setPresets([])
      return
    }
    try {
      const { data } = await api.get('/skills/presets')
      setPresets(Array.isArray(data.presets) ? data.presets : [])
      preset404WarnedRef.current = false
      presetOtherErrorWarnedRef.current = false
    } catch (err) {
      setPresets([])
      const st = err.response?.status
      const detail = err.response?.data?.detail
      const isNotFound = st === 404 || detail === 'Not Found'

      if (isNotFound && !preset404WarnedRef.current) {
        preset404WarnedRef.current = true
        showToast(
          '프리셋 API(404)입니다. 백엔드를 8001에서 띄웠는지, API 최신 코드인지 확인하세요.',
          false,
        )
        return
      }

      if (!isNotFound && !presetOtherErrorWarnedRef.current) {
        presetOtherErrorWarnedRef.current = true
        if (st === 401) {
          showToast(
            '프리셋은 로그인 후 사용할 수 있습니다. 토큰이 만료되었다면 다시 로그인해 주세요.',
            false,
          )
        } else if (st != null && st >= 500) {
          showToast(
            '서버/DB 오류로 프리셋을 불러오지 못했습니다. PostgreSQL 실행 여부와 백엔드 터미널 로그를 확인해 주세요.',
            false,
          )
        } else if (!err.response) {
          showToast(
            '프리셋 서버에 연결하지 못했습니다. 백엔드(127.0.0.1:8001)가 켜져 있는지 확인해 주세요.',
            false,
          )
        } else if (typeof detail === 'string') {
          showToast(detail, false)
        }
      }
    }
  }, [presetsEnabled, showToast])

  useEffect(() => {
    // 마운트 시 프리셋 불러오기 (비동기 fetch 패턴, 연쇄 렌더 없음)
    // eslint-disable-next-line react-hooks/set-state-in-effect
    loadPresets()
  }, [loadPresets])

  useEffect(() => {
    if (!presetsEnabled) return
    const onFocus = () => loadPresets()
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [presetsEnabled, loadPresets])

  useEffect(() => {
    const handler = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) {
        setShowDrop(false)
      }
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  const fetchSuggestions = (q) => {
    clearTimeout(debounceRef.current)
    if (!q || q.length < 1) {
      setSuggestions([])
      setShowDrop(false)
      return
    }
    debounceRef.current = setTimeout(async () => {
      try {
        const { data } = await api.get('/skills/suggest', { params: { q, top_n: 6 } })
        setSuggestions(data.suggestions || [])
        setShowDrop((data.suggestions || []).length > 0)
      } catch {
        setSuggestions([])
      }
    }, 250)
  }

  const handleChange = (e) => {
    const v = e.target.value
    setInput(v)
    fetchSuggestions(v)
  }

  const add = (skill) => {
    const trimmed = (skill || input).trim()
    if (trimmed && !value.includes(trimmed)) {
      onChange([...value, trimmed])
    }
    setInput('')
    setSuggestions([])
    setShowDrop(false)
  }

  const remove = (skill) => onChange(value.filter((s) => s !== skill))

  const applyPreset = (skills) => {
    onChange([...skills])
    showToast('프리셋을 적용했습니다', true)
  }

  const deletePreset = async (e, presetId) => {
    e.stopPropagation()
    try {
      await api.delete(`/skills/presets/${presetId}`)
      await loadPresets()
      showToast('프리셋을 삭제했습니다', true)
    } catch {
      showToast('삭제에 실패했습니다', false)
    }
  }

  const saveCurrentAsPreset = async () => {
    const name = saveName.trim()
    if (!name) {
      showToast('프리셋 이름을 입력하세요', false)
      return
    }
    if (!value.length) {
      showToast('저장할 스킬을 먼저 추가하세요', false)
      return
    }
    setPresetBusy(true)
    try {
      await api.post('/skills/presets', { name, skills: value })
      setSaveOpen(false)
      setSaveName('')
      await loadPresets()
      showToast(`「${name}」 프리셋을 저장했습니다`, true)
    } catch (err) {
      const d = err.response?.data?.detail
      const raw = typeof d === 'string' ? d : '저장에 실패했습니다'
      const msg =
        raw === 'Not Found'
          ? '프리셋 저장 경로를 찾을 수 없습니다. `npm run dev`로 Vite를 켜고 localhost:5173으로 접속하세요. Cursor/브라우저 내장 미리보기만 쓰면 /api 프록시가 없을 수 있습니다. 백엔드는 127.0.0.1:8001 인지 확인하거나, frontend/.env.local에 VITE_API_BASE_URL=http://127.0.0.1:8001 을 넣으세요.'
          : raw
      showToast(msg, false)
    } finally {
      setPresetBusy(false)
    }
  }

  const showPresetBar = presetsEnabled && hasToken

  return (
    <div>
      <div ref={wrapRef} className="relative">
        <div className="flex min-h-[52px] flex-wrap items-center gap-2 rounded-xl border border-line-strong bg-surface px-3 py-2.5 focus-within:border-brand">
          {value.map((skill) => (
            <span key={skill} className="chip chip-me">
              {skill}
              <button
                type="button"
                onClick={() => remove(skill)}
                aria-label={`${skill} 삭제`}
                className="flex rounded-full p-0.5 hover:bg-white/60"
              >
                <X size={13} strokeWidth={2.4} aria-hidden="true" />
              </button>
            </span>
          ))}
          <input
            id={id}
            className="h-[30px] min-w-[140px] flex-1 border-0 bg-transparent text-sm text-ink placeholder:text-muted focus:outline-none"
            value={input}
            onChange={handleChange}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                add()
              }
              if (e.key === 'Backspace' && !input && value.length) remove(value[value.length - 1])
              if (e.key === 'Escape') setShowDrop(false)
            }}
            onFocus={() => suggestions.length > 0 && setShowDrop(true)}
            placeholder={placeholder}
            autoComplete="off"
          />
        </div>

        {showDrop && suggestions.length > 0 && (
          <ul className="absolute left-0 right-0 top-full z-50 mt-1 max-h-60 overflow-auto rounded-xl border border-line bg-surface py-1 shadow-lg">
            {suggestions.map((s) => (
              <li
                key={s}
                onMouseDown={(e) => {
                  e.preventDefault()
                  add(s)
                }}
                className="flex cursor-pointer items-center justify-between px-3 py-2 text-sm text-ink hover:bg-brand-soft"
              >
                <span>{s}</span>
                <Plus size={14} className="text-muted" aria-hidden="true" />
              </li>
            ))}
            {input && !suggestions.includes(input) && (
              <li
                onMouseDown={(e) => {
                  e.preventDefault()
                  add(input)
                }}
                className="cursor-pointer border-t border-line px-3 py-2 text-xs text-muted hover:bg-soft"
              >
                &quot;{input}&quot; 그대로 추가
              </li>
            )}
          </ul>
        )}
      </div>

      {showPresetBar && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <span className="mr-1 text-[13px] text-muted">스킬 프리셋</span>
          {presets.map((p) => (
            <span key={p.preset_id} className="chip chip-n border border-line pr-1.5">
              <button
                type="button"
                onClick={() => applyPreset(p.skills || [])}
                className="max-w-[10rem] truncate hover:text-ink"
                title={(p.skills || []).join(', ')}
              >
                {p.name}
              </button>
              <button
                type="button"
                onClick={(e) => deletePreset(e, p.preset_id)}
                className="flex rounded-full p-0.5 text-muted hover:bg-white hover:text-danger"
                aria-label={`${p.name} 프리셋 삭제`}
              >
                <Trash2 size={12} strokeWidth={2} aria-hidden="true" />
              </button>
            </span>
          ))}
          <button
            type="button"
            onClick={() => {
              setPresetMsg('')
              setSaveOpen(true)
            }}
            disabled={!value.length}
            className="chip border border-dashed border-[#b8c0cc] bg-surface text-body hover:bg-soft disabled:cursor-not-allowed disabled:opacity-45"
          >
            <BookmarkPlus size={13} strokeWidth={2} aria-hidden="true" />
            현재 세트 저장
          </button>
          {presetMsg && (
            <span className={`text-xs ${presetMsgOk ? 'text-ok' : 'text-danger'}`}>{presetMsg}</span>
          )}
        </div>
      )}

      {saveOpen && (
        <div
          role="presentation"
          className="fixed inset-0 z-[70] flex items-center justify-center bg-ink/40 p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              setSaveOpen(false)
              setSaveName('')
            }
          }}
        >
          <div role="dialog" aria-labelledby="preset-title" className="card w-full max-w-sm p-6 shadow-xl">
            <label id="preset-title" htmlFor="preset-name" className="label">
              프리셋 이름
            </label>
            <input
              id="preset-name"
              autoFocus
              className="field mb-5"
              placeholder="예: 백엔드 지원용"
              value={saveName}
              onChange={(e) => setSaveName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') saveCurrentAsPreset()
                if (e.key === 'Escape') {
                  setSaveOpen(false)
                  setSaveName('')
                }
              }}
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => {
                  setSaveOpen(false)
                  setSaveName('')
                }}
                className="btn-secondary"
              >
                취소
              </button>
              <button type="button" onClick={saveCurrentAsPreset} disabled={presetBusy} className="btn-primary">
                {presetBusy ? '저장 중…' : '저장'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
