import { useEffect, useRef, useState } from 'react'
import { X, Loader, Maximize2 } from 'lucide-react'
import { Network as VisNetwork } from 'vis-network'
import api from '../api'

/** 보유 = 파랑, 부족 = 주황, 공고 = 진한 남색 (index.css 토큰과 같은 값) */
const NODE = {
  job: { bg: '#14171c', border: '#14171c', hiBg: '#2a2f38', hiBorder: '#2a2f38', font: '#ffffff' },
  matched: { bg: '#eaf0fd', border: '#2b59d9', hiBg: '#d6e1fb', hiBorder: '#1e44b0', font: '#1e44b0' },
  missing: { bg: '#fdf0e3', border: '#c26a12', hiBg: '#f9e0c6', hiBorder: '#9a4a06', font: '#9a4a06' },
  neutral: { bg: '#f1f3f6', border: '#b8c0cc', hiBg: '#e3e6eb', hiBorder: '#8c95a3', font: '#3d4350' },
}

function visColor(kind) {
  const p = NODE[kind]
  return {
    background: p.bg,
    border: p.border,
    highlight: { background: p.hiBg, border: p.hiBorder },
    hover: { background: p.hiBg, border: p.hiBorder },
  }
}

function edgeTitle(type, isWeak, count) {
  if (isWeak) return `같은 직군의 비슷한 국내 공고 ${count ?? ''}건에서 함께 요구 (참고용 연결)`
  if (type === 'REQUIRES') return '이 공고가 요구하거나 우대하는 스킬'
  return `관계: ${type}`
}

/**
 * 추천 근거 그래프 (크게 보기).
 * preloaded: 상세 패널에서 이미 받은 /explain/job 응답이 있으면 다시 요청하지 않음
 */
export default function GraphModal({ jobId, skills, preloaded, onClose }) {
  const containerRef = useRef(null)
  const networkRef = useRef(null)
  const [data, setData] = useState(preloaded ?? null)
  const [loading, setLoading] = useState(!preloaded)

  useEffect(() => {
    if (preloaded) return
    // 모달은 열 때마다 새로 마운트되므로 loading 초기값(true)으로 충분
    api
      .post('/explain/job', { job_id: jobId, skills })
      .then(({ data }) => setData(data))
      .catch(() => setData(null))
      .finally(() => setLoading(false))
  }, [jobId, skills, preloaded])

  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  useEffect(() => {
    if (!data?.graph || !containerRef.current) return

    const visNodes = data.graph.nodes.map((n) => {
      const isJob = n.type === 'job'
      const kind = isJob ? 'job' : n.status === 'matched' ? 'matched' : n.status === 'missing' ? 'missing' : 'neutral'
      const label = String(n.label || '').trim() || '—'
      return {
        id: n.id,
        label,
        title: isJob ? `공고: ${label}` : `스킬: ${label}`,
        color: visColor(kind),
        shape: 'box',
        margin: isJob ? 12 : 8,
        font: { color: NODE[kind].font, size: isJob ? 13 : 12, face: '"Plus Jakarta Sans", "Noto Sans KR", sans-serif' },
        shapeProperties: { borderRadius: isJob ? 10 : 14 },
        borderWidth: 1.5,
        widthConstraint: isJob ? { minimum: 120, maximum: 260 } : { maximum: 180 },
      }
    })

    const visEdges = data.graph.edges.map((e, i) => {
      const isWeak = e.type === 'CO_OCCURS'
      return {
        id: `e-${i}`,
        from: e.from,
        to: e.to,
        title: edgeTitle(e.type, isWeak, e.count),
        color: { color: isWeak ? '#c2c9d3' : '#9db3ee', highlight: isWeak ? '#8c95a3' : '#2b59d9' },
        width: isWeak ? 1 : 1.5,
        dashes: isWeak,
        arrows: { to: { enabled: e.type === 'REQUIRES', scaleFactor: 0.4 } },
        smooth: { type: 'continuous' },
      }
    })

    const net = new VisNetwork(
      containerRef.current,
      { nodes: visNodes, edges: visEdges },
      {
        autoResize: true,
        height: '100%',
        width: '100%',
        physics: {
          solver: 'forceAtlas2Based',
          forceAtlas2Based: { gravitationalConstant: -30, centralGravity: 0.012, springLength: 140, avoidOverlap: 0.6 },
          stabilization: { iterations: 240, fit: true },
        },
        interaction: { hover: true, tooltipDelay: 80 },
        layout: { randomSeed: 7 },
      },
    )
    networkRef.current = net
    net.once('stabilizationIterationsDone', () => {
      net.setOptions({ physics: { enabled: false } })
      net.fit({ animation: { duration: 300, easingFunction: 'easeInOutQuad' } })
    })

    return () => {
      net.destroy()
      networkRef.current = null
    }
  }, [data])

  const fit = () => networkRef.current?.fit({ animation: { duration: 260, easingFunction: 'easeInOutQuad' } })

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4"
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        role="dialog"
        aria-labelledby="graph-title"
        className="card flex w-full max-w-4xl flex-col overflow-hidden shadow-2xl"
        style={{ maxHeight: 'min(92vh, 880px)' }}
      >
        <div className="flex items-start justify-between gap-3 border-b border-line px-6 py-4">
          <div className="min-w-0">
            <p className="eyebrow">추천 근거</p>
            <h2 id="graph-title" className="mt-1 truncate text-lg font-bold">{data?.job_title || jobId}</h2>
          </div>
          <div className="flex gap-1">
            {data && (
              <button type="button" onClick={fit} className="rounded-lg p-2 text-muted hover:bg-soft hover:text-ink" aria-label="전체 보기로 맞추기">
                <Maximize2 size={17} aria-hidden="true" />
              </button>
            )}
            <button type="button" onClick={onClose} className="rounded-lg p-2 text-muted hover:bg-soft hover:text-ink" aria-label="닫기">
              <X size={18} aria-hidden="true" />
            </button>
          </div>
        </div>

        {loading && (
          <div className="flex h-60 items-center justify-center gap-2 text-sm text-muted">
            <Loader size={18} className="animate-spin" aria-hidden="true" /> 관계도를 불러오는 중…
          </div>
        )}
        {!loading && !data && <p className="p-6 text-sm text-miss-text">추천 근거를 불러오지 못했습니다.</p>}

        {data && (
          <>
            <div ref={containerRef} className="bg-canvas" style={{ height: 'clamp(320px, 56vh, 560px)' }} />
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-line px-6 py-3 text-xs text-muted">
              <span className="flex items-center gap-1.5"><span className="h-2.5 w-4 rounded-sm bg-ink" />공고</span>
              <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full border-2 border-brand bg-brand-soft" />보유 스킬</span>
              <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full border-2 border-miss bg-miss-soft" />부족 스킬</span>
              <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full border-2 border-[#b8c0cc] bg-soft" />자주 함께 쓰이는 스킬</span>
              <span className="ml-auto">끌어서 이동 · 휠로 확대/축소</span>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
