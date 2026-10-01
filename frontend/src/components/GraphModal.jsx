import { useEffect, useRef, useState } from 'react'
import { X, Loader, Maximize2, GitBranch, Share2 } from 'lucide-react'
import { Network as VisNetwork } from 'vis-network'
import api from '../api'

/** 차분한 다크 톤 — 채도 낮춤, 그림자 최소 */
const NODE = {
  job: {
    bg: '#1c1917',
    border: '#57534e',
    hiBg: '#292524',
    hiBorder: '#78716c',
  },
  matched: {
    bg: '#134e4a',
    border: '#2dd4bf',
    hiBg: '#115e59',
    hiBorder: '#5eead4',
  },
  missing: {
    bg: '#4c0519',
    border: '#fb7185',
    hiBg: '#881337',
    hiBorder: '#fda4af',
  },
  neutral: {
    bg: '#27272a',
    border: '#52525b',
    hiBg: '#3f3f46',
    hiBorder: '#71717a',
  },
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

function edgeTitle(type, isWeak) {
  if (isWeak) return '데이터 상 같은 공고·같은 직무에서 자주 같이 적힌 스킬 (참고용 연결)'
  if (type === 'REQUIRES') return '이 공고가 요구하거나 우대하는 스킬'
  return `관계: ${type}`
}

export default function GraphModal({ jobId, skills, onClose }) {
  const containerRef = useRef(null)
  const networkRef = useRef(null)
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    setLoading(true)
    setData(null)
    api
      .post('/explain/job', { job_id: jobId, skills })
      .then(({ data }) => {
        setData(data)
        setLoading(false)
      })
      .catch(() => setLoading(false))
  }, [jobId, skills])

  useEffect(() => {
    if (!data?.graph || !containerRef.current) return

    if (networkRef.current) {
      networkRef.current.destroy()
      networkRef.current = null
    }

    const { nodes: rawNodes, edges: rawEdges } = data.graph

    const visNodes = rawNodes.map((n) => {
      const isJob = n.type === 'job'
      let kind = 'neutral'
      if (isJob) kind = 'job'
      else if (n.status === 'matched') kind = 'matched'
      else if (n.status === 'missing') kind = 'missing'

      const label = String(n.label || '').trim() || '—'
      return {
        id: n.id,
        label,
        title: isJob ? `공고: ${label}` : `스킬: ${label}`,
        color: visColor(kind),
        shape: isJob ? 'box' : 'dot',
        size: isJob ? undefined : 10,
        margin: isJob ? 10 : 8,
        font: {
          color: '#e4e4e7',
          size: isJob ? 12 : 11,
          face: 'system-ui, "Malgun Gothic", sans-serif',
          align: 'center',
          multi: false,
        },
        shapeProperties: {
          borderRadius: isJob ? 8 : 0,
        },
        borderWidth: isJob ? 1.5 : 1.5,
        shadow: { enabled: false },
        widthConstraint: isJob ? { minimum: 120, maximum: 300 } : { maximum: 200 },
        ...(isJob ? { heightConstraint: { minimum: 40 } } : {}),
        chosen: true,
      }
    })

    const visEdges = rawEdges.map((e, i) => {
      const isWeak = e.type === 'CO_OCCURS'
      const isReq = e.type === 'REQUIRES'
      return {
        id: `e-${i}`,
        from: e.from,
        to: e.to,
        label: '',
        title: edgeTitle(e.type, isWeak),
        color: {
          color: isWeak ? '#52525b' : '#6366f1',
          highlight: isWeak ? '#71717a' : '#a5b4fc',
          opacity: isWeak ? 0.35 : 0.55,
        },
        width: isWeak ? 1 : 1.5,
        dashes: isWeak,
        arrows: { to: { enabled: isReq, scaleFactor: 0.4 } },
        smooth: { type: 'cubicBezier', forceDirection: 'none', roundness: 0.35 },
        chosen: false,
      }
    })

    const options = {
      autoResize: true,
      height: '100%',
      width: '100%',
      background: { color: '#09090b' },
      nodes: {
        borderWidthSelected: 2,
        padding: 4,
      },
      edges: {
        font: { size: 0 },
        selectionWidth: 1,
      },
      physics: {
        enabled: true,
        solver: 'forceAtlas2Based',
        forceAtlas2Based: {
          gravitationalConstant: -26,
          centralGravity: 0.012,
          springLength: 150,
          springConstant: 0.032,
          damping: 0.62,
          avoidOverlap: 0.5,
        },
        stabilization: {
          enabled: true,
          iterations: 240,
          updateInterval: 20,
          fit: true,
        },
      },
      interaction: {
        hover: true,
        tooltipDelay: 80,
        zoomView: true,
        dragView: true,
        multiselect: false,
        navigationButtons: false,
        keyboard: false,
      },
      layout: { randomSeed: 7 },
    }

    const net = new VisNetwork(
      containerRef.current,
      { nodes: visNodes, edges: visEdges },
      options,
    )
    networkRef.current = net

    const fitView = (opts = {}) => {
      try {
        net.fit({
          padding: opts.padding ?? 64,
          animation: opts.animate
            ? { duration: 300, easingFunction: 'easeInOutQuad' }
            : false,
        })
      } catch {
        /* ignore */
      }
    }

    const onDone = () => {
      net.setOptions({ physics: { enabled: false } })
      requestAnimationFrame(() => {
        requestAnimationFrame(() => fitView({ animate: true }))
      })
    }

    net.once('stabilizationIterationsDone', onDone)

    const fallbackStop = window.setTimeout(() => {
      net.setOptions({ physics: { enabled: false } })
      fitView({ animate: false })
    }, 3800)

    const ro = new ResizeObserver(() => {
      if (networkRef.current) fitView({ animate: false, padding: 56 })
    })
    ro.observe(containerRef.current)

    return () => {
      window.clearTimeout(fallbackStop)
      ro.disconnect()
      net.destroy()
      networkRef.current = null
    }
  }, [data])

  const handleRecenter = () => {
    networkRef.current?.setOptions({ physics: false })
    try {
      networkRef.current?.fit({
        padding: 64,
        animation: { duration: 260, easingFunction: 'easeInOutQuad' },
      })
    } catch {
      /* ignore */
    }
  }

  const gnn = data?.gnn_score
  const jaccard = data?.jaccard_score

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm">
      <div
        className="flex w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-zinc-800/90 bg-zinc-950 shadow-2xl"
        style={{ maxHeight: 'min(92vh, 880px)' }}
      >
        <div className="flex flex-shrink-0 items-start justify-between gap-3 border-b border-zinc-800/80 px-5 py-4">
          <div className="min-w-0">
            <p className="text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">
              추천 근거
            </p>
            <h2 className="mt-1 truncate text-base font-semibold tracking-tight text-zinc-100">
              {data?.job_title || jobId}
            </h2>
            {data && (
              <p className="mt-2 text-xs leading-relaxed text-zinc-400">
                <span className="text-zinc-500">요약 지표 · </span>
                {gnn != null ? (
                  <>
                    임베딩 유사도{' '}
                    <span className="font-mono tabular-nums text-violet-300">{gnn}</span>
                    <span className="text-zinc-600"> · </span>
                  </>
                ) : null}
                스킬 겹침 비율{' '}
                <span className="font-mono tabular-nums text-teal-300">
                  {jaccard != null ? `${Math.round(Number(jaccard) * 100)}%` : '—'}
                </span>
                <span className="text-zinc-600"> · </span>
                맞음 {data.matched_skills?.length ?? 0} · 부족 {data.missing_skills?.length ?? 0}
              </p>
            )}
          </div>
          <div className="flex flex-shrink-0 items-center gap-0.5">
            {data && (
              <button
                type="button"
                onClick={handleRecenter}
                className="rounded-md p-2 text-zinc-500 transition-colors hover:bg-zinc-800/80 hover:text-zinc-200"
                title="전체가 보이도록 맞추기"
              >
                <Maximize2 size={17} strokeWidth={1.75} />
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              className="rounded-md p-2 text-zinc-500 transition-colors hover:bg-zinc-800/80 hover:text-zinc-200"
              aria-label="닫기"
            >
              <X size={18} strokeWidth={1.75} />
            </button>
          </div>
        </div>

        <div className="flex min-h-0 flex-1 flex-col gap-0 overflow-y-auto">
          {loading && (
            <div className="flex h-52 items-center justify-center gap-2 text-zinc-500">
              <Loader size={18} className="animate-spin" strokeWidth={1.75} />
              관계도를 불러오는 중…
            </div>
          )}

          {data && (
            <>
              <div className="border-b border-zinc-800/60 bg-zinc-900/30 px-5 py-4">
                <div className="flex gap-3">
                  <div className="mt-0.5 flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg bg-zinc-800/80 text-zinc-400">
                    <GitBranch size={16} strokeWidth={1.75} />
                  </div>
                  <div className="min-w-0 text-xs leading-relaxed text-zinc-400">
                    <p className="font-medium text-zinc-300">이 그림으로 무엇을 보나요?</p>
                    <p className="mt-2">
                      중앙에 가깝게 배치된 <strong className="font-medium text-zinc-200">사각형</strong>은
                      지금 보고 있는 <strong className="text-zinc-200">공고</strong>입니다.{' '}
                      <strong className="font-medium text-zinc-200">작은 점</strong>은 스킬이며, 색으로
                      내 프로필과의 관계를 나타냅니다.
                    </p>
                    <ul className="mt-2 list-inside list-disc space-y-1 text-zinc-500 marker:text-zinc-600">
                      <li>
                        <span className="text-teal-400/90">청록 테두리</span> — 공고에 필요한 스킬 중{' '}
                        <span className="text-zinc-400">내가 이미 가진 것</span>
                      </li>
                      <li>
                        <span className="text-rose-400/90">분홍 테두리</span> — 공고에는 있지만{' '}
                        <span className="text-zinc-400">프로필에 없는 스킬</span>
                      </li>
                      <li>
                        <span className="text-zinc-400">회색</span> — 공고 필수 목록 밖이지만, 다른 공고
                        데이터에서 <span className="text-zinc-400">같이 자주 등장하는 연관 스킬</span>
                      </li>
                    </ul>
                    <p className="mt-2 text-zinc-500">
                      <span className="text-indigo-400/80">보라색 실선·화살표</span>는 공고→스킬
                      <strong className="font-normal text-zinc-400"> 요구·우대</strong> 연결이고,{' '}
                      <span className="text-zinc-600">옅은 점선</span>은 스킬끼리의 &quot;자주 함께
                      쓰임&quot; 정도입니다.
                    </p>
                  </div>
                </div>
              </div>

              <div className="flex min-h-0 flex-1 flex-col px-5 pb-5 pt-4">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-[11px] font-medium text-zinc-500">
                    <Share2 size={14} strokeWidth={1.75} className="text-zinc-600" />
                    스킬 관계도
                  </div>
                  <p className="text-[11px] text-zinc-600">
                    끌어서 이동 · 휠로 확대/축소 · 노드에 올리면 설명
                  </p>
                </div>
                <div
                  ref={containerRef}
                  className="w-full flex-shrink-0 overflow-hidden rounded-lg border border-zinc-800/80 ring-1 ring-zinc-900/80"
                  style={{
                    height: 'clamp(280px, 42vh, 460px)',
                    minHeight: 280,
                  }}
                />
              </div>

              <div className="grid grid-cols-1 gap-3 border-t border-zinc-800/60 bg-zinc-950 px-5 py-4 sm:grid-cols-2">
                <div className="rounded-lg border border-zinc-800/80 bg-zinc-900/20 px-3 py-3">
                  <p className="mb-2 text-[11px] font-medium uppercase tracking-wider text-teal-500/90">
                    보유한 스킬
                  </p>
                  <div className="flex min-h-[2rem] flex-wrap gap-1.5">
                    {data.matched_skills?.length ? (
                      data.matched_skills.map((s) => (
                        <span
                          key={s}
                          className="rounded-md border border-teal-900/50 bg-teal-950/25 px-2 py-1 text-xs text-teal-100/95"
                        >
                          {s}
                        </span>
                      ))
                    ) : (
                      <span className="text-xs text-zinc-600">없음</span>
                    )}
                  </div>
                </div>
                <div className="rounded-lg border border-zinc-800/80 bg-zinc-900/20 px-3 py-3">
                  <p className="mb-2 text-[11px] font-medium uppercase tracking-wider text-rose-500/90">
                    부족한 스킬
                  </p>
                  <div className="flex min-h-[2rem] flex-wrap gap-1.5">
                    {data.missing_skills?.length ? (
                      data.missing_skills.map((s) => (
                        <span
                          key={s}
                          className="rounded-md border border-rose-900/45 bg-rose-950/20 px-2 py-1 text-xs text-rose-100/95"
                        >
                          {s}
                        </span>
                      ))
                    ) : (
                      <span className="text-xs text-zinc-600">없음</span>
                    )}
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap gap-x-6 gap-y-2 border-t border-zinc-800/60 px-5 py-3 text-[10px] text-zinc-500">
                <span className="flex items-center gap-2">
                  <span className="h-2 w-3 rounded-sm border border-stone-500 bg-stone-900" />
                  공고
                </span>
                <span className="flex items-center gap-2">
                  <span className="h-2 w-2 rounded-full border border-teal-400 bg-teal-950" />
                  보유 스킬
                </span>
                <span className="flex items-center gap-2">
                  <span className="h-2 w-2 rounded-full border border-rose-400 bg-rose-950" />
                  부족 스킬
                </span>
                <span className="flex items-center gap-2">
                  <span className="h-2 w-2 rounded-full border border-zinc-500 bg-zinc-800" />
                  연관 스킬
                </span>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
