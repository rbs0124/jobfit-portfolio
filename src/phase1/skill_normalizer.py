"""
Phase 1 - Step 4: 스킬 정규화 파이프라인
[Step 1] Regex whitelist 선처리 — Java/JavaScript/C++/C#/R 등 오탐 방지
[Step 2] SBERT all-MiniLM-L6-v2 임베딩 생성
[Step 3] cosine ≥ 0.85 → canonical_skill_map.pkl 매핑
[Step 4] cosine < 0.85 → Unknown 플래그

산출물:
  - data/processed/canonical_skills.json     (정규화된 스킬 목록)
  - data/processed/canonical_skill_map.pkl   (raw → canonical 매핑)
  - data/processed/skill_embeddings.npy      (N_canonical × 384)
"""

import json
import logging
import pickle
import re
from pathlib import Path
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)

from src.common.project_config import (
    PROJECT_ROOT,
    get_processed_dir,
    get_skill_similarity_threshold,
)

PROCESSED_DIR = get_processed_dir()
CONFIG_DIR = PROJECT_ROOT / "config"
SIMILARITY_THRESHOLD = get_skill_similarity_threshold()

# ── 한글/축약어 alias 사전 로드 ──────────────────────────────────────────────
def _load_aliases() -> dict[str, str]:
    alias_path = CONFIG_DIR / "skill_aliases.json"
    if alias_path.exists():
        with open(alias_path, encoding="utf-8") as f:
            data = json.load(f)
        # 모두 소문자 키로 저장 (대소문자 무관 매칭)
        return {k.lower(): v for k, v in data.get("aliases", {}).items()}
    return {}

_ALIASES: dict[str, str] = _load_aliases()


def apply_alias(skill: str) -> Optional[str]:
    """한글/축약어 alias 매핑. 매칭 시 canonical 반환."""
    return _ALIASES.get(skill.strip().lower())


def _fuzzy_match(skill: str, canonical_skills: list[str], threshold: float = 0.75) -> Optional[str]:
    """편집거리 기반 fuzzy 매칭. 유사도 threshold 이상일 때 canonical 반환."""
    if not canonical_skills:
        return None
    skill_lower = skill.lower()
    best_ratio = 0.0
    best_match = None
    for canon in canonical_skills:
        ratio = _similarity_ratio(skill_lower, canon.lower())
        if ratio > best_ratio:
            best_ratio = ratio
            best_match = canon
    if best_ratio >= threshold:
        return best_match
    return None


def _similarity_ratio(a: str, b: str) -> float:
    """간단한 문자열 유사도 (공통 문자 비율)."""
    if not a or not b:
        return 0.0
    # 짧은 쪽이 긴 쪽에 포함될 때 높은 점수
    if a in b or b in a:
        return len(min(a, b, key=len)) / len(max(a, b, key=len))
    # 공통 바이그램 비율
    def bigrams(s):
        return set(s[i:i+2] for i in range(len(s)-1))
    bg_a, bg_b = bigrams(a), bigrams(b)
    if not bg_a or not bg_b:
        return 0.0
    return 2 * len(bg_a & bg_b) / (len(bg_a) + len(bg_b))

def _typo_like(a: str, b: str) -> bool:
    """2026-11-19 서비스 입력용: 퍼지 매칭을 '오타'로 볼 수 있을 때만 허용.
    단어 수가 같고, 단어마다 첫 글자가 같고 철자 유사도 ≥ .8.
    막는 예: Communication→RF communication(단어 추가), Threat Intelligence→Market intelligence(다른 단어), Burp→URP(첫 글자)."""
    from difflib import SequenceMatcher
    wa, wb = re.findall(r"[a-z0-9가-힣+#]+", a.lower()), re.findall(r"[a-z0-9가-힣+#]+", b.lower())
    if wa and "".join(wa) == "".join(wb):   # 띄어쓰기·기호만 다름 ('LLM Ops' → 'LLMOps')
        return True
    return len(wa) == len(wb) > 0 and all(
        x[0] == y[0] and SequenceMatcher(None, x, y).ratio() >= 0.8 for x, y in zip(wa, wb))


# ── Regex whitelist: 대소문자/변형 혼동 방지 ──────────────────────────────
# (pattern, canonical_name)
REGEX_WHITELIST: list[tuple[re.Pattern, str]] = [
    (re.compile(r"^javascript$|^js$|^es6$|^es2015\+?$", re.I), "JavaScript"),
    (re.compile(r"^typescript$|^ts$", re.I), "TypeScript"),
    (re.compile(r"^java$", re.I), "Java"),
    (re.compile(r"^c\+\+$|^cpp$|^c\+\+ programming$", re.I), "C++"),
    (re.compile(r"^c#$|^c sharp$|^csharp$", re.I), "C#"),
    (re.compile(r"^r$|^r language$|^r programming$", re.I), "R"),
    (re.compile(r"^golang$|^go lang$|^go$", re.I), "Go"),
    (re.compile(r"^python$|^python3$|^python 3$", re.I), "Python"),
    (re.compile(r"^node\.?js$|^node$", re.I), "Node.js"),
    (re.compile(r"^react\.?js$|^reactjs$|^react$", re.I), "React"),
    (re.compile(r"^vue\.?js$|^vuejs$|^vue$", re.I), "Vue.js"),
    (re.compile(r"^angular\.?js$|^angularjs$|^angular$", re.I), "Angular"),
    (re.compile(r"^next\.?js$|^nextjs$", re.I), "Next.js"),
    (re.compile(r"^express\.?js$|^expressjs$|^express$", re.I), "Express.js"),
    (re.compile(r"^postgresql$|^postgres$|^pg$", re.I), "PostgreSQL"),
    (re.compile(r"^mongodb$|^mongo$", re.I), "MongoDB"),
    (re.compile(r"^mysql$", re.I), "MySQL"),
    (re.compile(r"^kubernetes$|^k8s$", re.I), "Kubernetes"),
    (re.compile(r"^tensorflow$|^tf$", re.I), "TensorFlow"),
    (re.compile(r"^pytorch$|^torch$", re.I), "PyTorch"),
    (re.compile(r"^scikit.?learn$|^sklearn$", re.I), "scikit-learn"),
    (re.compile(r"^amazon web services$|^aws$", re.I), "AWS"),
    (re.compile(r"^google cloud platform$|^gcp$|^google cloud$", re.I), "GCP"),
    (re.compile(r"^microsoft azure$|^azure$", re.I), "Azure"),
    (re.compile(r"^machine learning$|^ml$", re.I), "Machine Learning"),
    (re.compile(r"^deep learning$|^dl$", re.I), "Deep Learning"),
    (re.compile(r"^natural language processing$|^nlp$", re.I), "NLP"),
    (re.compile(r"^ci/cd$|^cicd$|^ci-cd$", re.I), "CI/CD"),
    (re.compile(r"^rest api$|^restful api$|^restful$|^rest$", re.I), "REST API"),
    (re.compile(r"^graphql$|^graph ql$", re.I), "GraphQL"),
    (re.compile(r"^html5?$", re.I), "HTML"),
    (re.compile(r"^css3?$", re.I), "CSS"),
    (re.compile(r"^git$|^github$|^gitlab$|^version control$", re.I), "Git"),
    (re.compile(r"^linux$|^unix$", re.I), "Linux"),
    (re.compile(r"^docker$|^dockerfile$", re.I), "Docker"),
    (re.compile(r"^apache kafka$|^kafka$", re.I), "Kafka"),
    (re.compile(r"^elasticsearch$|^elastic search$", re.I), "Elasticsearch"),
    (re.compile(r"^redis$", re.I), "Redis"),
    (re.compile(r"^sql$|^structured query language$", re.I), "SQL"),
    (re.compile(r"^nosql$|^no sql$", re.I), "NoSQL"),
]


def apply_whitelist(skill: str) -> Optional[str]:
    """Regex whitelist 매핑. 매칭 시 canonical 이름 반환, 미매칭 시 None."""
    stripped = skill.strip()
    for pattern, canonical in REGEX_WHITELIST:
        if pattern.fullmatch(stripped):
            return canonical
    return None


def _cosine_sim(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """a: (D,) or (N,D), b: (M,D) → (N,M) or (M,)"""
    if a.ndim == 1:
        a = a[np.newaxis, :]
    a_norm = a / (np.linalg.norm(a, axis=1, keepdims=True) + 1e-9)
    b_norm = b / (np.linalg.norm(b, axis=1, keepdims=True) + 1e-9)
    return a_norm @ b_norm.T


class SkillNormalizer:
    def __init__(
        self,
        threshold: float = SIMILARITY_THRESHOLD,
        model_name: str = "all-MiniLM-L6-v2",
    ):
        self.threshold = threshold
        self.model_name = model_name
        self._model = None
        self.canonical_skills: list[str] = []
        self.canonical_embeddings: Optional[np.ndarray] = None
        self.skill_map: dict[str, str] = {}  # raw → canonical
        # 서비스 입력 전용 (use_service_aliases 로만 켬 — 평가 쪽 정규화기는 빈 상태라 동작 그대로)
        self.service_aliases: dict[str, str] = {}
        self.related: dict[str, list[str]] = {}
        self.ignore: set[str] = set()
        self.strict_fuzzy = False   # 서비스 입력: 퍼지 매칭을 오타 수준(_typo_like)으로만

    def use_service_aliases(self, path: Path = CONFIG_DIR / "service_skill_aliases.json") -> "SkillNormalizer":
        """2026-11-19: 한국어 보안 용어 별칭·자동완성 연관 스킬·소프트스킬 무시 목록 (API 서버만 호출)."""
        if path.exists():
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.service_aliases = {k.lower(): v for k, v in data.get("aliases", {}).items()}
            self.related = data.get("related", {})
            self.ignore = {s.lower() for s in data.get("ignore", [])}
        self.strict_fuzzy = True
        return self

    def _get_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            logger.info(f"SBERT 모델 로드 중: {self.model_name}")
            self._model = SentenceTransformer(self.model_name)
        return self._model

    def _encode(self, texts: list[str]) -> np.ndarray:
        model = self._get_model()
        return model.encode(texts, batch_size=256, show_progress_bar=False, normalize_embeddings=True)

    def build_canonical_set(self, all_raw_skills: list[str]) -> None:
        """
        전체 raw 스킬 목록으로 canonical set 구축.
        1. Regex whitelist 우선 매핑
        2. 나머지는 SBERT cosine clustering으로 대표 스킬 선정
        """
        logger.info(f"정규화 시작: {len(all_raw_skills)}개 raw 스킬")

        # Step 1: whitelist 처리
        # v0.2: set 순회 순서는 Python 해시 랜덤화로 실행마다 달라짐 → greedy 클러스터링 결과(표준 스킬 목록과
        #       skill_embeddings 행 순서)가 매번 바뀌던 문제. 빈도 내림차순 → 이름순으로 고정
        #       (자주 나오는 표기가 대표 스킬이 되도록).
        from collections import Counter
        freq = Counter(all_raw_skills)
        ordered = sorted(freq.keys(), key=lambda s: (-freq[s], s))
        whitelist_mapped: dict[str, str] = {}
        remainder: list[str] = []
        for skill in ordered:
            canonical = apply_whitelist(skill)
            if canonical:
                whitelist_mapped[skill] = canonical
            else:
                remainder.append(skill)

        logger.info(f"Whitelist 매핑: {len(whitelist_mapped)}개 / 나머지: {len(remainder)}개")

        # whitelist canonical들을 초기 canonical set으로
        canonical_set: list[str] = sorted(set(whitelist_mapped.values()))
        local_map: dict[str, str] = dict(whitelist_mapped)

        if not remainder:
            self.canonical_skills = canonical_set
            self.skill_map = local_map
            self.canonical_embeddings = self._encode(canonical_set)
            return

        # Step 2: 나머지 SBERT 처리
        remainder_embs = self._encode(remainder)

        if canonical_set:
            canon_embs = self._encode(canonical_set)
        else:
            canon_embs = np.empty((0, remainder_embs.shape[1]))

        for i, skill in enumerate(remainder):
            emb = remainder_embs[i]

            if len(canonical_set) > 0:
                sims = _cosine_sim(emb, canon_embs)[0]
                best_idx = int(np.argmax(sims))
                best_sim = float(sims[best_idx])
            else:
                best_sim = 0.0
                best_idx = -1

            if best_sim >= self.threshold:
                local_map[skill] = canonical_set[best_idx]
            else:
                # 새로운 canonical 스킬로 추가
                canonical_set.append(skill)
                canon_embs = np.vstack([canon_embs, emb[np.newaxis, :]])
                local_map[skill] = skill

        self.canonical_skills = canonical_set
        self.skill_map = local_map
        self.canonical_embeddings = canon_embs
        logger.info(
            f"정규화 완료: raw {len(all_raw_skills)}개 → canonical {len(canonical_set)}개"
        )

    def normalize_skill_list(self, raw_skills: list[str]) -> list[str]:
        """
        raw 스킬 → canonical 변환. 우선순위:
        1. 한글/축약어 alias 사전
        2. Regex whitelist (Java/JS 오탐 방지)
        3. skill_map (Phase1 학습 결과)
        4. Fuzzy 매칭 (오타/유사어)
        Unknown → 무시
        """
        result = []
        for skill in raw_skills:
            canonical = self._normalize_one(skill)
            if canonical and canonical not in result:
                result.append(canonical)
        return result

    def _normalize_one(self, skill: str, fuzzy: bool = True) -> Optional[str]:
        # 0. 서비스 입력 전용: 소프트스킬 무시, 한국어 보안 용어 등 별칭 (기본 비어 있음)
        key = skill.strip().lower()
        if key in self.ignore:
            return None
        if key in self.service_aliases:
            return self.service_aliases[key]
        # 1. 한글/축약어 alias
        mapped = apply_alias(skill)
        if mapped:
            return mapped
        # 2. Regex whitelist
        mapped = apply_whitelist(skill)
        if mapped:
            return mapped
        # 3. skill_map 직접 조회
        mapped = self.skill_map.get(skill)
        if mapped:
            return mapped
        # 대소문자 무관 skill_map 조회 (v0.2: 매번 전체 순회하던 O(N) → 소문자 인덱스 캐시)
        lower_map = getattr(self, "_lower_map", None)
        if lower_map is None or getattr(self, "_lower_map_size", -1) != len(self.skill_map):
            lower_map = {}
            for raw, canon in self.skill_map.items():
                lower_map.setdefault(raw.lower(), canon)
            self._lower_map, self._lower_map_size = lower_map, len(self.skill_map)
        hit = lower_map.get(skill.lower())
        if hit:
            return hit
        # 4. Fuzzy 매칭 (canonical_skills 전체 대상). fuzzy=False 는 자동완성 정렬용 (오타 추정은 맨 앞에 두지 않음)
        hit = _fuzzy_match(skill, self.canonical_skills, threshold=0.72) if fuzzy else None
        if hit and self.strict_fuzzy and not _typo_like(skill, hit):
            logger.debug(f"Fuzzy 매칭 거절(오타 아님): '{skill}' → '{hit}'")
            hit = None
        if hit:
            logger.debug(f"Fuzzy 매칭: '{skill}' → '{hit}'")
        return hit

    def suggest_skills(self, query: str, top_n: int = 5) -> list[str]:
        """자동완성용: query와 유사한 canonical 스킬 상위 N개 반환."""
        if not query or not self.canonical_skills:
            return []
        # 1. alias/whitelist 먼저 (+ 서비스 연관 스킬: 국내 공고에 실제 붙는 이름)
        exact = self._normalize_one(query)
        if exact:
            return list(dict.fromkeys([exact] + self.related.get(exact, [])))[:top_n]
        # 2. prefix 매칭 (별칭 키 접두어 포함 — '모의' → Penetration Testing)
        q_lower = query.strip().lower()
        if not q_lower:
            return []
        canon_set = set(self.canonical_skills)
        alias_hits = [v for k, v in {**_ALIASES, **self.service_aliases}.items()
                      if k.startswith(q_lower) and v in canon_set]
        prefix_matches = [s for s in self.canonical_skills if s.lower().startswith(q_lower)]
        # 3. 포함 매칭
        contains_matches = [s for s in self.canonical_skills
                           if q_lower in s.lower() and s not in prefix_matches]
        candidates = [s for s in dict.fromkeys(alias_hits + prefix_matches + contains_matches)
                      if s.lower() not in self.ignore][:top_n]
        if candidates:
            return candidates
        # 4. fuzzy
        scored = [(s, _similarity_ratio(q_lower, s.lower())) for s in self.canonical_skills]
        scored.sort(key=lambda x: x[1], reverse=True)
        return [s for s, sc in scored[:top_n] if sc > 0.3]

    def save(self, out_dir: Path = PROCESSED_DIR) -> None:
        out_dir.mkdir(parents=True, exist_ok=True)

        with open(out_dir / "canonical_skills.json", "w", encoding="utf-8") as f:
            json.dump(self.canonical_skills, f, ensure_ascii=False, indent=2)

        with open(out_dir / "canonical_skill_map.pkl", "wb") as f:
            pickle.dump(self.skill_map, f)

        if self.canonical_embeddings is not None:
            np.save(out_dir / "skill_embeddings.npy", self.canonical_embeddings)

        logger.info(f"정규화 결과 저장 완료: {out_dir}")

    @classmethod
    def load(cls, out_dir: Path = PROCESSED_DIR) -> "SkillNormalizer":
        normalizer = cls()
        with open(out_dir / "canonical_skills.json", encoding="utf-8") as f:
            normalizer.canonical_skills = json.load(f)
        pkl_path = out_dir / "canonical_skill_map.pkl"
        if pkl_path.exists():
            with open(pkl_path, "rb") as f:
                normalizer.skill_map = pickle.load(f)
        else:
            logger.warning(
                "canonical_skill_map.pkl 없음 — alias/whitelist/fuzzy만으로 정규화합니다. "
                "전체 파이프라인 실행 후 pkl을 생성하면 매칭 품질이 올라갑니다."
            )
            normalizer.skill_map = {}
        emb_path = out_dir / "skill_embeddings.npy"
        if emb_path.exists():
            normalizer.canonical_embeddings = np.load(emb_path)
        return normalizer
