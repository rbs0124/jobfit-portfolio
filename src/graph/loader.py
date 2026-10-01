# E8: DEPRECATED — 이 파일은 사용되지 않습니다.
# 그래프 적재는 src/phase2/graph_loader.py 를 사용하세요.
# 이 파일은 하위 호환성을 위해 남겨두며 다음 주요 버전에서 삭제됩니다.
import warnings
warnings.warn(
    "src.graph.loader is deprecated. Use src.phase2.graph_loader instead.",
    DeprecationWarning,
    stacklevel=2,
)

from neo4j import GraphDatabase

from config.settings import settings
from src.models import JobPosting


class GraphLoader:
    def __init__(self) -> None:
        self.driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
        )

    def close(self) -> None:
        self.driver.close()

    def upsert_job(self, job: JobPosting) -> None:
        query = """
        MERGE (j:Job {job_id: $job_id})
        SET j.title = $title, j.source = $source

        MERGE (c:Company {name: $company})
        MERGE (r:Region {name: $region})
        MERGE (ro:Role {name: $role})

        MERGE (j)-[:AT_COMPANY]->(c)
        MERGE (j)-[:IN_REGION]->(r)
        MERGE (j)-[:FOR_ROLE]->(ro)

        WITH j
        UNWIND $must_stacks AS ms
          MERGE (s:Skill {name: ms})
          MERGE (j)-[:REQUIRES {weight: 1.0}]->(s)

        WITH j
        UNWIND $preferred_stacks AS ps
          MERGE (s2:Skill {name: ps})
          MERGE (j)-[:PREFERS {weight: 0.6}]->(s2)
        """
        with self.driver.session() as session:
            session.run(
                query,
                job_id=job.job_id,
                title=job.title,
                company=job.company,
                region=job.region,
                role=job.role,
                must_stacks=job.must_stacks,
                preferred_stacks=job.preferred_stacks,
                source=job.source,
            )
