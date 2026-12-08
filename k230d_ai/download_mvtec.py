#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MVTec AD (metal_nut) 开源工业缺陷检测数据集下载脚本
--------------------------------------------------
优先从 HuggingFace 公开镜像 `MSherbinii/mvtec-ad-metal-nut` 下载，
若主源不可达则自动回退 `bhanu6969/mvtec-ad`，并在 `dataset_samples/mvtec_metal_nut/`
导出 16 张精选样本与 `labels.csv` 供网页端离线测试与基准验证。
"""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import json
from pathlib import Path
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    import requests
    from requests.adapters import HTTPAdapter
except ImportError:
    requests = None
    HTTPAdapter = None

PRIMARY_REPO = "MSherbinii/mvtec-ad-metal-nut"
FALLBACK_REPO = "bhanu6969/mvtec-ad"
USER_AGENT = "K230D-MVTec-Downloader/1.0"
_THREAD_LOCAL = threading.local()


def _get_session():
    if requests is None:
        return None
    sess = getattr(_THREAD_LOCAL, "session", None)
    if sess is None:
        sess = requests.Session()
        sess.headers.update({"User-Agent": USER_AGENT})
        if HTTPAdapter is not None:
            adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16)
            sess.mount("https://", adapter)
            sess.mount("http://", adapter)
        _THREAD_LOCAL.session = sess
    return sess


def fetch_json(url: str, timeout: int = 30) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def list_metal_nut_files(with_masks: bool = False):
    """查询 HuggingFace API，返回 (repo_id, [(rfilename, rel_path), ...])。"""
    last_err = None
    for repo in (PRIMARY_REPO, FALLBACK_REPO):
        api_url = f"https://huggingface.co/api/datasets/{repo}"
        try:
            meta = fetch_json(api_url)
            siblings = meta.get("siblings") or []
            targets = []
            for item in siblings:
                rfn = item.get("rfilename", "")
                if not rfn.lower().endswith(".png"):
                    continue
                if rfn.startswith("metal_nut/"):
                    rel = rfn[len("metal_nut/"):]
                elif rfn.startswith("train/") or rfn.startswith("test/") or rfn.startswith("ground_truth/"):
                    rel = rfn
                else:
                    continue

                if rel.startswith("train/") or rel.startswith("test/") or (with_masks and rel.startswith("ground_truth/")):
                    targets.append((rfn, rel))
            if targets:
                return repo, sorted(targets, key=lambda x: x[1])
        except Exception as exc:
            last_err = exc
            print(f"[警告] 查询镜像 {repo} 失败: {exc}", file=sys.stderr)
    raise RuntimeError(f"无法获取 MVTec AD (metal_nut) 文件列表: {last_err}")


def download_one(repo: str, rfilename: str, dst: Path, retries: int = 3) -> tuple[str, str]:
    if dst.exists() and dst.stat().st_size > 128:
        return "skipped", str(dst)

    dst.parent.mkdir(parents=True, exist_ok=True)
    encoded = urllib.parse.quote(rfilename, safe="/")
    url = f"https://huggingface.co/datasets/{repo}/resolve/main/{encoded}"
    tmp = dst.with_suffix(dst.suffix + ".part")

    last_err = None
    sess = _get_session()
    for attempt in range(1, retries + 1):
        try:
            if sess is not None:
                with sess.get(url, stream=True, timeout=60) as resp:
                    resp.raise_for_status()
                    with tmp.open("wb") as out:
                        for chunk in resp.iter_content(chunk_size=65536):
                            if chunk:
                                out.write(chunk)
            else:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=60) as resp, tmp.open("wb") as out:
                    shutil.copyfileobj(resp, out, length=65536)
            if tmp.stat().st_size < 128:
                raise IOError(f"文件体积异常 ({tmp.stat().st_size} B)")
            tmp.replace(dst)
            return "downloaded", str(dst)
        except Exception as exc:
            last_err = exc
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
            if attempt < retries:
                time.sleep(0.8 * attempt)
    raise RuntimeError(f"下载失败 {url}: {last_err}")


def export_curated_samples(dataset_root: Path, sample_dir: Path) -> list[dict]:
    """抽取 16 张精选测试样本 (4 OK + 4 类缺陷各 3 张) 到 dataset_samples/mvtec_metal_nut/。"""
    sample_dir.mkdir(parents=True, exist_ok=True)
    for old_png in sample_dir.glob("*.png"):
        old_png.unlink()

    specs = [
        ("test/good", "good", "OK", 4, "mvtec_ok"),
        ("test/bent", "bent", "NG", 3, "mvtec_ng_bent"),
        ("test/color", "color", "NG", 3, "mvtec_ng_color"),
        ("test/flip", "flip", "NG", 3, "mvtec_ng_flip"),
        ("test/scratch", "scratch", "NG", 3, "mvtec_ng_scratch"),
    ]
    rows = []
    for rel_dir, subtype, label, count, prefix in specs:
        src_dir = dataset_root / rel_dir
        files = sorted(src_dir.glob("*.png"))
        if len(files) < count:
            raise RuntimeError(f"样本目录不足 {count} 张: {src_dir}")
        step = max(1, len(files) // count)
        picked = [files[min(len(files) - 1, i * step)] for i in range(count)]
        for idx, src in enumerate(picked, 1):
            name = f"{prefix}_{idx:02d}.png"
            shutil.copy2(src, sample_dir / name)
            rows.append({"filename": name, "subtype": subtype, "label": label})

    csv_path = sample_dir / "labels.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["filename", "subtype", "label"])
        writer.writeheader()
        writer.writerows(rows)
    return rows


def summarize_dataset(dataset_root: Path) -> dict:
    counts = {
        "train_good": len(list((dataset_root / "train" / "good").glob("*.png"))),
        "test_good": len(list((dataset_root / "test" / "good").glob("*.png"))),
        "test_bent": len(list((dataset_root / "test" / "bent").glob("*.png"))),
        "test_color": len(list((dataset_root / "test" / "color").glob("*.png"))),
        "test_flip": len(list((dataset_root / "test" / "flip").glob("*.png"))),
        "test_scratch": len(list((dataset_root / "test" / "scratch").glob("*.png"))),
    }
    counts["total"] = sum(counts.values())
    return counts


def main():
    project_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="下载 MVTec AD metal_nut 开源工业缺陷检测数据集")
    parser.add_argument("--out-dir", type=Path, default=project_root / "datasets" / "mvtec_ad" / "metal_nut")
    parser.add_argument("--sample-dir", type=Path, default=project_root / "dataset_samples" / "mvtec_metal_nut")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--with-masks", action="store_true", help="同时下载 ground_truth 像素掩码")
    args = parser.parse_args()

    repo, targets = list_metal_nut_files(with_masks=args.with_masks)
    print(f"数据源: HuggingFace `{repo}` | 待同步文件数: {len(targets)}")

    downloaded = 0
    skipped = 0
    errors = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {
            pool.submit(download_one, repo, rfn, args.out_dir / rel): rel
            for rfn, rel in targets
        }
        total = len(futs)
        done_cnt = 0
        for fut in as_completed(futs):
            rel = futs[fut]
            done_cnt += 1
            try:
                status, _ = fut.result()
                if status == "downloaded":
                    downloaded += 1
                else:
                    skipped += 1
                if done_cnt % 50 == 0 or done_cnt == total:
                    print(f"[{done_cnt:03d}/{total:03d}] 新下载 {downloaded}, 已跳过 {skipped}", flush=True)
            except Exception as exc:
                errors.append((rel, str(exc)))

    if errors:
        for rel, msg in errors[:10]:
            print(f"[错误] {rel}: {msg}", file=sys.stderr)
        raise RuntimeError(f"共有 {len(errors)} 个文件下载失败")

    counts = summarize_dataset(args.out_dir)
    curated = export_curated_samples(args.out_dir, args.sample_dir)
    print(
        f"MVTec AD metal_nut 就绪: train/good={counts['train_good']}, "
        f"test/good={counts['test_good']}, bent={counts['test_bent']}, "
        f"color={counts['test_color']}, flip={counts['test_flip']}, "
        f"scratch={counts['test_scratch']} (总计 {counts['total']} 张)"
    )
    print(f"已导出 {len(curated)} 张 Web 测试样本至: {args.sample_dir}")


if __name__ == "__main__":
    main()
