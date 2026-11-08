import { Link } from 'react-router-dom'
import { Activity } from 'lucide-react'

const FEATURES = [
  ['공고 매칭', '매칭률 · 추천 근거 · 부족한 스킬'],
  ['커리어 멘토', '같은 직군 지원자·시장 비교와 학습 로드맵'],
  ['기업 분석', '희망 기업 기준 커버리지와 맞춤 로드맵'],
]

/** 로그인·회원가입 공통 틀: 왼쪽 소개 패널 + 오른쪽 폼 */
export default function AuthShell({ tab, title, sub, children }) {
  const tabClass = (on) =>
    `flex h-11 flex-1 items-center justify-center rounded-[9px] text-[15px] transition-colors ${
      on ? 'bg-surface font-semibold text-ink shadow-sm' : 'font-medium text-body hover:text-ink'
    }`

  return (
    <div className="flex min-h-screen flex-wrap bg-canvas">
      <section className="flex flex-[1_1_480px] flex-col justify-between gap-12 bg-ink p-8 text-white sm:p-14">
        <div className="flex items-center gap-2.5">
          <Activity size={26} strokeWidth={2.2} className="text-[#8fa9f2]" aria-hidden="true" />
          <span className="text-xl font-bold">JobFit</span>
        </div>
        <div className="max-w-xl space-y-5">
          <h1 className="text-3xl font-bold leading-snug tracking-tight sm:text-[40px]">
            내 스킬로 갈 수 있는 공고와
            <br />
            다음에 배울 스킬을 한 번에
          </h1>
          <p className="text-base leading-relaxed text-[#c5cad3]">
            스킬과 공고의 관계를 그래프로 학습해, 추천 이유와 부족한 스킬까지 함께 보여줍니다.
          </p>
        </div>
        <ul className="space-y-4">
          {FEATURES.map(([h, d], i) => (
            <li key={h} className="flex items-start gap-3.5">
              <span className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg bg-[#263049] text-sm font-bold text-[#8fa9f2]">
                {i + 1}
              </span>
              <div>
                <p className="text-[15px] font-semibold">{h}</p>
                <p className="mt-0.5 text-sm text-[#a9b0bc]">{d}</p>
              </div>
            </li>
          ))}
        </ul>
      </section>

      <section className="flex flex-[1_1_480px] items-center justify-center px-6 py-12">
        <div className="w-full max-w-[420px] space-y-6">
          <nav aria-label="계정" className="flex gap-1 rounded-xl bg-[#e9ecf0] p-1">
            <Link to="/login" className={tabClass(tab === 'login')} aria-current={tab === 'login' ? 'page' : undefined}>
              로그인
            </Link>
            <Link to="/register" className={tabClass(tab === 'register')} aria-current={tab === 'register' ? 'page' : undefined}>
              회원가입
            </Link>
          </nav>
          <div>
            <h2 className="text-[26px] font-bold">{title}</h2>
            <p className="mt-2 text-sm text-muted">{sub}</p>
          </div>
          {children}
        </div>
      </section>
    </div>
  )
}
