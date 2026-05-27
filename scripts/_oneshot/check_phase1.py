import pickle, json, numpy as np
from pathlib import Path

p = Path("data/processed")

print("=== canonical_skills.json ===")
skills = json.load(open(p / "canonical_skills.json", encoding="utf-8"))
print(f"총 {len(skills)}개:", skills)

print()
print("=== skill_embeddings.npy ===")
emb = np.load(p / "skill_embeddings.npy")
print(f"shape: {emb.shape}  (canonical 스킬 수 × 384d)")

print()
print("=== jobs_phase1.pkl ===")
df = pickle.load(open(p / "jobs_phase1.pkl", "rb"))
print(f"총 {len(df)}건")
for _, row in df.iterrows():
    cat = row["category"]
    title = row["Job Title"]
    cskills = row["canonical_skills"]
    print(f"  [{cat}] {title:30s} | {cskills}")

print()
print("=== phase1_stats.json ===")
stats = json.load(open(p / "phase1_stats.json", encoding="utf-8"))
print(json.dumps(stats, indent=2, ensure_ascii=False))
