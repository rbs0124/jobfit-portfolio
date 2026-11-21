/**
 * 학습 로드맵 표시 (커리어 멘토·기업 분석 공용) — roadmap = /roadmap/status 의 result
 * 위: 선행 관계로 묶인 스킬(백엔드 group)을 화살표 흐름으로 / 아래: 관계 목록에 없는 낱개 스킬 / 설명은 제목별 카드
 */
import { ArrowRight } from 'lucide-react'

const str = (v) => (v == null ? '' : String(v).trim())

/** 로드맵 설명(roadmap.py: 제목 줄 + 내용)을 제목·항목 목록으로 나눔.
 *  제목으로 시작하는 줄마다 새 구간 — LLM이 빈 줄을 빼먹거나 "학습 방법: a; b" 처럼 한 줄에 붙여 써도 처리 */
const TIP_TITLES = ['순서 요약', '왜 이 순서인가', '학습 방법', '보유 스킬과 연결', '주의점']
function parseExplanation(text) {
  const blocks = []
  for (const raw of text.split('\n')) {
    let line = raw.trim()
    if (!line) continue
    const t = TIP_TITLES.find((x) => line.startsWith(x))
    if (t || !blocks.length) {
      blocks.push({ title: t || '', items: [] })
      if (t) line = line.slice(t.length).replace(/^\s*:\s*/, '')
    }
    blocks.at(-1).items.push(...line.replace(/^-\s*/, '').split(/;\s*/).map((s) => s.trim()).filter(Boolean))
  }
  return blocks.filter((b) => b.items.length)
}

/** 선행 관계 글. 바로 앞 카드 하나뿐이면 화살표로 충분해 생략 (NestJS 처럼 선행이 둘이거나 보유 스킬이 선행일 때만 표시) */
function prereqText(st, prev, gapSet) {
  const pre = (Array.isArray(st.prerequisites) ? st.prerequisites : []).map(str).filter(Boolean)
  if (!pre.length || (pre.length === 1 && pre[0] === prev)) return ''
  return `${pre.map((p) => (gapSet.has(p) ? p : `${p}(보유)`)).join(' · ')} 다음`
}

function StepCard({ st, prev, gapSet }) {
  const name = str(st.skill)
  const pre = prereqText(st, prev, gapSet)
  return (
    <div className="w-[150px] rounded-xl border-[1.5px] border-line bg-surface px-3.5 py-3">
      <p className="truncate text-base font-bold" title={name}>{name}</p>
      {pre && <p className="mt-1 text-xs text-body">{pre}</p>}
    </div>
  )
}

export default function RoadmapView({ roadmap }) {
  if (!roadmap) return null
  const steps = Array.isArray(roadmap.steps) ? roadmap.steps.filter((s) => s && str(s.skill)) : []
  const gapSet = new Set(steps.map((s) => str(s.skill)))
  // 백엔드 group 번호가 같은 연속 단계 = 한 묶음 (group 없는 예전 응답은 단계마다 따로)
  const units = steps.reduce((acc, st) => {
    const last = acc.at(-1)
    if (last && st.group != null && last[0].group === st.group) last.push(st)
    else acc.push([st])
    return acc
  }, [])
  const chains = units.filter((u) => u.length > 1)
  const singles = units.filter((u) => u.length === 1).map((u) => u[0])
  const explanation = str(roadmap.explanation)

  return (
    <div className="space-y-5">
      {chains.length > 0 && (
        <div className="space-y-2.5">
          <p className="text-sm font-bold text-ink">이어서 배우는 스킬 <span className="font-normal text-muted">· 화살표 방향으로 이어서 배우면 됩니다</span></p>
          <ol className="space-y-2.5">
            {chains.map((unit) => (
              <li key={unit[0].skill} className="w-fit max-w-full rounded-2xl border-[1.5px] border-dashed border-brand/50 bg-brand-tint/60 p-2.5">
                <ol className="flex flex-wrap items-center gap-1.5">
                  {unit.map((st, j) => (
                    <li key={st.skill} className="flex items-center gap-1.5">
                      <StepCard st={st} prev={unit[j - 1]?.skill} gapSet={gapSet} />
                      {j < unit.length - 1 && <ArrowRight size={18} className="text-brand" aria-label="다음" />}
                    </li>
                  ))}
                </ol>
              </li>
            ))}
          </ol>
        </div>
      )}
      {singles.length > 0 && (
        <div className="space-y-2.5">
          <p className="text-sm font-bold text-ink">
            {chains.length ? '그 밖에 배우면 좋은 스킬' : '배우면 좋은 스킬'}{' '}
            {/* 묶음 크기 상한(4개)에 걸려 선행 스킬이 있는데도 여기로 오는 스킬이 있음 (예: NestJS) — "관계 없음"이라고 쓰지 않음 */}
            <span className="font-normal text-muted">· {chains.length ? '위 묶음에 들어가지 않은 스킬입니다. ' : ''}선행 스킬이 있으면 이름 옆에 적었고, 순서 기준은 아래 '왜 이 순서인가'에 있습니다.</span>
          </p>
          <ul className="flex flex-wrap gap-2">
            {singles.map((st) => {
              const pre = prereqText(st, undefined, gapSet)
              return (
                <li key={st.skill} className="rounded-lg border border-line bg-surface px-3 py-2 text-[15px] font-semibold">
                  {str(st.skill)}
                  {pre && <span className="ml-1.5 text-xs font-normal text-muted">{pre}</span>}
                </li>
              )
            })}
          </ul>
        </div>
      )}
      {steps.length === 0 && <p className="text-sm text-muted">이미 목표에 필요한 스킬을 잘 갖추고 있습니다.</p>}
      {explanation && steps.length > 0 && (
        <div className="grid gap-3 md:grid-cols-2">
          {/* 순서 요약은 위 단계 표시와 같은 내용이라 생략 */}
          {parseExplanation(explanation).filter((b) => b.title !== '순서 요약').map((b, i) => (
            <div key={i} className={`rounded-xl px-5 py-4 ${b.title === '주의점' ? 'bg-miss-tint' : 'bg-canvas'} ${
              ['왜 이 순서인가', '주의점'].includes(b.title) ? 'md:col-span-2' : ''}`}>
              {b.title && <p className={`mb-2 text-sm font-bold ${b.title === '주의점' ? 'text-miss-text' : 'text-ink'}`}>{b.title}</p>}
              <ul className="space-y-1.5 text-[15px] leading-relaxed text-body">
                {b.items.map((it, j) => (
                  <li key={j} className={b.items.length > 1 ? 'flex gap-2' : ''}>
                    {b.items.length > 1 && <span className="mt-[9px] h-1.5 w-1.5 flex-none rounded-full bg-muted" aria-hidden="true" />}
                    <span>{it}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
