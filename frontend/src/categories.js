/** 서비스 직군 목록 (config/category_rules.json의 categories와 같은 순서) */
export const CATEGORIES = ['ML/AI', 'Backend', 'Frontend', 'DevOps', 'Data', 'Mobile', 'Security']

/** 직군 미분류 공고(그래프 값 'Unknown')는 화면에서 '기타'로 표시 */
export const categoryLabel = (c) => (!c || c === 'Unknown' ? '기타' : c)
