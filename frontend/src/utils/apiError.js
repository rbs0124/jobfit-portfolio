/**
 * FastAPI/axios 오류 본문을 사용자에게 보여줄 문자열로 변환
 */
export function formatApiError(err) {
  if (!err?.response) {
    if (err?.code === 'ERR_NETWORK' || err?.message === 'Network Error') {
      return '서버에 연결할 수 없습니다. 백엔드(예: localhost:8001)와 Vite 프록시(npm run dev)를 확인하세요.'
    }
    return err?.message || '네트워크 오류가 발생했습니다.'
  }

  const status = err.response.status
  const data = err.response.data

  if (data == null || (typeof data === 'object' && Object.keys(data).length === 0)) {
    return `요청 실패 (HTTP ${status})`
  }

  const detail = data.detail

  if (typeof detail === 'string' && detail.trim()) {
    return detail
  }

  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => {
        if (typeof item === 'string') return item
        if (item == null) return ''
        if (typeof item.msg === 'string') return item.msg
        if (typeof item.message === 'string') return item.message
        const loc = Array.isArray(item.loc) ? item.loc.filter(Boolean).join('.') : ''
        const m = typeof item.msg === 'string' ? item.msg : ''
        if (loc && m) return `${loc}: ${m}`
        if (m) return m
        try {
          return JSON.stringify(item)
        } catch {
          return String(item)
        }
      })
      .map((s) => String(s).trim())
      .filter(Boolean)
    if (parts.length) return parts.join(' · ')
  }

  if (detail && typeof detail === 'object') {
    if (typeof detail.msg === 'string') return detail.msg
    if (typeof detail.message === 'string') return detail.message
  }

  if (typeof data.message === 'string' && data.message.trim()) {
    return data.message
  }

  if (typeof data.error === 'string' && data.error.trim()) {
    return data.error
  }

  return `요청 실패 (HTTP ${status})`
}
