import { useState, useEffect, useRef, useCallback } from 'react'
import { X, Plus, BookmarkPlus, Trash2 } from 'lucide-react'
import api from '../api'

export default function SkillInput({
  value,
  onChange,
  placeholder = '스킬 입력 후 Enter (한글 가능)',
  /** 로그인 사용자에게 프리셋 불러오기·저장 표시 */
  presetsEnabled = true,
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
      {showPresetBar && (
        <div className="mb-3 rounded-lg border border-zinc-700/80 bg-zinc-900/50 px-3 py-2.5">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] font-medium uppercase tracking-wide text-zinc-500">
              내 스킬 프리셋
            </span>
            <button
              type="button"
              onClick={() => {
                setPresetMsg('')
                setSaveOpen(true)
              }}
              disabled={!value.length}
              className="inline-flex items-center gap-1 rounded-md border border-indigo-700/60 bg-indigo-950/40 px-2 py-1 text-[11px] font-medium text-indigo-200 transition hover:bg-indigo-900/50 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <BookmarkPlus size={13} strokeWidth={2} />
              현재 목록 저장
            </button>
          </div>
          {presets.length === 0 ? (
            <p className="text-xs text-zinc-500">
              저장된 프리셋이 없습니다. 스킬을 입력한 뒤 &quot;현재 목록 저장&quot;을 누르면 다음부터 한 번에 불러올 수 있습니다.
            </p>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {presets.map((p) => (
                <div
                  key={p.preset_id}
                  className="group flex items-center gap-0.5 rounded-md border border-zinc-600/70 bg-zinc-800/80 pl-2 pr-0.5"
                >
                  <button
                    type="button"
                    onClick={() => applyPreset(p.skills || [])}
                    className="max-w-[10rem] truncate py-1 text-left text-xs font-medium text-zinc-200 hover:text-white"
                    title={(p.skills || []).join(', ')}
                  >
                    {p.name}
                  </button>
                  <button
                    type="button"
                    onClick={(e) => deletePreset(e, p.preset_id)}
                    className="rounded p-1 text-zinc-500 opacity-70 hover:bg-zinc-700 hover:text-red-400 group-hover:opacity-100"
                    title="프리셋 삭제"
                    aria-label={`${p.name} 삭제`}
                  >
                    <Trash2 size={12} strokeWidth={2} />
                  </button>
                </div>
              ))}
            </div>
          )}
          {presetMsg && (
            <p
              className={`mt-2 text-xs ${presetMsgOk ? 'text-emerald-400/90' : 'text-red-400/90'}`}
            >
              {presetMsg}
            </p>
          )}
        </div>
      )}

      {saveOpen && (
        <div
          role="presentation"
          className="fixed inset-0 z-[70] flex items-center justify-center bg-black/60 p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              setSaveOpen(false)
              setSaveName('')
            }
          }}
        >
          <div
            role="dialog"
            className="w-full max-w-sm rounded-xl border border-zinc-700 bg-zinc-900 p-5 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <p className="mb-3 text-sm font-medium text-white">프리셋 이름</p>
            <input
              autoFocus
              className="mb-4 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white placeholder-zinc-500 focus:border-indigo-500 focus:outline-none"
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
                className="rounded-lg px-3 py-2 text-xs text-zinc-400 hover:bg-zinc-800 hover:text-white"
              >
                취소
              </button>
              <button
                type="button"
                onClick={saveCurrentAsPreset}
                disabled={presetBusy}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {presetBusy ? '저장 중…' : '저장'}
              </button>
            </div>
          </div>
        </div>
      )}

      <div ref={wrapRef} className="relative mb-2 flex gap-2">
        <div className="relative flex-1">
          <input
            className="w-full rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 text-sm text-white placeholder-gray-500 focus:border-indigo-500 focus:outline-none"
            value={input}
            onChange={handleChange}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                add()
              }
              if (e.key === 'Escape') setShowDrop(false)
            }}
            onFocus={() => suggestions.length > 0 && setShowDrop(true)}
            placeholder={placeholder}
            autoComplete="off"
          />

          {showDrop && suggestions.length > 0 && (
            <ul className="absolute top-full left-0 right-0 z-50 mt-1 max-h-60 overflow-auto rounded-lg border border-gray-700 bg-gray-800 shadow-xl">
              {suggestions.map((s) => (
                <li
                  key={s}
                  onMouseDown={(e) => {
                    e.preventDefault()
                    add(s)
                  }}
                  className="flex cursor-pointer items-center justify-between px-3 py-2 text-sm text-gray-200 transition-colors hover:bg-indigo-600 hover:text-white"
                >
                  <span>{s}</span>
                  <span className="text-xs text-gray-400 hover:text-white">선택</span>
                </li>
              ))}
              {input && !suggestions.includes(input) && (
                <li
                  onMouseDown={(e) => {
                    e.preventDefault()
                    add(input)
                  }}
                  className="cursor-pointer border-t border-gray-700 px-3 py-2 text-xs text-gray-400 hover:bg-gray-700"
                >
                  &quot;{input}&quot; 직접 추가
                </li>
              )}
            </ul>
          )}
        </div>

        <button
          type="button"
          onClick={() => add()}
          className="flex-shrink-0 rounded-lg bg-indigo-600 px-3 py-2 transition-colors hover:bg-indigo-500"
        >
          <Plus size={16} />
        </button>
      </div>

      <div className="flex flex-wrap gap-2">
        {value.map((skill) => (
          <span
            key={skill}
            className="flex items-center gap-1 rounded-full border border-indigo-700 bg-indigo-900/50 px-3 py-1 text-xs text-indigo-300"
          >
            {skill}
            <button type="button" onClick={() => remove(skill)}>
              <X size={12} className="hover:text-red-400" />
            </button>
          </span>
        ))}
      </div>
    </div>
  )
}
