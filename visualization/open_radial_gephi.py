"""
방사형 전체 그래프 — cmd 한 방에 처리:
  1) .gz 압축 해제
  2) 없으면 GEXF/CSV 재생성
  3) winget으로 Gephi 설치(없을 때)
  4) Gephi로 radial_graph.gexf 실행

사용:
  python visualization/open_radial_gephi.py
  python visualization/open_radial_gephi.py --company "3M"
"""

from __future__ import annotations

import argparse
import gzip
import os
import shutil
import subprocess
import sys
from pathlib import Path

VIS_DIR = Path(__file__).resolve().parent
OUTPUT = VIS_DIR / "output"
PROJECT = VIS_DIR.parent


def log(msg: str) -> None:
    print(msg, flush=True)


def decompress_gz(gz_path: Path) -> Path:
    out = Path(str(gz_path).removesuffix(".gz"))
    if out.exists() and out.stat().st_mtime >= gz_path.stat().st_mtime:
        log(f"  이미 있음: {out.name}")
        return out
    log(f"  압축 해제: {gz_path.name} → {out.name}")
    with gzip.open(gz_path, "rb") as f_in, open(out, "wb") as f_out:
        shutil.copyfileobj(f_in, f_out)
    return out


def ensure_exports() -> None:
    tree = OUTPUT / "radial_graph_tree.json"
    gexf_gz = OUTPUT / "radial_graph.gexf.gz"
    if tree.exists() and gexf_gz.exists():
        return
    log("보내기 파일 없음 — export 실행 중...")
    cmd = [
        sys.executable,
        str(VIS_DIR / "export_radial_graph.py"),
        "--from-tree",
        str(tree) if tree.exists() else str(OUTPUT / "radial_graph_tree.json"),
    ]
    if not tree.exists():
        log("트리 JSON도 없음 — generate_radial_graph.py 먼저 실행합니다 (시간 걸림)...")
        subprocess.check_call(
            [sys.executable, str(VIS_DIR / "generate_radial_graph.py")],
            cwd=str(PROJECT),
        )
    subprocess.check_call(
        [
            sys.executable,
            str(VIS_DIR / "export_radial_graph.py"),
            "--from-tree",
            str(OUTPUT / "radial_graph_tree.json"),
        ],
        cwd=str(PROJECT),
    )


def find_gephi_exe() -> Path | None:
    candidates: list[Path] = []
    for base in [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs",
    ]:
        if not base.exists():
            continue
        for folder in base.glob("Gephi*"):
            for name in ("gephi64.exe", "gephi.exe", "Gephi.exe"):
                p = folder / "bin" / name
                if p.exists():
                    candidates.append(p)
                p2 = folder / name
                if p2.exists():
                    candidates.append(p2)
    local = shutil.which("gephi64") or shutil.which("gephi")
    if local:
        candidates.append(Path(local))
    return candidates[0] if candidates else None


def install_gephi() -> None:
    log("Gephi 설치 중 (winget)...")
    subprocess.run(
        [
            "winget",
            "install",
            "--id",
            "Gephi.Gephi",
            "-e",
            "--accept-package-agreements",
            "--accept-source-agreements",
        ],
        check=False,
    )


def open_gephi(exe: Path, graph: Path) -> None:
    log(f"Gephi 실행: {exe}")
    log(f"  파일: {graph}")
    subprocess.Popen(
        [str(exe), str(graph)],
        cwd=str(graph.parent),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Gephi 자동 설치·압축해제·실행")
    parser.add_argument("--company", help="회사명 (회사별 gexf 열기)")
    parser.add_argument("--skip-install", action="store_true", help="Gephi 설치 생략")
    parser.add_argument("--re-export", action="store_true", help="GEXF/CSV 강제 재생성")
    args = parser.parse_args()

    OUTPUT.mkdir(parents=True, exist_ok=True)

    if args.re_export or not (OUTPUT / "radial_graph.gexf.gz").exists():
        if (OUTPUT / "radial_graph_tree.json").exists():
            subprocess.check_call(
                [
                    sys.executable,
                    str(VIS_DIR / "export_radial_graph.py"),
                    "--from-tree",
                    str(OUTPUT / "radial_graph_tree.json"),
                ],
                cwd=str(PROJECT),
            )
        else:
            ensure_exports()
    else:
        ensure_exports()

    log("[1/3] 압축 해제")
    for gz in sorted(OUTPUT.glob("radial_graph*.gz")):
        decompress_gz(gz)

    if args.company:
        shard_dir = OUTPUT / "radial_graph_by_company"
        if not shard_dir.exists():
            log(f"회사별 파일 생성 중 ({args.company})...")
            subprocess.check_call(
                [
                    sys.executable,
                    str(VIS_DIR / "export_radial_graph.py"),
                    "--from-tree",
                    str(OUTPUT / "radial_graph_tree.json"),
                    "--shard-companies",
                    "--no-gzip",
                ],
                cwd=str(PROJECT),
            )
        safe = args.company.replace(":", "_").replace("/", "_")
        matches = list(shard_dir.glob(f"*{safe}*.gexf"))
        if not matches:
            matches = [
                p
                for p in shard_dir.glob("*.gexf")
                if safe.lower() in p.stem.lower()
            ]
        if not matches:
            raise SystemExit(f"회사 gexf 없음: {args.company}")
        graph = matches[0]
    else:
        graph = OUTPUT / "radial_graph.gexf"
        if not graph.exists():
            raise SystemExit(f"파일 없음: {graph}")

    log("[2/3] Gephi 찾기")
    exe = find_gephi_exe()
    if not exe and not args.skip_install:
        install_gephi()
        exe = find_gephi_exe()
    if not exe:
        raise SystemExit(
            "Gephi 실행 파일을 찾지 못했습니다.\n"
            "  winget install Gephi.Gephi\n"
            "또는 https://gephi.org 설치 후 다시 실행하세요."
        )

    log("[3/3] Gephi로 그래프 열기")
    open_gephi(exe, graph.resolve())
    log("완료 — Gephi 창이 뜨면 Overview 탭 → Layout → Radial Axis → Run")


if __name__ == "__main__":
    main()
