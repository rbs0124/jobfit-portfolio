import { Component } from 'react'
import { AlertCircle } from 'lucide-react'

/**
 * 라우트 단위 렌더 오류 시 전체 앱 대신 메시지 표시 (빈/검은 화면 방지)
 */
export default class RouteErrorBoundary extends Component {
  state = { error: null }

  static getDerivedStateFromError(error) {
    return { error }
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children

    const msg = error?.message || String(error)
    return (
      <div className="mx-auto max-w-lg rounded-2xl border border-red-900/50 bg-red-950/30 p-6 text-left">
        <div className="flex gap-3">
          <AlertCircle className="mt-0.5 h-5 w-5 flex-shrink-0 text-red-400" />
          <div className="min-w-0 space-y-2">
            <p className="text-sm font-semibold text-red-200">페이지 렌더링 중 오류</p>
            <p className="text-xs leading-relaxed text-zinc-400">
              분석 응답 일부가 예상과 다를 때 발생할 수 있습니다. 새로고침 후 다시 시도하세요.
            </p>
            <pre className="max-h-40 overflow-auto rounded-lg border border-zinc-800 bg-zinc-950/80 p-2 text-[11px] text-red-100/90">
              {msg}
            </pre>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="rounded-lg bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-100 hover:bg-zinc-700"
            >
              새로고침
            </button>
          </div>
        </div>
      </div>
    )
  }
}
